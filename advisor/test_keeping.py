"""One decision per held item: what bagmess or a keep rule keeps is never offered for sale by cleanup,
plan, market, coffers or verdicts.json. One test per recorded correction, on made-up data.
Run with:  python -m pytest advisor
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import csv
import json
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import bagmess as bm
from advisor import coffers as cf
from advisor import test_advisor as ta

GEAR_COLUMNS = ["LevelEquip", "ClassJobCategory", "Desynth", "ClassJobRepair", "IsGlamorous"] \
    + [f"BaseParam[{i}]" for i in range(6)]
HEAD = 3   # EquipSlotCategory row
CHART, COFFER, SOIL, TABLE, PIECE, SEEDS, CARD, OLD_HELM, NEW_HELM = (
    40001, 40002, 40003, 40004, 40005, 40006, 40007, 100, 101)
COPPER_ORE, MATERIA, OBSIDIAN, ROCK_SALT, TONIC = 5106, 5667, 5540, 5541, 30021
# id, name, ItemUICategory, untradable, ItemAction
EXTRA = [
    (CHART, "Test Dragonskin Chart", 61, False, 0),
    (COFFER, "Test Figment Coffer", 61, False, 0),
    (SOIL, "Grade 2 Test Topsoil", 82, False, 0),
    (TABLE, "Oak Test Table", 77, False, 0),
    (PIECE, "Test Silver Piece", 61, False, 0),
    (SEEDS, "Test Seeds", 82, False, 0),
    (CARD, "Test Cloud Card", 86, True, 912),
]
EXTRA_CATEGORIES = {61: "Miscellany", 77: "Table", 82: "Gardening", 86: "Triple Triad Card"}
RETAINERS = {"1001": "Kitaret", "1002": "Ironkeeper"}


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _sheets(csv_dir: Path) -> None:
    """test_advisor's recipe sheets, plus the items of the corrections, two helms and a card."""
    ta.write_mini_sheets(csv_dir)
    rows = adv.read_sheet(csv_dir / "Item.csv")
    header = list(rows[0]) + GEAR_COLUMNS + ["ItemAction"]
    for iid, name, cat, untradable, action in EXTRA:
        rows.append(dict(rows[0], **{"#": iid, "Name": name, "ItemUICategory": cat, "PriceLow": 0, "PriceMid": 0,
                                     "IsUntradable": untradable, "EquipSlotCategory": 0, "ItemAction": action}))
    for iid, name, level in ((OLD_HELM, "Old Test Helm", 40), (NEW_HELM, "New Test Helm", 50)):
        rows.append(dict(rows[0], **{"#": iid, "Name": name, "ItemUICategory": 34, "PriceLow": 10, "LevelItem": level,
                                     "IsUntradable": False, "EquipSlotCategory": HEAD, "LevelEquip": level,
                                     "ClassJobCategory": 59, "IsGlamorous": True, "BaseParam[0]": 1}))
    _write(csv_dir / "Item.csv", header, [[r.get(h, 0) for h in header] for r in rows])
    cats = adv.read_sheet(csv_dir / "ItemUICategory.csv")
    _write(csv_dir / "ItemUICategory.csv", list(cats[0]),
           [list(r.values()) for r in cats] + [[k, v, 0, 1, 7] for k, v in EXTRA_CATEGORIES.items()])
    _write(csv_dir / "EquipSlotCategory.csv",
           ["#", "MainHand", "OffHand", "Head", "Body", "Gloves", "Waist", "Legs", "Feet", "Ears", "Neck", "Wrists",
            "FingerL", "FingerR", "SoulCrystal"],
           [[0] + [0] * 14, [HEAD, 0, 0, 1] + [0] * 11])
    _write(csv_dir / "ClassJobCategory.csv", ["#", "Name", "PLD"], [[0, "", False], [59, "PLD", True]])
    _write(csv_dir / "ClassJob.csv", ["#", "Abbreviation", "PrimaryStat"], [[19, "PLD", 1]])
    _write(csv_dir / "Cabinet.csv", ["#", "Item"], [])
    _write(csv_dir / "GCSupplyDutyReward.csv", ["#", "SealsExpertDelivery"], [])
    _write(csv_dir / "MirageStoreSetItem.csv", ["#"], [])
    _write(csv_dir / "ItemAction.csv", ["#", "Action", "Data[0]"], [[912, 3357, 140]])
    _write(csv_dir / "TripleTriadCardResident.csv", ["#", "SaleValue"], [[140, 1500]])


def _stack(item_id: int, quantity: int, slot: int, container: str = "Inventory1") -> dict:
    return {"container": container, "slot": slot, "itemId": item_id, "quantity": quantity, "hq": False}


