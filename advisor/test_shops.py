"""Offline tests for advisor/shops.py (#12). Run with:  python -m pytest advisor"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import csv
import json
import types
from pathlib import Path

import pytest

from advisor import shops as sh

GIL_A, GIL_B, GIL_FEST, GIL_ORPHAN = 0x40000, 0x40001, 0x40002, 0x40003
SPECIAL_A, SPECIAL_B, SPECIAL_FATE = 0x1B0000, 0x1B0001, 0x1B0002
TALK, NEST, TOPIC, PRE, INCL = 0xB0000, 0xB0001, 0x320000, 0x360000, 0x3A0000


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def sheets(tmp_path):
    d = tmp_path / "csv"
    d.mkdir()
    npc_cols = [f"ENpcData[{n}]" for n in range(4)]
    _write(d / "ENpcBase.csv", ["#"] + npc_cols, [
        [1001, TOPIC, 0, 0, 0],     # a "which shop?" menu with two gil shops
        [1002, PRE, 0, 0, 0],       # a gate in front of a special shop
        [1003, TALK, 0, 0, 0],      # a scripted talk that opens a gil shop and, nested, a special shop
        [1004, INCL, 0, 0, 0],      # an inclusion shop (scrip exchange style)
        [1005, GIL_FEST, 0, 0, 0],  # a seasonal vendor
        [1006, 0, 0, 0, 0],         # a FATE vendor: FateShop is keyed by the NPC itself
        [1007, 0, 0, 0, 0],         # opens nothing
    ])
    _write(d / "ENpcResident.csv", ["#", "Singular"], [[1001, "Material Supplier"], [1002, "Gatekeeper"],
                                                      [1003, "Talker"], [1004, "Scrip Exchange"],
                                                      [1005, "Festival Vendor"], [1006, "fate vendor"], [1007, "Idler"]])
    _write(d / "TopicSelect.csv", ["#", "Name"] + [f"Shop[{n}]" for n in range(3)], [[TOPIC, "", GIL_A, GIL_B, 0]])
    _write(d / "PreHandler.csv", ["#", "Image", "Target"], [[PRE, 0, SPECIAL_A]])
    _write(d / "CustomTalk.csv", ["#", "Script[0].ScriptInstruction", "Script[0].ScriptArg", "SpecialLinks"],
           [[TALK, "SHOP", GIL_B, 5], [NEST, "", 0, 0]])
    _write(d / "CustomTalkNestHandlers.csv", ["#", "NestHandler"], [["5.0", SPECIAL_B]])
    _write(d / "InclusionShop.csv", ["#", "ShopName", "Category[0]"], [[INCL, "", 1]])
    _write(d / "InclusionShopCategory.csv", ["#", "Name", "InclusionShopSeries"], [[1, "Tank", 7]])
    _write(d / "InclusionShopSeries.csv", ["#", "SpecialShop"], [["7.0", SPECIAL_B]])
    _write(d / "FateShop.csv", ["#", "SpecialShop[0]", "SpecialShop[1]"], [[1006, SPECIAL_FATE, 0]])
    _write(d / "GilShop.csv", ["#", "Name", "Icon", "Quest", "AcceptTalk", "FailTalk", "FestivalId"],
           [[GIL_A, "", 0, 0, 0, 0, 0], [GIL_B, "", 0, 0, 0, 0, 0], [GIL_FEST, "", 0, 0, 0, 0, 3],
            [GIL_ORPHAN, "", 0, 0, 0, 0, 0]])
    _write(d / "GilShopItem.csv", ["#", "Item", "QuestRequired[0]", "QuestRequired[1]", "AchievementRequired",
                                   "StateRequired"], [
        [f"{GIL_A}.0", 500, 0, 0, 0, 100],     # StateRequired holds patch numbers: not a lock
        [f"{GIL_A}.1", 501, 65000, 0, 0, 100],  # behind a quest
        [f"{GIL_B}.0", 500, 0, 0, 0, 110],
        [f"{GIL_FEST}.0", 502, 0, 0, 0, 100],
        [f"{GIL_ORPHAN}.0", 503, 0, 0, 0, 100],  # no NPC opens this shop
    ])
    special = ["#", "Name", "UseCurrencyType"] + [f"Item[0].{c}" for c in (
        "ReceiveCount[0]", "ReceiveCount[1]", "CurrencyCost[0]", "CurrencyCost[1]", "CurrencyCost[2]",
        "Item[0]", "Item[1]", "ItemCost[0]", "ItemCost[1]", "ItemCost[2]", "Quest", "AchievementUnlock")]
    _write(d / "SpecialShop.csv", special, [
        [SPECIAL_A, "", 16, 1, 0, 10, 0, 0, 600, 0, 700, 0, 0, 0, 0],   # 10 Totems -> 1 Weapon
        [SPECIAL_B, "", 2, 1, 0, 375, 0, 0, 601, 0, 2, 0, 0, 0, 0],     # 375 of currency 2 (a tomestone index)
        [SPECIAL_FATE, "", 16, 1, 0, 5, 0, 0, 602, 0, 703, 0, 0, 0, 0],
    ])
    _write(d / "Level.csv", ["#", "X", "Y", "Z", "Yaw", "Radius", "Object", "EventId", "Map", "Territory", "Type"],
           [[1, 0, 0, 0, 0, 1, 1001, 0, 3, 0, 8], [2, 0, 0, 0, 0, 1, 1001, 0, 4, 0, 8]])
    _write(d / "Map.csv", ["#", "Id", "PlaceName"], [[3, "", 30], [4, "", 40]])
    _write(d / "PlaceName.csv", ["#", "Name"], [[30, "Old Gridania"], [40, "Elsewhere"]])
    return d


PRICES = {500: 3, 501: 40, 502: 99, 503: 7}


def test_every_route_from_an_npc_to_a_shop_is_followed(sheets):
    linked = sh.npc_shops(sheets)
    assert linked[1001] == {GIL_A, GIL_B}
    assert linked[1002] == {SPECIAL_A}
    assert linked[1003] == {GIL_B, SPECIAL_B}
    assert linked[1004] == {SPECIAL_B}
    assert linked[1006] == {SPECIAL_FATE}
    assert 1007 not in linked


def test_rebuyable_needs_an_npc_and_no_lock(sheets):
    index = sh.load_shops(sheets, PRICES)
    sellers = index.rebuyable(500)
    assert [(s.npc, s.place, s.price) for s in sellers] == [("Material Supplier", "Old Gridania", 3), ("Talker", "", 3)]
    assert index.rebuyable(501) == [] and index.gil[501][0].locked          # quest-locked
    assert index.rebuyable(502) == [] and index.gil[502][0].locked          # seasonal vendor
    assert 503 not in index.gil                                             # a shop nobody opens


def test_exchanges_are_indexed_both_ways(sheets):
    index = sh.load_shops(sheets, PRICES)
    totem = index.by_cost[700]
    assert [(e.npcs, e.rewards, e.costs) for e in totem] == [(["Gatekeeper"], [(600, 1)], [(700, 10)])]
    assert [e.npcs for e in index.by_reward[602]] == [["Fate Vendor"]]      # lower-case resident names are titled
    # a currency index (2) is not an item, so it is not indexed as one; the reward still is
    assert 2 not in index.by_cost and index.by_reward[601][0].costs == [(2, 375)]


def test_describe_reads_like_a_reason(sheets):
    index = sh.load_shops(sheets, PRICES)
    names = {500: "Bloodworm", 600: "Blade", 700: "Fiend Totem", 502: "Sparkler"}
    assert sh.describe(500, index, names) == ["sold for 3 gil by Material Supplier (Old Gridania), Talker"]
    assert sh.describe(700, index, names)[-1] == "trades for 1 item(s) at Gatekeeper: Blade"
    assert sh.describe(502, index, names) == [
        "also sold by 1 vendor(s) behind a quest, an achievement or a seasonal event"]


def test_cli_shops_writes_json_and_can_stay_quiet(sheets, tmp_path, monkeypatch, capsys):
    """TOF-30: shops takes --json and --no-table like the other commands."""
    _write(sheets / "Item.csv", ["#", "Name", "ItemUICategory", "PriceMid"], [[500, "Bloodworm", 33, 3]])
    monkeypatch.setattr(sh, "ensure_shop_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(sh.adv, "load_static", lambda d: types.SimpleNamespace(
        items={500: types.SimpleNamespace(name="Bloodworm", price_mid=3)}))
    out = tmp_path / "shops.json"
    assert sh.run_shops(["bloodworm", "nothing", "--json", str(out), "--no-table"]) == 1   # one item did not match
    assert capsys.readouterr().out == ""
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["meta"]["mode"] == "shops"
    assert [(i["query"], i["itemId"], i["matches"]) for i in doc["items"]] == [("bloodworm", 500, 1), ("nothing", None, 0)]
