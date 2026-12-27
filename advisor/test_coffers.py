"""Offline tests for advisor/coffers.py (#12). Run with:  python -m pytest advisor"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import csv
import json
from pathlib import Path

from advisor import advisor as adv
from advisor import bagmess as bm
from advisor import coffers as cf

RDM = frozenset({"RDM"})
WHM = frozenset({"CNJ", "WHM"})
CASTERS = frozenset({"RDM", "CNJ", "WHM", "THM", "BLM"})
INT, MND = frozenset({4, 3}), frozenset({5, 3})
PRIMARY = {"RDM": 4, "WHM": 5, "CNJ": 5, "BLM": 4, "THM": 4, "CRP": 0}


def gear(iid, name, ilvl, lvl, jobs, slot="MainHand", stats=INT, **kw):
    return bm.Gear(id=iid, name=name, ilvl=ilvl, equip_level=lvl, jobs=jobs, slot=slot, stats=stats, **kw)


def make_data(*items):
    return bm.GearData(gear={g.id: g for g in items}, primary_stat=PRIMARY)


def piece(key, iid, container="ArmoryMainHand", **kw):
    return bm.Piece(key=key, item_id=iid, hq=False, container=container, **kw)


def coffer(ilvl=385, level=70, jobs=frozenset({"RDM", "WHM", "CNJ"}), contents=None, slot="MainHand", **kw):
    return cf.Coffer(id=900, name=f"White Oak Weapon Coffer (IL {ilvl})", slot=slot, level=level, ilvl=ilvl,
                     jobs=jobs, contents=contents or {}, **kw)


HELD = cf.Held(item_id=900, where="Bags")


# --------------------------------------------------------------------------
# Criterion 2: every storage counts, and better gear anywhere rules a job out
# --------------------------------------------------------------------------

def test_a_better_weapon_on_a_retainer_rules_the_job_out():
    """The 10-26 case: a White Oak weapon coffer opened on RDM, although a better RDM weapon sat on
    a retainer. The retainer piece counts, so RDM is covered and WHM gets the coffer."""
    data = make_data(gear(1, "Augmented Scaevan Magitek Hanger", 400, 70, RDM),
                     gear(2, "Old Cane", 300, 60, WHM, stats=MND))
    ps = [piece(0, 1, "RetainerPage7", owner="Kitaret"), piece(1, 2)]
    a = cf.advise(coffer(), HELD, ps, data, {"RDM": 75, "WHM": 80})
    assert a.best.job == "WHM" and a.best.replaces.item_id == 2 and a.best.gain == 85
    assert [(j, p.where) for j, _, p in a.covered] == [("RDM", "Kitaret page 7")]
    text = "\n".join(cf.format_advice(a, data))
    assert "OPEN ON WHM (80): an IL 385 weapon (IL 385) for the weapon slot, replacing Old Cane (IL 300, Armoury MainHand), +85 IL" in text
    assert "RDM (75) has Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7)" in text


def test_the_armoire_and_dresser_count_as_owned():
    data = make_data(gear(1, "Dresser Rapier", 400, 70, RDM), gear(2, "Armoire Cane", 390, 70, WHM, stats=MND))
    ps = [piece(0, 1, "GlamourDresser"), piece(1, 2, "Armoire")]
    a = cf.advise(coffer(), HELD, ps, data, {"RDM": 75, "WHM": 80})
    assert a.best is None and {j for j, _, _ in a.covered} == {"RDM", "WHM"}


def test_an_equal_item_level_is_not_an_upgrade():
    data = make_data(gear(1, "Same Rapier", 385, 70, RDM))
    a = cf.advise(coffer(jobs=RDM), HELD, [piece(0, 1, "SaddleBag1")], data, {"RDM": 75})
    assert a.best is None and a.covered[0][2].where == "Saddlebag"


def test_gear_without_the_jobs_stats_does_not_count_as_owned():
    """A stat-less glamour weapon in the dresser is not what the coffer would replace."""
    data = make_data(gear(1, "Glamour Rapier", 500, 70, RDM, stats=frozenset()), gear(2, "Real Rapier", 300, 60, RDM))
    a = cf.advise(coffer(jobs=RDM), HELD, [piece(0, 1, "GlamourDresser"), piece(1, 2)], data, {"RDM": 75})
    assert a.best.job == "RDM" and a.best.replaces.item_id == 2


# --------------------------------------------------------------------------
# Criterion 1: the job, the slot, the item level, what it replaces
# --------------------------------------------------------------------------

def test_the_biggest_gain_wins_and_the_rest_are_listed():
    data = make_data(gear(1, "Rapier", 350, 70, RDM), gear(2, "Cane", 200, 50, WHM, stats=MND),
                     gear(10, "White Oak Cane", 385, 70, WHM, stats=MND))
    a = cf.advise(coffer(contents={"WHM": 10, "CNJ": 10}), HELD, [piece(0, 1), piece(1, 2)], data,
                  {"RDM": 75, "WHM": 80})
    assert (a.best.job, a.best.gain) == ("WHM", 185)
    assert [(o.job, o.gain) for o in a.also] == [("RDM", 35)]
    text = "\n".join(cf.format_advice(a, data))
    assert "OPEN ON WHM (80): White Oak Cane (IL 385)" in text
    assert "also an upgrade for: RDM (75, +35 IL over Rapier (IL 350, Armoury MainHand))" in text


def test_a_job_with_nothing_for_the_slot_gains_the_full_item_level():
    data = make_data()
    a = cf.advise(coffer(jobs=RDM), HELD, [], data, {"RDM": 75})
    assert a.best.replaces is None and a.best.gain == 385
    assert "replacing nothing (no piece for that slot)" in cf.format_advice(a, data)[1]


def test_rings_replace_the_weaker_of_the_two_worn():
    data = make_data(gear(1, "Good Ring", 400, 70, RDM, slot="Ring"), gear(2, "Weak Ring", 300, 60, RDM, slot="Ring"))
    a = cf.advise(coffer(jobs=RDM, slot="Ring"), HELD, [piece(0, 1, "ArmoryRings"), piece(1, 2, "ArmoryRings")],
                  data, {"RDM": 75})
    assert a.best.replaces.item_id == 2 and a.best.gain == 85


def test_crafters_only_when_the_coffer_names_them():
    data = make_data()
    a = cf.advise(coffer(jobs=frozenset({"RDM", "CRP"})), HELD, [], data, {"RDM": 75, "CRP": 80})
    assert a.best.job == "RDM" and not a.also


# --------------------------------------------------------------------------
# Criterion 3: no job gains, so what to do instead
# --------------------------------------------------------------------------

def test_a_job_below_the_level_means_keep_it():
    data = make_data(gear(1, "Low Rapier", 300, 60, RDM))
    a = cf.advise(coffer(jobs=RDM), HELD, [piece(0, 1)], data, {"RDM": 61})
    assert a.best is None and a.later[0].job == "RDM"
    assert a.instead == "keep it for RDM (61 now): an upgrade once RDM reaches level 70"


def test_a_tradable_coffer_nobody_needs_is_sold_unopened():
    data = make_data(gear(1, "Rapier", 400, 70, RDM))
    a = cf.advise(coffer(jobs=RDM), HELD, [piece(0, 1)], data, {"RDM": 75})
    assert a.instead == "your call: sell it unopened on the market board (it can be traded)"
    assert "NO JOB GAINS: 1 jobs already have as good or better. Instead: your call: sell it" in cf.format_advice(a, data)[1]


def test_an_untradable_coffer_falls_back_to_desynth_vendor_or_keep():
    data = make_data(gear(1, "Rapier", 400, 70, RDM), gear(10, "Oak Rapier", 385, 70, RDM, desynth=True))
    a = cf.advise(coffer(jobs=RDM, untradable=True, contents={"RDM": 10}), HELD, [piece(0, 1)], data, {"RDM": 75})
    assert a.instead == "open it on any job and desynthesise the piece"
    data.gear[10].desynth = False
    a = cf.advise(coffer(jobs=RDM, untradable=True, price_low=12), HELD, [piece(0, 1)], data, {"RDM": 75})
    assert a.instead == "sell it to a vendor (12 gil)"
    a = cf.advise(coffer(jobs=RDM, untradable=True), HELD, [piece(0, 1)], data, {"RDM": 75})
    assert a.instead.startswith("keep it, or open it for the look")


def test_a_look_only_coffer_says_so():
    """Figmental Weapon Coffer: item level 1 pieces; the Blue Mage's carries no stats at all."""
    data = make_data(gear(10, "Figment of Showtime", 1, 1, frozenset({"BLU"}), stats=frozenset()))
    data.primary_stat["BLU"] = 4
    a = cf.advise(coffer(ilvl=1, level=1, jobs=frozenset({"BLU"}), contents={"BLU": 10}), HELD, [], data, {"BLU": 50})
    assert a.best is None and a.glamour == ["BLU"]
    assert a.instead == "your call: sell it unopened on the market board (it can be traded), or open it on the job whose look you want"
    assert "its pieces are only a look" in cf.format_advice(a, data)[1]


