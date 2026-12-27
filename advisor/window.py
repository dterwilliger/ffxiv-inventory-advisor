"""What the plugin window needs beyond one line per item: where each stack is on screen, and the
recipes that can be made now, each with whether a saved gearset meets its minimum stats."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Callable

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
    from advisor import batch
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]
    import batch  # type: ignore[no-redef]

# Beside Item and Recipe, which every run already has.
STAT_SHEETS = ["ItemLevel", "BaseParam", "Materia"]
CRAFTSMANSHIP, CONTROL = 70, 71   # BaseParam row ids
STATS = ((CRAFTSMANSHIP, "Craftsmanship"), (CONTROL, "Control"))
# Gearset slot -> the BaseParam column that caps what that slot's item can carry.
SLOT_PERCENT = {
    "MainHand": "OneHandWeaponPercent", "OffHand": "OffHandPercent", "Head": "HeadPercent", "Body": "ChestPercent",
    "Hands": "HandsPercent", "Belt": "WaistPercent", "Legs": "LegsPercent", "Feet": "FeetPercent",
    "Ears": "EarringPercent", "Neck": "NecklacePercent", "Wrists": "BraceletPercent", "RingRight": "RingPercent",
    "RingLeft": "RingPercent",
}


def screen_place(entry: adv.Entry, order) -> str:
    """'tab 2, 14', 'left, 5' or 'tab 1 right, 9'; empty where the game has saved no order."""
    if order is None or entry.container.startswith("Armory"):
        return ""
    text = adv._pos(entry, order)
    if match := re.fullmatch(r"t(\d+)([LR]?):(\d+)", text):
        tab, side, slot = match.groups()
        side = {"L": " left", "R": " right", "": ""}[side]
        return f"tab {tab}{side}, {slot}"
    if match := re.fullmatch(r"(P?)([LR])(\d+)", text):
        premium, side, slot = match.groups()
        return f"{'premium ' if premium else ''}{'left' if side == 'L' else 'right'}, {slot}"
    return ""


def place_stacks(verdicts: dict, inv: adv.Inventory, order) -> None:
    """Add `at` to every stack of verdicts.json: where the player sees it."""
    entries = {(e.owner, e.container, e.slot): e for e in inv.entries}
    for line in verdicts.values():
        for stack in line.get("stacks", []):
            entry = entries.get((stack.get("retainer", ""), stack["container"], stack["slot"]))
            if entry is not None:
                if at := screen_place(entry, order):
                    stack["at"] = at


def _number(row: dict, column: str) -> int:
    try:
        return int(row.get(column) or 0)
    except ValueError:
        return 0


def load_gear_stats(csv_dir: Path) -> dict:
    """What each piece of gear adds to Craftsmanship and Control, NQ and HQ, its item level's amounts,
    what each materia adds, and each slot's share of the item level's amount."""
    levels = {_number(r, "#"): r for r in adv.read_sheet(csv_dir / "ItemLevel.csv")}
    params = {_number(r, "#"): r for r in adv.read_sheet(csv_dir / "BaseParam.csv")}
    items = {}
    for row in adv.read_sheet(csv_dir / "Item.csv"):
        if not _number(row, "EquipSlotCategory"):
            continue
        nq: Counter = Counter()
        hq: Counter = Counter()
        for i in range(6):
            param = _number(row, f"BaseParam[{i}]")
            if param in (CRAFTSMANSHIP, CONTROL):
                nq[param] += _number(row, f"BaseParamValue[{i}]")
            special = _number(row, f"BaseParamSpecial[{i}]")
            if special in (CRAFTSMANSHIP, CONTROL):
                hq[special] += _number(row, f"BaseParamValueSpecial[{i}]")
        # A piece that adds neither by itself, such as a CP accessory, can still carry melds that do.
        items[_number(row, "#")] = (nq, nq + hq, levels.get(_number(row, "LevelItem"), {}))
    materia = {}
    for row in adv.read_sheet(csv_dir / "Materia.csv"):
        param = _number(row, "BaseParam")
        if param in (CRAFTSMANSHIP, CONTROL):
            materia[_number(row, "#")] = (param, [_number(row, f"Value[{g}]") for g in range(16)])
    return {"items": items, "materia": materia, "slots": {param: params.get(param, {}) for param, _ in STATS}}


def gearset_stats(gearset: dict, stats: dict, inv: adv.Inventory) -> Counter:
    """Craftsmanship and Control the gearset's pieces and their materia give, without food."""
    total: Counter = Counter()
    for piece in gearset.get("items") or []:
        found = stats["items"].get(piece.get("itemId"))
        if found is None:
            continue
        nq, hq, level = found
        own = Counter(hq if piece.get("hq") else nq)
        # The gearset names an item, not a copy: take the held copy with the most materia.
        melds = max((e.get("materia") or [] for e in inv.raw.get("inventory") or []
                     if e.get("itemId") == piece.get("itemId") and bool(e.get("hq")) == bool(piece.get("hq"))),
                    key=len, default=[])
        for meld in melds:
            param, values = stats["materia"].get(meld.get("id"), (0, []))
            grade = meld.get("grade", 0)
            if param and 0 <= grade < len(values):
                own[param] += values[grade]
        for param, name in STATS:
            percent = _number(stats["slots"][param], SLOT_PERCENT.get(piece.get("slot"), ""))
            cap = round(_number(level, name) * percent / 1000)
            total[param] += min(own[param], cap) if cap else own[param]
    return total


