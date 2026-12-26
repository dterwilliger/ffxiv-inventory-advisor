"""Offline tests for advisor/ventures.py (Refs #11)."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import ventures


def _write_csv(path: Path, header: list[str], rows: list[list[object]]) -> None:
    lines = [",".join(header)]
    for r in rows:
        lines.append(",".join(str(x) for x in r))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _make_mini_sheets(csv_dir: Path) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    # Items: 2=Fire Shard (crystal, ui cat 59), 100=Yak Milk, 101=Highland Wheat,
    # 102=Highland Flour (subcraft), 103=Sour Cream, 104=Ishgardian Tea, 105=Sohm Al Tart,
    # 106=Mineral Water (held), 107=Copper Ore (mining), 108=Copper Ingot, 109=Silver Salmon (fishing), 110=Grilled Salmon
    _write_csv(csv_dir / "Item.csv",
               ["#", "Name", "ItemUICategory", "ItemSortCategory", "LevelItem", "PriceLow", "PriceMid", "IsUntradable", "EquipSlotCategory"],
               [
                   [2, "Fire Shard", 59, 0, 1, 0, 0, False, 0],
                   [100, "Yak Milk", 45, 5, 51, 1, 10, False, 0],
                   [101, "Highland Wheat", 45, 5, 53, 1, 10, False, 0],
                   [102, "Highland Flour", 45, 5, 53, 2, 20, False, 0],
                   [103, "Sour Cream", 46, 5, 51, 3, 30, False, 0],
                   [104, "Ishgardian Tea", 46, 5, 52, 4, 40, False, 0],
                   [105, "Sohm Al Tart", 46, 5, 54, 5, 50, False, 0],
                   [106, "Mineral Water", 45, 5, 1, 1, 4, False, 0],
                   [107, "Copper Ore", 48, 5, 1, 1, 2, False, 0],
                   [108, "Copper Ingot", 49, 5, 1, 2, 10, False, 0],
                   [109, "Silver Salmon", 47, 5, 20, 2, 20, False, 0],
                   [110, "Grilled Salmon", 46, 5, 20, 4, 40, False, 0],
               ])
    _write_csv(csv_dir / "CraftType.csv", ["#", "Name"], [
        [1, "Smithing"],
        [7, "Cooking"],
    ])
    _write_csv(csv_dir / "RecipeLevelTable.csv", ["#", "ClassJobLevel", "Stars"], [
        [1, 1, 0],
        [20, 20, 0],
        [51, 51, 0],
        [52, 52, 0],
        [53, 53, 0],
        [54, 54, 0],
    ])
    _write_csv(csv_dir / "SecretRecipeBook.csv", ["#", "Name"], [[0, ""]])
    _write_csv(csv_dir / "ItemUICategory.csv", ["#", "Name", "OrderMajor", "OrderMinor"], [
        [45, "Ingredient", 1, 1],
        [46, "Meal", 1, 2],
        [47, "Seafood", 1, 3],
        [48, "Stone", 1, 4],
        [49, "Metal", 1, 5],
        [59, "Crystal", 0, 0],
    ])
    _write_csv(csv_dir / "ItemSortCategory.csv", ["#", "Param"], [[0, 0], [5, 5]])

    # Recipes:
    # 10: Sour Cream (CUL 51) <- Yak Milk x2 + Fire Shard x1
    # 11: Ishgardian Tea (CUL 52) <- Yak Milk x1 + Mineral Water x1 + Fire Shard x1
    # 12: Highland Flour (CUL 53) <- Highland Wheat x3 + Fire Shard x1
    # 13: Sohm Al Tart (CUL 54) <- Highland Flour x1 + Mineral Water x1 + Fire Shard x1  (sub-craft!)
    # 14: Copper Ingot (BSM 1) <- Copper Ore x3 + Fire Shard x1
    # 15: Grilled Salmon (CUL 20) <- Silver Salmon x1 + Fire Shard x1
    _write_csv(csv_dir / "Recipe.csv",
               ["#", "CraftType", "RecipeLevelTable", "ItemResult", "AmountResult",
                "Ingredient[0]", "AmountIngredient[0]",
                "Ingredient[1]", "AmountIngredient[1]",
                "Ingredient[2]", "AmountIngredient[2]",
                "SecretRecipeBook", "Quest"],
               [
                   [10, 7, 51, 103, 1, 100, 2, 2, 1, 0, 0, 0, 0],
                   [11, 7, 52, 104, 1, 100, 1, 106, 1, 2, 1, 0, 0],
                   [12, 7, 53, 102, 1, 101, 3, 2, 1, 0, 0, 0, 0],
                   [13, 7, 54, 105, 1, 102, 1, 106, 1, 2, 1, 0, 0],
                   [14, 1, 1, 108, 1, 107, 3, 2, 1, 0, 0, 0, 0],
                   [15, 7, 20, 110, 1, 109, 1, 2, 1, 0, 0, 0, 0],
               ])
    # All 6 on level-log notebook page 0
    _write_csv(csv_dir / "RecipeNotebookList.csv",
               ["#", "Recipe[0]", "Recipe[1]", "Recipe[2]", "Recipe[3]", "Recipe[4]", "Recipe[5]"],
               [[0, 10, 11, 12, 13, 14, 15]])

    _write_csv(csv_dir / "RetainerTaskNormal.csv",
               ["#", "Item", "GatheringLog", "FishingLog",
                "Quantity[0]", "Quantity[1]", "Quantity[2]", "Quantity[3]", "Quantity[4]"],
               [
                   [1, 100, 0, 0, 5, 7, 10, 12, 15],     # Yak Milk (hunting)
                   [2, 101, 501, 0, 5, 10, 15, 18, 20],  # Highland Wheat (botany, GatheringItem 501)
                   [3, 107, 502, 0, 10, 15, 20, 25, 30], # Copper Ore (mining, GatheringItem 502)
                   [4, 109, 0, 601, 2, 4, 6, 8, 10],     # Silver Salmon (fishing, FishParameter 601)
               ])
    _write_csv(csv_dir / "RetainerTask.csv",
               ["#", "VentureCost", "MaxTimemin", "Task", "ClassJobCategory", "RetainerLevel", "IsRandom"],
               [
                   [1, 1, 60, 1, 34, 51, False],  # Hunting 51 -> Yak Milk
                   [2, 1, 60, 2, 18, 53, False],  # Botany 53 -> Highland Wheat
                   [3, 1, 60, 3, 17, 1, False],   # Mining 1 -> Copper Ore
                   [4, 1, 60, 4, 19, 20, False],  # Fishing 20 -> Silver Salmon
                   [5, 2, 1080, 1, 34, 51, True], # Exploration (ignored)
               ])


def _make_state(tmp_path: Path, **extra) -> Path:
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [
            {"container": "Inventory1", "slot": 0, "itemId": 106, "quantity": 10, "hq": False},
            {"container": "Crystals", "slot": 0, "itemId": 2, "quantity": 999, "hq": False},
        ],
        "retainers": {
            "1": {"name": "Kitaret", "classJob": "WHM", "level": 100, "items": []},
            "2": {"name": "Quill'keeper", "classJob": "BTN", "level": 64, "items": []},
            "3": {"name": "Ironkeeper", "classJob": "FSH", "level": 100, "items": []},
        },
        "completedRecipes": [],
        "jobLevels": {"CUL": 60, "BSM": 50, "WHM": 100, "BTN": 64, "FSH": 100, "MIN": 50},
        "gatheredItems": [501],   # Highland Wheat gathered; Copper Ore (502) NOT gathered
        "caughtFish": [],         # Silver Salmon (601) NOT caught
    }
    state.update(extra)
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    return p


def test_rank_ventures_unlocks_and_log_gating(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state_path = _make_state(tmp_path)
    inv = adv.load_state(state_path)
    data = adv.load_static(tmp_path / "csv")
    tasks = ventures.load_ventures(tmp_path / "csv")
    rets, src = ventures.resolve_retainers(inv)

    assert src == "state"
    res = ventures.rank_ventures(inv, data, tasks, rets)

    # Yak Milk (+2: Sour Cream, Ishgardian Tea) and Highland Wheat (+2: Highland Flour + Sohm Al Tart via sub-craft)
    # Copper Ore excluded (no MIN retainer); Silver Salmon excluded (not in caughtFish)
    items = {v["item"]: v for v in res["ventures"]}
    assert set(items.keys()) == {"Yak Milk", "Highland Wheat"}
    assert items["Yak Milk"]["newCheckboxes"] == 2
    assert items["Yak Milk"]["retainers"] == ["Kitaret"]
    assert items["Highland Wheat"]["newCheckboxes"] == 2
    assert items["Highland Wheat"]["retainers"] == ["Quill'keeper"]
    assert items["Highland Wheat"]["unitsUsed"] == 6  # 3 for Flour + 3 for sub-craft Flour in Sohm Al Tart


def test_fishing_log_unlock_enables_venture(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state_path = _make_state(tmp_path, caughtFish=[601])
    inv = adv.load_state(state_path)
    data = adv.load_static(tmp_path / "csv")
    tasks = ventures.load_ventures(tmp_path / "csv")
    rets, _ = ventures.resolve_retainers(inv)

    res = ventures.rank_ventures(inv, data, tasks, rets)
    items = {v["item"]: v for v in res["ventures"]}
    assert "Silver Salmon" in items
    assert items["Silver Salmon"]["newCheckboxes"] == 1
    assert items["Silver Salmon"]["retainers"] == ["Ironkeeper"]


def test_already_completed_or_craftable_recipes_not_double_counted(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    # Sour Cream already completed; Yak Milk already held (so Ishgardian Tea already craftable)
    state_path = _make_state(
        tmp_path,
        completedRecipes=[10],
        inventory=[
            {"container": "Inventory1", "slot": 0, "itemId": 106, "quantity": 10, "hq": False},
            {"container": "Inventory1", "slot": 1, "itemId": 100, "quantity": 5, "hq": False},
            {"container": "Crystals", "slot": 0, "itemId": 2, "quantity": 999, "hq": False},
        ],
    )
    inv = adv.load_state(state_path)
    data = adv.load_static(tmp_path / "csv")
    tasks = ventures.load_ventures(tmp_path / "csv")
    rets, _ = ventures.resolve_retainers(inv)

    res = ventures.rank_ventures(inv, data, tasks, rets)
    assert res["craftableNow"] == 1
    assert all(v["item"] != "Yak Milk" for v in res["ventures"])


def test_cli_ventures_json_and_override(tmp_path: Path, capsys):
    _make_mini_sheets(tmp_path / "csv")
    # State without retainer classJob/level, using --retainer override
    state_path = _make_state(
        tmp_path,
        retainers={"1": {"name": "Kitaret", "items": []}},
        gatheredItems=[502],
    )
    out_json = tmp_path / "ventures.json"
    rc = adv.run([
        "ventures",
        "--state", str(state_path),
        "--cache-dir", str(tmp_path),
        "--retainer", "Kitaret=MIN:50",
        "--json", str(out_json),
    ])
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert len(payload["ventures"]) == 1
    assert payload["ventures"][0]["item"] == "Copper Ore"
    assert payload["meta"]["mode"] == "ventures"   # TOF-30: every --json result says what it is
    assert "Copper Ore" in capsys.readouterr().out


def test_ventures_warns_when_saddlebag_not_read_and_not_when_read_empty(tmp_path: Path, capsys):
    """A missing saddlebag changes recipe unlock counts (here 1 without the saddlebag vs 4 with it).
    Unread dumps must warn plainly and say to open the saddlebag once; read-and-empty must not."""
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    # Spruce Log (200) feeds 4 CRP recipes: 1 needs only bag stock, 3 also need Saddle Resin (201).
    _write_csv(csv_dir / "Item.csv",
               ["#", "Name", "ItemUICategory", "ItemSortCategory", "LevelItem", "PriceLow", "PriceMid", "IsUntradable", "EquipSlotCategory"],
               [
                   [2, "Wind Shard", 59, 0, 1, 0, 0, False, 0],
                   [200, "Spruce Log", 53, 5, 50, 1, 10, False, 0],
                   [201, "Saddle Resin", 45, 5, 50, 1, 10, False, 0],
                   [210, "Spruce Lumber", 53, 5, 50, 2, 20, False, 0],
                   [211, "Spruce Wand", 1, 5, 50, 2, 20, False, 0],
                   [212, "Spruce Cane", 1, 5, 50, 2, 20, False, 0],
                   [213, "Spruce Bow", 1, 5, 50, 2, 20, False, 0],
               ])
    _write_csv(csv_dir / "CraftType.csv", ["#", "Name"], [[0, "Woodworking"]])
    _write_csv(csv_dir / "RecipeLevelTable.csv", ["#", "ClassJobLevel", "Stars"], [[50, 50, 0]])
    _write_csv(csv_dir / "SecretRecipeBook.csv", ["#", "Name"], [[0, ""]])
    _write_csv(csv_dir / "ItemUICategory.csv", ["#", "Name", "OrderMajor", "OrderMinor"], [
        [1, "Tool", 1, 1], [45, "Ingredient", 1, 2], [53, "Lumber", 1, 3], [59, "Crystal", 0, 0],
    ])
    _write_csv(csv_dir / "ItemSortCategory.csv", ["#", "Param"], [[0, 0], [5, 5]])
    _write_csv(csv_dir / "Recipe.csv",
               ["#", "CraftType", "RecipeLevelTable", "ItemResult", "AmountResult",
                "Ingredient[0]", "AmountIngredient[0]",
                "Ingredient[1]", "AmountIngredient[1]",
                "Ingredient[2]", "AmountIngredient[2]",
                "SecretRecipeBook", "Quest"],
               [
                   [21, 0, 50, 210, 1, 200, 1, 2, 1, 0, 0, 0, 0],
                   [22, 0, 50, 211, 1, 200, 1, 201, 1, 2, 1, 0, 0],
                   [23, 0, 50, 212, 1, 200, 1, 201, 1, 2, 1, 0, 0],
                   [24, 0, 50, 213, 1, 200, 1, 201, 1, 2, 1, 0, 0],
               ])
    _write_csv(csv_dir / "RecipeNotebookList.csv",
               ["#", "Recipe[0]", "Recipe[1]", "Recipe[2]", "Recipe[3]"],
               [[0, 21, 22, 23, 24]])
    _write_csv(csv_dir / "RetainerTaskNormal.csv",
               ["#", "Item", "GatheringLog", "FishingLog",
                "Quantity[0]", "Quantity[1]", "Quantity[2]", "Quantity[3]", "Quantity[4]"],
               [[1, 200, 501, 0, 5, 7, 10, 12, 15]])
    _write_csv(csv_dir / "RetainerTask.csv",
               ["#", "VentureCost", "MaxTimemin", "Task", "ClassJobCategory", "RetainerLevel", "IsRandom"],
               [[1, 1, 60, 1, 18, 50, False]])

    base = {
        "version": 1,
        "writtenAt": "2026-12-23T18:58:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [{"container": "Crystals", "slot": 0, "itemId": 2, "quantity": 999, "hq": False}],
        "retainers": {"1": {"name": "Quill'keeper", "classJob": "BTN", "level": 64, "items": []}},
        "completedRecipes": [],
        "jobLevels": {"CRP": 60, "BTN": 64},
        "gatheredItems": [501],
        "caughtFish": [],
    }

    # 1. Unread saddlebag (older dump without saddlebagLoaded): unlocks only 1 and MUST warn.
    unread = tmp_path / "unread.json"
    unread.write_text(json.dumps(base), encoding="utf-8")
    out_unread = tmp_path / "out_unread.json"
    assert adv.run(["ventures", "--state", str(unread), "--cache-dir", str(tmp_path), "--json", str(out_unread)]) == 0
    text = capsys.readouterr().out
    payload = json.loads(out_unread.read_text(encoding="utf-8"))
    assert payload["ventures"][0]["newCheckboxes"] == 1
    assert payload["saddlebagRead"] is False
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in text

    # 2. Explicit saddlebagLoaded=False also warns.
    unread_explicit = tmp_path / "unread_explicit.json"
    unread_explicit.write_text(json.dumps(dict(base, saddlebagLoaded=False)), encoding="utf-8")
    assert adv.run(["ventures", "--state", str(unread_explicit), "--cache-dir", str(tmp_path)]) == 0
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in capsys.readouterr().out

    # 3. Read and empty (saddlebagLoaded=True, 0 saddlebag items): NO warning.
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps(dict(base, saddlebagLoaded=True)), encoding="utf-8")
    out_empty = tmp_path / "out_empty.json"
    assert adv.run(["ventures", "--state", str(empty), "--cache-dir", str(tmp_path), "--json", str(out_empty)]) == 0
    empty_text = capsys.readouterr().out
    assert json.loads(out_empty.read_text(encoding="utf-8"))["saddlebagRead"] is True
    assert "saddlebag was not read" not in empty_text
    assert "WARNING:" not in empty_text

    # 4. Read with items in SaddleBag1 (older dump without flag): unlocks 4 and NO warning.
    with_saddle = dict(base, inventory=base["inventory"] + [
        {"container": "SaddleBag1", "slot": 0, "itemId": 201, "quantity": 10, "hq": False}
    ])
    read_path = tmp_path / "read.json"
    read_path.write_text(json.dumps(with_saddle), encoding="utf-8")
    out_read = tmp_path / "out_read.json"
    assert adv.run(["ventures", "--state", str(read_path), "--cache-dir", str(tmp_path), "--json", str(out_read)]) == 0
    read_text = capsys.readouterr().out
    read_payload = json.loads(out_read.read_text(encoding="utf-8"))
    assert read_payload["ventures"][0]["newCheckboxes"] == 4
    assert read_payload["saddlebagRead"] is True
    assert "saddlebag was not read" not in read_text