def _state(tmp_path: Path, bags=(), ironkeeper=(), **extra) -> Path:
    state = {
        "writtenAt": "2026-12-20T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Gilgamesh"},
        "jobLevels": {"PLD": 50},
        "completedRecipes": [r[0] for r in ta.RECIPES],
        "gearsets": [],
        "inventory": [_stack(i, q, n) for n, (i, q) in enumerate(bags)],
        "retainers": {
            "1001": {"name": RETAINERS["1001"], "items": []},
            "1002": {"name": RETAINERS["1002"],
                     "items": [_stack(i, q, n, "RetainerPage1") for n, (i, q) in enumerate(ironkeeper)]},
        },
        "saddlebagLoaded": True,
        **extra,
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


@pytest.fixture
def cache(tmp_path):
    d = tmp_path / "cache"
    _sheets(d / "csv")
    return d


@pytest.fixture
def prices(monkeypatch):
    """Universalis' aggregated answer: one cheapest listing per item. Its live boards do not answer."""
    asked: dict[int, int] = {}
    monkeypatch.setattr(adv, "fetch_marketable", lambda: [r[0] for r in ta.ITEMS] + [e[0] for e in EXTRA])
    monkeypatch.setattr(adv, "fetch_aggregated", lambda scope, ids: {"results": [
        {"itemId": i, "nq": {"minListing": {"world": {"price": asked[i]}}}} for i in ids if i in asked]})

    def no_live_boards(url: str, timeout: int = 60):
        raise OSError(f"offline: {url}")

    monkeypatch.setattr(adv, "http_get", no_live_boards)
    return asked


def _keep_file(tmp_path: Path, **rules) -> Path:
    path = tmp_path / "keep.json"
    path.write_text(json.dumps({"keep": [], **rules}), encoding="utf-8")
    return path


# 2026-12-26: the Figmental Weapon Coffer and Timeworn Dragonskin Map (items), topsoil and furnishings
# (kinds), and 3 stacks of 99 Allagan Silver Pieces (an amount) were all offered for sale.
RECORDED = {"keep": [CHART, COFFER], "kinds": ["furnishings", "topsoil"],
            "amounts": {str(PIECE): {"stacks": 3, "of": 99}}}
KEPT_HAUL = [(CHART, 1), (COFFER, 1), (SOIL, 4), (TABLE, 1), (PIECE, 99), (PIECE, 99), (PIECE, 99)]


def _run(command: list[str], state: Path, cache: Path, keep: Path, tmp_path: Path, *extra: str) -> dict:
    out = tmp_path / "out.json"
    flag = "--out" if command == ["verdicts"] else "--json"
    rc = adv.run([*command, "--state", str(state), "--cache-dir", str(cache), "--keep-file", str(keep),
                  flag, str(out), "--no-table", *extra])
    assert rc == 0
    return json.loads(out.read_text(encoding="utf-8"))


def test_market_offers_nothing_kept_and_ranks_seeds_materials_materia_then_gear(cache, tmp_path):
    """2026-12-26: 57 gear pieces bagmess keeps and 8 items on the keep list were market candidates.
    Order: seeds, materials, materia, gear last (2026-12-24)."""
    state = _state(tmp_path, bags=[(OLD_HELM, 1), (NEW_HELM, 1), (MATERIA, 2), (COPPER_ORE, 20), (SEEDS, 1)],
                   ironkeeper=KEPT_HAUL + [(PIECE, 99), (PIECE, 50)])
    looks = tmp_path / "glamour.json"   # its look answered, so the old helm is nothing to ask about
    looks.write_text('{"yes": [], "no": [100]}', encoding="utf-8")
    res = _run(["market"], state, cache, _keep_file(tmp_path, **RECORDED), tmp_path, "--no-market",
               "--answers", str(looks))
    offered = [(c["item"], c["quantity"]) for c in res["candidates"]]
    assert offered == [("Test Seeds", 1), ("Copper Ore", 20), ("Heavens' Eye Materia IV", 2),
                       ("Test Silver Piece", 99), ("Test Silver Piece", 50), ("Old Test Helm", 1)]


def test_market_offers_no_gear_when_a_keep_check_could_not_run(cache, tmp_path):
    """The hover says ASK then, so no other command may say sell."""
    state = _state(tmp_path, bags=[(OLD_HELM, 1), (NEW_HELM, 1)], errors=["gearsets"])
    res = _run(["market"], state, cache, _keep_file(tmp_path), tmp_path, "--no-market")
    assert res["candidates"] == []


