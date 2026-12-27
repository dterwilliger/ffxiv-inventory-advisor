"""Offline tests for advisor/market.py (Refs #13)."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import market


@pytest.fixture
def no_gear_sheets(monkeypatch):
    """The mini sheets hold no gear, and market would download the gear sheets."""
    def refuse(name: str):
        raise RuntimeError(f"offline: {name}")

    monkeypatch.setattr(adv, "fetch_sheet_text", refuse)


def _write_csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    lines = [",".join(header)]
    for r in rows:
        lines.append(",".join(str(x) for x in r))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_mini_sheets(csv_dir: Path) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(csv_dir / "Item.csv",
               ["#", "Name", "ItemUICategory", "ItemSortCategory", "LevelItem", "PriceLow", "PriceMid", "IsUntradable", "EquipSlotCategory"],
               [
                   [2, "Fire Shard", 59, 0, 1, 0, 0, False, 0],
                   [300, "Mythril Sand", 48, 5, 30, 5, 50, False, 0],
                   [301, "Savage Aim Materia V", 58, 5, 160, 10, 100, False, 0],
                   [302, "Huge Stack Ore", 48, 5, 10, 2, 10, False, 0],
                   [303, "Cheap Vendor Mat", 48, 5, 10, 200, 500, False, 0],
               ])
    _write_csv(csv_dir / "CraftType.csv", ["#", "Name"], [[1, "Smithing"]])
    _write_csv(csv_dir / "RecipeLevelTable.csv", ["#", "ClassJobLevel", "Stars"], [[30, 30, 0]])
    _write_csv(csv_dir / "SecretRecipeBook.csv", ["#", "Name"], [[0, ""]])
    _write_csv(csv_dir / "ItemUICategory.csv", ["#", "Name", "OrderMajor", "OrderMinor"], [
        [48, "Stone", 1, 1],
        [58, "Materia", 1, 2],
        [59, "Crystal", 0, 0],
    ])
    _write_csv(csv_dir / "ItemSortCategory.csv", ["#", "Param"], [[0, 0], [5, 5]])
    _write_csv(csv_dir / "Recipe.csv",
               ["#", "CraftType", "RecipeLevelTable", "ItemResult", "AmountResult",
                "Ingredient[0]", "AmountIngredient[0]", "SecretRecipeBook", "Quest"],
               [[1, 1, 30, 303, 1, 300, 1, 0, 0]])
    _write_csv(csv_dir / "RecipeNotebookList.csv", ["#", "Recipe[0]"], [[0, 1]])
    for sheet, column in (("Quest", "#"), ("BuddyItem", "Item"), ("RacingChocoboItem", "Item")):
        _write_csv(csv_dir / f"{sheet}.csv", [column], [])


def test_rule_price_hq_split_own_retainer_troll_and_vendor_floor():
    board = {
        "listings": [
            {"pricePerUnit": 500, "hq": False, "retainerName": "Kitaret"},   # own retainer -> ignored
            {"pricePerUnit": 600, "hq": False, "retainerName": "OtherA"},
            {"pricePerUnit": 700, "hq": False, "retainerName": "OtherB"},
            {"pricePerUnit": 999_999_999, "hq": False, "retainerName": "Troll"},
            {"pricePerUnit": 2000, "hq": True, "retainerName": "OtherHQ1"},
            {"pricePerUnit": 2500, "hq": True, "retainerName": "OtherHQ2"},
        ],
        "recentHistory": [
            {"pricePerUnit": 650, "hq": False},
            {"pricePerUnit": 2200, "hq": True},
        ],
    }
    p_nq, reason_nq = market.compute_rule_price(board, hq=False, own_retainers={"Kitaret"}, vendor_price=5)
    assert p_nq == 699  # max(700 - 1, 600 + 1)
    assert "troll" in reason_nq

    p_hq, _ = market.compute_rule_price(board, hq=True, own_retainers={"Kitaret"}, vendor_price=5)
    assert p_hq == 2499  # HQ separated from NQ

    # Empty/1-competitor -> 50,000
    thin = {"listings": [{"pricePerUnit": 100, "hq": False, "retainerName": "Solo"}], "recentHistory": []}
    p_thin, _ = market.compute_rule_price(thin, hq=False, own_retainers={"Kitaret"}, vendor_price=5)
    assert p_thin == 50_000

    # Vendor floor: 2x vendor when rule price < vendor_price
    cheap = {
        "listings": [
            {"pricePerUnit": 50, "hq": False, "retainerName": "A"},
            {"pricePerUnit": 60, "hq": False, "retainerName": "B"},
        ],
        "recentHistory": [],
    }
    p_floor, reason_floor = market.compute_rule_price(cheap, hq=False, own_retainers=set(), vendor_price=200)
    assert p_floor == 400
    assert "2x vendor" in reason_floor


def test_analyse_market_reprice_and_99_cap(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [
            {"container": "Inventory1", "slot": 0, "itemId": 302, "quantity": 150, "hq": False},  # >99 skipped
        ],
        "retainers": {
            "1": {
                "name": "Kitaret",
                "items": [
                    {"container": "RetainerMarket", "slot": 0, "itemId": 300, "quantity": 10, "hq": False, "price": 900},
                    {"container": "RetainerPage1", "slot": 0, "itemId": 301, "quantity": 5, "hq": False},
                ],
            },
        },
        "completedRecipes": [1],
        "jobLevels": {"BSM": 50},
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    inv = adv.load_state(p)
    data = adv.load_static(tmp_path / "csv")

    boards = {
        300: {
            "listings": [
                {"pricePerUnit": 900, "quantity": 10, "hq": False, "retainerName": "Kitaret"},
                {"pricePerUnit": 400, "quantity": 5, "hq": False, "retainerName": "A"},
                {"pricePerUnit": 500, "quantity": 5, "hq": False, "retainerName": "B"},
            ],
            "recentHistory": [],
        },
        301: {
            "listings": [
                {"pricePerUnit": 1000, "quantity": 1, "hq": False, "retainerName": "A"},
                {"pricePerUnit": 1200, "quantity": 1, "hq": False, "retainerName": "B"},
            ],
            "recentHistory": [],
        },
    }
    res = market.analyse_market(inv, data, boards, marketable={300, 301, 302})
    assert res["freeSlots"]["Kitaret"] == 19
    assert len(res["reprice"]) == 1
    assert res["reprice"][0]["status"] == "OFF"
    assert res["reprice"][0]["currentPrice"] == 900
    assert res["reprice"][0]["targetPrice"] == 499
    # Huge Stack Ore (qty 150) skipped due to 99 cap; Materia V ranked on free retainer
    assert [c["item"] for c in res["candidates"]] == ["Savage Aim Materia V"]
    assert res["candidates"][0]["onFreeRetainer"] is True


@pytest.mark.usefixtures("no_gear_sheets")
def test_cli_market_offline(tmp_path: Path, capsys):
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [],
        "retainers": {"1": {"name": "Kitaret", "items": [{"container": "RetainerPage1", "slot": 0, "itemId": 300, "quantity": 10, "hq": False}]}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 10},
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    out_json = tmp_path / "market.json"
    rc = adv.run([
        "market",
        "--state", str(p),
        "--cache-dir", str(tmp_path),
        "--no-market",
        "--json", str(out_json),
    ])
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["totalFreeSlots"] == 20
    assert payload["meta"]["mode"] == "market"   # TOF-30: every --json result says what it is
    assert "Mythril Sand" in capsys.readouterr().out


@pytest.mark.usefixtures("no_gear_sheets")
def test_cli_market_leaves_out_kept_items_without_being_told_the_file(tmp_path: Path, monkeypatch, capsys):
    """TOF-30: market reads the same keep file as cleanup and bagmess by default."""
    _make_mini_sheets(tmp_path / "csv")
    keep = tmp_path / "keep.json"
    adv.save_keep(keep, {300})
    monkeypatch.setattr(adv, "DEFAULT_KEEP", keep)
    state = {"version": 1, "writtenAt": "2026-11-30T12:00:00Z", "inventory": [], "completedRecipes": [1],
             "retainers": {"1": {"name": "Kitaret", "items": [
                 {"container": "RetainerPage1", "slot": 0, "itemId": 300, "quantity": 10, "hq": False}]}}}
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    assert adv.run(["market", "--state", str(p), "--cache-dir", str(tmp_path), "--no-market"]) == 0
    assert "Mythril Sand" not in capsys.readouterr().out


def _ranking_state(tmp_path: Path) -> tuple[adv.Inventory, adv.StaticData]:
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [
            {"container": "Inventory1", "slot": 0, "itemId": 300, "quantity": 20, "hq": False},
            {"container": "Inventory1", "slot": 1, "itemId": 301, "quantity": 2, "hq": False},
            {"container": "Inventory1", "slot": 2, "itemId": 302, "quantity": 90, "hq": False},
            {"container": "Inventory1", "slot": 3, "itemId": 304, "quantity": 5, "hq": False},
        ],
        "retainers": {"1": {"name": "Kitaret", "items": []}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 10},   # below the sand's recipe, so nothing to craft
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    sheets = tmp_path / "csv" / "Item.csv"
    sheets.write_text(sheets.read_text(encoding="utf-8") + "304,Lonely Hide,48,5,10,2,10,False,0\n", encoding="utf-8")
    return adv.load_state(p), adv.load_static(tmp_path / "csv")


def test_candidates_rank_by_real_price_and_placeholder_last(tmp_path: Path):
    inv, data = _ranking_state(tmp_path)
    boards = {
        # Recent sales: median 300 (one odd sale at 9,000 does not lead).
        300: {"listings": [{"pricePerUnit": 280, "hq": False, "retainerName": "A"},
                           {"pricePerUnit": 320, "hq": False, "retainerName": "B"}],
              "recentHistory": [{"pricePerUnit": 250, "hq": False}, {"pricePerUnit": 300, "hq": False},
                                {"pricePerUnit": 9000, "hq": False}]},
        # No sales; the cheapest real listing (5,000) is the signal.
        301: {"listings": [{"pricePerUnit": 5000, "hq": False, "retainerName": "A"},
                           {"pricePerUnit": 7000, "hq": False, "retainerName": "B"}],
              "recentHistory": []},
        # Thin board: one seller at 1 gil. The rule still says 50,000, but it is worth 1.
        302: {"listings": [{"pricePerUnit": 1, "hq": False, "retainerName": "Solo"}], "recentHistory": []},
        # Empty board: only the 50,000 placeholder, no real signal.
        304: {"listings": [], "recentHistory": []},
    }
    res = market.analyse_market(inv, data, boards, marketable={300, 301, 302, 304})
    order = [c["item"] for c in res["candidates"]]
    # Materials before materia, then the rest (2026-12-24). Within the rest: Huge Stack Ore 90 x 1 = 90,
    # and Lonely Hide has nothing but the placeholder.
    assert order == ["Mythril Sand", "Savage Aim Materia V", "Huge Stack Ore", "Lonely Hide"]
    by_name = {c["item"]: c for c in res["candidates"]}
    assert by_name["Mythril Sand"]["signalPrice"] == 300
    assert by_name["Mythril Sand"]["stackValue"] == 20 * 300  # min(sales median 300, rule price 319)
    assert by_name["Huge Stack Ore"]["targetPrice"] == 50_000  # the list price still follows the rule
    assert by_name["Lonely Hide"]["stackValue"] is None
    assert "ranked last" in by_name["Lonely Hide"]["reason"]
    assert "no price signal" in market.format_market(res, inv, "Adamantoise")


def _fake_universalis(monkeypatch, answer):
    """Replace HTTP with `answer(ids) -> (status, payload)`; returns the list of requested id batches."""
    calls: list[list[int]] = []

    def http_get(url: str, timeout: int = 60):
        ids = [int(x) for x in url.split("/")[-1].split("?")[0].split(",")]
        calls.append(ids)
        status, payload = answer(ids)
        return status, json.dumps(payload).encode("utf-8"), {}

    monkeypatch.setattr(adv, "http_get", http_get)
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    return calls


def test_outage_leaves_items_unpriced_uncached_and_stops_splitting(tmp_path: Path, monkeypatch):
    calls = _fake_universalis(monkeypatch, lambda ids: (504, {}))
    ids = list(range(1000, 1040))  # 5 batches of 8
    live = market.get_live_listings(tmp_path, "Adamantoise", ids, now=1000.0)
    assert live.down is True
    assert live.boards == {}
    assert live.failed == set(ids)
    assert len(calls) == market.DOWN_AFTER_FAILURES  # 8 -> 4 -> 2 -> 1, then it stops asking
    assert not (tmp_path / "live_market_adamantoise.json").exists()

    # An outage never shows up as a thin board: listings and candidates stay unpriced.
    inv, data = _ranking_state(tmp_path / "s")
    res = market.analyse_market(inv, data, live.boards, marketable={300, 301, 302, 304},
                                unavailable={300, 301, 302, 304}, market_down=True)
    assert all(c["targetPrice"] is None and c["stackValue"] is None for c in res["candidates"])
    text = market.format_market(res, inv, "Adamantoise")
    assert "Universalis is unavailable" in text
    assert "50,000" not in text


def test_429_splits_and_failed_single_is_not_cached(tmp_path: Path, monkeypatch):
    def answer(ids):
        if len(ids) > 2:
            return 429, {}  # too many at once: split
        if 1003 in ids:
            return 504, {}  # this one keeps failing, down to the single request
        return 200, {"items": {str(i): {"itemID": i, "listings": [], "recentHistory": []} for i in ids}}

    calls = _fake_universalis(monkeypatch, answer)
    live = market.get_live_listings(tmp_path, "Adamantoise", range(1000, 1008), now=1000.0)
    assert live.down is False
    assert live.failed == {1003}
    assert sorted(live.boards) == [1000, 1001, 1002, 1004, 1005, 1006, 1007]
    cached = json.loads((tmp_path / "live_market_adamantoise.json").read_text(encoding="utf-8"))
    assert "1003" not in cached and "1000" in cached

    # The next run asks again only for the item that failed.
    calls.clear()
    market.get_live_listings(tmp_path, "Adamantoise", range(1000, 1008), now=1001.0)
    assert calls == [[1003]]


def test_no_market_says_prices_not_checked(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [],
        "retainers": {"1": {"name": "Kitaret", "items": [
            {"container": "RetainerMarket", "slot": 0, "itemId": 300, "quantity": 10, "hq": False}]}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 50},
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    inv = adv.load_state(p)
    data = adv.load_static(tmp_path / "csv")
    res = market.analyse_market(inv, data, None, None)
    text = market.format_market(res, inv, None)
    assert res["reprice"][0]["status"] == "UNPRICED"
    assert "Prices were not checked" in text
    assert "match the pricing rule" not in text


def test_slots_only_changes_how_many_candidates_show(tmp_path: Path):
    inv, data = _ranking_state(tmp_path)
    res = market.analyse_market(inv, data, None, None, slots_override=2)
    assert res["totalFreeSlots"] == 20
    text = market.format_market(res, inv, None)
    assert "(20 free total)" in text
    assert "showing 2 of 4" in text


def test_thin_board_lines_say_why_they_are_50000():
    own = {"Kitaret"}
    solo = {"listings": [{"pricePerUnit": 4899, "hq": False, "retainerName": "Solo"},
                         {"pricePerUnit": 30, "hq": False, "retainerName": "Kitaret"}],  # own: not a rival
            "recentHistory": []}
    region = {"recentHistory": [{"pricePerUnit": 2000, "hq": False}, {"pricePerUnit": 3000, "hq": False},
                                {"pricePerUnit": 900_000, "hq": True}]}  # HQ sales don't price NQ
    price, reason = market.compute_rule_price(solo, hq=False, own_retainers=own, region_board=region)
    assert price == 50_000
    assert reason == ("thin board, 50,000 by the rule; only competitor 4,899; recent sales: none; "
                      "region median 2,000")

    empty = {"listings": [], "recentHistory": [{"pricePerUnit": 1200, "hq": False}]}
    price, reason = market.compute_rule_price(empty, hq=False, own_retainers=own, region_board={"recentHistory": []})
    assert price == 50_000
    assert reason == ("thin board, 50,000 by the rule; no competitor; recent sales: median 1,200 of 1; "
                      "region sales: none")

    # Without a region board the line says the cross-world check was not made.
    _, reason = market.compute_rule_price(empty, hq=False, own_retainers=own)
    assert reason.endswith("cross-world not checked")


def test_cross_world_exception_prices_thin_board_at_region_sales():
    thin = {"listings": [{"pricePerUnit": 60_000, "hq": True, "retainerName": "Solo"}], "recentHistory": []}
    region = {"recentHistory": [{"pricePerUnit": 90_000, "hq": True}, {"pricePerUnit": 150_000, "hq": True},
                                {"pricePerUnit": 120_000, "hq": True}, {"pricePerUnit": 10, "hq": False}]}
    price, reason = market.compute_rule_price(thin, hq=True, own_retainers=set(), region_board=region)
    assert price == 120_000
    assert reason.startswith("thin board, 120,000 by the cross-world exception (region median of 3 sales)")

    # A board with two or more prices follows the 2nd-cheapest rule; region sales don't matter.
    busy = {"listings": [{"pricePerUnit": 400, "hq": True, "retainerName": "A"},
                         {"pricePerUnit": 500, "hq": True, "retainerName": "B"}], "recentHistory": []}
    assert market.compute_rule_price(busy, hq=True, own_retainers=set(), region_board=region)[0] == 499

    # A failed region lookup leaves a thin board unpriced rather than guessing 50,000.
    price, reason = market.compute_rule_price(thin, hq=True, own_retainers=set(), region_failed=True)
    assert price is None
    assert "cross-world check failed" in reason


def test_cross_world_exception_needs_three_region_sales():
    thin = {"listings": [{"pricePerUnit": 60_000, "hq": True, "retainerName": "Solo"}], "recentHistory": []}
    sales = [{"pricePerUnit": 89_999, "hq": True}, {"pricePerUnit": 70_000, "hq": True},
             {"pricePerUnit": 120_000, "hq": True}]

    # 1 sale: too few, so the rule's 50,000 stands and the line says why.
    price, reason = market.compute_rule_price(thin, hq=True, own_retainers=set(),
                                              region_board={"recentHistory": sales[:1]})
    assert price == 50_000
    assert reason.startswith("thin board, 50,000 by the rule;")
    assert reason.endswith("region: 1 sale at 89,999, too few for the exception")

    # 2 sales: still too few.
    price, reason = market.compute_rule_price(thin, hq=True, own_retainers=set(),
                                              region_board={"recentHistory": sales[:2]})
    assert price == 50_000
    assert reason.endswith("region: 2 sales, median 70,000, too few for the exception")

    # 3 sales with a median above 50,000: the exception applies.
    price, reason = market.compute_rule_price(thin, hq=True, own_retainers=set(),
                                              region_board={"recentHistory": sales})
    assert price == 89_999
    assert reason.startswith("thin board, 89,999 by the cross-world exception (region median of 3 sales)")


def test_failed_cross_world_check_leaves_listing_unpriced(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [],
        "retainers": {"1": {"name": "Kitaret", "items": [
            {"container": "RetainerMarket", "slot": 0, "itemId": 300, "quantity": 10, "hq": False, "price": 29_998},
            {"container": "RetainerMarket", "slot": 1, "itemId": 301, "quantity": 1, "hq": False, "price": 70_000}]}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 50},
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    inv, data = adv.load_state(p), adv.load_static(tmp_path / "csv")
    boards = {
        300: {"listings": [{"pricePerUnit": 29_998, "quantity": 10, "hq": False, "retainerName": "Kitaret"},
                           {"pricePerUnit": 4899, "quantity": 1, "hq": False, "retainerName": "Solo"}],
              "recentHistory": []},
        301: {"listings": [{"pricePerUnit": 70_000, "quantity": 1, "hq": False, "retainerName": "Kitaret"}],
              "recentHistory": []},
    }
    res = market.analyse_market(inv, data, boards, None, region_boards={301: {"recentHistory": [
        {"pricePerUnit": 200_000, "hq": False}] * 3}}, region_unavailable={300}, unavailable={300})
    rows = {r["item"]: r for r in res["reprice"]}
    assert rows["Mythril Sand"]["status"] == "UNPRICED"
    assert rows["Savage Aim Materia V"]["targetPrice"] == 200_000
    text = market.format_market(res, inv, "Adamantoise")
    assert "Mythril Sand x10  (thin board; only competitor 4,899; recent sales: none; cross-world check failed" in text
    assert "70,000 -> 200,000  (thin board, 200,000 by the cross-world exception" in text
    assert "50,000" not in text


def test_resolve_region_from_world_and_data_center(tmp_path: Path, monkeypatch):
    def http_get(url: str, timeout: int = 60):
        if url.endswith("/data-centers"):
            body = [{"name": "Aether", "region": "North-America", "worlds": [63, 73]},
                    {"name": "Chaos", "region": "Europe", "worlds": [39]}]
        elif url.endswith("/worlds"):
            body = [{"id": 63, "name": "Gilgamesh"}, {"id": 39, "name": "Omega"}]
        else:
            return 404, b"", {}
        return 200, json.dumps(body).encode("utf-8"), {}

    monkeypatch.setattr(adv, "http_get", http_get)
    assert market.resolve_region(tmp_path, "Gilgamesh") == "North-America"
    assert market.resolve_region(tmp_path, "Chaos") == "Europe"
    assert market.resolve_region(tmp_path, "Omega") == "Europe"
    assert market.resolve_region(tmp_path, "Japan") == "Japan"
    assert market.resolve_region(tmp_path, "Nowhere") is None


def test_cli_market_checks_thin_boards_across_the_region(tmp_path: Path, monkeypatch, capsys):
    _make_mini_sheets(tmp_path / "csv")
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Gilgamesh", "contentId": "0"},
        "inventory": [],
        "retainers": {"1": {"name": "Kitaret", "items": [
            {"container": "RetainerMarket", "slot": 0, "itemId": 300, "quantity": 10, "hq": False},
            {"container": "RetainerMarket", "slot": 1, "itemId": 301, "quantity": 1, "hq": False}]}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 50},
    }
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    asked: list[str] = []

    def http_get(url: str, timeout: int = 60):
        asked.append(url)
        if url.endswith("/marketable"):
            return 200, b"[300, 301]", {}
        if url.endswith("/data-centers"):
            return 200, json.dumps([{"name": "Aether", "region": "North-America", "worlds": [63]}]).encode(), {}
        if url.endswith("/worlds"):
            return 200, json.dumps([{"id": 63, "name": "Gilgamesh"}]).encode(), {}
        if "/Gilgamesh/" in url:
            return 200, json.dumps({"items": {
                "300": {"itemID": 300, "listings": [
                    {"pricePerUnit": 400, "quantity": 5, "hq": False, "retainerName": "A"},
                    {"pricePerUnit": 500, "quantity": 5, "hq": False, "retainerName": "B"}], "recentHistory": []},
                "301": {"itemID": 301, "listings": [
                    {"pricePerUnit": 50_000, "quantity": 1, "hq": False, "retainerName": "Kitaret"}],
                    "recentHistory": []}}}).encode(), {}
        if "/North-America/" in url:
            return 200, json.dumps({"itemID": 301, "listings": [], "recentHistory": [
                {"pricePerUnit": 300_000, "hq": False}] * 3}).encode(), {}
        return 404, b"", {}

    monkeypatch.setattr(adv, "http_get", http_get)
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    out_json = tmp_path / "market.json"
    rc = adv.run(["market", "--state", str(p), "--cache-dir", str(tmp_path), "--json", str(out_json)])
    assert rc == 0
    rows = {r["itemId"]: r for r in json.loads(out_json.read_text(encoding="utf-8"))["reprice"]}
    assert rows[300]["targetPrice"] == 499  # two prices: no cross-world check
    assert rows[301]["targetPrice"] == 300_000
    region_asks = [u for u in asked if "/North-America/" in u]
    assert region_asks and all(u.split("/")[-1].startswith("301?listings=0") for u in region_asks)
    assert "cross-world exception" in capsys.readouterr().out


@pytest.mark.usefixtures("no_gear_sheets")
def test_market_warns_when_saddlebag_not_read_and_not_when_read_empty(tmp_path: Path, capsys):
    """market scans the saddlebag for listing candidates, so unread dumps must warn and read-empty must not."""
    _make_mini_sheets(tmp_path / "csv")
    base = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [],
        "retainers": {"1": {"name": "Kitaret", "items": [
            {"container": "RetainerPage1", "slot": 0, "itemId": 300, "quantity": 10, "hq": False}
        ]}},
        "completedRecipes": [1],
        "jobLevels": {"BSM": 50},
    }
    unread_p = tmp_path / "unread.json"
    unread_p.write_text(json.dumps(base), encoding="utf-8")
    out_unread = tmp_path / "unread.json.out"
    assert adv.run(["market", "--state", str(unread_p), "--cache-dir", str(tmp_path),
                    "--no-market", "--json", str(out_unread)]) == 0
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in capsys.readouterr().out
    assert json.loads(out_unread.read_text(encoding="utf-8"))["saddlebagRead"] is False

    empty_p = tmp_path / "empty.json"
    empty_p.write_text(json.dumps(dict(base, saddlebagLoaded=True)), encoding="utf-8")
    out_empty = tmp_path / "empty.json.out"
    assert adv.run(["market", "--state", str(empty_p), "--cache-dir", str(tmp_path),
                    "--no-market", "--json", str(out_empty)]) == 0
    empty_out = capsys.readouterr().out
    assert "saddlebag was not read" not in empty_out
    assert "WARNING:" not in empty_out
    assert json.loads(out_empty.read_text(encoding="utf-8"))["saddlebagRead"] is True

    read_p = tmp_path / "read.json"
    read_p.write_text(json.dumps(dict(base, inventory=[
        {"container": "SaddleBag1", "slot": 0, "itemId": 301, "quantity": 2, "hq": False}
    ])), encoding="utf-8")
    out_read = tmp_path / "read.json.out"
    assert adv.run(["market", "--state", str(read_p), "--cache-dir", str(tmp_path),
                    "--no-market", "--json", str(out_read)]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out
    assert json.loads(out_read.read_text(encoding="utf-8"))["saddlebagRead"] is True
