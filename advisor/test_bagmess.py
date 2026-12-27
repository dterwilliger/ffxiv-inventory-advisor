"""Offline tests for advisor/bagmess.py (#33). Run with:  python -m pytest advisor"""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import csv
import json
from pathlib import Path

import pytest

from advisor import advisor as adv
from advisor import bagmess as bm

TANKS = frozenset({"GLA", "PLD", "MRD", "WAR"})
HEALERS = frozenset({"CNJ", "WHM", "SCH"})
ALL = frozenset({"GLA", "PLD", "MRD", "WAR", "CNJ", "WHM", "SCH", "CRP", "BSM", "MIN"})
PRIMARY = {"GLA": 1, "PLD": 1, "MRD": 1, "WAR": 1, "CNJ": 5, "WHM": 5, "SCH": 5, "CRP": 0, "BSM": 0, "MIN": 0}
STR, MND, CRAFT = frozenset({1, 3}), frozenset({5, 3}), frozenset({70, 71, 11})


def gear(iid, name, ilvl, lvl, jobs, slot="Head", stats=STR, **kw):
    return bm.Gear(id=iid, name=name, ilvl=ilvl, equip_level=lvl, jobs=jobs, slot=slot, stats=stats, **kw)


def make_data(*items, armoire=(), seals=None):
    return bm.GearData(gear={g.id: g for g in items}, armoire=set(armoire),
                       seals=seals if seals is not None else {i: i * 10 for i in range(1, 700)},
                       primary_stat=PRIMARY)


def piece(key, iid, container="ArmoryHead", hq=False, **kw):
    return bm.Piece(key=key, item_id=iid, hq=hq, container=container, **kw)


def run(pieces, data, levels, gearsets=(), answers=None, window=None, **kw):
    verdicts, updates = bm.decide(pieces, data, levels, list(gearsets), answers, window=window, **kw)
    return {v.piece.key: v for v in verdicts}, updates


# --------------------------------------------------------------------------
# B: best
# --------------------------------------------------------------------------

def test_best_now_is_kept_and_the_outclassed_piece_moves_on():
    data = make_data(gear(1, "Old Helm", 40, 40, TANKS, desynth=True, repair_job="ARM"),
                     gear(2, "New Helm", 50, 50, TANKS))
    v, _ = run([piece(0, 1), piece(1, 2)], data, {"PLD": 55, "ARM": 30})
    assert v[1].action == bm.KEEP and "best for PLD 55" in v[1].why
    assert v[0].action == bm.DESYNTH
    assert "New Helm (IL 50, Armoury Head) beats it for PLD 55" in v[0].trace[0][2]


def test_best_soon_is_kept_inside_the_window_only():
    data = make_data(gear(1, "Now Helm", 40, 40, TANKS),
                     gear(2, "Soon Helm", 60, 58, TANKS),
                     gear(3, "Later Helm", 70, 70, TANKS))
    ps = [piece(0, 1), piece(1, 2), piece(2, 3)]
    v, _ = run(ps, data, {"PLD": 55}, window=5)
    assert v[0].action == bm.KEEP
    assert v[1].action == bm.KEEP and "best soon: PLD at 58" in v[1].why
    assert v[2].action != bm.KEEP
    assert "PLD 55 cannot wear it until level 70, past the level 60 lookahead" in v[2].trace[0][2]
    v, _ = run(ps, data, {"PLD": 55})     # default: every level up to 100, so the level 70 helm stays too
    assert v[2].action == bm.KEEP and "best soon: PLD at 70" in v[2].why


def test_not_best_names_the_piece_that_beats_it_later_and_where_it_is():
    """Daniel's Stonegold Degen HQ (#11): Red Mage 61, IL 385 for level 70. The reason was "cannot
    wear it until level 70", but an IL 400 hanger on a retainer beats it at 70."""
    data = make_data(gear(1, "Stonegold Degen", 385, 70, TANKS, slot="MainHand"),
                     gear(2, "Augmented Scaevan Magitek Hanger", 400, 70, TANKS, slot="MainHand"))
    data.gear[2].values = {1: 200}
    data.gear[1].values = {1: 150}
    ps = [piece(0, 1, "Inventory1", hq=True), piece(1, 2, "RetainerPage7", owner="Kitaret")]
    v, _ = run(ps, data, {"PLD": 61})
    assert v[1].action == bm.KEEP and "best soon: PLD at 70" in v[1].why
    why = v[0].trace[0][2]
    assert "Augmented Scaevan Magitek Hanger (IL 400, Kitaret page 7) beats it for PLD at 70" in why
    assert "cannot wear" not in why


def test_not_best_later_names_the_other_copy():
    data = make_data(gear(1, "Later Helm", 70, 70, TANKS))
    v, _ = run([piece(0, 1, "ArmoryHead"), piece(1, 1, "SaddleBag1")], data, {"PLD": 55})
    assert v[0].action == bm.KEEP
    assert "PLD at 70 already keeps another copy (Armoury Head)" in v[1].trace[0][2]


def test_retainer_pieces_name_the_page():
    assert piece(0, 1, "RetainerPage3", owner="Kitaret").where == "Kitaret page 3"
    assert piece(0, 1, "RetainerPage3", owner="Kitaret").group == "Kitaret"


def test_a_piece_best_for_one_job_is_kept_even_when_another_job_outgrew_it():
    data = make_data(gear(1, "Shared Helm", 40, 40, TANKS),
                     gear(2, "Warrior Helm", 60, 60, frozenset({"MRD", "WAR"})))
    v, _ = run([piece(0, 1), piece(1, 2)], data, {"PLD": 45, "WAR": 60})
    assert v[0].action == bm.KEEP and "PLD 45" in v[0].why


def test_all_classes_gear_only_counts_for_jobs_its_stats_suit():
    """Old accessories are "All Classes"; a strength choker is not best for a healer or a crafter."""
    data = make_data(gear(1, "Choker of Fending", 100, 50, ALL, slot="Neck", stats=STR),
                     gear(2, "Choker of Healing", 60, 50, ALL, slot="Neck", stats=MND),
                     gear(3, "Crafter's Choker", 40, 40, ALL, slot="Neck", stats=CRAFT))
    v, _ = run([piece(0, 1, "ArmoryNeck"), piece(1, 2, "ArmoryNeck"), piece(2, 3, "ArmoryNeck")],
               data, {"PLD": 50, "WHM": 50, "CRP": 50})
    assert v[0].why == "best for PLD 50"
    assert v[1].why == "best for WHM 50"
    assert v[2].why == "best for CRP 50"


def test_a_job_with_nothing_that_suits_it_keeps_what_its_gearset_wears():
    """A second player's Astrologian wears Wolf Earrings, which carry only a crafting stat (#33)."""
    data = make_data(gear(1, "Wolf Earrings", 35, 35, ALL, slot="Ears", stats=frozenset({11})),
                     gear(2, "Gathering Earrings", 40, 35, ALL, slot="Ears", stats=frozenset({72})))
    gearsets = [{"id": 0, "name": "Scholar", "classJob": "SCH", "items": [{"slot": "Ears", "itemId": 1, "hq": False}]}]
    v, updates = run([piece(0, 1, "ArmoryEar"), piece(1, 2, "ArmoryEar")], data, {"SCH": 35}, gearsets)
    assert v[0].action == bm.KEEP and v[0].why == "best for SCH 35"
    assert v[1].action != bm.KEEP      # not in the gearset, and its stats suit no job she has
    assert updates == []


def test_a_low_job_keeps_the_gear_its_role_has_outgrown():
    """Daniel, 2026-09-27: a level 34 Dark Knight next to a level 54 Warrior climbs the tank gear."""
    tanks = frozenset({"MRD", "WAR", "DRK", "GLA", "PLD"})
    data = make_data(gear(1, "Helm 34", 34, 34, tanks), gear(2, "Helm 42", 42, 42, tanks),
                     gear(3, "Helm 48", 48, 48, tanks), gear(4, "Helm 50", 110, 50, tanks),
                     gear(5, "Helm 42 worse", 41, 42, tanks))   # never the best at any level
    data.primary_stat.update({"DRK": 1})
    data.role = {"WAR": 1, "DRK": 1}
    ps = [piece(i, i + 1) for i in range(5)]
    for kw in ({}, {"role_lookahead": True}):          # the default, and the opt-in role limit
        v, _ = run(ps, data, {"WAR": 54, "DRK": 34}, **kw)
        assert [v[i].action == bm.KEEP for i in range(5)] == [True, True, True, True, False]
        assert "best soon: DRK at 42" in v[1].why
    v, _ = run(ps, data, {"WAR": 54, "DRK": 34}, window=5)
    assert {k for k, x in v.items() if x.action == bm.KEEP} == {0, 3}   # now for DRK 34 and WAR 54 only


def test_role_groups():
    data = make_data()
    data.role = {"WAR": 1, "DRK": 1, "WHM": 4, "AST": 4, "BLM": 3, "BRD": 3}
    data.primary_stat.update({"WAR": 1, "DRK": 1, "AST": 5, "BLM": 4, "BRD": 2})
    assert data.role_group("DRK") == data.role_group("WAR")
    assert data.role_group("AST") == data.role_group("WHM")
    assert data.role_group("BLM") != data.role_group("BRD")      # casters and physical ranged share a role number
    assert data.role_group("CRP") == data.role_group("BSM") != data.role_group("MIN")
    levels = {"WAR": 54, "DRK": 34}
    assert bm.horizon("DRK", 34, levels, data, None, False) == 100
    assert bm.horizon("DRK", 34, levels, data, None, True) == 54
    assert bm.horizon("DRK", 34, levels, data, 5, False) == 39
    assert bm.horizon("BLU", 34, levels, data, None, False) == 80   # Blue Mage caps at 80
    assert bm.horizon("BLU", 78, levels, data, 5, False) == 80


def test_ties_are_kept_but_duplicates_are_not():
    data = make_data(gear(1, "Helm A", 50, 50, TANKS), gear(2, "Helm B", 50, 50, TANKS),
                     gear(3, "Helm C HQ-less", 50, 50, TANKS), gear(4, "Old Helm", 40, 40, TANKS))
    ps = [piece(0, 1), piece(1, 2), piece(2, 1), piece(3, 4), piece(4, 3, hq=True)]
    v, _ = run(ps, data, {"PLD": 50})
    # Helm C HQ beats both NQ helms at the same item level, so it alone is best
    assert [v[i].action == bm.KEEP for i in range(5)] == [False, False, False, False, True]
    ps = [piece(0, 1), piece(1, 2), piece(2, 1), piece(3, 4)]
    v, _ = run(ps, data, {"PLD": 50})
    assert [v[i].action == bm.KEEP for i in range(4)] == [True, True, False, False]   # A and B tie; the second A is a copy
    gearsets = [{"id": 0, "name": "Paladin", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 2, "hq": False}]}]
    assert run(ps, data, {"PLD": 50}, gearsets)[1] == []      # a tie is not a gearset update


def test_jobs_not_unlocked_count_from_their_starting_level():
    """Daniel, 2026-09-27: a job arrives with a gear set for its starting level (Gunbreaker at 60)."""
    gnb = frozenset({"GNB"})
    data = make_data(gear(1, "Gunblade 55", 55, 55, gnb, slot="MainHand"),
                     gear(2, "Gunblade 65", 65, 65, gnb, slot="MainHand"),
                     gear(3, "Gunblade 64", 64, 64, gnb, slot="MainHand"))
    data.primary_stat.update({"GNB": 1})
    data.starting_level = {"GNB": 60, "PLD": 1, "GLA": 1}
    data.parent = {"GNB": "GNB", "PLD": "GLA", "GLA": "GLA"}
    ps = [piece(i, i + 1, "ArmoryMainHand") for i in range(3)]
    assert bm.locked_jobs({"PLD": 50, "GLA": 50}, data) == {"GNB": 60}
    v, _ = run(ps, data, {"PLD": 50, "GLA": 50})
    assert v[0].action != bm.KEEP                 # below 60: the job's own starting gear covers it
    assert v[2].action == bm.KEEP and "GNB at 64 (not unlocked yet)" in v[2].why
    assert v[1].action == bm.KEEP
    v, _ = run(ps, data, {"PLD": 50, "GLA": 50}, include_locked=False)
    assert all(x.action != bm.KEEP for x in v.values())


