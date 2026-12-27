"""Hover, To do and market show the price the pricing rule asks, not the cheapest listing (2026-12-26).
Made-up data. Run with:  python -m pytest advisor
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json
import urllib.parse

import pytest

from advisor import advisor as adv
from advisor import market
from advisor import test_keeping as tk
from advisor.test_keeping import cache, prices  # noqa: F401  (fixtures)


def _listing(price: int, seller: str = "Rival", hq: bool = False) -> dict:
    return {"pricePerUnit": price, "quantity": 1, "hq": hq, "retainerName": seller}


# Ore: the player's own listing is the cheapest, then 300 and 900 NQ, 2,000 and 5,000 HQ.
# Salt and the old helm have one rival or none.
BOARDS = {
    tk.COPPER_ORE: [_listing(100, "Kitaret"), _listing(300), _listing(900), _listing(2_000, hq=True),
                    _listing(5_000, hq=True)],
    tk.ROCK_SALT: [_listing(700)],
    tk.OLD_HELM: [],
}


@pytest.fixture
def universalis(monkeypatch, prices):
    """Live boards from BOARDS; `status` makes every board request fail with it."""
    known = adv.fetch_marketable()
    monkeypatch.setattr(adv, "fetch_marketable", lambda: known + [tk.OLD_HELM, tk.NEW_HELM])
    prices.update({tk.COPPER_ORE: 100, tk.ROCK_SALT: 700, tk.OLD_HELM: 4_000})
    answer = {"status": 200, "asked": []}

    def http_get(url: str, timeout: int = 60):
        path = urllib.parse.urlparse(url).path.split("/")
        if path[-1] == "data-centers":
            return 200, json.dumps([{"name": "Aether", "region": "North-America", "worlds": [63]}]).encode(), {}
        if path[-1] == "worlds":
            return 200, json.dumps([{"id": 63, "name": "Gilgamesh"}]).encode(), {}
        ids = [int(x) for x in path[-1].split(",")]
        answer["asked"].append(ids)
        items = {str(i): {"itemID": i, "recentHistory": [],
                          "listings": [] if path[-2] == "North-America" else BOARDS.get(i, [])} for i in ids}
        return answer["status"], json.dumps({"items": items}).encode(), {}

    monkeypatch.setattr(adv, "http_get", http_get)
    monkeypatch.setattr(market.time, "sleep", lambda s: None)
    return answer


def _state(tmp_path):
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 20), (tk.ROCK_SALT, 5), (tk.OLD_HELM, 1), (tk.NEW_HELM, 1)])
    raw = json.loads(state.read_text(encoding="utf-8"))
    raw["inventory"].append(dict(tk._stack(tk.COPPER_ORE, 3, 9), hq=True))
    state.write_text(json.dumps(raw), encoding="utf-8")
    return state


def _looks(tmp_path):
    """The old helm's look answered, so it is nothing to ask about."""
    path = tmp_path / "glamour.json"
    path.write_text(json.dumps({"yes": [], "no": [tk.OLD_HELM]}), encoding="utf-8")
    return path


def _verdicts(tmp_path, cache, *extra):
    return tk._run(["verdicts"], _state(tmp_path), cache, tk._keep_file(tmp_path), tmp_path,
                   "--no-shops", "--no-positions", "--answers", str(_looks(tmp_path)), *extra)["verdicts"]