# --------------------------------------------------------------------------
# Reading the sheets and the dump
# --------------------------------------------------------------------------

def _write_sheet(path: Path, rows: list[dict]) -> None:
    cols = ["#", "Name", "Description", "IsUntradable", "PriceLow"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def test_load_coffers_reads_slot_level_and_contents(tmp_path):
    _write_sheet(tmp_path / "Item.csv", [
        {"#": 900, "Name": "White Oak Weapon Coffer (IL 385)", "IsUntradable": "True", "PriceLow": "0",
         "Description": "A chest.\n\nRequired level: 70. IL: 385. Weapon type determined by current job or class at time of opening."},
        {"#": 901, "Name": "Figmental Weapon Coffer", "IsUntradable": "False",
         "Description": "A chest.\n\nRequired level: 1. IL: 1. Weapon type determined by current job or class at time of opening."},
        {"#": 902, "Name": "Level 34 Weapon Coffer", "IsUntradable": "True",
         "Description": "A heavy chest containing a weapon of item level 34 or 35.\n\nWeapon type determined by current job or class at time of opening."},
        {"#": 903, "Name": "White Oak Ring Coffer (IL 385)", "IsUntradable": "True",
         "Description": "A chest.\n\nRequired level: 70. IL: 385. Ring type determined by current job or class at time of opening."},
        {"#": 904, "Name": "Chivalrous Armor Coffer (IL 290)",
         "Description": "A banded chest containing a complete set of chivalrous armor.\n\nRequired level: 70. IL: 290."},
    ])
    data = make_data(gear(1, "White Oak Cane", 385, 70, WHM, stats=MND), gear(2, "Stonegold Degen", 385, 70, RDM),
                     gear(3, "Figment of Sweetness", 1, 1, WHM, stats=MND),
                     gear(4, "Bronze Rod", 34, 32, frozenset({"THM", "BLM"})),
                     gear(5, "White Oak Ring", 385, 70, CASTERS, slot="Ring"))
    c = cf.load_coffers(tmp_path, data)
    oak = c.coffers[900]
    assert (oak.slot, oak.level, oak.ilvl, oak.untradable) == ("MainHand", 70, 385, True)
    assert oak.jobs == WHM | RDM                     # any piece at that slot, level and item level
    assert oak.contents == {"WHM": 1, "CNJ": 1}      # named only when the name matches
    assert c.coffers[901].contents == {"WHM": 3, "CNJ": 3}   # "Figmental" coffer, "Figment of ..." pieces
    lvl34 = c.coffers[902]
    assert (lvl34.level, lvl34.ilvl, lvl34.jobs) == (32, 34, frozenset({"THM", "BLM"}))
    assert c.coffers[903].slot == "Ring"
    assert c.other == {904: ("Chivalrous Armor Coffer (IL 290)", "A banded chest containing a complete set of chivalrous armor")}


def test_held_coffers_skips_market_listings_and_names_the_retainer_page():
    cdata = cf.CofferData(coffers={900: coffer()}, other={904: ("Chivalrous Armor Coffer (IL 290)", "a set")})
    state = {"inventory": [{"container": "Inventory2", "slot": 3, "itemId": 900, "quantity": 2},
                           {"container": "Inventory1", "slot": 0, "itemId": 5}],
             "retainers": {"1": {"name": "Kitaret", "items": [
                 {"container": "RetainerPage3", "slot": 1, "itemId": 900, "quantity": 1},
                 {"container": "RetainerMarket", "slot": 0, "itemId": 900, "quantity": 1},
                 {"container": "RetainerPage1", "slot": 0, "itemId": 904, "quantity": 1}]}}}
    held, fixed = cf.held_coffers(state, cdata)
    assert [(h.where, h.quantity) for h in held] == [("Bags", 2), ("Kitaret page 3", 1)]
    assert [h.where for h in fixed] == ["Kitaret page 1"]


def test_run_coffers_end_to_end(tmp_path, monkeypatch, capsys):
    data = make_data(gear(1, "Augmented Scaevan Magitek Hanger", 400, 70, RDM), gear(2, "Old Cane", 300, 60, WHM, stats=MND))
    cdata = cf.CofferData(coffers={900: coffer()})
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda cache_dir, refresh=False, game_version=None: tmp_path)
    monkeypatch.setattr(bm, "load_gear", lambda csv_dir: data)
    monkeypatch.setattr(cf, "load_coffers", lambda csv_dir, d: cdata)
    state = {"writtenAt": "2026-10-31T13:00:00Z", "character": {"name": "Fixture Character", "world": "Gilgamesh"},
             "jobLevels": {"RDM": 75, "WHM": 80, "CNJ": 80},
             "inventory": [{"container": "Inventory1", "slot": 0, "itemId": 900, "quantity": 1},
                           {"container": "ArmoryMainHand", "slot": 0, "itemId": 2}],
             "retainers": {"1": {"name": "Kitaret", "items": [{"container": "RetainerPage7", "slot": 0, "itemId": 1}]}}}
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    out_json = tmp_path / "out.json"
    assert adv.run(["coffers", "--state", str(path), "--json", str(out_json)]) == 0
    text = capsys.readouterr().out
    assert "searched for what each job owns: equipped, armoury chest, bags, 1 retainers" in text
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in text
    assert "== Gear coffers (1) ==" in text and "OPEN ON WHM (80)" in text
    rows = json.loads(out_json.read_text())["coffers"]
    assert rows[0]["openOn"]["job"] == "WHM" and rows[0]["covered"][0]["job"] == "RDM"
    # TOF-30: --no-table writes the JSON and prints nothing
    out_json.unlink()
    assert adv.run(["coffers", "--state", str(path), "--json", str(out_json), "--no-table"]) == 0
    assert capsys.readouterr().out == ""
    assert json.loads(out_json.read_text())["coffers"] == rows