def test_owned_gear_below_the_starting_level_still_competes_for_a_job_not_unlocked():
    """Reviewer finding: a job not unlocked yet ignored owned low-level gear as competition, so an
    old ring stayed 'best' for Blue Mage although the level 1 Neophyte's Ring outranks it."""
    blu = frozenset({"BLU"})
    data = make_data(gear(1, "Old Level 1 Ring", 150, 1, blu, slot="Ring", unique=True, stats=frozenset({4}), values={4: 200}),
                     gear(2, "Agate Ring", 115, 50, blu, slot="Ring", stats=frozenset({4})),
                     gear(3, "Evenstar Ring", 110, 50, blu, slot="Ring", stats=frozenset({4})))
    data.primary_stat.update({"BLU": 4})
    data.starting_level = {"BLU": 1}
    data.parent = {"BLU": "BLU"}
    ps = [piece(0, 1, "EquippedItems"), piece(1, 2, "ArmoryRings"), piece(2, 3, "ArmoryRings")]
    v, _ = run(ps, data, {"PLD": 50})
    assert v[1].action == bm.KEEP and "BLU at 50 (not unlocked yet)" in v[1].why
    assert v[2].action != bm.KEEP      # third ring behind the level 1 ring and Agate


# --------------------------------------------------------------------------
# Armoire and glamour dresser (#36)
# --------------------------------------------------------------------------

def test_a_stored_piece_that_is_best_now_is_retrieved():
    data = make_data(gear(1, "Stored Helm", 60, 50, TANKS), gear(2, "Carried Helm", 40, 40, TANKS))
    v, _ = run([piece(0, 1, "Armoire"), piece(1, 2)], data, {"PLD": 55})
    assert v[0].action == bm.RETRIEVE and "take it out of the armoire" in v[0].why
    assert v[1].action != bm.KEEP          # a stored piece beats it, so the carried one is surplus


def test_a_stored_piece_stays_when_a_carried_piece_covers_the_slot_or_it_is_only_best_later():
    data = make_data(gear(1, "Stored Helm", 50, 50, TANKS), gear(2, "Carried Helm", 50, 50, TANKS),
                     gear(3, "Future Helm", 90, 70, TANKS))
    v, _ = run([piece(0, 1, "Armoire"), piece(1, 2), piece(2, 3, "GlamourDresser")], data, {"PLD": 55})
    assert v[0].action == bm.STORED        # tie with a carried piece: nothing to take out
    assert v[1].action == bm.KEEP
    assert v[2].action == bm.STORED and "best later: PLD at 70" in v[2].why


def test_a_stored_piece_without_useful_stats_is_never_retrieved():
    data = make_data(gear(1, "Glamour Bottoms", 1, 1, TANKS, slot="Legs", stats=frozenset()))
    v, _ = run([piece(0, 1, "Armoire")], data, {"PLD": 55})
    assert v[0].action == bm.STORED


def test_stat_less_glamour_never_outranks_real_gear():
    """Found on Daniel's dresser: 'Kabuto #55' (item level 150, no stats) pushed his Goldsmith's
    Turban (crafting stats) out of the Goldsmith gearset."""
    crafters = frozenset({"GSM", "CRP"})
    data = make_data(gear(1, "Goldsmith's Turban", 55, 50, crafters, stats=CRAFT, rarity=2, price_low=5),
                     gear(2, "Kabuto #55", 150, 50, ALL, stats=frozenset()))
    gearsets = [{"id": 0, "name": "Goldsmith", "classJob": "GSM", "items": [{"slot": "Head", "itemId": 1, "hq": False}]}]
    v, updates = run([piece(0, 1), piece(1, 2, "GlamourDresser")], data, {"GSM": 65}, gearsets)
    assert v[0].action == bm.KEEP and "GSM 65" in v[0].why
    assert v[1].action == bm.STORED
    assert updates == []


def test_scaling_gear_counts_as_useful_for_every_combat_job():
    data = make_data()
    azeyma = gear(1, "Azeyma's Earrings", 560, 1, TANKS, slot="Ears", stats=frozenset({55, 56}))
    assert data.useful("PLD", azeyma) and data.useful("WHM", gear(2, "x", 1, 1, HEALERS, stats=frozenset({55})))
    assert not data.useful("CRP", gear(3, "y", 1, 1, ALL, stats=frozenset({55})))


def test_a_carried_copy_of_an_armoire_item_skips_armoire_and_dresser():
    """Daniel, 2026-09-29: the armoire holds one; armoire items never go to the dresser."""
    data = make_data(gear(1, "Artifact Helm", 50, 50, TANKS, rarity=2, price_low=5),
                     gear(9, "Best Helm", 90, 50, TANKS), armoire={1})
    v, _ = run([piece(0, 1, "Armoire"), piece(1, 1), piece(9, 9)], data, {"PLD": 55},
               answers={"yes": {1}, "no": set()})
    assert v[1].action == bm.EXPERT
    assert ("A", False, "the armoire already holds one") in v[1].trace
    assert any(t[0] == "G" and "straight from the armoire" in t[2] for t in v[1].trace)


def test_a_carried_copy_of_a_dresser_item_skips_the_dresser():
    data = make_data(gear(1, "Pretty Hat", 40, 40, TANKS, rarity=2, price_low=5), gear(9, "Best Hat", 90, 50, TANKS))
    v, _ = run([piece(0, 1, "GlamourDresser"), piece(1, 1), piece(9, 9)], data, {"PLD": 55})
    assert v[1].action == bm.EXPERT
    assert ("G", False, "the glamour dresser already holds its look") in v[1].trace


def test_stored_pieces_are_read_from_the_dump_and_outfits_are_expanded():
    data = make_data(gear(1, "Helm", 50, 50, TANKS), gear(2, "Mail", 50, 50, TANKS, slot="Body"))
    data.outfits = {777: [1, 2]}
    state = {"inventory": [], "armoire": {"seenAt": "x", "items": [{"itemId": 1, "hq": False}]},
             "glamourDresser": {"seenAt": "x", "items": [{"itemId": 777, "hq": False}, {"itemId": 12345, "hq": False}]}}
    ps = bm.pieces_from_state(state, data)
    assert [(p.item_id, p.container) for p in ps] == [(1, "Armoire"), (1, "GlamourDresser"), (2, "GlamourDresser")]
    assert all(p.stored for p in ps)
    assert ps[1].group == "Glamour dresser"


def test_header_says_when_storage_was_last_seen():
    from datetime import datetime, timezone
    now = datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)
    state = {"writtenAt": "2026-09-29T12:00:00Z", "jobLevels": {"PLD": 50},
             "armoire": {"seenAt": "2026-09-29T11:50:00Z", "complete": True, "items": [{"itemId": 1}]}}
    lines = bm.header_lines(state, {"PLD": 50}, "x", None, now=now)
    assert "armoire: 1 items, seen 10 min ago;" in lines[2]
    assert "glamour dresser: not seen yet (open the glamour dresser once)" in lines[2]


def test_header_gives_the_armoire_read_age_and_says_when_none_is_complete():
    """#42: the age is the plugin's last complete read; a list without the flag is not trusted."""
    from datetime import datetime, timezone
    now = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)
    state = {"writtenAt": "2026-11-03T12:00:00Z", "jobLevels": {"PLD": 50},
             "armoire": {"seenAt": "2026-10-31T09:00:00Z", "complete": True, "items": [{"itemId": 1}] * 148}}
    assert "armoire: 148 items, seen 3 days ago;" in bm.header_lines(state, {}, "x", None, now=now)[2]
    state["armoire"].pop("complete")
    assert ("armoire: 148 items, seen 3 days ago, not confirmed complete (use the armoire at an inn once)"
            in bm.header_lines(state, {}, "x", None, now=now)[2])
    state["armoire"] = None
    assert "armoire: no complete read yet (use the armoire at an inn once)" in bm.header_lines(state, {}, "x", None, now=now)[2]


def test_header_formats_storage_and_recommended_ages_in_minutes_hours_and_days():
    """#5: minutes under an hour, hours under a day, then days, with singulars."""
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc)

    def header_at(armoire_delta, dresser_delta, rec_delta):
        state = {
            "writtenAt": now.isoformat(),
            "jobLevels": {"PLD": 50},
            "armoire": {"seenAt": (now - armoire_delta).isoformat(), "complete": True, "items": []},
            "glamourDresser": {"seenAt": (now - dresser_delta).isoformat(), "items": []},
            "recommended": {"PLD": {"computedAt": (now - rec_delta).isoformat(), "level": 50, "items": []}},
        }
        return bm.header_lines(state, {"PLD": 50}, "x", None, now=now)

    lines = header_at(timedelta(minutes=59), timedelta(hours=1), timedelta(hours=23))
    assert "armoire: 0 items, seen 59 min ago; glamour dresser: 0 items as of 1 hour ago" == lines[2]
    assert lines[3].endswith(", as of 23 hours ago")

    lines = header_at(timedelta(hours=2), timedelta(days=1), timedelta(days=2))
    assert "armoire: 0 items, seen 2 hours ago; glamour dresser: 0 items as of 1 day ago" == lines[2]
    assert lines[3].endswith(", as of 2 days ago")


def test_armoire_complete_needs_the_flag_and_a_time():
    assert bm.armoire_complete({"armoire": {"seenAt": "2026-11-03T12:00:00Z", "complete": True, "items": []}})
    assert not bm.armoire_complete({"armoire": {"seenAt": "2026-11-03T12:00:00Z", "items": []}})
    assert not bm.armoire_complete({"armoire": {"seenAt": "", "complete": True, "items": []}})
    assert not bm.armoire_complete({"armoire": None})
    assert not bm.armoire_complete({})


def test_without_a_complete_armoire_read_armoire_pieces_are_ask():
    """#42: whether a copy is already in the armoire decides ARMOIRE or EXPERT/DESYNTH, so neither is given."""
    data = make_data(gear(1, "Artifact Helm", 50, 50, TANKS, rarity=2, price_low=5),
                     gear(2, "Green Helm", 40, 40, TANKS, rarity=2, price_low=5),
                     gear(9, "Best Helm", 90, 50, TANKS), armoire={1})
    v, _ = run([piece(0, 1), piece(1, 1), piece(2, 2), piece(9, 9)], data, {"PLD": 55}, armoire_read=False)
    assert (v[0].action, v[1].action) == (bm.ASK, bm.ASK)
    assert v[0].why == bm.ARMOIRE_NOT_READ and v[0].why.startswith("armoire not read")
    assert ("A", True, bm.ARMOIRE_NOT_READ) in v[1].trace
    assert v[2].action == bm.EXPERT          # the armoire doesn't take it, so its contents don't matter
    v, _ = run([piece(0, 1), piece(1, 1), piece(9, 9)], data, {"PLD": 55})
    assert (v[0].action, v[1].action) == (bm.ARMOIRE, bm.EXPERT)


def test_a_kept_armoire_piece_stays_kept_without_an_armoire_read():
    data = make_data(gear(1, "Artifact Helm", 50, 50, TANKS), gear(9, "Best Helm", 90, 50, TANKS), armoire={1})
    v, _ = run([piece(0, 1), piece(9, 9)], data, {"PLD": 55}, kept={1}, armoire_read=False)
    assert v[0].action == bm.KEEP and v[0].why == bm.KEPT_WHY


# --------------------------------------------------------------------------
# The game's own Recommended Gear (plugin 0.5.0.0)
# --------------------------------------------------------------------------

def rec(level, *items):
    return {"level": level, "items": [{"slot": sl, "itemId": iid, "hq": False, "container": c, "containerSlot": cs}
                                      for sl, iid, c, cs in items]}


def at_slot(key, iid, container, slot, **kw):
    return bm.Piece(key=key, item_id=iid, hq=False, container=container, slot=slot, **kw)