def too_low(minimum: dict[int, int], gearsets: list[Counter]) -> str:
    """Why no saved gearset for the job can make the recipe, or "" when one can or none is saved."""
    short = []
    for have in gearsets:
        missing = [(param, name) for param, name in STATS if have[param] < minimum.get(param, 0)]
        if not missing:
            return ""
        short.append((sum(minimum[p] - have[p] for p, _ in missing), len(short), have, missing))
    if not short:
        return ""
    _, _, have, missing = min(short)
    return "Needs " + " and ".join(f"{minimum[p]:,} {name} (gearset {have[p]:,})" for p, name in missing)


def ready_recipes(inv: adv.Inventory, data: adv.StaticData, sheets: Callable[[], Path | None]) -> list[dict]:
    """Every unfinished crafting log recipe `batch` can make from what is held. sheets gives the folder
    holding STAT_SHEETS, Item and Recipe; without it no recipe is checked against the gearsets."""
    if inv.completed is None:
        return []
    crafts = batch.compute_batch(inv, data)["crafts"]
    minimums, gearsets = {}, {}
    csv_dir = sheets() if crafts else None
    if csv_dir is not None:
        stats = load_gear_stats(csv_dir)
        for row in adv.read_sheet(csv_dir / "Recipe.csv"):
            minimums[_number(row, "#")] = {CRAFTSMANSHIP: _number(row, "RequiredCraftsmanship"),
                                           CONTROL: _number(row, "RequiredControl")}
        for gearset in inv.raw.get("gearsets") or []:
            gearsets.setdefault(gearset.get("classJob", ""), []).append(gearset_stats(gearset, stats, inv))

    in_bags: Counter = Counter()
    elsewhere: dict[int, Counter] = {}
    for e in inv.entries:
        if e.container in batch.BAG_CONTAINERS:
            in_bags[e.item_id] += e.quantity
        elif e.container in batch.STOCK_CONTAINERS and e.container not in batch.CRYSTAL_CONTAINERS:
            elsewhere.setdefault(e.item_id, Counter())[batch._container_label(e)] += e.quantity

    out = []
    for craft in crafts:
        recipe = data.recipes[craft["recipeId"]]
        made = {data.recipes[s["recipeId"]].result_item for s in craft["subcrafts"]}
        needs = []
        for item_id, amount in recipe.ingredients:
            if adv._is_crystal(data, item_id):
                continue
            need = {"item": data.item_name(item_id), "quantity": amount}
            if in_bags[item_id] < amount:
                if item_id in made:
                    need["make"] = True
                elif item_id in elsewhere:
                    need["from"] = elsewhere[item_id].most_common(1)[0][0]
            needs.append(need)
        out.append({"recipeId": recipe.id, "itemId": recipe.result_item, "name": craft["item"],
                    "job": recipe.job, "level": recipe.level, "needs": needs,
                    "tooLow": too_low(minimums.get(recipe.id, {}), gearsets.get(recipe.job, []))})
    return out
