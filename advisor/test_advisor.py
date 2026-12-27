"""Offline tests for advisor/advisor.py.

Every network call is monkeypatched: the datamining sheets are tiny
hand-written CSVs in a temp cache dir, Universalis answers come from a
canned dict. Run with:  python -m pytest advisor
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import csv
import json
import os
import struct
import sys
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import layout as lay

FIXTURE = Path(__file__).parent / "fixtures" / "test-state.json"


# --------------------------------------------------------------------------
# Mini static sheets (same column names as the real ones, few rows)
# --------------------------------------------------------------------------

ITEM_HEADER = ["#", "Singular", "Plural", "Description", "Name", "StackSize", "PriceMid", "PriceLow",
               "Rarity", "LevelItem", "ItemUICategory", "ItemSortCategory", "IsUnique", "IsUntradable",
               "IsIndisposable", "CanBeHq", "EquipSlotCategory"]
# Real ItemSortCategory ids and item levels from the live sheet (2026-09-19).
ITEMS = [
    # id, name, low, cat, unique, untradable, canhq, sortcat, ilvl
    (2, "Fire Shard", 0, 59, False, False, False, 4, 1),
    (2546, "Bronze Hatchet", 5, 30, False, False, True, 5, 3),
    (2606, "Northern Krill", 1, 33, False, False, False, 12, 50),
    (4231, "Copper Ring", 8, 43, False, False, True, 5, 5),
    (5056, "Bronze Ingot", 1, 49, False, False, True, 16, 1),
    (5106, "Copper Ore", 1, 48, False, False, False, 16, 1),
    (5107, "Tin Ore", 1, 48, False, False, False, 16, 1),
    (5111, "Iron Ore", 1, 48, False, False, False, 16, 1),
    (5057, "Iron Ingot", 1, 49, False, False, True, 16, 1),
    (5062, "Copper Ingot", 1, 49, False, False, True, 16, 1),
    (5340, "Garlean Fiber", 1, 51, False, False, False, 16, 70),
    (5361, "Maple Lumber", 1, 50, False, False, True, 16, 1),
    (5540, "Obsidian", 1, 48, False, False, False, 16, 8),
    (5541, "Rock Salt", 0, 48, False, False, False, 16, 8),
    (5667, "Heavens' Eye Materia IV", 90, 58, False, False, False, 9, 70),
    (7778, "Master Carpenter I", 0, 63, True, True, False, 59, 1),
    (27706, "Deepgold Nugget", 1, 49, False, False, True, 16, 390),
    (42918, "Archeo Kingdom Coat of Healing", 650, 35, False, False, True, 5, 710),
    # #41: food and a potion that no recipe uses, an untradable potion, and a weapon made from the hatchet
    (4650, "Boiled Egg", 1, 46, False, False, True, 11, 1),
    (4552, "Hi-Potion", 2, 44, False, False, True, 6, 1),
    (4556, "Company-issue Tonic", 3, 44, False, True, False, 6, 1),
    (4557, "Durability Draught", 0, 44, False, True, False, 6, 1),
    # A potion a recipe uses (untradable, no vendor: nobody takes it) and what it makes
    (30021, "Spoiled Tonic", 0, 44, False, True, False, 6, 1),
    (30022, "Grade 9 Elixir", 5, 44, False, False, True, 6, 1),
    (2547, "Vintage Hatchet", 10, 30, False, False, True, 5, 13),
    (2548, "Blunt Hatchet", 2, 30, False, False, False, 5, 10),
    # #12: no recipe uses either; an NPC sells the first for gil any time, nobody sells the second
    (30001, "Flawless Band", 12, 63, False, False, False, 12, 1),
    (30002, "Allagan Tin Piece", 1, 63, False, False, False, 12, 1),
    # rebuyable too, but supplies in regular use that cleanup leaves alone (#52)
    (30003, "Glamour Dispeller", 250, 63, False, False, False, 12, 1),
    (30004, "Grade 5 Dark Matter", 40, 63, False, False, False, 12, 1),
    (30005, "Dear Band", 1000, 63, False, False, True, 12, 1),      # rebuyable for 2,000 gil: too dear to let go
    # #12 step 3: a faded copy (nobody can craft it) and the roll it makes, a blank roll (craftable) and its log,
    # a minion already learned and one not learned yet
    (30011, "Faded Copy of Hubris", 1, 63, False, False, False, 12, 1),
    (30012, "Hubris Orchestrion Roll", 50, 63, False, False, False, 12, 1),
    (30013, "Blank Grade 1 Orchestrion Roll", 2, 63, False, False, False, 12, 1),
    (30014, "Cypress Log", 1, 50, False, False, False, 12, 1),
    (30015, "Wind-up Dullahan", 60, 63, False, False, False, 12, 1),
    (30016, "Wind-up Qiqirn", 60, 63, False, False, False, 12, 1),
]
EQUIP_SLOTS = {2546: 1, 2547: 1, 2548: 1, 4231: 12, 42918: 4}
SORT_PARAMS = {4: 1, 5: 5, 6: 6, 9: 25, 11: 11, 12: 30, 16: 40, 59: 175}

RECIPE_HEADER = (["#", "RequiredQuality", "Quest", "Number", "CraftType", "ItemResult"]
                 + [f"Ingredient[{i}]" for i in range(8)]
                 + ["StatusRequired", "ItemRequired", "RecipeLevelTable", "MaxAdjustableJobLevel",
                    "RecipeNotebookList", "SecretRecipeBook", "PatchNumber", "AmountResult"]
                 + [f"AmountIngredient[{i}]" for i in range(8)]
                 + ["IsSecondary", "CanQuickSynth", "CanHq"])
# id, craft type, result, level-table row, secret book, quest, [(ingredient, amount)]
RECIPES = [
    (1, 1, 5056, 1, 0, 0, [(5106, 2), (5107, 1), (2, 1)]),        # Bronze Ingot, BSM 1
    (170, 2, 5056, 1, 0, 0, [(5106, 2), (5107, 1), (2, 1)]),      # Bronze Ingot, ARM 1
    (663, 3, 5062, 1, 0, 0, [(5106, 1), (2, 1)]),                 # Copper Ingot, GSM 1
    (2, 1, 2546, 3, 0, 0, [(5056, 1), (5361, 1), (2, 1)]),        # Bronze Hatchet, BSM 3
    (3817, 1, 27706, 390, 0, 0, [(5106, 1), (2, 2)]),             # Deepgold Nugget, BSM 71
    (3822, 2, 27706, 390, 0, 0, [(5106, 1), (2, 2)]),             # Deepgold Nugget, ARM 71
    (5001, 2, 5057, 13, 0, 0, [(5111, 1), (2, 1)]),               # Iron Ingot, ARM 13 (retainer item)
    (688, 3, 4231, 1, 0, 0, [(5540, 1), (5541, 1)]),              # Copper Ring, GSM 1: done, ring feeds nothing
    (35878, 5, 42918, 690, 1, 0, [(5340, 1)]),                    # the coat: craftable, never an ingredient
    (9001, 1, 2547, 13, 0, 0, [(2548, 1)]),                       # Vintage Hatchet, BSM 13: gear as an ingredient
    (91001, 6, 30012, 13, 0, 0, [(30011, 1), (30013, 1)]),        # Hubris Orchestrion Roll, ALC 13 (#12 step 3)
    (91002, 0, 30013, 1, 0, 0, [(30014, 1)]),                     # Blank Grade 1 Orchestrion Roll, CRP 1
    (91003, 6, 30022, 390, 0, 0, [(30021, 1)]),                   # Grade 9 Elixir, ALC 71: a potion as an ingredient
]
LEVEL_ROWS = {1: (1, 0), 3: (3, 0), 13: (13, 0), 390: (71, 0), 690: (100, 0)}
CRAFT_TYPES = ["Woodworking", "Smithing", "Armorcraft", "Goldsmithing", "Leatherworking", "Clothcraft", "Alchemy", "Cooking"]
# id: (name, OrderMinor, OrderMajor) as in the live ItemUICategory sheet
CATEGORIES = {30: ("Carpenter's Primary Tool", 18, 2), 33: ("Fishing Tackle", 29, 7), 35: ("Body", 2, 3),
              43: ("Ring", 3, 4), 48: ("Stone", 2, 6), 49: ("Metal", 3, 6), 50: ("Lumber", 4, 6),
              51: ("Cloth", 5, 6), 58: ("Materia", 0, 7), 59: ("Crystal", 1, 7), 63: ("Other", 6, 7),
              44: ("Medicine", 1, 5), 46: ("Meal", 2, 5)}


def write_mini_sheets(csv_dir: Path, three_line_header: bool = False) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)

    def dump(name: str, header: list[str], rows: list[list], types: list[str] | None = None):
        with open(csv_dir / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if three_line_header:
                w.writerow(["key"] + [str(i) for i in range(len(header) - 1)])
                w.writerow(header)
                w.writerow(types or ["int32"] + ["str"] * (len(header) - 1))
            else:
                w.writerow(header)
            w.writerows(rows)

    dump("Item", ITEM_HEADER, [
        [i, n.lower(), n.lower(), "", n, 999, low * 2, low, 1, ilvl, cat, sortcat, uniq, untr, False, hq,
         EQUIP_SLOTS.get(i, 0)]
        for (i, n, low, cat, uniq, untr, hq, sortcat, ilvl) in ITEMS
    ])
    rec_rows = []
    for rid, ct, result, lt, book, quest, ings in RECIPES:
        ing_ids = [iid for iid, _ in ings] + [0] * (8 - len(ings))
        amounts = [a for _, a in ings] + [0] * (8 - len(ings))
        rec_rows.append([rid, 0, quest, 0, ct, result] + ing_ids
                        + [0, 0, lt, 0, 0, book, 1, 1] + amounts + [False, True, True])
    dump("Recipe", RECIPE_HEADER, rec_rows)
    dump("RecipeLevelTable", ["#", "Quality", "SuggestedCraftsmanship", "Difficulty", "Durability",
                              "ConditionsFlag", "ClassJobLevel", "Stars"],
         [[k, 100, 10, 10, 60, 15, lvl, stars] for k, (lvl, stars) in LEVEL_ROWS.items()])
    # Level pages are 0-319 (crafter index * 40 + level band); the coat's master recipe is on no level page.
    dump("RecipeNotebookList", ["#", "Recipe[0]", "Recipe[1]", "Recipe[2]"],
         [[0, 1, 2, -1], [1, 170, 3817, 3822], [7, 5001, 9001, -1], [120, 663, 688, -1]])
    dump("SecretRecipeBook", ["#", "Name", "Item"], [[0, "", 0], [1, "Master Carpenter I", 7778]])
    dump("CraftType", ["#", "Name", "MainPhysical", "SubPhysical"],
         [[i, n, 0, 0] for i, n in enumerate(CRAFT_TYPES)])
    dump("ItemUICategory", ["#", "Name", "Icon", "OrderMinor", "OrderMajor"],
         [[k, name, 0, minor, major] for k, (name, minor, major) in CATEGORIES.items()])
    dump("ItemSortCategory", ["#", "Param"], [[k, v] for k, v in SORT_PARAMS.items()])
    dump("ItemLevel", ["#", "Craftsmanship", "Control"], [])
    dump("BaseParam", ["#", "HeadPercent", "OneHandWeaponPercent"], [])
    dump("Materia", ["#", "Value[0]", "BaseParam"], [])
    dump("Quest", ["#", "QuestParams[0].ScriptInstruction", "QuestParams[0].ScriptArg"], [])
    dump("BuddyItem", ["#", "Item"], [])
    dump("RacingChocoboItem", ["#", "Item"], [])


# --------------------------------------------------------------------------
# Canned Universalis answers
# --------------------------------------------------------------------------

MARKETABLE = [i for (i, *_rest) in ITEMS if i != 7778]

AGGREGATED = {
    5106: {"nq": {"minListing": {"world": {"price": 55}, "dc": {"price": 4, "worldId": 79}, "region": {"price": 1}},
                  "dailySaleVelocity": {"world": {"quantity": 94.6}, "dc": {"quantity": 1400.0}}},
           "hq": {"minListing": {}, "dailySaleVelocity": {}}},
    5056: {"nq": {"minListing": {"world": {"price": 35}}, "dailySaleVelocity": {"world": {"quantity": 51.2}}},
           "hq": {"minListing": {"world": {"price": 50}}, "dailySaleVelocity": {"world": {"quantity": 1.8}}}},
    42918: {"nq": {"minListing": {}, "dailySaleVelocity": {}},
            "hq": {"minListing": {"dc": {"price": 30000, "worldId": 57}}, "dailySaleVelocity": {"dc": {"quantity": 1.8}}}},
    2606: {"nq": {"minListing": {"region": {"price": 1}}, "dailySaleVelocity": {"region": {"quantity": 294.7}}},
           "hq": {"minListing": {}, "dailySaleVelocity": {}}},
    # cleanup fixtures: Obsidian clears the per-unit threshold, Rock Salt only clears it as a stack
    5540: {"nq": {"minListing": {"world": {"price": 150}}, "dailySaleVelocity": {"world": {"quantity": 12.0}}},
           "hq": {"minListing": {}, "dailySaleVelocity": {}}},
    5541: {"nq": {"minListing": {"world": {"price": 20}}, "dailySaleVelocity": {"world": {"quantity": 40.0}}},
           "hq": {"minListing": {}, "dailySaleVelocity": {}}},
}


class FakeNet:
    def __init__(self):
        self.calls: list[tuple] = []

    def marketable(self):
        self.calls.append(("marketable",))
        return list(MARKETABLE)

    def aggregated(self, scope, ids):
        self.calls.append(("aggregated", scope, tuple(ids)))
        assert len(ids) <= adv.MARKET_BATCH
        results = [dict(AGGREGATED[i], itemId=i) for i in ids if i in AGGREGATED]
        failed = [i for i in ids if i not in AGGREGATED]
        return {"results": results, "failedItems": failed}

    def sheet(self, name):
        raise AssertionError(f"tried to download {name}.csv during an offline test")


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(adv, "fetch_marketable", fake.marketable)
    monkeypatch.setattr(adv, "fetch_aggregated", fake.aggregated)
    monkeypatch.setattr(adv, "fetch_sheet_text", fake.sheet)
    monkeypatch.setattr(adv, "http_get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("http_get called offline")))
    monkeypatch.setattr(adv.time, "sleep", lambda *_: None)
    return fake


@pytest.fixture
def cache_dir(tmp_path):
    d = tmp_path / "cache"
    write_mini_sheets(d / "csv")
    return d


@pytest.fixture
def data(cache_dir):
    return adv.load_static(cache_dir / "csv")


@pytest.fixture
def inv():
    return adv.load_state(FIXTURE)


# --------------------------------------------------------------------------
# Static data
# --------------------------------------------------------------------------

def test_read_sheet_single_row_header(cache_dir):
    rows = adv.read_sheet(cache_dir / "csv" / "CraftType.csv")
    assert rows[0]["#"] == "0" and rows[0]["Name"] == "Woodworking"
    assert rows[1]["Name"] == "Smithing"


def test_read_sheet_three_line_header(tmp_path):
    write_mini_sheets(tmp_path / "csv3", three_line_header=True)
    rows = adv.read_sheet(tmp_path / "csv3" / "CraftType.csv")
    assert [r["Name"] for r in rows[:2]] == ["Woodworking", "Smithing"]
    data = adv.load_static(tmp_path / "csv3")
    assert data.items[5106].name == "Copper Ore"


def test_static_reverse_index(data):
    assert data.items[5106].name == "Copper Ore"
    assert data.items[5106].category == "Stone"
    assert data.items[7778].untradable is True and data.items[7778].unique is True
    assert data.items[42918].price_low == 650
    # sorted by level, then id; the same recipe id is never listed twice
    assert data.uses[5106] == [1, 170, 663, 3817, 3822]
    assert data.uses[2] == [1, 170, 663, 2, 5001, 3817, 3822]
    assert 2606 not in data.uses
    assert 42918 not in data.uses and data.craftable[42918] == [35878]
    r = data.recipes[3817]
    assert (r.craft_type, r.job, r.level, r.result_item) == ("Smithing", "BSM", 71, 27706)
    assert r.ingredients == [(5106, 1), (2, 2)]
    assert data.recipes[35878].secret_book == "Master Carpenter I"
    assert data.recipes[1].notebook == 0 and data.recipes[5001].notebook == 7
    assert data.recipe_label(3817) == "Deepgold Nugget (BSM 71)"


def test_ensure_sheets_uses_cache_and_does_not_download(cache_dir, net):
    csv_dir = adv.ensure_sheets(cache_dir)
    assert csv_dir == cache_dir / "csv"
    assert not [c for c in net.calls if c[0] == "sheet"]


# --------------------------------------------------------------------------
# Inventory
# --------------------------------------------------------------------------

def test_load_state_and_aggregate(inv):
    assert inv.world == "Adamantoise"
    assert inv.completed == {1, 170, 663, 688, 1471, 3613}
    assert inv.character["name"] == "Fixture Character"
    stacks = {(s.item_id, s.hq): s for s in adv.aggregate(inv.entries)}
    copper = stacks[(5106, False)]
    assert copper.quantity == 7 + 20 + 99
    assert copper.locations == ["Inventory1", "Inventory2", "Fixtureret:RetainerPage1"]
    # HQ and NQ of the same item are separate stacks
    assert stacks[(5056, True)].quantity == 3
    assert stacks[(5056, False)].quantity == 9
    assert stacks[(42918, True)].quantity == 1
    assert len(stacks) == 13
    # a stack split between a retainer bag and its market board is still one aggregate stack
    assert stacks[(5540, False)].quantity == 30 + 10 + 40 + 20
    assert inv.retainers == ["Fixtureret"] and inv.books == {1}


def test_container_filter(inv):
    only_bags = adv.aggregate(inv.entries, ["Inventory"])
    ids = {s.item_id for s in only_bags}
    assert 5111 not in ids and 2 not in ids and 5106 in ids
    copper = next(s for s in only_bags if s.item_id == 5106)
    assert copper.quantity == 27
    assert {s.item_id for s in adv.aggregate(inv.entries, ["Retainer"])} == {5106, 5111, 5540, 5541}
    assert {s.item_id for s in adv.aggregate(inv.entries, ["fixtureret"])} == {5106, 5111, 5540, 5541}
    assert {s.item_id for s in adv.aggregate(inv.entries, ["Inventory2", "Crystals"])} == {5106, 5361, 5056, 2, 5541}


def test_load_completed_accepts_list_or_object(tmp_path):
    p1 = tmp_path / "a.json"
    p1.write_text("[1, 2, 3]")
    p2 = tmp_path / "b.json"
    p2.write_text(json.dumps({"completedRecipes": [4, "5"]}))
    assert adv.load_completed(p1) == {1, 2, 3}
    assert adv.load_completed(p2) == {4, 5}


# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------

def rows_by_name(rows):
    return {(r["name"], r["hq"]): r for r in rows}


def test_verdicts(data, inv):
    # one-step semantics; transitive behaviour is covered by test_downstream_open_recipe_blocks_safe
    rows = adv.analyse(adv.aggregate(inv.entries), data, inv.completed, None, None, direct_only=True)
    by = rows_by_name(rows)

    krill = by[("Northern Krill", False)]
    assert (krill["uses"], krill["done"], krill["verdict"]) == (0, 0, "SAFE")
    assert krill["reason"].startswith("no recipes use it")

    tin = by[("Tin Ore", False)]
    assert (tin["uses"], tin["done"], tin["open"], tin["verdict"]) == (2, 2, 0, "SAFE")
    assert tin["openExamples"] == []

    copper = by[("Copper Ore", False)]
    assert (copper["uses"], copper["done"], copper["open"], copper["verdict"]) == (5, 3, 2, "OPEN")
    assert copper["openExamples"] == ["Deepgold Nugget (BSM 71)", "Deepgold Nugget (ARM 71)"]
    assert "lowest is Deepgold Nugget (BSM 71)" in copper["reason"]
    assert [r["recipeId"] for r in copper["recipes"] if r["done"]] == [1, 170, 663]

    coat = by[("Archeo Kingdom Coat of Healing", True)]
    assert coat["uses"] == 0 and coat["craftable"] is True and coat["verdict"] == "SAFE"
    assert coat["vendorPrice"] == 650

    book = by[("Master Carpenter I", False)]
    assert book["untradable"] is True and book["verdict"] == "SAFE"

    # two Bronze Ingot rows, both open on Bronze Hatchet
    assert by[("Bronze Ingot", True)]["openExamples"] == ["Bronze Hatchet (BSM 3)"]
    assert by[("Bronze Ingot", False)]["openExamples"] == ["Bronze Hatchet (BSM 3)"]

    # examples cap at three
    fire = by[("Fire Shard", False)]
    assert fire["uses"] == 7 and fire["open"] == 4 and len(fire["openExamples"]) == 3


def test_sort_safe_first(data, inv):
    rows = adv.analyse(adv.aggregate(inv.entries), data, inv.completed, None, None, direct_only=True)
    verdicts = [r["verdict"] for r in rows]
    assert verdicts == sorted(verdicts, key=adv.RANK.__getitem__)
    safe = [r["name"] for r in rows if r["verdict"] == "SAFE"]
    assert safe[:4] == sorted(safe[:4], key=str.lower)  # uses-0 items alphabetical
    assert safe[-1] == "Tin Ore"                          # all-done sorts after uses-0
    open_rows = [r for r in rows if r["verdict"] == "OPEN"]
    assert [r["open"] for r in open_rows] == sorted(r["open"] for r in open_rows)


def test_unknown_when_no_completion(data, inv):
    rows = adv.analyse(adv.aggregate(inv.entries), data, None, None, None)
    by = rows_by_name(rows)
    assert by[("Copper Ore", False)]["verdict"] == "UNKNOWN"
    assert by[("Copper Ore", False)]["done"] is None
    assert by[("Copper Ore", False)]["openExamples"] == ["Bronze Ingot (BSM 1)", "Bronze Ingot (ARM 1)", "Copper Ingot (GSM 1)"]
    assert by[("Northern Krill", False)]["verdict"] == "SAFE"   # no recipes: safe even without completion data
    assert adv._cell(by[("Copper Ore", False)], "done") == "unknown"
    table = adv.format_table(rows)
    assert "unknown" in table and "UNKNOWN" in table


# --------------------------------------------------------------------------
# Market
# --------------------------------------------------------------------------

def test_summarise_market_scope_and_hq_preference():
    e = dict(AGGREGATED[5106], itemId=5106)
    assert adv.summarise_market(e, hq=False) == (55, "world", 94.6)
    # HQ stack with an empty hq block falls back to NQ
    assert adv.summarise_market(e, hq=True) == (55, "world", 94.6)
    # HQ block wins when it has data
    assert adv.summarise_market(dict(AGGREGATED[5056]), hq=True) == (50, "world", 1.8)
    assert adv.summarise_market(dict(AGGREGATED[5056]), hq=False) == (35, "world", 51.2)
    # no world listing: dc, then region
    assert adv.summarise_market(dict(AGGREGATED[42918]), hq=True) == (30000, "dc", 1.8)
    assert adv.summarise_market(dict(AGGREGATED[2606]), hq=False) == (1, "region", 294.7)
    assert adv.summarise_market(None, hq=False) == (None, "", None)


def test_get_market_batches_and_caches(cache_dir, net):
    ids = list(range(1000, 1150)) + [5106]
    result = adv.get_market(cache_dir, "Adamantoise", ids, now=1000.0)
    calls = [c for c in net.calls if c[0] == "aggregated"]
    assert len(calls) == 2 and all(len(c[2]) <= 100 for c in calls)
    assert result[5106]["nq"]["minListing"]["world"]["price"] == 55
    assert result[1000] is None
    # a second call inside the hour is served from disk
    net.calls.clear()
    again = adv.get_market(cache_dir, "Adamantoise", ids, now=1000.0 + adv.MARKET_TTL_SECONDS - 1)
    assert again[5106] == result[5106]
    assert not net.calls
    # after the hour it refetches
    adv.get_market(cache_dir, "Adamantoise", [5106], now=1000.0 + adv.MARKET_TTL_SECONDS + 1)
    assert [c for c in net.calls if c[0] == "aggregated"] == [("aggregated", "Adamantoise", (5106,))]


def test_get_marketable_caches(cache_dir, net):
    s = adv.get_marketable(cache_dir, now=50.0)
    assert 5106 in s and 7778 not in s
    adv.get_marketable(cache_dir, now=60.0)
    assert len([c for c in net.calls if c[0] == "marketable"]) == 1


def test_fetch_aggregated_handles_404_and_429(monkeypatch):
    answers = iter([(429, b"", {"Retry-After": "1"}), (200, json.dumps({"results": [], "failedItems": [1]}).encode(), {})])
    monkeypatch.setattr(adv, "http_get", lambda url, timeout=60: next(answers))
    monkeypatch.setattr(adv.time, "sleep", lambda *_: None)
    assert adv.fetch_aggregated("Aether", [1]) == {"results": [], "failedItems": [1]}
    monkeypatch.setattr(adv, "http_get", lambda url, timeout=60: (404, b"", {}))
    assert adv.fetch_aggregated("Nowhere", [1, 2]) == {"results": [], "failedItems": [1, 2]}


# --------------------------------------------------------------------------
# CLI end to end
# --------------------------------------------------------------------------

def test_cli_end_to_end(cache_dir, net, tmp_path, capsys):
    out_json = tmp_path / "out.json"
    out_csv = tmp_path / "out.csv"
    rc = adv.run(["--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--direct-only",
                  "--json", str(out_json), "--csv", str(out_csv)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "Fixture Character @ Adamantoise" in text
    assert "6 recipes completed" in text
    assert "prices: Adamantoise" in text
    assert "verdicts: SAFE 7, OPEN 6" in text
    lines = text.splitlines()
    first_item = lines[3].split("  ")[0].strip()
    assert first_item == "Archeo Kingdom Coat of Healing"
    # market cells: world price, dc fallback, unmarketable book
    assert "55 world" in text and "30,000 dc" in text and "n/a" in text
    # HQ marker
    assert any("Bronze Ingot" in ln and "HQ" in ln for ln in lines)

    doc = json.loads(out_json.read_text(encoding="utf-8"))
    assert doc["meta"]["completionKnown"] is True
    assert doc["meta"]["marketScope"] == "Adamantoise"
    copper = next(i for i in doc["items"] if i["itemId"] == 5106)
    assert copper["quantity"] == 126 and copper["marketMin"] == 55 and copper["marketable"] is True
    book = next(i for i in doc["items"] if i["itemId"] == 7778)
    assert book["marketable"] is False and book["marketMin"] is None

    with open(out_csv, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 13
    assert rows[0]["verdict"] == "SAFE"
    assert {r["name"] for r in rows if r["verdict"] == "OPEN"} == {"Copper Ore", "Bronze Ingot", "Maple Lumber", "Iron Ore", "Fire Shard"}
    # only marketable ids were sent to Universalis, in one batch
    agg = [c for c in net.calls if c[0] == "aggregated"]
    assert len(agg) == 1 and 7778 not in agg[0][2] and agg[0][1] == "Adamantoise"


def test_cli_only_safe_container_and_world(cache_dir, net, capsys):
    rc = adv.run(["--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--direct-only",
                  "--only-safe", "--container", "Inventory", "--world", "Aether"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "prices: Aether" in text
    assert "OPEN" not in text.replace("open recipe", "")
    assert "Iron Ore" not in text and "Fire Shard" not in text
    assert "Northern Krill" in text and "Tin Ore" in text
    assert [c for c in net.calls if c[0] == "aggregated"][0][1] == "Aether"


def test_cli_no_market_and_missing_state(cache_dir, net, tmp_path, capsys):
    rc = adv.run(["--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--no-market"])
    assert rc == 0
    assert "prices: off" in capsys.readouterr().out
    assert not net.calls
    rc = adv.run(["--state", str(tmp_path / "nope.json"), "--cache-dir", str(cache_dir)])
    assert rc == 2


def test_market_failure_does_not_kill_verdicts(cache_dir, monkeypatch, capsys):
    write_mini_sheets(cache_dir / "csv")
    monkeypatch.setattr(adv, "fetch_marketable", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    rc = adv.run(["--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--direct-only"])
    assert rc == 0
    out, err = capsys.readouterr()
    assert "market lookup failed" in err
    assert "verdicts: SAFE 7, OPEN 6" in out


# --------------------------------------------------------------------------
# ITEMFDR.DAT fallback
# --------------------------------------------------------------------------

def make_itemfdr(path: Path, saddlebag: dict[int, int], retainer: dict[int, int]) -> None:
    """Build a synthetic ITEMFDR.DAT the way tools/itemfdr_parse.py expects:
    16-byte header, then XOR 0x73 body of [ids uint32 x N][qty uint16 x N]
    blocks. 140 slots = saddlebag, 189 slots (after an 8-byte id) = retainer."""
    def block(n: int, items: dict[int, int]) -> bytes:
        ids = [0] * n
        qty = [0] * n
        for slot, (iid, q) in enumerate(items.items()):
            ids[slot], qty[slot] = iid, q
        return struct.pack(f"<{n}I", *ids) + struct.pack(f"<{n}H", *qty)

    body = block(140, saddlebag) + b"\xff" * 8 + block(189, retainer) + b"\xff" * 8
    path.write_bytes(b"\x00" * 16 + bytes(b ^ 0x73 for b in body))


def test_itemfdr_mode(cache_dir, net, tmp_path, capsys):
    dat = tmp_path / "ITEMFDR.DAT"
    # the parser needs at least three real ids per block to call it a run
    make_itemfdr(dat, {5106: 7, 2606: 95, 1_000_000 + 5056: 3, 42918: 1}, {5106: 99, 5111: 40, 5107: 12})
    inv = adv.load_itemfdr(dat)
    assert inv.completed is None and inv.world is None
    stacks = {(s.item_id, s.hq): s for s in adv.aggregate(inv.entries)}
    assert stacks[(5106, False)].quantity == 106
    assert stacks[(5106, False)].locations == ["SaddleBag", "retainer1:RetainerBag"]
    assert stacks[(5056, True)].quantity == 3
    assert (5056, False) not in stacks

    rc = adv.run(["--itemfdr", str(dat), "--cache-dir", str(cache_dir), "--direct-only"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "completion unknown" in text and "prices: Aether" in text
    assert "UNKNOWN" in text and "unknown" in text
    assert "verdicts: SAFE 2, UNKNOWN 4" in text

    completed = tmp_path / "done.json"
    completed.write_text(json.dumps([1, 170, 663, 3817, 3822, 5001]))
    rc = adv.run(["--itemfdr", str(dat), "--cache-dir", str(cache_dir), "--completed", str(completed), "--no-market", "--direct-only"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "6 recipes completed" in text
    assert "UNKNOWN" not in text
    assert "verdicts: SAFE 5, OPEN 1" in text   # Bronze Ingot HQ still open on Bronze Hatchet


def test_entries_normalize_raw_hq_and_collectable_ids():
    from advisor.advisor import _entries_from_list
    rows = [
        {"itemId": 1005083, "quantity": 3, "hq": False, "container": "Inventory1"},
        {"itemId": 505083, "quantity": 1, "hq": False, "container": "Inventory1"},
        {"itemId": 5083, "quantity": 2, "hq": False, "container": "Inventory1"},
    ]
    got = _entries_from_list(rows)
    assert [(e.item_id, e.hq) for e in got] == [(5083, True), (5083, False), (5083, False)]


def test_book_gated_recipes_are_labelled_and_optionally_ignored(data):
    from advisor.advisor import analyse, Stack, Recipe
    # synthetic: item 999001 feeds two recipes, one plain (done), one behind book 7 (not done)
    # gating only matters under --all-recipes: by default a master recipe is never a target (#20)
    data.recipes[900001] = Recipe(id=900001, result_item=5057, craft_type="Blacksmith", level=10, stars=0, ingredients=[(999001, 1)], notebook=41)
    data.recipes[900002] = Recipe(id=900002, result_item=5057, craft_type="Blacksmith", level=50, stars=0, ingredients=[(999001, 1)], secret_book="Master Blacksmith II", secret_book_id=7, notebook=1001)
    data.uses[999001] = [900001, 900002]
    st = Stack(item_id=999001, quantity=1, hq=False, locations=["Inventory1"])
    row = analyse([st], data, completed={900001}, market=None, marketable=None, books={1, 2}, all_recipes=True)[0]
    assert row["verdict"] == "OPEN" and row["gated"] == 1 and "[needs Master Blacksmith II]" in row["openExamples"][0]
    row2 = analyse([st], data, completed={900001}, market=None, marketable=None, books={1, 2}, ignore_book_gated=True, all_recipes=True)[0]
    assert row2["verdict"] == "SAFE" and "master books" in row2["reason"]
    row3 = analyse([st], data, completed={900001}, market=None, marketable=None, books={7}, all_recipes=True)[0]
    assert row3["verdict"] == "OPEN" and row3["gated"] == 0
    row4 = analyse([st], data, completed={900001}, market=None, marketable=None, books={1, 2})[0]
    assert row4["verdict"] == "SAFE" and row4["logUses"] == 1 and "1 master or special recipes ignored" in row4["reason"]


def test_downstream_open_recipe_blocks_safe(data):
    from advisor.advisor import analyse, Stack, Recipe
    # wing -> leather (done); leather -> boots (not done). Wing must be OPEN via leather.
    data.recipes[910001] = Recipe(id=910001, result_item=910100, craft_type="Leatherworker", level=47, stars=0, ingredients=[(910000, 1)], notebook=169)
    data.recipes[910002] = Recipe(id=910002, result_item=910200, craft_type="Leatherworker", level=50, stars=0, ingredients=[(910100, 2)], notebook=169)
    data.uses[910000] = [910001]
    data.uses[910100] = [910002]
    st = Stack(item_id=910000, quantity=1, hq=False, locations=["Inventory1"])
    row = analyse([st], data, completed={910001}, market=None, marketable=None)[0]
    assert row["verdict"] == "OPEN" and row["directUses"] == 1 and row["downstreamUses"] == 1
    assert row["openExamples"][0].startswith("via ")
    row_direct = analyse([st], data, completed={910001}, market=None, marketable=None, direct_only=True)[0]
    assert row_direct["verdict"] == "SAFE"
    row_all = analyse([st], data, completed={910001, 910002}, market=None, marketable=None)[0]
    assert row_all["verdict"] == "SAFE"


def test_only_level_log_recipes_are_targets(data):
    """#20: master recipes have no checkbox. A raw whose only use is a master recipe is SAFE,
    unless the master product leads on to an unfinished level recipe, however deep."""
    from advisor.advisor import analyse, Stack, Recipe
    assert data.recipes[1].level_log and data.recipes[688].level_log and not data.recipes[35878].level_log
    # Garlean Fiber feeds only the coat's master recipe
    fiber = Stack(item_id=5340, quantity=5, hq=False, locations=["Inventory1"])
    row = analyse([fiber], data, completed=set(), market=None, marketable=None)[0]
    assert (row["verdict"], row["uses"], row["logUses"]) == ("SAFE", 1, 0)
    assert "no level-log recipe needs it" in row["reason"]
    assert analyse([fiber], data, completed=set(), market=None, marketable=None, all_recipes=True)[0]["verdict"] == "OPEN"

    # ore -> [master] ingot -> [master] plate -> [level, not done] barding: the ore is kept
    data.recipes[920001] = Recipe(id=920001, result_item=920100, craft_type="Goldsmithing", level=50, stars=1,
                                  ingredients=[(920000, 3)], secret_book="Master Goldsmith I", secret_book_id=4, notebook=1000)
    data.recipes[920002] = Recipe(id=920002, result_item=920200, craft_type="Goldsmithing", level=50, stars=1,
                                  ingredients=[(920100, 1)], secret_book="Master Goldsmith I", secret_book_id=4, notebook=1000)
    data.recipes[920003] = Recipe(id=920003, result_item=920300, craft_type="Armorcraft", level=50, stars=0,
                                  ingredients=[(920200, 2)], notebook=89)
    data.uses[920000], data.uses[920100], data.uses[920200] = [920001], [920002], [920003]
    ore = Stack(item_id=920000, quantity=9, hq=False, locations=["Inventory1"])
    row = analyse([ore], data, completed=set(), market=None, marketable=None, books=set())[0]
    assert row["verdict"] == "OPEN" and row["logUses"] == 1 and row["gated"] == 0
    assert row["openExamples"][0].startswith("via item 920100 > item 920200: ")
    row_done = analyse([ore], data, completed={920003}, market=None, marketable=None)[0]
    assert row_done["verdict"] == "SAFE" and "2 master or special recipes ignored" in row_done["reason"]


# --------------------------------------------------------------------------
# Cleanup mode (#22)
# --------------------------------------------------------------------------

def test_game_sort_key_matches_in_game_sort(data):
    from advisor.advisor import Item, StaticData

    def mk(iid, name, param, major, minor, ilvl):
        return Item(id=iid, name=name, category="", untradable=False, price_low=0, unique=False, can_hq=False,
                    sort_param=param, order_major=major, order_minor=minor, level_item=ilvl)
    items = {
        1: mk(1, "Zebra Crystal", 1, 7, 1, 1),        # lowest Param wins whatever the name
        2: mk(2, "Apple Ore", 40, 6, 2, 1),
        3: mk(3, "Apple Ingot", 40, 6, 3, 1),         # same bucket, later OrderMinor
        4: mk(4, "Bronze Ore", 40, 6, 2, 1),          # same as 2 but later by name
        5: mk(5, "Zinc Ore", 40, 6, 2, 50),           # same category, higher item level comes first
        6: mk(6, "Apple Ore", 40, 6, 2, 1),           # identical to 2 except id
        7: mk(7, "A Materia", 25, 7, 0, 70),          # Param between crystals and ore
        8: mk(8, "Aardvark Coat", 5, 3, 2, 710),      # gear bucket
    }
    sd = StaticData(items=items, recipes={}, uses={}, craftable={})
    order = sorted(items, key=sd.game_sort_key)
    assert order == [1, 8, 7, 5, 2, 6, 4, 3]
    # unknown items sort last, by id
    assert sd.game_sort_key(999) > sd.game_sort_key(3)
    # the real loader fills the fields from the sheets
    assert (data.items[2].sort_param, data.items[5106].sort_param, data.items[42918].sort_param) == (1, 40, 5)
    assert (data.items[5106].order_major, data.items[5106].order_minor, data.items[5056].order_minor) == (6, 2, 3)
    assert data.items[27706].level_item == 390
    ids = sorted([2, 5106, 5056, 27706, 5361, 2606, 5667, 42918, 7778], key=data.game_sort_key)
    assert [data.items[i].name for i in ids] == [
        "Fire Shard", "Archeo Kingdom Coat of Healing", "Heavens' Eye Materia IV", "Northern Krill",
        "Copper Ore", "Deepgold Nugget", "Bronze Ingot", "Maple Lumber", "Master Carpenter I"]


def test_cleanup_action_rule():
    """#43: list, never vendor (Daniel, 2026-09-27), the same rule as bagmess."""
    act = adv.cleanup_action
    assert act(1, 1, 1, False, marketable=True) == "LIST"               # a 1-gil stack is still listed
    assert act(1, None, 1, False, marketable=True) == "LIST"            # nothing listed yet: still LIST
    assert act(1, None, 1, False) == "LIST"                             # market unknown (--no-market): tradable is LIST
    assert act(5, None, 1, False, marketable=False) == "VENDOR"         # the board refuses it, a vendor pays
    assert act(650, 5000, 1, True, marketable=True) == "VENDOR"         # untradable but the vendor pays: never LIST
    assert act(0, 5000, 1, True) == "DISCARD"                           # untradable and unsellable
    assert act(0, None, 1, False, marketable=False) == "DISCARD"        # nobody takes it
    assert act(None, None, 1, None) == "LIST"