# --------------------------------------------------------------------------
# #52: a price on sell-unopened lines, and the deciding job always named
# --------------------------------------------------------------------------

NOW = cf.datetime(2026, 11, 3, 20, 0, tzinfo=cf.timezone.utc)
NOW_MS = NOW.timestamp() * 1000


def figmental_entry(listing=True):
    """Shaped like Universalis's aggregated answer for the Figmental Weapon Coffer on Gilgamesh (id 63)."""
    nq = {"recentPurchase": {"world": {"price": 3074000, "timestamp": NOW_MS - 3 * 86400_000}},
          "averageSalePrice": {"world": {"price": 3078097.3}}}
    if listing:
        nq["minListing"] = {"world": {"price": 3079855}, "dc": {"price": 3059998, "worldId": 40}}
    return {"itemId": 45070, "nq": nq, "hq": {},
            "worldUploadTimes": [{"worldId": 63, "timestamp": NOW_MS - 12 * 60_000},
                                 {"worldId": 40, "timestamp": NOW_MS - 30 * 60_000}]}


def test_price_text_gives_the_lowest_listing_and_its_age():
    assert cf.price_text(figmental_entry(), "Gilgamesh", 63, NOW) == "lowest listing 3,079,855 gil on Gilgamesh, 12 min old"