def test_the_games_pick_is_best_now_even_below_a_higher_item_level():
    """Daniel, 2026-09-29: best is whatever the game's optimizer says. For his White Mage it picks
    Voidmoon Hose (i635) over Snow Cotton Bottoms (i645)."""
    data = make_data(gear(1, "Voidmoon Hose", 635, 90, HEALERS, slot="Legs", stats=MND),
                     gear(2, "Snow Cotton Bottoms", 645, 90, HEALERS, slot="Legs", stats=MND))
    ps = [at_slot(0, 1, "ArmoryLegs", 0), at_slot(1, 2, "ArmoryLegs", 1)]
    recommended = {"WHM": rec(100, ("Legs", 1, "ArmoryLegs", 0))}
    v, _ = run(ps, data, {"WHM": 100}, recommended=recommended)
    assert v[0].action == bm.KEEP and "WHM 100 (the game's pick)" in v[0].why
    assert v[1].action != bm.KEEP
    v, _ = run(ps, data, {"WHM": 100})     # without the game's record, our ranking decides
    assert v[1].action == bm.KEEP


def test_gear_the_game_cannot_see_counts_when_it_ranks_higher():
    data = make_data(gear(1, "Armoury Helm", 50, 50, TANKS, stats=STR, values={1: 10}),
                     gear(2, "Bag Helm", 50, 50, TANKS, stats=STR, values={1: 20}),
                     gear(3, "Weaker Bag Helm", 50, 50, TANKS, stats=STR, values={1: 5}))
    ps = [at_slot(0, 1, "ArmoryHead", 0), at_slot(1, 2, "Inventory1", 3), at_slot(2, 3, "Inventory1", 4)]
    v, _ = run(ps, data, {"PLD": 55}, recommended={"PLD": rec(55, ("Head", 1, "ArmoryHead", 0))})
    assert v[0].action == bm.KEEP and v[1].action == bm.KEEP
    assert v[2].action != bm.KEEP


def test_when_the_game_picks_nothing_nothing_is_best():
    """A shield for a job with a two-handed weapon: the game had it and left the slot empty."""
    data = make_data(gear(1, "Shield", 50, 50, HEALERS, slot="OffHand", stats=MND),
                     gear(2, "Bag Shield", 50, 50, HEALERS, slot="OffHand", stats=MND))
    ps = [at_slot(0, 1, "ArmoryOffHand", 0), at_slot(1, 2, "Inventory1", 0)]
    v, _ = run(ps, data, {"WHM": 50}, recommended={"WHM": rec(50)})
    assert v[0].action != bm.KEEP and v[1].action != bm.KEEP


def test_an_out_of_date_record_falls_back_to_our_ranking():
    data = make_data(gear(1, "Old Helm", 40, 40, TANKS), gear(2, "New Helm", 50, 50, TANKS))
    ps = [at_slot(0, 1, "ArmoryHead", 0), at_slot(1, 2, "ArmoryHead", 1)]
    moved = {"PLD": rec(55, ("Head", 1, "ArmoryHead", 5))}      # that slot no longer holds it
    other_level = {"PLD": rec(54, ("Head", 1, "ArmoryHead", 0))}
    for recommended in (moved, other_level):
        v, _ = run(ps, data, {"PLD": 55}, recommended=recommended)
        assert v[1].action == bm.KEEP and v[0].action != bm.KEEP


def test_a_stored_piece_above_the_games_pick_is_retrieved_and_the_gearset_updated():
    data = make_data(gear(1, "Armoury Coat", 395, 80, TANKS, slot="Body", stats=STR, values={1: 100}),
                     gear(2, "Dresser Coat", 560, 89, TANKS, slot="Body", stats=STR, values={1: 200}))
    ps = [at_slot(0, 1, "ArmoryBody", 0), bm.Piece(key=1, item_id=2, hq=False, container="GlamourDresser")]
    gearsets = [{"id": 0, "name": "Gunbreaker", "classJob": "PLD", "items": [{"slot": "Body", "itemId": 1, "hq": False}]}]
    v, updates = run(ps, data, {"PLD": 90}, gearsets, recommended={"PLD": rec(90, ("Body", 1, "ArmoryBody", 0))})
    assert v[1].action == bm.RETRIEVE
    assert updates == ["Gunbreaker (PLD 90), Body: Dresser Coat (i560, Glamour dresser)"]


def test_the_games_pick_is_a_gearset_update_even_when_our_score_disagrees():
    data = make_data(gear(1, "Game's Pick", 51, 47, TANKS, values={1: 8}), gear(2, "Saved", 50, 45, TANKS, values={1: 9}))
    ps = [at_slot(0, 1, "ArmoryHead", 0), at_slot(1, 2, "ArmoryHead", 1)]
    gearsets = [{"id": 0, "name": "Paladin", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 2, "hq": False}]}]
    _, updates = run(ps, data, {"PLD": 55}, gearsets, recommended={"PLD": rec(55, ("Head", 1, "ArmoryHead", 0))})
    assert updates == ["Paladin (PLD 55), Head: Game's Pick (i51, Armoury Head)"]


def test_a_tie_with_the_games_pick_is_not_a_gearset_update():
    """A second player, 2026-10-15: after Equip Recommended Gear and saving every set, Monk still showed the
    game's Slaying pieces over her saved Fending ones at the same item level and Strength. The game's
    button keeps either, so a tie is not an update."""
    data = make_data(gear(1, "Ribbon of Slaying", 115, 50, TANKS, slot="Neck", values={1: 20}),
                     gear(2, "Ribbon of Fending", 115, 50, TANKS, slot="Neck", values={1: 20, 3: 20}))
    ps = [at_slot(0, 1, "ArmoryNeck", 0), at_slot(1, 2, "ArmoryNeck", 1)]
    gearsets = [{"id": 0, "name": "Paladin", "classJob": "PLD", "items": [{"slot": "Neck", "itemId": 2, "hq": False}]}]
    _, updates = run(ps, data, {"PLD": 55}, gearsets, recommended={"PLD": rec(55, ("Neck", 1, "ArmoryNeck", 0))})
    assert updates == []


def test_the_games_pick_at_the_same_item_level_is_not_a_gearset_update():
    """A second player, 2026-10-15: the game's record named Rainbow Bolero of Striking HQ (i115) for Samurai, but
    its own Equip Recommended Gear kept her saved Nameless Togi (i115)."""
    data = make_data(gear(1, "Rainbow Bolero", 115, 50, TANKS, slot="Body", values={1: 30}),
                     gear(2, "Nameless Togi", 115, 50, TANKS, slot="Body", values={1: 25}))
    ps = [bm.Piece(key=0, item_id=1, hq=True, container="ArmoryBody", slot=0),
          at_slot(1, 2, "ArmoryBody", 1)]
    gearsets = [{"id": 0, "name": "Samurai", "classJob": "PLD", "items": [{"slot": "Body", "itemId": 2, "hq": False}]}]
    rcd = {"PLD": {"level": 55, "items": [{"slot": "Body", "itemId": 1, "hq": True, "container": "ArmoryBody", "containerSlot": 0}]}}
    v, updates = run(ps, data, {"PLD": 55}, gearsets, recommended=rcd)
    assert updates == []
    assert v[1].action == bm.KEEP and v[0].action == bm.KEEP   # the saved Togi is not sold off


def test_without_the_games_record_a_saved_piece_is_not_passed_over_for_a_lower_level_one():
    """Daniel, 2026-10-15: his Armorer saves gathering breeches (i65); our ranking alone preferred crafting
    legs (i40) and sent the breeches to desynthesis."""
    hands = frozenset({"CRP", "BSM", "MIN"})
    data = make_data(gear(1, "Gathering Breeches", 65, 51, hands, slot="Legs", stats=frozenset({72, 73, 10})),
                     gear(2, "Crafting Slops", 40, 40, hands, slot="Legs", stats=CRAFT))
    ps = [at_slot(0, 1, "ArmoryLegs", 0), at_slot(1, 2, "ArmoryLegs", 1)]
    gearsets = [{"id": 0, "name": "Blacksmith", "classJob": "BSM", "items": [{"slot": "Legs", "itemId": 1, "hq": False}]}]
    v, _ = run(ps, data, {"BSM": 57}, gearsets)
    assert v[0].action == bm.KEEP


def test_score_breaks_main_stat_ties_on_equip_level_not_substats():
    """Live on 2026-09-29 the game picked Aetherial Raptorskin Armguards (equip 47, no substats) over
    Temple Gloves (equip 45, 24 substats) at equal Strength and Vitality."""
    data = make_data()
    armguards = gear(1, "Armguards", 49, 47, TANKS, slot="Hands", values={1: 8, 2: 8, 3: 10})
    temple = gear(2, "Temple Gloves", 50, 45, TANKS, slot="Hands", values={1: 8, 3: 10, 44: 14, 45: 10})
    assert data.score("PLD", armguards, False) > data.score("PLD", temple, False)


def test_scaling_gear_does_not_push_out_real_rings_at_future_levels():
    """Daniel, 2026-09-29: two copies of a non-unique ring can both be worn; the Neophyte's Ring is
    not assumed to still fill a slot at level 86."""
    data = make_data(gear(1, "Neophyte's Ring", 150, 1, TANKS, slot="Ring", unique=True, stats=frozenset({55, 56})),
                     gear(2, "Blue Zircon Ring", 539, 86, TANKS, slot="Ring", values={1: 94}))
    ps = [piece(0, 1, "EquippedItems"), piece(1, 2, "ArmoryRings"), piece(2, 2, "ArmoryRings")]
    v, _ = run(ps, data, {"PLD": 54})
    assert v[1].action == bm.KEEP and v[2].action == bm.KEEP


def test_score_follows_weapon_damage_then_main_stat_and_counts_hq():
    data = make_data()
    weapon = gear(1, "Claws", 49, 49, TANKS, slot="MainHand", values={1: 12, 3: 15}, hq_values={1: 1, 12: 6})
    weapon.dmg_phys = 50
    assert data.score("PLD", weapon, False)[:3] == (50, 0, 12)
    assert data.score("PLD", weapon, True)[:3] == (56, 0, 13)
    crafted = gear(2, "Tool", 50, 50, frozenset({"CRP"}), slot="OffHand", stats=CRAFT, values={70: 30, 71: 20, 11: 5})
    assert data.score("CRP", crafted, False)[2] == 55


# --------------------------------------------------------------------------
# Outfit glamours (#39)
# --------------------------------------------------------------------------

def outfit_data():
    data = make_data(gear(1, "Troian Bracelet", 595, 90, TANKS, slot="Wrists", rarity=2, price_low=5),
                     gear(2, "Troian Ring", 595, 90, TANKS, slot="Ring", rarity=2, price_low=5),
                     gear(3, "Troian Hose", 595, 90, TANKS, slot="Legs", rarity=2, price_low=5),
                     gear(9, "Best Bracelet", 635, 90, TANKS, slot="Wrists"),
                     gear(8, "Best Hose", 635, 90, TANKS, slot="Legs"))
    data.outfits = {500: [1, 2, 3]}
    data.outfit_names = {500: "Troian Attire of Fending"}
    return data


def test_a_piece_of_an_outfit_is_flagged_at_the_glamour_step():
    """Daniel, 2026-09-29: his Troian Bracelet of Fending was headed for expert delivery."""
    data = outfit_data()
    v, _ = run([piece(0, 1, "Inventory1"), piece(1, 3, "ArmoryLegs"), piece(9, 9, "ArmoryWrist"), piece(8, 8, "ArmoryLegs")],
               data, {"PLD": 90})
    assert v[0].action == bm.OUTFIT
    assert v[0].why == ("part of Troian Attire of Fending, not in the dresser yet, so its wrists slot is empty: "
                        "you have 2 of 3 pieces; register it in the glamour dresser")


def test_saying_no_to_the_outfit_or_the_piece_lets_it_go_on_down():
    data = outfit_data()
    ps = [piece(0, 1, "Inventory1"), piece(9, 9, "ArmoryWrist")]
    v, _ = run(ps, data, {"PLD": 90}, answers={"yes": set(), "no": {500}})
    assert v[0].action == bm.EXPERT and ("G", False, "you said no to its outfit") in v[0].trace
    v, _ = run(ps, data, {"PLD": 90}, answers={"yes": set(), "no": {1}})
    assert v[0].action == bm.EXPERT


