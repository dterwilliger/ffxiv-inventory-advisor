"""Verify latest.zip packs the advisor + embeddable Python and matches source JSON on all 10 reports.

Runs every report documented in advisor/SCRIPTING.md from both the source repository and the
extracted latest.zip (using its bundled python.exe with system Python removed from PATH) on
synthetic data, and fails unless exit codes and JSON outputs match apart from run-time timestamps.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

try:
    from tools import itemodr_parse as _itemodr
except ImportError:
    import itemodr_parse as _itemodr  # type: ignore[no-redef]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ZIP = REPO_ROOT / "plugin" / "InventoryAdvisor" / "bin" / "Release" / "InventoryAdvisor" / "latest.zip"
DEFAULT_SPEC = REPO_ROOT / "tools" / "python-runtime.json"

REQUIRED_ADVISOR_FILES = (
    "advisor/__init__.py",
    "advisor/advisor.py",
    "advisor/bagmess.py",
    "advisor/batch.py",
    "advisor/coffers.py",
    "advisor/decision.py",
    "advisor/layout.json",
    "advisor/layout.py",
    "advisor/market.py",
    "advisor/shops.py",
    "advisor/ventures.py",
    "advisor/window.py",
    "tools/itemodr_parse.py",
    "tools/itemfdr_parse.py",
)

FORBIDDEN_ZIP_PATTERNS = (
    re.compile(r"^advisor/test_.*\.py$", re.IGNORECASE),
    re.compile(r"^advisor/conftest\.py$", re.IGNORECASE),
    re.compile(r"^python/\.runtime-stamp\.json$", re.IGNORECASE),
)

HEADER_AGE_RE = re.compile(r"written \d+ min ago")


def _norm_zip_name(name: str) -> str:
    return name.replace("\\", "/")


def verify_zip_contents(zip_path: Path, pth_file: str) -> dict[str, Any]:
    """Verify latest.zip contains plugin, advisor, tools, and pinned Python runtime files."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Plugin zip not found: {zip_path}")
    required = {
        "InventoryAdvisor.dll",
        "InventoryAdvisor.json",
        "InventoryAdvisor.deps.json",
        "python/python.exe",
        "python/LICENSE.txt",
        f"python/{pth_file}",
        *REQUIRED_ADVISOR_FILES,
    }
    with zipfile.ZipFile(zip_path, "r") as zf:
        by_norm = {_norm_zip_name(name): name for name in zf.namelist()}
        missing = sorted(required - set(by_norm))
        if missing:
            raise ValueError(f"{zip_path} is missing required packed entries: {', '.join(missing)}")
        forbidden = sorted(
            norm for norm in by_norm if any(pat.match(norm) for pat in FORBIDDEN_ZIP_PATTERNS)
        )
        if forbidden:
            raise ValueError(f"{zip_path} contains forbidden entries: {', '.join(forbidden)}")
        manifest = json.loads(zf.read(by_norm["InventoryAdvisor.json"]).decode("utf-8-sig"))
    if not isinstance(manifest, dict) or not manifest.get("AssemblyVersion"):
        raise ValueError(f"{zip_path} has invalid InventoryAdvisor.json")
    return manifest