def test_verdicts_show_what_a_rule_keeps(cache, tmp_path):
    state = _state(tmp_path, ironkeeper=KEPT_HAUL + [(PIECE, 99), (PIECE, 50)])
    lines = _run(["verdicts"], state, cache, _keep_file(tmp_path, **RECORDED), tmp_path, "--no-market",
                 "--no-shops", "--no-positions")["verdicts"]
    said = {int(k.split(":")[0]): (v["action"], v["summary"]) for k, v in lines.items()}
    assert said == {
        CHART: ("KEEP", "Keep: You chose to keep this item."),
        COFFER: ("KEEP", "Keep: You chose to keep this item."),
        SOIL: ("KEEP", "Keep: Kept by your rule: topsoil."),
        TABLE: ("KEEP", "Keep: Kept by your rule: furnishings."),
        PIECE: ("KEEP", "Keep: 297 of them. Kept by your rule: 3 stacks of 99. The other 149 are not kept."),
    }
    assert lines[f"{PIECE}:nq"]["quantity"] == 446


def test_cleanup_and_plan_sell_only_what_is_over_the_amount(cache, tmp_path):
    state = _state(tmp_path, bags=[(TONIC, 3), (TONIC, 1)])
    keep = _keep_file(tmp_path, amounts={str(TONIC): {"stacks": 1, "of": 3}})
    cleanup = _run(["cleanup"], state, cache, keep, tmp_path, "--no-market", "--no-shops", "--no-positions")
    assert [(r["name"], r["action"], r["quantity"]) for g in cleanup["groups"] for r in g["items"]] == [
        ("Spoiled Tonic", "DISCARD", 1)]
    assert [(r["name"], r["quantity"]) for r in cleanup["kept"]] == [("Spoiled Tonic", 3)]
    plan = _run(["plan"], state, cache, keep, tmp_path, "--no-market", "--no-shops", "--no-positions")["plan"]
    assert plan["sell"] == ["DISCARD Spoiled Tonic x1"]
    line = _run(["verdicts"], state, cache, keep, tmp_path, "--no-market", "--no-shops",
                "--no-positions")["verdicts"][f"{TONIC}:nq"]
    assert line["action"] == "KEEP"
    assert line["summary"].startswith("Keep: 3 of them. Kept by your rule: 1 stacks of 3. The other 1: Discard: ")


def test_a_cheap_stack_over_99_is_not_listed(cache, tmp_path, prices):
    """2026-11-02: a listing holds 99, so part of a big cheap stack does not get a market slot."""
    prices.update({ROCK_SALT: 4, OBSIDIAN: 150, COPPER_ORE: 55})
    state = _state(tmp_path, bags=[(COPPER_ORE, 20)], ironkeeper=[(ROCK_SALT, 529), (OBSIDIAN, 529), (COPPER_ORE, 150)])
    lines = _run(["verdicts"], state, cache, _keep_file(tmp_path), tmp_path, "--no-shops",
                 "--no-positions")["verdicts"]
    assert lines[f"{ROCK_SALT}:nq"]["action"] == "KEEP"
    assert "too cheap to spend a market slot" in lines[f"{ROCK_SALT}:nq"]["summary"]
    assert lines[f"{OBSIDIAN}:nq"]["action"] == "LIST"    # worth listing 99 at a time
    assert lines[f"{COPPER_ORE}:nq"]["action"] == "LIST"  # the 20 in the bags still list whole


def test_a_learned_card_goes_to_the_triple_triad_trader(cache, tmp_path):
    """2026-12-26: a spare card worth 1,500 MGP was advised as DISCARD."""
    state = _state(tmp_path, bags=[(CARD, 1)], unlockItems={str(CARD): True})
    keep = _keep_file(tmp_path)
    line = _run(["verdicts"], state, cache, keep, tmp_path, "--no-market", "--no-shops",
                "--no-positions")["verdicts"][f"{CARD}:nq"]
    assert line["action"] == "VENDOR"
    assert "sell to the Triple Triad Trader for 1,500 MGP" in line["summary"]
    plan = _run(["plan"], state, cache, keep, tmp_path, "--no-market", "--no-shops", "--no-positions")["plan"]
    assert plan["sell"] == [] and plan["cards"] == ["Test Cloud Card x1, 1,500 MGP each"]


