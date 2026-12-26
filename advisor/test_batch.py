"""Offline tests for advisor/batch.py (Refs #12)."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json
from pathlib import Path

from advisor import advisor as adv
from advisor import batch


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
                   [200, "Copper Ore", 48, 5, 1, 1, 2, False, 0],
                   [201, "Copper Ingot", 49, 5, 1, 2, 10, False, 0],
                   [202, "Copper Knife", 1, 5, 5, 10, 50, False, 1],
                   [203, "Copper Rivets", 49, 5, 10, 5, 25, False, 0],
                   [204, "Maple Log", 53, 5, 1, 1, 2, False, 0],
                   [205, "Maple Lumber", 53, 5, 1, 2, 10, False, 0],
               ])
    _write_csv(csv_dir / "CraftType.csv", ["#", "Name"], [
        [0, "Woodworking"],
        [1, "Smithing"],
    ])
    _write_csv(csv_dir / "RecipeLevelTable.csv", ["#", "ClassJobLevel", "Stars"], [
        [1, 1, 0],
        [5, 5, 0],
        [10, 10, 0],
    ])
    _write_csv(csv_dir / "SecretRecipeBook.csv", ["#", "Name"], [[0, ""]])
    _write_csv(csv_dir / "ItemUICategory.csv", ["#", "Name", "OrderMajor", "OrderMinor"], [
        [1, "Tool", 1, 1],
        [48, "Stone", 1, 2],
        [49, "Metal", 1, 3],
        [53, "Lumber", 1, 4],
        [59, "Crystal", 0, 0],
    ])
    _write_csv(csv_dir / "ItemSortCategory.csv", ["#", "Param"], [[0, 0], [5, 5]])

    # Recipes:
    # 1: Copper Ingot (BSM 1) <- Copper Ore x3 + Fire Shard x1 (already completed)
    # 2: Copper Knife (BSM 5) <- Copper Ingot x1 + Fire Shard x1 (sub-crafts Ingot!)
    # 3: Copper Rivets (BSM 10) <- Copper Ingot x2 + Fire Shard x1 (contests Copper Ore!)
    # 4: Maple Lumber (CRP 1) <- Maple Log x3 + Fire Shard x1
    _write_csv(csv_dir / "Recipe.csv",
               ["#", "CraftType", "RecipeLevelTable", "ItemResult", "AmountResult",
                "Ingredient[0]", "AmountIngredient[0]",
                "Ingredient[1]", "AmountIngredient[1]",
                "SecretRecipeBook", "Quest"],
               [
                   [1, 1, 1, 201, 1, 200, 3, 2, 1, 0, 0],
                   [2, 1, 5, 202, 1, 201, 1, 2, 1, 0, 0],
                   [3, 1, 10, 203, 1, 201, 2, 2, 1, 0, 0],
                   [4, 0, 1, 205, 1, 204, 3, 2, 1, 0, 0],
               ])
    _write_csv(csv_dir / "RecipeNotebookList.csv",
               ["#", "Recipe[0]", "Recipe[1]", "Recipe[2]", "Recipe[3]"],
               [[0, 1, 2, 3, 4]])


def _make_state(tmp_path: Path, **extra) -> Path:
    state = {
        "version": 1,
        "writtenAt": "2026-11-30T12:00:00Z",
        "character": {"name": "Fixture Character", "world": "Adamantoise", "contentId": "0"},
        "inventory": [
            {"container": "Inventory1", "slot": 0, "itemId": 204, "quantity": 3, "hq": False},
            {"container": "Crystals", "slot": 0, "itemId": 2, "quantity": 50, "hq": False},
        ],
        "retainers": {
            "1": {
                "name": "Ironkeeper",
                "items": [
                    {"container": "RetainerPage1", "slot": 0, "itemId": 200, "quantity": 6, "hq": False},
                ],
            },
        },
        "completedRecipes": [1],
        "jobLevels": {"BSM": 20, "CRP": 20},
    }
    state.update(extra)
    p = tmp_path / "state.json"
    p.write_text(json.dumps(state), encoding="utf-8")
    return p


def test_batch_subcraft_and_contested_ingredients(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    state_path = _make_state(tmp_path)
    inv = adv.load_state(state_path)
    data = adv.load_static(tmp_path / "csv")

    res = batch.compute_batch(inv, data)
    # 6 Copper Ore = 2 Ingots total -> Copper Knife (needs 1 Ingot = 3 Ore) succeeds;
    # Copper Rivets (needs 2 Ingots = 6 Ore) cannot also fit after Knife uses 3 Ore.
    # Maple Lumber (3 Maple Log in bag) succeeds.
    craft_names = [c["item"] for c in res["crafts"]]
    assert craft_names == ["Maple Lumber", "Copper Knife"]
    assert len(res["subcrafts"]) == 1
    assert res["subcrafts"][0]["itemId"] == 201
    assert res["subcrafts"][0]["count"] == 1
    # Pull list only pulls Copper Ore x3 from Ironkeeper (Maple Log is already in Bags)
    assert list(res["pulls"].keys()) == ["Ironkeeper"]
    assert res["pulls"]["Ironkeeper"][0]["item"] == "Copper Ore"
    assert res["pulls"]["Ironkeeper"][0]["quantity"] == 3


def test_batch_job_and_level_filters(tmp_path: Path, capsys):
    _make_mini_sheets(tmp_path / "csv")
    state_path = _make_state(tmp_path)
    out_json = tmp_path / "batch.json"
    rc = adv.run([
        "batch",
        "--state", str(state_path),
        "--cache-dir", str(tmp_path),
        "--job", "BSM",
        "--levels", "1-10",
        "--no-positions",
        "--json", str(out_json),
    ])
    assert rc == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["craftableCount"] == 1
    assert payload["meta"]["mode"] == "batch"   # TOF-30
    assert payload["crafts"][0]["item"] == "Copper Knife"
    assert "Copper Knife" in capsys.readouterr().out


def test_batch_crystal_gating(tmp_path: Path):
    _make_mini_sheets(tmp_path / "csv")
    # Zero crystals -> nothing craftable
    state_path = _make_state(
        tmp_path,
        inventory=[{"container": "Inventory1", "slot": 0, "itemId": 204, "quantity": 3, "hq": False}],
    )
    inv = adv.load_state(state_path)
    data = adv.load_static(tmp_path / "csv")
    res = batch.compute_batch(inv, data)
    assert res["craftableCount"] == 0


def test_batch_warns_when_saddlebag_not_read_and_not_when_read_empty(tmp_path: Path, capsys):
    """batch pulls crafting stock from the saddlebag, so unread dumps must warn and read-empty must not."""
    _make_mini_sheets(tmp_path / "csv")
    unread_path = _make_state(tmp_path)
    out_unread = tmp_path / "unread.json"
    assert adv.run(["batch", "--state", str(unread_path), "--cache-dir", str(tmp_path),
                    "--no-positions", "--json", str(out_unread)]) == 0
    unread_text = capsys.readouterr().out
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in unread_text
    assert json.loads(out_unread.read_text(encoding="utf-8"))["saddlebagRead"] is False

    empty_path = _make_state(tmp_path, saddlebagLoaded=True)
    out_empty = tmp_path / "empty.json"
    assert adv.run(["batch", "--state", str(empty_path), "--cache-dir", str(tmp_path),
                    "--no-positions", "--json", str(out_empty)]) == 0
    empty_text = capsys.readouterr().out
    assert "saddlebag was not read" not in empty_text
    assert "WARNING:" not in empty_text
    assert json.loads(out_empty.read_text(encoding="utf-8"))["saddlebagRead"] is True

    read_path = _make_state(
        tmp_path,
        inventory=[
            {"container": "Inventory1", "slot": 0, "itemId": 204, "quantity": 3, "hq": False},
            {"container": "Crystals", "slot": 0, "itemId": 2, "quantity": 50, "hq": False},
            {"container": "SaddleBag1", "slot": 0, "itemId": 200, "quantity": 3, "hq": False},
        ],
    )
    out_read = tmp_path / "read.json"
    assert adv.run(["batch", "--state", str(read_path), "--cache-dir", str(tmp_path),
                    "--no-positions", "--json", str(out_read)]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out
    assert json.loads(out_read.read_text(encoding="utf-8"))["saddlebagRead"] is True
