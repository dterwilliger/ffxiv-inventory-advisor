"""Whether the player can give a copy up, and the few words the game shows for it (Daniel, 2026-12-26:
the point is what is safe to remove and how to stay below the inventory cap, in as few words as earn
their place). Every command reads this one decision; how to get rid of a safe stack comes second.

safe: proven that nothing needs it. move: keeping it, and a slot comes free with nothing lost.
ask: no proof either way, so the player says. keep: something needs it, or the player keeps it.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Container

SAFE, MOVE, ASK, KEEP = "safe", "move", "ask", "keep"

PRICE_FROM = 10_000   # a stack worth less than this shows no price
NO_DYE_CATEGORY, PIGMENT_SUFFIX = "Dye", " Pigment"
# Items in these that no recipe uses are used some other way the sheets do not prove.
UNPROVEN_CATEGORIES = {"Catalyst", "Demimateria", "Miscellany", "Seasonal Miscellany"}
CARD_CATEGORY, MATERIA_CATEGORY = "Triple Triad Card", "Materia"
TAKEN_SHEETS = ["Quest", "BuddyItem", "RacingChocoboItem"]

SAFE_WHY = {"made": "every recipe made", "nolog": "not in your crafting log", "nouse": "no recipe uses it",
            "materia": "materia", "card": "already learned", "spare": "beyond your rule", "job": "no job needs it"}


def parse_taken(csv_dir: Path, read_sheet) -> set[int]:
    """Items a quest hands in or uses, or a chocobo eats or wears."""
    taken: set[int] = set()
    for row in read_sheet(csv_dir / "Quest.csv"):
        for key, value in row.items():
            if key.endswith("ScriptInstruction") and value.startswith(("ITEM", "RITEM")):
                arg = row.get(key.replace("ScriptInstruction", "ScriptArg"), "")
                if arg.isdigit() and 1 < int(arg) < 1_000_000:
                    taken.add(int(arg))
    for sheet in ("BuddyItem", "RacingChocoboItem"):
        for row in read_sheet(csv_dir / f"{sheet}.csv"):
            if row.get("Item", "").isdigit():
                taken.add(int(row["Item"]))
    return taken


def item_proof(data, item_id: int, *, log_uses: int, open_recipes: bool, always_kept: bool,
               unlocks: dict[int, bool], marketable: Container[int] | None,
               taken: Container[int] | None) -> str:
    """Why every copy of a non-gear item can go (a key of SAFE_WHY), or "" without proof. log_uses
    counts the crafting log recipes it leads to; open_recipes says one is unfinished or unknown."""
    item = data.items.get(item_id)
    if item is None or always_kept or open_recipes:
        return ""
    if item.category == CARD_CATEGORY:
        return "card" if unlocks.get(item_id) else ""
    if unlocks.get(item_id) and not item.untradable:   # a minion, mount, roll or emote already learned
        return "card"
    if item.untradable or item.category == NO_DYE_CATEGORY or item.name.endswith(PIGMENT_SUFFIX):
        return ""
    if data.uses.get(item_id):
        return "made" if log_uses else "nolog"
    if item.category == MATERIA_CATEGORY:   # Daniel, 2026-12-06: marketable materia may be sold
        return "materia" if marketable is None or item_id in marketable else ""
    if item.item_action or item.category in UNPROVEN_CATEGORIES or taken is None or item_id in taken:
        return ""
    if marketable is not None and item_id not in marketable:   # nothing to buy it back from
        return ""
    return "nouse"


def average_price(entry: dict | None, hq: bool) -> int | None:
    """What one sold for on average: world, else data center, else region."""
    blocks = [(entry or {}).get("hq") or {}] if hq else []
    for block in blocks + [(entry or {}).get("nq") or {}]:
        for key in ("world", "dc", "region"):
            price = ((block.get("averageSalePrice") or {}).get(key) or {}).get("price")
            if price:
                return int(price)
    return None


def safe_line(why: str, units: int, average: int | None, asking: int | None) -> str:
    """units: the largest safe stack. A price only where that stack is worth PRICE_FROM."""
    line = f"Safe to remove: {SAFE_WHY[why]}"
    # Only the price to ask is ever shown: the average decides whether to show it, never stands in for it.
    if asking and average and units * average >= PRICE_FROM:
        line += f", sells at {asking:,}"
    return line


def combine(decisions: list[str]) -> str:
    """The item's decision: the most careful of its stacks'."""
    return next((d for d in (KEEP, ASK, MOVE, SAFE) if d in decisions), KEEP)


def differ_line(decisions: list[str]) -> str:
    """For copies that differ: the game does not say which one the pointer is on."""
    spare = decisions.count(SAFE)
    if spare and ASK not in decisions:
        kept = len(decisions) - spare
        return f"Keep {kept} stack{'s' if kept > 1 else ''}, {spare} spare: see window"
    return "Stacks differ: see window"


def differ(decisions: list[str]) -> bool:
    return len(Counter(decisions)) > 1
