"""Batch: all unfinished level-log crafting checkboxes craftable from current holdings (Refs #12).

Unlike `plan` (which only crafts single-purpose materials), `batch` evaluates every unfinished
level-log recipe at or below the character's crafter levels, resolves recursive sub-crafts and
crystals across bags, saddlebag and retainers, and outputs:
- craftable new checkboxes grouped by crafter,
- sub-crafts in craft order (dependencies before final recipes),
- a consolidated pull list by storage container with ITEMODR.DAT screen positions,
- and a bag-space check.

Read-only, like the rest of the advisor.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]

BAG_CONTAINERS = {"Inventory1", "Inventory2", "Inventory3", "Inventory4"}
SADDLE_CONTAINERS = {"SaddleBag1", "SaddleBag2", "PremiumSaddleBag1", "PremiumSaddleBag2"}
RETAINER_PAGE_CONTAINERS = {f"RetainerPage{i}" for i in range(1, 8)}
CRYSTAL_CONTAINERS = {"Crystals", "RetainerCrystals"}
STOCK_CONTAINERS = BAG_CONTAINERS | SADDLE_CONTAINERS | RETAINER_PAGE_CONTAINERS | CRYSTAL_CONTAINERS
BAG_CAPACITY = 140


def parse_level_range(spec: str | None) -> tuple[int, int] | None:
    if not spec:
        return None
    s = spec.strip()
    if "-" in s:
        lo_s, hi_s = s.split("-", 1)
        lo, hi = int(lo_s.strip()), int(hi_s.strip())
    else:
        lo = hi = int(s)
    if lo < 1 or hi < lo:
        raise ValueError(f"invalid --levels '{spec}'; expected N or MIN-MAX")
    return lo, hi


def parse_jobs(specs: list[str] | None) -> set[str] | None:
    if not specs:
        return None
    valid = set(adv.CRAFT_ABBR.values())
    out: set[str] = set()
    for chunk in specs:
        for tok in chunk.split(","):
            j = tok.strip().upper()
            if not j:
                continue
            if j not in valid:
                raise ValueError(f"unknown crafter job '{j}'; expected one of {', '.join(sorted(valid))}")
            out.add(j)
    return out or None


def _try_consume(
    item_id: int,
    qty: int,
    stock: dict[int, int],
    raw_used: dict[int, int],
    subcrafts: list[tuple[adv.Recipe, int]],
    data: adv.StaticData,
    job_levels: dict[str, int],
    depth: int,
    visiting: set[int],
    max_depth: int = 4,
) -> bool:
    have = stock.get(item_id, 0)
    if have >= qty:
        stock[item_id] = have - qty
        raw_used[item_id] = raw_used.get(item_id, 0) + qty
        return True
    short = qty - have
    if depth >= max_depth or item_id in visiting or adv._is_crystal(data, item_id):
        return False
    rids = data.craftable.get(item_id)
    if not rids:
        return False

    candidates = sorted((data.recipes[rid] for rid in rids if rid in data.recipes),
                        key=lambda r: (r.level, r.id))
    visiting.add(item_id)
    try:
        for r in candidates:
            if job_levels and job_levels.get(r.job, 0) < r.level:
                continue
            crafts = math.ceil(short / max(1, r.amount_result))
            trial_stock = dict(stock)
            trial_raw = dict(raw_used)
            trial_subs: list[tuple[adv.Recipe, int]] = []
            if have > 0:
                trial_stock[item_id] = 0
                trial_raw[item_id] = trial_raw.get(item_id, 0) + have
            ok = True
            for ing_id, ing_qty in r.ingredients:
                if not _try_consume(ing_id, ing_qty * crafts, trial_stock, trial_raw, trial_subs,
                                    data, job_levels, depth + 1, visiting, max_depth):
                    ok = False
                    break
            if ok:
                leftover = crafts * max(1, r.amount_result) - short
                if leftover > 0:
                    trial_stock[item_id] = trial_stock.get(item_id, 0) + leftover
                stock.clear()
                stock.update(trial_stock)
                raw_used.clear()
                raw_used.update(trial_raw)
                subcrafts.extend(trial_subs)
                subcrafts.append((r, crafts))
                return True
    finally:
        visiting.discard(item_id)
    return False


def _container_label(e: adv.Entry) -> str:
    if e.container in BAG_CONTAINERS:
        return "Bags"
    if e.container in SADDLE_CONTAINERS:
        return "Saddlebag"
    return e.owner or e.container


def compute_batch(
    inv: adv.Inventory,
    data: adv.StaticData,
    jobs: set[str] | None = None,
    level_range: tuple[int, int] | None = None,
    order=None,
    max_depth: int = 4,
) -> dict:
    """Compute all craftable unfinished level-log checkboxes, sub-crafts, pull list, and bag space."""
    completed = inv.completed or set()
    job_levels = inv.job_levels

    stock: dict[int, int] = defaultdict(int)
    bag_stock: dict[int, int] = defaultdict(int)
    bag_slots_used = 0
    # Non-bag stacks available to pull: item_id -> list[Entry]
    pull_sources: dict[int, list[adv.Entry]] = defaultdict(list)

    for e in inv.entries:
        if e.container in BAG_CONTAINERS:
            bag_slots_used += 1
            stock[e.item_id] += e.quantity
            bag_stock[e.item_id] += e.quantity
        elif e.container in STOCK_CONTAINERS:
            stock[e.item_id] += e.quantity
            if e.container not in CRYSTAL_CONTAINERS:
                pull_sources[e.item_id].append(e)

    candidates = []
    for r in data.recipes.values():
        if not r.level_log or r.id in completed:
            continue
        if job_levels and job_levels.get(r.job, 0) < r.level:
            continue
        if jobs and r.job not in jobs:
            continue
        if level_range and not (level_range[0] <= r.level <= level_range[1]):
            continue
        candidates.append(r)
    candidates.sort(key=lambda r: (r.level, r.job, r.id))

    craft_list: list[dict] = []
    # Aggregate sub-crafts in topological (encounter) order
    subcraft_order: list[int] = []
    subcraft_counts: dict[int, int] = defaultdict(int)
    total_raw_used: dict[int, int] = defaultdict(int)

    for r in candidates:
        trial_stock = dict(stock)
        raw_used: dict[int, int] = {}
        subs: list[tuple[adv.Recipe, int]] = []
        visiting: set[int] = {r.result_item}
        ok = True
        for ing_id, ing_qty in r.ingredients:
            if not _try_consume(ing_id, ing_qty, trial_stock, raw_used, subs,
                                data, job_levels, 1, visiting, max_depth):
                ok = False
                break
        if not ok:
            continue
        # Commit greedy allocation
        stock.clear()
        stock.update(trial_stock)
        for iid, q in raw_used.items():
            total_raw_used[iid] += q
        for sub_r, cnt in subs:
            if sub_r.id not in subcraft_counts:
                subcraft_order.append(sub_r.id)
            subcraft_counts[sub_r.id] += cnt
        craft_list.append({
            "recipeId": r.id,
            "itemId": r.result_item,
            "item": data.item_name(r.result_item),
            "job": r.job,
            "level": r.level,
            "subcrafts": [{"recipeId": sr.id, "label": data.recipe_label(sr.id), "count": c} for sr, c in subs],
        })

    # Build pull list for non-crystal ingredients needed beyond what's already in Bags
    pulls_by_container: dict[str, list[dict]] = defaultdict(list)
    new_pull_slots = 0
    for iid, needed in sorted(total_raw_used.items(), key=lambda kv: data.item_name(kv[0]).lower()):
        if adv._is_crystal(data, iid):
            continue
        in_bags = bag_stock.get(iid, 0)
        short = needed - in_bags
        if short <= 0:
            continue
        if in_bags == 0:
            new_pull_slots += 1
        # Pull from largest stack first for fewest moves
        sources = sorted(pull_sources.get(iid, []), key=lambda e: (-e.quantity, _container_label(e), e.slot))
        remaining = short
        for e in sources:
            if remaining <= 0:
                break
            take = min(e.quantity, remaining)
            remaining -= take
            loc = _container_label(e)
            pos = adv._pos(e, order) if order else ""
            pulls_by_container[loc].append({
                "itemId": iid,
                "item": data.item_name(iid),
                "quantity": take,
                "stackQuantity": e.quantity,
                "hq": e.hq,
                "container": e.container,
                "position": pos,
            })

    # Bag space estimate: new pulled stacks + new product stacks not already in bags
    product_ids = {c["itemId"] for c in craft_list}
    new_product_slots = sum(1 for pid in product_ids if bag_stock.get(pid, 0) == 0)
    free_now = max(0, BAG_CAPACITY - bag_slots_used)
    slots_needed = new_pull_slots + new_product_slots

    by_job: dict[str, int] = defaultdict(int)
    for c in craft_list:
        by_job[c["job"]] += 1

    return {
        "saddlebagRead": adv.saddlebag_read(inv),
        "openMatching": len(candidates),
        "craftableCount": len(craft_list),
        "byJob": dict(sorted(by_job.items())),
        "subcrafts": [
            {
                "recipeId": rid,
                "itemId": data.recipes[rid].result_item,
                "label": data.recipe_label(rid),
                "job": data.recipes[rid].job,
                "level": data.recipes[rid].level,
                "count": subcraft_counts[rid],
            }
            for rid in subcraft_order
        ],
        "crafts": craft_list,
        "pulls": dict(pulls_by_container),
        "bagSpace": {
            "used": bag_slots_used,
            "capacity": BAG_CAPACITY,
            "free": free_now,
            "newPullSlots": new_pull_slots,
            "newProductSlots": new_product_slots,
            "needed": slots_needed,
            "fits": free_now >= slots_needed,
        },
    }


def format_batch(res: dict, inv: adv.Inventory) -> str:
    lines: list[str] = []
    who = inv.character.get("name") if inv.character else None
    head = f"batch: {who} @ {inv.world}" if who else f"batch: {inv.source}"
    if inv.written_at:
        head += f" (state {inv.written_at})"
    lines.append(head)

    bs = res["bagSpace"]
    fit_note = "fits" if bs["fits"] else f"SHORT BY {bs['needed'] - bs['free']} slots (do one crafter at a time)"
    lines.append(
        f"craftable new checkboxes: {res['craftableCount']} of {res['openMatching']} open at your levels | "
        f"bags: {bs['used']}/{bs['capacity']} used ({bs['free']} free, needs ~{bs['needed']}: {fit_note})"
    )
    if res["byJob"]:
        lines.append("by crafter: " + ", ".join(f"{j} {n}" for j, n in res["byJob"].items()))
    if not res.get("saddlebagRead", adv.saddlebag_read(inv)):
        lines.append(f"WARNING: {adv.SADDLEBAG_WARNING}")

    if not res["crafts"]:
        lines.append("\nNo unfinished level-log recipes are craftable from current holdings.")
        return "\n".join(lines)

    if res["pulls"]:
        lines.append("\n== 1. Pull from storage ==")
        for loc, items in res["pulls"].items():
            lines.append(f"  {loc}:")
            for p in items:
                hq = " HQ" if p["hq"] else ""
                pos = f" [{p['position']}]" if p["position"] else ""
                of = f" (of {p['stackQuantity']})" if p["quantity"] < p["stackQuantity"] else ""
                lines.append(f"    - {p['item']}{hq} x{p['quantity']}{of}{pos}")

    if res["subcrafts"]:
        lines.append("\n== 2. Sub-crafts (in order) ==")
        for s in res["subcrafts"]:
            lines.append(f"  - {s['count']}x {s['label']}")

    lines.append("\n== 3. New checkboxes ==")
    grouped: dict[str, list[dict]] = defaultdict(list)
    for c in res["crafts"]:
        grouped[c["job"]].append(c)
    for job in sorted(grouped):
        items = grouped[job]
        lines.append(f"  {job} ({len(items)}):")
        for c in items:
            lines.append(f"    - [Lv {c['level']:>3}] {c['item']}")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=adv.command("batch"),
        description="List all unfinished level-log checkboxes craftable from current holdings, with sub-crafts and pull list.",
    )
    p.add_argument("--state", type=Path, default=None,
                   help="InventoryAdvisor state.json (default: plugin path)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true",
                   help="re-download the datamining sheets")
    p.add_argument("--job", action="append", default=[],
                   help="filter to crafter job(s), comma-separated or repeatable (e.g. --job CUL,ALC)")
    p.add_argument("--levels", default=None,
                   help="filter to recipe level or range (e.g. 50-60)")
    p.add_argument("--itemodr", type=Path, default=None,
                   help="ITEMODR.DAT path for on-screen positions in the pull list")
    p.add_argument("--no-positions", action="store_true",
                   help="omit on-screen ITEMODR.DAT positions")
    p.add_argument("--json", type=Path, default=None,
                   help="also write the full result as JSON")
    p.add_argument("--no-table", action="store_true",
                   help="do not print the report to stdout")
    return p


def run_batch(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    state_path = args.state or adv.default_state_path()
    if not state_path.exists():
        adv.log(f"state.json not found at {state_path}; pass --state")
        return 2
    try:
        jobs = parse_jobs(args.job)
        level_range = parse_level_range(args.levels)
    except ValueError as e:
        adv.log(str(e))
        return 2

    inv = adv.load_state(state_path)
    if inv.completed is None:
        adv.log("state.json has no completedRecipes; batch needs completion data")
        return 2

    csv_dir = adv.ensure_sheets(args.cache_dir, refresh=args.refresh_static, game_version=inv.game_version)
    data = adv.load_static(csv_dir)
    order = None
    if not args.no_positions:
        odr_path = args.itemodr or adv.default_itemodr_path()
        order = adv.load_display_order(odr_path)

    res = compute_batch(inv, data, jobs=jobs, level_range=level_range, order=order)
    if args.json:
        meta = adv.result_meta("batch", inv.written_at, adv.saddlebag_read(inv))
        adv.write_json_file(args.json, {**res, "meta": meta}, indent=2)
    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        print(format_batch(res, inv))
    return 0
