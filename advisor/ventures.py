"""Ventures: rank 1-hour procurement ventures by new crafting-log recipes unlocked (Refs #11).

Reads state.json (holdings, completed recipes, job levels, gatheredItems, caughtFish, and optional
retainer classJob/level) plus the RetainerTask and RetainerTaskNormal sheets. For each eligible
1-hour procurement venture, simulates adding its yield to current holdings and counts how many
previously uncraftable unfinished level-log recipes become craftable (including sub-crafts and
crystals). Read-only, like the rest of the advisor.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]

VENTURE_SHEETS = ["RetainerTask", "RetainerTaskNormal"]

# RetainerTask.ClassJobCategory values for non-random procurement ventures
CAT_MINING = 17
CAT_BOTANY = 18
CAT_FISHING = 19
CAT_HUNTING = 34

KIND_BY_CAT = {
    CAT_HUNTING: "hunting",
    CAT_MINING: "mining",
    CAT_BOTANY: "botany",
    CAT_FISHING: "fishing",
}

CAT_BY_KIND = {v: k for k, v in KIND_BY_CAT.items()}

GATHERER_JOBS = {"MIN": "mining", "BTN": "botany", "FSH": "fishing"}
CRAFTER_JOBS = set(adv.CRAFT_ABBR.values())

# Containers whose stacks count as available crafting stock (never market listings or equipped gear).
STOCK_CONTAINERS = {
    "Inventory1", "Inventory2", "Inventory3", "Inventory4",
    "SaddleBag1", "SaddleBag2", "PremiumSaddleBag1", "PremiumSaddleBag2",
    "RetainerPage1", "RetainerPage2", "RetainerPage3", "RetainerPage4",
    "RetainerPage5", "RetainerPage6", "RetainerPage7",
    "Crystals", "RetainerCrystals",
}


@dataclass
class VentureTask:
    task_id: int
    normal_id: int
    item_id: int
    kind: str                       # hunting, mining, botany, fishing
    retainer_level: int
    venture_cost: int
    duration_min: int
    gathering_log: int = 0          # GatheringItem row id (0 if none)
    fishing_log: int = 0            # FishParameter row id (0 if none)
    quantities: tuple[int, ...] = (0, 0, 0, 0, 0)

    def yield_for_tier(self, tier: int) -> int:
        if not self.quantities:
            return 0
        idx = max(0, min(tier, len(self.quantities) - 1))
        q = self.quantities[idx]
        if q > 0:
            return q
        for val in reversed(self.quantities):
            if val > 0:
                return val
        return 0


@dataclass
class RetainerSpec:
    name: str
    job: str                        # e.g. "WHM", "BTN", "MIN", "FSH"
    level: int
    kind: str                       # hunting, mining, botany, fishing
    source: str = "state"           # state, override, inferred


def ensure_venture_sheets(cache_dir: Path, refresh: bool = False) -> Path:
    csv_dir = cache_dir / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    for name in VENTURE_SHEETS:
        target = csv_dir / f"{name}.csv"
        if refresh or not target.exists():
            adv.log(f"downloading {name}.csv ...")
            target.write_text(adv.fetch_sheet_text(name), encoding="utf-8")
    return csv_dir


def load_ventures(csv_dir: Path) -> list[VentureTask]:
    """Load 1-hour targeted procurement ventures from RetainerTask + RetainerTaskNormal."""
    i, b = adv._to_int, adv._to_bool
    normals: dict[int, dict[str, str]] = {}
    for row in adv.read_sheet(csv_dir / "RetainerTaskNormal.csv"):
        nid = i(row.get("#", "0"))
        if nid > 0:
            normals[nid] = row

    tasks: list[VentureTask] = []
    for row in adv.read_sheet(csv_dir / "RetainerTask.csv"):
        if b(row.get("IsRandom", "False")):
            continue
        duration = i(row.get("MaxTimemin", "0"))
        cost = i(row.get("VentureCost", "0"))
        if duration != 60 or cost != 1:
            continue
        cat = i(row.get("ClassJobCategory", "0"))
        kind = KIND_BY_CAT.get(cat)
        if not kind:
            continue
        nid = i(row.get("Task", "0"))
        normal = normals.get(nid)
        if not normal:
            continue
        item_id = i(normal.get("Item", "0"))
        if item_id <= 0:
            continue
        qtys = tuple(i(normal.get(f"Quantity[{k}]", "0")) for k in range(5))
        if max(qtys) <= 0:
            continue
        tasks.append(VentureTask(
            task_id=i(row.get("#", "0")),
            normal_id=nid,
            item_id=item_id,
            kind=kind,
            retainer_level=i(row.get("RetainerLevel", "1"), 1),
            venture_cost=cost,
            duration_min=duration,
            gathering_log=i(normal.get("GatheringLog", "0")),
            fishing_log=i(normal.get("FishingLog", "0")),
            quantities=qtys,
        ))
    return tasks


def job_to_kind(job: str) -> str | None:
    j = job.upper()
    if j in GATHERER_JOBS:
        return GATHERER_JOBS[j]
    if j in CRAFTER_JOBS or not j:
        return None
    return "hunting"


def parse_retainer_override(spec: str) -> RetainerSpec:
    """Parse 'Name=JOB:LEVEL' (e.g. 'Kitaret=WHM:100')."""
    if "=" not in spec or ":" not in spec.split("=", 1)[1]:
        raise ValueError(f"invalid --retainer '{spec}'; expected Name=JOB:LEVEL")
    name, rest = spec.split("=", 1)
    job_raw, lv_raw = rest.rsplit(":", 1)
    job = job_raw.strip().upper()
    kind = job_to_kind(job)
    if not kind:
        raise ValueError(f"invalid retainer job '{job}' in '{spec}' (must be combat or MIN/BTN/FSH)")
    level = int(lv_raw.strip())
    if level <= 0:
        raise ValueError(f"invalid retainer level '{lv_raw}' in '{spec}'")
    return RetainerSpec(name=name.strip(), job=job, level=level, kind=kind, source="override")


def resolve_retainers(inv: adv.Inventory, overrides: list[str] | None = None) -> tuple[list[RetainerSpec], str]:
    """Determine retainer jobs/levels from CLI overrides, state.json metadata, or player job levels."""
    parsed: dict[str, RetainerSpec] = {}
    for raw in overrides or []:
        r = parse_retainer_override(raw)
        parsed[r.name] = r

    for name in inv.retainers:
        if name in parsed:
            continue
        meta = inv.retainer_meta.get(name) or {}
        job = str(meta.get("classJob") or "").upper()
        level = adv._to_int(str(meta.get("level") or 0), 0)
        kind = job_to_kind(job)
        if kind and level > 0:
            parsed[name] = RetainerSpec(name=name, job=job, level=level, kind=kind, source="state")

    if parsed:
        sources = sorted({r.source for r in parsed.values()})
        return list(parsed.values()), ", ".join(sources)

    # Fallback when state.json has no retainer job/level yet: use player's job levels as upper bounds.
    inferred: list[RetainerSpec] = []
    combat_lv = max((lv for j, lv in inv.job_levels.items()
                     if j not in GATHERER_JOBS and j not in CRAFTER_JOBS), default=0)
    if combat_lv > 0:
        inferred.append(RetainerSpec(name="(any combat)", job="DoW/DoM", level=combat_lv,
                                     kind="hunting", source="inferred"))
    for j, k in (("MIN", "mining"), ("BTN", "botany"), ("FSH", "fishing")):
        lv = inv.job_levels.get(j, 0)
        if lv > 0:
            inferred.append(RetainerSpec(name=f"(any {j})", job=j, level=lv, kind=k, source="inferred"))
    return inferred, "inferred from player jobLevels (pass --retainer Name=JOB:LEVEL for exact retainers)"


def stock_from_inventory(inv: adv.Inventory) -> dict[int, int]:
    """Total available crafting stock across bags, saddlebag, retainers, and crystals."""
    totals: dict[int, int] = defaultdict(int)
    for e in inv.entries:
        if e.container in STOCK_CONTAINERS:
            totals[e.item_id] += e.quantity
    return dict(totals)


def _try_consume(
    item_id: int,
    qty: int,
    stock: dict[int, int],
    data: adv.StaticData,
    job_levels: dict[str, int],
    depth: int,
    visiting: set[int],
    max_depth: int = 4,
) -> bool:
    """Try to satisfy `qty` of `item_id` from `stock` (mutating `stock`), crafting sub-recipes if needed."""
    have = stock.get(item_id, 0)
    if have >= qty:
        stock[item_id] = have - qty
        return True
    short = qty - have
    if depth >= max_depth or item_id in visiting or adv._is_crystal(data, item_id):
        return False
    recipes = data.craftable.get(item_id)
    if not recipes:
        return False

    # Try craftable recipes (lowest level first for determinism).
    candidates = [data.recipes[rid] for rid in recipes if rid in data.recipes]
    candidates.sort(key=lambda r: (r.level, r.id))
    visiting.add(item_id)
    try:
        for r in candidates:
            if job_levels and job_levels.get(r.job, 0) < r.level:
                continue
            crafts = math.ceil(short / max(1, r.amount_result))
            trial = dict(stock)
            if have > 0:
                trial[item_id] = 0
            ok = True
            for ing_id, ing_qty in r.ingredients:
                if not _try_consume(ing_id, ing_qty * crafts, trial, data, job_levels,
                                    depth + 1, visiting, max_depth):
                    ok = False
                    break
            if ok:
                leftover = crafts * max(1, r.amount_result) - short
                if leftover > 0:
                    trial[item_id] = trial.get(item_id, 0) + leftover
                stock.clear()
                stock.update(trial)
                return True
    finally:
        visiting.discard(item_id)
    return False


def can_craft_recipe(
    recipe: adv.Recipe,
    stock: dict[int, int],
    data: adv.StaticData,
    job_levels: dict[str, int],
    max_depth: int = 4,
) -> dict[int, int] | None:
    """Return the remaining stock dict if `recipe` can be crafted once, else None."""
    if job_levels and job_levels.get(recipe.job, 0) < recipe.level:
        return None
    trial = dict(stock)
    visiting: set[int] = {recipe.result_item}
    for ing_id, ing_qty in recipe.ingredients:
        if not _try_consume(ing_id, ing_qty, trial, data, job_levels, 1, visiting, max_depth):
            return None
    return trial


def _transitive_dependents(data: adv.StaticData, open_recipe_ids: set[int], max_depth: int = 4) -> dict[int, set[int]]:
    """Map item_id -> set of open level-log recipe ids that directly or transitively need it."""
    memo: dict[tuple[int, int], set[int]] = {}

    def reach(item_id: int, depth: int) -> set[int]:
        key = (item_id, depth)
        if key in memo:
            return memo[key]
        out: set[int] = set()
        if depth > max_depth:
            return out
        for rid in data.uses.get(item_id, []):
            if rid in open_recipe_ids:
                out.add(rid)
            r = data.recipes.get(rid)
            if r is not None and depth < max_depth:
                out.update(reach(r.result_item, depth + 1))
        memo[key] = out
        return out

    result: dict[int, set[int]] = {}
    for iid in data.uses:
        deps = reach(iid, 0)
        if deps:
            result[iid] = deps
    return result


def rank_ventures(
    inv: adv.Inventory,
    data: adv.StaticData,
    tasks: list[VentureTask],
    retainers: list[RetainerSpec],
    tier: int = 4,
    kind_filter: str | None = None,
    max_depth: int = 4,
) -> dict:
    """Rank eligible 1h procurement ventures by net new level-log crafting checkboxes unlocked."""
    completed = inv.completed or set()
    job_levels = inv.job_levels
    base_stock = stock_from_inventory(inv)

    open_recipes = [
        r for r in data.recipes.values()
        if r.level_log and r.id not in completed and (not job_levels or job_levels.get(r.job, 0) >= r.level)
    ]
    open_recipes.sort(key=lambda r: (r.level, r.job, r.id))
    open_ids = {r.id for r in open_recipes}

    # Baseline: unfinished level-log recipes already craftable right now.
    craftable_now: set[int] = set()
    for r in open_recipes:
        if can_craft_recipe(r, base_stock, data, job_levels, max_depth=max_depth) is not None:
            craftable_now.add(r.id)

    uncraftable_ids = open_ids - craftable_now
    dependents = _transitive_dependents(data, uncraftable_ids, max_depth=max_depth)

    # Deduplicate tasks by (item_id, kind) keeping lowest required level.
    best_task: dict[tuple[int, str], VentureTask] = {}
    for t in tasks:
        if kind_filter and t.kind != kind_filter:
            continue
        key = (t.item_id, t.kind)
        prev = best_task.get(key)
        if prev is None or t.retainer_level < prev.retainer_level:
            best_task[key] = t

    ranked: list[dict] = []
    for t in best_task.values():
        # Check retainer eligibility
        eligible_retainers = [
            r for r in retainers
            if r.kind == t.kind and r.level >= t.retainer_level
        ]
        if not eligible_retainers:
            continue

        # Check gatherer/fisher log unlock
        if t.kind in ("mining", "botany") and t.gathering_log > 0 and inv.gathered is not None:
            if t.gathering_log not in inv.gathered:
                continue
        if t.kind == "fishing" and t.fishing_log > 0 and inv.caught_fish is not None:
            if t.fishing_log not in inv.caught_fish:
                continue

        candidate_rids = dependents.get(t.item_id)
        if not candidate_rids:
            continue

        yield_qty = t.yield_for_tier(tier)
        if yield_qty <= 0:
            continue

        # Greedy allocation across newly unlocked recipes using the simulated venture yield.
        sim_stock = dict(base_stock)
        sim_stock[t.item_id] = sim_stock.get(t.item_id, 0) + yield_qty
        before_item = sim_stock[t.item_id]

        unlocked: list[adv.Recipe] = []
        cand_list = sorted((data.recipes[rid] for rid in candidate_rids), key=lambda r: (r.level, r.job, r.id))
        for r in cand_list:
            after = can_craft_recipe(r, sim_stock, data, job_levels, max_depth=max_depth)
            if after is not None:
                sim_stock = after
                unlocked.append(r)

        if not unlocked:
            continue

        units_used = before_item - sim_stock.get(t.item_id, 0)
        ranked.append({
            "taskId": t.task_id,
            "itemId": t.item_id,
            "item": data.item_name(t.item_id),
            "kind": t.kind,
            "retainerLevel": t.retainer_level,
            "yield": yield_qty,
            "held": base_stock.get(t.item_id, 0),
            "unitsUsed": units_used,
            "retainers": [r.name for r in eligible_retainers],
            "newCheckboxes": len(unlocked),
            "recipes": [
                {"id": r.id, "label": data.recipe_label(r.id), "job": r.job, "level": r.level}
                for r in unlocked
            ],
        })

    ranked.sort(key=lambda row: (-row["newCheckboxes"], -row["unitsUsed"], row["retainerLevel"], row["item"].lower()))
    return {
        "saddlebagRead": adv.saddlebag_read(inv),
        "openAtLevel": len(open_recipes),
        "craftableNow": len(craftable_now),
        "retainers": [
            {"name": r.name, "job": r.job, "level": r.level, "kind": r.kind, "source": r.source}
            for r in retainers
        ],
        "ventures": ranked,
    }


def format_ventures(result: dict, inv: adv.Inventory, retainer_source: str, top: int = 15) -> str:
    lines: list[str] = []
    who = inv.character.get("name") if inv.character else None
    head = f"ventures: {inv.source}"
    if who:
        head = f"ventures: {who} @ {inv.world}"
    if inv.written_at:
        head += f" (state {inv.written_at})"
    lines.append(head)
    ret_summary = ", ".join(f"{r['name']} ({r['job']} {r['level']})" for r in result["retainers"]) or "none"
    lines.append(f"retainers [{retainer_source}]: {ret_summary}")
    lines.append(
        f"open level-log recipes at your levels: {result['openAtLevel']} "
        f"({result['craftableNow']} already craftable now)"
    )
    if not result.get("saddlebagRead", adv.saddlebag_read(inv)):
        lines.append(f"WARNING: {adv.SADDLEBAG_WARNING}")

    rows = result["ventures"]
    if not rows:
        lines.append("\nNo eligible 1-hour procurement ventures unlock a new crafting-log checkbox right now.")
        return "\n".join(lines)

    shown = rows if top <= 0 else rows[:top]
    lines.append("")
    cols = [
        ("item", "item"),
        ("kind", "kind"),
        ("lv", "lv"),
        ("yield", "yield"),
        ("+new", "+new"),
        ("used", "used"),
        ("retainers", "retainers"),
        ("unlocks", "unlocks"),
    ]
    table_rows = []
    for r in shown:
        labels = [rec["label"] for rec in r["recipes"]]
        rec_str = ", ".join(labels[:3])
        if len(labels) > 3:
            rec_str += f" (+{len(labels) - 3} more)"
        table_rows.append({
            "item": r["item"],
            "kind": r["kind"],
            "lv": str(r["retainerLevel"]),
            "yield": f"x{r['yield']}",
            "+new": f"+{r['newCheckboxes']}",
            "used": str(r["unitsUsed"]),
            "retainers": ", ".join(r["retainers"]),
            "unlocks": rec_str,
        })

    widths = {k: max(len(lbl), *(len(row[k]) for row in table_rows)) for k, lbl in cols}
    right = {"lv", "yield", "+new", "used"}
    header = "  ".join(lbl.rjust(widths[k]) if k in right else lbl.ljust(widths[k]) for k, lbl in cols)
    sep = "  ".join("-" * widths[k] for k, _ in cols)
    lines.append(header)
    lines.append(sep)
    for row in table_rows:
        lines.append("  ".join(
            row[k].rjust(widths[k]) if k in right else row[k].ljust(widths[k])
            for k, _ in cols
        ))
    if len(rows) > len(shown):
        lines.append(f"\n... {len(rows) - len(shown)} more ventures (pass --top 0 to show all)")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=adv.command("ventures"),
        description="Rank 1-hour procurement ventures by how many new crafting-log recipes they unlock.",
    )
    p.add_argument("--state", type=Path, default=None,
                   help="InventoryAdvisor state.json (default: plugin path)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true",
                   help="re-download the datamining sheets")
    p.add_argument("--retainer", action="append", default=[],
                   help="retainer job/level override as Name=JOB:LEVEL (repeatable, e.g. Kitaret=WHM:100)")
    p.add_argument("--kind", choices=sorted(CAT_BY_KIND), default=None,
                   help="only show ventures of this kind (hunting, mining, botany, fishing)")
    p.add_argument("--tier", type=int, default=4, choices=range(5),
                   help="retainer yield tier 0..4 (default: 4, highest yield)")
    p.add_argument("--top", type=int, default=15,
                   help="how many ventures to print (0 for all; default: 15)")
    p.add_argument("--json", type=Path, default=None,
                   help="also write the full result as JSON")
    p.add_argument("--no-table", action="store_true",
                   help="do not print the table to stdout")
    return p


def run_ventures(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    state_path = args.state or adv.default_state_path()
    if not state_path.exists():
        adv.log(f"state.json not found at {state_path}; pass --state")
        return 2
    inv = adv.load_state(state_path)
    if inv.completed is None:
        adv.log("state.json has no completedRecipes; ventures needs completion data")
        return 2
    try:
        retainers, source = resolve_retainers(inv, args.retainer)
    except ValueError as e:
        adv.log(str(e))
        return 2

    csv_dir = adv.ensure_sheets(args.cache_dir, refresh=args.refresh_static)
    ensure_venture_sheets(args.cache_dir, refresh=args.refresh_static)
    data = adv.load_static(csv_dir)
    tasks = load_ventures(csv_dir)

    result = rank_ventures(inv, data, tasks, retainers, tier=args.tier, kind_filter=args.kind)
    if args.json:
        meta = adv.result_meta("ventures", inv.written_at, adv.saddlebag_read(inv))
        adv.write_json_file(args.json, {**result, "meta": meta}, indent=2)
    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        print(format_ventures(result, inv, source, top=args.top))
    return 0