def test_an_outfit_already_in_the_dresser_is_named():
    data = outfit_data()
    state = {"inventory": [], "glamourDresser": {"seenAt": "x", "items": [{"itemId": 500, "hq": False}]}}
    stored = bm.pieces_from_state(state, data)
    ps = [piece(10, 1, "Inventory1"), piece(9, 9, "ArmoryWrist")] + stored
    for i, p in enumerate(ps):
        p.key = i
    v, _ = run(ps, data, {"PLD": 90})
    assert v[0].action == bm.OUTFIT and "already registered in the dresser" in v[0].why


def dresser_with(data, outfit_slots, *bag):
    """Bag pieces plus a registered Troian outfit whose plugin-reported filled slots are outfit_slots."""
    data.outfit_slots = {500: {9: 1, 10: 2, 5: 3}}
    state = {"inventory": [], "glamourDresser": {"seenAt": "x", "items": [{"itemId": 500, "hq": False,
                                                                             "outfitSlots": outfit_slots}]}}
    ps = list(bag) + [piece(9, 9, "ArmoryWrist"), piece(8, 8, "ArmoryLegs")] + bm.pieces_from_state(state, data)
    for i, p in enumerate(ps):
        p.key = i
    return ps


def test_a_piece_whose_outfit_slot_is_filled_goes_on_down():
    """#10, 2026-10-22: Botanist's Attire had every slot filled and still asked for the HQ gloves and slops."""
    data = outfit_data()
    hq_hose = piece(1, 3, "Inventory1", hq=True)
    v, _ = run(dresser_with(data, [9, 10, 5], piece(0, 1, "Inventory1"), hq_hose), data, {"PLD": 90})
    for x in (v[0], v[1]):
        assert x.action == bm.EXPERT
        assert ("G", False, "its slot in Troian Attire of Fending is already filled in the dresser") in x.trace


def test_an_outfit_piece_for_an_empty_slot_names_the_outfit_and_the_slot():
    data = outfit_data()
    v, _ = run(dresser_with(data, [9, 10], piece(0, 1, "Inventory1"), piece(1, 3, "Inventory1")), data, {"PLD": 90})
    assert v[0].action == bm.EXPERT                      # the bracelet's slot is filled
    assert v[1].action == bm.OUTFIT
    assert v[1].why == "part of Troian Attire of Fending: its legs slot in the dresser is empty; add it"


def test_only_the_filled_slots_of_a_partial_outfit_count():
    """Daniel registered just the Troian Bracelet; the other eight pieces are not in the dresser."""
    data = outfit_data()
    data.outfit_slots = {500: {9: 1, 10: 2, 5: 3}}
    state = {"inventory": [], "glamourDresser": {"seenAt": "x", "items": [{"itemId": 500, "hq": False, "outfitSlots": [9]}]}}
    ps = bm.pieces_from_state(state, data)
    assert [(p.item_id, p.outfit) for p in ps] == [(1, 500)]
    old = {"inventory": [], "glamourDresser": {"seenAt": "x", "items": [{"itemId": 500, "hq": False}]}}
    ps = bm.pieces_from_state(old, data)          # plugin older than 0.6.0.0: all pieces, none competing
    assert len(ps) == 3 and all(p.unverified for p in ps)
    v, _ = run(ps, data, {"PLD": 90})
    assert all(x.action == bm.STORED for x in v.values())
    assert bm.hover_entries(list(v.values()), data, None) == {}   # hover must not say a slot nobody saw is stored


