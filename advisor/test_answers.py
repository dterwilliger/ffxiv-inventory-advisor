"""Every stack in bags, saddlebag, retainers and market boards has a line in verdicts.json, except
food and potions no recipe uses and soul crystals, and one decision per stack: safe only with proof,
in a few words (Daniel, 2026-12-26). Made-up data.
Run with:  python -m pytest advisor
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json

import pytest

from advisor import advisor as adv
from advisor import decision
from advisor import test_advisor as ta
from advisor import test_keeping as tk
from advisor.test_keeping import cache  # noqa: F401  (fixture)
from advisor.test_keeping import prices as one_listing  # noqa: F401  (fixture)

KRILL, DARK_MATTER, MASTER_BOOK, BOILED_EGG, FADED_COPY, ROLL = 2606, 30004, 7778, 4650, 30011, 30012


@pytest.fixture
def prices(one_listing, monkeypatch):
    """one_listing, with every live board offline too: two other sellers at the test's price (1,000 where
    it names none) and 100 over it, so the pricing rule asks 99 over."""
    def board(url: str, timeout: int = 60):
        ids = [int(i) for i in url.partition("?")[0].rsplit("/", 1)[1].split(",")]
        items = {str(i): {"itemID": i, "recentHistory": [], "listings": [
            {"pricePerUnit": one_listing.get(i, 1_000) + over, "hq": False, "retainerName": f"Seller {over}"}
            for over in (0, 100)]} for i in ids}
        return 200, json.dumps({"items": items}).encode(), {}

    monkeypatch.setattr(adv, "http_get", board)
    monkeypatch.setattr(adv.time, "sleep", lambda *_: None)
    return one_listing


def _lines(cache, tmp_path, state, *extra: str) -> dict:
    return tk._run(["verdicts"], state, cache, tk._keep_file(tmp_path), tmp_path, "--no-shops",
                   "--no-positions", *extra)["verdicts"]


def test_a_needed_material_is_kept_with_how_many_the_log_still_takes(cache, tmp_path):
    """Keep it all and show the numbers (2026-12-26): 2 ore for each Bronze Ingot job, 1 for the Copper
    Ingot and each Deepgold Nugget, and 2 more for the ingot inside the unmade Bronze Hatchet."""
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 15)], ironkeeper=[(tk.COPPER_ORE, 5)],
                      completedRecipes=[688])
    line = _lines(cache, tmp_path, state, "--no-market")[f"{tk.COPPER_ORE}:nq"]
    assert (line["action"], line["quantity"], line["hoverOnly"]) == ("KEEP", 20, True)
    assert line["summary"] == ("Keep: 6 recipes you have not made need 9 of your 20. "
                               "The lowest is Bronze Ingot (ARM 1).")
    assert (line["line"], line["remove"]) == ("Keep: recipes need 9 of 20", "keep")
    assert [(st.get("retainer"), st["amount"], st["decision"]) for st in line["stacks"]] == [
        (None, 15, "move"), ("Ironkeeper", 5, "keep")]   # the bag ore can join the retainer's


def test_each_step_on_the_way_is_rounded_up_to_whole_crafts(cache, tmp_path):
    """One craft per open recipe, steps included, rounded up per craft (2026-12-26): 4 ingots at 3 a
    craft take 2 crafts of 2 ore."""
    data = adv.load_static(cache / "csv")
    data.recipes[1].amount_result = data.recipes[170].amount_result = 3
    data.recipes[2].ingredients = [(5056, 4)]
    everything_but_the_hatchet = {r[0] for r in ta.RECIPES} - {2}
    assert adv.log_needs(data, everything_but_the_hatchet)[tk.COPPER_ORE] == (4, [2])


def test_what_nothing_needs_is_sold_and_supplies_are_kept(cache, tmp_path, prices):
    """2026-12-26: not needed and marketable is LIST, materia and seeds included; kept supplies are
    KEEP with the reason. Only what there is something to do about joins the To do list."""
    prices.update({tk.SEEDS: 500, tk.MATERIA: 900})
    state = tk._state(tmp_path, bags=[(tk.SEEDS, 1), (KRILL, 30), (DARK_MATTER, 7)],
                      ironkeeper=[(tk.MATERIA, 2)])
    state_lines = _lines(cache, tmp_path, state)
    said = {int(k.split(":")[0]): (v["summary"], v.get("hoverOnly", False)) for k, v in state_lines.items()}
    assert said == {
        tk.SEEDS: ("Sell: no recipe uses it; List at 599 gil", False),
        tk.MATERIA: ("Sell: no recipe uses it; List at 999 gil", False),
        KRILL: ("Keep: you always keep fishing tackle: some fish only bite on one bait.", True),
        DARK_MATTER: ("Keep: you always keep Dark Matter and Glamour Dispellers, which are supplies you use.", True),
    }


def test_a_cheap_pile_elsewhere_does_not_hide_a_stack_to_sell(cache, tmp_path, prices):
    """The To do list shows new lines with something to do (2026-12-26): 3 cheap seeds in the bags
    list whole, although the retainer's 150 are kept."""
    prices.update({tk.SEEDS: 4})
    state = tk._state(tmp_path, bags=[(tk.SEEDS, 3)], ironkeeper=[(tk.SEEDS, 150)])
    line = _lines(cache, tmp_path, state)[f"{tk.SEEDS}:nq"]
    assert (line["action"], line.get("hoverOnly", False)) == ("LIST", False)