def test_price_text_appends_sub_100m_outlier_note():
    """Sub-100M outlier listings keep lowest listing and append the outlier marketNote."""
    entry = figmental_entry()
    entry["nq"]["minListing"]["world"]["price"] = 1_000_000
    entry["nq"]["averageSalePrice"]["world"]["price"] = 1451.3
    assert cf.price_text(entry, "Gilgamesh", 63, NOW) == (
        "lowest listing 1,000,000 gil on Gilgamesh, 12 min old; outlier listing (689x world sales average 1,451)")


def test_price_text_falls_back_to_the_last_sale_then_says_there_is_none():
    assert cf.price_text(figmental_entry(listing=False), "Gilgamesh", 63, NOW) == \
        "nothing listed on Gilgamesh; last sold for 3,074,000 gil on Gilgamesh, 3 days old"
    assert cf.price_text(None, "Gilgamesh", 63, NOW) == "no price on Gilgamesh: Universalis has no listing or sale there"


def test_price_text_names_a_wider_listing_and_an_unknown_age():
    entry = figmental_entry()
    del entry["nq"]["minListing"]["world"]
    assert cf.price_text(entry, "Gilgamesh", 63, NOW) == "lowest listing 3,059,998 gil on the data center, 30 min old"
    assert cf.price_text(figmental_entry(), "Gilgamesh", None, NOW).endswith("age unknown")