def test_cleanup_action_old_threshold_rule():
    """--threshold N brings back the 2026-09-19 rule."""
    act = adv.cleanup_action
    assert act(1, 150, 1, False, 100) == "LIST"                    # unit price clears the threshold
    assert act(1, 99, 1, False, 100) == "VENDOR"                   # just under it
    assert act(1, 75, 105, False, 100) == "LIST"                   # 105 x 75 = 7,875 >= 1,000: stack override
    assert act(1, 75, 13, False, 100) == "VENDOR"                  # 975 < 1,000
    assert act(1, 75, 13, False, 50) == "LIST"                     # threshold is configurable
    assert act(0, None, 5, False, 100) == "DISCARD"                # nobody pays anything
    assert act(0, 5000, 1, True, 100) == "DISCARD"                 # untradable and unsellable
    assert act(0, 5000, 1, False, 100) == "LIST"                   # vendor price 0 does not stop a listing


def test_market_estimate_skips_troll_listings():
    """#43: a cheapest listing in nine figures and over 10x the sales is a troll; the average stands in."""
    troll = {"nq": {"minListing": {"world": {"price": 100_000_000}}, "averageSalePrice": {"world": {"price": 100.4}},
                    "dailySaleVelocity": {"world": {"quantity": 1.7}}}}
    assert adv.market_estimate(troll, hq=False) == (
        100, "avg world", 1.7, "cheapest listing 100,000,000 skipped as a troll (sales average 100)")
    # under nine figures is expensive, not a troll, however far above the sales (Daniel, 2026-10-01)
    pricey = {"nq": {"minListing": {"world": {"price": 99_999_999}}, "averageSalePrice": {"world": {"price": 100.4}}}}
    assert adv.market_estimate(pricey, hq=False)[:2] == (99_999_999, "world")
    # nine figures that really sells for nine figures is not a troll
    rare = {"nq": {"minListing": {"world": {"price": 150_000_000}}, "averageSalePrice": {"dc": {"price": 120_000_000}}}}
    assert adv.market_estimate(rare, hq=False)[:2] == (150_000_000, "world")
    # Lupin Seedling, 2026-09-29: 1.7M looks absurd but sells around 1M on the data center: not a troll
    real = {"nq": {"minListing": {"world": {"price": 1699999}}, "averageSalePrice": {"dc": {"price": 1033333.7}}}}
    assert adv.market_estimate(real, hq=False)[:2] == (1699999, "world")
    # no sale history: the listing stands
    assert adv.market_estimate(dict(AGGREGATED[5106]), hq=False) == (55, "world", 94.6, "")
    assert adv.market_estimate(None, hq=False) == (None, "", None, "")