def test_beastmaster_gear_stops_at_level_50():
    """Square Enix's Beastmaster job guide: it begins at level 1 with a maximum level of 50."""
    axes = {i: bm.Gear(id=i, name=f"Test Axe {level}", ilvl=level, equip_level=level, jobs=frozenset({"BST"}),
                       slot="MainHand", stats=frozenset({1})) for i, level in ((1, 40), (2, 60))}
    data = bm.GearData(gear=axes, primary_stat={"BST": 1})
    data.starting_level, data.parent = {"BST": 1}, {"BST": "BST"}
    pieces = [bm.Piece(key=n, item_id=i, hq=False, container="Inventory1", slot=n) for n, i in enumerate(axes)]
    verdicts, _ = bm.decide(pieces, data, {"PLD": 50}, [])
    said = {v.piece.item_id: v.why for v in verdicts}
    assert said[1] == "best soon: BST at 40 (not unlocked yet)"
    assert "BST" not in said[2]


def test_old_keep_files_load_and_the_keep_commands_never_drop_a_rule(cache, tmp_path, capsys):
    keep = tmp_path / "keep.json"
    keep.write_text(json.dumps({"keep": [COPPER_ORE]}), encoding="utf-8")

    def run(*words: str) -> str:
        assert adv.run([*words, "--keep-file", str(keep), "--cache-dir", str(cache)]) == 0
        return capsys.readouterr().out.strip()

    assert run("cleanup", "keep", "list") == "keep: Copper Ore"
    run("cleanup", "keep", "topsoil")
    run("cleanup", "keep", "furnishings")
    run("cleanup", "keep", "Test Silver Piece", "--stacks", "3")
    assert run("cleanup", "keep", "list") == ("keep: Copper Ore\nkinds: furnishings, topsoil\n"
                                              "amount: 3 stacks of 99 Test Silver Piece")
    # What the plugin's Keep and Stop keeping buttons run, and gear's keep in the same file.
    run("cleanup", "keep", str(PIECE))
    assert run("cleanup", "unkeep", str(PIECE)) == "Test Silver Piece: still kept by your rule for an amount"
    assert run("cleanup", "unkeep", str(SOIL)) == "Grade 2 Test Topsoil: still kept by your rule for topsoil"
    run("bagmess", "keep", "New Test Helm")
    saved = json.loads(keep.read_text(encoding="utf-8"))
    assert saved == {"keep": [NEW_HELM, COPPER_ORE], "kinds": ["furnishings", "topsoil"],
                     "amounts": {str(PIECE): {"stacks": 3, "of": 99}}}
    run("cleanup", "unkeep", "topsoil")
    run("cleanup", "unkeep", "Test Silver Piece")
    assert run("cleanup", "keep", "list") == "keep: Copper Ore, New Test Helm\nkinds: furnishings"


def test_coffers_never_says_to_sell_a_kept_coffer(tmp_path, monkeypatch, capsys):
    """2026-12-26: the kept Figmental Weapon Coffer was the dearest thing offered for sale."""
    coffer = cf.Coffer(id=901, name="Test Figment Coffer", slot="MainHand", level=1, ilvl=1)
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: tmp_path)
    monkeypatch.setattr(bm, "load_gear", lambda csv_dir: bm.GearData(gear={}))
    monkeypatch.setattr(cf, "load_coffers", lambda csv_dir, data: cf.CofferData(coffers={901: coffer}))
    state = _state(tmp_path, bags=[(901, 1)])
    out = tmp_path / "out.json"
    assert adv.run(["coffers", "--state", str(state), "--no-market", "--json", str(out),
                    "--keep-file", str(_keep_file(tmp_path, keep=[901]))]) == 0
    assert "keep it: you keep this item" in capsys.readouterr().out
    row = json.loads(out.read_text(encoding="utf-8"))["coffers"][0]
    assert row["instead"].startswith("keep it") and row["openOn"] is None and row["price"] == ""


def test_coffers_keeps_no_more_than_the_amount(tmp_path, monkeypatch):
    """TOF-58: none says sell what another says keep, so coffers keeps the units market keeps, no more."""
    coffer = cf.Coffer(id=901, name="Test Figment Coffer", slot="MainHand", level=1, ilvl=1)
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: tmp_path)
    monkeypatch.setattr(bm, "load_gear", lambda csv_dir: bm.GearData(gear={}))
    monkeypatch.setattr(cf, "load_coffers", lambda csv_dir, data: cf.CofferData(coffers={901: coffer}))
    state = _state(tmp_path, bags=[(901, 1)], ironkeeper=[(901, 2)])
    out = tmp_path / "out.json"
    keep = _keep_file(tmp_path, amounts={"901": {"stacks": 1, "of": 1}})
    assert adv.run(["coffers", "--state", str(state), "--no-market", "--json", str(out), "--no-table",
                    "--keep-file", str(keep)]) == 0
    rows = json.loads(out.read_text(encoding="utf-8"))["coffers"]
    assert [(r["where"], r["instead"].startswith("keep it")) for r in rows] == [
        ("Bags", False), ("Ironkeeper page 1", True), ("Ironkeeper page 1", False)]   # the largest stack fills the amount