def test_a_sell_unopened_line_carries_the_price():
    data = make_data(gear(1, "Rapier", 400, 70, RDM))
    a = cf.advise(coffer(jobs=RDM), cf.Held(item_id=900, where="Bags", quantity=2), [piece(0, 1)], data, {"RDM": 75})
    a.price = "lowest listing 3,079,855 gil on Gilgamesh, 12 min old"
    line = cf.format_advice(a, data)[1]
    assert line.endswith("Instead: your call: sell it unopened on the market board (it can be traded). "
                         "Market price each: lowest listing 3,079,855 gil on Gilgamesh, 12 min old")
    a.price = ""
    assert cf.format_advice(a, data)[1].endswith("Market price each: not looked up (--no-market)")


def test_other_advice_carries_no_price():
    data = make_data(gear(1, "Rapier", 400, 70, RDM))
    a = cf.advise(coffer(jobs=RDM, untradable=True, price_low=12), HELD, [piece(0, 1)], data, {"RDM": 75})
    assert "Market price" not in cf.format_advice(a, data)[1]


def test_a_job_covered_only_out_of_sight_is_always_named():
    """The 10-26 case without --all-jobs: four higher jobs are covered from the armoury, and RDM (61)
    only by the Hanger on Kitaret. RDM is named first, with where the piece is."""
    jobs = ["BLM", "WHM", "SCH", "AST"]
    items = [gear(10 + n, f"{j} Rod", 400, 70, frozenset({j}), stats=MND if j in ("WHM", "AST") else INT)
             for n, j in enumerate(jobs)]
    items.append(gear(1, "Augmented Scaevan Magitek Hanger", 400, 60, RDM))
    data = make_data(*items)
    data.primary_stat.update({"SCH": 4, "AST": 5})
    ps = [piece(n, 10 + n) for n in range(len(jobs))] + [piece(9, 1, "RetainerPage7", owner="Kitaret")]
    levels = {"BLM": 90, "WHM": 90, "SCH": 90, "AST": 90, "RDM": 61}
    a = cf.advise(coffer(level=60, jobs=frozenset(levels)), HELD, ps, data, levels)
    assert a.best is None and a.elsewhere == {"RDM"}
    covered = cf.format_advice(a, data)[-1]
    assert covered.startswith("  already covered: RDM (61) has Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7); ")
    assert covered.endswith("; and 2 more")