def test_market_estimate_flags_sub_100m_outliers():
    """Sub-100M listings >= 10,000 gil and > 10x sale average keep (price, scope) and emit marketNote."""
    cut_stone = {"nq": {"minListing": {"world": {"price": 1_000_000}}, "averageSalePrice": {"world": {"price": 1451.3}},
                        "dailySaleVelocity": {"world": {"quantity": 2.5}}}}
    assert adv.market_estimate(cut_stone, hq=False) == (
        1_000_000, "world", 2.5, "outlier listing (689x world sales average 1,451)")
    bat_fang = {"nq": {"minListing": {"world": {"price": 100_001}}, "averageSalePrice": {"world": {"price": 133.7}}}}
    assert adv.market_estimate(bat_fang, hq=False) == (
        100_001, "world", None, "outlier listing (748x world sales average 134)")
    below_troll = {"nq": {"minListing": {"world": {"price": 99_999_999}}, "averageSalePrice": {"world": {"price": 100.4}}}}
    assert adv.market_estimate(below_troll, hq=False) == (
        99_999_999, "world", None, "outlier listing (996,016x world sales average 100)")
    hq_dc_avg = {"hq": {"minListing": {"world": {"price": 10_101_010}}, "averageSalePrice": {"dc": {"price": 304.1}}},
                 "nq": {"averageSalePrice": {"world": {"price": 50.0}}}}
    assert adv.market_estimate(hq_dc_avg, hq=True) == (
        10_101_010, "world", None, "outlier listing (33,216x dc sales average 304)")
    hq_no_avg = {"hq": {"minListing": {"world": {"price": 50_000}}, "averageSalePrice": {}},
                 "nq": {"averageSalePrice": {"world": {"price": 100.0}}}}
    assert adv.market_estimate(hq_no_avg, hq=True) == (50_000, "world", None, "")
    at_floor = {"nq": {"minListing": {"world": {"price": 10_000}}, "averageSalePrice": {"world": {"price": 999.9}}}}
    assert adv.market_estimate(at_floor, hq=False) == (
        10_000, "world", None, "outlier listing (10x world sales average 1,000)")
    exact_10x = {"nq": {"minListing": {"world": {"price": 10_000}}, "averageSalePrice": {"world": {"price": 1_000.0}}}}
    assert adv.market_estimate(exact_10x, hq=False) == (10_000, "world", None, "")
    below_floor = {"nq": {"minListing": {"world": {"price": 9_999}}, "averageSalePrice": {"world": {"price": 10.0}}}}
    assert adv.market_estimate(below_floor, hq=False) == (9_999, "world", None, "")
    # Legitimately expensive item within 10x of recent sales (Lupin Seedling-scale) stays unflagged.
    legit_high = {"nq": {"minListing": {"world": {"price": 1_699_999}}, "averageSalePrice": {"world": {"price": 999_999.0}}}}
    assert adv.market_estimate(legit_high, hq=False) == (1_699_999, "world", None, "")
    non_positive_world = {"nq": {"minListing": {"world": {"price": 50_000}},
                                 "averageSalePrice": {"world": {"price": 0}, "region": {"price": 500.0}}}}
    assert adv.market_estimate(non_positive_world, hq=False) == (
        50_000, "world", None, "outlier listing (100x region sales average 500)")
    rare_nine_fig = {"nq": {"minListing": {"world": {"price": 150_000_000}}, "averageSalePrice": {"dc": {"price": 120_000_000}}}}
    assert adv.market_estimate(rare_nine_fig, hq=False) == (150_000_000, "world", None, "")


def test_cli_cleanup_surfaces_outlier_market_note(cache_dir, net, monkeypatch, tmp_path, capsys, data, inv):
    """cleanup keeps sub-100M outlier prices and appends marketNote to table, JSON, and CSV notes."""
    outlier_market = {
        5540: {"itemId": 5540, "nq": {"minListing": {"world": {"price": 1_000_000}},
                                      "averageSalePrice": {"world": {"price": 1451.3}},
                                      "dailySaleVelocity": {"world": {"quantity": 2.5}}}},
        5541: {"itemId": 5541, "nq": {"minListing": {"world": {"price": 1_699_999}},
                                      "averageSalePrice": {"world": {"price": 999_999.0}},
                                      "dailySaleVelocity": {"world": {"quantity": 1.0}}}},
    }
    monkeypatch.setattr(adv, "fetch_aggregated", lambda scope, ids: {
        "results": [outlier_market[i] for i in ids if i in outlier_market],
        "failedItems": [i for i in ids if i not in outlier_market],
    })
    out_json = tmp_path / "cleanup.json"
    out_csv = tmp_path / "cleanup.csv"
    rc = adv.run(["cleanup", "--state", str(FIXTURE), "--cache-dir", str(cache_dir),
                  "--no-shops", "--no-positions", "--json", str(out_json), "--csv", str(out_csv)])
    assert rc == 0
    expected_note = "outlier listing (689x world sales average 1,451)"
    text = capsys.readouterr().out
    bags_obs = next(ln for ln in text.splitlines() if ln.startswith("Obsidian") and "Bag" in ln)
    bags_salt = next(ln for ln in text.splitlines() if ln.startswith("Rock Salt") and "Bag" in ln)
    assert "30,000,000" in bags_obs and expected_note in bags_obs
    assert "84,999,950" in bags_salt and "outlier" not in bags_salt

    doc = json.loads(out_json.read_text(encoding="utf-8"))
    by_name = {it["name"]: it for it in doc["groups"][0]["items"]}
    assert (by_name["Obsidian"]["marketMin"], by_name["Obsidian"]["marketScope"]) == (1_000_000, "world")
    assert by_name["Obsidian"]["marketNote"] == expected_note
    assert by_name["Obsidian"]["notes"] == expected_note
    assert (by_name["Rock Salt"]["marketMin"], by_name["Rock Salt"]["marketScope"]) == (1_699_999, "world")
    assert by_name["Rock Salt"]["marketNote"] == "" and by_name["Rock Salt"]["notes"] == ""

    with open(out_csv, encoding="utf-8", newline="") as f:
        csv_rows = {(r["group"], r["name"]): r for r in csv.DictReader(f)}
    assert csv_rows[("Bags", "Obsidian")]["marketMin"] == "1000000"
    assert csv_rows[("Bags", "Obsidian")]["notes"] == expected_note
    assert csv_rows[("Bags", "Rock Salt")]["notes"] == ""

    groups = adv.group_for_cleanup(inv.entries, inv.retainers)
    joined = adv.cleanup_rows(groups, data, inv.completed, outlier_market, set(MARKETABLE),
                              inv.books, None, unlocks={5540: True})
    bags_joined = {r["name"]: r for g, rows in joined if g == adv.BAGS_GROUP for r in rows}
    assert bags_joined["Obsidian"]["notes"] == f"already learned; {expected_note}"