def test_the_glamour_command_takes_an_outfit_name(sheets, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    real = bm.load_gear

    def with_outfit(csv_dir):
        data = real(csv_dir)
        data.outfits = {500: [100, 101]}
        data.outfit_names = {500: "Troian Attire of Fending"}
        return data
    monkeypatch.setattr(bm, "load_gear", with_outfit)
    answers = tmp_path / "g.json"
    assert bm.run_bagmess(["glamour", "no", "Troian Attire", "--answers", str(answers)]) == 0
    assert bm.load_answers(answers)["no"] == {500}
    assert "Troian Attire of Fending (outfit, 2 pieces): glamour no" in capsys.readouterr().out


def test_base_class_is_folded_into_its_job():
    assert bm.played_jobs({"GLA": 55, "PLD": 55, "CNJ": 20, "MIN": 0}) == {"PLD": 55, "CNJ": 20}
    assert bm.job_of("GLA", {"PLD": 55}) == "PLD"


def test_two_rings_are_best_but_not_two_copies_of_a_unique_ring():
    data = make_data(gear(1, "Unique Ring", 60, 50, TANKS, slot="Ring", unique=True),
                     gear(2, "Plain Ring", 50, 50, TANKS, slot="Ring"),
                     gear(3, "Worse Ring", 40, 40, TANKS, slot="Ring"))
    ps = [piece(0, 1, "ArmoryRings"), piece(1, 1, "ArmoryRings"), piece(2, 2, "ArmoryRings"), piece(3, 3, "ArmoryRings")]
    v, _ = run(ps, data, {"PLD": 50})
    assert [v[k].action == bm.KEEP for k in range(4)] == [True, False, True, False]
    assert "already keeps another copy" in v[1].trace[0][2]


def test_the_copy_being_worn_is_kept_and_the_bag_duplicate_goes():
    data = make_data(gear(1, "Helm", 50, 50, TANKS))
    v, _ = run([piece(0, 1, "Inventory1"), piece(1, 1, "EquippedItems")], data, {"PLD": 50})
    assert v[1].action == bm.KEEP and v[1].why == "wearing it"
    assert v[0].action != bm.KEEP


# --------------------------------------------------------------------------
# A, G, M, E, S, S
# --------------------------------------------------------------------------

def test_gear_an_unfinished_recipe_needs_is_kept():
    """#41: a Blunt weapon feeds its Vintage recipe; cleanup never lists gear, so bagmess keeps it."""
    data = make_data(gear(1, "Blunt Helm", 10, 10, TANKS, desynth=True, repair_job="ARM"),
                     gear(2, "Plain Helm", 10, 10, TANKS, desynth=True, repair_job="ARM"),
                     gear(3, "Good Helm", 50, 50, TANKS))
    ps = [piece(0, 1), piece(1, 2), piece(2, 3)]
    v, _ = run(ps, data, {"PLD": 50, "ARM": 30}, recipe_needs={1: "Vintage Helm (ARM 30)"})
    assert v[0].action == bm.KEEP and v[0].why == "needed for Vintage Helm (ARM 30)"
    assert ("R", True, "an unfinished crafting-log recipe needs it: Vintage Helm (ARM 30)") in v[0].trace
    assert v[1].action == bm.DESYNTH and ("R", False, "no unfinished crafting-log recipe needs it") in v[1].trace
    assert v[2].action == bm.KEEP and "best for PLD 50" in v[2].why           # Best still comes first
    v, _ = run(ps, data, {"PLD": 50, "ARM": 30})                               # no completion data: no R step
    assert v[0].action == bm.DESYNTH and not any(t[0] == "R" for t in v[0].trace)


def test_recipe_needs_come_from_the_crafting_log(tmp_path, monkeypatch):
    """recipe_needs_for runs cleanup's OPEN check over the carried gear."""
    from advisor import test_advisor as ta
    ta.write_mini_sheets(tmp_path / "cache" / "csv")
    monkeypatch.setattr(adv, "fetch_sheet_text", lambda name: (_ for _ in ()).throw(AssertionError(name)))
    pieces = [piece(0, 2548, "Inventory1"), piece(1, 2546, "ArmoryMainHand"), piece(2, 2548, "Armoire")]
    needs = bm.recipe_needs_for({"completedRecipes": [1, 2]}, pieces, tmp_path / "cache")
    assert needs == {2548: "Vintage Hatchet (BSM 13)"}                           # Bronze Hatchet feeds nothing
    assert bm.recipe_needs_for({"completedRecipes": [9001]}, pieces, tmp_path / "cache") == {}
    assert bm.recipe_needs_for({}, pieces, tmp_path / "cache") is None


def test_relics_are_kept_even_when_outclassed():
    data = make_data(gear(1, "Manderville Cane", 615, 90, HEALERS, slot="MainHand", stats=MND, rarity=4, untradable=True),
                     gear(2, "Diadochos Cane", 640, 90, HEALERS, slot="MainHand", stats=MND),
                     gear(3, "Eternity Ring", 1, 1, HEALERS, slot="Ring", stats=frozenset(), rarity=4),
                     gear(4, "Ring A", 200, 50, HEALERS, slot="Ring", stats=MND),
                     gear(5, "Ring B", 200, 50, HEALERS, slot="Ring", stats=MND))
    v, _ = run([piece(0, 1, "ArmoryMainHand"), piece(1, 2, "ArmoryMainHand"), piece(2, 3, "Inventory1"),
                piece(3, 4, "ArmoryRings"), piece(4, 5, "ArmoryRings")], data, {"WHM": 100})
    assert v[0].action == bm.KEEP and v[0].why == bm.RELIC_WHY
    assert v[2].action == bm.KEEP and v[2].why == bm.RELIC_WHY   # the only purple piece that is not a weapon
    report = bm.format_report(list(v.values()), [], data, [], [], False, False)
    assert "== Relics (2, kept" in report and "Manderville Cane (i615, Armoury MainHand)" in report


def test_armoire_takes_one_copy():
    data = make_data(gear(1, "Artifact Helm", 50, 50, TANKS), gear(2, "Best Helm", 90, 50, TANKS), armoire={1})
    v, _ = run([piece(0, 1), piece(1, 1), piece(2, 2)], data, {"PLD": 50})
    assert v[0].action == bm.ARMOIRE
    assert v[1].action != bm.ARMOIRE and "already sending one copy" in v[1].trace[1][2]


def test_glamour_answers():
    data = make_data(gear(1, "Pretty Hat", 10, 10, TANKS, rarity=2, price_low=5), gear(2, "Best Hat", 90, 50, TANKS))
    ps = [piece(0, 1), piece(1, 2)]
    v, _ = run(ps, data, {"PLD": 50}, answers={"yes": {1}, "no": set()})
    assert v[0].action == bm.DRESSER
    v, _ = run(ps, data, {"PLD": 50}, answers={"yes": set(), "no": {1}})
    assert v[0].action == bm.EXPERT
    assert ("G", False, "you said no to its look") in v[0].trace


def test_kept_gear_is_never_an_action_or_ask_and_is_named_once():
    """#9: quest and keepsake pieces came back as ASK on every review."""
    none = frozenset()
    data = make_data(gear(1, "Keepsake Gloves", 10, 10, TANKS, slot="Hands", stats=none, untradable=True),
                     gear(2, "Best Hat", 90, 50, TANKS),
                     gear(3, "Quest Pickaxe", 10, 10, TANKS, slot="MainHand", stats=none, rarity=2, price_low=5),
                     gear(4, "Stray Gloves", 10, 10, TANKS, slot="Hands", stats=none, untradable=True),
                     gear(5, "Best Gloves", 90, 50, TANKS, slot="Hands"),
                     gear(6, "Best Sword", 90, 50, TANKS, slot="MainHand"))
    ps = [piece(0, 1, "Inventory1"), piece(1, 2), piece(2, 3, "Inventory1"), piece(3, 3, "Inventory2"),
          piece(4, 4, "Inventory1"), piece(5, 5, "ArmoryHands"), piece(6, 6, "ArmoryMainHand")]
    v, _ = run(ps, data, {"PLD": 50, "BSM": 50})
    bm.apply_sell(list(v.values()), data, None)
    assert v[0].action == bm.ASK and "`keep` keeps it" in v[0].why
    assert v[2].action == bm.EXPERT
    v, _ = run(ps, data, {"PLD": 50, "BSM": 50}, kept={1, 2, 3})
    bm.apply_sell(list(v.values()), data, None)
    for k in (0, 2, 3):
        assert v[k].action == bm.KEEP and v[k].why == bm.KEPT_WHY
        assert v[k].trace[-1] == ("K", True, bm.KEPT_WHY)
    assert v[1].why == bm.KEPT_WHY                       # kept wins over Best, so it is named once
    assert v[4].action == bm.ASK                         # not kept, still asked
    for show in (False, True):
        report = bm.format_report(list(v.values()), [], data, [], [], show, False)
        assert report.count("Keepsake Gloves") == 1 and report.count("Quest Pickaxe") == 1
        assert "kept: Best Hat, Keepsake Gloves, Quest Pickaxe x2" in report
        assert "Stray Gloves" in report and "ASK" in report
    report = bm.format_report(list(v.values()), [], data, [], [], False, False)
    assert "2 pieces kept (best, recipe or relic) are not listed" in report     # the sword and gloves, not the kept ones


def test_kept_gear_that_is_worn_or_stored_keeps_its_verdict():
    data = make_data(gear(1, "Old Helm", 10, 10, TANKS), gear(2, "Best Helm", 90, 50, TANKS))
    v, _ = run([piece(0, 1, "EquippedItems"), piece(1, 1, "Armoire"), piece(2, 2)], data, {"PLD": 50}, kept={1})
    assert v[0].action == bm.KEEP and v[0].why == "wearing it"
    assert v[1].action == bm.STORED


def test_materia_is_a_side_step():
    data = make_data(gear(1, "Old Helm", 40, 40, TANKS, rarity=2, price_low=5), gear(2, "Best Helm", 90, 50, TANKS))
    v, _ = run([piece(0, 1, materia=2, spiritbond=10000), piece(1, 2, spiritbond=10000)], data, {"PLD": 50})
    assert v[0].action == bm.EXPERT
    assert v[0].side == ["convert to materia (100% spiritbond)", "retrieve 2 materia first"]
    assert v[1].action == bm.KEEP and v[1].side == ["convert to materia (100% spiritbond)"]


def test_expert_delivery_takes_green_blue_and_pink_only():
    data = make_data(gear(1, "Green", 40, 40, TANKS, rarity=2, price_low=5), gear(2, "White", 40, 40, TANKS, rarity=1),
                     gear(3, "Pink", 40, 40, TANKS, rarity=7, price_low=5), gear(4, "Purple", 40, 40, TANKS, rarity=4),
                     gear(9, "Best", 90, 50, TANKS))
    v, _ = run([piece(i, i + 1) for i in range(4)] + [piece(9, 9)], data, {"PLD": 50})
    assert [v[i].action for i in range(4)] == [bm.EXPERT, "", bm.EXPERT, bm.KEEP]   # purple is a relic
    assert v[0].seals == 400


def test_expert_delivery_skips_gear_the_grand_company_refuses():
    """Daniel, 2026-09-27: if expert delivery won't take it, the E step is skipped."""
    data = make_data(gear(1, "No Price", 40, 40, TANKS, rarity=2, desynth=True, repair_job="ARM"),
                     gear(3, "Fine", 40, 40, TANKS, rarity=2, price_low=5), gear(9, "Best", 90, 50, TANKS))
    v, _ = run([piece(0, 1), piece(2, 3), piece(9, 9)], data, {"PLD": 50, "ARM": 30})
    assert (v[0].action, v[2].action) == (bm.DESYNTH, bm.EXPERT)
    assert ("E", False, "no vendor sell price, so expert delivery refuses it") in v[0].trace


def test_desynthesis_needs_a_level_30_crafter_and_the_repair_crafter():
    data = make_data(gear(1, "Old", 40, 40, TANKS, desynth=True, repair_job="ARM"), gear(9, "Best", 90, 50, TANKS))
    ps = [piece(0, 1), piece(9, 9)]
    assert run(ps, data, {"PLD": 50, "ARM": 30})[0][0].action == bm.DESYNTH
    assert run(ps, data, {"PLD": 50, "ARM": 10})[0][0].action == ""
    assert run(ps, data, {"PLD": 50, "BSM": 40})[0][0].action == ""


def test_sell_lists_whenever_the_market_board_takes_it():
    """Daniel, 2026-09-27: a listing beats a vendor sale at any price; vendor only what cannot be listed."""
    data = make_data(gear(1, "Pricey", 40, 40, TANKS), gear(2, "Cheap", 40, 40, TANKS, price_low=50),
                     gear(3, "Bound", 40, 40, TANKS, price_low=50, untradable=True),
                     gear(4, "Junk", 40, 40, TANKS, untradable=True), gear(5, "Junk No", 40, 40, TANKS, untradable=True),
                     gear(6, "Unlisted", 40, 40, TANKS, price_low=7),
                     gear(9, "Best", 90, 50, TANKS))
    ps = [piece(i, i + 1) for i in range(6)] + [piece(9, 9)]
    verdicts, _ = bm.decide(ps, data, {"PLD": 50}, [], {"yes": set(), "no": {5}})
    market = {1: {"nq": {"minListing": {"world": {"price": 5000}}}}, 2: {"nq": {"minListing": {"world": {"price": 3}}}}}
    bm.apply_sell(verdicts, data, market, marketable={1, 2})
    v = {x.piece.key: x for x in verdicts}
    assert (v[0].action, v[0].why) == ("LIST", "market 5,000 world")
    assert (v[1].action, v[1].why) == ("LIST", "market 3 world")      # 3 gil still beats the vendor's 50
    assert v[2].action == "VENDOR"
    assert v[3].action == bm.ASK
    assert v[4].action == "DISCARD"
    assert v[5].action == "VENDOR"                                      # tradable but the board does not take it


def test_a_worn_or_glamoured_copy_is_never_listed():
    """Daniel, 2026-09-29: his Gajaskin Circlet HQ was market prohibited at spiritbond 1."""
    data = make_data(gear(1, "Circlet", 40, 40, TANKS, price_low=390), gear(9, "Best", 90, 50, TANKS))
    ps = [piece(0, 1, spiritbond=1), piece(1, 1), piece(2, 1), piece(9, 9)]
    ps[2].glamour = 555
    verdicts, _ = bm.decide(ps, data, {"PLD": 50}, [])
    bm.apply_sell(verdicts, data, {1: {"nq": {"minListing": {"world": {"price": 5000}}}}}, {1})
    v = {x.piece.key: x for x in verdicts}
    assert v[0].action == "VENDOR" and "spiritbond" in v[0].why
    assert v[1].action == "LIST"
    assert v[2].action == "VENDOR" and "glamour" in v[2].why


def test_a_desynth_piece_shows_its_market_price_only_when_it_can_be_listed():
    data = make_data(gear(1, "Old", 40, 40, TANKS, desynth=True, repair_job="ARM"), gear(9, "Best", 90, 50, TANKS))
    ps = [piece(0, 1), piece(1, 1, spiritbond=1), piece(9, 9)]
    verdicts, _ = bm.decide(ps, data, {"PLD": 50, "ARM": 30}, [])
    bm.apply_sell(verdicts, data, {1: {"nq": {"minListing": {"world": {"price": 700}}}}}, {1})
    v = {x.piece.key: x for x in verdicts}
    assert v[0].action == bm.DESYNTH and "or list it: market 700 world" in v[0].side
    assert v[1].action == bm.DESYNTH and not any("list it" in x for x in v[1].side)


def test_sell_without_market_data_lists_anything_tradable():
    data = make_data(gear(1, "Cheap", 40, 40, TANKS, price_low=50), gear(9, "Best", 90, 50, TANKS))
    verdicts, _ = bm.decide([piece(0, 1), piece(9, 9)], data, {"PLD": 50}, [])
    bm.apply_sell(verdicts, data, None, None)
    assert (verdicts[0].action, verdicts[0].why) == ("LIST", "list it on the market board (no price data)")


# --------------------------------------------------------------------------
# Gearsets
# --------------------------------------------------------------------------

def test_gearset_update_and_member_note():
    data = make_data(gear(1, "Saved Helm", 40, 40, TANKS, rarity=2, price_low=5), gear(2, "Better Helm", 50, 50, TANKS))
    gearsets = [{"id": 0, "name": "Paladin", "classJob": "GLA", "items": [{"slot": "Head", "itemId": 1, "hq": False}]}]
    v, updates = run([piece(0, 1), piece(1, 2, "Inventory1")], data, {"GLA": 50, "PLD": 50}, gearsets)
    assert updates == ["Paladin (PLD 50), Head: Better Helm (i50, Bags)"]
    assert v[0].gearsets == ["Paladin"] and v[0].action == bm.EXPERT
    assert "in gearset Paladin (update it first)" in bm._row(v[0], data)[-1]


def test_no_update_when_the_gearset_already_uses_the_best():
    data = make_data(gear(1, "Helm", 50, 50, TANKS))
    gearsets = [{"id": 0, "name": "Paladin", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 1, "hq": False}]}]
    assert run([piece(0, 1)], data, {"PLD": 50}, gearsets)[1] == []


# --------------------------------------------------------------------------
# Sheets, answers, CLI
# --------------------------------------------------------------------------

def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def sheets(tmp_path):
    d = tmp_path / "csv"
    d.mkdir()
    _write(d / "EquipSlotCategory.csv", ["#", "MainHand", "OffHand", "Head", "Body", "Gloves", "Waist", "Legs", "Feet",
                                          "Ears", "Neck", "Wrists", "FingerL", "FingerR", "SoulCrystal"],
           [[0] + [0] * 14, [3, 0, 0, 1] + [0] * 11, [12, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0]])
    _write(d / "ClassJobCategory.csv", ["#", "Name", "ADV", "GLA", "PLD", "CNJ", "WHM", "ARM"],
           [[0, "", False, False, False, False, False, False],
            [59, "GLA PLD", False, True, True, False, False, False]])
    _write(d / "ClassJob.csv", ["#", "Name", "Abbreviation", "PrimaryStat"],
           [[1, "gladiator", "GLA", 1], [19, "paladin", "PLD", 1], [10, "armorer", "ARM", 0]])
    item_header = ["#", "Name", "LevelItem", "LevelEquip", "ClassJobCategory", "EquipSlotCategory", "Rarity",
                   "IsUntradable", "IsUnique", "IsIndisposable", "PriceLow", "Desynth", "ClassJobRepair", "IsGlamorous"] \
        + [f"BaseParam[{i}]" for i in range(6)]
    _write(d / "Item.csv", item_header, [
        [1, "Gil", 1, 1, 0, 0, 1, False, False, False, 0, 0, 0, False, 0, 0, 0, 0, 0, 0],
        [100, "Old Helm", 40, 40, 59, 3, 2, False, False, False, 10, 1, 10, True, 1, 3, 0, 0, 0, 0],
        [101, "New Helm", 50, 50, 59, 3, 1, False, False, False, 12, 1, 10, True, 1, 3, 0, 0, 0, 0],
        [102, "Artifact Helm", 30, 30, 59, 3, 1, True, False, False, 0, 0, 10, True, 1, 3, 0, 0, 0, 0],
    ])
    _write(d / "Cabinet.csv", ["#", "Item", "Order", "Category", "SubCategory"], [[0, 102, 1, 1, 1]])
    _write(d / "GCSupplyDutyReward.csv", ["#", "ExperienceSupply", "ExperienceProvisioning", "SealsExpertDelivery",
                                          "SealsSupply", "SealsProvisioning"], [[40, 0, 0, 250, 0, 0]])
    return d


def test_load_gear_reads_the_sheets(sheets):
    data = bm.load_gear(sheets)
    assert set(data.gear) == {100, 101, 102}
    g = data.gear[100]
    assert (g.slot, g.jobs, g.repair_job, g.desynth, g.stats) == ("Head", frozenset({"GLA", "PLD"}), "ARM", True,
                                                                  frozenset({1, 3}))
    assert data.armoire == {102} and data.seals[40] == 250 and data.primary_stat["PLD"] == 1