def test_an_armoury_piece_that_also_covers_the_job_does_not_pin_it():
    data = make_data(gear(1, "Retainer Rapier", 420, 70, RDM), gear(2, "Armoury Rapier", 390, 70, RDM))
    ps = [piece(0, 1, "RetainerPage1", owner="Kitaret"), piece(1, 2)]
    a = cf.advise(coffer(jobs=RDM), HELD, ps, data, {"RDM": 75})
    assert a.covered and not a.elsewhere


def _sell_state(tmp_path, monkeypatch):
    data = make_data(gear(1, "Augmented Scaevan Magitek Hanger", 400, 70, RDM))
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda cache_dir, refresh=False, game_version=None: tmp_path)
    monkeypatch.setattr(bm, "load_gear", lambda csv_dir: data)
    monkeypatch.setattr(cf, "load_coffers", lambda csv_dir, d: cf.CofferData(coffers={900: coffer(jobs=RDM)}))
    state = {"writtenAt": "2026-11-03T19:50:00Z", "character": {"name": "Fixture Character", "world": "Gilgamesh"},
             "jobLevels": {"RDM": 61},
             "inventory": [{"container": "Inventory1", "slot": 0, "itemId": 900, "quantity": 1}],
             "retainers": {"1": {"name": "Kitaret", "items": [{"container": "RetainerPage7", "slot": 0, "itemId": 1}]}}}
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


def test_run_coffers_prices_sell_unopened_coffers_on_the_characters_world(tmp_path, monkeypatch, capsys):
    path = _sell_state(tmp_path, monkeypatch)
    asked = []
    monkeypatch.setattr(adv, "get_market", lambda cache_dir, scope, ids: asked.append((scope, list(ids))) or
                        {900: figmental_entry()})
    monkeypatch.setattr(adv, "get_world_ids", lambda cache_dir: {"gilgamesh": 63})
    out_json = tmp_path / "out.json"
    assert adv.run(["coffers", "--state", str(path), "--cache-dir", str(tmp_path), "--json", str(out_json)]) == 0
    text = capsys.readouterr().out
    assert asked == [("Gilgamesh", [900])]
    assert "Market price: lowest listing 3,079,855 gil on Gilgamesh, " in text
    assert "already covered: RDM (61) has Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7)" in text
    row = json.loads(out_json.read_text())["coffers"][0]
    assert row["price"].startswith("lowest listing 3,079,855 gil") and row["covered"][0]["onlyElsewhere"] is True


def test_run_coffers_says_when_no_price_can_be_fetched(tmp_path, monkeypatch, capsys):
    path = _sell_state(tmp_path, monkeypatch)

    def down(cache_dir, scope, ids):
        raise RuntimeError("Universalis aggregated returned HTTP 503")
    monkeypatch.setattr(adv, "get_market", down)
    assert adv.run(["coffers", "--state", str(path), "--cache-dir", str(tmp_path)]) == 0
    assert "Market price: could not be fetched from Universalis (Universalis aggregated returned HTTP 503)" in capsys.readouterr().out


def test_header_lines_formats_storage_ages_in_minutes_hours_and_days():
    """#5: coffers header uses the same minute/hour/day age formatting as bagmess."""
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc)
    state = {
        "writtenAt": now.isoformat(),
        "armoire": {"seenAt": (now - timedelta(hours=1)).isoformat(), "complete": True, "items": []},
        "glamourDresser": {"seenAt": (now - timedelta(days=1)).isoformat(), "items": []},
    }
    lines = cf.header_lines(state, now=now)
    assert "armoire (as of 1 hour ago), glamour dresser (as of 1 day ago)" in lines[1]

    state["armoire"]["seenAt"] = (now - timedelta(minutes=45)).isoformat()
    state["glamourDresser"]["seenAt"] = (now - timedelta(hours=5)).isoformat()
    lines = cf.header_lines(state, now=now)
    assert "armoire (as of 45 min ago), glamour dresser (as of 5 hours ago)" in lines[1]


