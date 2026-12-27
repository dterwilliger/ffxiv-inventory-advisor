#!/usr/bin/env python
"""FFXIV inventory advisor v0: a read-only "is this item safe to dump" pass.

For every stack in the player's bags (and retainers) it answers three
questions: which recipes consume this item, have I already completed all
of them (or are there none), and what is it worth. It never touches the
game. See advisor/README.md for usage.

Inputs
  * state.json written by the InventoryAdvisor Dalamud plugin (inventory,
    retainers and the completed-recipe list), or
  * ITEMFDR.DAT via tools/itemfdr_parse.py (inventory only, completion
    unknown), optionally plus --completed <json>.

Static data comes from the xivapi/ffxiv-datamining CSV sheets, prices
from Universalis. Both are cached on disk.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import gc
import gzip
import http.client
import io
import json
import os
import pickle
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from operator import attrgetter
from pathlib import Path
from typing import Callable, Container, Iterable

try:  # package import (tests, python -m advisor.advisor)
    from advisor import decision
    from advisor.layout import DEFAULT_LAYOUT, SEED_LAYOUT, LayoutError, appdata_dir, load_layout, user_file
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    from layout import DEFAULT_LAYOUT, SEED_LAYOUT, LayoutError, appdata_dir, load_layout, user_file  # type: ignore[no-redef]
    import decision  # type: ignore[no-redef]

def _load_version() -> str:
    """Single version number shared with InventoryAdvisor.csproj (or InventoryAdvisor.json when packed)."""
    root = Path(__file__).resolve().parent.parent
    manifest = root / "InventoryAdvisor.json"
    if manifest.is_file():
        try:
            ver = json.loads(manifest.read_text(encoding="utf-8-sig")).get("AssemblyVersion")
            if isinstance(ver, str) and ver.strip():
                return ver.strip()
        except (OSError, ValueError):
            pass
    csproj = root / "plugin" / "InventoryAdvisor" / "InventoryAdvisor.csproj"
    if csproj.is_file():
        try:
            m = re.search(r"<Version>\s*([^<\s]+)\s*</Version>", csproj.read_text(encoding="utf-8-sig"))
            if m:
                return m.group(1).strip()
        except OSError:
            pass
    return "unknown"


VERSION = _load_version()
USER_AGENT = f"ffxiv-inventory-advisor/{VERSION}"

# The datamining repo moved its sheets into per-language folders in 2026;
# csv/Item.csv now 404s and csv/en/Item.csv is the English sheet.
DATAMINING_BASE = "https://raw.githubusercontent.com/xivapi/ffxiv-datamining/master/csv/en/"
SHEETS = [
    "Item",
    "Recipe",
    "RecipeLevelTable",
    "RecipeNotebookList",
    "SecretRecipeBook",
    "CraftType",
    "ItemUICategory",
    "ItemSortCategory",
]

UNIVERSALIS_BASE = "https://universalis.app/api/v2"
DEFAULT_SCOPE = "Aether"
MARKET_BATCH = 100
MARKET_TTL_SECONDS = 3600
BATCH_SLEEP_SECONDS = 0.5

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "ffxiv-advisor"

CRAFT_ABBR = {
    "Woodworking": "CRP",
    "Smithing": "BSM",
    "Armorcraft": "ARM",
    "Goldsmithing": "GSM",
    "Leatherworking": "LTW",
    "Clothcraft": "WVR",
    "Alchemy": "ALC",
    "Cooking": "CUL",
}

# The level-by-level crafting log: RecipeNotebookList rows 0-319, forty per
# crafter (row = crafter index * 40 + level band). Only these recipes have a
# checkbox; master, housing, dye and the other special tabs start at row 1000
# and the game never records them as completed (checked 2026-09-24, #20).
LEVEL_LOG_PAGES_PER_JOB = 40
LEVEL_LOG_PAGES = len(CRAFT_ABBR) * LEVEL_LOG_PAGES_PER_JOB

# Verdict ranks: lower sorts first ("most safe first").
RANK = {"SAFE": 0, "UNKNOWN": 1, "OPEN": 2}


def default_state_path() -> Path:
    return appdata_dir() / "XIVLauncher" / "pluginConfigs" / "InventoryAdvisor" / "state.json"


def default_verdicts_path() -> Path:
    return default_state_path().parent / "verdicts.json"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _is_packed_runtime() -> bool:
    """True when running from an embeddable Python runtime (sibling ._pth file)."""
    try:
        return any(Path(sys.executable).parent.glob("*._pth"))
    except OSError:
        return False


def command_prefix() -> str:
    """How to start this advisor from the shell the player is in: the script path as they typed
    it, so a printed command can be pasted back from the same folder. Under the packed embeddable
    runtime, prints the packed python executable so the command runs without an installed Python."""
    script = sys.argv[0] if sys.argv else ""
    if _is_packed_runtime():
        exe = sys.executable
        has_space = " " in exe
        if has_space:
            exe = f'"{exe}"'
            # PowerShell rejects a bare quoted executable path unless preceded by '& '.
            # cmd.exe sets PROMPT and Git Bash sets MSYSTEM, so leave those shells untouched.
            if os.name == "nt" and "PROMPT" not in os.environ and "MSYSTEM" not in os.environ:
                exe = f"& {exe}"
        if Path(script).name != "advisor.py":
            script = str(Path(__file__).resolve())
        if " " in script:
            script = f'"{script}"'
        return f"{exe} {script}"
    if Path(script).name != "advisor.py":
        script = "advisor/advisor.py"
    if " " in script:
        script = f'"{script}"'
    return f"{'python' if os.name == 'nt' else 'python3'} {script}"


def command(rest: str) -> str:
    return f"{command_prefix()} {rest}"


def write_json_file(path: Path, payload: dict, indent: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=indent)
        f.write("\n")


def result_meta(mode: str, written_at: str | None = None, saddlebag: bool | None = None) -> dict:
    """The "meta" object every --json result carries."""
    meta = {"version": VERSION, "mode": mode}
    if saddlebag is not None:
        meta.update(writtenAt=written_at, saddlebagRead=saddlebag)
    return meta


# --------------------------------------------------------------------------
# Network primitives. Tests monkeypatch these so nothing goes online.
# --------------------------------------------------------------------------

def _decode_http_body(body: bytes, headers: dict, url: str) -> bytes:
    enc = ""
    for k, v in headers.items():
        if str(k).lower() == "content-encoding":
            enc = str(v).lower()
            break
    if "gzip" in enc and body:
        try:
            return gzip.decompress(body)
        except (OSError, EOFError, zlib.error) as e:
            raise RuntimeError(f"corrupt gzip response from {url}: {e}") from e
    return body


def http_get(url: str, timeout: int = 60) -> tuple[int, bytes, dict]:
    """GET a URL. Returns (status, body, headers); HTTP errors come back as
    a status code rather than an exception so callers can handle 404/429."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = dict(resp.headers)
            body = _decode_http_body(resp.read(), headers, url)
            return resp.status, body, headers
    except http.client.IncompleteRead as e:
        raise RuntimeError(f"incomplete response from {url}: {e}") from e
    except urllib.error.HTTPError as e:
        headers = dict(e.headers or {})
        try:
            raw = e.read() if e.fp else b""
        except http.client.IncompleteRead as ir:
            raise RuntimeError(f"incomplete error response from {url}: {ir}") from ir
        try:
            body = _decode_http_body(raw, headers, url)
        except RuntimeError:
            body = raw
        return e.code, body, headers


def fetch_sheet_text(name: str) -> str:
    status, body, _ = http_get(DATAMINING_BASE + name + ".csv")
    if status != 200:
        raise RuntimeError(f"download of {name}.csv failed with HTTP {status}")
    return body.decode("utf-8-sig")


def fetch_marketable() -> list[int]:
    status, body, _ = http_get(f"{UNIVERSALIS_BASE}/marketable")
    if status != 200:
        raise RuntimeError(f"Universalis /marketable returned HTTP {status}")
    return [int(x) for x in json.loads(body)]


def fetch_aggregated(scope: str, ids: list[int]) -> dict:
    """One aggregated call for up to MARKET_BATCH ids. Returns the parsed
    body, or {"results": [], "failedItems": ids} on a 404 (unknown scope
    or nothing listed). Retries politely on 429."""
    url = f"{UNIVERSALIS_BASE}/aggregated/{scope}/{','.join(str(i) for i in ids)}"
    for attempt in range(4):
        status, body, headers = http_get(url)
        if status == 200:
            return json.loads(body)
        if status == 404:
            return {"results": [], "failedItems": list(ids)}
        if status == 429:
            wait = headers.get("Retry-After")
            time.sleep(float(wait) if wait and wait.isdigit() else 5 * (attempt + 1))
            continue
        raise RuntimeError(f"Universalis aggregated returned HTTP {status}")
    raise RuntimeError("Universalis kept answering 429; try again later")


# --------------------------------------------------------------------------
# Static data
# --------------------------------------------------------------------------

@dataclass
class Item:
    id: int
    name: str
    category: str
    untradable: bool
    price_low: int
    unique: bool
    can_hq: bool
    # In-game Sort button keys (see #23): ItemSortCategory.Param is the coarse
    # bucket, ItemUICategory.(OrderMajor, OrderMinor) the order inside it,
    # LevelItem the item level.
    sort_param: int = 0
    order_major: int = 0
    order_minor: int = 0
    level_item: int = 0
    equip_slot: int = 0    # Item.EquipSlotCategory: anything above 0 can be worn (gear belongs to bagmess, #41)
    price_mid: int = 0     # Item.PriceMid: what a gil vendor charges for it (#12)
    item_action: int = 0   # Item.ItemAction: what using it does; for a card, which card it is
    stack_size: int = 999


@dataclass
class Recipe:
    id: int
    result_item: int
    craft_type: str
    level: int
    stars: int
    ingredients: list[tuple[int, int]]
    secret_book: str = ""
    secret_book_id: int = 0
    quest: int = 0
    notebook: int = -1
    amount_result: int = 1

    @property
    def job(self) -> str:
        return CRAFT_ABBR.get(self.craft_type, self.craft_type)

    @property
    def level_log(self) -> bool:
        """On a level page of the crafting log, so it has a checkbox."""
        return 0 <= self.notebook < LEVEL_LOG_PAGES


@dataclass
class StaticData:
    items: dict[int, Item]
    recipes: dict[int, Recipe]
    uses: dict[int, list[int]]        # ingredient item id -> recipe ids
    craftable: dict[int, list[int]]   # result item id -> recipe ids

    def item_name(self, item_id: int) -> str:
        it = self.items.get(item_id)
        return it.name if it and it.name else f"item {item_id}"

    def recipe_label(self, recipe_id: int) -> str:
        r = self.recipes[recipe_id]
        return f"{self.item_name(r.result_item)} ({r.job} {r.level})"

    def game_sort_key(self, item_id: int) -> tuple:
        """The order the in-game Sort button produces, as researched on #23:
        ItemSortCategory.Param ascending, then ItemUICategory OrderMajor and
        OrderMinor, item level descending, name, item id."""
        it = self.items.get(item_id)
        if it is None:
            return (10**6, 10**6, 10**6, 0, "", item_id)
        return (it.sort_param, it.order_major, it.order_minor, -it.level_item, it.name.lower(), item_id)


def _to_bool(v: str) -> bool:
    return v.strip().lower() in ("true", "1")


