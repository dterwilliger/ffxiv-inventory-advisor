"""What verdicts.json carries for the plugin window (TOF-74, approved plan): moves that lose nothing,
whether any copy of a safe item is safe, and the recipes ready now with the gearset's shortfall.
Made-up data.
Run with:  python -m pytest advisor
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json

from advisor import advisor as adv
from advisor import test_advisor as ta
from advisor import test_keeping as tk
from advisor.test_keeping import cache  # noqa: F401  (fixture)

HAMMER, MATERIA = 40001, 5667   # a made-up crafting tool; a mini-sheet materia
EARRINGS, CP = 41001, 11   # made-up earrings that add only CP, and CP's BaseParam row id


def _verdicts(cache, tmp_path, state) -> dict:
    return tk._run(["verdicts"], state, cache, tk._keep_file(tmp_path), tmp_path, "--no-shops",
                   "--no-positions", "--no-market")


def test_a_bag_stack_moves_only_where_the_stored_stack_has_room_for_all_of_it(cache, tmp_path):
    """A move must free a slot: 990 of 999 takes 5 more, not 15, and not two stacks of 5."""
    for bags, moved in (([(tk.COPPER_ORE, 15)], 0), ([(tk.COPPER_ORE, 5), (tk.COPPER_ORE, 5)], 1)):
        state = tk._state(tmp_path, bags=bags, ironkeeper=[(tk.COPPER_ORE, 990)], completedRecipes=[688])
        stacks = _verdicts(cache, tmp_path, state)["verdicts"][f"{tk.COPPER_ORE}:nq"]["stacks"]
        assert [s["to"] for s in stacks if s["decision"] == "move"] == ["Ironkeeper"] * moved


def test_an_item_proved_safe_whatever_the_copy_says_so(cache, tmp_path):
    state = tk._state(tmp_path, bags=[(tk.COPPER_ORE, 15)])   # every recipe made
    line = _verdicts(cache, tmp_path, state)["verdicts"][f"{tk.COPPER_ORE}:nq"]
    assert (line["remove"], line["anyCopy"]) == ("safe", True)


def _gear_sheets(cache, needed_craftsmanship: int) -> None:
    csv_dir = cache / "csv"
    rows = adv.read_sheet(csv_dir / "Item.csv")
    header = list(rows[0]) + ["BaseParam[1]", "BaseParamValue[1]", "BaseParamValue[0]",
                              "BaseParamSpecial[0]", "BaseParamValueSpecial[0]"]
    rows.append(dict(rows[0], **{"#": HAMMER, "Name": "Test Hammer", "LevelItem": 50, "CanBeHq": True,
                                 "EquipSlotCategory": 1, "BaseParam[0]": 70, "BaseParamValue[0]": 100,
                                 "BaseParamSpecial[0]": 70, "BaseParamValueSpecial[0]": 20}))
    rows.append(dict(rows[0], **{"#": EARRINGS, "Name": "Test Earrings", "LevelItem": 50, "EquipSlotCategory": 9,
                                 "BaseParam[0]": CP, "BaseParamValue[0]": 5}))
    tk._write(csv_dir / "Item.csv", header, [[r.get(h, 0) for h in header] for r in rows])
    # The tool holds 400 * 350 / 1000 = 140 at most, the earrings 400 * 50 / 1000 = 20.
    tk._write(csv_dir / "ItemLevel.csv", ["#", "Craftsmanship", "Control"], [[50, 400, 400]])
    tk._write(csv_dir / "BaseParam.csv", ["#", "OneHandWeaponPercent", "EarringPercent"],
              [[70, 350, 50], [71, 200, 50]])
    tk._write(csv_dir / "Materia.csv", ["#", "Value[0]", "Value[1]", "BaseParam"], [[21, 3, 30, 70]])
    recipes = adv.read_sheet(csv_dir / "Recipe.csv")
    header = list(recipes[0]) + ["RequiredCraftsmanship"]
    for row in recipes:
        row["RequiredCraftsmanship"] = needed_craftsmanship if row["#"] == "170" else 0
    tk._write(csv_dir / "Recipe.csv", header, [[r[h] for h in header] for r in recipes])


def _craft_state(tmp_path, materia: list[dict]) -> "tk.Path":
    held = [tk._stack(tk.COPPER_ORE, 2, 0), tk._stack(5107, 1, 1), tk._stack(2, 1, 0, "Crystals"),
            dict(tk._stack(HAMMER, 1, 0, "EquippedItems"), hq=True, materia=materia)]
    return tk._state(tmp_path, inventory=held, completedRecipes=[r[0] for r in ta.RECIPES if r[0] != 170],
                     jobLevels={"ARM": 1},
                     gearsets=[{"classJob": "ARM", "items": [{"slot": "MainHand", "itemId": HAMMER, "hq": True}]}])


def test_a_ready_recipe_says_when_the_saved_gearset_is_below_its_minimum(cache, tmp_path):
    """The HQ hammer gives 120 and its materia 30, held to the slot's 140."""
    _gear_sheets(cache, needed_craftsmanship=141)
    state = _craft_state(tmp_path, [{"id": 21, "grade": 1}])
    [recipe] = _verdicts(cache, tmp_path, state)["recipes"]
    assert (recipe["name"], recipe["job"], recipe["tooLow"]) == \
        ("Bronze Ingot", "ARM", "Needs 141 Craftsmanship (gearset 140)")
    assert recipe["needs"] == [{"item": "Copper Ore", "quantity": 2}, {"item": "Tin Ore", "quantity": 1}]


def test_materia_counts_in_a_piece_that_adds_neither_stat_itself(cache, tmp_path):
    """The earrings add only CP; their materia's 30 Craftsmanship, held to the slot's 20, still counts."""
    _gear_sheets(cache, needed_craftsmanship=161)
    state = _craft_state(tmp_path, [{"id": 21, "grade": 1}])
    raw = json.loads(state.read_text(encoding="utf-8"))
    raw["inventory"].append(dict(tk._stack(EARRINGS, 1, 1, "EquippedItems"), materia=[{"id": 21, "grade": 1}]))
    raw["gearsets"][0]["items"].append({"slot": "Ears", "itemId": EARRINGS, "hq": False})
    state.write_text(json.dumps(raw), encoding="utf-8")
    [recipe] = _verdicts(cache, tmp_path, state)["recipes"]
    assert recipe["tooLow"] == "Needs 161 Craftsmanship (gearset 160)"


def test_a_gearset_that_meets_the_minimum_is_not_warned_about(cache, tmp_path):
    _gear_sheets(cache, needed_craftsmanship=140)
    state = _craft_state(tmp_path, [{"id": 21, "grade": 1}])
    [recipe] = _verdicts(cache, tmp_path, state)["recipes"]
    assert recipe["tooLow"] == ""