def test_group_for_cleanup(inv):
    groups = adv.group_for_cleanup(inv.entries, inv.retainers)
    names = [n for n, _ in groups]
    assert names == [adv.BAGS_GROUP, adv.SADDLE_GROUP, "Fixtureret", adv.LISTED_GROUP]
    by = {n: {(s.item_id, s.hq): s for s in stacks} for n, stacks in groups}
    # Inventory1-4 merge; Crystals and armoury are not cleanup containers
    assert by[adv.BAGS_GROUP][(5106, False)].quantity == 27
    assert (2, False) not in by[adv.BAGS_GROUP]
    assert by[adv.SADDLE_GROUP].keys() == {(5540, False)}
    # split stack stays with the retainer, board quantity noted
    ob = by["Fixtureret"][(5540, False)]
    assert (ob.quantity, ob.market_quantity, ob.group) == (40, 20, "Fixtureret")
    assert ob.locations == ["Fixtureret:RetainerPage2", "Fixtureret:RetainerMarket"]
    # board-only stack moves to the listed group and leaves the retainer group
    assert (5541, False) not in by["Fixtureret"]
    salt = by[adv.LISTED_GROUP][(5541, False)]
    assert (salt.quantity, salt.market_quantity, salt.locations) == (99, 0, ["Fixtureret:RetainerMarket"])
    # containers cleanup ignores
    assert adv.cleanup_group(adv.Entry(1, 1, False, "ArmoryRings")) is None
    assert adv.cleanup_group(adv.Entry(1, 1, False, "RetainerEquippedItems", "X")) is None
    assert adv.cleanup_group(adv.Entry(1, 1, False, "PremiumSaddleBag2")) == (adv.SADDLE_GROUP, False)
    assert adv.cleanup_group(adv.Entry(1, 1, False, "RetainerPage7", "X")) == ("X", False)
    assert adv.cleanup_group(adv.Entry(1, 1, False, "RetainerMarket", "X")) == ("X", True)
    # retainers come out in dump order even when entries are shuffled
    entries = [adv.Entry(5540, 1, False, "RetainerPage1", "B"), adv.Entry(5540, 1, False, "RetainerPage1", "A")]
    assert [n for n, _ in adv.group_for_cleanup(entries, ["A", "B"])] == ["A", "B"]


def test_cleanup_header_freshness(inv):
    from datetime import datetime, timezone
    now = datetime(2026, 9, 17, 21, 3, tzinfo=timezone.utc)   # 3 min after the fixture's 18:30-02:30
    lines = adv.cleanup_header(inv, "Adamantoise", 100, now=now)
    default = adv.cleanup_header(inv, "Adamantoise", None, now=now)
    assert default[2].endswith("prices: Adamantoise; LIST whenever the market board takes it, VENDOR only when it cannot be listed")
    assert lines[0].startswith("cleanup: state.json written 3 min ago")
    assert "Fixture Character @ Adamantoise" in lines[0]
    assert lines[1] == "retainers in dump: Fixtureret; saddlebag: SaddleBag1"
    assert "6 recipes completed; prices: Adamantoise; threshold 100 gil/unit (LIST at >= 100/unit or stack >= 1,000)" in lines[2]
    # TOF-30: a player with fewer than 3 retainers is not warned about it
    assert lines[3].startswith("WARNING:") and "retainer" not in lines[3] and "min old" not in lines[3]
    later = adv.cleanup_header(inv, None, 100, now=datetime(2026, 9, 17, 21, 41, tzinfo=timezone.utc))
    assert "dump is 41 min old" in later[3] and "prices: off" in later[2]
    assert "no job levels in the dump" in lines[3]
    assert lines[-1].startswith("CRAFT: take it to your bags")
    inv.retainers = ["A", "B", "C"]
    inv.job_levels = {"GSM": 10}
    fresh = adv.cleanup_header(inv, "Adamantoise", 100, now=now)
    assert not any(ln.startswith("WARNING") for ln in fresh)
    assert adv.parse_written_at("2026-09-19T17:00:44.8600906Z").tzinfo is not None
    assert adv.parse_written_at("") is None and adv.parse_written_at("yesterday") is None