def _write_csv(path: Path, headers: list[str], rows: list[list[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["key"] + [str(i) for i in range(len(headers) - 1)])
        writer.writerow(headers)
        writer.writerow(["int32"] * len(headers))
        for row in rows:
            writer.writerow(row)


def _build_synthetic_itemodr(path: Path) -> Path:
    """Build a synthetic ITEMODR.DAT (matching tools/test_itemodr_parse.py) so parity exercises tools/itemodr_parse.py."""
    header = bytes.fromhex("07006800053b0000cb1d000000000000")

    def grid(containers: int, slots: int) -> list[tuple[int, int]]:
        return [(c, s) for c in range(containers) for s in range(slots)]

    def enc_list(coords: list[tuple[int, int]]) -> bytes:
        out = bytes([_itemodr.TAG_LIST, 4]) + struct.pack("<I", len(coords))
        for container, slot in coords:
            out += bytes([_itemodr.TAG_ENTRY, 4]) + struct.pack("<HH", slot, container)
        return out

    lists = [list(reversed(grid(4, 35)))]     # Player bags (reversed so positions are non-trivial)
    lists += [grid(1, 50)]                    # ArmoryMain
    lists += [grid(1, 35) for _ in range(9)]  # Head .. Wrist
    lists += [grid(1, 50), grid(1, 26)]       # Ring, SoulCrystal
    lists += [grid(2, 35), list(reversed(grid(2, 35)))]  # SaddleBag, PremiumSaddlebag

    ret_coords = list(reversed(grid(7, 25)))
    retainers_block = (
        bytes([_itemodr.TAG_RETAINERS, 4])
        + struct.pack("<I", 1)
        + bytes([_itemodr.TAG_RETAINER, 8])
        + struct.pack("<Q", 1)
        + enc_list(ret_coords)
    )
    body = bytes([0x8C, _itemodr.TAG_UNKNOWN, 4]) + b"\x68\x00\x00\x00"
    for coords in lists:
        body += enc_list(coords)
    body += retainers_block + bytes([_itemodr.TAG_END]) + b"\x73" * 3
    path.write_bytes(header + bytes(b ^ _itemodr.XOR_KEY for b in body))
    return path


def build_synthetic_fixture(root: Path) -> tuple[Path, Path, Path]:
    """Create a self-contained synthetic state.json, offline CSV sheet cache, and ITEMODR.DAT for all 10 reports."""
    cache_dir = root / "cache"
    csv_dir = cache_dir / "csv"

    _write_csv(
        csv_dir / "ItemUICategory.csv",
        ["#", "Name", "OrderMajor", "OrderMinor"],
        [
            [48, "Stone", 1, 1],
            [49, "Metal", 1, 2],
            [35, "Body", 2, 1],
            [61, "Miscellany", 3, 1],
        ],
    )
    for sheet, column in (("Quest", "#"), ("BuddyItem", "Item"), ("RacingChocoboItem", "Item")):
        _write_csv(csv_dir / f"{sheet}.csv", [column], [])   # what a quest or a chocobo takes: nothing here
    _write_csv(
        csv_dir / "ItemSortCategory.csv",
        ["#", "Param"],
        [[1, 1], [2, 2], [3, 3]],
    )
    _write_csv(
        csv_dir / "CraftType.csv",
        ["#", "Name"],
        [
            [0, "Woodworking"],
            [1, "Smithing"],
            [2, "Armorcraft"],
            [3, "Goldsmithing"],
            [4, "Leatherworking"],
            [5, "Clothcraft"],
            [6, "Alchemy"],
            [7, "Cooking"],
        ],
    )
    _write_csv(csv_dir / "SecretRecipeBook.csv", ["#", "Name"], [[1, "Master Blacksmith I"]])
    _write_csv(
        csv_dir / "RecipeLevelTable.csv",
        ["#", "ClassJobLevel", "Stars"],
        [[1, 1, 0], [10, 10, 0], [50, 50, 0]],
    )
    _write_csv(
        csv_dir / "RecipeNotebookList.csv",
        ["#", "Recipe[0]", "Recipe[1]"],
        [[0, 101, 102], [40, 103, 0]],
    )
    _write_csv(
        csv_dir / "EquipSlotCategory.csv",
        ["#", "MainHand", "OffHand", "Head", "Body", "Hands", "Waist", "Legs", "Feet", "Ears", "Neck", "Wrists", "FingerL", "FingerR", "SoulCrystal"],
        [
            [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            [4, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
        ],
    )
    _write_csv(
        csv_dir / "ClassJob.csv",
        ["#", "Abbreviation", "PrimaryStat"],
        [
            [1, "GLA", 1],
            [8, "CRP", 70],
            [9, "BSM", 70],
            [19, "PLD", 1],
            [24, "WHM", 5],
        ],
    )
    _write_csv(
        csv_dir / "ClassJobCategory.csv",
        ["#", "Name", "GLA", "PLD", "WHM", "BSM", "CRP"],
        [
            [1, "All Classes", "True", "True", "True", "True", "True"],
            [2, "GLA PLD", "True", "True", "False", "False", "False"],
        ],
    )
    _write_csv(
        csv_dir / "Item.csv",
        [
            "#", "Name", "Description", "ItemUICategory", "ItemSortCategory", "PriceLow", "PriceMid",
            "IsUntradable", "IsUnique", "IsIndisposable", "CanBeHq", "LevelItem", "LevelEquip",
            "EquipSlotCategory", "ClassJobCategory", "Rarity", "Desynth", "ClassJobRepair", "IsGlamorous",
            "DamagePhys", "DamageMag", "DefensePhys",
            "BaseParam[0]", "BaseParamValue[0]", "BaseParamSpecial[0]", "BaseParamValueSpecial[0]",
        ],
        [
            [5106, "Copper Ore", "Raw copper ore.", 48, 1, 1, 2, "False", "False", "False", "True", 1, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
            [5056, "Bronze Ingot", "Refined bronze ingot.", 49, 1, 3, 9, "False", "False", "False", "True", 1, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
            [5111, "Tin Ore", "Raw tin ore.", 48, 1, 2, 4, "False", "False", "False", "True", 1, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
            [5120, "Iron Ore", "Raw iron ore.", 48, 1, 4, 18, "False", "False", "False", "True", 10, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
            [5057, "Iron Ingot", "Refined iron ingot.", 49, 1, 8, 68, "False", "False", "False", "True", 10, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
            [20001, "Fixture Tunic", "Sturdy tank tunic.", 35, 2, 100, 500, "False", "False", "False", "True", 50, 50, 4, 2, 1, 1, 9, "True", 0, 0, 80, 1, 20, 1, 22],
            [20002, "Old Tunic", "Worn tank tunic.", 35, 2, 20, 100, "False", "False", "False", "True", 10, 10, 4, 2, 1, 1, 9, "True", 0, 0, 20, 1, 5, 1, 6],
            [20010, "Fixture Body Coffer (IL 50)", "A coffer containing body gear. Required level: 50. IL 50.", 61, 3, 0, 0, "True", "False", "False", "False", 1, 1, 0, 0, 1, 0, 0, "False", 0, 0, 0, 0, 0, 0, 0],
        ],
    )
    _write_csv(
        csv_dir / "Recipe.csv",
        [
            "#", "CraftType", "RecipeLevelTable", "ItemResult", "AmountResult", "SecretRecipeBook",
            "ItemIngredient[0]", "AmountIngredient[0]", "ItemIngredient[1]", "AmountIngredient[1]",
        ],
        [
            [101, 1, 1, 5056, 1, 0, 5106, 2, 5111, 1],
            [102, 1, 10, 5057, 1, 0, 5120, 3, 0, 0],
            [103, 1, 1, 5056, 1, 0, 5106, 1, 0, 0],
        ],
    )
    # The window's recipe check: what the item level lets the body slot hold, and one Craftsmanship materia.
    _write_csv(csv_dir / "ItemLevel.csv", ["#", "Craftsmanship", "Control"], [[10, 40, 40], [50, 200, 200]])
    _write_csv(csv_dir / "BaseParam.csv", ["#", "Name", "ChestPercent"], [[70, "Craftsmanship", 500], [71, "Control", 500]])
    _write_csv(csv_dir / "Materia.csv", ["#", "BaseParam", "Value[0]"], [[21, 70, 3]])
    _write_csv(csv_dir / "Cabinet.csv", ["#", "Item"], [[1, 20002]])
    _write_csv(csv_dir / "GCSupplyDutyReward.csv", ["#", "SealsExpertDelivery"], [[50, 500], [10, 100]])
    _write_csv(csv_dir / "MirageStoreSetItem.csv", ["#", "MainHand", "Body"], [[1, 0, 0]])
    _write_csv(
        csv_dir / "RetainerTask.csv",
        ["#", "IsRandom", "MaxTimemin", "VentureCost", "ClassJobCategory", "Task", "RetainerLevel"],
        [[1, "False", 60, 1, 17, 1, 10]],
    )
    _write_csv(
        csv_dir / "RetainerTaskNormal.csv",
        ["#", "Item", "Quantity[0]", "Quantity[1]", "Quantity[2]", "Quantity[3]", "Quantity[4]", "GatheringLog", "FishingLog"],
        [[1, 5120, 5, 10, 15, 20, 30, 0, 0]],
    )
    # Minimal shop sheets with Copper Ore sold by a city vendor.
    _write_csv(csv_dir / "ENpcBase.csv", ["#", "ENpcData[0]"], [[1000001, 262145]])
    _write_csv(csv_dir / "ENpcResident.csv", ["#", "Singular"], [[1000001, "Fixture Merchant"]])
    _write_csv(csv_dir / "GilShop.csv", ["#", "Name", "Quest", "AcceptTalk"], [[262145, "Fixture Shop", 0, 0]])
    _write_csv(csv_dir / "GilShopItem.csv", ["#", "Item", "QuestRequired[0]", "AchievementRequired", "StateRequired"], [["262145.0", 5106, 0, 0, 0]])
    _write_csv(csv_dir / "SpecialShop.csv", ["#", "Name"], [])
    _write_csv(csv_dir / "TopicSelect.csv", ["#", "Shop[0]"], [])
    _write_csv(csv_dir / "PreHandler.csv", ["#", "Target"], [])
    _write_csv(csv_dir / "CustomTalk.csv", ["#", "SpecialLinks"], [])
    _write_csv(csv_dir / "CustomTalkNestHandlers.csv", ["#", "NestHandler"], [])
    _write_csv(csv_dir / "InclusionShop.csv", ["#", "Category[0]"], [])
    _write_csv(csv_dir / "InclusionShopCategory.csv", ["#", "InclusionShopSeries"], [])
    _write_csv(csv_dir / "InclusionShopSeries.csv", ["#", "SpecialShop"], [])
    _write_csv(csv_dir / "FateShop.csv", ["#", "SpecialShop[0]"], [])
    _write_csv(csv_dir / "Level.csv", ["#", "Type", "Object", "Map"], [[1, 8, 1000001, 1]])
    _write_csv(csv_dir / "Map.csv", ["#", "PlaceName"], [[1, 1]])
    _write_csv(csv_dir / "PlaceName.csv", ["#", "Name"], [[1, "Limsa Lominsa Lower Decks"]])

    fixture_game_version = "2026.12.25.0000.0000"
    sheet_versions = {p.stem: fixture_game_version for p in csv_dir.glob("*.csv")}
    (csv_dir / "sheet_versions.json").write_text(json.dumps(sheet_versions) + "\n", encoding="utf-8")

    state = {
        "version": 1,
        "writtenAt": "2026-12-25T12:00:00Z",
        "gameVersion": fixture_game_version,
        "character": {
            "name": "Fixture Character",
            "world": "Adamantoise",
            "currentWorld": "Adamantoise",
            "contentId": 18000000000000001,
            "level": 50,
            "classJob": "PLD",
        },
        "saddlebagLoaded": True,
        "inventory": [
            {"container": "Inventory1", "slot": 0, "itemId": 5106, "quantity": 10, "hq": False},
            {"container": "Inventory1", "slot": 1, "itemId": 5111, "quantity": 5, "hq": False},
            {"container": "Inventory1", "slot": 2, "itemId": 5120, "quantity": 6, "hq": False},
            {"container": "Inventory1", "slot": 3, "itemId": 20002, "quantity": 1, "hq": False},
            {"container": "Inventory1", "slot": 4, "itemId": 20010, "quantity": 1, "hq": False},
            {"container": "ArmoryBody", "slot": 0, "itemId": 20001, "quantity": 1, "hq": False},
        ],
        "retainers": {
            "1": {
                "name": "Fixtureret",
                "seenAt": "2026-12-25T11:55:00Z",
                "classJob": "MIN",
                "level": 50,
                "ventureId": 0,
                "marketItemCount": 1,
                "gil": 1000,
                "items": [
                    {"container": "RetainerPage1", "slot": 0, "itemId": 5106, "quantity": 20, "hq": False},
                    {"container": "RetainerMarket", "slot": 0, "itemId": 5056, "quantity": 2, "hq": False, "price": 500},
                ],
            }
        },
        "completedRecipes": [101],
        "unlockedSecretRecipeBooks": [],
        "jobLevels": {"PLD": 50, "GLA": 50, "BSM": 50, "MIN": 50},
        "gearsets": [
            {"id": 0, "name": "PLD", "classJob": "PLD", "items": [{"slot": "Body", "itemId": 20001, "hq": False}]}
        ],
        "armoire": {"seenAt": "2026-12-25T11:50:00Z", "complete": True, "items": []},
        "glamourDresser": {"seenAt": "2026-12-25T11:50:00Z", "items": []},
        "recommended": {},
        "progress": {"grandCompany": 1, "grandCompanyRank": 11, "desynthesisUnlocked": True},
        "errors": [],
    }
    state_path = root / "state.json"
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    itemodr_path = _build_synthetic_itemodr(root / "ITEMODR.DAT")
    return state_path, cache_dir, itemodr_path


def build_isolated_env(home_dir: Path, *, strip_system_python: bool) -> dict[str, str]:
    """Environment isolated from the player's own files, optionally with system Python stripped from PATH."""
    env = dict(os.environ)
    appdata = home_dir / "appdata"
    appdata.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(home_dir)
    env["USERPROFILE"] = str(home_dir)
    env["APPDATA"] = str(appdata)
    env["LOCALAPPDATA"] = str(home_dir / "localappdata")
    env["XDG_CONFIG_HOME"] = str(home_dir / ".config")
    env["XDG_CACHE_HOME"] = str(home_dir / ".cache")
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    if strip_system_python and "PATH" in env:
        kept: list[str] = []
        for entry in env["PATH"].split(os.pathsep):
            if not entry:
                continue
            p = Path(entry)
            if any((p / exe).exists() for exe in ("python.exe", "python3.exe", "py.exe", "python", "python3")):
                continue
            kept.append(entry)
        env["PATH"] = os.pathsep.join(kept)
    return env


def normalize_report_json(mode: str, payload: Any) -> Any:
    """Strip only run-time timestamps so source and packed JSON can be compared for exact parity."""
    data = copy.deepcopy(payload)
    if isinstance(data, dict):
        if mode == "verdicts" and "writtenAt" in data:
            data["writtenAt"] = "<RUNTIME>"
        meta = data.get("meta")
        if isinstance(meta, dict):
            if "generatedAt" in meta:
                meta["generatedAt"] = "<RUNTIME>"
            if isinstance(meta.get("header"), str):
                meta["header"] = HEADER_AGE_RE.sub("written <MIN> min ago", meta["header"])
    return data


def report_specs(state_path: Path, cache_dir: Path, itemodr_path: Path, out_dir: Path) -> list[tuple[str, list[str], Path]]:
    """All 10 reports documented in advisor/SCRIPTING.md."""
    common = ["--state", str(state_path), "--cache-dir", str(cache_dir), "--no-table"]
    pos = ["--itemodr", str(itemodr_path)]
    specs: list[tuple[str, list[str], Path]] = [
        ("table", [*common, "--no-market", "--json", str(out_dir / "table.json")], out_dir / "table.json"),
        ("cleanup", ["cleanup", *common, "--no-market", *pos, "--json", str(out_dir / "cleanup.json")], out_dir / "cleanup.json"),
        ("verdicts", ["verdicts", *common, "--no-market", *pos, "--out", str(out_dir / "verdicts-out.json"), "--json", str(out_dir / "verdicts.json")], out_dir / "verdicts.json"),
        ("plan", ["plan", *common, "--no-market", *pos, "--json", str(out_dir / "plan.json")], out_dir / "plan.json"),
        ("bagmess", ["bagmess", *common, "--no-market", "--json", str(out_dir / "bagmess.json")], out_dir / "bagmess.json"),
        ("coffers", ["coffers", *common, "--no-market", "--json", str(out_dir / "coffers.json")], out_dir / "coffers.json"),
        ("ventures", ["ventures", *common, "--json", str(out_dir / "ventures.json")], out_dir / "ventures.json"),
        ("batch", ["batch", *common, *pos, "--json", str(out_dir / "batch.json")], out_dir / "batch.json"),
        ("market", ["market", *common, "--no-market", "--json", str(out_dir / "market.json")], out_dir / "market.json"),
        ("shops", ["shops", "Copper Ore", "--cache-dir", str(cache_dir), "--no-table", "--json", str(out_dir / "shops.json")], out_dir / "shops.json"),
    ]
    return specs


def run_advisor_cmd(exe: Path, script: Path, args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(exe), str(script), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def verify_packed_zip(
    zip_path: Path,
    *,
    spec_path: Path = DEFAULT_SPEC,
) -> list[str]:
    """Extract zip_path and verify all 10 SCRIPTING.md reports match source JSON apart from run times."""
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    manifest = verify_zip_contents(zip_path, spec["pth_file"])
    expected_version = str(manifest["AssemblyVersion"])
    src_py = Path(sys.executable)
    src_script = REPO_ROOT / "advisor" / "advisor.py"

    with tempfile.TemporaryDirectory(prefix="verify-packed-") as tmp_str:
        tmp = Path(tmp_str)
        extracted = tmp / "extracted"
        extracted.mkdir()
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extracted)

        packed_py = extracted / "python" / "python.exe"
        packed_script = extracted / "advisor" / "advisor.py"
        if not packed_py.is_file():
            raise FileNotFoundError(f"Extracted zip missing {packed_py}")

        shared_home = tmp / "home"
        src_env = build_isolated_env(shared_home, strip_system_python=False)
        packed_env = build_isolated_env(shared_home, strip_system_python=True)

        # 1. Verify --version matches AssemblyVersion from both source and packed copies.
        for label, exe, script, env, cwd in (
            ("source", src_py, src_script, src_env, REPO_ROOT),
            ("packed", packed_py, packed_script, packed_env, extracted),
        ):
            ver_res = run_advisor_cmd(exe, script, ["--version"], env, cwd)
            if ver_res.returncode != 0:
                raise RuntimeError(f"{label} --version failed (rc={ver_res.returncode}): {ver_res.stderr}")
            got_ver = ver_res.stdout.strip()
            if got_ver != expected_version:
                raise ValueError(f"{label} --version returned {got_ver!r}, expected {expected_version!r}")

        # 2. Verify packed unknown command prints a runnable command using packed python.exe (not bare 'python ').
        unk_res = run_advisor_cmd(packed_py, packed_script, ["__no_such_command__"], packed_env, extracted)
        if unk_res.returncode != 2:
            raise RuntimeError(f"packed unknown command returned rc={unk_res.returncode}, expected 2")
        if str(packed_py) not in unk_res.stderr:
            raise ValueError(
                f"packed unknown command stderr did not reference packed python.exe ({packed_py}): {unk_res.stderr!r}"
            )

        # 3. Run all 10 SCRIPTING.md reports on identical synthetic data and compare normalized JSON.
        state_path, cache_dir, itemodr_path = build_synthetic_fixture(tmp / "fixture")
        src_out = tmp / "out-src"
        packed_out = tmp / "out-packed"
        src_out.mkdir()
        packed_out.mkdir()

        checked: list[str] = []
        for (mode, src_args, src_json_path), (_, packed_args, packed_json_path) in zip(
            report_specs(state_path, cache_dir, itemodr_path, src_out),
            report_specs(state_path, cache_dir, itemodr_path, packed_out),
        ):
            r_src = run_advisor_cmd(src_py, src_script, src_args, src_env, REPO_ROOT)
            r_packed = run_advisor_cmd(packed_py, packed_script, packed_args, packed_env, extracted)
            if r_src.returncode != 0 or r_packed.returncode != 0:
                raise RuntimeError(
                    f"Report {mode!r} failed: source rc={r_src.returncode} ({r_src.stderr.strip()!r}), "
                    f"packed rc={r_packed.returncode} ({r_packed.stderr.strip()!r})"
                )
            src_data = normalize_report_json(mode, json.loads(src_json_path.read_text(encoding="utf-8")))
            packed_data = normalize_report_json(mode, json.loads(packed_json_path.read_text(encoding="utf-8")))
            if src_data != packed_data:
                raise ValueError(
                    f"Report {mode!r} JSON mismatch between source and packed copy:\n"
                    f"source: {json.dumps(src_data, sort_keys=True)[:500]}\n"
                    f"packed: {json.dumps(packed_data, sort_keys=True)[:500]}"
                )
            checked.append(mode)

    return checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify latest.zip packs the advisor + embeddable Python and matches source JSON on all 10 reports."
    )
    parser.add_argument("--zip", type=Path, default=DEFAULT_ZIP, help="Path to packaged latest.zip")
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC, help="Path to tools/python-runtime.json")
    args = parser.parse_args(argv)

    try:
        checked = verify_packed_zip(args.zip, spec_path=args.spec)
        print(f"Packed advisor parity check passed ({len(checked)} reports): {', '.join(checked)}")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