def test_all_recipes_and_a_threshold_reach_every_line(cache, tmp_path, prices):
    """The documented --all-recipes and --threshold hold for the lines this advice adds."""
    prices.update({tk.SEEDS: 4})
    all_but_the_coat = sorted({r[0] for r in ta.RECIPES} - {35878})   # the master coat takes Garlean Fiber
    state = tk._state(tmp_path, bags=[(tk.SEEDS, 3), (5340, 2)], completedRecipes=all_but_the_coat)
    lines = _lines(cache, tmp_path, state, "--all-recipes", "--threshold", "100")
    assert lines["5340:nq"]["summary"].startswith("Keep: 1 recipe you have not made needs 1 of your 2.")
    assert lines[f"{tk.SEEDS}:nq"]["action"] == "DISCARD"   # under the threshold, and no shop pays for it


def test_a_listed_crystal_is_only_already_listed(cache, tmp_path):
    """The crystal pouch is not counted (2026-12-26), so no line may say how much of a crystal is held."""
    state = tk._state(tmp_path, completedRecipes=[])
    state.write_text(state.read_text(encoding="utf-8").replace(
        '"items": []', '"items": [{"container": "RetainerMarket", "slot": 0, "itemId": 2, "quantity": 99}]', 1),
        encoding="utf-8")
    line = _lines(cache, tmp_path, state, "--no-market")["2:nq"]
    assert line["summary"] == "Sell: already listed on your market board; no price"


def test_a_stack_only_on_the_market_board_is_already_listed(cache, tmp_path):
    state = tk._state(tmp_path, ironkeeper=[])
    raw = state.read_text(encoding="utf-8").replace(
        '"items": []}}', f'"items": [{{"container": "RetainerMarket", "slot": 0, "itemId": {tk.SEEDS}, '
                         '"quantity": 3}]}}', 1)
    state.write_text(raw, encoding="utf-8")
    line = _lines(cache, tmp_path, state, "--no-market")[f"{tk.SEEDS}:nq"]
    assert (line["line"], line["hoverOnly"], line["stacks"]) == ("On your market board", True, [])


def test_what_no_rule_settles_says_so_and_food_no_recipe_uses_stays_silent(cache, tmp_path):
    """2026-12-26: anything the rules do not settle says so plainly, never a guess. Food and potions no
    recipe uses get no advice (2026-11-24)."""
    state = tk._state(tmp_path, bags=[(MASTER_BOOK, 1), (BOILED_EGG, 5)])
    lines = _lines(cache, tmp_path, state, "--no-market")
    assert set(lines) == {f"{MASTER_BOOK}:nq"}
    line = lines[f"{MASTER_BOOK}:nq"]
    assert line["summary"] == ("Your call: no crafting log recipe needs it and the market board will not "
                               "take it. No keep or sell rule covers it.")
    assert (line["action"], line["askLook"], line["hoverOnly"]) == ("ASK", False, True)
    assert line["line"] == "Your call: no rule covers it"