def test_hover_asks_the_rule_price_and_market_agrees(cache, tmp_path, universalis):
    lines = _verdicts(tmp_path, cache)
    keys = [f"{tk.COPPER_ORE}:nq", f"{tk.COPPER_ORE}:hq", f"{tk.ROCK_SALT}:nq", f"{tk.OLD_HELM}:nq"]
    assert [lines[k]["askPrice"] for k in keys] == [899, 4_999, 50_000, 50_000]
    for k, words in zip(keys, ["899", "4,999", "50,000", "50,000"]):
        assert lines[k]["action"] == "LIST" and f"List at {words} gil" in lines[k]["summary"]
    # Agents still read the cheapest listing, but the line no longer shows it.
    assert lines[f"{tk.ROCK_SALT}:nq"]["marketMin"] == 700
    assert "700" not in lines[f"{tk.ROCK_SALT}:nq"]["summary"]
    assert "4,000" not in lines[f"{tk.OLD_HELM}:nq"]["summary"]
    offered = tk._run(["market"], _state(tmp_path), cache, tk._keep_file(tmp_path), tmp_path,
                      "--answers", str(_looks(tmp_path)))["candidates"]
    assert {adv.verdict_key(c["itemId"], c["hq"]): c["targetPrice"] for c in offered} == {
        k: lines[k]["askPrice"] for k in keys}


@pytest.mark.parametrize("status, extra", [(504, []), (200, ["--no-market"])])
def test_hover_says_no_price_rather_than_guess(cache, tmp_path, universalis, capsys, status, extra):
    universalis["status"] = status
    lines = _verdicts(tmp_path, cache, *extra)
    for k in (f"{tk.COPPER_ORE}:nq", f"{tk.ROCK_SALT}:nq", f"{tk.OLD_HELM}:nq"):
        assert lines[k]["askPrice"] is None
        assert "no price" in lines[k]["summary"] and "gil" not in lines[k]["summary"]
    # The plugin's window warns on these words.
    assert ("continuing without prices" in capsys.readouterr().err) == (status != 200)


def _listed(item_id: int, slot: int, **extra) -> dict:
    return {"container": "RetainerMarket", "slot": slot, "itemId": item_id, "quantity": 1, "hq": False, **extra}


def test_market_reads_the_asking_price_the_plugin_saved(cache, tmp_path, universalis):
    """The public board does not show these listings; the price comes from state.json alone."""
    retainers = {"1001": {"name": "Kitaret", "marketItemCount": 2, "items": [
        _listed(tk.ROCK_SALT, 0, price=50_000), _listed(tk.COPPER_ORE, 1)]}}
    state = tk._state(tmp_path, retainers=retainers)
    rows = tk._run(["market"], state, cache, tk._keep_file(tmp_path), tmp_path)["reprice"]
    assert [(r["itemId"], r["currentPrice"], r["targetPrice"], r["status"]) for r in rows] == [
        (tk.ROCK_SALT, 50_000, 50_000, "OK"), (tk.COPPER_ORE, None, 899, "CHECK")]


def test_free_slots_follow_the_games_count_and_name_the_retainer(cache, tmp_path, capsys):
    """2026-12-26: 3 saved listings the game said were gone still counted as taken slots."""
    retainers = {
        "1001": {"name": "Kitaret", "marketItemCount": 1,
                 "items": [_listed(tk.COPPER_ORE, n, price=10) for n in range(3)]},
        "1002": {"name": "Ironkeeper", "marketItemCount": 1, "items": [_listed(tk.COPPER_ORE, 0, price=10)]},
    }
    state = tk._state(tmp_path, retainers=retainers)
    out = tmp_path / "market.json"
    assert adv.run(["market", "--state", str(state), "--cache-dir", str(cache), "--no-market",
                    "--keep-file", str(tk._keep_file(tmp_path)), "--json", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["freeSlots"] == {"Kitaret": 19, "Ironkeeper": 19}
    printed = capsys.readouterr().out
    assert "the game counts 1 listing for Kitaret and 3 are saved: open Kitaret" in printed
    assert "open Ironkeeper" not in printed


def test_a_refresh_asks_for_dozens_of_items_in_one_request(tmp_path, universalis):
    """2026-12-26: 48 items took 1.0 s in one request and 3.8 s in six."""
    run = market.get_live_listings(tmp_path, "Gilgamesh", range(1000, 1048))
    assert universalis["asked"] == [list(range(1000, 1048))]
    assert len(run.boards) == 48 and not run.failed
