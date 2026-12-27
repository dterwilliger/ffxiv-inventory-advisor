"""Offline tests for the stored copy of the parsed sheets and the one-run answer. Run with:
python -m pytest advisor

Intent: a Refresh or a Keep, Yes or No press is quick, and gives the same advice as before. The
parsed sheets are stored for that, and a changed sheet is never served from the old copy.
"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import json
import pickle
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import bagmess as bm
from advisor.test_advisor import _state_41, cache_dir, net  # noqa: F401  (fixtures)
from advisor.test_bagmess import sheets  # noqa: F401  (fixture)


def _rename(sheet: Path, old: str, new: str) -> None:
    text = sheet.read_text(encoding="utf-8")
    assert old in text
    sheet.write_text(text.replace(old, new), encoding="utf-8")


def _names(data: adv.StaticData) -> list[str]:
    return [item.name for item in data.items.values()]


def _ordered(data) -> list:
    """Dict order reaches the output, and dict equality ignores it."""
    return [list(value) for value in vars(data).values() if isinstance(value, dict)]


def test_the_stored_copy_reads_back_as_the_same_data(cache_dir, sheets):
    for load, csv_dir, stored in ((adv.load_static, cache_dir / "csv", cache_dir / "static.pickle"),
                                  (bm.load_gear, sheets, sheets.parent / "gear.pickle")):
        parsed = load(csv_dir)
        assert stored.is_file()
        again = load(csv_dir)
        assert again == parsed and _ordered(again) == _ordered(parsed)


def test_a_changed_sheet_is_never_served_from_the_old_copy(cache_dir, sheets):
    adv.load_static(cache_dir / "csv")
    _rename(cache_dir / "csv" / "Item.csv", "Spoiled Tonic", "Fresh Tonic")
    names = _names(adv.load_static(cache_dir / "csv"))
    assert "Fresh Tonic" in names and "Spoiled Tonic" not in names

    bm.load_gear(sheets)
    _rename(sheets / "Cabinet.csv", "102", "101")
    assert bm.load_gear(sheets).armoire == {101}


def _plant(stored: Path) -> None:
    """A stored copy that differs from the sheets, so which of the two was read shows."""
    stamp, (items, *rest) = pickle.loads(stored.read_bytes())
    iid = next(iter(items))
    name_field = 1
    items[iid] = (*items[iid][:name_field], "Only In The Copy", *items[iid][name_field + 1:])
    stored.write_bytes(pickle.dumps((stamp, (items, *rest))))


@pytest.mark.parametrize("change", ["advisor version", "parser source", "game version", "patch day, sheet unchanged"])
def test_a_new_version_parses_the_sheets_again(cache_dir, tmp_path, monkeypatch, change):
    csv_dir = cache_dir / "csv"
    source = tmp_path / "installed_advisor.py"
    source.write_bytes(Path(adv.__file__).read_bytes())
    monkeypatch.setattr(adv, "__file__", str(source))
    versions = csv_dir / adv.SHEET_VERSIONS_FILE
    versions.write_text(json.dumps({"Item": "2026.01.01"}), encoding="utf-8")
    adv.load_static(csv_dir)
    _plant(cache_dir / "static.pickle")
    # A second copy of the same build, written at another time, reads the same stored parse.
    second = tmp_path / "second_install.py"
    second.write_bytes(source.read_bytes())
    monkeypatch.setattr(adv, "__file__", str(second))
    assert "Only In The Copy" in _names(adv.load_static(csv_dir))
    if change == "advisor version":
        monkeypatch.setattr(adv, "VERSION", "99.0.0.0")
    elif change == "parser source":
        second.write_bytes(source.read_bytes() + b"\n# another parser\n")
    elif change == "game version":
        versions.write_text(json.dumps({"Item": "2026.02.02"}), encoding="utf-8")
    else:
        versions.write_text(json.dumps({"Item": "2026.01.01", "_recheck": {"Item": {"target": "2026.02.02"}}}),
                            encoding="utf-8")
    assert "Only In The Copy" not in _names(adv.load_static(csv_dir))


@pytest.mark.parametrize("damage", [lambda b: b"", lambda b: b[: len(b) // 2], lambda b: b"not a pickle",
                                    lambda b: pickle.dumps(("other", "layout"))])
def test_a_copy_that_cannot_be_read_is_parsed_again_and_replaced(cache_dir, damage):
    stored = cache_dir / "static.pickle"
    parsed = adv.load_static(cache_dir / "csv")
    stored.write_bytes(damage(stored.read_bytes()))
    assert adv.load_static(cache_dir / "csv") == parsed
    _, plain = pickle.loads(stored.read_bytes())
    assert adv._static_from_plain(plain) == parsed
    assert not list(cache_dir.glob("*.tmp"))


def test_a_copy_that_cannot_be_written_does_not_stop_the_run(cache_dir):
    (cache_dir / "static.pickle").mkdir()
    assert "Spoiled Tonic" in _names(adv.load_static(cache_dir / "csv"))
    assert not list(cache_dir.glob("*.tmp"))


def _verdicts(tmp_path: Path, cache_dir: Path, *answer: str) -> tuple[int, Path]:
    out = tmp_path / "verdicts.json"
    rc = adv.run(["verdicts", "--state", str(_state_41(tmp_path)), "--out", str(out), "--cache-dir", str(cache_dir),
                  "--keep-file", str(tmp_path / "keep.json"), "--no-market", "--no-table",
                  *(["--answer", *answer] if answer else [])])
    return rc, out


def _actions(out: Path) -> dict[str, str]:
    return {v["name"]: v["action"] for v in json.loads(out.read_text(encoding="utf-8"))["verdicts"].values()}


def test_an_answer_is_saved_and_the_advice_written_in_one_run(cache_dir, net, tmp_path, capsys):
    rc, out = _verdicts(tmp_path, cache_dir)
    assert rc == 0 and _actions(out)["Spoiled Tonic"] != "KEEP"
    rc, out = _verdicts(tmp_path, cache_dir, "cleanup", "keep", "Spoiled Tonic")
    assert rc == 0 and _actions(out)["Spoiled Tonic"] == "KEEP"
    rc, out = _verdicts(tmp_path, cache_dir, "cleanup", "unkeep", "Spoiled Tonic")
    assert rc == 0 and _actions(out)["Spoiled Tonic"] != "KEEP"
    assert capsys.readouterr().out == ""   # --no-table covers the answer's own line too


@pytest.mark.parametrize("answer, keep_text", [
    (["cleanup", "keep", "no such item"], None),
    (["cleanup", "keep", "Spoiled Tonic"], "{broken"),
    (["cleanup", "keep"], None),
    (["plan", "keep", "Spoiled Tonic"], None),
])
def test_an_answer_that_cannot_be_saved_writes_no_advice(cache_dir, net, tmp_path, capsys, answer, keep_text):
    if keep_text:
        (tmp_path / "keep.json").write_text(keep_text, encoding="utf-8")
    rc, out = _verdicts(tmp_path, cache_dir, *answer)
    assert rc != 0 and not out.exists()
    assert "answer not saved" in capsys.readouterr().err   # the plugin reads these words


def test_a_look_answer_reaches_the_advice_of_the_same_run(sheets, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(adv, "ensure_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(adv, "load_static", lambda *a, **k: adv.StaticData(items={}, recipes={}, uses={}, craftable={}))
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"jobLevels": {"GLA": 50, "PLD": 50}, "completedRecipes": [], "inventory": [
        {"container": "Inventory1", "slot": 0, "itemId": 100, "quantity": 1},
        {"container": "Inventory1", "slot": 1, "itemId": 101, "quantity": 1}]}), encoding="utf-8")
    answers, out = tmp_path / "glamour.json", tmp_path / "verdicts.json"
    rc = adv.run(["verdicts", "--state", str(state), "--out", str(out), "--answers", str(answers), "--no-market",
                  "--no-shops", "--no-table", "--answer", "bagmess", "glamour", "yes", "Old Helm"])
    assert rc == 0 and bm.load_answers(answers)["yes"] == {100}
    assert json.loads(out.read_text(encoding="utf-8"))["verdicts"]["100:nq"]["action"] == "DRESSER"