def test_a_material_is_not_given_up_when_the_crafting_log_is_unknown(cache, tmp_path):
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 20)], completedRecipes=None)
    line = _lines(cache, tmp_path, state, "--no-market")[f"{tk.COPPER_ORE}:nq"]
    assert line["summary"] == ("Your call: the advisor cannot tell which recipes you have made, "
                               "so do not get rid of it yet.")


def test_what_teaches_something_new_keeps_its_ingredient(cache, tmp_path):
    state = tk._state(tmp_path, bags=[(FADED_COPY, 1)], unlockItems={str(ROLL): False})
    line = _lines(cache, tmp_path, state, "--no-market")[f"{FADED_COPY}:nq"]
    assert line["summary"] == ("Keep: it goes into something you have not learned yet: "
                               "Hubris Orchestrion Roll; ALC 13, you are 0.")
    assert (line["line"], line["remove"]) == ("Keep: makes something new", "keep")


def test_safe_needs_proof_and_an_unproven_sale_is_your_call(cache, tmp_path, prices):
    """2026-12-26 (the calmer plan): no recipe use is not proof for what is used from the bag; the line
    says so and the summary names the sale that waits behind the answer."""
    rows = adv.read_sheet(cache / "csv" / "Item.csv")
    for row in rows:
        if row["#"] == str(tk.TABLE):
            row.update(ItemAction="5")   # something used straight from the bag
    tk._write(cache / "csv" / "Item.csv", list(rows[0]), [list(r.values()) for r in rows])
    prices.update({tk.SEEDS: 500, tk.TABLE: 900})
    lines = _lines(cache, tmp_path, tk._state(tmp_path, bags=[(tk.SEEDS, 1), (tk.TABLE, 1), (tk.COPPER_ORE, 4)]))
    said = {int(k.split(":")[0]): (v["action"], v["line"], v["remove"]) for k, v in lines.items()}
    assert said == {
        tk.SEEDS: ("LIST", "Safe to remove: no recipe uses it", "safe"),
        tk.TABLE: ("ASK", "Your call: no rule covers it", "ask"),
        tk.COPPER_ORE: ("LIST", "Safe to remove: every recipe made", "safe"),
    }
    assert lines[f"{tk.TABLE}:nq"]["summary"] == (
        "Your call: no keep or sell rule covers it. If you let it go, put it on the market board")
    offered = tk._run(["market"], tmp_path / "state.json", cache, tk._keep_file(tmp_path), tmp_path)["candidates"]
    assert {c["itemId"] for c in offered} == {tk.SEEDS, tk.COPPER_ORE}


def test_a_price_shows_only_on_a_stack_worth_ten_thousand(cache, tmp_path, prices, monkeypatch):
    """2026-12-26: a price shows when the amount times the average sale price is 10,000 gil or more."""
    monkeypatch.setattr(adv, "fetch_aggregated", lambda scope, ids: {"results": [
        {"itemId": i, "nq": {"averageSalePrice": {"world": {"price": 2_000}}}} for i in ids]})
    lines = _lines(cache, tmp_path, tk._state(tmp_path, bags=[(tk.SEEDS, 5), (tk.MATERIA, 4)]))
    assert lines[f"{tk.SEEDS}:nq"]["line"] == "Safe to remove: no recipe uses it, sells at 1,099"
    assert lines[f"{tk.MATERIA}:nq"]["line"] == "Safe to remove: materia"


@pytest.mark.parametrize("item", [tk.PIECE, tk.COPPER_ORE])   # no recipe uses it; every recipe is made
def test_a_spare_stack_over_an_amount_rule_shows_its_price_too(cache, tmp_path, prices, monkeypatch, item):
    """The item reads KEEP, but its spare stack is for sale and worth 30 x 500 gil; one of 10 is not."""
    monkeypatch.setattr(adv, "fetch_aggregated", lambda scope, ids: {"results": [
        {"itemId": i, "nq": {"averageSalePrice": {"world": {"price": 500}}}} for i in ids]})
    keep = tk._keep_file(tmp_path, amounts={str(item): {"stacks": 1, "of": 99}})
    state = tk._state(tmp_path, ironkeeper=[(item, 99), (item, 30), (item, 10)])
    line = tk._run(["verdicts"], state, cache, keep, tmp_path, "--no-shops", "--no-positions")["verdicts"][f"{item}:nq"]
    assert (line["action"], [(st["amount"], st["line"]) for st in line["stacks"]]) == ("KEEP", [
        (99, "Keep: your rule"), (30, "Safe to remove: beyond your rule, sells at 1,099"),
        (10, "Safe to remove: beyond your rule")])