def test_run_bagmess_end_to_end(sheets, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(bm, "recipe_needs_for", lambda *a, **k: None)
    state = {
        "writtenAt": "2026-09-27T18:00:00Z",
        "character": {"name": "Tester", "world": "Gilgamesh"},
        "jobLevels": {"GLA": 50, "PLD": 50, "ARM": 35},
        "gearsets": [{"id": 0, "name": "Paladin", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 100, "hq": False}]}],
        "inventory": [
            {"container": "ArmoryHead", "slot": 0, "itemId": 100, "quantity": 1, "spiritbond": 10000, "materia": [{"id": 1}]},
            {"container": "ArmoryHead", "slot": 1, "itemId": 102, "quantity": 1},
            {"container": "Inventory1", "slot": 0, "itemId": 101, "quantity": 1},
            {"container": "Inventory1", "slot": 1, "itemId": 1, "quantity": 5},
        ],
        "retainers": {},
        "armoire": {"seenAt": "2026-09-27T17:00:00Z", "complete": True, "items": []},
    }
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    out_json = tmp_path / "out.json"
    rc = bm.run_bagmess(["--state", str(sp), "--no-market", "--answers", str(tmp_path / "g.json"), "--json", str(out_json)])
    assert rc == 0
    text = capsys.readouterr().out
    assert "BAG MESS, the order every piece is checked in" in text
    assert "Artifact Helm" in text and "ARMOIRE" in text
    assert "Paladin (PLD 50), Head: New Helm (i50, Bags)" in text
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    rows = {r["name"]: r for r in payload["pieces"]}
    assert rows["New Helm"]["action"] == "KEEP"
    assert payload["meta"]["mode"] == "bagmess"
    # TOF-30: the legend's commands are ones a player can paste, and --json works with --explain and --no-table
    assert 'advisor.py bagmess --explain "ITEM NAME"' in text and "advisor bagmess" not in text
    for extra in (["--explain", "New Helm"], ["--no-table"]):
        out_json.unlink()
        assert bm.run_bagmess(["--state", str(sp), "--no-market", "--answers", str(tmp_path / "g.json"),
                               "--json", str(out_json), *extra]) == 0
        assert json.loads(out_json.read_text(encoding="utf-8"))["pieces"] == payload["pieces"]
        printed = capsys.readouterr().out
        assert ("New Helm" in printed) == (extra[0] == "--explain")
    assert rows["Artifact Helm"]["action"] == "ARMOIRE"
    assert rows["Old Helm"]["action"] == "EXPERT"
    assert rows["Old Helm"]["side"] == ["convert to materia (100% spiritbond)", "retrieve 1 materia first"]

    rc = bm.run_bagmess(["--state", str(sp), "--no-market", "--answers", str(tmp_path / "g.json"), "--explain", "old helm"])
    text = capsys.readouterr().out
    assert "Old Helm (item level 40" in text and "  E yes  green, 250 seals" in text