def _to_int(v: str, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def read_sheet(path: Path) -> list[dict[str, str]]:
    """Read a datamining CSV as dicts keyed by column name.

    Handles both header layouts: the current single row of names
    ("#,Name,...") and the older three rows (key indices, names, types).
    """
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        first = next(reader)
        if first and first[0].strip().lower() == "key":
            names = next(reader)
            next(reader)  # type row
        else:
            names = first
        names[0] = "#"
        out = []
        for row in reader:
            if not row:
                continue
            out.append(dict(zip(names, row)))
        return out


SHEET_VERSIONS_FILE = "sheet_versions.json"
PATCH_RECHECK_INTERVAL = 4 * 3600       # retry unchanged patch-day sheets at most every 4 hours
PATCH_RECHECK_WINDOW = 7 * 24 * 3600    # stop rechecking after 7 days if a sheet did not change
_SHEET_REFRESH_FAILED: set[tuple[Path, str]] = set()


def _replace_atomic(src: Path, dst: Path) -> None:
    """Replace dst with src, briefly retrying transient Windows sharing/access errors."""
    for attempt in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if os.name != "nt" or attempt == 7:
                raise
            time.sleep(0.01 * (attempt + 1))


def write_text_atomic(path: Path, text: str) -> None:
    """Write UTF-8 text atomically."""
    _write_atomic(path, text, "w", "utf-8")


def _write_atomic(path: Path, content: str | bytes, mode: str, encoding: str | None = None) -> None:
    """Write through a unique temp file in the same directory and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, mode, encoding=encoding) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        _replace_atomic(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def ensure_sheet_set(
    cache_dir: Path,
    names: Iterable[str],
    refresh: bool = False,
    game_version: str | None = None,
    skip_refresh: Container[str] = (),
    now: float | None = None,
) -> Path:
    """Ensure every named CSV sheet exists in <cache_dir>/csv via atomic temp-then-replace writes.

    When game_version differs from the version recorded for a cached sheet (or no version is recorded
    yet), re-downloads it; if that refresh fails, logs once and keeps all remaining cached sheets for
    this run. On patch day, if a re-downloaded sheet is byte-identical to the cached copy, keeps the
    previous recorded version and rechecks periodically (every 4 hours for up to 7 days) so late
    datamining updates are picked up automatically.
    """
    csv_dir = cache_dir / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    gv = (game_version or "").strip()
    now_ts = time.time() if now is None else now
    versions_path = csv_dir / SHEET_VERSIONS_FILE
    versions = _read_json_cache(versions_path) if gv else {}
    if not isinstance(versions, dict):
        versions = {}
    recheck = versions.get("_recheck")
    if not isinstance(recheck, dict):
        recheck = {}
    dirty = False
    fail_key = (csv_dir.resolve(), gv)

    for name in names:
        path = csv_dir / f"{name}.csv"
        exists = path.exists() and path.stat().st_size > 0
        force = refresh and name not in skip_refresh
        recorded = str(versions.get(name) or "") if gv else ""
        needs_version_refresh = bool(gv and exists and recorded != gv)

        if needs_version_refresh and not force:
            if fail_key in _SHEET_REFRESH_FAILED:
                continue
            pend = recheck.get(name) if isinstance(recheck.get(name), dict) else None
            if pend and pend.get("target") == gv:
                first_checked = float(pend.get("firstChecked", now_ts))
                last_checked = float(pend.get("lastChecked", 0))
                if now_ts - first_checked >= PATCH_RECHECK_WINDOW:
                    versions[name] = gv
                    recheck.pop(name, None)
                    dirty = True
                    continue
                if now_ts - last_checked < PATCH_RECHECK_INTERVAL:
                    continue

        if force or not exists or needs_version_refresh:
            log(f"downloading {name}.csv ...")
            try:
                text = fetch_sheet_text(name)
                old_text = path.read_text(encoding="utf-8", errors="replace") if exists else None
                if old_text != text:
                    write_text_atomic(path, text)
            except Exception as e:
                if needs_version_refresh and not force and exists:
                    log(f"WARNING: could not refresh {name}.csv for game version {gv} ({e}); keeping cached copies")
                    _SHEET_REFRESH_FAILED.add(fail_key)
                    continue
                raise
            if gv:
                if needs_version_refresh and not force and recorded and old_text == text:
                    pend = recheck.get(name) if isinstance(recheck.get(name), dict) else None
                    first_checked = float(pend["firstChecked"]) if (pend and pend.get("target") == gv) else now_ts
                    recheck[name] = {"target": gv, "firstChecked": first_checked, "lastChecked": now_ts}
                else:
                    versions[name] = gv
                    recheck.pop(name, None)
                dirty = True

    if dirty:
        if recheck:
            versions["_recheck"] = recheck
        else:
            versions.pop("_recheck", None)
        _write_json_cache(versions_path, versions)
    return csv_dir


def ensure_sheets(cache_dir: Path, refresh: bool = False, game_version: str | None = None) -> Path:
    """Make sure the eight sheets are in <cache_dir>/csv, downloading any
    that are missing (or all of them with refresh=True or on gameVersion change)."""
    return ensure_sheet_set(cache_dir, SHEETS, refresh=refresh, game_version=game_version)


# --------------------------------------------------------------------------
# Parsed sheets
# --------------------------------------------------------------------------

def _sheets_stamp(csv_dir: Path, sheets: Iterable[str], code: Iterable[str]) -> tuple:
    """Everything a stored parse depends on. The source is in it because a checkout can change how
    a sheet is parsed without changing VERSION; by content, so two copies of one build that share a
    cache do not keep replacing each other's parse."""
    versions = _read_json_cache(csv_dir / SHEET_VERSIONS_FILE)
    if not isinstance(versions, dict):
        versions = {}
    recheck = versions.get("_recheck")
    if not isinstance(recheck, dict):
        recheck = {}

    def on_disk(path: Path) -> tuple[int, int] | None:
        try:
            st = path.stat()
        except FileNotFoundError:
            return None
        return st.st_mtime_ns, st.st_size

    def game_version(name: str) -> tuple[str, str]:
        # A patch day whose sheet has not changed yet is only noted under _recheck.
        pending = recheck.get(name)
        return str(versions.get(name) or ""), str(pending.get("target") or "") if isinstance(pending, dict) else ""

    return (VERSION, tuple(zlib.crc32(Path(name).read_bytes()) for name in code),
            tuple((name, on_disk(csv_dir / f"{name}.csv"), game_version(name)) for name in sheets))


def load_parsed(csv_dir: Path, name: str, sheets: Iterable[str], code: Iterable[str],
                parse: Callable, to_plain: Callable, from_plain: Callable):
    """parse(csv_dir), stored as builtins in <cache_dir>/<name>.pickle so later runs skip the CSVs.
    It is parsed again whenever its stamp differs or the stored copy cannot be read."""
    path = csv_dir.parent / f"{name}.pickle"
    # Taken before parsing: a sheet replaced meanwhile leaves an old stamp, and the next run reparses.
    stamp = _sheets_stamp(csv_dir, sheets, code)
    # Loading allocates hundreds of thousands of objects and no cycles; collecting among them
    # is wasted time.
    collecting = gc.isenabled()
    gc.disable()
    try:
        with open(path, "rb") as f:
            saved_stamp, plain = pickle.load(f)
        if saved_stamp == stamp:
            return from_plain(plain)
    except Exception:   # missing, truncated or from another layout: parse again
        pass
    finally:
        if collecting:
            gc.enable()
    data = parse(csv_dir)
    try:
        _write_atomic(path, pickle.dumps((stamp, to_plain(data)), pickle.HIGHEST_PROTOCOL), "wb")
    except OSError:
        pass
    return data


def rows_of(cls: type, objects: dict) -> dict:
    """A dict of dataclass instances as a dict of field tuples, in field order."""
    get = attrgetter(*(f.name for f in fields(cls)))
    return {key: get(value) for key, value in objects.items()}


def _static_to_plain(data: StaticData) -> tuple:
    return rows_of(Item, data.items), rows_of(Recipe, data.recipes), data.uses, data.craftable


def _static_from_plain(plain: tuple) -> StaticData:
    items, recipes, uses, craftable = plain
    return StaticData(items={k: Item(*v) for k, v in items.items()},
                      recipes={k: Recipe(*v) for k, v in recipes.items()},
                      uses=uses, craftable=craftable)


def load_static(csv_dir: Path) -> StaticData:
    return load_parsed(csv_dir, "static", SHEETS, [__file__],
                       _parse_static, _static_to_plain, _static_from_plain)


def _parse_static(csv_dir: Path) -> StaticData:
    ui_rows = read_sheet(csv_dir / "ItemUICategory.csv")
    categories = {_to_int(r["#"]): r["Name"] for r in ui_rows}
    ui_order = {_to_int(r["#"]): (_to_int(r.get("OrderMajor", "0")), _to_int(r.get("OrderMinor", "0"))) for r in ui_rows}
    sort_params = {_to_int(r["#"]): _to_int(r.get("Param", "0")) for r in read_sheet(csv_dir / "ItemSortCategory.csv")}
    craft_types = {_to_int(r["#"]): r["Name"] for r in read_sheet(csv_dir / "CraftType.csv")}
    books = {_to_int(r["#"]): r["Name"] for r in read_sheet(csv_dir / "SecretRecipeBook.csv")}
    levels = {
        _to_int(r["#"]): (_to_int(r["ClassJobLevel"]), _to_int(r["Stars"]))
        for r in read_sheet(csv_dir / "RecipeLevelTable.csv")
    }

    notebook: dict[int, int] = {}
    for r in read_sheet(csv_dir / "RecipeNotebookList.csv"):
        page = _to_int(r["#"])
        for k, v in r.items():
            if k.startswith("Recipe["):
                rid = _to_int(v, -1)
                if rid > 0:
                    notebook.setdefault(rid, page)

    items: dict[int, Item] = {}
    for r in read_sheet(csv_dir / "Item.csv"):
        iid = _to_int(r["#"])
        if iid <= 0:
            continue
        ui_cat = _to_int(r.get("ItemUICategory", "0"))
        major, minor = ui_order.get(ui_cat, (0, 0))
        items[iid] = Item(
            id=iid,
            name=r.get("Name", ""),
            category=categories.get(ui_cat, ""),
            untradable=_to_bool(r.get("IsUntradable", "False")),
            price_low=_to_int(r.get("PriceLow", "0")),
            unique=_to_bool(r.get("IsUnique", "False")),
            can_hq=_to_bool(r.get("CanBeHq", "False")),
            sort_param=sort_params.get(_to_int(r.get("ItemSortCategory", "0")), 0),
            order_major=major,
            order_minor=minor,
            level_item=_to_int(r.get("LevelItem", "0")),
            equip_slot=_to_int(r.get("EquipSlotCategory", "0")),
            price_mid=_to_int(r.get("PriceMid", "0")),
            item_action=_to_int(r.get("ItemAction", "0")),
            stack_size=_to_int(r.get("StackSize", "999"), 999),
        )

    recipes: dict[int, Recipe] = {}
    uses: dict[int, list[int]] = defaultdict(list)
    craftable: dict[int, list[int]] = defaultdict(list)
    for r in read_sheet(csv_dir / "Recipe.csv"):
        rid = _to_int(r["#"])
        result = _to_int(r.get("ItemResult", "0"))
        if rid <= 0 or result <= 0:
            continue
        ingredients: list[tuple[int, int]] = []
        for i in range(8):
            iid = _to_int(r.get(f"Ingredient[{i}]", "0"), 0)
            amt = _to_int(r.get(f"AmountIngredient[{i}]", "0"), 0)
            if iid > 0 and amt > 0:
                ingredients.append((iid, amt))
        level, stars = levels.get(_to_int(r.get("RecipeLevelTable", "0")), (0, 0))
        rec = Recipe(
            id=rid,
            result_item=result,
            craft_type=craft_types.get(_to_int(r.get("CraftType", "0")), "?"),
            level=level,
            stars=stars,
            ingredients=ingredients,
            secret_book=books.get(_to_int(r.get("SecretRecipeBook", "0")), "") or "",
            secret_book_id=_to_int(r.get("SecretRecipeBook", "0")),
            quest=_to_int(r.get("Quest", "0")),
            notebook=notebook.get(rid, -1),
            amount_result=max(_to_int(r.get("AmountResult", "1"), 1), 1),
        )
        recipes[rid] = rec
        craftable[result].append(rid)
        for iid, _ in ingredients:
            if rid not in uses[iid]:
                uses[iid].append(rid)

    for lst in uses.values():
        lst.sort(key=lambda rid: (recipes[rid].level, recipes[rid].stars, rid))
    return StaticData(items=items, recipes=recipes, uses=dict(uses), craftable=dict(craftable))


# --------------------------------------------------------------------------
# Inventory
# --------------------------------------------------------------------------

@dataclass
class Entry:
    item_id: int
    quantity: int
    hq: bool
    container: str      # e.g. Inventory1, RetainerPage3
    owner: str = ""     # "" for the player, retainer name otherwise
    slot: int = -1      # memory slot within the container, -1 when unknown
    owner_id: int = 0   # retainer id for retainer containers, 0 for the player
    price: int | None = None   # asking price per unit, market listings only

    @property
    def where(self) -> str:
        return f"{self.owner}:{self.container}" if self.owner else self.container


@dataclass
class Inventory:
    entries: list[Entry]
    completed: set[int] | None      # None when completion is unknown
    books: set[int] | None = None   # SecretRecipeBook ids owned; None when unknown
    world: str | None = None
    character: dict = field(default_factory=dict)
    source: str = ""
    written_at: str = ""
    retainers: list[str] = field(default_factory=list)  # names, in dump order
    job_levels: dict[str, int] = field(default_factory=dict)  # "LTW" -> 57, from plugin 0.2.0.0
    unlocks: dict[int, bool] | None = None   # item -> learned, for items that teach something (plugin 0.8.0.0, #12)
    gathered: set[int] | None = None         # GatheringItem row ids gathered, from state.json gatheredItems
    caught_fish: set[int] | None = None      # FishParameter row ids caught, from state.json caughtFish
    retainer_meta: dict[str, dict] = field(default_factory=dict)  # retainer name -> optional metadata (classJob, level, ventureId, ...)
    saddlebag_loaded: bool | None = None  # True/False from plugin 0.11.4.0+, None on older dumps
    game_version: str = ""
    raw: dict = field(default_factory=dict)   # the parsed state.json this was read from


HQ_ID_OFFSET = 1_000_000
COLLECTABLE_ID_OFFSET = 500_000
SADDLEBAG_PREFIXES = ("SaddleBag", "PremiumSaddleBag")
SADDLEBAG_CONTAINERS = ("SaddleBag1", "SaddleBag2", "PremiumSaddleBag1", "PremiumSaddleBag2")
SADDLEBAG_WARNING = "saddlebag was not read in this dump; open it once in game and wait for a fresh write"


def is_saddlebag_container(container: str) -> bool:
    return container.startswith(SADDLEBAG_PREFIXES)


def saddlebag_read_from_state(state: dict) -> bool:
    """Whether the chocobo saddlebag was read in this dump.

    Plugin 0.11.4.0+ writes saddlebagLoaded (true even when the saddlebag is empty). Older dumps
    omit it, so any SaddleBag*/PremiumSaddleBag* entry proves it was read and having none is
    treated as not read.
    """
    errors = set(state.get("errors") or [])
    raw = state.get("saddlebagLoaded")
    if "saddlebagLoaded" not in errors and isinstance(raw, bool):
        return raw
    return any(is_saddlebag_container(str(r.get("container", ""))) for r in (state.get("inventory") or []))


def saddlebag_read(inv: Inventory) -> bool:
    """Whether the chocobo saddlebag was read in this Inventory."""
    if inv.saddlebag_loaded is not None:
        return inv.saddlebag_loaded
    return any(is_saddlebag_container(e.container) for e in inv.entries)


def _entries_from_list(rows: Iterable[dict], owner: str = "", owner_id: int = 0) -> list[Entry]:
    out = []
    for row in rows or []:
        iid = _to_int(str(row.get("itemId", 0)))
        qty = _to_int(str(row.get("quantity", 0)))
        hq = bool(row.get("hq", False))
        # Older plugin builds wrote the game's raw id: +1,000,000 for HQ, +500,000 for collectables.
        if iid >= HQ_ID_OFFSET:
            iid -= HQ_ID_OFFSET
            hq = True
        elif iid >= COLLECTABLE_ID_OFFSET:
            iid -= COLLECTABLE_ID_OFFSET
        if iid <= 0 or qty <= 0:
            continue
        out.append(Entry(
            item_id=iid,
            quantity=qty,
            hq=hq,
            container=str(row.get("container", "?")),
            owner=owner,
            slot=_to_int(str(row.get("slot", -1)), -1),
            owner_id=owner_id,
            price=_to_int(str(row.get("price") or 0)) or None,
        ))
    return out


def load_state(path: Path) -> Inventory:
    with open(path, encoding="utf-8") as f:
        state = json.load(f)
    entries = _entries_from_list(state.get("inventory", []))
    retainers: list[str] = []
    retainer_meta: dict[str, dict] = {}
    for rid, ret in (state.get("retainers") or {}).items():
        name = str(ret.get("name") or f"retainer {rid}")
        retainers.append(name)
        meta: dict = {"id": _to_int(str(rid), 0)}
        for k in ("seenAt", "classJob", "level", "ventureId", "ventureComplete", "marketItemCount", "gil"):
            if k in ret and ret[k] is not None:
                meta[k] = ret[k]
        retainer_meta[name] = meta
        entries.extend(_entries_from_list(ret.get("items", []), owner=name, owner_id=_to_int(str(rid), 0)))
    completed_raw = state.get("completedRecipes")
    completed = {int(x) for x in completed_raw} if completed_raw is not None else None
    books_raw = state.get("unlockedSecretRecipeBooks")
    books = {int(x) for x in books_raw} if books_raw is not None else None
    errors = set(state.get("errors") or [])
    gathered_raw = state.get("gatheredItems")
    gathered = {int(x) for x in gathered_raw} if gathered_raw is not None and "gatheredItems" not in errors else None
    fish_raw = state.get("caughtFish")
    caught_fish = {int(x) for x in fish_raw} if fish_raw is not None and "caughtFish" not in errors else None
    raw_saddle = state.get("saddlebagLoaded")
    saddlebag_loaded = raw_saddle if ("saddlebagLoaded" not in errors and isinstance(raw_saddle, bool)) else None
    character = state.get("character") or {}
    return Inventory(
        entries=entries,
        completed=completed,
        books=books,
        world=character.get("world") or None,
        character=character,
        source=str(path),
        written_at=str(state.get("writtenAt", "")),
        retainers=retainers,
        job_levels={str(k): _to_int(str(v), 0) for k, v in (state.get("jobLevels") or {}).items()},
        unlocks=({_to_int(str(k)): bool(v) for k, v in state["unlockItems"].items()}
                 if "unlockItems" in state and "unlockItems" not in errors else None),
        gathered=gathered,
        caught_fish=caught_fish,
        retainer_meta=retainer_meta,
        saddlebag_loaded=saddlebag_loaded,
        game_version=str(state.get("gameVersion") or "").strip(),
        raw=state,
    )


def load_itemfdr(path: Path) -> Inventory:
    """Saddlebag and retainers only, via tools/itemfdr_parse.py: the file does not hold the main
    bags or the armoury chest. Completion is unknown. The glamour dresser block is skipped (its
    quantities mean nothing)."""
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from tools import itemfdr_parse  # noqa: E402

    entries = []
    retainer_n = 0
    saw_saddlebag = False
    for block in itemfdr_parse.parse(str(path)):
        kind = block.get("kind")
        if kind == "saddlebag":
            container, owner = "SaddleBag", ""
            saw_saddlebag = True
        elif kind == "retainer":
            retainer_n += 1
            container, owner = "RetainerBag", f"retainer{retainer_n}"
        else:
            continue
        for it in block.get("items", []):
            if it.get("qty", 0) <= 0:
                continue
            entries.append(Entry(
                item_id=int(it["id"]),
                quantity=int(it["qty"]),
                hq=bool(it.get("hq")),
                container=container,
                owner=owner,
            ))
    return Inventory(entries=entries, completed=None, source=str(path),
                     saddlebag_loaded=True if saw_saddlebag else None)


def load_completed(path: Path) -> set[int]:
    """Accepts either a bare JSON list of recipe ids or an object with a
    completedRecipes key (the state.json shape)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get("completedRecipes", [])
    return {int(x) for x in data}


@dataclass
class Stack:
    item_id: int
    hq: bool
    quantity: int
    locations: list[str]


def container_matches(entry: Entry, filters: list[str]) -> bool:
    if not filters:
        return True
    where = entry.where.lower()
    cont = entry.container.lower()
    owner = entry.owner.lower()
    for f in filters:
        f = f.lower()
        if cont.startswith(f) or where.startswith(f) or (owner and owner.startswith(f)):
            return True
    return False


def aggregate(entries: Iterable[Entry], filters: list[str] | None = None) -> list[Stack]:
    """Total every (item, hq) across all matching containers."""
    filters = filters or []
    stacks: dict[tuple[int, bool], Stack] = {}
    for e in entries:
        if not container_matches(e, filters):
            continue
        key = (e.item_id, e.hq)
        st = stacks.get(key)
        if st is None:
            st = stacks[key] = Stack(item_id=e.item_id, hq=e.hq, quantity=0, locations=[])
        st.quantity += e.quantity
        if e.where not in st.locations:
            st.locations.append(e.where)
    return list(stacks.values())


# --------------------------------------------------------------------------
# Market
# --------------------------------------------------------------------------

def _read_json_cache(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_json_cache(path: Path, data: dict) -> None:
    write_text_atomic(path, json.dumps(data))


def get_marketable(cache_dir: Path, now: float | None = None) -> set[int]:
    now = now or time.time()
    path = cache_dir / "marketable.json"
    cached = _read_json_cache(path)
    if cached and now - cached.get("fetchedAt", 0) < MARKET_TTL_SECONDS:
        return set(cached["ids"])
    ids = fetch_marketable()
    _write_json_cache(path, {"fetchedAt": now, "ids": ids})
    return set(ids)


def get_world_ids(cache_dir: Path) -> dict[str, int]:
    """World name (lower case) to Universalis world id, to find a world's upload time in an
    aggregated response. Worlds rarely change, so the cache is only refreshed on a miss."""
    path = cache_dir / "worlds.json"
    cached = _read_json_cache(path)
    if cached.get("worlds"):
        return cached["worlds"]
    status, body, _ = http_get(f"{UNIVERSALIS_BASE}/worlds")
    if status != 200:
        raise RuntimeError(f"Universalis /worlds returned HTTP {status}")
    worlds = {str(w["name"]).lower(): int(w["id"]) for w in json.loads(body)}
    _write_json_cache(path, {"fetchedAt": time.time(), "worlds": worlds})
    return worlds


def get_market(cache_dir: Path, scope: str, ids: Iterable[int], now: float | None = None) -> dict[int, dict | None]:
    """Aggregated market data per item id for one world or data center,
    served from a one-hour disk cache and fetched in batches of 100.
    A None value means Universalis had nothing for that id."""
    now = now or time.time()
    ids = sorted(set(int(i) for i in ids))
    path = cache_dir / f"market_{scope.lower()}.json"
    cache = _read_json_cache(path)
    result: dict[int, dict | None] = {}
    stale = []
    for iid in ids:
        c = cache.get(str(iid))
        if c and now - c.get("fetchedAt", 0) < MARKET_TTL_SECONDS:
            result[iid] = c.get("data")
        else:
            stale.append(iid)

    for start in range(0, len(stale), MARKET_BATCH):
        batch = stale[start:start + MARKET_BATCH]
        if start > 0:
            time.sleep(BATCH_SLEEP_SECONDS)
        body = fetch_aggregated(scope, batch)
        got = {int(r["itemId"]): r for r in body.get("results", []) if "itemId" in r}
        for iid in batch:
            data = got.get(iid)
            result[iid] = data
            cache[str(iid)] = {"fetchedAt": now, "data": data}
    if stale:
        _write_json_cache(path, cache)
    return result


def summarise_market(entry: dict | None, hq: bool) -> tuple[int | None, str, float | None]:
    """Pick the min listing and daily velocity for a stack.

    Prefers the HQ block for HQ stacks when it has data, then falls back
    to NQ. Within a block prefers world, then dc, then region (a world
    query returns all three; a data-center query returns dc and region).
    Returns (price, scope_label, velocity).
    """
    if not entry:
        return None, "", None
    blocks = [entry.get("hq") or {}, entry.get("nq") or {}] if hq else [entry.get("nq") or {}]
    for block in blocks:
        listing = block.get("minListing") or {}
        for key, label in (("world", "world"), ("dc", "dc"), ("region", "region")):
            if key in listing and "price" in listing[key]:
                velocity = ((block.get("dailySaleVelocity") or {}).get(key) or {}).get("quantity")
                return int(listing[key]["price"]), label, velocity
    return None, "", None


def market_estimate(entry: dict | None, hq: bool) -> tuple[int | None, str, float | None, str]:
    """summarise_market, but a cheapest listing of TROLL_MIN gil or more that is also more than
    TROLL_FACTOR times the recent sale average is a troll, and the average stands in for it (#43;
    Daniel, 2026-10-01: nine figures, and far above what it sells for, since some items really do
    sell for nine figures). A sub-TROLL_MIN listing of at least OUTLIER_MIN gil and more than
    OUTLIER_FACTOR times the recent sale average keeps its (price, scope) and carries an
    informational outlier note. Returns (price, scope label, velocity, note)."""
    price, scope, velocity = summarise_market(entry, hq)
    if price is None or not entry:
        return price, scope, velocity, ""
    blocks = [entry.get("hq") or {}, entry.get("nq") or {}] if hq else [entry.get("nq") or {}]
    block = next((b for b in blocks if ((b.get("minListing") or {}).get(scope) or {}).get("price") is not None), {})
    averages = block.get("averageSalePrice") or {}
    avg, key = None, scope
    for key in (scope, "world", "dc", "region"):
        cand = (averages.get(key) or {}).get("price")
        if cand and cand > 0:
            avg = cand
            break
    if not avg:
        return price, scope, velocity, ""
    avg_int = max(int(round(avg)), 1)
    if price >= TROLL_MIN and price > TROLL_FACTOR * avg:
        return avg_int, f"avg {key}", velocity, f"cheapest listing {price:,} skipped as a troll (sales average {avg_int:,})"
    if OUTLIER_MIN <= price < TROLL_MIN and price > OUTLIER_FACTOR * avg:
        ratio = int(round(price / avg))
        return price, scope, velocity, f"outlier listing ({ratio:,}x {key} sales average {avg_int:,})"
    return price, scope, velocity, ""


def is_gear(data: StaticData, item_id: int) -> bool:
    """Anything with an equip slot. Gear belongs to bagmess, even when a recipe uses it (#41)."""
    it = data.items.get(item_id)
    return bool(it and it.equip_slot > 0)


def is_consumable(data: StaticData, item_id: int) -> bool:
    """Food and potions: cleanup says nothing about them unless a recipe uses them."""
    it = data.items.get(item_id)
    return bool(it and it.category in CONSUMABLE_CATEGORIES)


def always_kept(data: StaticData, item_id: int) -> bool:
    """Items cleanup never touches (Daniel, 2026-10-01). Fishing tackle: some fish only bite on one
    bait. Dark Matter and Glamour Dispellers: supplies in regular use; how big a working stack to
    keep is its own question (#52), so for now they are simply left alone."""
    it = data.items.get(item_id)
    if not it:
        return False
    return (it.category in ALWAYS_KEEP_CATEGORIES or it.name in ALWAYS_KEEP_ITEMS
            or it.name.endswith(ALWAYS_KEEP_SUFFIXES))


def in_cleanup(data: StaticData, row: dict, also: Container[int] | None = None, listed: bool = False) -> bool:
    """Cleanup's scope: SAFE, not gear, not always kept, and either a recipe ingredient or one of
    `also` (#12): items an NPC sells for gil any time (letting them go costs only gil) and items that
    teach something when used (learned: they can go; not yet: USE). Food and potions no recipe uses
    are out (Daniel, 2026-11-24: no advice on what to eat or drink), except stacks
    already on a market board (`listed`), so that group still matches the board."""
    if row["verdict"] != "SAFE" or is_gear(data, row["itemId"]) or always_kept(data, row["itemId"]):
        return False
    if row["uses"] > 0:
        return True
    if is_consumable(data, row["itemId"]):
        return listed
    return also is not None and row["itemId"] in also


# --------------------------------------------------------------------------
# Analysis
# --------------------------------------------------------------------------

def log_needs(data: StaticData, completed: set[int],
              all_recipes: bool = False) -> dict[int, tuple[int, list[int]]]:
    """Item -> (how many the unfinished crafting log still takes, the open level recipes that take it),
    for one craft of each of those recipes. Steps are included, each rounded up to whole crafts, and
    nothing already held is netted off. Where several recipes make a step, the hungriest counts, so
    the number never falls short of the route the player takes. Crystals are left out: what is held
    of them is not counted. all_recipes counts every recipe, not only the level log's."""
    memo: dict[tuple[int, int], dict[int, int]] = {}

    def used(rec: Recipe, crafts: int, path: frozenset[int]) -> dict[int, int]:
        if (rec.id, crafts) not in memo:
            total: dict[int, int] = defaultdict(int)
            for iid, amount in rec.ingredients:
                units = amount * crafts
                total[iid] += units
                most: dict[int, int] = {}
                for rid in data.craftable.get(iid, []):
                    if rid in path:
                        continue
                    step = data.recipes[rid]
                    times = -(-units // step.amount_result)
                    for i, n in used(step, times, path | {rid}).items():
                        most[i] = max(most.get(i, 0), n)
                for i, n in most.items():
                    total[i] += n
            memo[(rec.id, crafts)] = total
        return memo[(rec.id, crafts)]

    units: dict[int, int] = defaultdict(int)
    recipes: dict[int, list[int]] = defaultdict(list)
    for rec in sorted(data.recipes.values(), key=lambda r: (r.level, r.job, r.id)):
        if (all_recipes or rec.level_log) and rec.id not in completed:
            for iid, n in used(rec, 1, frozenset({rec.id})).items():
                if _is_crystal(data, iid):
                    continue
                units[iid] += n
                recipes[iid].append(rec.id)
    return {iid: (units[iid], recipes[iid]) for iid in units}


def plain_verdict(uses: int, counted: int, open_count: int, completion_known: bool,
                  all_recipes: bool = False) -> str:
    """Why nothing needs an item, in the words a player reads. Empty when something does."""
    if not uses:
        return "no recipe uses it"
    what = "recipe" if all_recipes else "crafting log recipe"
    if not counted:
        return f"no {what} needs it"
    if not completion_known or open_count:
        return ""
    if counted == 1:
        return f"you have made the {what} that needs it"
    return f"you have made all {counted} {what}s that need it"


def analyse(stacks: list[Stack], data: StaticData, completed: set[int] | None,
            market: dict[int, dict | None] | None, marketable: set[int] | None,
            books: set[int] | None = None, ignore_book_gated: bool = False,
            direct_only: bool = False, max_depth: int = 8, all_recipes: bool = False) -> list[dict]:
    """Daniel's rule (2026-09-24, #20): only the level-by-level crafting log counts. An item
    is OPEN while any unfinished level recipe is reachable from it, through any recipe on the
    way, master recipes included; master and special recipes are never targets themselves.
    all_recipes restores the old rule where every recipe counts.

    books: master recipe books the character owns (None = unknown). With all_recipes, a
    recipe that needs a book not in that set is 'gated': listed with the book name, and with
    ignore_book_gated it no longer blocks a SAFE verdict. Level recipes never need a book."""
    def downstream(item_id: int) -> tuple[list[int], dict[int, list[int]]]:
        """Recipes reachable from an item by following what it crafts into, breadth first.
        Returns (recipe ids in discovery order, chain of intermediate item ids per recipe)."""
        seen_items = {item_id}
        order: list[int] = []
        chains: dict[int, list[int]] = {}
        frontier = [(item_id, [])]
        for _ in range(max_depth):
            nxt = []
            for iid, chain in frontier:
                for rid in data.uses.get(iid, []):
                    if rid in chains:
                        continue
                    chains[rid] = chain
                    order.append(rid)
                    result = data.recipes[rid].result_item
                    if result not in seen_items:
                        seen_items.add(result)
                        nxt.append((result, chain + [result]))
            if not nxt:
                break
            frontier = nxt
        return order, chains

    rows = []
    for st in stacks:
        item = data.items.get(st.item_id)
        direct = data.uses.get(st.item_id, [])
        if direct_only:
            uses, chains = list(direct), {rid: [] for rid in direct}
        else:
            uses, chains = downstream(st.item_id)
        counted = uses if all_recipes else [rid for rid in uses if data.recipes[rid].level_log]
        open_ids = [] if completed is None else [rid for rid in counted if rid not in completed]
        done = None if completed is None else len(counted) - len(open_ids)
        def gated(rid: int) -> bool:
            rec = data.recipes[rid]
            return books is not None and rec.secret_book_id != 0 and rec.secret_book_id not in books
        gated_ids = [rid for rid in open_ids if gated(rid)]
        blocking_ids = [rid for rid in open_ids if rid not in gated_ids] if ignore_book_gated else open_ids

        ignored = len(uses) - len(counted)
        if not uses:
            verdict, reason = "SAFE", "no recipes use it, directly or downstream"
        elif not counted:
            verdict, reason = "SAFE", f"no level-log recipe needs it ({ignored} master or special recipes ignored)"
        elif completed is None:
            verdict, reason = "UNKNOWN", f"{len(counted)} recipes use it; completion data missing"
        elif not blocking_ids:
            verdict = "SAFE"
            what = "recipes" if all_recipes else "level-log recipes"
            reason = (f"all {len(counted)} {what} done" if not open_ids else
                      f"{len(gated_ids)} open recipes all need master books not owned")
            if not open_ids and ignored:
                reason += f" ({ignored} master or special recipes ignored)"
        else:
            lowest = data.recipes[blocking_ids[0]]
            verdict = "OPEN"
            reason = (f"{len(open_ids)} of {len(counted)} open; lowest is "
                      f"{data.item_name(lowest.result_item)} ({lowest.job} {lowest.level})")
            if gated_ids:
                reason += f"; {len(gated_ids)} need a master book not owned"

        examples_src = counted if completed is None else ([rid for rid in open_ids if rid not in gated_ids] + gated_ids)
        def label(rid: int) -> str:
            via = chains.get(rid) or []
            prefix = ("via " + " > ".join(data.item_name(i) for i in via) + ": ") if via else ""
            return prefix + data.recipe_label(rid) + (f" [needs {data.recipes[rid].secret_book}]" if rid in gated_ids else "")
        examples = [label(rid) for rid in examples_src[:3]]

        is_marketable = None if marketable is None else st.item_id in marketable
        price, scope, velocity, market_note = (market_estimate((market or {}).get(st.item_id), st.hq) if market
                                               else (None, "", None, ""))

        rows.append({
            "itemId": st.item_id,
            "name": data.item_name(st.item_id),
            "quantity": st.quantity,
            "hq": st.hq,
            "category": item.category if item else "",
            "locations": st.locations,
            "craftable": st.item_id in data.craftable,
            "uses": len(uses),
            "logUses": len(counted),
            "directUses": len(direct),
            "downstreamUses": len(uses) - len(direct),
            "done": done,
            "open": None if completed is None else len(open_ids),
            "gated": None if completed is None or books is None else len(gated_ids),
            "openExamples": examples,
            "recipes": [
                {
                    "recipeId": rid,
                    "result": data.item_name(data.recipes[rid].result_item),
                    "job": data.recipes[rid].job,
                    "level": data.recipes[rid].level,
                    "stars": data.recipes[rid].stars,
                    "done": None if completed is None else rid in completed,
                    "levelLog": data.recipes[rid].level_log,
                    "secretBook": data.recipes[rid].secret_book,
                    "bookOwned": None if books is None or data.recipes[rid].secret_book_id == 0 else data.recipes[rid].secret_book_id in books,
                    "quest": data.recipes[rid].quest,
                    "via": [data.item_name(i) for i in (chains.get(rid) or [])],
                }
                for rid in uses
            ],
            "vendorPrice": item.price_low if item else None,
            "untradable": item.untradable if item else None,
            "unique": item.unique if item else None,
            "marketable": is_marketable,
            "marketMin": price,
            "marketScope": scope,
            "marketNote": market_note,
            "dailyVelocity": velocity,
            "verdict": verdict,
            "reason": reason,
            "plainReason": plain_verdict(len(uses), len(counted), len(open_ids), completed is not None,
                                         all_recipes),
        })

    def sort_key(r: dict):
        # Most safe first: verdict rank, then fewer uses / fewer open
        # recipes, then name. Within SAFE, "nothing uses it" beats
        # "everything done" only via the uses count.
        return (RANK[r["verdict"]], r["open"] or 0, r["uses"], r["name"].lower(), r["hq"])

    rows.sort(key=sort_key)
    return rows


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

COLUMNS = [
    ("item", "name", 34),
    ("qty", "quantity", 5),
    ("hq", "hq", 2),
    ("category", "category", 18),
    ("where", "locations", 22),
    ("uses", "uses", 4),
    ("down", "downstreamUses", 4),
    ("log", "logUses", 4),
    ("done", "done", 7),
    ("gated", "gated", 5),
    ("open recipe examples", "openExamples", 78),
    ("vendor", "vendorPrice", 6),
    ("market min", "market", 24),
    ("velocity", "dailyVelocity", 8),
    ("verdict", "verdict", 7),
]


def _short_location(loc: str) -> str:
    owner, _, cont = loc.rpartition(":")
    cont = (cont.replace("Inventory", "Bag").replace("PremiumSaddleBag", "PSaddle")
            .replace("SaddleBag", "Saddle").replace("RetainerBag", "").replace("RetainerPage", "p"))
    return f"{owner}:{cont}".strip(":") if owner else cont


def _cell(row: dict, key: str) -> str:
    v = row.get(key)
    if key == "locations":
        return ", ".join(dict.fromkeys(_short_location(str(x)) for x in (v or [])))
    if key == "hq":
        return "HQ" if v else ""
    if key == "done":
        return "unknown" if v is None else str(v)
    if key == "openExamples":
        return "; ".join(v) if v else ""
    if key == "market":
        if row.get("marketable") is False:
            return "n/a"
        if row.get("marketMin") is None:
            return "-"
        return f"{row['marketMin']:,} {row.get('marketScope', '')}".strip()
    if key == "dailyVelocity":
        return "-" if v is None else f"{v:.1f}"
    if v is None:
        return "-"
    return str(v)


def _fit(s: str, width: int) -> str:
    if len(s) <= width:
        return s
    return s[: max(width - 1, 1)] + "~"


def format_table(rows: list[dict]) -> str:
    widths = []
    for header, key, cap in COLUMNS:
        w = max([len(header)] + [len(_cell(r, key)) for r in rows])
        widths.append(min(w, cap))
    lines = []
    lines.append("  ".join(_fit(h, w).ljust(w) for (h, _, _), w in zip(COLUMNS, widths)))
    lines.append("  ".join("-" * w for w in widths))
    for r in rows:
        cells = []
        for (_, key, _), w in zip(COLUMNS, widths):
            text = _fit(_cell(r, key), w)
            right = key in ("quantity", "uses", "logUses", "done", "vendorPrice", "market", "dailyVelocity")
            cells.append(text.rjust(w) if right else text.ljust(w))
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def write_json(path: Path, rows: list[dict], meta: dict) -> None:
    write_json_file(path, {"meta": meta, "items": rows})


CSV_FIELDS = ["itemId", "name", "quantity", "hq", "category", "locations", "craftable", "uses", "logUses", "directUses", "downstreamUses", "done", "gated",
              "open", "openExamples", "vendorPrice", "untradable", "marketable", "marketMin",
              "marketScope", "dailyVelocity", "verdict", "reason"]


def write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            out = dict(r)
            out["locations"] = "; ".join(r["locations"])
            out["openExamples"] = "; ".join(r["openExamples"])
            w.writerow(out)


# --------------------------------------------------------------------------
# Cleanup mode (#22): bags + saddlebag + retainers, SAFE ingredients only,
# grouped by container owner and ordered like the in-game Sort button.
# --------------------------------------------------------------------------

BAGS_GROUP = "Bags"
SADDLE_GROUP = "Saddlebag"
LISTED_GROUP = "Already listed on market boards"
DEFAULT_THRESHOLD = 100       # the 2026-09-19 rule's per-unit threshold, now only with --threshold (#43)
STACK_MULTIPLIER = 10          # a stack worth 10x the per-unit threshold is worth listing
TROLL_MIN = 100_000_000        # a troll listing is in nine figures (Daniel, 2026-10-01)...
TROLL_FACTOR = 10              # ...and more than 10x the sale average: some items really sell for nine figures
OUTLIER_MIN = 10_000           # five-figure floor avoids flagging noisy swings on cheap items
OUTLIER_FACTOR = TROLL_FACTOR
LISTING_MAX = 99               # a market listing holds at most this many
CHEAP_UNIT = 100               # gil: below this, part of a stack over LISTING_MAX is not worth a market slot
CARD_CATEGORY = "Triple Triad Card"
CARD_SHEETS = ["ItemAction", "TripleTriadCardResident"]
TOPSOIL_SUFFIX = " Topsoil"
FURNISHING_CATEGORIES = {"Furnishing", "Outdoor Furnishing", "Table", "Tabletop", "Wall-mounted", "Rug",
                         "Ceiling Light", "Interior Wall", "Flooring", "Painting", "Roof", "Exterior Wall", "Window",
                         "Door", "Roof Decoration", "Exterior Wall Decoration", "Placard", "Fence"}
KEEP_KINDS = ("furnishings", "topsoil")
CONSUMABLE_CATEGORIES = {"Meal", "Medicine"}
ALWAYS_KEEP_CATEGORIES = {"Fishing Tackle"}
MARKET_TAX = 0.05            # the market board keeps 5% of a sale
REBUY_MAX_LOSS = 1_000       # #12: rebuyable counts when buying one back costs at most this much more than selling it earned
ALWAYS_KEEP_ITEMS = {"Glamour Dispeller"}
ALWAYS_KEEP_SUFFIXES = ("Dark Matter",)   # Grade 1 to Grade 8 Dark Matter
DEFAULT_KEEP = user_file("keep.json")
STALE_MINUTES = 10


def cleanup_group(entry: Entry) -> tuple[str, bool] | None:
    """Which cleanup group an entry belongs to, and whether it sits on a
    market board. None for containers cleanup ignores (armoury, crystals,
    currency, key items, retainer gil and equipment)."""
    c = entry.container
    if c.startswith("Inventory"):
        return BAGS_GROUP, False
    if c.startswith("SaddleBag") or c.startswith("PremiumSaddleBag"):
        return SADDLE_GROUP, False
    if c.startswith("RetainerPage") or c == "RetainerBag":
        return entry.owner or "retainer", False
    if c == "RetainerMarket":
        return entry.owner or "retainer", True
    return None


@dataclass
class CleanupStack(Stack):
    group: str = ""
    market_quantity: int = 0    # units of this stack sitting on the group's retainer market board
    positions: list[tuple[str, int, int]] = field(default_factory=list)  # (container, slot, retainer id) per memory stack


def group_for_cleanup(entries: Iterable[Entry], retainer_order: list[str] | None = None) -> list[tuple[str, list[CleanupStack]]]:
    """Split entries into ordered groups: Bags, Saddlebag, each retainer, then
    the stacks that exist only on a retainer's market board.

    Within a retainer, a stack that is both in the bag and on the board stays
    in the retainer group with market_quantity set; a stack that is only on
    the board moves to the listed group (keyed by retainer so two retainers
    listing the same item stay separate rows).
    """
    by_group: dict[str, dict[tuple[int, bool], CleanupStack]] = defaultdict(dict)
    for e in entries:
        g = cleanup_group(e)
        if g is None:
            continue
        group, on_board = g
        key = (e.item_id, e.hq)
        st = by_group[group].get(key)
        if st is None:
            st = by_group[group][key] = CleanupStack(item_id=e.item_id, hq=e.hq, quantity=0, locations=[], group=group)
        if on_board:
            st.market_quantity += e.quantity
        else:
            st.quantity += e.quantity
            if e.slot >= 0:
                st.positions.append((e.container, e.slot, e.owner_id))
        if e.where not in st.locations:
            st.locations.append(e.where)

    retainer_names = [n for n in (retainer_order or []) if n in by_group]
    retainer_names += [n for n in by_group if n not in (BAGS_GROUP, SADDLE_GROUP) and n not in retainer_names]

    out: list[tuple[str, list[CleanupStack]]] = []
    listed: list[CleanupStack] = []
    for name in [BAGS_GROUP, SADDLE_GROUP] + retainer_names:
        stacks = list(by_group.get(name, {}).values())
        keep = []
        for st in stacks:
            if st.quantity == 0 and st.market_quantity > 0:
                st.quantity, st.market_quantity, st.group = st.market_quantity, 0, LISTED_GROUP
                listed.append(st)
            else:
                keep.append(st)
        if keep:
            out.append((name, keep))
    if listed:
        out.append((LISTED_GROUP, listed))
    return out


SELL_ACTIONS = ("LIST", "VENDOR", "DISCARD")


def cleanup_action(vendor_price: int | None, market_min: int | None, quantity: int,
                   untradable: bool | None, threshold: int | None = None,
                   marketable: bool | None = None) -> str:
    """Daniel's rule since 2026-09-27 (#43), the same as bagmess: LIST whenever the market board
    takes the item, whatever the price; VENDOR only when it cannot be listed and a vendor pays;
    DISCARD when nobody takes it. marketable None means unknown (--no-market): anything tradable
    is LIST then.

    With a threshold, the 2026-09-19 rule instead: LIST when the unit price clears it or the whole
    stack clears ten times it, VENDOR whenever the vendor pays anything, DISCARD otherwise."""
    vendor = vendor_price or 0
    if threshold is None:
        if not untradable and marketable is not False:
            return "LIST"
    elif market_min is not None and not untradable:
        if market_min >= threshold or market_min * quantity >= STACK_MULTIPLIER * threshold:
            return "LIST"
    if vendor > 0:
        return "VENDOR"
    return "DISCARD"


def parse_written_at(value: str) -> datetime | None:
    """writtenAt as the plugin writes it (ISO 8601 with Z or an offset)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_age(then: datetime, now: datetime) -> str:
    """Format an elapsed age as minutes under an hour, hours under a day, then days (#5)."""
    minutes = max(int((now - then).total_seconds() // 60), 0)
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 24:
        unit = "hour" if hours == 1 else "hours"
        return f"{hours} {unit} ago"
    days = hours // 24
    unit = "day" if days == 1 else "days"
    return f"{days} {unit} ago"


def safe_ingredient_ids(groups: list[tuple[str, list[CleanupStack]]], data: StaticData,
                        completed: set[int] | None, books: set[int] | None, all_recipes: bool = False,
                        also: Container[int] | None = None, listed: bool = False) -> set[int]:
    """Item ids in the groups that cleanup will show (in_cleanup, #41): SAFE, not gear, and a
    recipe ingredient (or one of `also`); with `listed`, the ids the listed group shows. The
    verdict depends only on the item, so one pass over the distinct ids is enough (and keeps
    the market query small)."""
    ids = {s.item_id for _, stacks in groups for s in stacks}
    probe = [Stack(item_id=i, hq=False, quantity=1, locations=[]) for i in sorted(ids)]
    rows = analyse(probe, data, completed, None, None, books=books, all_recipes=all_recipes)
    return {r["itemId"] for r in rows if in_cleanup(data, r, also, listed)}


def load_display_order(path: Path | None):
    """Parse ITEMODR.DAT (tools/itemodr_parse.py) or return None when absent."""
    if path is None:
        return None
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from tools import itemodr_parse  # noqa: E402
    return itemodr_parse.DisplayOrder(itemodr_parse.parse(str(path)))


def default_itemodr_path() -> Path | None:
    """The character folder's ITEMODR.DAT, when exactly one character folder exists."""
    base = Path.home() / "Documents" / "My Games" / "FINAL FANTASY XIV - A Realm Reborn"
    folders = sorted(base.glob("FFXIV_CHR*")) if base.exists() else []
    if len(folders) != 1:
        return None
    candidate = folders[0] / "ITEMODR.DAT"
    return candidate if candidate.exists() else None


def screen_positions(stack: "CleanupStack", order) -> list[str]:
    """Render on-screen positions for a stack: 't2:14' for bag tab 2 slot 14, 'L5'/'R5' for the
    saddlebag pages, 't1R:6' for retainers. The retainer window shows two 35-slot pages side by
    side on each tab, so page 2 is tab 1, right grid (verified 13 of 13 on 2026-09-29, #21)."""
    if order is None:
        return []
    out: list[str] = []
    for container, slot, owner_id in stack.positions:
        try:
            pos = order.lookup(container, slot, retainer_id=owner_id or None)
        except Exception:
            pos = None
        if pos is None:
            continue
        reading = pos.readings[0]
        if pos.owner == "Player":
            text = f"t{reading.tab}:{reading.slot}"
        elif pos.owner in ("SaddleBag", "PremiumSaddlebag"):
            text = ("L" if reading.tab == 1 else "R") + str(reading.slot)
            if pos.owner == "PremiumSaddlebag":
                text = "P" + text
        elif pos.retainer_id:
            side = "L" if reading.tab % 2 else "R"
            text = f"t{(reading.tab + 1) // 2}{side}:{reading.slot}"
        else:
            text = f"#{pos.display_index + 1}"
        if text not in out:
            out.append(text)
    return out


def cleanup_rows(groups: list[tuple[str, list[CleanupStack]]], data: StaticData, completed: set[int] | None,
                 market: dict[int, dict | None] | None, marketable: set[int] | None,
                 books: set[int] | None, threshold: int | None, order=None,
                 all_recipes: bool = False, crafts: dict[int, dict] | None = None,
                 held_back: dict[int, dict] | None = None,
                 rebuy: dict | None = None,
                 unlocks: dict[int, bool] | None = None,
                 cards: dict[int, int | None] | None = None,
                 unused: Container[int] = (),
                 proof: Callable[[int], str] | None = None,
                 spare: Container[int] = ()) -> list[tuple[str, list[dict]]]:
    """Run the verdict pass per group, keep SAFE ingredients and doable crafts, add the action
    column and order each group the way the game's Sort button would. A doable craft is CRAFT
    whatever its verdict (#20); stacks already on a market board are never CRAFT. rebuy maps an
    item to the cheapest NPC that sells it for gil any time (#12); those items are in scope too.
    unused are items no recipe uses that are shown whatever they cost to buy back. proof turns a sale
    nothing proves into ASK, keeping the action as `route`; spare are items an amount rule lets go."""
    crafts = crafts or {}
    rebuy = rebuy or {}
    unlocks = unlocks or {}
    cards = cards or {}
    also = set(rebuy) | set(unlocks) | set(unused)
    held_back = held_back or {}
    out = []
    for name, stacks in groups:
        rows = analyse(stacks, data, completed, market, marketable, books=books, all_recipes=all_recipes)
        by_key = {(s.item_id, s.hq): s for s in stacks}
        kept = []
        for r in rows:
            craft = crafts.get(r["itemId"]) if name != LISTED_GROUP else None
            if craft is None and not in_cleanup(data, r, also, listed=name == LISTED_GROUP):
                continue
            # Stacks already on a board stay shown whatever the rule says: the list should match the board.
            only_rebuyable = (name != LISTED_GROUP and craft is None and r["uses"] == 0
                              and r["itemId"] not in unlocks and r["itemId"] not in unused)
            if only_rebuyable and not cheap_round_trip(rebuy.get(r["itemId"]), r["marketMin"], r["hq"]):
                continue   # its only reason to go was being rebuyable, and here it is not (HQ, or dear to buy back)
            st = by_key[(r["itemId"], r["hq"])]
            r["group"] = name
            r["marketQuantity"] = st.market_quantity
            r["stackValue"] = None if r["marketMin"] is None else r["marketMin"] * r["quantity"]
            r["action"] = "CRAFT" if craft else cleanup_action(r["vendorPrice"], r["marketMin"], r["quantity"],
                                                               r["untradable"], threshold, r["marketable"])
            back = held_back.get(r["itemId"])
            r["notes"] = craft_note(craft) if craft else (f"not crafted: {keep_reason(back)}" if back else "")
            learned = unlocks.get(r["itemId"]) if not craft else None
            if learned is False:
                r["action"], r["notes"] = "USE", "not learned yet: use it to learn it"
            elif learned:
                r["notes"] = "; ".join(n for n in (r["notes"], "already learned") if n)
                if r["action"] == "DISCARD" and r["itemId"] in cards:
                    mgp = cards[r["itemId"]]
                    if mgp is None:
                        r["action"] = "KEEP"
                        r["notes"] += "; its MGP value could not be checked"
                    elif mgp > 0:
                        r["action"], r["mgp"] = "VENDOR", mgp
                        r["notes"] += f"; sell to the Triple Triad Trader for {mgp:,} MGP"
            typical = rebuy.get(r["itemId"]) if r["action"] != "CRAFT" and not r["hq"] else None
            if typical is not None:
                seller, count = typical
                where = f" ({seller.place})" if seller.place else ""
                more = f" and {count - 1} other vendor{'s' if count > 2 else ''}" if count > 1 else ""
                note = f"rebuy for {seller.price:,} gil from {seller.npc}{where}{more}"
                r["notes"] = "; ".join(n for n in (r["notes"], note) if n)
            if (proof and name != LISTED_GROUP and r["action"] in SELL_ACTIONS and r["itemId"] not in spare
                    and not proof(r["itemId"])):
                r["route"], r["action"] = r["action"], "ASK"
            if r.get("marketNote"):
                r["notes"] = "; ".join(n for n in (r["notes"], r["marketNote"]) if n)
            r["positions"] = screen_positions(st, order)
            kept.append(r)
        kept.sort(key=lambda r: (data.game_sort_key(r["itemId"]), not r["hq"]))
        if kept:
            out.append((name, kept))
    return out


CLEANUP_COLUMNS = [
    ("item", "name", 34),
    ("qty", "quantity", 5),
    ("hq", "hq", 2),
    ("where", "where", 26),
    ("vendor", "vendorPrice", 6),
    ("market min", "market", 24),
    ("stack value", "stackValue", 11),
    ("action", "action", 7),
    ("notes", "notes", 160),
]


def _cleanup_where(row: dict) -> str:
    g = row["group"]
    if g == BAGS_GROUP:
        base = "Bag"
    elif g == SADDLE_GROUP:
        base = "Saddle"
    elif g == LISTED_GROUP:
        base = row["locations"][0].rpartition(":")[0] if row["locations"] else ""
    else:
        base = g
    if row.get("positions"):
        base += " " + ",".join(row["positions"])
    if row.get("marketQuantity"):
        base += f", {row['marketQuantity']} on board"
    return base


def _cleanup_cell(row: dict, key: str) -> str:
    if key == "where":
        return _cleanup_where(row)
    if key == "stackValue":
        v = row.get("stackValue")
        return "-" if v is None else f"{v:,}"
    if key == "notes":
        return row.get("notes", "")
    return _cell(row, key)


def format_cleanup_group(rows: list[dict]) -> str:
    widths = []
    for header, key, cap in CLEANUP_COLUMNS:
        w = max([len(header)] + [len(_cleanup_cell(r, key)) for r in rows])
        widths.append(min(w, cap))
    lines = ["  ".join(_fit(h, w).ljust(w) for (h, _, _), w in zip(CLEANUP_COLUMNS, widths)),
             "  ".join("-" * w for w in widths)]
    for r in rows:
        cells = []
        for (_, key, _), w in zip(CLEANUP_COLUMNS, widths):
            text = _fit(_cleanup_cell(r, key), w)
            right = key in ("quantity", "vendorPrice", "market", "stackValue")
            cells.append(text.rjust(w) if right else text.ljust(w))
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def cleanup_header(inv: Inventory, scope: str | None, threshold: int | None, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    lines = []
    written = parse_written_at(inv.written_at)
    age_min = None if written is None else int((now - written).total_seconds() // 60)
    who = inv.character.get("name") if inv.character else None
    first = "cleanup: " + (f"state.json written {age_min} min ago ({inv.written_at})" if age_min is not None
                          else f"state.json age unknown (writtenAt={inv.written_at!r})")
    if who:
        first += f"; {who} @ {inv.world}"
    lines.append(first)
    saddle = sorted({e.container for e in inv.entries if cleanup_group(e) == (SADDLE_GROUP, False)})
    saddle_label = ", ".join(saddle) if saddle else ("empty" if saddlebag_read(inv) else "not read")
    lines.append("retainers in dump: " + (", ".join(inv.retainers) if inv.retainers else "none")
                 + "; saddlebag: " + saddle_label)
    done = "completion unknown" if inv.completed is None else f"{len(inv.completed)} recipes completed"
    if threshold is None:
        rule = "LIST whenever the market board takes it, VENDOR only when it cannot be listed"
    else:
        rule = (f"threshold {threshold:,} gil/unit "
                f"(LIST at >= {threshold:,}/unit or stack >= {STACK_MULTIPLIER * threshold:,})")
    lines.append(f"{done}; prices: {scope or 'off'}; {rule}")
    warnings = []
    if age_min is None:
        warnings.append("cannot tell how old the dump is")
    elif age_min > STALE_MINUTES:
        warnings.append(f"dump is {age_min} min old")
    if inv.completed is not None and not inv.job_levels:
        warnings.append("no job levels in the dump (plugin older than 0.2.0.0?), so no CRAFT actions")
    if not saddlebag_read(inv):
        warnings.append(SADDLEBAG_WARNING)
    if warnings:
        lines.append("WARNING: " + "; ".join(warnings))
    lines.append("CRAFT: take it to your bags (crafting only uses the bags), craft it, then run this again")
    return lines


def cleanup_footer(groups: list[tuple[str, list[dict]]], crafts: dict[int, dict] | None = None,
                   kept: list[dict] | None = None) -> str:
    counts: dict[str, int] = defaultdict(int)
    list_value = 0
    listed = 0
    for name, rows in groups:
        if name == LISTED_GROUP:
            listed += len(rows)
            continue
        for r in rows:
            counts[r["action"]] += 1
            if r["action"] == "LIST" and r["stackValue"]:
                list_value += r["stackValue"]
    parts = [f"{k} {counts[k]}" for k in ("CRAFT", "LIST", "VENDOR", "DISCARD", "USE", "KEEP", "ASK") if counts[k]]
    line = "actions: " + (", ".join(parts) if parts else "nothing to do")
    line += f"; LIST stack value {list_value:,} gil"
    if listed:
        line += f"; already listed: {listed} stacks"
    shown = {r["itemId"] for _, rows in groups for r in rows if r["action"] == "CRAFT"}
    done_crafts = [c for i, c in (crafts or {}).items() if i in shown]
    if done_crafts:
        freed = sum(c["slotsFreed"] for c in done_crafts)
        space = f"free {freed} slots" if freed >= 0 else f"need {-freed} more slots"
        line += (f"\ncrafts {space} and tick "
                 f"{sum(1 for c in done_crafts if c['section'] == CHECKBOX_SECTION)} new checkboxes")
    if kept:
        names: dict[str, int] = defaultdict(int)
        for r in kept:
            names[r["name"] + (" HQ" if r["hq"] else "")] += r["quantity"]
        line += "\nkept: " + ", ".join(f"{n} x{q}" for n, q in names.items())
        line += f'\nstop keeping one: {command("cleanup unkeep")} "ITEM NAME"'
    if any(p.endswith("*") for _, rows in groups for r in rows for p in r.get("positions", [])):
        line += "\n* retainer tab:slot assumes 35 per tab (unverified, #23); bag t:slot and saddlebag L/R are verified"
    return line


CLEANUP_CSV_FIELDS = ["group", "itemId", "name", "quantity", "hq", "marketQuantity", "where", "category", "uses",
                      "vendorPrice", "untradable", "marketable", "marketMin", "marketScope", "dailyVelocity",
                      "stackValue", "action", "notes"]


def write_cleanup_csv(path: Path, groups: list[tuple[str, list[dict]]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CLEANUP_CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for _, rows in groups:
            for r in rows:
                w.writerow(dict(r, where=_cleanup_where(r)))


CLEANUP_DESCRIPTION = """Cleanup mode: one action per stack in bags, saddlebag and retainers, grouped by who
holds it, in the game's Sort order. It covers recipe ingredients nothing still needs; food and
potions only when a recipe uses them; gear is bagmess's.

actions:
  CRAFT    a single-purpose material you can process now (take it to your bags first)
  LIST     the market board takes it, whatever the price
  VENDOR   the board refuses it and a vendor pays
  DISCARD  nobody takes it
  USE      it teaches something you have not learned yet: use it to learn it
  KEEP     a cheap stack over 99: a listing holds 99, so it is not worth a market slot

Keep an item off the list:   {cmd} cleanup keep "ITEM NAME"
Keep that much of it:        {cmd} cleanup keep "ITEM NAME" --stacks 3 [--of 99]
Keep a kind:                 {cmd} cleanup keep furnishings|topsoil
Stop keeping it:             {cmd} cleanup unkeep "ITEM NAME"
See what you keep:           {cmd} cleanup keep list"""

PLAN_DESCRIPTION = """Plan: the cleanup list as a numbered checklist for one session, checking bag space (140) at
every step: 1. sell VENDOR and DISCARD stacks from your bags, 2. deposit, only when the bags
would not fit the withdrawals and the venture rewards (2 stacks per retainer, which land in the
bags), and only where the storage layout puts each kind of item (asking when that place is full),
3. withdraw what the crafts need, 4. craft, by crafter, new checkboxes first, 5. run cleanup
again for the selling pass. Warns when the bags cannot take the venture rewards yet. Takes the
same options as cleanup, plus --layout and --ventures and without --csv."""

VERDICTS_DESCRIPTION = """Verdicts: write cleanup's advice for materials and bagmess's for gear to verdicts.json, which the
plugin reads to show one line when you hover an item in game. It takes cleanup's options; --out (or
--verdicts PATH) chooses where verdicts.json goes. --json writes a copy of it; --csv writes cleanup's
material rows only, without gear."""


def build_cleanup_parser(name: str = "cleanup") -> argparse.ArgumentParser:
    plan = name == "plan"
    verdicts = name == "verdicts"
    descriptions = {"cleanup": CLEANUP_DESCRIPTION.format(cmd=command_prefix()), "plan": PLAN_DESCRIPTION,
                    "verdicts": VERDICTS_DESCRIPTION}
    p = argparse.ArgumentParser(
        prog=command(name),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=descriptions[name],
    )
    p.add_argument("--itemodr", type=Path, default=None,
                   help="ITEMODR.DAT for on-screen positions (default: the single character folder's file)")
    p.add_argument("--no-positions", action="store_true", help="do not read ITEMODR.DAT")
    p.add_argument("--state", type=Path, default=None,
                   help="InventoryAdvisor state.json (default: %%APPDATA%%\\XIVLauncher\\pluginConfigs\\InventoryAdvisor\\state.json)")
    p.add_argument("--threshold", type=int, default=None,
                   help="the old rule (2026-09-19): LIST only at this many gil per unit, or a stack worth "
                        f"{STACK_MULTIPLIER}x it, VENDOR otherwise. Default: LIST whenever the board takes it")
    p.add_argument("--keep-file", type=Path, default=None,
                   help=f"items you keep, set with the cleanup keep command (default: {DEFAULT_KEEP})")
    p.add_argument("--world", default=None, help="world or data center for prices (default: the character's world)")
    p.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR,
                   help=f"where sheets and market responses are cached (default: {DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true", help="re-download the datamining sheets")
    p.add_argument("--no-market", action="store_true", help="skip Universalis (no prices; anything tradable is LIST)")
    p.add_argument("--all-recipes", action="store_true",
                   help="old rule: every recipe counts, not just the level-by-level crafting log")
    p.add_argument("--no-shops", action="store_true",
                   help="leave out items an NPC sells for gil (#12); skips the shop sheets")
    p.add_argument("--json", type=Path, default=None,
                   help="also write the plan as JSON" if plan else
                        "also write a copy of verdicts.json here" if verdicts else "also write the grouped result as JSON")
    if plan:
        p.add_argument("--layout", type=Path, default=None,
                       help=f"the storage layout: which kind of item goes where (#13). Default: {DEFAULT_LAYOUT}, "
                            f"or the advisor's own {SEED_LAYOUT.name} while that does not exist")
        p.add_argument("--ventures", type=int, default=None, metavar="N",
                       help=f"bag slots to keep free for venture rewards, which land in the bags (#14). "
                            f"Default: {VENTURE_STACKS_PER_RETAINER} per retainer; 0 when no venture is out")
    else:
        p.add_argument("--csv", type=Path, default=None,
                       help="also write cleanup's material rows as CSV (no gear)" if verdicts else "also write the rows as CSV")
        p.add_argument("--verdicts", nargs="?", const="", default=None,
                       help="where to write verdicts.json, as --out does" if verdicts else
                            "also write verdicts.json atomically (default: plugin config folder)")
        p.add_argument("--answers", type=Path, default=None,
                       help="glamour answers for the gear lines in verdicts.json (default: bagmess's)")
    p.add_argument("--no-table", action="store_true", help="do not print to stdout")
    return p


def cheap_round_trip(typical: tuple | None, market_min: int | None, hq: bool) -> bool:
    """Whether letting a stack go is cheap because it can be bought back (#12). Vendors sell normal
    quality only, so an HQ stack never is. Otherwise buying one back may cost at most REBUY_MAX_LOSS
    more than selling one earns after the market tax; with no market price, the vendor price itself
    may be at most that (Flawless Band: rebuy 30,000, sells for 999, so it stays)."""
    if typical is None or hq:
        return False
    price = typical[0].price
    earned = market_min * (1 - MARKET_TAX) if market_min else 0
    return price - earned <= REBUY_MAX_LOSS


def rebuyable_items(groups: list[tuple[str, list[CleanupStack]]], data: StaticData, cache_dir: Path,
                    refresh: bool = False, game_version: str | None = None) -> dict:
    """Item id -> the cheapest NPC that sells it for gil with no quest, achievement or event lock
    (#12), for the items in the groups. Empty, with a note, when the shop sheets cannot be had."""
    try:
        try:
            from advisor import shops
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import shops  # type: ignore[no-redef]
        index = shops.load_shops_cached(cache_dir, {k: v.price_mid for k, v in data.items.items()},
                                        refresh, game_version=game_version)
    except Exception as e:  # a failed download should not kill the list
        log(f"shop data unavailable ({e}); rebuyable items left out")
        return {}
    ids = {s.item_id for _, stacks in groups for s in stacks}
    return {i: typical for i in ids if (typical := index.typical_seller(i))}


def card_values(cache_dir: Path, data: StaticData, item_ids: Iterable[int], refresh: bool = False,
                game_version: str | None = None) -> dict[int, int | None]:
    """Card item id -> the MGP the Triple Triad Trader pays for it (0: he does not buy it; None: the
    sheets could not be had). The card sheets are only fetched when a card is asked about."""
    cards = [i for i in item_ids if i in data.items and data.items[i].category == CARD_CATEGORY]
    if not cards:
        return {}
    try:
        csv_dir = ensure_sheet_set(cache_dir, CARD_SHEETS, refresh=refresh, game_version=game_version)
        action = {_to_int(r["#"]): _to_int(r.get("Data[0]", "0")) for r in read_sheet(csv_dir / "ItemAction.csv")}
        value = {_to_int(r["#"]): _to_int(r.get("SaleValue", "0"))
                 for r in read_sheet(csv_dir / "TripleTriadCardResident.csv")}
    except Exception as e:  # a failed download should not kill the list
        log(f"card data unavailable ({e}); spare cards are not priced")
        return {i: None for i in cards}
    return {i: value.get(action.get(data.items[i].item_action, 0), 0) for i in cards}


def unlock_keepers(inv: Inventory, data: StaticData, unlocks: dict[int, bool], held_ids: set[int]) -> dict[int, dict]:
    """Held items to keep because they turn into something not learned yet (#12): a Faded Copy whose
    orchestrion roll is not learned. Only items nobody can craft count (a blank roll can be made
    again; a faded copy cannot), and only when every recipe that uses them makes something that
    teaches. Rows go to the Keeping section, naming the lowest-level such recipe."""
    if not unlocks:
        return {}
    makes: dict[int, list[Recipe]] = defaultdict(list)
    craftable: set[int] = set()
    for rec in data.recipes.values():
        craftable.add(rec.result_item)
        for iid, _ in rec.ingredients:
            makes[iid].append(rec)
    qty, _, where = holdings(inv.entries)
    out: dict[int, dict] = {}
    for iid in held_ids:
        recs = makes.get(iid)
        if not recs or iid in craftable or is_gear(data, iid) or not all(r.result_item in unlocks for r in recs):
            continue
        open_ = sorted((r for r in recs if unlocks[r.result_item] is False), key=lambda r: (r.level, r.id))
        if not open_:
            continue
        rec = open_[0]
        products = sorted({data.item_name(r.result_item) for r in open_})
        your = inv.job_levels.get(rec.job, 0)
        reason = "not learned: " + ", ".join(products[:2]) + (f" and {len(products) - 2} more" if len(products) > 2 else "")
        if your < rec.level:
            reason += f"; {rec.job} {rec.level}, you are {your}"
        out[iid] = {"itemId": iid, "name": data.item_name(iid), "quantity": qty.get(iid, 0), "where": where.get(iid, []),
                    "productId": rec.result_item, "product": data.item_name(rec.result_item), "recipeId": rec.id,
                    "job": rec.job, "level": rec.level, "yourLevel": your, "section": LATER_SECTION, "blocked": reason}
    return out


def materials_in_use(inv: Inventory, data: StaticData) -> set[int]:
    """Held items cleanup answers with something other than letting go: CRAFT, USE, or kept because
    they turn into something not learned yet."""
    unlocks = inv.unlocks or {}
    held_ids = {e.item_id for e in inv.entries}
    crafts = craft_plan(inv, data)[0] if inv.completed is not None else {}
    return (set(crafts) | set(unlock_keepers(inv, data, unlocks, held_ids))
            | {i for i, known in unlocks.items() if not known})


def compute_cleanup(args: argparse.Namespace, export: bool = False) -> dict | int:
    """Everything cleanup and plan share: the grouped rows with actions, the crafts, the
    materials kept for later, header and footer. An int is an exit code."""
    state_path = args.state or default_state_path()
    if not state_path.exists():
        log(f"state.json not found at {state_path}; pass --state")
        return 2
    inv = load_state(state_path)
    groups = group_for_cleanup(inv.entries, inv.retainers)
    if not groups and not export:   # verdicts.json also holds gear worn, in the armoury or stored
        log("no items in bags, saddlebag or retainers")
        return 1

    csv_dir = ensure_sheets(args.cache_dir, refresh=args.refresh_static, game_version=inv.game_version)
    data = load_static(csv_dir)
    rebuy = {} if getattr(args, "no_shops", False) else rebuyable_items(
        groups, data, args.cache_dir, args.refresh_static, game_version=inv.game_version)
    unlocks = inv.unlocks or {}
    held_ids = {s.item_id for _, stacks in groups for s in stacks}
    also = set(rebuy) | (set(unlocks) & held_ids)
    wanted = safe_ingredient_ids(groups, data, inv.completed, inv.books, all_recipes=args.all_recipes, also=also)
    # The listed group also shows food and potions already on a board.
    wanted_listed = safe_ingredient_ids(groups, data, inv.completed, inv.books, all_recipes=args.all_recipes,
                                        also=also, listed=True)
    crafts, stuck = craft_plan(inv, data) if inv.completed is not None else ({}, [])
    for_unlocks = unlock_keepers(inv, data, unlocks, held_ids)
    wanted -= set(for_unlocks)
    wanted_listed -= set(for_unlocks)
    keeping = ([r for r in stuck if r["itemId"] not in wanted and r["itemId"] not in for_unlocks]
               + list(for_unlocks.values()))
    groups = [(n, [s for s in stacks if s.item_id in (wanted_listed if n == LISTED_GROUP else wanted)
                   or (s.item_id in crafts and n != LISTED_GROUP)])
              for n, stacks in groups]
    groups = [(n, stacks) for n, stacks in groups if stacks]

    scope = args.world or inv.world or DEFAULT_SCOPE
    market: dict[int, dict | None] | None = None
    marketable: set[int] | None = None
    if not args.no_market:
        try:
            marketable = get_marketable(args.cache_dir)
            ids = {i for i in wanted | set(crafts) if i in marketable}
            market = get_market(args.cache_dir, scope, ids)
        except Exception as e:  # network trouble should not kill the list
            log(f"market lookup failed ({e}); continuing without prices")
            market = None

    itemodr = args.itemodr if args.itemodr else default_itemodr_path()
    order = None
    if itemodr and not args.no_positions:
        try:
            order = load_display_order(Path(itemodr))
        except Exception as e:
            log(f"could not read ITEMODR.DAT ({e}); positions off")
    learned = {i for i, known in unlocks.items() if known and i in held_ids}
    rules = report_rules(getattr(args, "keep_file", None), inv.raw)
    proof = proof_for(inv, data, args.cache_dir, marketable, args.all_recipes, args.refresh_static)
    result = cleanup_rows(groups, data, inv.completed, market, marketable, inv.books, args.threshold, order=order,
                          all_recipes=args.all_recipes, crafts=crafts,
                          held_back={r["itemId"]: r for r in stuck if r["itemId"] in wanted and r["section"] != LATER_SECTION},
                          rebuy=rebuy, unlocks={i: v for i, v in unlocks.items() if i in held_ids},
                          cards=card_values(args.cache_dir, data, learned, args.refresh_static,
                                            game_version=inv.game_version),
                          proof=proof, spare=rules.amounts)
    # What the player keeps (#41) never gets a sell action.
    held = kept_units(rules, data, inv.entries)
    result, kept = withhold_kept(result, inv.entries, held)
    if args.threshold is None:
        keep_cheap_stacks(result, inv.entries, held)
    header = cleanup_header(inv, None if args.no_market else scope, args.threshold)
    footer = cleanup_footer(result, crafts, kept)
    return {"inv": inv, "data": data, "result": result, "crafts": crafts, "keeping": keeping, "kept": kept,
            "rules": rules, "held": held, "market": market, "marketable": marketable,
            "rebuy": rebuy, "unlocks": unlocks, "cache_dir": args.cache_dir,
            "all_recipes": args.all_recipes, "threshold": args.threshold, "proof": proof,
            "header": header, "footer": footer, "scope": scope, "order": order}


@dataclass
class KeepRules:
    """keep.json: whole items by id, whole kinds of item, and amounts of an item."""
    ids: set[int] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    amounts: dict[int, tuple[int, int]] = field(default_factory=dict)   # item id -> (stacks, units in each)

    def units(self, item_id: int) -> int:
        stacks, of = self.amounts.get(item_id, (0, 0))
        return stacks * of

    def kind_of(self, data: StaticData, item_id: int) -> str:
        it = data.items.get(item_id) if self.kinds else None   # coffers has no item data and passes no kinds
        if it is None:
            return ""
        if "furnishings" in self.kinds and it.category in FURNISHING_CATEGORIES:
            return "furnishings"
        if "topsoil" in self.kinds and it.name.endswith(TOPSOIL_SUFFIX):
            return "topsoil"
        return ""

    def why(self, data: StaticData, item_id: int) -> str:
        if item_id in self.ids:
            return "You chose to keep this item."
        kind = self.kind_of(data, item_id)
        if kind:
            return f"Kept by your rule: {kind}."
        stacks, of = self.amounts[item_id]
        return f"Kept by your rule: {stacks} stacks of {of}."


def kept_units(rules: KeepRules, data: StaticData, entries: list[Entry]) -> dict[int, int]:
    """id(entry) -> units of it the player keeps, for stacks off the market board. An amount is filled
    from the largest stacks first (then bags, saddlebag, retainers), so whole stacks stay whole."""
    held: dict[int, int] = {}
    left = {i: rules.units(i) for i in rules.amounts}
    rank = {BAGS_GROUP: 0, SADDLE_GROUP: 1}
    stored = [(e, g[0]) for e in entries if (g := cleanup_group(e)) is not None and not g[1]]
    stored.sort(key=lambda t: (-t[0].quantity, rank.get(t[1], 2), t[1], t[0].container, t[0].slot))
    for e, _ in stored:
        if e.item_id in rules.ids or rules.kind_of(data, e.item_id):
            held[id(e)] = e.quantity
        elif left.get(e.item_id, 0) > 0:
            held[id(e)] = min(e.quantity, left[e.item_id])
            left[e.item_id] -= held[id(e)]
    return held


def withhold_kept(result: list[tuple[str, list[dict]]], entries: list[Entry],
                  held: dict[int, int]) -> tuple[list[tuple[str, list[dict]]], list[dict]]:
    """Take what the player keeps out of cleanup's rows: (rows left, kept rows). A row holding more
    than is kept is split. CRAFT still applies, and market listings stay, so the list matches the board."""
    by_row: dict[tuple[str, int, bool], int] = defaultdict(int)
    for e in entries:
        if id(e) in held:
            by_row[(cleanup_group(e)[0], e.item_id, e.hq)] += held[id(e)]
    out, kept = [], []
    for name, rows in result:
        rest = []
        for r in rows:
            k = 0 if name == LISTED_GROUP or r["action"] == "CRAFT" else by_row.get((name, r["itemId"], r["hq"]), 0)
            if k >= r["quantity"]:
                kept.append(r)
                continue
            if k:
                kept.append(dict(r, quantity=k, marketQuantity=0, stackValue=None))
                r["quantity"] -= k
                r["stackValue"] = None if r["marketMin"] is None else r["marketMin"] * r["quantity"]
                r["notes"] = "; ".join(n for n in (r["notes"], f"keeping {k} more by your rule") if n)
            rest.append(r)
        if rest:
            out.append((name, rest))
    return out, kept


def keep_cheap_stacks(result: list[tuple[str, list[dict]]], entries: list[Entry], held: dict[int, int]) -> None:
    """A listing holds LISTING_MAX, so part of a cheap stack is not worth a market slot. A row is KEEP only
    when every stack of it still to be sold is that big: a smaller one can be listed whole, as market offers."""
    smallest: dict[tuple[str, int, bool], int] = {}
    for e in entries:
        g = cleanup_group(e)
        if g is None or g[1] or (units := e.quantity - held.get(id(e), 0)) <= 0:
            continue
        key = (g[0], e.item_id, e.hq)
        smallest[key] = min(units, smallest.get(key, units))
    for name, rows in result:
        for r in rows:
            if (r["action"] == "LIST" and r["marketMin"] is not None and r["marketMin"] < CHEAP_UNIT
                    and smallest.get((name, r["itemId"], r["hq"]), 0) > LISTING_MAX):
                r["action"], r["cheapStack"] = "KEEP", True
                r["notes"] = "; ".join(n for n in (r["notes"], f"a listing holds {LISTING_MAX}: too cheap to spend "
                                                   "a market slot on part of this stack") if n)


def report_rules(path: Path | None, state: dict) -> KeepRules:
    """An explicit file, else the local one, else the answers the plugin copied into the snapshot."""
    if path is None and not DEFAULT_KEEP.exists():
        ids = {i for i in state.get("keep") or [] if type(i) is int and i > 0}
        return parse_rules(ids, state.get("keepKinds"), state.get("keepAmounts"), "state.json")
    return load_rules(path or DEFAULT_KEEP)


def parse_rules(ids: set[int], kinds: object, amounts: object, source: object, *, editing: bool = False) -> KeepRules:
    """Kinds and amounts as keep.json writes them. What cannot be read keeps nothing and is named;
    when editing it stops the command, so a save never drops it."""
    rules = KeepRules(ids=ids)

    def unreadable(what: str) -> None:
        if editing:
            raise RuntimeError(f"Cannot read {what} in {source}; kept items were not changed")
        log(f"WARNING: {source}: cannot read {what}, so it keeps nothing")

    if kinds is not None and not isinstance(kinds, list):
        unreadable("kinds (a list)")
        kinds = None
    for kind in kinds or []:
        if kind in KEEP_KINDS:
            rules.kinds.add(kind)
        else:
            log(f"WARNING: {source}: unknown kind {kind!r} keeps nothing (kinds: {', '.join(KEEP_KINDS)})")
    if amounts is not None and not isinstance(amounts, dict):
        unreadable("amounts (by item id)")
        amounts = None
    for key, rule in (amounts or {}).items():
        stacks, of = (rule.get("stacks"), rule.get("of", LISTING_MAX)) if isinstance(rule, dict) else (None, None)
        if str(key).isdecimal() and all(type(n) is int and n > 0 for n in (stacks, of)):
            rules.amounts[int(key)] = (stacks, of)
        else:
            unreadable(f"the amount for {key}")
    return rules


def load_rules(path: Path, *, editing: bool = False) -> KeepRules:
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        ids = {int(x) for x in raw.get("keep", [])}
    except FileNotFoundError:
        return KeepRules()
    except (OSError, ValueError, AttributeError, TypeError) as e:
        if editing:
            raise RuntimeError(f"Cannot read {path}; kept items were not changed") from e
        log(f"WARNING: cannot read the keep rules in {path}: {e}")
        return KeepRules()
    return parse_rules(ids, raw.get("kinds"), raw.get("amounts"), path, editing=editing)


def load_keep(path: Path | None, *, editing: bool = False) -> set[int]:
    if path is None:
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            return {int(x) for x in json.load(f).get("keep", [])}
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, AttributeError, TypeError) as e:
        if editing:
            raise RuntimeError(f"Cannot read {path}; kept items were not changed") from e
        return set()


def save_keep(path: Path, ids: set[int]) -> None:
    """Write the kept ids, leaving the file's kinds and amounts as they are."""
    raw = _read_json_cache(path)
    write_json_atomic(path, {**(raw if isinstance(raw, dict) else {}), "keep": sorted(ids)})


def save_rules(path: Path, rules: KeepRules) -> None:
    raw = _read_json_cache(path)
    raw = raw if isinstance(raw, dict) else {}
    unknown = [k for k in raw.get("kinds", []) if k not in KEEP_KINDS]
    raw["keep"] = sorted(rules.ids)
    raw["kinds"] = sorted(rules.kinds) + unknown
    raw["amounts"] = {str(i): {"stacks": n, "of": of} for i, (n, of) in sorted(rules.amounts.items())}
    write_json_atomic(path, {k: v for k, v in raw.items() if k == "keep" or v})


def run_keep(argv: list[str], forget: bool = False) -> int:
    """cleanup keep <item|kind> | keep forget <item|kind> | unkeep <item|kind> | keep list (#41)."""
    p = argparse.ArgumentParser(
        prog=command("cleanup " + ("unkeep" if forget else "keep")),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=f"""Keep things off the sell actions (LIST, VENDOR, DISCARD) and off market's candidates.
CRAFT still applies. Gear is kept with the bagmess keep command (the same file).

  {command("cleanup keep")} "Copper Ore"    keep an item
  {command("cleanup keep")} "Copper Ore" --stacks 3 [--of 99]
                                  keep that much of it and sell the rest
  {command("cleanup keep")} furnishings     keep a kind: {" or ".join(KEEP_KINDS)}
  {command("cleanup unkeep")} "Copper Ore"  stop keeping it (also: keep forget "Copper Ore"); an item
                                  kept whole that also has an amount goes back to the amount
  {command("cleanup keep")} list            what you keep (also: keep --list)""")
    p.add_argument("words", nargs="*", help="an item name, part of one, or an id; a kind; 'list'; or 'forget <item>'")
    p.add_argument("--list", action="store_true", help="show what you keep")
    p.add_argument("--stacks", type=int, default=None, help="keep this many stacks of the item, not all of it")
    p.add_argument("--of", type=int, default=None,
                   help=f"units in each of --stacks (default: {LISTING_MAX})")
    p.add_argument("--keep-file", type=Path, default=DEFAULT_KEEP, help=f"where answers are stored (default: {DEFAULT_KEEP})")
    p.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR,
                   help=f"where the datamining sheets are cached (default: {DEFAULT_CACHE_DIR})")
    args = p.parse_args(argv)
    data = load_static(ensure_sheets(args.cache_dir))
    rules = load_rules(args.keep_file, editing=True)
    words = list(args.words)
    if args.list or words[:1] == ["list"]:
        names = sorted(data.item_name(i) for i in rules.ids)
        print("keep: " + (", ".join(names) if names else "none"))
        if rules.kinds:
            print("kinds: " + ", ".join(sorted(rules.kinds)))
        for i, (n, of) in sorted(rules.amounts.items(), key=lambda t: data.item_name(t[0])):
            print(f"amount: {n} stacks of {of} {data.item_name(i)}")
        return 0
    if words[:1] == ["forget"]:
        forget, words = True, words[1:]
    query = " ".join(words).strip()
    if not query:
        log("name an item")
        return 2
    q = query.lower()
    wrong_amount = any(n is not None and n < 1 for n in (args.stacks, args.of))
    if (args.of is not None and args.stacks is None) or (
            args.stacks is not None and (forget or q in KEEP_KINDS or wrong_amount)):
        log("--stacks, with --of if wanted, takes positive numbers, for keeping one item")
        return 2
    if q in KEEP_KINDS:
        if forget:
            rules.kinds.discard(q)
        else:
            rules.kinds.add(q)
        save_rules(args.keep_file, rules)
        print(f"{q}: " + ("no longer kept" if forget else "kept, cleanup will not sell them"))
        return 0
    if q.isdigit() and int(q) in data.items:
        found = [int(q)]
    else:
        found = ([i for i, it in data.items.items() if it.name.lower() == q]
                 or [i for i, it in data.items.items() if it.name and q in it.name.lower()])
    if len(found) != 1:
        names = ", ".join(sorted(data.item_name(i) for i in found)[:10])
        log(f"{len(found)} items match {query!r}" + (f": {names}" if names else ""))
        return 1
    iid = found[0]
    if is_gear(data, iid) and not forget:
        log(f"{data.item_name(iid)} is gear: cleanup never lists gear; keep it with: "
            f'{command("bagmess keep")} "{data.item_name(iid)}"')
        return 1
    if args.stacks is not None:
        rules.ids.discard(iid)
        of = args.of or LISTING_MAX
        rules.amounts[iid] = (args.stacks, of)
        done = f"keeping {args.stacks} stacks of {of}, cleanup may sell the rest"
    elif not forget:
        rules.ids.add(iid)
        done = "kept, cleanup will not sell it"
    else:
        # The whole keep goes first, so a keep and unkeep by id (the plugin's buttons) never loses an amount.
        if iid in rules.ids:
            rules.ids.discard(iid)
        else:
            rules.amounts.pop(iid, None)
        still = rules.kind_of(data, iid) or ("an amount" if iid in rules.amounts else "")
        done = f"still kept by your rule for {still}" if still else "no longer kept"
    save_rules(args.keep_file, rules)
    print(f"{data.item_name(iid)}: {done}")
    return 0


def proof_for(inv: Inventory, data: StaticData, cache_dir: Path, marketable: set[int] | None,
              all_recipes: bool = False, refresh: bool = False) -> Callable[[int], str]:
    """decision.item_proof for this snapshot: item id -> why every copy can go, or ""."""
    needs = {} if inv.completed is None else log_needs(data, inv.completed, all_recipes)
    known: dict[int, str] = {}
    sheets: dict[str, set[int] | None] = {}

    def taken() -> set[int] | None:
        if "taken" not in sheets:
            try:
                csv_dir = ensure_sheet_set(cache_dir, decision.TAKEN_SHEETS, refresh=refresh,
                                           game_version=inv.game_version)
                sheets["taken"] = load_parsed(csv_dir, "taken", decision.TAKEN_SHEETS, [__file__, decision.__file__],
                                              lambda d: decision.parse_taken(d, read_sheet), sorted, set)
            except Exception as e:   # without them nothing that no recipe uses is proven
                log(f"quest and chocobo data unavailable ({e}); what no recipe uses is left to you")
                sheets["taken"] = None
        return sheets["taken"]

    def proof(item_id: int) -> str:
        if item_id not in known:
            row = analyse([Stack(item_id, False, 1, [])], data, inv.completed, None, None, books=inv.books,
                          all_recipes=all_recipes)[0]
            known[item_id] = decision.item_proof(
                data, item_id, log_uses=row["logUses"], open_recipes=item_id in needs or row["verdict"] != "SAFE",
                always_kept=always_kept(data, item_id), unlocks=inv.unlocks or {}, marketable=marketable,
                taken=None if data.uses.get(item_id) else taken())
        return known[item_id]

    return proof


def verdict_key(item_id: int, hq: bool) -> str:
    return f"{item_id}:{'hq' if hq else 'nq'}"


def price_words(price: int | None) -> str:
    """What a sell line says about money. Never a guess: with no checked board it says there is no price."""
    return f"List at {price:,} gil" if price is not None else "no price"


# How a verdicts.json line opens. `action` carries the code; the line is read in the game.
HEADINGS = {"KEEP": "Keep", "LIST": "Sell", "VENDOR": "Sell to a shop", "DISCARD": "Discard", "CRAFT": "Craft",
            "USE": "Use", "ASK": "Your call", "EXPERT": "Hand in for seals", "DESYNTH": "Desynthesize",
            "ARMOIRE": "Put in the armoire", "DRESSER": "Put in the glamour dresser", "OUTFIT": "Save for an outfit",
            "RETRIEVE": "Take out", "STORED": "Leave in storage"}
ROUTE_WORDS = {"LIST": "put it on the market board", "VENDOR": "sell it to a shop", "DISCARD": "discard it"}
LISTED_LINE = "On your market board"
PRICE_SCOPES = {"world": "your world", "dc": "your data center", "region": "your region"}


def plain_note(note: str) -> str:
    note = note.replace("NEW CHECKBOX", "new in your crafting log")
    return re.sub(r"\b(world|dc|region) sales average", lambda m: f"sales average on {PRICE_SCOPES[m[1]]}", note)


def verdict_summary(row: dict, asking: int | None = None) -> str:
    """One-line summary with action, reason, and price or notes for in-game hover (#16)."""
    action = row["action"]
    notes = plain_note((row.get("notes") or "").strip())
    reason = (row.get("plainReason") or row.get("reason") or "").strip()
    vendor_price = row.get("vendorPrice") or 0

    if action == "ASK" and row.get("route"):
        detail = f"no keep or sell rule covers it. If you let it go, {ROUTE_WORDS[row['route']]}"
        detail = "; ".join(n for n in (detail, notes) if n)
    elif action in ("CRAFT", "USE"):
        detail = notes or reason
    else:
        parts = [reason] if reason else []
        if action == "LIST":
            parts.append(price_words(asking))
        elif action == "VENDOR" and vendor_price > 0:
            parts.append(f"a shop pays {vendor_price:,} gil")
        if notes:
            parts.append(notes)
        detail = "; ".join(parts)
    heading = HEADINGS.get(action, action)
    return " ".join((f"{heading}: {detail}" if detail else heading).splitlines())


def gear_verdicts(args: argparse.Namespace, inv: Inventory, sdata: StaticData,
                  sell: set[tuple[int, bool]]) -> tuple[dict[str, dict], dict[tuple[int, bool], int]]:
    """bagmess's hover lines for gear, and the asking price of everything either half says to sell (`sell`
    holds the materials'). A failure warns and leaves the rest to be written."""
    try:
        from advisor import bagmess
    except ImportError:   # run as a script: advisor/ itself is on sys.path
        import bagmess  # type: ignore[no-redef]
    gear = None
    try:
        data, verdicts, _, _, market, unchecked = bagmess.evaluate(
            inv.raw, cache_dir=args.cache_dir, answers=args.answers,
            keep_file=args.keep_file, refresh=args.refresh_static, no_market=args.no_market, world=args.world,
            sdata=sdata)
        gear = (data, verdicts, market, unchecked)
        sell = sell | bagmess.sell_keys(verdicts)
    except Exception as e:
        log(f"WARNING: gear is left out of verdicts.json ({e})")
    prices = sale_prices(args, inv, sdata, sell)
    if gear is None:
        return {}, prices
    data, verdicts, market, unchecked = gear
    try:
        return bagmess.hover_entries(verdicts, data, market, unchecked, prices), prices
    except Exception as e:
        log(f"WARNING: gear is left out of verdicts.json ({e})")
        return {}, prices


def sale_prices(args: argparse.Namespace, inv: Inventory, sdata: StaticData,
                keys: set[tuple[int, bool]]) -> dict[tuple[int, bool], int]:
    """The asking price for each (item id, HQ) verdicts.json says to list; none with --no-market."""
    if args.no_market:
        return {}
    try:
        from advisor import market
    except ImportError:   # run as a script: advisor/ itself is on sys.path
        import market  # type: ignore[no-redef]
    try:
        return market.asking_prices(args.cache_dir, args.world or inv.world or DEFAULT_SCOPE, sdata,
                                    keys, set(inv.retainers))
    except Exception as e:  # network trouble should not kill the advice
        log(f"asking price lookup failed ({e}); continuing without prices")
        return {}


def verdict_places(row: dict) -> list[str]:
    group = row["group"]
    if group == LISTED_GROUP:
        return [f"{loc.partition(':')[0]} (market board)" for loc in row["locations"]]
    places = []
    for pos in row.get("positions", []):
        if match := re.fullmatch(r"t(\d+)([LR]?):(\d+)", pos):
            tab, side, slot = match.groups()
            side = {"L": " left", "R": " right", "": ""}[side]
            places.append(f"{group}, tab {tab}{side}, slot {slot}")
        elif match := re.fullmatch(r"(P?)([LR])(\d+)", pos):
            premium, side, slot = match.groups()
            places.append(f"{'Premium saddlebag' if premium else group}, {'left' if side == 'L' else 'right'}, slot {slot}")
    if not places:
        places.append(group)
    if row.get("marketQuantity"):
        places.append(f"{group} (market board)")
    return places


def build_verdicts_payload(result: list[tuple[str, list[dict]]], written_at: str | None = None,
                           gear: dict[str, dict] | None = None, content_id: object = None,
                           snapshot_written_at: str | None = None,
                           prices: dict[tuple[int, bool], int] | None = None) -> dict:
    """Build verdicts.json payload from cleanup rows and bagmess gear lines, keyed by item id and HQ (#16)."""
    ts = written_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    verdicts: dict[str, dict] = {}
    weak_keys: set[str] = set()   # entries from a row that any other row of the item replaces
    totals = defaultdict(int)
    places = defaultdict(list)
    for group_name, rows in result:
        for r in rows:
            weak = group_name == LISTED_GROUP or bool(r.get("cheapStack"))
            key = verdict_key(r["itemId"], bool(r["hq"]))
            totals[key] += r["quantity"] + r.get("marketQuantity", 0)
            places[key].extend(verdict_places(r))
            if key in verdicts and (weak or key not in weak_keys):
                continue
            verdicts[key] = {
                "itemId": r["itemId"],
                "hq": bool(r["hq"]),
                "name": r["name"],
                "action": r["action"],
                "summary": verdict_summary(r, (prices or {}).get((r["itemId"], bool(r["hq"])))),
                "marketMin": r.get("marketMin"),
                "askPrice": (prices or {}).get((r["itemId"], bool(r["hq"]))),
            }
            if weak:
                weak_keys.add(key)
            else:
                weak_keys.discard(key)
    for key, entry in verdicts.items():
        entry.update(quantity=totals[key], where=list(dict.fromkeys(places[key])))
    payload: dict = {
        "version": 1,
        "advisorVersion": VERSION,
        "writtenAt": ts,
        "verdicts": {**(gear or {}), **verdicts},
    }
    if snapshot_written_at is not None:
        payload["snapshotWrittenAt"] = snapshot_written_at
    if content_id not in (None, "", 0, "0"):
        payload["characterContentId"] = str(content_id)   # a string: the id exceeds a JSON double
    return payload


ALWAYS_KEPT_WHY = {True: "you always keep fishing tackle: some fish only bite on one bait.",
                   False: "you always keep Dark Matter and Glamour Dispellers, which are supplies you use."}
LISTED_WHY = "already listed on your market board"
NEED_WORDS = "you have not made need"


def need_reason(data: StaticData, needed: int, recipes: list[int], held: int) -> str:
    lowest = data.recipes[recipes[0]]
    name = f"{data.item_name(lowest.result_item)} ({lowest.job} {lowest.level})"
    one = len(recipes) == 1
    who = f"1 recipe you have not made needs" if one else f"{len(recipes)} recipes {NEED_WORDS}"
    amount = f"{needed:,} of your {held:,}" if held >= needed else f"{needed:,} (you have {held:,})"
    return f"{who} {amount}. {'It is' if one else 'The lowest is'} {name}."


def answer_the_rest(out: dict, answered: set[str]) -> tuple[list[tuple[str, list[dict]]], set[str]]:
    """A row for every held item no other advice speaks of, except food and potions no recipe uses
    and gear bagmess says nothing about (soul crystals). Also the keys of those that are nothing to
    do, marked hoverOnly."""
    inv, data = out["inv"], out["data"]
    completed, marketable = inv.completed, out["marketable"]
    held_entries = [e for e in inv.entries if cleanup_group(e) is not None]
    rest: dict[tuple[int, bool], list[Entry]] = defaultdict(list)
    held: Counter = Counter()
    for e in held_entries:
        held[e.item_id] += e.quantity
        if verdict_key(e.item_id, e.hq) not in answered:
            rest[(e.item_id, e.hq)].append(e)
    needs = {} if completed is None else log_needs(data, completed, out["all_recipes"])
    keepers = unlock_keepers(inv, data, inv.unlocks or {}, set(held))

    texts: dict[tuple[int, bool], tuple[str, str]] = {}
    sell: dict[tuple[int, bool], list[Entry]] = {}
    for key, entries in rest.items():
        item_id = key[0]
        item = data.items.get(item_id)
        listed = all(cleanup_group(e)[1] for e in entries)
        if item is None:
            texts[key] = ("ASK", "the advisor's game data does not know this item yet, so it cannot say.")
        elif is_gear(data, item_id) or _is_crystal(data, item_id):
            if listed:
                texts[key] = ("LIST", LISTED_WHY)
        elif item_id in needs:
            texts[key] = ("KEEP", need_reason(data, *needs[item_id], held[item_id]))
        elif item_id in keepers:
            texts[key] = ("KEEP", "it goes into something you have not learned yet: "
                          + keepers[item_id]["blocked"].removeprefix("not learned: ") + ".")
        elif always_kept(data, item_id):
            texts[key] = ("KEEP", ALWAYS_KEPT_WHY[item.category in ALWAYS_KEEP_CATEGORIES])
        elif completed is None and data.uses.get(item_id):
            texts[key] = ("ASK", "the advisor cannot tell which recipes you have made, "
                                 "so do not get rid of it yet.")
        elif is_consumable(data, item_id) and not data.uses.get(item_id) and not listed:
            continue   # Daniel, 2026-11-24: no advice on what to eat or drink
        elif not item.untradable and (marketable is None or item_id in marketable):
            sell[key] = entries
        elif listed:
            texts[key] = ("LIST", LISTED_WHY)
        else:
            shop = f" A shop pays {item.price_low:,} gil for it." if item.price_low > 0 else ""
            texts[key] = ("ASK", "no crafting log recipe needs it and the market board will not take it."
                                 f"{shop} No keep or sell rule covers it.")

    rows: list[tuple[str, list[dict]]] = []
    quiet: set[str] = set()
    if sell:
        entries = [e for es in sell.values() for e in es]
        ids = {i for i, _ in sell}
        prices = out["market"]
        if prices is not None:
            try:
                prices = {**prices, **get_market(out["cache_dir"], out["scope"], ids)}
            except Exception as e:  # the advice stands without a price
                log(f"market lookup failed ({e}); continuing without prices")
        learned = [i for i in ids if out["unlocks"].get(i)]
        rows = cleanup_rows(group_for_cleanup(entries, inv.retainers), data, completed, prices, marketable,
                            inv.books, out["threshold"], order=out["order"], all_recipes=out["all_recipes"],
                            rebuy=out["rebuy"], unlocks=out["unlocks"],
                            cards=card_values(out["cache_dir"], data, learned, game_version=inv.game_version),
                            unused=ids, proof=out["proof"], spare=out["rules"].amounts)
        if out["threshold"] is None:
            keep_cheap_stacks(rows, entries, {})
        for name, group in rows:
            for r in group:
                if name == LISTED_GROUP:
                    r["plainReason"] = LISTED_WHY
        active = {verdict_key(r["itemId"], r["hq"]) for name, group in rows if name != LISTED_GROUP
                  for r in group if r["action"] not in ("KEEP", "ASK")}
        quiet |= {verdict_key(*key) for key in sell} - active

    for key, (action, reason) in texts.items():
        quiet.add(verdict_key(*key))
        for name, stacks in group_for_cleanup(rest[key], inv.retainers):
            rows.append((name, [{"itemId": key[0], "hq": key[1], "name": data.item_name(key[0]), "group": name,
                                 "quantity": st.quantity, "marketQuantity": st.market_quantity,
                                 "locations": st.locations, "positions": screen_positions(st, out["order"]),
                                 "action": action, "reason": reason, "notes": ""}
                                for st in stacks]))
    return rows, quiet


def keep_line(data: StaticData, rules: KeepRules, item_id: int, action: str, needs: dict, held: int,
              keepers: Container[int], cheap: bool) -> str:
    """Why a kept item stays, in a few words."""
    if item_id in rules.ids:
        return "Keep: your choice"
    if rules.kind_of(data, item_id) or item_id in rules.amounts:
        return "Keep: your rule"
    if action == "CRAFT":
        return "Keep: ready to craft"
    if action == "USE":
        return "Keep: use it to learn it"
    if item_id in needs:
        needed = needs[item_id][0]
        return f"Keep: recipes need {needed:,} of {held:,}" if held >= needed else "Keep: recipes need them all"
    if item_id in keepers:
        return "Keep: makes something new"
    if always_kept(data, item_id):
        return ("Keep: fishing tackle" if data.items[item_id].category in ALWAYS_KEEP_CATEGORIES
                else "Keep: supplies")
    return "Keep: too cheap to list" if cheap else "Keep"


def joins_elsewhere(inv: Inventory, data: StaticData, crafts: dict[int, dict], layout) -> dict[int, str]:
    """id(entry) of each bag stack that a stack already in storage can take whole, and where: a slot
    comes free and nothing is lost. The plan command's deposit rules: only where the layout puts that
    kind of item, and nothing that stays in the bags or that today's crafts use or make."""
    room: dict[tuple[int, bool], Counter] = defaultdict(Counter)   # the largest space in one stack
    for e in inv.entries:
        g = cleanup_group(e)
        item = data.items.get(e.item_id)
        if item is not None and g is not None and not g[1] and g[0] != BAGS_GROUP:
            spaces = room[(e.item_id, e.hq)]
            spaces[g[0]] = max(spaces[g[0]], item.stack_size - e.quantity)
    today = {c["productId"] for c in crafts.values()}
    today |= {i for c in crafts.values() for i, _ in data.recipes[c["recipeId"]].ingredients}
    out: dict[int, str] = {}
    for e in inv.entries:
        if e.container.startswith("Inventory") and data.uses.get(e.item_id) and e.item_id not in today:
            places = {w.lower() for w in layout.places_for(data, e.item_id)[1]}
            if "bag" in places:
                continue
            spaces = room.get((e.item_id, e.hq), Counter())
            to = next((n for n in spaces if n.lower() in places and spaces[n] >= e.quantity), None)
            if to is not None:
                spaces[to] -= e.quantity   # two bag stacks cannot both fill the same space
                out[id(e)] = to
    return out


def spare_items(inv: Inventory, data: StaticData, rules: KeepRules, needs: Container[int],
                keepers: Container[int]) -> set[int]:
    """Items whose stacks over the player's amount can go: the amount is the proof, unless something
    else still speaks for the item."""
    return {i for i in rules.amounts if i not in needs and i not in keepers and not always_kept(data, i)
            and (inv.completed is not None or not data.uses.get(i))}


def material_stacks(payload: dict, out: dict, cheap: set[tuple[str, int, bool]], gear: Container[str],
                    needs: dict, keepers: Container[int], spares: Container[int]) -> None:
    """line, remove and stacks for every line that is not bagmess's own."""
    inv, data, rules, held = out["inv"], out["data"], out["rules"], out["held"]
    entries: dict[str, list[Entry]] = defaultdict(list)
    total: Counter = Counter()
    for e in inv.entries:
        if cleanup_group(e) is not None:
            entries[verdict_key(e.item_id, e.hq)].append(e)
            total[e.item_id] += e.quantity
    try:
        layout = load_layout()
    except LayoutError as e:
        log(f"WARNING: {e}; no stack is marked to move")
        layout = None
    joins = {} if layout is None else joins_elsewhere(inv, data, out["crafts"], layout)
    market = {}
    if out["market"] is not None:
        try:
            # By price to ask, not by action: an amount rule's spare stack is for sale though its item reads KEEP.
            market = get_market(out["cache_dir"], out["scope"], {
                line["itemId"] for key, line in payload["verdicts"].items()
                if key not in gear and line["askPrice"]} & out["marketable"])
        except Exception as e:  # the advice stands without a price
            log(f"market lookup failed ({e}); continuing without prices")

    for key, line in payload["verdicts"].items():
        if key in gear:
            continue
        item_id, hq, action = line["itemId"], line["hq"], line["action"]
        stored = [e for e in entries.get(key, []) if not cleanup_group(e)[1]]
        if not stored:
            line.update(line=LISTED_LINE, remove=decision.KEEP, stacks=[])
            continue
        why = "spare" if item_id in spares else out["proof"](item_id)
        decided, stacks, cheap_here = [], [], False
        for e in stored:
            group = cleanup_group(e)[0]
            small = (group, item_id, hq) in cheap
            cheap_here |= small
            if held.get(id(e), 0) or small:
                d = decision.KEEP
            # Proof of the item never outranks a line that keeps it or asks; an amount rule's surplus
            # reads Keep on its line and is still the player's to give up.
            elif why and (action in SELL_ACTIONS or why == "spare" and action not in ("CRAFT", "USE")):
                d = decision.SAFE
            elif action == "ASK":
                d = decision.ASK
            else:
                d = decision.KEEP
            decided.append(d)
            stack = {"container": e.container, "slot": e.slot, "amount": e.quantity,
                     "decision": decision.MOVE if d == decision.KEEP and id(e) in joins else d}
            if e.owner:
                stack["retainer"] = e.owner
            if stack["decision"] == decision.MOVE:
                stack["to"] = joins[id(e)]
            stacks.append(stack)
        def reason(d: str, units: int) -> str:
            if d == decision.SAFE:
                return decision.safe_line(why, units, decision.average_price(market.get(item_id), hq),
                                          line["askPrice"])
            if d == decision.ASK:
                return "Not checked yet: keep it" if inv.completed is None else "Your call: no rule covers it"
            return keep_line(data, rules, item_id, action, needs, total[item_id], keepers, cheap_here)

        if decision.differ(decided):
            text = decision.differ_line(decided)
            for e, d, stack in zip(stored, decided, stacks):
                stack["line"] = reason(d, e.quantity)
        else:
            text = reason(decided[0], max(e.quantity for e in stored))
        line.update(line=text, remove=decision.combine([st["decision"] for st in stacks]), stacks=stacks)
        # The proof covers the item, so a stack the player has since moved or split is still safe.
        if why and why != "spare" and set(decided) == {decision.SAFE}:
            line["anyCopy"] = True


def stat_sheets(args: argparse.Namespace, inv: Inventory, sheets: list[str]) -> Path | None:
    try:
        return ensure_sheet_set(args.cache_dir, sheets,
                                refresh=args.refresh_static, game_version=inv.game_version)
    except (OSError, RuntimeError) as e:   # the recipes are still listed, unchecked
        log(f"gear stat data unavailable ({e}); recipes are not checked against gearsets")
        return None


def export_payload(args: argparse.Namespace, out: dict) -> dict:
    """verdicts.json for one compute_cleanup result: the same snapshot for materials and gear."""
    try:   # imported here: window imports this module
        from advisor import window
    except ImportError:
        import window  # type: ignore[no-redef]
    inv, data, rules, held = out["inv"], out["data"], out["rules"], out["held"]
    mine: dict[tuple[int, bool], list[Entry]] = defaultdict(list)
    for e in inv.entries:
        if not is_gear(data, e.item_id) and cleanup_group(e) is not None:   # gear's kept copies are bagmess's
            mine[(e.item_id, e.hq)].append(e)
    mine = {k: es for k, es in mine.items() if any(id(e) in held for e in es)}
    rows = list(out["result"])
    for row in out["kept"]:
        rows.append((row["group"], [dict(row, action="KEEP", reason=rules.why(data, row["itemId"]),
                                         plainReason="", notes="")]))
    # Kept things cleanup says nothing about still show as kept.
    shown = {(name, r["itemId"], r["hq"]) for name, group in rows for r in group}
    for (item_id, hq), es in mine.items():
        for name, stacks in group_for_cleanup(es, inv.retainers):
            if (name, item_id, hq) in shown:
                continue
            rows.append((name, [{"itemId": item_id, "hq": hq, "name": data.item_name(item_id), "group": name,
                                 "quantity": st.quantity, "marketQuantity": st.market_quantity,
                                 "locations": st.locations, "positions": screen_positions(st, out["order"]),
                                 "action": "KEEP", "reason": rules.why(data, item_id), "notes": ""}
                                for st in stacks]))
    extra, quiet = answer_the_rest(out, {verdict_key(r["itemId"], r["hq"]) for _, group in rows for r in group})
    needs = {} if inv.completed is None else log_needs(data, inv.completed, out["all_recipes"])
    keepers = unlock_keepers(inv, data, inv.unlocks or {},
                             {e.item_id for e in inv.entries if cleanup_group(e) is not None})
    spares = spare_items(inv, data, rules, needs, keepers)
    sell = {(r["itemId"], bool(r["hq"])) for _, group in rows + extra for r in group if r["action"] == "LIST"}
    # Whole stacks over an amount are for sale, though no row says so for an item no recipe uses.
    sell |= {key for key, es in mine.items() if key[0] in spares and key[0] in (out["marketable"] or ())
             and any(not held.get(id(e), 0) and not cleanup_group(e)[1] for e in es)}
    gear, prices = gear_verdicts(args, inv, data, sell)
    extra = [(name, [r for r in group if verdict_key(r["itemId"], r["hq"]) not in gear]) for name, group in extra]
    payload = build_verdicts_payload(rows + extra, gear=gear, prices=prices,
                                     content_id=inv.character.get("contentId"),
                                     snapshot_written_at=inv.written_at)
    quiet -= set(gear)
    for key in quiet & set(payload["verdicts"]):
        line = payload["verdicts"][key]
        line["hoverOnly"] = True
    for (item_id, hq), es in mine.items():
        entry = payload["verdicts"][verdict_key(item_id, hq)]
        if entry["action"] == "CRAFT":
            continue
        kept = sum(held.get(id(e), 0) for e in es)
        more = sum(e.quantity for e in es if not cleanup_group(e)[1]) - kept
        why = rules.why(data, item_id)
        if more:
            rest = (f"The other {more} are not kept." if entry["action"] == "KEEP"
                    else f"The other {more}: {entry['summary']}")
            entry["summary"] = f"Keep: {kept} of them. {why} {rest}"
        elif entry["action"] != "KEEP":
            entry["summary"] = f"Keep: {why}"
        entry["action"] = "KEEP"
    cheap = {(name, r["itemId"], r["hq"]) for name, group in rows + extra for r in group if r.get("cheapStack")}
    material_stacks(payload, out, cheap, gear, needs, keepers, spares)
    for key, line in payload["verdicts"].items():
        if line["action"] == "ASK" and key not in gear:
            line["askLook"] = False   # without it the plugin offers the look buttons on any ASK
    window.place_stacks(payload["verdicts"], inv, out["order"])
    payload["recipes"] = window.ready_recipes(inv, data, lambda: stat_sheets(args, inv, window.STAT_SHEETS))
    # Held and said nothing about on purpose, so the plugin does not take them for new.
    payload["silent"] = sorted({verdict_key(e.item_id, e.hq) for e in inv.entries
                                if e.container.startswith(("Inventory", "SaddleBag", "PremiumSaddleBag",
                                                           "RetainerPage", "Armory", "EquippedItems"))}
                               - set(payload["verdicts"]))
    return payload


def write_json_atomic(path: Path, payload: dict) -> None:
    """Write JSON atomically via a temp file in the same directory and os.replace."""
    write_text_atomic(path, json.dumps(payload, indent=1))


def save_answer(words: list[str], args: argparse.Namespace) -> int:
    """Run the one keep or look command that `verdicts --answer` names, against the same files the
    advice that follows reads."""
    command_words = words[:2]
    keeping = command_words in (["cleanup", "keep"], ["cleanup", "unkeep"],
                                ["bagmess", "keep"], ["bagmess", "unkeep"])
    looking = command_words == ["bagmess", "glamour"] and words[2:3] in (["yes"], ["no"], ["forget"])
    if not (len(words) > (3 if looking else 2) and (keeping or looking)):
        log("--answer takes: cleanup|bagmess keep|unkeep ITEM, or bagmess glamour yes|no|forget ITEM")
        return 2
    extra = ["--cache-dir", str(args.cache_dir)]
    if keeping and args.keep_file:
        extra += ["--keep-file", str(args.keep_file)]
    if looking and args.answers:
        extra += ["--answers", str(args.answers)]
    try:
        with contextlib.redirect_stdout(io.StringIO()) if args.no_table else contextlib.nullcontext():
            return dispatch(words + extra)
    except (OSError, RuntimeError, ValueError) as e:
        log(f"error: {e}")
        return 2


def run_verdicts(argv: list[str]) -> int:
    """advisor verdicts: export cleanup and gear verdicts atomically to verdicts.json (#16)."""
    p = build_cleanup_parser("verdicts")
    p.add_argument("--out", type=Path, default=None,
                   help="where to write verdicts.json (default: plugin config folder)")
    p.add_argument("--answer", nargs="+", default=None, metavar="WORD",
                   help="first save one answer, in the words of its own command (cleanup keep ITEM, "
                        "bagmess unkeep ITEM, bagmess glamour yes ITEM), then write the advice")
    args = p.parse_args(argv)
    if args.answer:
        rc = save_answer(args.answer, args)
        if rc:
            log("answer not saved")
            return rc
    out = compute_cleanup(args, export=True)
    if isinstance(out, int):
        return out
    dest = args.out or (Path(args.verdicts) if args.verdicts else default_verdicts_path())
    payload = export_payload(args, out)
    write_json_atomic(dest, payload)
    if args.json:
        write_json_file(args.json, payload)
    if args.csv:
        write_cleanup_csv(args.csv, out["result"])
    if not args.no_table:
        if not saddlebag_read(out["inv"]):
            print(f"WARNING: {SADDLEBAG_WARNING}")
        print(f"Wrote {len(payload['verdicts'])} verdicts to {dest}")
    elif not saddlebag_read(out["inv"]):
        log(f"WARNING: {SADDLEBAG_WARNING}")
    return 0


def run_cleanup(argv: list[str]) -> int:
    if argv and argv[0] in ("keep", "unkeep"):
        return run_keep(argv[1:], forget=argv[0] == "unkeep")
    args = build_cleanup_parser().parse_args(argv)
    out = compute_cleanup(args, export=args.verdicts is not None)
    if isinstance(out, int):
        return out
    inv, result, keeping, header, footer, scope = (out["inv"], out["result"], out["keeping"],
                                                   out["header"], out["footer"], out["scope"])
    meta = {
        **result_meta("cleanup"),
        "source": inv.source,
        "writtenAt": inv.written_at,
        "character": inv.character,
        "retainers": inv.retainers,
        "saddlebagRead": saddlebag_read(inv),
        "marketScope": None if args.no_market else scope,
        "threshold": args.threshold,
        "completionKnown": inv.completed is not None,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "header": header,
        "footer": footer,
    }
    if args.json:
        write_json_file(args.json, {
            "meta": meta,
            "groups": [{"name": n, "items": [dict(r, where=_cleanup_where(r)) for r in rows]} for n, rows in result],
            "keeping": [dict(r, why=keep_reason(r)) for r in keeping],
            "kept": [dict(r, where=_cleanup_where(r)) for r in out["kept"]]})
    if args.csv:
        write_cleanup_csv(args.csv, result)
    if getattr(args, "verdicts", None) is not None:
        verdicts_path = Path(args.verdicts) if args.verdicts else default_verdicts_path()
        write_json_atomic(verdicts_path, export_payload(args, out))

    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        print("\n".join(header))
        for name, rows in result:
            print()
            print(f"== {name} ({len(rows)} stacks) ==")
            print(format_cleanup_group(rows))
        if keeping:
            print()
            print(f"== Keeping for later ({len(keeping)}) ==")
            print(format_keep_section(keeping))
        print()
        print(footer)
    return 0


# --------------------------------------------------------------------------
# Craft list (#20): single-purpose materials, in the inventory-space preset.
# Goal 1 is the level-by-level crafting log, goal 2 free slots, goal 3 turn
# single-purpose materials into their products. Sale price plays no part.
# --------------------------------------------------------------------------

CHECKBOX_SECTION = "Ticks a checkbox"
MADE_SECTION = "Made before"
LATER_SECTION = "Later"
CRYSTAL_CATEGORY = "Crystal"


def log_feeders(data: StaticData) -> set[int]:
    """Items that lead to a level-log recipe: ingredients of one, plus, stage by stage,
    the ingredients of any recipe (master included) whose product is already in the set."""
    feeders = {iid for r in data.recipes.values() if r.level_log for iid, _ in r.ingredients}
    frontier = list(feeders)
    while frontier:
        item = frontier.pop()
        for rid in data.craftable.get(item, []):
            for iid, _ in data.recipes[rid].ingredients:
                if iid not in feeders:
                    feeders.add(iid)
                    frontier.append(iid)
    return feeders


def holdings(entries: Iterable[Entry]) -> tuple[dict[int, int], dict[int, int], dict[int, list[str]]]:
    """Quantity, memory-stack count and short locations per item across bags, saddlebag and
    retainers, NQ and HQ together. Market-board listings, armoury, crystals and currency are out."""
    qty: dict[int, int] = defaultdict(int)
    stacks: dict[int, int] = defaultdict(int)
    where: dict[int, list[str]] = defaultdict(list)
    for e in entries:
        g = cleanup_group(e)
        if g is None or g[1]:
            continue
        qty[e.item_id] += e.quantity
        stacks[e.item_id] += 1
        label = {BAGS_GROUP: "Bag", SADDLE_GROUP: "Saddle"}.get(g[0], g[0])
        if label not in where[e.item_id]:
            where[e.item_id].append(label)
    return dict(qty), dict(stacks), dict(where)


def _is_crystal(data: StaticData, item_id: int) -> bool:
    it = data.items.get(item_id)
    return bool(it and it.category == CRYSTAL_CATEGORY)


def craft_rows(inv: Inventory, data: StaticData, job_levels: dict[str, int]) -> dict[str, list[dict]]:
    """One row per single-purpose material held: its level-log uses (plus recipes on the way
    to one) all make the same product. Sectioned: can make now and never has (a checkbox),
    made before, or cannot make yet (Later, with what blocks it).

    Ingredients are shared out in priority order (Daniel, 2026-09-24, #20), counting everything
    held anywhere, crystals excluded:
      1. checkbox crafts, one craft each, in turn;
      2. every other unfinished level recipe reserves one craft's worth of each ingredient it
         uses directly, even ones the character cannot make yet;
      3. processing crafts share what is left, all or nothing per stack: most slots freed
         first, then fewest contested ingredients, then the product's vendor price.
    A material that gets nothing says what it is waiting for."""
    completed = inv.completed or set()
    books = inv.books or set()
    qty, stacks, where = holdings(inv.entries)
    feeders = log_feeders(data)

    def can_make(rec: Recipe) -> bool:
        return job_levels.get(rec.job, 0) >= rec.level and (rec.secret_book_id == 0 or rec.secret_book_id in books)

    sections: dict[str, list[dict]] = {CHECKBOX_SECTION: [], MADE_SECTION: [], LATER_SECTION: []}
    doable: list[tuple[dict, Recipe]] = []
    for iid, held in qty.items():
        if _is_crystal(data, iid) or is_gear(data, iid):   # gear is bagmess's, even as an ingredient (#41)
            continue
        relevant = [rid for rid in data.uses.get(iid, [])
                    if data.recipes[rid].level_log or data.recipes[rid].result_item in feeders]
        products = {data.recipes[rid].result_item for rid in relevant}
        if len(products) != 1:
            continue
        product = products.pop()
        recs = [data.recipes[rid] for rid in relevant]
        fresh = [r for r in recs if r.level_log and r.id not in completed and can_make(r)]
        made = [r for r in recs if r.id in completed and can_make(r)]
        other = [r for r in recs if not r.level_log and can_make(r)]   # a master step toward the log
        if fresh:
            section, rec = CHECKBOX_SECTION, fresh[0]
        elif made:
            section, rec = MADE_SECTION, made[0]
        elif other:
            section, rec = MADE_SECTION, other[0]
        else:
            section = LATER_SECTION
            rec = min(recs, key=lambda r: (r.level - job_levels.get(r.job, 0), r.level))

        row = {
            "itemId": iid,
            "name": data.item_name(iid),
            "quantity": held,
            "where": where.get(iid, []),
            "productId": product,
            "product": data.item_name(product),
            "recipeId": rec.id,
            "job": rec.job,
            "level": rec.level,
            "yourLevel": job_levels.get(rec.job, 0),
            "levelLog": rec.level_log,
            "done": rec.id in completed,
            "section": section,
        }
        sections[section].append(row)
        if section == LATER_SECTION:
            blocks = []
            if row["yourLevel"] < rec.level:
                blocks.append(f"{rec.job} {rec.level}, you are {row['yourLevel']}")
            if rec.secret_book_id and rec.secret_book_id not in books:
                blocks.append(f"needs {rec.secret_book}")
            row["blocked"] = "; ".join(blocks)
            continue
        row["perCraft"] = dict(rec.ingredients)[iid]
        row["craftsByMaterial"] = held // row["perCraft"]
        doable.append((row, rec))

    pool = {i: q for i, q in qty.items() if not _is_crystal(data, i)}

    def counted(rec: Recipe, n: int) -> list[tuple[int, int]]:
        return [(i, a * n) for i, a in rec.ingredients if not _is_crystal(data, i)]

    def take(rec: Recipe, n: int) -> bool:
        need = counted(rec, n)
        if n <= 0 or any(pool.get(i, 0) < a for i, a in need):
            return False
        for i, a in need:
            pool[i] -= a
        return True

    # Allocation is per recipe: Obsidian and Rock Salt both make the Copper Ring, so one craft
    # uses both. A recipe's target is the crafts that use up its most limiting material stack.
    by_recipe: dict[int, list[dict]] = defaultdict(list)
    recipe_of: dict[int, Recipe] = {}
    for row, rec in doable:
        by_recipe[rec.id].append(row)
        recipe_of[rec.id] = rec
    target = {rid: min(r["craftsByMaterial"] for r in rows) for rid, rows in by_recipe.items()}
    got: dict[int, int] = defaultdict(int)

    def slots_if(rid: int, crafts: int) -> int:
        rows = by_recipe[rid]
        freed = sum(stacks.get(r["itemId"], 0) for r in rows
                    if crafts and r["quantity"] - crafts * r["perCraft"] == 0)
        return freed - (1 if crafts and qty.get(rows[0]["productId"], 0) == 0 else 0)

    # 1. One craft for each checkbox, in turn.
    for rid in sorted((rid for rid, rows in by_recipe.items() if rows[0]["section"] == CHECKBOX_SECTION),
                      key=lambda rid: (recipe_of[rid].job, recipe_of[rid].level, rid)):
        if target[rid] and take(recipe_of[rid], 1):
            got[rid] = 1

    # 2. Every other unfinished level recipe keeps one craft's worth of what it uses directly.
    for r in data.recipes.values():
        if r.level_log and r.id not in completed and not got.get(r.id):
            for i, a in counted(r, 1):
                if pool.get(i, 0) > 0:
                    pool[i] -= min(a, pool[i])

    # 3. Processing, all or nothing per recipe.
    def priority(rid: int):
        rest = target[rid] - got[rid]
        mine = {r["itemId"] for r in by_recipe[rid]}
        contested = sum(a for i, a in counted(recipe_of[rid], rest) if i not in mine)
        product = data.items.get(by_recipe[rid][0]["productId"])
        return (-slots_if(rid, target[rid]), contested, -(product.price_low if product else 0), rid)

    for rid in sorted(by_recipe, key=priority):
        rest = target[rid] - got[rid]
        if take(recipe_of[rid], rest):
            got[rid] += rest

    for rid, rows in by_recipe.items():
        crafts = got[rid]
        rows.sort(key=lambda r: r["name"].lower())
        for n, row in enumerate(rows):
            left = row["quantity"] - crafts * row["perCraft"]
            more = left // row["perCraft"]
            row.update({
                "crafts": crafts,
                "left": left,
                "with": [r["name"] for r in rows if r is not row],
                "shortBy": max(row["perCraft"] - row["quantity"], 0),
                # what the rest of this stack waits for, after higher priorities took their share
                "missing": [f"{a - pool.get(i, 0)} {data.item_name(i)}" for i, a in counted(recipe_of[rid], more)
                            if i != row["itemId"] and pool.get(i, 0) < a] if more else [],
                "productHeld": qty.get(row["productId"], 0),
                "joinsStack": qty.get(row["productId"], 0) > 0,
                # the product's new stack is charged to the first row of the recipe only
                "slotsFreed": (stacks.get(row["itemId"], 0) if crafts and left == 0 else 0)
                              - (1 if n == 0 and crafts and qty.get(row["productId"], 0) == 0 else 0),
            })

    for name in (CHECKBOX_SECTION, MADE_SECTION):
        sections[name].sort(key=lambda r: (r["crafts"] == 0, -r["slotsFreed"], r["job"], r["level"], r["name"].lower()))
    sections[LATER_SECTION].sort(key=lambda r: (r["job"], r["level"], r["name"].lower()))
    return sections


def craft_plan(inv: Inventory, data: StaticData) -> tuple[dict[int, dict], list[dict]]:
    """What cleanup mode takes from the craft rows (#20). Crafting always wins over selling,
    even when the product is sold afterwards (Daniel, 2026-09-24). Returns the crafts doable
    now keyed by material, each with productSafe (nothing needs the product, so sell it after),
    and the single-purpose materials that cannot be processed yet, with the reason."""
    sections = craft_rows(inv, data, inv.job_levels)
    doable = {r["itemId"]: r for n in (CHECKBOX_SECTION, MADE_SECTION) for r in sections[n] if r["crafts"]}
    products = sorted({r["productId"] for r in doable.values()})
    verdicts = {r["itemId"]: r["verdict"] for r in analyse(
        [Stack(item_id=i, hq=False, quantity=1, locations=[]) for i in products],
        data, inv.completed, None, None, books=inv.books)}
    for r in doable.values():
        r["productSafe"] = verdicts.get(r["productId"]) == "SAFE"
    stuck = [r for n in (CHECKBOX_SECTION, MADE_SECTION, LATER_SECTION) for r in sections[n] if not r.get("crafts")]
    return doable, stuck


def craft_note(row: dict) -> str:
    """The notes cell of a CRAFT row: what it makes and what to do with the result."""
    parts = [f"{row['crafts']}x into {row['product']} ({row['job']} {row['level']})"
             + (f" with your {' and '.join(row['with'])}" if row.get("with") else "")]
    if row["section"] == CHECKBOX_SECTION:
        parts.append("NEW CHECKBOX")
    elif not row["levelLog"]:
        parts.append("master recipe")
    if row.get("productSafe"):
        parts.append("then sell it")
    if row["left"]:
        more = f", waiting for {' and '.join(row['missing'])}" if row["missing"] else ""
        parts.append(f"{row['left']} left{more}")
    return ", ".join(parts)


def keep_reason(row: dict) -> str:
    if row["section"] == LATER_SECTION:
        return row.get("blocked", "")
    if row.get("shortBy"):
        return f"short by {row['shortBy']}"
    return "waiting for " + " and ".join(row.get("missing", []))


KEEP_COLUMNS = [
    ("item", "name", 28),
    ("qty", "quantity", 5),
    ("where", "where", 24),
    ("for", "for", 40),
    ("why not yet", "why", 90),
]


def _keep_cell(row: dict, key: str) -> str:
    if key == "where":
        return ", ".join(row["where"])
    if key == "for":
        return f"{row['product']} ({row['job']} {row['level']})"
    if key == "why":
        return keep_reason(row)
    return str(row.get(key, ""))


def format_keep_section(rows: list[dict]) -> str:
    widths = [min(max([len(h)] + [len(_keep_cell(r, k)) for r in rows]), cap) for h, k, cap in KEEP_COLUMNS]
    lines = ["  ".join(_fit(h, w).ljust(w) for (h, _, _), w in zip(KEEP_COLUMNS, widths)),
             "  ".join("-" * w for w in widths)]
    for r in rows:
        cells = [(_fit(_keep_cell(r, k), w).rjust(w) if k == "quantity" else _fit(_keep_cell(r, k), w).ljust(w))
                 for (_, k, _), w in zip(KEEP_COLUMNS, widths)]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Plan (#30): the cleanup list turned into a numbered checklist for one
# session, with the bag space checked at every step.
# --------------------------------------------------------------------------

BAG_CAPACITY = 140
RETAINER_CAPACITY = 175
SADDLEBAG_CAPACITY = 70   # two pages of 35; the premium saddlebag doubles it
PLAN_MARGIN = 3
# Venture rewards land in the player's bags, not on the retainer (Daniel, 2026-10-25), and an
# exploration venture brings back two stacks (Kitaret: 10 Allagan Silver Pieces and 4 Tumbleclaw
# Weeds, 2026-10-26). So plan keeps that many bag slots free per retainer (#14).
VENTURE_STACKS_PER_RETAINER = 2
JOB_NAMES = {"CRP": "Carpenter", "BSM": "Blacksmith", "ARM": "Armorer", "GSM": "Goldsmith",
             "LTW": "Leatherworker", "WVR": "Weaver", "ALC": "Alchemist", "CUL": "Culinarian"}


def _pos(entry: Entry, order) -> str:
    st = CleanupStack(item_id=entry.item_id, hq=entry.hq, quantity=entry.quantity, locations=[],
                      positions=[(entry.container, entry.slot, entry.owner_id)])
    return ",".join(screen_positions(st, order))


def _label(data: StaticData, item_id: int, hq: bool, qty: int) -> str:
    return f"{data.item_name(item_id)}{' HQ' if hq else ''} x{qty}"


def _why_not(where: list[str], room: dict[str, int], retainers: list[str]) -> str:
    """Why none of a kind's places can take a stack: full, not in the dump, or not a place at all."""
    reasons = []
    for w in where:
        if w in room:
            reasons.append(f"{w} is full")
        elif w in retainers:
            reasons.append(f"{w} is not in the dump (open that retainer once)")
        elif w == SADDLE_GROUP:
            reasons.append("the saddlebag is not in the dump (open it once)")
        else:
            reasons.append(f"{w} is not one of your retainers")
    return " and ".join(reasons) if reasons else "the layout names no place"


def build_plan(inv: Inventory, data: StaticData, result: list[tuple[str, list[dict]]],
               crafts: dict[int, dict], order=None, layout=None, ventures: int | None = None,
               held: dict[int, int] | None = None) -> dict:
    """Steps for one session: sell from the bags, deposit what nothing needs today (only as much
    as the withdrawals and the venture rewards need), withdraw the craft ingredients, craft by
    crafter, run cleanup again. Quantities count every container, so a withdrawal is whatever the
    bags do not already hold. `ventures` is how many stacks the venture rewards may bring into the
    bags; by default VENTURE_STACKS_PER_RETAINER for each retainer. `held` is kept_units: what
    the player keeps is never in the selling lines."""
    held = held or {}
    bag = [e for e in inv.entries if e.container.startswith("Inventory")]
    bag_qty: dict[int, int] = defaultdict(int)
    for e in bag:
        bag_qty[e.item_id] += e.quantity
    free = BAG_CAPACITY - len(bag)

    recipes = {}
    for c in crafts.values():
        recipes[c["recipeId"]] = (data.recipes[c["recipeId"]], c)
    need: dict[int, int] = defaultdict(int)
    for rec, c in recipes.values():
        for i, a in rec.ingredients:
            if not _is_crystal(data, i):
                need[i] += a * c["crafts"]
    products = {c["productId"] for c in crafts.values()}

    # 1. Sell: VENDOR and DISCARD stacks in the bags, unless a craft uses them or adds to them.
    leaving = {(r["itemId"], r["hq"]): r for name, rows in result if name == BAGS_GROUP
               for r in rows if r["action"] in ("VENDOR", "DISCARD")
               and r["itemId"] not in need and r["itemId"] not in products}
    spare = [(leaving[(e.item_id, e.hq)], e) for e in bag
             if (e.item_id, e.hq) in leaving and e.quantity > held.get(id(e), 0)]
    sell = [(r["action"], e) for r, e in spare if not r.get("mgp")]
    cards = [(r["mgp"], e) for r, e in spare if r.get("mgp")]   # sold at the Gold Saucer, not at a retainer
    free_after_sell = free + sum(not held.get(id(e)) for _, e in sell)   # a partly kept stack keeps its slot

    # 3 (computed before 2, which is sized by it). Withdrawals, largest holder first.
    sources = [e for e in inv.entries if (g := cleanup_group(e)) is not None and not g[1] and g[0] != BAGS_GROUP]
    withdraw: dict[str, list[str]] = defaultdict(list)
    new_slots = 0
    short: list[str] = []
    for i in sorted(need, key=lambda i: data.item_name(i).lower()):
        missing = need[i] - bag_qty.get(i, 0)
        if missing <= 0:
            continue
        if bag_qty.get(i, 0) == 0:
            new_slots += 1
        for e in sorted((e for e in sources if e.item_id == i), key=lambda e: -e.quantity):
            if missing <= 0:
                break
            n = min(missing, e.quantity)
            owner = SADDLE_GROUP if cleanup_group(e)[0] == SADDLE_GROUP else e.owner
            withdraw[owner].append(f"{data.item_name(i)} x{n}")
            missing -= n
        if missing > 0:
            short.append(f"{data.item_name(i)} x{missing}")
    # Crafting order: the crafter with the most crafts first, new checkboxes first within one.
    by_job: dict[str, list[tuple[Recipe, dict]]] = defaultdict(list)
    for rec, c in recipes.values():
        by_job[rec.job].append((rec, c))
    jobs = sorted(by_job, key=lambda j: -sum(c["crafts"] for _, c in by_job[j]))
    ordered = [t for job in jobs
               for t in sorted(by_job[job], key=lambda t: (t[1]["section"] != CHECKBOX_SECTION, t[0].level))]

    # Space while crafting in that order, one recipe at a time: the product's stack appears
    # before the inputs run out, then the input stacks that are used up disappear. Counting
    # every product as a new slot overstated the need (29 instead of a handful, 2026-09-24).
    # A product that can be HQ may come out as two stacks, NQ and HQ, since the game never merges
    # them (2026-09-29: HQ Aldgoat Steak, Dried Plums, Growth Formula and Shark Oil each took a
    # second slot, and the bags reached 127 against a predicted 124). So it gets a slot for each
    # quality not already in the bags.
    stock: dict[int, int] = defaultdict(int, bag_qty)
    stacks = {(e.item_id, e.hq) for e in bag} | {(i, False) for i in need}
    for i, n in need.items():
        stock[i] = max(stock[i], n)
    running = peak = 0
    for rec, c in ordered:
        product = data.items.get(rec.result_item)
        kinds = [(rec.result_item, False)] + ([(rec.result_item, True)] if product and product.can_hq else [])
        fresh = sum(1 for k in kinds if k not in stacks)
        stacks.update(kinds)
        peak = max(peak, running + fresh)
        running += fresh
        stock[rec.result_item] += c["crafts"] * rec.amount_result
        for i, a in rec.ingredients:
            if _is_crystal(data, i) or stock[i] <= 0:
                continue
            stock[i] -= a * c["crafts"]
            if stock[i] <= 0:
                running -= 1
    product_slots = peak
    craft_needed = new_slots + product_slots + PLAN_MARGIN if recipes else 0
    # The venture rewards stay in the bags while crafting, so they come on top (#14).
    if ventures is None:
        ventures = VENTURE_STACKS_PER_RETAINER * len(inv.retainers)
    needed = craft_needed + ventures

    # 2. Deposit, only when the bags would not fit the withdrawals and the venture rewards. Candidates: bag stacks of
    # ingredients nothing today uses and nothing sells. Each goes only where the storage layout
    # puts its kind (#13): a place already holding the item takes it without using a slot,
    # otherwise the place with the most free slots. When every place is full, plan asks.
    deposit: dict[str, list[str]] = defaultdict(list)
    ask: dict[str, list[str]] = defaultdict(list)
    deposited = 0
    if free_after_sell < needed:
        shown = {(r["itemId"], r["hq"]) for name, rows in result if name == BAGS_GROUP for r in rows}
        pages = [e for e in inv.entries if e.container.startswith("RetainerPage")]
        saddle = [e for e in inv.entries if cleanup_group(e) == (SADDLE_GROUP, False)]
        # A retainer with nothing at all in the dump was probably never opened: do not treat it
        # as 175 free slots (Kitaret, 2026-09-24).
        captured = {e.owner for e in inv.entries if e.owner}
        room = {n: RETAINER_CAPACITY - sum(1 for e in pages if e.owner == n) for n in inv.retainers if n in captured}
        if saddlebag_read(inv):
            premium = any(e.container.startswith("Premium") for e in saddle)
            room[SADDLE_GROUP] = SADDLEBAG_CAPACITY * (2 if premium else 1) - len(saddle)
        holders: dict[tuple[int, bool], set[str]] = defaultdict(set)
        for e in pages:
            holders[(e.item_id, e.hq)].add(e.owner)
        for e in saddle:
            holders[(e.item_id, e.hq)].add(SADDLE_GROUP)
        names = {n.lower(): n for n in list(inv.retainers) + [SADDLE_GROUP]}

        def allowed(e: Entry) -> tuple[str, list[str]]:
            if layout is None:   # no layout: any captured retainer, as before #13
                return "", sorted(n for n in room if n != SADDLE_GROUP)
            kind, where = layout.places_for(data, e.item_id)
            return kind, [names.get(w.lower(), w) for w in where]

        candidates = [e for e in bag if e.item_id not in need and e.item_id not in products
                      and (e.item_id, e.hq) not in shown and data.uses.get(e.item_id)
                      and not any(w.lower() == "bag" for w in allowed(e)[1])]
        def shown_at(e: Entry) -> tuple:
            p = _pos(e, order)
            tab, _, slot = p.lstrip("t").partition(":")
            return (int(tab), int(slot)) if tab.isdigit() and slot.isdigit() else (99, e.slot)
        candidates.sort(key=lambda e: (not holders[(e.item_id, e.hq)] & set(allowed(e)[1]), shown_at(e)))
        no_room: list[tuple[str, list[str], str]] = []
        for e in candidates:
            if free_after_sell + deposited >= needed:
                break
            kind, where = allowed(e)
            label = _label(data, e.item_id, e.hq, e.quantity) + (f" ({p})" if (p := _pos(e, order)) else "")
            joins = [w for w in where if w in holders[(e.item_id, e.hq)]]
            if joins:
                deposit[f"{joins[0]}, joins a stack already there"].append(label)
                deposited += 1
                continue
            open_ = [w for w in where if room.get(w, 0) > 0]
            if not open_:
                if layout is None:
                    break
                no_room.append((kind, where, label))
                continue
            to = max(open_, key=lambda n: room[n])
            room[to] -= 1
            deposit[to].append(label)
            deposited += 1
        # Only as many questions as the slots still missing once everything that fits is placed.
        for kind, where, label in no_room[:max(needed - free_after_sell - deposited, 0)]:
            ask[f"{kind} ({_why_not(where, room, inv.retainers)})"].append(label)

    fits = free_after_sell + deposited >= needed
    uncaptured = [n for n in inv.retainers if n not in {e.owner for e in inv.entries if e.owner}]
    craft_lines = []
    for job in jobs:
        items = [t for t in ordered if t[0].job == job]
        craft_lines.append(f"{JOB_NAMES.get(job, job)}: " + ", ".join(
            f"{data.item_name(rec.result_item)} x{c['crafts']}" + (" (NEW CHECKBOX)" if c["section"] == CHECKBOX_SECTION else "")
            for rec, c in items))
    return {
        "sellFrees": free_after_sell - free,
        "bagUsed": len(bag), "bagFree": free, "needed": needed, "craftNeeded": craft_needed,
        "ventureSlots": ventures, "freeForVentures": free_after_sell + deposited - craft_needed,
        "withdrawSlots": new_slots, "productSlots": product_slots, "fits": fits, "short": short,
        "sell": [f"{action:7} {_label(data, e.item_id, e.hq, e.quantity - held.get(id(e), 0))}"
                 + (f" ({p})" if (p := _pos(e, order)) else "") for action, e in sell],
        "cards": [f"{_label(data, e.item_id, e.hq, e.quantity - held.get(id(e), 0))}, {mgp:,} MGP each"
                  + (f" ({p})" if (p := _pos(e, order)) else "") for mgp, e in cards],
        "deposit": dict(deposit), "deposited": deposited, "ask": dict(ask),
        "layout": layout.source if layout is not None else "",
        "withdraw": dict(withdraw), "craft": craft_lines, "uncaptured": uncaptured,
        "saddlebagRead": saddlebag_read(inv),
    }


def format_plan(plan: dict, header_first: str) -> str:
    ventures = plan.get("ventureSlots", 0)
    space = f"bags: {plan['bagUsed']} of {BAG_CAPACITY} used; "
    if plan.get("craftNeeded", plan["needed"]):
        space += (f"the crafts need {plan.get('craftNeeded', plan['needed'])} free ({plan['withdrawSlots']} withdrawn stacks, "
                  f"{plan['productSlots']} more at the fullest point of crafting, {PLAN_MARGIN} spare)")
    else:
        space += "no crafts"
    if ventures:
        space += f", and venture rewards {ventures} more (they land in the bags)"
    out = [header_first, space]
    # Said up front, so the bags get room before anyone collects the ventures at the bell (#14).
    if ventures and plan["bagFree"] < ventures:
        warn = (f"WARNING: the bags have {plan['bagFree']} free, but collecting the ventures brings up to "
                f"{ventures} stacks into them. ")
        if plan.get("freeForVentures", 0) >= ventures:
            warn += "Sell and deposit first (below), then collect and resend the ventures."
        else:
            warn += (f"Even after selling and depositing below, only {max(plan.get('freeForVentures', 0), 0)} "
                     "would be free: make room before you collect and resend the ventures.")
        out.append(warn)
    if plan.get("layout"):
        out.append(f"storage layout: {plan['layout']}")
    if plan.get("uncaptured"):
        out.append("WARNING: nothing in the dump for " + ", ".join(plan["uncaptured"])
                   + "; open that retainer once so the plan can deposit there")
    step = 0

    def section(title: str, lines: list[str]) -> None:
        nonlocal step
        step += 1
        out.append("")
        out.append(f"{step}. {title}")
        out.extend("   " + ln for ln in lines)

    if plan["sell"]:
        section(f"Sell from your bags at a retainer (frees {plan['sellFrees']})", plan["sell"])
    if plan.get("cards"):
        section("Sell spare cards to the Triple Triad Trader at the Gold Saucer", plan["cards"])
    if plan["deposit"] or plan.get("ask"):
        lines = []
        for to, items in plan["deposit"].items():
            lines.append(f"{to}:")
            lines.extend("  " + it for it in items)
        for why, items in (plan.get("ask") or {}).items():
            lines.append(f"Decide where these go, the layout has no room for {why}:")
            lines.extend("  " + it for it in items)
        section(f"Deposit (frees {plan['deposited']})", lines)
    if plan["withdraw"]:
        section("Withdraw", [f"{src}: " + ", ".join(items) for src, items in plan["withdraw"].items()])
    if plan["craft"]:
        lines = list(plan["craft"])
        if not plan["fits"]:
            lines.insert(0, "Not enough room for everything at once: withdraw and craft one crafter at a time.")
        section("Craft", lines)
    else:
        section("Craft", ["nothing to craft"])
    if plan["short"]:
        out.append("   (not found anywhere: " + ", ".join(plan["short"]) + ")")
    section("Run cleanup again", [command("cleanup"),
                                  "Products marked 'then sell it' and the remaining LIST stacks are the selling pass."])
    return "\n".join(out)


def run_plan(argv: list[str]) -> int:
    args = build_cleanup_parser("plan").parse_args(argv)
    out = compute_cleanup(args)
    if isinstance(out, int):
        return out
    try:
        layout = load_layout(args.layout)
    except LayoutError as e:
        print(f"error: storage layout: {e}", file=sys.stderr)
        return 2
    plan = build_plan(out["inv"], out["data"], out["result"], out["crafts"], order=out["order"], layout=layout,
                      ventures=args.ventures, held=out["held"])
    if args.json:
        meta = result_meta("plan", out["inv"].written_at, saddlebag_read(out["inv"]))
        write_json_file(args.json, {"meta": meta, "plan": plan})
    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        text = format_plan(plan, out["header"][0].replace("cleanup:", "plan:", 1))
        warnings = [ln for ln in out["header"] if ln.startswith("WARNING")]
        if warnings:   # stale dump, too few retainers: the same warnings cleanup prints
            first, _, rest = text.partition("\n")
            text = "\n".join([first] + warnings + [rest])
        print(text)
    return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=command_prefix(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""Read-only FFXIV inventory advisor. It reads the InventoryAdvisor plugin's state.json and
never touches the game.

commands (add --help after any of them for its options):
  cleanup               one action per stack for recipe materials (food and potions only
                        when a recipe uses them): CRAFT, LIST, VENDOR, DISCARD, USE,
                        in the game's Sort order
                        (KEEP: a cheap stack over 99)
  cleanup keep ITEM     never sell this item (also: cleanup unkeep ITEM, cleanup keep list;
                        keep ITEM --stacks N [--of 99], keep furnishings, keep topsoil)
  verdicts              write cleanup's and gear advice to verdicts.json for the in-game hover line
  plan                  the cleanup list as a numbered checklist for one session
                        (sell, deposit, withdraw, craft), checking bag space
  bagmess               one action per piece of gear (Best, Recipe, Armoire, Glamour,
                        Materia, Expert delivery, Synthesis, Sell)
  bagmess glamour ...   record which looks you want (yes, no, forget, list)
  bagmess keep ITEM     keep a piece of gear (also: bagmess unkeep ITEM, bagmess keep list)
  coffers               which job to open each gear coffer on, checked against
                        everything each job owns, retainers and storage included
  ventures              rank 1-hour procurement ventures by how many new
                        crafting-log recipes they unlock
  batch                 all unfinished crafting-log checkboxes craftable from
                        current holdings (with sub-crafts and pull list)
  market                reprice diff for active listings and best-N candidates
                        to fill empty retainer market slots
  shops ITEM            who sells an item for gil, and what it trades for
  (no command)          the full per-item table: recipes that use each item, done or
                        not, prices, verdict

exit codes: 0 done; 1 nothing matched (no items, or a name matching none or several);
2 could not run (wrong arguments, a missing or unreadable file, a failed download).""",
    )
    p.add_argument("--version", action="version", version=VERSION)
    p.add_argument("--state", type=Path, default=None,
                   help="InventoryAdvisor state.json (default: %%APPDATA%%\\XIVLauncher\\pluginConfigs\\InventoryAdvisor\\state.json)")
    p.add_argument("--itemfdr", type=Path, default=None,
                   help="fallback: parse this ITEMFDR.DAT instead of state.json (no completion data)")
    p.add_argument("--completed", type=Path, default=None,
                   help="JSON list of completed recipe ids (or an object with completedRecipes); overrides state.json")
    p.add_argument("--world", default=None,
                   help="world or data center for prices (default: the character's world, else Aether)")
    p.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR,
                   help=f"where sheets and market responses are cached (default: {DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true", help="re-download the datamining sheets")
    p.add_argument("--no-market", action="store_true", help="skip Universalis entirely (offline)")
    p.add_argument("--only-safe", action="store_true", help="show only SAFE items")
    p.add_argument("--only-ingredients", action="store_true",
                   help="show only items that at least one recipe consumes (gear included if a recipe uses it)")
    p.add_argument("--direct-only", action="store_true",
                   help="old behaviour: only recipes that consume the item itself, ignoring what its products feed")
    p.add_argument("--all-recipes", action="store_true",
                   help="old rule: every recipe counts (master, housing, dyes), not just the level-by-level crafting log")
    p.add_argument("--ignore-book-gated", action="store_true",
                   help="with --all-recipes: recipes behind a master book you do not own no longer block SAFE")
    p.add_argument("--container", action="append", default=[],
                   help="only these containers (prefix match, repeatable or comma-separated): "
                        "Inventory, Inventory2, Retainer, <retainer name>")
    p.add_argument("--json", type=Path, default=None, help="also write the full result as JSON")
    p.add_argument("--csv", type=Path, default=None, help="also write the result as CSV")
    p.add_argument("--no-table", action="store_true", help="do not print the table to stdout")
    return p


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["help"]:
        argv = argv[1:] + ["--help"]
    try:
        return dispatch(argv)
    except (OSError, RuntimeError, json.JSONDecodeError) as e:
        log(f"error: {e}")
        return 2


def dispatch(argv: list[str]) -> int:
    if argv and argv[0] == "cleanup":
        return run_cleanup(argv[1:])
    if argv and argv[0] == "verdicts":
        return run_verdicts(argv[1:])
    if argv and argv[0] == "plan":
        return run_plan(argv[1:])
    if argv and argv[0] == "shops":
        try:
            from advisor import shops
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import shops  # type: ignore[no-redef]
        return shops.run_shops(argv[1:])
    if argv and argv[0] == "coffers":
        try:
            from advisor import coffers
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import coffers  # type: ignore[no-redef]
        return coffers.run_coffers(argv[1:])
    if argv and argv[0] == "bagmess":
        try:
            from advisor import bagmess
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import bagmess  # type: ignore[no-redef]
        return bagmess.run_bagmess(argv[1:])
    if argv and argv[0] == "ventures":
        try:
            from advisor import ventures
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import ventures  # type: ignore[no-redef]
        return ventures.run_ventures(argv[1:])
    if argv and argv[0] == "batch":
        try:
            from advisor import batch
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import batch  # type: ignore[no-redef]
        return batch.run_batch(argv[1:])
    if argv and argv[0] == "market":
        try:
            from advisor import market
        except ImportError:   # run as a script: advisor/ itself is on sys.path
            import market  # type: ignore[no-redef]
        return market.run_market(argv[1:])
    if argv and not argv[0].startswith("-"):
        log(f"unknown command {argv[0]!r}; see: {command('--help')}")
        return 2
    args = build_parser().parse_args(argv)
    filters = [f.strip() for chunk in args.container for f in chunk.split(",") if f.strip()]

    # Inventory ------------------------------------------------------------
    if args.itemfdr:
        inv = load_itemfdr(args.itemfdr)
    else:
        state_path = args.state or default_state_path()
        if not state_path.exists():
            log(f"state.json not found at {state_path}; pass --state or --itemfdr <ITEMFDR.DAT>")
            return 2
        inv = load_state(state_path)
    if args.completed:
        inv.completed = load_completed(args.completed)

    needs_saddlebag = (not filters
                       or any(c.lower().startswith(f.lower()) for f in filters for c in SADDLEBAG_CONTAINERS))
    saddle_read = saddlebag_read(inv)
    stacks = aggregate(inv.entries, filters)
    if not stacks:
        if needs_saddlebag and not saddle_read:
            log(f"WARNING: {SADDLEBAG_WARNING}")
        log("no items matched")
        return 1

    # Static data ----------------------------------------------------------
    csv_dir = ensure_sheets(args.cache_dir, refresh=args.refresh_static, game_version=inv.game_version)
    data = load_static(csv_dir)

    # Market -----------------------------------------------------------------
    scope = args.world or inv.world or DEFAULT_SCOPE
    market: dict[int, dict | None] | None = None
    marketable: set[int] | None = None
    if not args.no_market:
        try:
            marketable = get_marketable(args.cache_dir)
            ids = [s.item_id for s in stacks if s.item_id in marketable]
            market = get_market(args.cache_dir, scope, ids)
        except Exception as e:  # network trouble should not kill the verdicts
            log(f"market lookup failed ({e}); continuing without prices")
            market, marketable = None, marketable

    rows = analyse(stacks, data, inv.completed, market, marketable,
                   books=inv.books, ignore_book_gated=args.ignore_book_gated,
                   direct_only=args.direct_only, all_recipes=args.all_recipes)
    if args.only_safe:
        rows = [r for r in rows if r["verdict"] == "SAFE"]
    if args.only_ingredients:
        rows = [r for r in rows if r["uses"] > 0]

    meta = {
        **result_meta("table"),
        "source": inv.source,
        "writtenAt": inv.written_at,
        "character": inv.character,
        "marketScope": None if args.no_market else scope,
        "completionKnown": inv.completed is not None,
        "saddlebagRead": saddle_read,
        "containerFilter": filters,
        "onlySafe": args.only_safe,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    if args.json:
        write_json(args.json, rows, meta)
    if args.csv:
        write_csv(args.csv, rows)

    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        who = inv.character.get("name") if inv.character else None
        head = f"{len(rows)} stacks from {inv.source}"
        if who:
            head += f" ({who} @ {inv.world})"
        if inv.completed is None:
            head += "; completion unknown (no completedRecipes)"
        else:
            head += f"; {len(inv.completed)} recipes completed"
        head += "; prices: " + ("off" if args.no_market else scope)
        print(head)
        if needs_saddlebag and not saddle_read:
            print(f"WARNING: {SADDLEBAG_WARNING}")
        print(format_table(rows))
        counts = defaultdict(int)
        for r in rows:
            counts[r["verdict"]] += 1
        print("verdicts: " + ", ".join(f"{k} {counts[k]}" for k in ("SAFE", "OPEN", "UNKNOWN") if counts[k]))
    return 0


if __name__ == "__main__":
    sys.exit(run())