def test_an_average_never_stands_in_for_the_price_to_ask(cache, tmp_path, prices, monkeypatch):
    """TOF-61's rule, never a guessed price: with the live boards out, a dear stack shows no price."""
    monkeypatch.setattr(adv, "fetch_aggregated", lambda scope, ids: {"results": [
        {"itemId": i, "nq": {"averageSalePrice": {"world": {"price": 2_000}}}} for i in ids]})
    monkeypatch.setattr(adv, "http_get", lambda url, timeout=60: (500, b"", {}))
    line = _lines(cache, tmp_path, tk._state(tmp_path, bags=[(tk.SEEDS, 5)]))[f"{tk.SEEDS}:nq"]
    assert line["line"] == "Safe to remove: no recipe uses it"


def test_an_amount_rule_proves_nothing_while_the_crafting_log_is_unknown(cache, tmp_path):
    """2026-12-26: safe needs proof; without the log, ore over the player's amount may still be needed."""
    keep = tk._keep_file(tmp_path, amounts={str(tk.COPPER_ORE): {"stacks": 1, "of": 5}})
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 5), (tk.COPPER_ORE, 20)], completedRecipes=None)
    line = tk._run(["verdicts"], state, cache, keep, tmp_path, "--no-market", "--no-shops",
                   "--no-positions")["verdicts"][f"{tk.COPPER_ORE}:nq"]
    assert "safe" not in [st["decision"] for st in line["stacks"]]


def test_a_learned_unlock_that_can_be_sold_is_safe(cache):
    """What teaches something carries an item action in the game's sheet; learned, it is proven."""
    data = adv.load_static(cache / "csv")
    data.items[tk.SEEDS].item_action = 853

    def why(learned):
        return decision.item_proof(data, tk.SEEDS, log_uses=0, open_recipes=False, always_kept=False,
                                   unlocks={tk.SEEDS: learned}, marketable={tk.SEEDS}, taken=set())
    assert (why(True), why(False)) == ("card", "")


def test_what_no_board_takes_is_not_proven_by_having_no_recipe(cache):
    """Safe needs proof (2026-12-26): once given up, it cannot be bought back."""
    data = adv.load_static(cache / "csv")

    def why(marketable):
        return decision.item_proof(data, tk.SEEDS, log_uses=0, open_recipes=False, always_kept=False,
                                   unlocks={}, marketable=marketable, taken=set())
    assert (why({tk.SEEDS}), why(set())) == ("nouse", "")


def test_an_amount_rule_is_decided_stack_by_stack(cache, tmp_path):
    """2026-12-26: only whole stacks count, a partly kept one is Keep, and copies that differ never
    show the safe line, since the game does not say which one the pointer is on."""
    keep = tk._keep_file(tmp_path, amounts={str(tk.PIECE): {"stacks": 2, "of": 99}})
    state = tk._state(tmp_path, ironkeeper=[(tk.PIECE, 99), (tk.PIECE, 60), (tk.PIECE, 50), (tk.PIECE, 30)])
    line = tk._run(["verdicts"], state, cache, keep, tmp_path, "--no-market", "--no-shops",
                   "--no-positions")["verdicts"][f"{tk.PIECE}:nq"]
    assert [(st["amount"], st["decision"]) for st in line["stacks"]] == [
        (99, "keep"), (60, "keep"), (50, "keep"), (30, "safe")]
    assert (line["line"], line["remove"]) == ("Keep 3 stacks, 1 spare: see window", "keep")