def test_glamour_command_round_trip(sheets, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    answers = tmp_path / "g.json"
    assert bm.run_bagmess(["glamour", "yes", "Old", "Helm", "--answers", str(answers)]) == 0
    assert bm.load_answers(answers) == {"yes": {100}, "no": set()}
    assert bm.run_bagmess(["glamour", "no", "old helm", "--answers", str(answers)]) == 0
    assert bm.load_answers(answers) == {"yes": set(), "no": {100}}
    assert bm.run_bagmess(["glamour", "yes", "Helm", "--answers", str(answers)]) == 1   # three match
    assert "Old Helm: glamour no" in capsys.readouterr().out


def test_keep_command_round_trip_and_the_next_run_keeps_it(sheets, tmp_path, monkeypatch, capsys):
    """#9: `bagmess keep` works like `cleanup keep`: by name, in a file that outlives the dump."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(bm, "recipe_needs_for", lambda *a, **k: None)
    keep = tmp_path / "keep.json"
    adv.save_keep(keep, {5})                                  # a cleanup keep (a food) is left alone
    assert bm.run_bagmess(["keep", "Old", "Helm", "--keep-file", str(keep)]) == 0
    assert adv.load_keep(keep) == {5, 100}
    assert bm.run_bagmess(["keep", "Helm", "--keep-file", str(keep)]) == 1      # three match
    assert bm.run_bagmess(["keep", "Boiled Egg", "--keep-file", str(keep)]) == 1   # not gear
    assert 'advisor.py cleanup keep "ITEM NAME"' in capsys.readouterr().err
    assert bm.run_bagmess(["keep", "--list", "--keep-file", str(keep)]) == 0
    assert capsys.readouterr().out.strip() == "kept gear: Old Helm"

    state = {"writtenAt": "2026-09-27T18:00:00Z", "jobLevels": {"GLA": 50, "PLD": 50, "ARM": 35}, "gearsets": [],
             "inventory": [{"container": "Inventory1", "slot": 0, "itemId": 100, "quantity": 1},
                           {"container": "Inventory1", "slot": 1, "itemId": 101, "quantity": 1}],
             "retainers": {}}
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    args = ["--state", str(sp), "--no-market", "--no-legend", "--answers", str(tmp_path / "g.json"), "--keep-file", str(keep)]
    assert bm.run_bagmess(args) == 0
    text = capsys.readouterr().out
    assert "kept: Old Helm" in text and "EXPERT" not in text

    assert bm.run_bagmess(["unkeep", "old helm", "--keep-file", str(keep)]) == 0
    assert adv.load_keep(keep) == {5}
    assert "Old Helm: no longer kept" in capsys.readouterr().out
    assert bm.run_bagmess(args) == 0
    text = capsys.readouterr().out
    assert "EXPERT" in text and "kept: " not in text


def test_advisor_dispatches_bagmess(monkeypatch):
    seen = []
    monkeypatch.setattr(bm, "run_bagmess", lambda argv: seen.append(argv) or 0)
    assert adv.run(["bagmess", "--no-market"]) == 0
    assert seen == [["--no-market"]]


# --------------------------------------------------------------------------
# E and S against the game's rules (research 2026-10-01, #33)
# --------------------------------------------------------------------------

def test_desynthesis_needs_the_repair_class_at_level_30():
    """AutoRetainer's TaskDesynthItems: ClassJobLevels[ClassJobRepair] >= 30, plus quest 65688."""
    data = make_data(gear(1, "Old Helm", 40, 40, TANKS, desynth=True, repair_job="ARM"), gear(9, "Best", 90, 50, TANKS))
    ps = [piece(0, 1), piece(9, 9)]
    assert run(ps, data, {"PLD": 50, "ARM": 29, "BSM": 90})[0][0].action != bm.DESYNTH
    v = run(ps, data, {"PLD": 50, "ARM": 30})[0][0]
    assert v.action == bm.DESYNTH and "Gone to Pieces assumed done" in v.trace[-1][2]
    v = run(ps, data, {"PLD": 50, "ARM": 30}, progress={"desynthesisUnlocked": False, "grandCompanyRank": 9})[0][0]
    assert v.action != bm.DESYNTH and any("Gone to Pieces" in t[2] for t in v.trace if t[0] == "S")
    v = run(ps, data, {"PLD": 50, "ARM": 30}, progress={"desynthesisUnlocked": True, "grandCompanyRank": 9})[0][0]
    assert v.action == bm.DESYNTH and "assumed" not in v.trace[-1][2]


def test_expert_delivery_needs_rank_6_and_takes_off_hand_tools():
    """AutoRetainer's GCContinuation (rank >= 6). Off-hand tools are accepted: the game listed six Militia
    tools on 2026-10-01, whatever AllaganLib's CanTryOn says."""
    data = make_data(gear(1, "Green Helm", 40, 40, TANKS, rarity=2, price_low=5),
                     gear(2, "Green Mortar", 40, 40, ALL, slot="OffHand", rarity=2, price_low=5),
                     gear(9, "Best", 90, 50, TANKS), gear(8, "Best Shield", 90, 50, TANKS, slot="OffHand"))
    ps = [piece(0, 1), piece(1, 2, "ArmoryOffHand"), piece(9, 9), piece(8, 8, "ArmoryOffHand")]
    v, _ = run(ps, data, {"PLD": 50})
    assert v[0].action == bm.EXPERT and "rank unknown" in [t for t in v[0].trace if t[0] == "E"][0][2]
    assert v[1].action == bm.EXPERT
    v, _ = run(ps, data, {"PLD": 50}, progress={"grandCompanyRank": 5, "desynthesisUnlocked": True})
    assert v[0].action != bm.EXPERT and "rank 6" in [t for t in v[0].trace if t[0] == "E"][0][2]


def test_bagmess_warns_when_saddlebag_not_read_and_not_when_read_empty(sheets, tmp_path, monkeypatch, capsys):
    """bagmess searches the saddlebag, so report and --explain must warn when unread and stay quiet when read and empty."""
    from datetime import datetime, timezone
    now = datetime(2026, 9, 27, 18, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    monkeypatch.setattr(bm, "recipe_needs_for", lambda *a, **k: None)

    base = {
        "writtenAt": now.isoformat(),
        "character": {"name": "Fixture Character", "world": "Gilgamesh"},
        "jobLevels": {"GLA": 50, "PLD": 50, "ARM": 35},
        "gearsets": [],
        "inventory": [{"container": "ArmoryHead", "slot": 0, "itemId": 100, "quantity": 1}],
        "retainers": {},
        "armoire": {"seenAt": now.isoformat(), "complete": True, "items": []},
    }

    # 1. Unread dump (older format without saddlebagLoaded) warns in header, report, JSON, and --explain.
    assert any("WARNING: saddlebag was not read in this dump; open it once in game" in ln
               for ln in bm.header_lines(base, {"PLD": 50}, "x", None, now=now))
    unread_sp = tmp_path / "unread.json"
    unread_sp.write_text(json.dumps(base), encoding="utf-8")
    out_json = tmp_path / "unread_out.json"
    assert bm.run_bagmess(["--state", str(unread_sp), "--no-market", "--no-legend",
                           "--answers", str(tmp_path / "g.json"), "--json", str(out_json)]) == 0
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in capsys.readouterr().out
    assert json.loads(out_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is False

    assert bm.run_bagmess(["--state", str(unread_sp), "--no-market",
                           "--answers", str(tmp_path / "g.json"), "--explain", "New Helm"]) == 0
    explain_unread = capsys.readouterr().out
    assert "WARNING: saddlebag was not read in this dump; open it once in game" in explain_unread
    assert "no piece of that item is in the dump" in explain_unread

    # 2. Read and empty (saddlebagLoaded=True): no warning in header, report, JSON, or --explain.
    empty_state = dict(base, saddlebagLoaded=True)
    assert not any("WARNING:" in ln for ln in bm.header_lines(empty_state, {"PLD": 50}, "x", None, now=now))
    empty_sp = tmp_path / "empty.json"
    empty_sp.write_text(json.dumps(empty_state), encoding="utf-8")
    empty_json = tmp_path / "empty_out.json"
    assert bm.run_bagmess(["--state", str(empty_sp), "--no-market", "--no-legend",
                           "--answers", str(tmp_path / "g.json"), "--json", str(empty_json)]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out
    assert json.loads(empty_json.read_text(encoding="utf-8"))["meta"]["saddlebagRead"] is True

    assert bm.run_bagmess(["--state", str(empty_sp), "--no-market",
                           "--answers", str(tmp_path / "g.json"), "--explain", "New Helm"]) == 0
    assert "saddlebag was not read" not in capsys.readouterr().out

    # 3. Older dump with a SaddleBag1 item: no warning.
    with_saddle = dict(base, inventory=base["inventory"] + [
        {"container": "SaddleBag1", "slot": 0, "itemId": 101, "quantity": 1}
    ])
    assert not any("WARNING:" in ln for ln in bm.header_lines(with_saddle, {"PLD": 50}, "x", None, now=now))


def test_bagmess_takes_cleanups_keep_spellings(sheets, tmp_path, monkeypatch, capsys):
    """TOF-30: keep list and keep forget work for gear as they do for materials."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    opts = ["--keep-file", str(tmp_path / "keep.json")]
    assert adv.run(["bagmess", "keep", "Old Helm", *opts]) == 0
    capsys.readouterr()
    assert adv.run(["bagmess", "keep", "list", *opts]) == 0
    assert capsys.readouterr().out.strip() == "kept gear: Old Helm"
    assert adv.run(["bagmess", "keep", "forget", "Old Helm", *opts]) == 0
    assert adv.load_keep(tmp_path / "keep.json") == set()


def _verdicts_with_gear(sheets, tmp_path, monkeypatch, **change):
    """advisor verdicts over the synthetic fixture plus a little gear: (exit code, verdicts.json)."""
    from advisor import test_advisor as ta
    ta.write_mini_sheets(tmp_path / "cache" / "csv")
    with open(tmp_path / "cache" / "csv" / "Item.csv", "a", encoding="utf-8", newline="") as f:
        # The game has one Item sheet: the materials' reader knows the gear pieces too.
        csv.writer(f).writerows([i, n.lower(), n.lower(), "", n, 999, 0, 10, 1, 50, 0, 0, False, False, False, False, 3]
                                for i, n in ((100, "Old Helm"), (101, "New Helm")))
    monkeypatch.setattr(adv, "fetch_sheet_text", lambda name: (_ for _ in ()).throw(RuntimeError(f"offline: {name}")))
    state = json.loads(ta.FIXTURE.read_text(encoding="utf-8"))
    state["jobLevels"] = {"GLA": 50, "PLD": 50, "ARM": 35}
    state["armoire"] = {"seenAt": "2026-09-27T17:00:00Z", "complete": True, "items": []}
    state["inventory"] += [
        {"container": "ArmoryHead", "slot": 0, "itemId": 101, "quantity": 1},          # New Helm, best
        {"container": "Inventory3", "slot": 0, "itemId": 101, "quantity": 1},          # a second New Helm
        {"container": "Inventory3", "slot": 1, "itemId": 100, "quantity": 1},          # Old Helm, green
    ]
    state.update(change)
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    out = tmp_path / "verdicts.json"
    rc = adv.run(["verdicts", "--state", str(sp), "--cache-dir", str(tmp_path / "cache"), "--no-market",
                  "--no-positions", "--no-shops", "--keep-file", str(tmp_path / "none.json"),
                  "--answers", str(tmp_path / "g.json"), "--out", str(out)])
    return rc, json.loads(out.read_text(encoding="utf-8"))["verdicts"]


def test_verdicts_export_carries_gear_beside_materials(sheets, tmp_path, monkeypatch):
    """Hovering gear shows bagmess's advice, and a spare never hides the kept copy."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    (tmp_path / "g.json").write_text('{"yes": [], "no": [100, 101]}', encoding="utf-8")   # both looks answered
    rc, verdicts = _verdicts_with_gear(sheets, tmp_path, monkeypatch)
    assert rc == 0
    assert verdicts["100:nq"] == {"itemId": 100, "hq": False, "name": "Old Helm", "action": "EXPERT",
                                  "summary": "Hand in for seals: green: 250 seals", "marketMin": None, "askPrice": None,
                                  "quantity": 1, "where": ["Bags"], "askLook": False, "line": "Safe to remove: no job needs it", "remove": "safe",
                                  "stacks": [{"container": "Inventory3", "slot": 1, "amount": 1, "decision": "safe"}]}
    assert verdicts["101:nq"]["quantity"] == 2
    assert verdicts["101:nq"]["where"] == ["Armoury Head", "Bags"]
    assert verdicts["101:nq"]["action"] == "KEEP"
    assert verdicts["101:nq"]["summary"] == ("2 copies differ. Keep 1 (Armoury Head): best for PLD 50"
                                             " | Desynthesize 1 (Bags): as ARM")
    assert verdicts["5540:nq"]["name"] == "Obsidian" and verdicts["5540:nq"]["action"] == "LIST"


def test_hover_line_keeps_a_stored_copy_beside_its_carried_spare():
    """Hovering must not advise handing in without naming the stored copy."""
    data = make_data(gear(1, "Artifact Helm", 50, 50, TANKS, rarity=2, price_low=5),
                     gear(9, "Best Helm", 90, 50, TANKS), armoire={1})
    v, _ = run([piece(0, 1, "Armoire"), piece(1, 1, "Inventory1"), piece(9, 9)], data, {"PLD": 55})
    entry = bm.hover_entries(list(v.values()), data, None)["1:nq"]
    assert entry["action"] == bm.STORED
    assert entry["summary"] == ("2 copies differ. Leave in storage 1 (Armoire): stays in the armoire"
                                " | Hand in for seals 1 (Bags): green: 500 seals")


@pytest.mark.parametrize("change, missing", [({"errors": ["gearsets"]}, "gear sets"),
                                             ({"errors": ["jobLevels"]}, "job levels"),
                                             ({"completedRecipes": None}, "crafting recipes")])
def test_verdicts_export_will_not_advise_disposal_on_a_failed_keep_check(sheets, tmp_path, monkeypatch,
                                                                         change, missing):
    """A section the plugin could not read must not cost needed gear."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    rc, verdicts = _verdicts_with_gear(sheets, tmp_path, monkeypatch, **change)
    assert rc == 0
    assert verdicts["100:nq"]["action"] == "ASK"
    assert verdicts["100:nq"]["summary"].startswith(f"Not checked ({missing}), do not get rid of it yet. ")


@pytest.mark.parametrize("command", [["verdicts", "--out"], ["cleanup", "--verdicts"]])
def test_an_armoury_only_snapshot_still_replaces_the_advice(sheets, tmp_path, monkeypatch, command):
    """Old advice must not stay when only armoury gear is left."""
    from advisor import test_advisor as ta
    ta.write_mini_sheets(tmp_path / "cache" / "csv")
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    state = {"writtenAt": "2026-09-27T18:00:00Z", "jobLevels": {"PLD": 50}, "completedRecipes": [], "retainers": {},
             "character": {"contentId": 18000000000000001},
             "inventory": [{"container": "ArmoryHead", "slot": 0, "itemId": 101, "quantity": 1}]}
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    out = tmp_path / "verdicts.json"
    rc = adv.run([command[0], "--state", str(sp), "--cache-dir", str(tmp_path / "cache"), "--no-market",
                  "--no-positions", "--no-shops", "--no-table", "--keep-file", str(tmp_path / "none.json"),
                  "--answers", str(tmp_path / "g.json"), command[1], str(out)])
    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["verdicts"]["101:nq"]["action"] == "KEEP"
    assert payload["characterContentId"] == "18000000000000001"


def test_verdicts_export_reads_the_snapshot_once(sheets, tmp_path, monkeypatch):
    """The plugin rewrites state.json while the export runs."""
    load_static = adv.load_static

    def rewrite_then_load(csv_dir):   # between the materials' read of the dump and the gear's
        (tmp_path / "state.json").write_text("{}", encoding="utf-8")
        return load_static(csv_dir)
    monkeypatch.setattr(adv, "load_static", rewrite_then_load)
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    rc, verdicts = _verdicts_with_gear(sheets, tmp_path, monkeypatch)
    assert rc == 0 and verdicts["101:nq"]["action"] == "KEEP"


def test_verdicts_export_downloads_each_sheet_once_on_refresh(sheets, tmp_path, monkeypatch):
    """--refresh-static must not fetch the shared sheets again for gear."""
    from advisor import test_advisor as ta
    source = tmp_path / "source"
    ta.write_mini_sheets(source)
    fetched = []

    def serve(name):
        fetched.append(name)
        path = source / f"{name}.csv"
        return (path if path.exists() else sheets / f"{name}.csv").read_text(encoding="utf-8") \
            if path.exists() or (sheets / f"{name}.csv").exists() else "#\n"
    monkeypatch.setattr(adv, "fetch_sheet_text", serve)
    sp = tmp_path / "state.json"
    sp.write_text(ta.FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    assert adv.run(["verdicts", "--state", str(sp), "--cache-dir", str(tmp_path / "cache"), "--no-market",
                    "--no-positions", "--no-shops", "--refresh-static", "--keep-file", str(tmp_path / "none.json"),
                    "--answers", str(tmp_path / "g.json"), "--out", str(tmp_path / "v.json")]) == 0
    assert "Cabinet" in fetched and sorted(fetched) == sorted(set(fetched))


def test_verdicts_export_keeps_materials_when_gear_sheets_are_missing(sheets, tmp_path, monkeypatch, capsys):
    """Agents already read the material lines; a failed gear download must not take them away."""
    def offline(*a, **k):
        raise RuntimeError("no network")
    monkeypatch.setattr(bm, "ensure_gear_sheets", offline)
    rc, verdicts = _verdicts_with_gear(sheets, tmp_path, monkeypatch)
    assert rc == 0
    assert "101:nq" not in verdicts and verdicts
    assert "gear is left out of verdicts.json (no network)" in capsys.readouterr().err


def test_synced_look_only_applies_without_local_or_explicit_answers(sheets, tmp_path, monkeypatch):
    """The same gear advice should follow a synced snapshot unless this machine overrides it."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    local = tmp_path / "glamour.json"
    monkeypatch.setattr(bm, "DEFAULT_ANSWERS", local)
    _verdicts_with_gear(sheets, tmp_path, monkeypatch, glamour={"yes": [100], "no": []})
    dest = tmp_path / "verdicts.json"

    def helm(*extra):
        assert adv.run(["verdicts", "--state", str(tmp_path / "state.json"), "--cache-dir", str(tmp_path / "cache"),
                        "--no-market", "--no-positions", "--no-shops", "--out", str(dest), *extra]) == 0
        return json.loads(dest.read_text())["verdicts"]["100:nq"]["action"]

    assert helm() == "DRESSER"
    assert helm("--answers", str(local)) == "ASK"   # its look not asked yet
    bm.save_answers(local, {"yes": set(), "no": {100}})
    assert helm() == "EXPERT"


def test_hover_entries_use_plain_words_while_cli_keeps_command_hints():
    """In-game hover and To do summaries avoid terminal commands; bagmess CLI keeps them for agents."""
    none = frozenset()
    data = make_data(
        gear(1, "Keepsake Axe", 10, 10, TANKS, slot="MainHand", stats=none, untradable=True),
        gear(2, "Kept Gloves", 10, 10, TANKS, slot="Hands", stats=none, untradable=True),
        gear(3, "Artifact Helm", 50, 50, TANKS, rarity=2, price_low=5),
        gear(4, "Spiritbond Boots", 10, 10, TANKS, slot="Feet", stats=none, untradable=True),
        gear(5, "Worn Tunic", 10, 10, TANKS, slot="Body", stats=none, untradable=True),
        gear(9, "Best Helm", 90, 50, TANKS),
        gear(10, "Best Axe", 90, 50, TANKS, slot="MainHand"),
        armoire={3},
    )
    ps = [
        piece(0, 1, "ArmoryMainHand"),
        piece(1, 2, "Inventory1"),
        piece(2, 3, "ArmoryHead"),
        piece(3, 4, "Inventory1", spiritbond=bm.FULL_SPIRITBOND),
        piece(4, 5, "EquippedItems"),
        piece(5, 5, "Inventory2"),
        piece(6, 9, "ArmoryHead"),
        piece(7, 10, "ArmoryMainHand"),
    ]
    v, _ = run(ps, data, {"PLD": 55}, kept={2, 4}, armoire_read=False)
    verdict_list = list(v.values())
    bm.apply_sell(verdict_list, data, None)

    entries = bm.hover_entries(verdict_list, data, None)
    assert entries["1:nq"]["action"] == bm.ASK
    assert entries["1:nq"]["summary"] == (
        "Your call: nobody buys it: choose in Inventory Advisor "
        "(Yes recommends the glamour dresser, No recommends discarding, or Keep)"
    )
    assert entries["2:nq"]["action"] == bm.KEEP
    assert entries["2:nq"]["summary"] == "Keep: You chose to keep this item."
    assert entries["3:nq"]["action"] == bm.ASK
    assert entries["3:nq"]["summary"] == (
        "Your call: armoire not read: use the armoire at an inn once, then press Refresh"
    )
    assert entries["4:nq"]["action"] == bm.KEEP
    assert entries["4:nq"]["summary"] == "Keep: You chose to keep this item; convert to materia (100% spiritbond)"
    assert entries["5:nq"]["summary"] == (
        "2 copies differ. Keep 1 (Equipped): wearing it | "
        "Your call 1 (Bags): nobody buys it: choose in Inventory Advisor "
        "(Yes recommends the glamour dresser, No recommends discarding, or Keep)"
    )
    for entry in entries.values():
        summary = entry["summary"]
        assert "bagmess" not in summary
        assert "glamour yes" not in summary
        assert "glamour no" not in summary
        assert "`keep`" not in summary

    report = bm.format_report(verdict_list, [], data, [], [], show_keep=True, legend=False)
    assert bm.ASK_GLAMOUR_WHY in report
    assert bm.ARMOIRE_NOT_READ in report
    explain = bm.format_explain(verdict_list, data, {1, 2, 3})
    assert bm.ASK_GLAMOUR_WHY in explain
    assert bm.KEPT_WHY in explain
    assert bm.ARMOIRE_NOT_READ in explain


def test_verdicts_export_writes_plain_words_for_ask_kept_and_unread_armoire_gear(sheets, tmp_path, monkeypatch):
    """verdicts.json carries plain words end-to-end for ASK, kept gear, and unread armoire gear."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    from advisor import test_advisor as ta
    ta.write_mini_sheets(tmp_path / "cache" / "csv")
    monkeypatch.setattr(adv, "fetch_sheet_text", lambda name: (_ for _ in ()).throw(RuntimeError(f"offline: {name}")))

    # The game has one Item sheet: cleanup's copy knows the kept helm is gear too.
    cleanup_items = tmp_path / "cache" / "csv" / "Item.csv"
    with open(cleanup_items, encoding="utf-8", newline="") as f:
        columns = next(csv.reader(f))
    with open(cleanup_items, "a", encoding="utf-8", newline="") as f:
        csv.DictWriter(f, columns, restval=0).writerow({"#": 100, "Name": "Old Helm", "EquipSlotCategory": 3})

    # Add an untradable, zero-price glamour piece (103) to trigger ASK nobody-buys-it.
    with open(sheets / "Item.csv", "a", encoding="utf-8", newline="") as f:
        csv.writer(f).writerow(
            [103, "Ceremonial Helm", 10, 10, 59, 3, 1, True, False, False, 0, 0, 10, True, 0, 0, 0, 0, 0, 0]
        )

    keep_path = tmp_path / "keep.json"
    adv.save_keep(keep_path, {100})
    state = json.loads(ta.FIXTURE.read_text(encoding="utf-8"))
    state["jobLevels"] = {"GLA": 50, "PLD": 50, "ARM": 35}
    state["armoire"] = None
    state["inventory"] += [
        {"container": "ArmoryHead", "slot": 0, "itemId": 101, "quantity": 1},
        {"container": "Inventory3", "slot": 0, "itemId": 100, "quantity": 1},
        {"container": "Inventory3", "slot": 1, "itemId": 102, "quantity": 1},
        {"container": "Inventory3", "slot": 2, "itemId": 103, "quantity": 1},
    ]
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    out = tmp_path / "verdicts.json"
    rc = adv.run([
        "verdicts", "--state", str(sp), "--cache-dir", str(tmp_path / "cache"), "--no-market",
        "--no-positions", "--no-shops", "--keep-file", str(keep_path),
        "--answers", str(tmp_path / "g.json"), "--out", str(out),
    ])
    assert rc == 0
    verdicts = json.loads(out.read_text(encoding="utf-8"))["verdicts"]
    assert verdicts["100:nq"]["summary"] == "Keep: You chose to keep this item."
    assert verdicts["100:nq"]["askLook"] is False
    assert verdicts["102:nq"]["summary"] == (
        "Your call: armoire not read: use the armoire at an inn once, then press Refresh"
    )
    assert verdicts["102:nq"]["askLook"] is False
    assert verdicts["103:nq"]["summary"] == (
        "Your call: nobody buys it: choose in Inventory Advisor "
        "(Yes recommends the glamour dresser, No recommends discarding, or Keep)"
    )
    assert verdicts["103:nq"]["askLook"] is True


def test_hover_entries_mark_ask_look_for_every_look_question_and_outfit():
    """Every entry asking the look question (including multi-copy KEEP+ASK) or OUTFIT sets askLook=True;
    unread armoire, NOT CHECKED disposals, and ordinary actions set askLook=False."""
    none = frozenset()
    data = make_data(
        gear(1, "Keepsake Axe", 10, 10, TANKS, slot="MainHand", stats=none, untradable=True),
        gear(2, "Worn Tunic", 10, 10, TANKS, slot="Body", stats=none, untradable=True),
        gear(3, "Outfit Helm", 10, 10, TANKS, slot="Head", stats=none, untradable=True),
        gear(4, "Outfit Coat", 10, 10, TANKS, slot="Body", stats=none, untradable=True),
        gear(5, "Artifact Helm", 50, 50, TANKS, rarity=2, price_low=5),
        gear(6, "Dungeon Helm", 50, 50, TANKS, slot="Head", rarity=2, price_low=5),
        gear(7, "Melded Helm", 10, 10, TANKS, slot="Head", stats=none, untradable=True),
        gear(8, "Wanted Mask", 10, 10, TANKS, slot="Head", stats=none, untradable=True),
        gear(9, "Best Helm", 90, 50, TANKS),
        gear(10, "Best Axe", 90, 50, TANKS, slot="MainHand"),
        armoire={5},
    )
    data.outfits = {900: [3, 4]}
    data.outfit_names = {900: "Fixture Attire"}
    ps = [
        piece(0, 1, "ArmoryMainHand"),
        piece(1, 2, "EquippedItems"),
        piece(2, 2, "Inventory2"),
        piece(3, 3, "Inventory1"),
        piece(4, 4, "EquippedItems"),
        piece(5, 4, "Inventory1"),
        piece(6, 5, "ArmoryHead"),
        piece(7, 6, "Inventory1"),
        piece(8, 7, "Inventory1", materia=2),
        piece(9, 8, "Inventory1"),
        piece(10, 9, "ArmoryHead"),
        piece(11, 10, "ArmoryMainHand"),
    ]
    gearsets = [{"id": 0, "name": "Tank", "classJob": "PLD", "items": [{"slot": "Head", "itemId": 7, "hq": False}]}]
    v, _ = run(ps, data, {"PLD": 55}, gearsets=gearsets, answers={"yes": {8}, "no": {7}}, armoire_read=False)
    verdict_list = list(v.values())
    bm.apply_sell(verdict_list, data, None)

    entries = bm.hover_entries(verdict_list, data, None)
    assert entries["1:nq"]["action"] == bm.ASK and entries["1:nq"]["askLook"] is True
    assert entries["2:nq"]["action"] == bm.KEEP and entries["2:nq"]["askLook"] is True
    assert "choose in Inventory Advisor" in entries["2:nq"]["summary"]
    assert entries["3:nq"]["action"] == bm.OUTFIT and entries["3:nq"]["askLook"] is True
    assert entries["4:nq"]["action"] == bm.KEEP and entries["4:nq"]["askLook"] is True
    assert "Save for an outfit 1 (Bags):" in entries["4:nq"]["summary"]
    assert entries["5:nq"]["action"] == bm.ASK and entries["5:nq"]["askLook"] is False
    assert entries["6:nq"]["action"] == bm.EXPERT and entries["6:nq"]["askLook"] is False
    assert entries["7:nq"]["action"] == "DISCARD" and entries["7:nq"]["askLook"] is False
    assert entries["8:nq"]["action"] == bm.DRESSER and entries["8:nq"]["askLook"] is False
    assert bm.why_text(v[8]) == "nobody buys it; retrieve 2 materia first; in gearset Tank (update it first)"
    assert bm.hover_why_text(v[8]) == bm.why_text(v[8])

    unchecked_entries = bm.hover_entries(verdict_list, data, None, unchecked=["gear sets"])
    assert unchecked_entries["6:nq"]["action"] == bm.ASK
    assert unchecked_entries["6:nq"]["summary"].startswith("Not checked (gear sets), do not get rid of it yet.")
    assert unchecked_entries["6:nq"]["askLook"] is False

    v_refused, _ = run(ps, data, {"PLD": 55}, gearsets=gearsets, answers={"yes": {8}, "no": {3, 7}}, armoire_read=False)
    refused_list = list(v_refused.values())
    bm.apply_sell(refused_list, data, None)
    refused_entries = bm.hover_entries(refused_list, data, None)
    assert refused_entries["3:nq"]["action"] == "DISCARD"
    assert refused_entries["3:nq"]["askLook"] is False


def test_verdicts_export_outfit_refusal_and_multicopy_keep_ask(sheets, tmp_path, monkeypatch):
    """End-to-end verdicts export marks multi-copy KEEP+ASK and OUTFIT with askLook,
    omits askLook on materials, and glamour no/forget toggles an outfit piece out and back."""
    monkeypatch.setattr(bm, "ensure_gear_sheets", lambda *a, **k: sheets)
    from advisor import test_advisor as ta
    ta.write_mini_sheets(tmp_path / "cache" / "csv")
    monkeypatch.setattr(adv, "fetch_sheet_text", lambda name: (_ for _ in ()).throw(RuntimeError(f"offline: {name}")))

    with open(sheets / "Item.csv", "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow([103, "Ceremonial Helm", 10, 10, 59, 3, 1, True, False, False, 0, 0, 10, True, 0, 0, 0, 0, 0, 0])
        w.writerow([104, "Outfit Helm", 10, 10, 59, 3, 1, True, False, False, 0, 0, 10, True, 0, 0, 0, 0, 0, 0])
        w.writerow([901, "Fixture Outfit", 1, 1, 0, 0, 1, True, False, False, 0, 0, 0, False, 0, 0, 0, 0, 0, 0])
    with open(sheets / "MirageStoreSetItem.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["#", "MainHand", "OffHand", "Head", "Body", "Hands", "Legs", "Feet"])
        w.writerow([901, 0, 0, 104, 0, 0, 0, 0])

    answers_path = tmp_path / "g.json"
    state = json.loads(ta.FIXTURE.read_text(encoding="utf-8"))
    state["jobLevels"] = {"GLA": 50, "PLD": 50, "ARM": 35}
    state["armoire"] = {"seenAt": "2026-09-27T17:00:00Z", "complete": True, "items": []}
    state["inventory"] += [
        {"container": "ArmoryHead", "slot": 0, "itemId": 101, "quantity": 1},
        {"container": "EquippedItems", "slot": 0, "itemId": 103, "quantity": 1},
        {"container": "Inventory3", "slot": 0, "itemId": 103, "quantity": 1},
        {"container": "Inventory3", "slot": 1, "itemId": 104, "quantity": 1},
    ]
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps(state), encoding="utf-8")
    out = tmp_path / "verdicts.json"

    def export_verdicts():
        rc = adv.run([
            "verdicts", "--state", str(sp), "--cache-dir", str(tmp_path / "cache"), "--no-market",
            "--no-positions", "--no-shops", "--keep-file", str(tmp_path / "none.json"),
            "--answers", str(answers_path), "--out", str(out),
        ])
        assert rc == 0
        return json.loads(out.read_text(encoding="utf-8"))["verdicts"]

    verdicts = export_verdicts()
    assert "askLook" not in verdicts["5540:nq"]
    assert verdicts["103:nq"]["action"] == "KEEP"
    assert verdicts["103:nq"]["askLook"] is True
    assert "choose in Inventory Advisor" in verdicts["103:nq"]["summary"]
    assert verdicts["104:nq"]["action"] == "OUTFIT"
    assert verdicts["104:nq"]["askLook"] is True

    assert adv.run(["bagmess", "glamour", "no", "104", "--answers", str(answers_path)]) == 0
    refused = export_verdicts()
    assert refused["104:nq"]["action"] == "DISCARD"
    assert refused["104:nq"]["askLook"] is False

    assert adv.run(["bagmess", "glamour", "forget", "104", "--answers", str(answers_path)]) == 0
    restored = export_verdicts()
    assert restored["104:nq"]["action"] == "OUTFIT"
    assert restored["104:nq"]["askLook"] is True