def test_coffers_warns_when_saddlebag_not_read_and_stays_quiet_when_read_empty(tmp_path, monkeypatch, capsys):
    """When the saddlebag was not opened this session, coffers must not claim it searched the
    saddlebag or found no coffers there; a saddlebag that was read and is empty must not warn."""
    from datetime import datetime, timezone
    now = datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc)
    data = make_data(gear(10, "Figment of Sweetness", 1, 1, WHM, stats=frozenset()))
    figmental = cf.Coffer(id=901, name="Figmental Weapon Coffer", slot="MainHand", level=1, ilvl=1,
                          jobs=WHM, contents={"WHM": 10})
    cdata = cf.CofferData(coffers={901: figmental})
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda cache_dir, refresh=False, game_version=None: tmp_path)
    monkeypatch.setattr(bm, "load_gear", lambda csv_dir: data)
    monkeypatch.setattr(cf, "load_coffers", lambda csv_dir, d: cdata)

    base = {
        "writtenAt": now.isoformat(),
        "character": {"name": "Fixture Character", "world": "Gilgamesh"},
        "jobLevels": {"WHM": 100},
        "inventory": [{"container": "Inventory1", "slot": 0, "itemId": 1, "quantity": 1}],
        "retainers": {"1": {"name": "Kitaret", "items": []}},
    }

    # 1. Older plugin dump with no saddlebag entries (saddlebag never opened this session).
    unread_path = tmp_path / "unread.json"
    unread_path.write_text(json.dumps(base), encoding="utf-8")
    out_json = tmp_path / "unread_out.json"
    assert adv.run(["coffers", "--state", str(unread_path), "--no-market", "--json", str(out_json)]) == 0
    text = capsys.readouterr().out
    assert "bags, saddlebag," not in text
    assert "searched for what each job owns: equipped, armoury chest, bags, 1 retainers" in text
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in text
    assert "in the bags, saddlebag or retainers" not in text
    assert "no unopened gear coffers in the bags or retainers (saddlebag was not read; open it once in game)" in text
    assert json.loads(out_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is False

    # 2. Explicit saddlebagLoaded=False also warns.
    hdr_false = cf.header_lines(dict(base, saddlebagLoaded=False), now=now)
    assert any("WARNING: saddlebag was not read" in ln for ln in hdr_false)
    assert "saddlebag" not in hdr_false[1]

    # 3. Saddlebag was read and is empty: no warning, and header says it searched the saddlebag.
    empty_state = dict(base, saddlebagLoaded=True)
    hdr_empty = cf.header_lines(empty_state, now=now)
    assert "bags, saddlebag, 1 retainers" in hdr_empty[1]
    assert not any("WARNING:" in ln for ln in hdr_empty)
    empty_path = tmp_path / "empty.json"
    empty_path.write_text(json.dumps(empty_state), encoding="utf-8")
    empty_json = tmp_path / "empty_out.json"
    assert adv.run(["coffers", "--state", str(empty_path), "--no-market", "--json", str(empty_json)]) == 0
    empty_text = capsys.readouterr().out
    assert "WARNING: saddlebag was not read" not in empty_text
    assert "no unopened gear coffers in the bags, saddlebag or retainers" in empty_text
    assert json.loads(empty_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is True

    # 4. Older plugin dump with the Figmental Weapon Coffer in SaddleBag1: found, no warning.
    with_coffer = dict(base, inventory=base["inventory"] + [
        {"container": "SaddleBag1", "slot": 0, "itemId": 901, "quantity": 1}
    ])
    found_path = tmp_path / "found.json"
    found_path.write_text(json.dumps(with_coffer), encoding="utf-8")
    assert adv.run(["coffers", "--state", str(found_path), "--no-market"]) == 0
    found_text = capsys.readouterr().out
    assert "Figmental Weapon Coffer (Saddlebag)" in found_text
    assert "bags, saddlebag, 1 retainers" in found_text
    assert "saddlebag was not read" not in found_text