def test_cli_cleanup_no_market(cache_dir, net, tmp_path, capsys):
    out_json = tmp_path / "cleanup.json"
    out_csv = tmp_path / "cleanup.csv"
    rc = adv.run(["cleanup", "--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--no-market",
                  "--json", str(out_json), "--csv", str(out_csv)])
    assert rc == 0
    assert not net.calls
    text = capsys.readouterr().out
    lines = text.splitlines()
    assert lines[0].startswith("cleanup: state.json written") and "Fixture Character @ Adamantoise" in lines[0]
    assert "retainers in dump: Fixtureret; saddlebag: SaddleBag1" in text
    assert "prices: off" in text
    assert "WARNING:" in text and "retainer(s)" not in text
    heads = [ln for ln in lines if ln.startswith("== ")]
    assert heads == ["== Bags (2 stacks) ==", "== Saddlebag (1 stacks) ==", "== Fixtureret (1 stacks) ==",
                     "== Already listed on market boards (1 stacks) ==",
                     "== Keeping for later (4) =="]
    # only SAFE ingredients: Obsidian and Rock Salt (Copper Ring done); Tin Ore is OPEN downstream, krill is not an ingredient
    assert "Northern Krill" not in text and "Copper Ore" not in text
    keep = lines[lines.index(heads[-1]) + 3:]
    assert any(ln.startswith("Tin Ore") and "BSM 1, you are 0" in ln for ln in keep)   # no job levels in the fixture
    bags = lines[lines.index(heads[0]) + 3: lines.index(heads[0]) + 5]
    assert bags[0].startswith("Obsidian") and bags[1].startswith("Rock Salt")   # game order: same category, by name
    assert "Bag" in bags[0] and bags[0].rstrip().endswith("LIST")               # #43: tradable, market unknown
    assert bags[1].rstrip().endswith("LIST")                                    # vendor price 0 does not matter
    ret = lines[lines.index(heads[2]) + 3]
    assert "Fixtureret, 20 on board" in ret and ret.split("  ")[0] == "Obsidian"
    assert "LIST whenever the market board takes it, VENDOR only when it cannot be listed" in text
    assert lines[-1] == "actions: LIST 4; LIST stack value 0 gil; already listed: 1 stacks"

    doc = json.loads(out_json.read_text(encoding="utf-8"))
    assert doc["meta"]["mode"] == "cleanup" and doc["meta"]["threshold"] is None and doc["meta"]["retainers"] == ["Fixtureret"]
    assert [g["name"] for g in doc["groups"]] == [adv.BAGS_GROUP, adv.SADDLE_GROUP, "Fixtureret", adv.LISTED_GROUP]
    ob = doc["groups"][2]["items"][0]
    assert (ob["quantity"], ob["marketQuantity"], ob["where"], ob["action"]) == (40, 20, "Fixtureret, 20 on board", "LIST")
    with open(out_csv, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [(r["group"], r["name"], r["action"]) for r in rows] == [
        ("Bags", "Obsidian", "LIST"), ("Bags", "Rock Salt", "LIST"), ("Saddlebag", "Obsidian", "LIST"),
        ("Fixtureret", "Obsidian", "LIST"), (adv.LISTED_GROUP, "Rock Salt", "LIST")]


def test_cli_cleanup_with_market_and_threshold(cache_dir, net, capsys):
    rc = adv.run(["cleanup", "--state", str(FIXTURE), "--cache-dir", str(cache_dir)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "prices: Adamantoise" in text
    agg = [c for c in net.calls if c[0] == "aggregated"]
    assert len(agg) == 1 and set(agg[0][2]) == {5540, 5541} and agg[0][1] == "Adamantoise"
    lines = text.splitlines()
    bags = [ln for ln in lines if ln.startswith("Obsidian") or ln.startswith("Rock Salt")]
    # Bags: Obsidian 30 x 150 = 4,500 LIST; Rock Salt 50 x 20 = 1,000 clears the stack rule
    assert "150 world" in bags[0] and "4,500" in bags[0] and bags[0].rstrip().endswith("LIST")
    assert "20 world" in bags[1] and "1,000" in bags[1] and bags[1].rstrip().endswith("LIST")
    # Bags 4,500 + 1,000, Saddlebag 10 x 150, Fixtureret 40 x 150; the listed group is not counted
    assert lines[-1] == f"actions: LIST 4; LIST stack value {4500 + 1000 + 1500 + 6000:,} gil; already listed: 1 stacks"
    # a higher threshold turns the small stacks back into VENDOR
    rc = adv.run(["cleanup", "--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--threshold", "1000"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "threshold 1,000 gil/unit (LIST at >= 1,000/unit or stack >= 10,000)" in text
    body = text.split("== Bags", 1)[1].rsplit("\n", 2)[0]   # groups only, without the footer
    assert "LIST" not in body
    assert text.splitlines()[-1] == "actions: VENDOR 3, DISCARD 1; LIST stack value 0 gil; already listed: 1 stacks"


def test_old_command_still_works_without_subcommand(cache_dir, net, capsys):
    rc = adv.run(["--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--no-market", "--only-safe", "--only-ingredients"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "verdicts: SAFE 2" in text and "Obsidian" in text and "Rock Salt" in text


def test_screen_positions_render_from_display_order():
    from advisor.advisor import CleanupStack, screen_positions

    class FakeReading:
        def __init__(self, tab, slot): self.tab, self.slot = tab, slot

    class FakePos:
        def __init__(self, owner, idx, retainer_id=None, tab=1, slot=1):
            self.owner, self.display_index, self.retainer_id = owner, idx, retainer_id
            self.readings = (FakeReading(tab, slot),)

    class FakeOrder:
        def lookup(self, container, slot, retainer_id=None):
            if container == "Inventory2" and slot == 3: return FakePos("Player", 38, tab=2, slot=4)
            if container == "PremiumSaddleBag2" and slot == 0: return FakePos("PremiumSaddlebag", 35, tab=2, slot=1)
            if container == "RetainerPage4" and slot == 0 and retainer_id == 7: return FakePos("Retainer", 156, retainer_id=7, tab=5, slot=17)
            return None

    st = CleanupStack(item_id=1, hq=False, quantity=3, locations=[],
                      positions=[("Inventory2", 3, 0), ("PremiumSaddleBag2", 0, 0), ("RetainerPage4", 0, 7), ("Inventory1", 99, 0)])
    assert screen_positions(st, FakeOrder()) == ["t2:4", "PR1", "t3L:17"]   # page 5 is tab 3, left grid
    assert screen_positions(st, None) == []


# --------------------------------------------------------------------------
# Craft list (#20)
# --------------------------------------------------------------------------

def craft_inv(entries, completed, books=frozenset(), retainers=("Fixtureret",)):
    return adv.Inventory(entries=[adv.Entry(item_id=i, quantity=q, hq=False, container=c, owner=o, slot=n)
                                  for n, (i, q, c, o) in enumerate(entries)],
                         completed=set(completed), books=set(books), retainers=list(retainers))


def craft_by_name(sections):
    return {r["name"]: r for rows in sections.values() for r in rows}


def test_craft_sections_and_counts(data):
    inv = craft_inv([
        (5107, 12, "Inventory1", ""),              # Tin Ore: Bronze Ingot by BSM and ARM, one product
        (5106, 7, "Inventory2", ""),               # Copper Ore: many products, never a row
        (5056, 9, "Inventory2", ""),               # Bronze Ingot: only makes the hatchet
        (5111, 40, "RetainerPage1", "Fixtureret"),  # Iron Ore: Iron Ingot, ARM 13, never made
        (5540, 30, "Inventory1", ""),              # Obsidian + Rock Salt: Copper Ring, made
        (5541, 50, "Inventory1", ""),
        (5361, 5, "Inventory1", ""),               # Maple Lumber: Bronze Hatchet, BSM 3
        (2, 999, "Crystals", ""),                  # crystals never count
    ], completed={1, 170, 688})
    sections = adv.craft_rows(inv, data, {"BSM": 1, "ARM": 20, "GSM": 10})
    by = craft_by_name(sections)
    assert "Copper Ore" not in by and "Fire Shard" not in by

    tin = by["Tin Ore"]
    assert tin["section"] == adv.MADE_SECTION and tin["product"] == "Bronze Ingot"
    # all or nothing: 12 crafts need 24 Copper Ore, and 3 of the 7 are reserved for unfinished level recipes
    assert (tin["crafts"], tin["left"], tin["craftsByMaterial"]) == (0, 12, 12)
    assert tin["missing"] == ["20 Copper Ore"] and tin["joinsStack"] and tin["slotsFreed"] == 0

    iron = by["Iron Ore"]
    assert iron["section"] == adv.CHECKBOX_SECTION and iron["job"] == "ARM" and iron["done"] is False
    assert (iron["crafts"], iron["left"], iron["joinsStack"], iron["slotsFreed"]) == (40, 0, False, 0)
    assert iron["where"] == ["Fixtureret"]

    # one recipe, two materials: allocated together, the limiting stack is used up
    obsidian, salt = by["Obsidian"], by["Rock Salt"]
    assert obsidian["section"] == adv.MADE_SECTION and (obsidian["crafts"], obsidian["left"]) == (30, 0)
    assert (salt["crafts"], salt["left"], salt["missing"]) == (30, 20, ["20 Obsidian"])
    assert obsidian["with"] == ["Rock Salt"] and obsidian["slotsFreed"] == 0 and salt["slotsFreed"] == 0

    for name in ("Maple Lumber", "Bronze Ingot"):
        assert by[name]["section"] == adv.LATER_SECTION and by[name]["blocked"] == "BSM 3, you are 1"
    assert [r["name"] for r in sections[adv.CHECKBOX_SECTION]] == ["Iron Ore"]


def test_craft_slots_freed_when_product_is_held(data):
    inv = craft_inv([(5111, 20, "Inventory1", ""), (5111, 20, "RetainerPage1", "Fixtureret"),
                     (5057, 5, "Inventory3", "")], completed={5001})
    row = craft_by_name(adv.craft_rows(inv, data, {"ARM": 20}))["Iron Ore"]
    assert row["section"] == adv.MADE_SECTION and row["joinsStack"] and row["slotsFreed"] == 2
    assert adv.craft_note(dict(row, productSafe=False)) == "40x into Iron Ingot (ARM 13)"


def test_craft_allocation_checkbox_first_then_finish_stacks(data):
    """#20, the live Black Alumen case: 7 Black Alumen, Coeurl Fur never made, Raptor and Peiste
    Leather made before, one other unfinished recipe needing 2. The checkbox gets one craft, the
    reserve keeps 2, Raptor Skin finishes its stack, Peiste Skin gets nothing (no partial crafts)."""
    from advisor.advisor import Recipe
    alumen, coeurl, raptor, peiste = 930000, 930001, 930002, 930003

    def add(rid, result, ings, notebook=169):
        data.recipes[rid] = Recipe(id=rid, result_item=result, craft_type="Leatherworking", level=50, stars=0,
                                   ingredients=ings, notebook=notebook)
        data.craftable[result] = [rid]
        for i, _ in ings:
            data.uses.setdefault(i, []).append(rid)

    add(930101, 930201, [(coeurl, 1), (alumen, 1), (2, 1)])      # Coeurl Fur: never made
    add(930102, 930202, [(raptor, 1), (alumen, 1)])              # Raptor Leather: made
    add(930103, 930203, [(peiste, 1), (alumen, 1)])              # Peiste Leather: made
    add(930104, 930204, [(alumen, 2), (930009, 1)])              # unfinished, cannot make it: reserve 2
    inv = craft_inv([(alumen, 7, "Inventory1", ""), (coeurl, 20, "RetainerPage1", "Fixtureret"),
                     (raptor, 3, "Inventory1", ""), (peiste, 31, "Inventory2", "")], completed={930102, 930103})
    by = {r["itemId"]: r for rows in adv.craft_rows(inv, data, {"LTW": 57}).values() for r in rows}
    assert by[coeurl]["section"] == adv.CHECKBOX_SECTION
    assert (by[coeurl]["crafts"], by[coeurl]["left"], by[coeurl]["missing"]) == (1, 19, ["18 item 930000"])
    assert (by[raptor]["crafts"], by[raptor]["left"]) == (3, 0)
    assert (by[peiste]["crafts"], by[peiste]["missing"]) == (0, ["30 item 930000"])
    assert adv.craft_note(dict(by[coeurl], productSafe=False)) == (
        "1x into item 930201 (LTW 50), NEW CHECKBOX, 19 left, waiting for 18 item 930000")
    assert adv.keep_reason(by[peiste]) == "waiting for 30 item 930000"


def test_craft_master_step_toward_the_level_log(data):
    from advisor.advisor import Recipe
    data.recipes[920001] = Recipe(id=920001, result_item=920100, craft_type="Goldsmithing", level=50, stars=1,
                                  ingredients=[(920000, 3)], secret_book="Master Goldsmith I", secret_book_id=4, notebook=1000)
    data.recipes[920003] = Recipe(id=920003, result_item=920300, craft_type="Armorcraft", level=50, stars=0,
                                  ingredients=[(920100, 2)], notebook=89)
    data.uses[920000], data.uses[920100] = [920001], [920003]
    data.craftable[920100], data.craftable[920300] = [920001], [920003]
    held = [(920000, 9, "Inventory1", "")]
    later = craft_by_name(adv.craft_rows(craft_inv(held, set()), data, {"GSM": 60}))["item 920000"]
    assert later["section"] == adv.LATER_SECTION and later["blocked"] == "needs Master Goldsmith I"
    row = craft_by_name(adv.craft_rows(craft_inv(held, set(), books={4}), data, {"GSM": 60}))["item 920000"]
    assert row["section"] == adv.MADE_SECTION and row["crafts"] == 3
    assert adv.craft_note(dict(row, productSafe=False)) == "3x into item 920100 (GSM 50), master recipe"


def test_cli_cleanup_crafts_beat_selling(cache_dir, net, tmp_path, capsys):
    """#20: with job levels, single-purpose materials that can be processed are CRAFT, even when
    the product only gets sold afterwards; what cannot be processed yet is listed with the reason."""
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state["jobLevels"] = {"ARM": 20, "GSM": 10, "BSM": 1}
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    out_json = tmp_path / "cleanup.json"
    rc = adv.run(["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market", "--json", str(out_json)])
    assert rc == 0
    text = capsys.readouterr().out
    rows = {(g["name"], i["name"]): i for g in json.loads(out_json.read_text(encoding="utf-8"))["groups"] for i in g["items"]}
    iron = rows[("Fixtureret", "Iron Ore")]
    assert iron["action"] == "CRAFT" and iron["notes"] == "40x into Iron Ingot (ARM 13), NEW CHECKBOX, then sell it"
    tin = rows[("Bags", "Tin Ore")]
    assert tin["action"] == "CRAFT" and tin["notes"].startswith("12x into Bronze Ingot (BSM 1)")
    obsidian = rows[("Bags", "Obsidian")]
    assert obsidian["action"] == "CRAFT" and "then sell it" in obsidian["notes"]      # Copper Ring feeds nothing
    assert rows[(adv.LISTED_GROUP, "Rock Salt")]["action"] == "LIST"                # on a board: never CRAFT
    assert "Maple Lumber" in text and "BSM 3, you are 1" in text
    assert "tick 1 new checkboxes" in text
    doc = json.loads(out_json.read_text(encoding="utf-8"))
    assert {k["name"]: k["why"] for k in doc["keeping"]}["Maple Lumber"] == "BSM 3, you are 1"


# --------------------------------------------------------------------------
# Plan (#30)
# --------------------------------------------------------------------------

def test_plan_deposits_withdraws_and_checks_space(data, monkeypatch):
    monkeypatch.setattr(adv, "BAG_CAPACITY", 5)
    inv = craft_inv([
        (5361, 5, "Inventory1", ""),                # Maple Lumber: kept for the hatchet, Fixtureret has some
        (2606, 95, "Inventory1", ""),               # Northern Krill: not an ingredient, never deposited
        (5540, 30, "Inventory2", ""),               # Obsidian + Rock Salt: Copper Ring, made before
        (5541, 50, "Inventory2", ""),
        (5111, 40, "RetainerPage1", "Fixtureret"),  # Iron Ore: Iron Ingot, a new checkbox
        (5361, 3, "RetainerPage2", "Fixtureret"),
    ], completed={688}, retainers=("Fixtureret", "Ghost"))
    inv.job_levels = {"ARM": 20, "GSM": 10, "BSM": 1}
    crafts, _ = adv.craft_plan(inv, data)
    plan = adv.build_plan(inv, data, [], crafts, ventures=0)
    # Iron Ingot's NQ and HQ stacks appear, then the Iron Ore is used up (2 slots, 1 back); the
    # ring's two stacks appear next (1 + 2 = 3), then Obsidian and Rock Salt are used up
    assert plan["bagFree"] == 1 and plan["withdrawSlots"] == 1 and plan["productSlots"] == 3
    assert plan["needed"] == 1 + 3 + adv.PLAN_MARGIN
    assert plan["withdraw"] == {"Fixtureret": ["Iron Ore x40"]}
    assert plan["deposit"] == {"Fixtureret, joins a stack already there": ["Maple Lumber x5"]}
    assert plan["fits"] is False and plan["uncaptured"] == ["Ghost"]
    assert plan["craft"] == ["Armorer: Iron Ingot x40 (NEW CHECKBOX)", "Goldsmith: Copper Ring x30"]
    text = adv.format_plan(plan, "plan: test")
    assert "one crafter at a time" in text and "WARNING: nothing in the dump for Ghost" in text
    assert text.splitlines()[-2].strip().endswith(" advisor/advisor.py cleanup")


def test_plan_counts_an_hq_stack_for_products_that_can_be_hq(data):
    """2026-09-29: HQ results never merge with NQ, so a product that can be HQ may need two slots."""
    inv = craft_inv([(5111, 40, "Inventory1", "")], completed=set())
    inv.job_levels = {"ARM": 20}
    crafts, _ = adv.craft_plan(inv, data)
    assert adv.build_plan(inv, data, [], crafts)["productSlots"] == 2        # Iron Ingot NQ and HQ
    held = craft_inv([(5111, 40, "Inventory1", ""), (5057, 2, "Inventory2", ""), (5057, 1, "Inventory3", "")],
                     completed=set())
    held.entries[-1].hq = True                                                # both qualities already in the bags
    held.job_levels = {"ARM": 20}
    crafts, _ = adv.craft_plan(held, data)
    assert adv.build_plan(held, data, [], crafts)["productSlots"] == 0


def test_plan_sells_bag_vendor_stacks_but_not_ones_a_craft_adds_to(data):
    inv = craft_inv([(5111, 40, "Inventory1", ""), (2606, 95, "Inventory1", ""), (5057, 2, "Inventory2", "")],
                    completed=set())
    inv.job_levels = {"ARM": 20}
    crafts, _ = adv.craft_plan(inv, data)
    result = [(adv.BAGS_GROUP, [{"itemId": 2606, "hq": False, "action": "VENDOR"},
                                {"itemId": 5057, "hq": False, "action": "VENDOR"}])]
    plan = adv.build_plan(inv, data, result, crafts)
    assert [s.split()[1:3] for s in plan["sell"]] == [["Northern", "Krill"]]   # Iron Ingot is the craft's product
    assert plan["withdraw"] == {} and plan["deposit"] == {}


def _venture_inv():
    """Three retainers, no crafts, 4 stacks in the bags: Maple Lumber, Obsidian and Rock Salt are
    ingredients (deposit candidates), Northern Krill is not."""
    inv = craft_inv([
        (5361, 5, "Inventory1", ""),
        (5540, 30, "Inventory1", ""),
        (5541, 50, "Inventory2", ""),
        (2606, 95, "Inventory2", ""),
        (5111, 40, "RetainerPage1", "Kitaret"),
        (5106, 7, "RetainerPage1", "Ironkeeper"),
        (5107, 12, "RetainerPage1", "Quill'keeper"),
    ], completed=set(), retainers=("Kitaret", "Ironkeeper", "Quill'keeper"))
    inv.job_levels = {}
    return inv


def test_plan_keeps_bag_room_for_venture_rewards(data, monkeypatch):
    """#14: venture rewards land in the bags, two stacks per retainer, so plan keeps that room there.
    The old math kept none: 4 free in the bags looked like plenty, and no deposit was planned."""
    monkeypatch.setattr(adv, "BAG_CAPACITY", 8)           # 4 used, 4 free
    monkeypatch.setattr(adv, "RETAINER_CAPACITY", 2)      # each retainer has one free slot
    inv = _venture_inv()
    crafts, _ = adv.craft_plan(inv, data)
    assert crafts == {}
    before = adv.build_plan(inv, data, [], crafts, ventures=0)
    assert before["needed"] == 0 and before["deposit"] == {}
    plan = adv.build_plan(inv, data, [], crafts)
    assert plan["ventureSlots"] == 6 and plan["needed"] == 6 and plan["craftNeeded"] == 0
    # Retainers are filled to their last slot (no room kept there); Northern Krill is never deposited
    assert plan["deposited"] == 2 and plan["fits"] is True
    assert sorted(it for items in plan["deposit"].values() for it in items) == ["Maple Lumber x5", "Obsidian x30"]
    text = adv.format_plan(plan, "plan: test")
    assert "no crafts, and venture rewards 6 more (they land in the bags)" in text
    assert ("WARNING: the bags have 4 free, but collecting the ventures brings up to 6 stacks into them. "
            "Sell and deposit first (below), then collect and resend the ventures.") in text
    # Room enough already: no warning
    assert "WARNING" not in adv.format_plan(adv.build_plan(inv, data, [], crafts, ventures=4), "plan: test")


def test_plan_warns_when_the_bags_cannot_take_the_ventures(data, monkeypatch):
    monkeypatch.setattr(adv, "BAG_CAPACITY", 8)
    monkeypatch.setattr(adv, "RETAINER_CAPACITY", 1)      # every retainer is full: nothing can be deposited
    inv = _venture_inv()
    crafts, _ = adv.craft_plan(inv, data)
    plan = adv.build_plan(inv, data, [], crafts)
    assert plan["deposited"] == 0 and plan["fits"] is False and plan["freeForVentures"] == 4
    text = adv.format_plan(plan, "plan: test")
    assert ("Even after selling and depositing below, only 4 would be free: make room before you collect "
            "and resend the ventures.") in text


def test_plan_ventures_come_on_top_of_the_crafts(data, monkeypatch):
    monkeypatch.setattr(adv, "BAG_CAPACITY", 5)
    inv = craft_inv([(5361, 5, "Inventory1", ""), (5111, 40, "RetainerPage1", "Fixtureret")],
                    completed={688}, retainers=("Fixtureret", "Ghost"))
    inv.job_levels = {"ARM": 20}
    crafts, _ = adv.craft_plan(inv, data)
    plan = adv.build_plan(inv, data, [], crafts)
    assert plan["needed"] == plan["craftNeeded"] + 4 and plan["craftNeeded"] > 0
    assert "the crafts need" in adv.format_plan(plan, "plan: test")


def test_cli_plan_ventures_flag(cache_dir, net, tmp_path, capsys):
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    base = ["plan", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market", "--no-positions"]
    assert adv.run(base + ["--ventures", "5", "--json", str(tmp_path / "plan.json")]) == 0
    assert "venture rewards 5 more" in capsys.readouterr().out
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["plan"]["ventureSlots"] == 5
    assert adv.run(base + ["--ventures", "0"]) == 0
    assert "venture rewards" not in capsys.readouterr().out


# --------------------------------------------------------------------------
# Storage layout (#13)
# --------------------------------------------------------------------------

def test_layout_kinds_from_the_default_file(data):
    layout = lay.load_layout(lay.SEED_LAYOUT)
    # Rock Salt: one Goldsmith recipe; two Culinarian ones make it a cooking material
    data.recipes[95001] = adv.Recipe(95001, 4650, "Cooking", 1, 0, [(5541, 1)])
    data.recipes[95002] = adv.Recipe(95002, 4650, "Cooking", 1, 0, [(5541, 2)])
    kinds = {data.item_name(i): layout.kind(data, i) for i in (30004, 30003, 2548, 5667, 4650, 2606, 5361, 30001)}
    assert kinds == {"Grade 5 Dark Matter": "bag", "Glamour Dispeller": "bag", "Blunt Hatchet": "gear",
                     "Heavens' Eye Materia IV": "materia", "Boiled Egg": "consumables",
                     "Northern Krill": "fishing tackle", "Maple Lumber": "crafting materials", "Flawless Band": "other"}
    data.uses[5541] = data.uses[5541] + [95001, 95002]
    assert layout.kind(data, 5541) == "cooking materials"
    assert layout.places_for(data, 5541) == ("cooking materials", ["Quill'keeper"])
    assert layout.places_for(data, 2548) == ("gear", ["Kitaret"])


def test_layout_file_errors(tmp_path):
    bad = tmp_path / "layout.json"
    bad.write_text(json.dumps({"places": {"gear": ["Kitaret"]}, "items": {"Topsoil": "furnishings"}}), encoding="utf-8")
    with pytest.raises(lay.LayoutError, match="furnishings"):
        lay.load_layout(bad)
    with pytest.raises(lay.LayoutError, match="no such layout file"):
        lay.load_layout(tmp_path / "missing.json")


def _layout_inv(data):
    data.uses[30004] = [9001]       # make Dark Matter an ingredient, so only the layout keeps it in the bags
    inv = craft_inv([
        (5361, 5, "Inventory1", ""),                # Maple Lumber: crafting materials
        (2548, 1, "Inventory1", ""),                # Blunt Hatchet: gear, an ingredient of the Vintage Hatchet
        (30004, 3, "Inventory2", ""),               # Grade 5 Dark Matter: stays in the bags
        (5111, 40, "RetainerPage1", "Fixtureret"),  # Iron Ore: Iron Ingot, a new checkbox
        (5361, 3, "RetainerPage2", "Fixtureret"),   # Fixtureret already has Maple Lumber
        (2606, 9, "RetainerPage1", "Ironkeeper"),
        (5340, 2, "RetainerPage1", "Kitaret"),
        (5667, 1, "RetainerPage1", "Kitaret"),
    ], completed={688}, retainers=("Fixtureret", "Ironkeeper", "Kitaret"))
    inv.job_levels = {"ARM": 20}
    return inv


def _write_layout(path, places, items=None):
    path.write_text(json.dumps({"places": places, "items": items or {}}), encoding="utf-8")
    return lay.load_layout(path)


def test_plan_deposits_only_where_the_layout_says(data, monkeypatch, tmp_path):
    monkeypatch.setattr(adv, "BAG_CAPACITY", 4)
    monkeypatch.setattr(adv, "RETAINER_CAPACITY", 2)      # Ironkeeper has one free slot, Kitaret none
    inv = _layout_inv(data)
    crafts, _ = adv.craft_plan(inv, data)
    layout = lay.load_layout(lay.SEED_LAYOUT)
    plan = adv.build_plan(inv, data, [], crafts, layout=layout)
    # Maple Lumber goes to Ironkeeper, not onto Fixtureret's stack; the hatchet's place is full, so plan
    # asks; Dark Matter is never deposited
    assert plan["deposit"] == {"Ironkeeper": ["Maple Lumber x5"]}
    assert plan["deposited"] == 1
    assert plan["ask"] == {"gear (Kitaret is full)": ["Blunt Hatchet x1"]}
    assert "Dark Matter" not in json.dumps(plan)
    text = adv.format_plan(plan, "plan: test")
    assert "Decide where these go, the layout has no room for gear (Kitaret is full):" in text
    assert "storage layout: the default (layout.json" in text

    # Changing the file changes the advice: crafting materials on Fixtureret join its stack, and gear
    # may go to the saddlebag once the dump has one
    inv.entries.append(adv.Entry(item_id=4650, quantity=1, hq=False, container="SaddleBag1", owner="", slot=0))
    changed = _write_layout(tmp_path / "layout.json", {"crafting materials": ["fixtureret"], "gear": ["Saddlebag"],
                                                       "bag": ["Bag"]}, {"*Dark Matter": "bag"})
    plan = adv.build_plan(inv, data, [], crafts, layout=changed)
    assert plan["deposit"] == {"Fixtureret, joins a stack already there": ["Maple Lumber x5"],
                               "Saddlebag": ["Blunt Hatchet x1"]}
    assert plan["ask"] == {}

    # A place the dump does not have is said as such. Without a bag rule Dark Matter is just another
    # ingredient; a kind with no places uses those of other, and Ironkeeper has one free slot
    missing = _write_layout(tmp_path / "layout2.json", {"gear": ["Quill'keeper"], "other": ["Ironkeeper"]})
    plan = adv.build_plan(inv, data, [], crafts, layout=missing)
    assert plan["deposit"] == {"Ironkeeper": ["Maple Lumber x5"]}
    assert plan["ask"] == {"gear (Quill'keeper is not one of your retainers)": ["Blunt Hatchet x1"],
                           "crafting materials (Ironkeeper is full)": ["Grade 5 Dark Matter x3"]}


def test_plan_asks_only_for_the_slots_still_missing(data, monkeypatch):
    monkeypatch.setattr(adv, "BAG_CAPACITY", 8)           # 5 free, 6 needed: one slot short
    monkeypatch.setattr(adv, "RETAINER_CAPACITY", 1)      # Ironkeeper and Kitaret are both full
    inv = _layout_inv(data)
    crafts, _ = adv.craft_plan(inv, data)
    plan = adv.build_plan(inv, data, [], crafts, layout=lay.load_layout(lay.SEED_LAYOUT), ventures=0)
    assert plan["needed"] - plan["bagFree"] == 1 and plan["deposit"] == {}
    assert plan["ask"] == {"crafting materials (Ironkeeper is full)": ["Maple Lumber x5"]}


def test_cli_plan_layout_flag(cache_dir, net, tmp_path, capsys):
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    bad = tmp_path / "layout.json"
    bad.write_text("{}", encoding="utf-8")
    assert adv.run(["plan", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market",
                    "--layout", str(bad)]) == 2
    assert "storage layout" in capsys.readouterr().err


def test_cli_plan(cache_dir, net, tmp_path, capsys):
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state["jobLevels"] = {"ARM": 20, "GSM": 10, "BSM": 1}
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    assert adv.run(["plan", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market",
                    "--json", str(tmp_path / "plan.json")]) == 0
    text = capsys.readouterr().out
    assert text.startswith("plan: state.json written") and "Craft" in text and "Run cleanup again" in text
    assert "Armorer: Iron Ingot x40 (NEW CHECKBOX)" in text
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["meta"]["mode"] == "plan"


# --------------------------------------------------------------------------
# #41: gear belongs to bagmess, food and potions to cleanup, and keep answers
# --------------------------------------------------------------------------

def _state_41(tmp_path, completed_extra=()):
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state["inventory"] += [
        {"container": "Inventory3", "slot": 0, "itemId": 4650, "quantity": 12, "hq": False},   # Boiled Egg
        {"container": "Inventory3", "slot": 1, "itemId": 4552, "quantity": 3, "hq": False},    # Hi-Potion
        {"container": "Inventory3", "slot": 2, "itemId": 4556, "quantity": 5, "hq": False},    # untradable tonic
        {"container": "Inventory3", "slot": 4, "itemId": 4557, "quantity": 5, "hq": False},    # untradable, no vendor
        {"container": "Inventory3", "slot": 3, "itemId": 2548, "quantity": 1, "hq": False},    # Blunt Hatchet
        {"container": "Inventory3", "slot": 5, "itemId": 30021, "quantity": 4, "hq": False},   # a potion a recipe uses
    ]
    # Hi-Potions only on the retainer's market board
    state["retainers"]["1001"]["items"].append(
        {"container": "RetainerMarket", "slot": 2, "itemId": 4552, "quantity": 6, "hq": False, "collectable": False})
    state["completedRecipes"] += list(completed_extra)
    path = tmp_path / "state41.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def _cleanup_41(cache_dir, tmp_path, *extra):
    path = _state_41(tmp_path, completed_extra=[9001, 91003])   # the hatchet's and the elixir's recipes are done
    out_json = tmp_path / "c.json"
    rc = adv.run(["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market",
                  "--keep-file", str(tmp_path / "none.json"), "--json", str(out_json), "--no-table", *extra])
    assert rc == 0
    return {g["name"]: {i["name"]: i for i in g["items"]} for g in json.loads(out_json.read_text(encoding="utf-8"))["groups"]}


def test_cleanup_skips_food_and_potions_no_recipe_uses(cache_dir, net, tmp_path):
    """Daniel, 2026-11-24: no advice on what to eat or drink."""
    groups = _cleanup_41(cache_dir, tmp_path)
    consumables = {"Boiled Egg", "Hi-Potion", "Company-issue Tonic", "Durability Draught"}
    for name, rows in groups.items():
        if name != adv.LISTED_GROUP:
            assert not consumables & set(rows), name
    assert all(r["action"] != "USE" and "use it" not in r["notes"] for rows in groups.values() for r in rows.values())
    # not counted either: the footer counts the rows that are left
    footer = adv.cleanup_footer([(n, list(rows.values())) for n, rows in groups.items()])
    assert footer.splitlines()[0] == "actions: LIST 4, ASK 1; LIST stack value 0 gil; already listed: 2 stacks"


def test_cleanup_keeps_potions_a_recipe_uses_and_listed_ones(cache_dir, net, tmp_path):
    groups = _cleanup_41(cache_dir, tmp_path)
    bags = groups[adv.BAGS_GROUP]
    assert bags["Spoiled Tonic"]["action"] == "ASK"     # untradable: never given up without the player's word
    assert groups[adv.LISTED_GROUP]["Hi-Potion"]["action"] == "LIST"   # already on the board: the list matches it
    assert "Blunt Hatchet" not in bags                                # gear, even though a recipe uses it
    assert "Archeo Kingdom Coat of Healing" not in bags and "Northern Krill" not in bags   # gear; not food


def test_cleanup_keep_answers(cache_dir, net, tmp_path, capsys):
    keep = tmp_path / "keep.json"
    assert adv.run(["cleanup", "keep", "spoiled tonic", "--keep-file", str(keep), "--cache-dir", str(cache_dir)]) == 0
    assert "Spoiled Tonic: kept" in capsys.readouterr().out
    assert adv.run(["cleanup", "keep", "Blunt Hatchet", "--keep-file", str(keep), "--cache-dir", str(cache_dir)]) == 1
    assert adv.run(["cleanup", "keep", "o", "--keep-file", str(keep), "--cache-dir", str(cache_dir)]) == 1   # ambiguous
    assert adv.run(["cleanup", "keep", "list", "--keep-file", str(keep), "--cache-dir", str(cache_dir)]) == 0
    assert capsys.readouterr().out.strip() == "keep: Spoiled Tonic"
    path = _state_41(tmp_path, completed_extra=[91003])   # its one recipe is done: a SAFE ingredient
    rc = adv.run(["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market", "--keep-file", str(keep)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "kept: Spoiled Tonic x4" in text
    assert not any(ln.startswith("Spoiled Tonic") for ln in text.splitlines())
    assert adv.run(["cleanup", "keep", "forget", "Spoiled Tonic", "--keep-file", str(keep), "--cache-dir", str(cache_dir)]) == 0
    assert adv.load_keep(keep) == set()


def test_crafts_never_process_gear(cache_dir, data, tmp_path):
    """The Blunt Hatchet is a single-purpose ingredient (Vintage Hatchet), but gear is bagmess's."""
    inv = adv.load_state(_state_41(tmp_path))
    inv.job_levels = {"BSM": 20}
    crafts, stuck = adv.craft_plan(inv, data)
    assert 2548 not in crafts and all(r["itemId"] != 2548 for r in stuck)


# --------------------------------------------------------------------------
# #12: items an NPC sells for gil any time
# --------------------------------------------------------------------------

def write_mini_shop_sheets(csv_dir: Path) -> None:
    """One vendor in Old Gridania selling the band, the dispeller, Dark Matter and Northern Krill, plus
    empty other shop sheets."""
    def dump(name, header, rows):
        with open(csv_dir / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(rows)
    gil = 0x40000
    dump("ENpcBase", ["#", "ENpcData[0]"], [[1001, gil]])
    dump("ENpcResident", ["#", "Singular"], [[1001, "Alaric"]])
    dump("GilShop", ["#", "Name", "Quest", "FestivalId"], [[gil, "", 0, 0]])
    dump("GilShopItem", ["#", "Item", "QuestRequired[0]", "QuestRequired[1]", "AchievementRequired", "StateRequired"],
         [[f"{gil}.0", 30001, 0, 0, 0, 100], [f"{gil}.1", 2606, 0, 0, 0, 100],
          [f"{gil}.2", 30003, 0, 0, 0, 100], [f"{gil}.3", 30004, 0, 0, 0, 100], [f"{gil}.4", 30005, 0, 0, 0, 100]])
    for name, header in [("SpecialShop", ["#", "Name", "UseCurrencyType"]), ("TopicSelect", ["#", "Name"]),
                         ("PreHandler", ["#", "Target"]), ("CustomTalk", ["#", "SpecialLinks"]),
                         ("CustomTalkNestHandlers", ["#", "NestHandler"]), ("InclusionShop", ["#", "ShopName"]),
                         ("InclusionShopCategory", ["#", "InclusionShopSeries"]), ("InclusionShopSeries", ["#", "SpecialShop"]),
                         ("FateShop", ["#"])]:
        dump(name, header, [])
    dump("Level", ["#", "Object", "Map", "Type"], [[1, 1001, 3, 8]])
    dump("Map", ["#", "PlaceName"], [[3, 30]])
    dump("PlaceName", ["#", "Name"], [[30, "Old Gridania"]])


def test_cleanup_takes_rebuyable_items_but_never_tackle_or_supplies(cache_dir, net, tmp_path):
    write_mini_shop_sheets(cache_dir / "csv")
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state["inventory"] += [
        {"container": "Inventory3", "slot": 0, "itemId": 30001, "quantity": 1, "hq": False},
        {"container": "Inventory3", "slot": 1, "itemId": 30002, "quantity": 3, "hq": False},
        {"container": "Inventory3", "slot": 2, "itemId": 30003, "quantity": 185, "hq": False},
        {"container": "Inventory3", "slot": 3, "itemId": 30004, "quantity": 2, "hq": False},
        {"container": "Inventory3", "slot": 4, "itemId": 30001, "quantity": 1, "hq": True},
        {"container": "Inventory3", "slot": 5, "itemId": 30005, "quantity": 1, "hq": False},
    ]
    path = tmp_path / "state12.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    out_json = tmp_path / "c.json"
    base = ["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market",
            "--keep-file", str(tmp_path / "none.json"), "--json", str(out_json), "--no-table"]
    assert adv.run(base) == 0

    def bags():
        return {i["name"]: i for g in json.loads(out_json.read_text(encoding="utf-8"))["groups"]
                if g["name"] == adv.BAGS_GROUP for i in g["items"] if not i["hq"]}

    def bags_hq():
        return {i["name"] for g in json.loads(out_json.read_text(encoding="utf-8"))["groups"]
                if g["name"] == adv.BAGS_GROUP for i in g["items"] if i["hq"]}
    rows = bags()
    assert rows["Flawless Band"]["action"] == "LIST"
    assert rows["Flawless Band"]["notes"] == "rebuy for 24 gil from Alaric (Old Gridania)"
    assert "Glamour Dispeller" not in rows and "Grade 5 Dark Matter" not in rows   # always kept (#52)
    assert "Flawless Band" not in bags_hq()          # vendors sell normal quality only: an HQ copy cannot be bought back
    assert "Dear Band" not in rows                   # 2,000 gil to buy back with nothing earned: more than REBUY_MAX_LOSS
    assert "Allagan Tin Piece" not in rows          # nobody sells it: no reason to let it go yet
    assert "Northern Krill" not in rows             # rebuyable, but fishing tackle is always kept
    assert (cache_dir / "shops.pickle").exists()
    assert adv.run(base) == 0 and bags()["Flawless Band"]["action"] == "LIST"   # read back from the cache
    assert adv.run(base + ["--no-shops"]) == 0 and "Flawless Band" not in bags()


def test_cleanup_without_shop_sheets_still_runs(cache_dir, net, tmp_path):
    """The shop sheets download on first use; offline, cleanup carries on without rebuyable items."""
    path = _state_41(tmp_path)
    assert adv.run(["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market",
                    "--keep-file", str(tmp_path / "none.json"), "--no-table"]) == 0


# --------------------------------------------------------------------------
# #12 step 3: items that teach something when used
# --------------------------------------------------------------------------

def _state_unlocks(tmp_path, unlocks):
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))
    state["inventory"] += [
        {"container": "Inventory3", "slot": 0, "itemId": 30011, "quantity": 4, "hq": False},
        {"container": "Inventory3", "slot": 1, "itemId": 30013, "quantity": 23, "hq": False},
        {"container": "Inventory3", "slot": 2, "itemId": 30015, "quantity": 1, "hq": False},
        {"container": "Inventory3", "slot": 3, "itemId": 30016, "quantity": 1, "hq": False},
    ]
    if unlocks is not None:
        state["unlockItems"] = {str(k): v for k, v in unlocks.items()}
    path = tmp_path / "state_unlocks.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def _cleanup_json(cache_dir, tmp_path, path):
    out_json = tmp_path / "c.json"
    assert adv.run(["cleanup", "--state", str(path), "--cache-dir", str(cache_dir), "--no-market", "--no-shops",
                    "--keep-file", str(tmp_path / "none.json"), "--json", str(out_json), "--no-table"]) == 0
    out = json.loads(out_json.read_text(encoding="utf-8"))
    rows = {i["name"]: i for g in out["groups"] if g["name"] == adv.BAGS_GROUP for i in g["items"]}
    return rows, {r["name"]: r for r in out["keeping"]}


def test_cleanup_judges_items_that_teach_something(cache_dir, net, tmp_path):
    path = _state_unlocks(tmp_path, {30015: True, 30016: False, 30012: False})
    rows, keeping = _cleanup_json(cache_dir, tmp_path, path)
    assert rows["Wind-up Dullahan"]["action"] == "LIST" and rows["Wind-up Dullahan"]["notes"] == "already learned"
    assert rows["Wind-up Qiqirn"]["action"] == "USE" and "not learned yet" in rows["Wind-up Qiqirn"]["notes"]
    # the faded copy only becomes a roll not learned yet, and nobody can craft another: keep it
    assert "Faded Copy of Hubris" not in rows
    assert keeping["Faded Copy of Hubris"]["why"] == "not learned: Hubris Orchestrion Roll; ALC 13, you are 0"
    # the blank roll goes into the same roll, but a carpenter can make more: not kept for it
    assert rows["Blank Grade 1 Orchestrion Roll"]["action"] == "LIST"


def test_a_faded_copy_can_go_once_its_roll_is_learned(cache_dir, net, tmp_path):
    rows, keeping = _cleanup_json(cache_dir, tmp_path, _state_unlocks(tmp_path, {30012: True}))
    assert rows["Faded Copy of Hubris"]["action"] == "LIST" and "Faded Copy of Hubris" not in keeping


def test_without_unlock_data_nothing_changes(cache_dir, net, tmp_path):
    """An older dump (before plugin 0.8.0.0) has no unlockItems: minions stay out, faded copies are plain ingredients."""
    rows, keeping = _cleanup_json(cache_dir, tmp_path, _state_unlocks(tmp_path, None))
    assert "Wind-up Dullahan" not in rows and "Wind-up Qiqirn" not in rows
    assert rows["Faded Copy of Hubris"]["action"] == "LIST" and "Faded Copy of Hubris" not in keeping


def test_cheap_round_trip():
    from advisor.shops import Seller
    def seller(price):
        return (Seller("Alaric", "Old Gridania", price, False), 1)
    assert adv.cheap_round_trip(seller(16), 1, False)                  # Mutton Stew: 15 gil lost
    assert not adv.cheap_round_trip(seller(30_000), 999, False)        # Flawless Band: about 29,000 lost
    assert adv.cheap_round_trip(seller(1_000), 1_248, False)           # Phoenix Down: you come out ahead
    assert not adv.cheap_round_trip(seller(5), 399, True)              # HQ: vendors sell normal quality
    assert adv.cheap_round_trip(seller(1_000), None, False) and not adv.cheap_round_trip(seller(1_001), None, False)
    assert not adv.cheap_round_trip(None, 5, False)


def test_footer_says_when_crafts_need_space():
    rows = [{"itemId": 1, "action": "CRAFT", "stackValue": None}, {"itemId": 2, "action": "CRAFT", "stackValue": None}]
    crafts = {1: {"slotsFreed": -3, "section": adv.CHECKBOX_SECTION}, 2: {"slotsFreed": 1, "section": "x"}}
    assert "crafts need 2 more slots and tick 1 new checkboxes" in adv.cleanup_footer([("Bags", rows)], crafts)
    crafts[1]["slotsFreed"] = 4
    assert "crafts free 5 slots" in adv.cleanup_footer([("Bags", rows)], crafts)


def test_verdicts_export_keys_nq_hq_and_writes_atomically(cache_dir, net, tmp_path, monkeypatch):
    """#16: advisor verdicts writes verdicts.json atomically to the plugin config folder."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    state_path = _state_41(tmp_path, completed_extra=[9001, 91003])
    state = json.loads(state_path.read_text(encoding="utf-8"))
    # Add an HQ stack of Spoiled Tonic (30021) alongside its NQ stack.
    state["inventory"].append({"container": "Inventory3", "slot": 6, "itemId": 30021, "quantity": 2, "hq": True})
    state_path.write_text(json.dumps(state), encoding="utf-8")

    rc = adv.run(["verdicts", "--state", str(state_path), "--cache-dir", str(cache_dir),
                  "--keep-file", str(tmp_path / "none.json"), "--no-positions", "--no-table"])
    assert rc == 0

    dest = tmp_path / "appdata" / "XIVLauncher" / "pluginConfigs" / "InventoryAdvisor" / "verdicts.json"
    assert dest.exists()
    assert not list(dest.parent.glob("*.tmp"))

    data = json.loads(dest.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert adv.parse_written_at(data["writtenAt"]) is not None
    verdicts = data["verdicts"]
    assert "30021:nq" in verdicts and "30021:hq" in verdicts
    assert verdicts["30021:nq"]["hq"] is False and verdicts["30021:hq"]["hq"] is True
    assert verdicts["30021:nq"]["action"] == "ASK"
    assert "\n" not in verdicts["30021:nq"]["summary"]
    assert verdicts["30021:nq"]["summary"].startswith("Your call: ")
    assert verdicts["30021:nq"]["marketMin"] is None
    # Hi-Potion (4552) on retainer market board is included and has marketMin from mock market
    assert "4552:nq" in verdicts
    assert verdicts["4552:nq"]["action"] == "LIST"


def test_cleanup_verdicts_flag_writes_out(cache_dir, net, tmp_path):
    state_path = _state_41(tmp_path, completed_extra=[9001, 91003])
    out_path = tmp_path / "custom" / "verdicts.json"
    rc = adv.run(["cleanup", "--state", str(state_path), "--cache-dir", str(cache_dir),
                  "--no-market", "--keep-file", str(tmp_path / "none.json"),
                  "--no-positions", "--no-table", "--verdicts", str(out_path)])
    assert rc == 0
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert "30021:nq" in data["verdicts"]
    assert data["verdicts"]["30021:nq"]["marketMin"] is None


def test_saddlebag_read_helper_handles_flag_fallback_and_errors():
    """Plugin 0.11.4.0+ sets saddlebagLoaded; older dumps fall back to SaddleBag*/PremiumSaddleBag* entries."""
    bag_only = {"inventory": [{"container": "Inventory1", "slot": 0, "itemId": 5106, "quantity": 1}]}
    with_saddle = {"inventory": [{"container": "SaddleBag1", "slot": 0, "itemId": 5106, "quantity": 1}]}
    with_premium = {"inventory": [{"container": "PremiumSaddleBag2", "slot": 0, "itemId": 5106, "quantity": 1}]}

    assert adv.saddlebag_read_from_state(bag_only) is False
    assert adv.saddlebag_read_from_state(with_saddle) is True
    assert adv.saddlebag_read_from_state(with_premium) is True
    assert adv.saddlebag_read_from_state(dict(bag_only, saddlebagLoaded=False)) is False
    assert adv.saddlebag_read_from_state(dict(bag_only, saddlebagLoaded=True)) is True
    assert adv.saddlebag_read_from_state(dict(bag_only, saddlebagLoaded=True, errors=["saddlebagLoaded"])) is False


def test_cleanup_plan_verdicts_and_default_warn_on_unread_saddlebag_but_not_read_empty(
    cache_dir, net, data, tmp_path, capsys, monkeypatch
):
    """Every saddlebag-dependent command in advisor.py warns plainly when unread and stays quiet when read and empty."""
    from datetime import datetime, timezone
    now = datetime(2026, 9, 17, 21, 3, tzinfo=timezone.utc)

    base = json.loads(FIXTURE.read_text(encoding="utf-8"))
    base["inventory"] = [e for e in base["inventory"] if not e["container"].startswith(("SaddleBag", "PremiumSaddleBag"))]
    base["jobLevels"] = {"ARM": 20, "GSM": 10, "BSM": 1}
    base["retainers"] = {
        "1001": base["retainers"]["1001"],
        "1002": {"name": "Ironkeeper", "items": [{"container": "RetainerPage1", "slot": 0, "itemId": 5106, "quantity": 5, "hq": False}]},
        "1003": {"name": "Quill'keeper", "items": [{"container": "RetainerPage1", "slot": 0, "itemId": 5107, "quantity": 5, "hq": False}]},
    }

    unread_path = tmp_path / "unread.json"
    unread_path.write_text(json.dumps(base), encoding="utf-8")
    empty_path = tmp_path / "empty.json"
    empty_path.write_text(json.dumps(dict(base, saddlebagLoaded=True)), encoding="utf-8")

    # 1. cleanup_header unit checks (fresh timestamp, 3 retainers: only saddlebag can warn).
    unread_inv = adv.load_state(unread_path)
    empty_inv = adv.load_state(empty_path)
    unread_hdr = adv.cleanup_header(unread_inv, "Adamantoise", None, now=now)
    empty_hdr = adv.cleanup_header(empty_inv, "Adamantoise", None, now=now)
    assert unread_hdr[1].endswith("; saddlebag: not read")
    assert any(ln.startswith("WARNING:") and "saddlebag was not read in this dump; open it once in game" in ln for ln in unread_hdr)
    assert empty_hdr[1].endswith("; saddlebag: empty")
    assert not any(ln.startswith("WARNING:") for ln in empty_hdr)

    # 2. cleanup CLI + JSON
    no_keep = str(tmp_path / "none.json")
    c_unread_json = tmp_path / "cleanup_unread.json"
    assert adv.run(["cleanup", "--state", str(unread_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--no-market", "--no-shops", "--no-positions",
                    "--json", str(c_unread_json)]) == 0
    c_unread_out = capsys.readouterr().out
    assert "saddlebag: not read" in c_unread_out
    assert "saddlebag was not read in this dump; open it once in game" in c_unread_out
    assert json.loads(c_unread_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is False

    c_empty_json = tmp_path / "cleanup_empty.json"
    assert adv.run(["cleanup", "--state", str(empty_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--no-market", "--no-shops", "--no-positions",
                    "--json", str(c_empty_json)]) == 0
    c_empty_out = capsys.readouterr().out
    assert "saddlebag: empty" in c_empty_out
    assert "saddlebag was not read" not in c_empty_out
    assert json.loads(c_empty_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is True

    # 3. plan CLI + JSON, plus read-and-empty saddlebag can accept deposits (not treated as "not in the dump").
    p_unread_json = tmp_path / "plan_unread.json"
    assert adv.run(["plan", "--state", str(unread_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--layout", str(lay.SEED_LAYOUT),
                    "--no-market", "--no-shops", "--no-positions", "--json", str(p_unread_json)]) == 0
    p_unread_out = capsys.readouterr().out
    assert "saddlebag was not read in this dump; open it once in game" in p_unread_out
    assert json.loads(p_unread_json.read_text(encoding="utf-8"))["plan"]["saddlebagRead"] is False

    p_empty_json = tmp_path / "plan_empty.json"
    assert adv.run(["plan", "--state", str(empty_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--layout", str(lay.SEED_LAYOUT),
                    "--no-market", "--no-shops", "--no-positions", "--json", str(p_empty_json)]) == 0
    p_empty_out = capsys.readouterr().out
    assert "saddlebag was not read" not in p_empty_out
    assert json.loads(p_empty_json.read_text(encoding="utf-8"))["plan"]["saddlebagRead"] is True

    # build_plan: read-and-empty saddlebag has room to deposit; unread does not.
    monkeypatch.setattr(adv, "BAG_CAPACITY", 4)
    dep_inv = _layout_inv(data)
    crafts, _ = adv.craft_plan(dep_inv, data)
    saddle_layout = _write_layout(tmp_path / "saddle_layout.json",
                                  {"crafting materials": ["Saddlebag"], "gear": ["Saddlebag"], "bag": ["Bag"]},
                                  {"*Dark Matter": "bag"})
    plan_unread_dep = adv.build_plan(dep_inv, data, [], crafts, layout=saddle_layout)
    assert "Saddlebag" not in plan_unread_dep["deposit"]
    assert any("saddlebag is not in the dump" in k for k in plan_unread_dep["ask"])
    dep_inv.saddlebag_loaded = True
    plan_empty_dep = adv.build_plan(dep_inv, data, [], crafts, layout=saddle_layout)
    assert "Saddlebag" in plan_empty_dep["deposit"]
    assert plan_empty_dep["ask"] == {}

    # 4. verdicts CLI
    v_unread = tmp_path / "v_unread.json"
    assert adv.run(["verdicts", "--state", str(unread_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--no-market", "--no-shops", "--no-positions", "--out", str(v_unread)]) == 0
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in capsys.readouterr().out
    v_empty = tmp_path / "v_empty.json"
    assert adv.run(["verdicts", "--state", str(empty_path), "--cache-dir", str(cache_dir),
                    "--keep-file", no_keep, "--no-market", "--no-shops", "--no-positions", "--out", str(v_empty)]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out

    # 5. Default table command: warns unfiltered and for --container SaddleBag, silent for read-empty and --container Inventory.
    d_unread_json = tmp_path / "default_unread.json"
    assert adv.run(["--state", str(unread_path), "--cache-dir", str(cache_dir), "--no-market",
                    "--json", str(d_unread_json)]) == 0
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in capsys.readouterr().out
    assert json.loads(d_unread_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is False

    assert adv.run(["--state", str(unread_path), "--cache-dir", str(cache_dir), "--no-market",
                    "--container", "Inventory"]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out

    assert adv.run(["--state", str(unread_path), "--cache-dir", str(cache_dir), "--no-market",
                    "--container", "SaddleBag"]) == 1
    assert "saddlebag was not read in this dump; open it once in game" in capsys.readouterr().err

    d_empty_json = tmp_path / "default_empty.json"
    assert adv.run(["--state", str(empty_path), "--cache-dir", str(cache_dir), "--no-market",
                    "--json", str(d_empty_json)]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out
    assert json.loads(d_empty_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is True


# --------------------------------------------------------------------------
# TOF-30: one CLI for players and for agents
# --------------------------------------------------------------------------

def test_printed_commands_run_the_script_the_player_started(monkeypatch):
    """TOF-30: a printed command pastes back into the shell it was read in."""
    if os.name == "nt":
        printed = {"advisor\\advisor.py": "python advisor\\advisor.py cleanup",
                   "C:\\My Tools\\advisor.py": 'python "C:\\My Tools\\advisor.py" cleanup'}
    else:
        # The ./ matters: a plain advisor/advisor.py is also what command() falls back to, so a
        # lost path would go unseen.
        printed = {"./advisor/advisor.py": "python3 ./advisor/advisor.py cleanup",
                   "/My Tools/advisor.py": 'python3 "/My Tools/advisor.py" cleanup'}
    for typed, expected in printed.items():
        monkeypatch.setattr(sys, "argv", [typed, "plan"])
        assert adv.command("cleanup") == expected


@pytest.mark.parametrize("argv", [["keep", "forget", "spoiled tonic"], ["unkeep", "spoiled tonic"]])
def test_cleanup_and_bagmess_share_keep_spellings(cache_dir, net, tmp_path, capsys, argv):
    """TOF-30: cleanup takes the same keep, unkeep and list spellings as bagmess."""
    keep = tmp_path / "keep.json"
    opts = ["--keep-file", str(keep), "--cache-dir", str(cache_dir)]
    assert adv.run(["cleanup", "keep", "spoiled tonic", *opts]) == 0
    capsys.readouterr()
    assert adv.run(["cleanup", "keep", "--list", *opts]) == 0
    assert capsys.readouterr().out.strip() == "keep: Spoiled Tonic"
    assert adv.run(["cleanup", *argv, *opts]) == 0
    assert adv.load_keep(keep) == set()


def test_unreadable_input_and_unknown_commands_exit_2_with_one_line(cache_dir, net, tmp_path, capsys):
    """TOF-30: exit 2 means the command could not run, without a traceback."""
    broken = tmp_path / "state.json"
    broken.write_text("{ half a file", encoding="utf-8")
    assert adv.run(["cleanup", "--state", str(broken), "--cache-dir", str(cache_dir)]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert adv.run(["cleenup"]) == 2
    assert "unknown command 'cleenup'" in capsys.readouterr().err


def test_verdicts_writes_the_copies_it_is_asked_for(cache_dir, net, tmp_path):
    """TOF-30: verdicts no longer accepts --json and --csv and then ignores them."""
    out, copy, table = tmp_path / "verdicts.json", tmp_path / "new" / "copy.json", tmp_path / "rows.csv"
    assert adv.run(["verdicts", "--state", str(FIXTURE), "--cache-dir", str(cache_dir), "--no-market",
                    "--verdicts", str(out), "--json", str(copy), "--csv", str(table), "--no-table"]) == 0
    assert json.loads(copy.read_text(encoding="utf-8")) == json.loads(out.read_text(encoding="utf-8"))
    with open(table, encoding="utf-8", newline="") as f:
        assert "Obsidian" in {r["name"] for r in csv.DictReader(f)}


def test_a_seven_digit_price_is_not_cut_off():
    """TOF-30: '1,399,985 world' was printed as '1,399,985 w~'."""
    row = {"name": "Obsidian", "quantity": 1, "marketMin": 1399985, "marketScope": "world", "group": adv.BAGS_GROUP,
           "locations": [], "action": "LIST", "verdict": "SAFE"}
    assert "1,399,985 world" in adv.format_cleanup_group([row])
    assert "1,399,985 world" in adv.format_table([row])


def test_player_files_move_to_appdata_without_losing_old_answers(tmp_path, monkeypatch):
    """TOF-30: %APPDATA%\\ffxiv-advisor on Windows, ~/.config where a file is already there."""
    home, appdata = tmp_path / "home", tmp_path / "appdata"
    monkeypatch.setattr(lay.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("APPDATA", str(appdata))
    old = home / ".config" / "ffxiv-advisor" / "keep.json"
    new = appdata / "ffxiv-advisor" / "keep.json"
    assert lay.user_file("keep.json") == (new if os.name == "nt" else old)
    old.parent.mkdir(parents=True)
    old.write_text('{"keep": [5540]}', encoding="utf-8")
    assert lay.user_file("keep.json") == old
    new.parent.mkdir(parents=True)
    new.write_text('{"keep": []}', encoding="utf-8")
    assert lay.user_file("keep.json") == (new if os.name == "nt" else old)


# --------------------------------------------------------------------------
# TOF-31 part 1 (pack-advisor): single version, button-safe downloads/cache, packed CLI
# --------------------------------------------------------------------------

def test_single_version_matches_csproj_cli_meta_and_verdicts(cache_dir, net, tmp_path, capsys):
    """TOF-31: one version number for plugin and advisor, shown by --version, meta.version, and verdicts.json."""
    import re
    csproj = Path(__file__).resolve().parent.parent / "plugin" / "InventoryAdvisor" / "InventoryAdvisor.csproj"
    m = re.search(r"<Version>\s*([^<\s]+)\s*</Version>", csproj.read_text(encoding="utf-8-sig"))
    assert m is not None
    expected = m.group(1).strip()

    assert adv.VERSION == expected
    assert adv.result_meta("cleanup")["version"] == expected

    with pytest.raises(SystemExit) as exc:
        adv.run(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == expected

    out = tmp_path / "verdicts.json"
    assert adv.run(["verdicts", "--state", str(FIXTURE), "--cache-dir", str(cache_dir),
                    "--no-market", "--no-positions", "--no-table", "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["advisorVersion"] == expected
    assert payload["snapshotWrittenAt"] == json.loads(FIXTURE.read_text(encoding="utf-8"))["writtenAt"]


def test_load_version_prefers_packed_manifest(tmp_path, monkeypatch):
    """TOF-31: inside an extracted latest.zip, advisor reads AssemblyVersion from InventoryAdvisor.json."""
    fake_advisor = tmp_path / "advisor" / "advisor.py"
    fake_advisor.parent.mkdir(parents=True)
    fake_advisor.write_text("", encoding="utf-8")
    (tmp_path / "InventoryAdvisor.json").write_text(json.dumps({"AssemblyVersion": "9.8.7.6"}), encoding="utf-8")
    monkeypatch.setattr(adv, "__file__", str(fake_advisor))
    assert adv._load_version() == "9.8.7.6"

    # Without manifest or csproj, falls back to "unknown" (no second hardcoded version copy).
    (tmp_path / "InventoryAdvisor.json").unlink()
    assert adv._load_version() == "unknown"


def test_command_prefix_uses_packed_executable_when_pth_present(tmp_path, monkeypatch):
    """TOF-31: commands printed under the packed runtime run without an installed Python, including in PowerShell."""
    py_dir = tmp_path / "First Last" / "python"
    py_dir.mkdir(parents=True)
    fake_exe = py_dir / "python.exe"
    fake_exe.write_text("", encoding="utf-8")
    (py_dir / "python313._pth").write_text("python313.zip\n.\n..\\advisor\n..\n", encoding="utf-8")
    fake_script = tmp_path / "First Last" / "advisor" / "advisor.py"

    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setattr(sys, "argv", [str(fake_script), "badcmd"])

    # PowerShell (neither PROMPT nor MSYSTEM set): needs '& ' before a quoted path with spaces.
    monkeypatch.delenv("PROMPT", raising=False)
    monkeypatch.delenv("MSYSTEM", raising=False)
    expected_ps = f'& "{fake_exe}" "{fake_script}" --help' if os.name == "nt" else f'"{fake_exe}" "{fake_script}" --help'
    assert adv.command("--help") == expected_ps

    # cmd.exe (PROMPT set): no '& ' prefix.
    monkeypatch.setenv("PROMPT", "$P$G")
    assert adv.command("--help") == f'"{fake_exe}" "{fake_script}" --help'

    # Git Bash (MSYSTEM set): no '& ' prefix.
    monkeypatch.delenv("PROMPT", raising=False)
    monkeypatch.setenv("MSYSTEM", "MINGW64")
    assert adv.command("--help") == f'"{fake_exe}" "{fake_script}" --help'


def test_sheet_downloaders_write_atomically_and_preserve_existing_on_error(tmp_path, monkeypatch):
    """TOF-31: a write failing partway leaves pre-existing CSVs intact and leaves no .tmp files for all four downloaders."""
    from advisor import bagmess as bm, shops as sh, ventures as vn

    cases = [
        ("base", "Item", lambda d: adv.ensure_sheets(d, refresh=True)),
        ("gear", "Cabinet", lambda d: bm.ensure_gear_sheets(d, refresh=True, base_ready=True)),
        ("shop", "GilShop", lambda d: sh.ensure_shop_sheets(d, refresh=True)),
        ("venture", "RetainerTask", lambda d: vn.ensure_venture_sheets(d, refresh=True)),
    ]
    orig_fdopen = os.fdopen

    for label, sheet_name, runner in cases:
        case_dir = tmp_path / label
        csv_dir = case_dir / "csv"
        csv_dir.mkdir(parents=True)
        good_content = f"key,0\n#,Name\nint32,str\n1,{sheet_name}-good\n"
        target = csv_dir / f"{sheet_name}.csv"
        target.write_text(good_content, encoding="utf-8")

        # Fail only when writing the case's own target sheet so prerequisite sheets save normally.
        monkeypatch.setattr(adv, "fetch_sheet_text", lambda name: f"key,0\n#,Name\nint32,str\n1,{name}-new\n")
        failed_marker = f"{sheet_name}-new"
        triggered: list[str] = []

        class PartialFailWriter:
            def __init__(self, real_f):
                self._f = real_f

            def write(self, data: str) -> int:
                if failed_marker in data:
                    triggered.append(sheet_name)
                    self._f.write(data[:10])
                    raise OSError("disk full mid-write")
                return self._f.write(data)

            def flush(self) -> None:
                self._f.flush()

            def fileno(self) -> int:
                return self._f.fileno()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self._f.close()
                return False

        def failing_fdopen(fd, mode="r", *a, **kw):
            real_f = orig_fdopen(fd, mode, *a, **kw)
            if "w" in mode:
                return PartialFailWriter(real_f)
            return real_f

        monkeypatch.setattr(adv.os, "fdopen", failing_fdopen)
        with pytest.raises(OSError, match="disk full mid-write"):
            runner(case_dir)
        monkeypatch.setattr(adv.os, "fdopen", orig_fdopen)

        assert triggered == [sheet_name]
        assert target.read_text(encoding="utf-8") == good_content
        assert not list(csv_dir.glob("*.tmp"))


def test_write_json_cache_uses_unique_temp_names(tmp_path, monkeypatch):
    """TOF-31: concurrent _write_json_cache calls use unique temp files and never collide."""
    from concurrent.futures import ThreadPoolExecutor

    target = tmp_path / "market_aether.json"
    seen_tmps: list[str] = []
    orig_replace = adv._replace_atomic

    def spy_replace(src: Path, dst: Path) -> None:
        seen_tmps.append(src.name)
        orig_replace(src, dst)

    monkeypatch.setattr(adv, "_replace_atomic", spy_replace)

    def writer(i: int) -> None:
        for j in range(10):
            adv._write_json_cache(target, {"worker": i, "iter": j})

    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(writer, i) for i in range(4)]
        for f in futs:
            f.result()

    assert len(seen_tmps) == 40
    assert len(set(seen_tmps)) == 40
    data = json.loads(target.read_text(encoding="utf-8"))
    assert "worker" in data and "iter" in data
    assert not list(tmp_path.glob("*.tmp"))


def test_http_get_sends_gzip_decompresses_and_handles_corrupt_and_incomplete_reads(monkeypatch, tmp_path, capsys):
    """TOF-31: http_get requests gzip, decompresses valid gzip, rejects corrupt gzip, and turns IncompleteRead into exit 2."""
    import gzip as _gzip
    import http.client

    seen_headers: dict[str, str] = {}

    class FakeResp:
        def __init__(self, body: bytes | Exception, headers: dict[str, str], status: int = 200):
            self._body = body
            self.headers = headers
            self.status = status

        def read(self) -> bytes:
            if isinstance(self._body, Exception):
                raise self._body
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    raw = b"key,0\n#,Name\nint32,str\n1,Copper Ore\n"
    compressed = _gzip.compress(raw)

    def fake_urlopen(req, timeout=60):
        seen_headers.update({k.lower(): v for k, v in req.header_items()})
        return FakeResp(compressed, {"Content-Encoding": "gzip"})

    monkeypatch.setattr(adv.urllib.request, "urlopen", fake_urlopen)
    status, body, _ = adv.http_get("https://example.invalid/Item.csv")
    assert status == 200
    assert seen_headers.get("accept-encoding") == "gzip"
    assert body == raw

    # Truncated gzip stream must raise RuntimeError rather than silently returning partial bytes.
    monkeypatch.setattr(
        adv.urllib.request,
        "urlopen",
        lambda req, timeout=60: FakeResp(compressed[:10], {"Content-Encoding": "gzip"}),
    )
    with pytest.raises(RuntimeError, match="corrupt gzip"):
        adv.http_get("https://example.invalid/Item.csv")

    # Connection cut mid-download raises IncompleteRead -> RuntimeError -> exit 2 without traceback.
    monkeypatch.setattr(
        adv.urllib.request,
        "urlopen",
        lambda req, timeout=60: FakeResp(http.client.IncompleteRead(b"partial", 100), {}),
    )
    with pytest.raises(RuntimeError, match="incomplete response"):
        adv.http_get("https://example.invalid/Item.csv")

    empty_cache = tmp_path / "empty_cache"
    rc = adv.run(["cleanup", "--state", str(FIXTURE), "--cache-dir", str(empty_cache), "--no-market", "--no-positions"])
    assert rc == 2
    assert any(line.startswith("error: incomplete response") for line in capsys.readouterr().err.splitlines())


def test_game_version_change_refreshes_sheets_patch_day_rechecks_and_short_circuits_offline(tmp_path, monkeypatch, capsys):
    """TOF-31: missing version record refreshes, patch-day identical sheets recheck later, and offline stops after 1 failure."""
    from advisor import bagmess as bm, ventures as vn

    adv._SHEET_REFRESH_FAILED.clear()
    fetched: list[str] = []
    version_tag = "v1"

    def fake_fetch(name: str) -> str:
        fetched.append(name)
        return f"key,0\n#,Name\nint32,str\n1,{name}-{version_tag}\n"

    # 1. Pre-existing cached sheet with NO sheet_versions.json must refresh when gameVersion is given
    # (and keep the old copy if offline, stopping after the first failure rather than trying all 8).
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    for name in adv.SHEETS:
        (csv_dir / f"{name}.csv").write_text(f"key,0\n#,Name\nint32,str\n1,{name}-legacy\n", encoding="utf-8")

    attempts: list[str] = []

    def fail_fetch(name: str) -> str:
        attempts.append(name)
        raise RuntimeError("offline")

    monkeypatch.setattr(adv, "fetch_sheet_text", fail_fetch)
    adv.ensure_sheets(tmp_path, game_version="2026.01.01.0000.0000")
    assert len(attempts) == 1  # short-circuits after first failure instead of retrying all 8 sheets
    assert "keeping cached copies" in capsys.readouterr().err
    assert "Item-legacy" in (csv_dir / "Item.csv").read_text(encoding="utf-8")

    # Back online (new run): clears per-run failure set and refreshes legacy sheets.
    adv._SHEET_REFRESH_FAILED.clear()
    monkeypatch.setattr(adv, "fetch_sheet_text", fake_fetch)
    adv.ensure_sheets(tmp_path, game_version="2026.01.01.0000.0000")
    bm.ensure_gear_sheets(tmp_path, base_ready=True, game_version="2026.01.01.0000.0000")
    vn.ensure_venture_sheets(tmp_path, game_version="2026.01.01.0000.0000")
    assert "Item-v1" in (csv_dir / "Item.csv").read_text(encoding="utf-8")
    fetched.clear()

    # Same gameVersion does not re-download.
    adv.ensure_sheets(tmp_path, game_version="2026.01.01.0000.0000")
    assert fetched == []

    # 2. Patch day: gameVersion bumps to 7.2, but upstream still serves v1 content -> do not stamp 7.2 yet.
    t0 = 1_700_000_000.0
    adv.ensure_sheet_set(tmp_path, ["Item"], game_version="2026.02.01.0000.0000", now=t0)
    assert fetched == ["Item"]
    fetched.clear()

    # Within 4 hours: throttled (no repeat download).
    adv.ensure_sheet_set(tmp_path, ["Item"], game_version="2026.02.01.0000.0000", now=t0 + 60)
    assert fetched == []

    # After 4 hours, upstream updates to v2: picks up v2 and stamps 7.2!
    version_tag = "v2"
    adv.ensure_sheet_set(tmp_path, ["Item"], game_version="2026.02.01.0000.0000", now=t0 + adv.PATCH_RECHECK_INTERVAL + 1)
    assert fetched == ["Item"]
    assert "Item-v2" in (csv_dir / "Item.csv").read_text(encoding="utf-8")
    fetched.clear()

    # Once stamped 7.2, subsequent runs do not re-download.
    adv.ensure_sheet_set(tmp_path, ["Item"], game_version="2026.02.01.0000.0000", now=t0 + adv.PATCH_RECHECK_INTERVAL * 2)
    assert fetched == []




def test_kept_material_stays_in_list_with_synced_preferences(cache_dir, net, tmp_path, monkeypatch):
    """The in-game list must allow Stop keeping, even on a synced snapshot without local files."""
    state = _state_41(tmp_path, completed_extra=[9001, 91003])
    raw = json.loads(state.read_text())
    raw['keep'] = [30021]
    state.write_text(json.dumps(raw))
    local = tmp_path / 'keep.json'
    monkeypatch.setattr(adv, 'DEFAULT_KEEP', local)
    dest = tmp_path / 'verdicts.json'

    def tonic(*extra):
        assert adv.run(['verdicts', '--state', str(state), '--out', str(dest), '--cache-dir', str(cache_dir),
                        '--no-positions', '--no-market', *extra]) == 0
        return json.loads(dest.read_text())['verdicts']['30021:nq']

    row = tonic()
    assert (row['action'], row['quantity'], row['where']) == ('KEEP', 4, ['Bags'])
    assert tonic('--keep-file', str(local))['action'] == 'ASK'
    adv.save_keep(local, set())
    assert tonic()['action'] == 'ASK'