def test_plan_sells_only_the_spare_part_of_one_stack(cache, tmp_path):
    """TOF-58: no command may say sell what is kept, one stack partly kept included."""
    state = _state(tmp_path, bags=[(TONIC, 4)])
    keep = _keep_file(tmp_path, amounts={str(TONIC): {"stacks": 1, "of": 3}})
    plan = _run(["plan"], state, cache, keep, tmp_path, "--no-market", "--no-shops", "--no-positions")["plan"]
    assert plan["sell"] == ["DISCARD Spoiled Tonic x1"]
    assert plan["freeForVentures"] == 139   # the stack keeps its slot
    assert "Sell from your bags at a retainer (frees 0)" in adv.format_plan(plan, "")


def test_a_stack_that_can_be_listed_whole_keeps_the_cheap_item_listed(cache, tmp_path, prices):
    """One answer: market offers the 50, so cleanup and the hover do not call the item too cheap."""
    prices.update({ROCK_SALT: 4})
    state = _state(tmp_path, ironkeeper=[(ROCK_SALT, 999), (ROCK_SALT, 50)])
    keep = _keep_file(tmp_path)
    lines = _run(["verdicts"], state, cache, keep, tmp_path, "--no-shops", "--no-positions")["verdicts"]
    assert lines[f"{ROCK_SALT}:nq"]["action"] == "LIST"
    offered = _run(["market"], state, cache, keep, tmp_path, "--no-market")["candidates"]
    assert [(c["item"], c["quantity"]) for c in offered] == [("Rock Salt", 50)]


def test_kept_stacks_are_all_shown_when_some_are_on_a_market_board(cache, tmp_path):
    potion = 4552   # a potion no recipe uses: cleanup shows only what is already on a board
    state = _state(tmp_path, bags=[(potion, 3)])
    raw = json.loads(state.read_text(encoding="utf-8"))
    for rid in RETAINERS:
        raw["retainers"][rid]["items"].append(_stack(potion, 6, 0, "RetainerMarket"))
    state.write_text(json.dumps(raw), encoding="utf-8")
    line = _run(["verdicts"], state, cache, _keep_file(tmp_path, keep=[potion]), tmp_path, "--no-market",
                "--no-shops", "--no-positions")["verdicts"][f"{potion}:nq"]
    assert (line["action"], line["quantity"]) == ("KEEP", 15)
    assert sorted(line["where"]) == ["Bags", "Ironkeeper (market board)", "Kitaret (market board)"]


def test_a_snapshot_from_another_pc_keeps_kinds_and_amounts(cache, tmp_path, monkeypatch):
    """One keep decision (TOF-59): the plugin copies kinds and amounts into state.json."""
    monkeypatch.setattr(adv, "DEFAULT_KEEP", tmp_path / "no-local-keep.json")
    state = _state(tmp_path, ironkeeper=[(SOIL, 4), (PIECE, 99)], keep=[],
                   keepKinds=["topsoil"], keepAmounts={str(PIECE): {"stacks": 1, "of": 99}})
    out = tmp_path / "out.json"
    assert adv.run(["market", "--state", str(state), "--cache-dir", str(cache), "--no-market",
                    "--json", str(out), "--no-table"]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["candidates"] == []


@pytest.mark.parametrize("rules", [{"kinds": "topsoil"}, {"amounts": [PIECE]},
                                   {"amounts": {str(PIECE): {"stacks": 0}}},
                                   {"amounts": {str(PIECE): {"stacks": True, "of": 99}}}])
def test_a_rule_that_cannot_be_read_is_named_and_never_saved_over(cache, tmp_path, capsys, rules):
    keep = _keep_file(tmp_path, **rules)
    before = keep.read_bytes()
    assert adv.run(["cleanup", "keep", str(SOIL), "--keep-file", str(keep), "--cache-dir", str(cache)]) == 2
    assert keep.read_bytes() == before
    read = adv.load_rules(keep)
    assert read.kinds == set() and read.amounts == {}
    assert "cannot read" in capsys.readouterr().err


def test_of_without_stacks_changes_nothing(cache, tmp_path):
    keep = _keep_file(tmp_path)
    before = keep.read_bytes()
    assert adv.run(["cleanup", "keep", str(PIECE), "--of", "50", "--keep-file", str(keep),
                    "--cache-dir", str(cache)]) == 2
    assert keep.read_bytes() == before