@pytest.mark.parametrize("answers, extra, said", [
    ({"yes": [], "no": []}, {}, ("ASK", True, "Your call: want this look?", "ask")),
    ({"yes": [], "no": [100]}, {"gearsets": [{"id": 0, "name": "Fixture Set", "classJob": "PLD",
                                              "items": [{"slot": "Head", "itemId": 100}]}]},
     ("ASK", False, "Your call: still in a gearset", "ask")),
    ({"yes": [], "no": [100]}, {}, ("LIST", False, "Safe to remove: no job needs it", "safe")),
])
def test_gear_leaves_only_when_nothing_about_it_is_open(cache, tmp_path, answers, extra, said):
    """2026-12-26: a piece whose look was never asked, or that a gear set still uses, is Your call."""
    looks = tmp_path / "glamour.json"
    looks.write_text(json.dumps(answers), encoding="utf-8")
    state = tk._state(tmp_path, bags=[(tk.OLD_HELM, 1), (tk.NEW_HELM, 1)],
                      armoire={"complete": True, "items": []}, progress={"grandCompanyRank": 0}, **extra)
    line = _lines(cache, tmp_path, state, "--no-market", "--answers", str(looks))[f"{tk.OLD_HELM}:nq"]
    assert (line["action"], line["askLook"], line["line"], line["remove"]) == said


@pytest.mark.parametrize("melds, gearsets, still_open", [
    ([], [{"id": 0, "name": "Fixture Set", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 100}]}],
     "a gear set still uses it."),
    ([{"id": 21, "grade": 1}], [], "materia is still in it."),
])
def test_why_gear_is_your_call_reads_as_sentences(cache, tmp_path, melds, gearsets, still_open):
    looks = tmp_path / "glamour.json"
    looks.write_text('{"yes": [], "no": [100]}', encoding="utf-8")
    held = [dict(tk._stack(tk.OLD_HELM, 1, 0), materia=melds), tk._stack(tk.NEW_HELM, 1, 1)]
    state = tk._state(tmp_path, inventory=held, armoire={"complete": True, "items": []},
                      progress={"grandCompanyRank": 0}, gearsets=gearsets)
    line = _lines(cache, tmp_path, state, "--no-market", "--answers", str(looks))[f"{tk.OLD_HELM}:nq"]
    assert line["summary"].startswith(f"Your call: {still_open} If not, put it on the market board (")


def test_a_bag_stack_a_retainer_can_take_is_marked_to_move(cache, tmp_path):
    """2026-12-26: moving frees a slot with nothing lost, where the storage layout allows it."""
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 4)], ironkeeper=[(tk.COPPER_ORE, 9)], completedRecipes=[])
    line = _lines(cache, tmp_path, state, "--no-market")[f"{tk.COPPER_ORE}:nq"]
    assert [st["decision"] for st in line["stacks"]] == ["move", "keep"]
    # A material a craft takes today stays in the bags, as the plan command leaves it there.
    obsidian, rock_salt = 5540, 5541
    held = {"bags": [(obsidian, 4), (rock_salt, 4)], "ironkeeper": [(obsidian, 9)], "completedRecipes": []}
    for levels, said in (({"PLD": 50}, ["move", "keep"]), ({"GSM": 50}, ["keep", "keep"])):
        state = tk._state(tmp_path, jobLevels=levels, **held)
        line = _lines(cache, tmp_path, state, "--no-market")[f"{obsidian}:nq"]
        assert [st["decision"] for st in line["stacks"]] == said


def test_every_line_is_short_and_what_is_silent_on_purpose_is_named(cache, tmp_path, prices):
    """2026-12-26: at most 8 words, or 11 with a price. The plugin takes an item it has no line for as
    new unless the file names it as left out on purpose."""
    prices.update({tk.SEEDS: 90_000})
    state = tk._state(tmp_path, bags=[(tk.SEEDS, 1), (KRILL, 30), (MASTER_BOOK, 1), (BOILED_EGG, 5),
                                      (tk.COPPER_ORE, 4)], completedRecipes=[688])
    out = tk._run(["verdicts"], state, cache, tk._keep_file(tmp_path), tmp_path, "--no-shops", "--no-positions")
    assert out["silent"] == [f"{BOILED_EGG}:nq"]
    words = {v["line"]: len(v["line"].split()) for v in out["verdicts"].values()}
    assert all(n <= (11 if "sells at" in text else 8) for text, n in words.items()), words
