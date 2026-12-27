#!/usr/bin/env python
"""How good the advice is on one state.json, as counts only: no item, character or retainer names.

It runs the advisor's own commands into a temporary folder and counts what they say. It changes
nothing of the player's: verdicts.json goes to the temporary folder, and the timed Keep press works on
a copy of the keep file. The advisor's download cache is read and filled as any run does.

  python tools/plan_counts.py [--state state.json] [--keep-file keep.json] [--no-market] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from advisor import advisor as adv  # noqa: E402

SELL = {"LIST", "VENDOR", "DISCARD"}
KEEP_OR_LEAVE = {"KEEP", "STORED"}
# Slots per place. A second saddlebag is bought, so it counts only once something is in it.
BAG_SLOTS, SADDLE_SLOTS, RETAINER_SLOTS = 140, 70, 175
# A use the sheets do not show, so "no recipe uses it" proves nothing about these.
UNPROVEN = {"Catalyst", "Demimateria", "Miscellany", "Seasonal Miscellany"}


class CommandFailed(RuntimeError):
    pass


def run(*words: str) -> float:
    """One advisor command; returns how long it took. Its output can name items, so none is shown."""
    start = time.perf_counter()
    done = subprocess.run([sys.executable, str(ROOT / "advisor" / "advisor.py"), *words],
                          capture_output=True, check=False)
    if done.returncode != 0:
        raise CommandFailed(f"advisor {words[0]} failed with exit code {done.returncode}; run it yourself to see why")
    return time.perf_counter() - start


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def against_a_keep(candidates: list[dict], verdicts: dict, pieces: list[dict], rules: adv.KeepRules,
                   data: adv.StaticData, inv: adv.Inventory) -> list[bool]:
    """For each market candidate: whether another answer keeps what it offers."""
    held = adv.kept_units(rules, data, inv.entries)
    spare: Counter = Counter()
    for e in inv.entries:
        g = adv.cleanup_group(e)
        if g is not None and not g[1]:
            spare[(e.item_id, e.hq)] += e.quantity - held.get(id(e), 0)
    listed = Counter((p["itemId"], p["hq"]) for p in pieces if p["action"] == "LIST")
    out = []
    for c in candidates:
        key = (c["itemId"], c["hq"])
        line = verdicts.get(adv.verdict_key(*key)) or {}
        spare[key] -= c["quantity"]
        if adv.is_gear(data, c["itemId"]):
            listed[key] -= 1
            out.append(listed[key] < 0 or line.get("summary", "").startswith("Not checked"))
        else:
            # A partly kept item reads KEEP with "Keep: N of them.": offering what is over N is right.
            partly = re.match(r"Keep: \d+ of them\.", line.get("summary", "")) is not None
            out.append(spare[key] < 0 or line.get("action") in ("CRAFT", "USE")
                       or (line.get("action") == "KEEP" and not partly))
    return out


def needed_by_the_log(data: adv.StaticData, completed: set[int]) -> set[int]:
    """Everything an unfinished level recipe takes, through any number of steps. Walked here on its
    own, not read from the advice it checks."""
    todo = [r for r in data.recipes.values() if r.level_log and r.id not in completed]
    seen = {r.id for r in todo}
    out: set[int] = set()
    while todo:
        for item_id, _ in todo.pop().ingredients:
            out.add(item_id)
            for rid in data.craftable.get(item_id, []):
                if rid not in seen:
                    seen.add(rid)
                    todo.append(data.recipes[rid])
    return out


def safe_without_proof(verdicts: dict, data: adv.StaticData, inv: adv.Inventory, rules: adv.KeepRules) -> tuple[int, int]:
    """(stacks called safe, those of them something speaks against)."""
    needed = needed_by_the_log(data, inv.completed or set())
    in_a_gearset = {i["itemId"] for g in inv.raw.get("gearsets") or [] for i in g.get("items") or []}
    held = [("", i) for i in inv.raw.get("inventory") or []]
    held += [(str(r.get("name") or f"retainer {rid}"), i)
             for rid, r in (inv.raw.get("retainers") or {}).items() for i in r.get("items") or []]
    melded = {(owner, i.get("container"), i.get("slot")) for owner, i in held if i.get("materia")}
    unlocks = inv.unlocks or {}
    safe = doubtful = 0
    for line in verdicts.values():
        item_id = line["itemId"]
        item = data.items.get(item_id)
        for stack in line.get("stacks", []):
            if stack["decision"] != "safe":
                continue
            safe += 1
            if item is None:
                doubtful += 1
                continue
            if adv.is_gear(data, item_id):
                doubtful += (item_id in in_a_gearset or bool(line.get("askLook"))
                             or (stack.get("retainer", ""), stack["container"], stack["slot"]) in melded)
                continue
            card = item.category == "Triple Triad Card"
            learned = bool(unlocks.get(item_id))
            used_otherwise = not data.uses.get(item_id) and item.category != "Materia" and not card \
                and not learned and item_id not in rules.amounts and (
                bool(item.item_action) or item.category in UNPROVEN)
            doubtful += (item_id in needed or item_id in rules.ids or bool(rules.kind_of(data, item_id))
                         or item.category == "Dye" or item.name.endswith(" Pigment")
                         or (item.untradable and not card) or (card and not learned)
                         or adv.always_kept(data, item_id) or used_otherwise)
    return safe, doubtful


def free_slots(inv: adv.Inventory) -> dict:
    """Free slots in each place the advisor has read; retainers in the order saved, without names."""
    used: dict[str, set] = {}
    for e in inv.entries:
        if e.container.startswith("Inventory"):
            place = "bags"
        elif "SaddleBag" in e.container:
            place = "saddlebag"
        elif e.container.startswith("RetainerPage"):
            place = e.owner
        else:
            continue
        used.setdefault(place, set()).add((e.container, e.slot))
    saddle = used.get("saddlebag", set())
    premium = any(c.startswith("Premium") for c, _ in saddle)
    return {
        "bags": BAG_SLOTS - len(used.get("bags", ())),
        "saddlebag": SADDLE_SLOTS * (2 if premium else 1) - len(saddle),
        "retainers": [RETAINER_SLOTS - len(used.get(name, ())) for name in inv.retainers],
    }


def stacks_by_place(verdicts: dict, inv: adv.Inventory, decision: str) -> dict:
    """Stacks with this decision in each place; retainers in the order saved."""
    found: Counter = Counter()
    for line in verdicts.values():
        for stack in line.get("stacks", []):
            if stack["decision"] != decision:
                continue
            container = stack["container"]
            if stack.get("retainer"):
                found[stack["retainer"]] += 1
            elif container.startswith("Inventory"):
                found["bags"] += 1
            elif "SaddleBag" in container:
                found["saddlebag"] += 1
            elif container.startswith("Armory"):
                found["armoury"] += 1
    return {"bags": found["bags"], "saddlebag": found["saddlebag"],
            "retainers": [found[name] for name in inv.retainers], "armoury": found["armoury"]}


def counts(args: argparse.Namespace, tmp: Path) -> dict:
    state = args.state or adv.default_state_path()
    common = ["--state", str(state), "--cache-dir", str(args.cache_dir), "--no-table"]
    market_opts = (["--no-market"] if args.no_market else []) + (["--world", args.world] if args.world else [])
    answers = ["--answers", str(args.answers)] if args.answers else []
    keep = ["--keep-file", str(args.keep_file)] if args.keep_file else []

    refresh = run("verdicts", *common, *keep, *answers, *market_opts, "--out", str(tmp / "verdicts.json"))
    run("market", *common, *keep, *answers, *market_opts, "--json", str(tmp / "market.json"))
    run("bagmess", *common, *keep, *answers, *market_opts, "--json", str(tmp / "bagmess.json"))
    run("cleanup", *common, *keep, *market_opts, "--json", str(tmp / "cleanup.json"))
    run("batch", *common, "--json", str(tmp / "batch.json"))

    # A Keep press in the plugin: one run saves the answer and writes the advice.
    pressed = tmp / "keep.json"
    real = args.keep_file or adv.DEFAULT_KEEP
    if real.exists():
        shutil.copyfile(real, pressed)
    inv = adv.load_state(state)
    data = adv.load_static(args.cache_dir / "csv")
    any_item = next((e.item_id for e in inv.entries
                     if e.item_id in data.items and not adv.is_gear(data, e.item_id)), None)
    press = None
    if any_item is not None:
        press = run("verdicts", *common, "--keep-file", str(pressed), *answers, *market_opts,
                    "--out", str(tmp / "after-press.json"), "--answer", "cleanup", "keep", str(any_item))

    payload = read(tmp / "verdicts.json")
    verdicts = payload["verdicts"]
    market = read(tmp / "market.json")
    pieces = read(tmp / "bagmess.json")["pieces"]
    cleanup = read(tmp / "cleanup.json")
    batch = read(tmp / "batch.json")
    rules = adv.report_rules(args.keep_file, inv.raw)

    candidates = market["candidates"]
    wrong = against_a_keep(candidates, verdicts, pieces, rules, data, inv)
    whole = {i for i in {e.item_id for e in inv.entries} if i in rules.ids or rules.kind_of(data, i)}
    stored = [r for g in cleanup["groups"] if g["name"] != adv.LISTED_GROUP for r in g["items"]]

    stacks = [e for e in inv.entries
              if e.container.startswith(("Inventory", "SaddleBag", "PremiumSaddleBag", "RetainerPage", "Armory"))
              or e.container in ("EquippedItems", "RetainerMarket")]
    ruled = {adv.verdict_key(c["itemId"], c["hq"]): c["targetPrice"] for c in candidates if c["targetPrice"] is not None}
    # A listing is not offered again, so its rule price is the reprice row's.
    ruled.update({adv.verdict_key(r["itemId"], r["hq"]): r["targetPrice"]
                  for r in market["reprice"] if r["targetPrice"] is not None})
    priced = [(k, v) for k, v in verdicts.items() if v["action"] == "LIST"
              and (v.get("marketMin") is not None or v.get("askPrice") is not None)]
    new_recipes = {c["recipeId"] for c in batch["crafts"]}
    shown = new_recipes & {r["recipeId"] for r in payload.get("recipes", [])}

    safe, doubtful = safe_without_proof(verdicts, data, inv, rules)
    words = [len(v["line"].split()) for v in verdicts.values() if v.get("line")]

    return {
        "safe": {"stacks": safe, "withoutProof": doubtful},
        "words": {"lines": len(words), "average": round(sum(words) / len(words), 1) if words else 0},
        "freeSlotsByPlace": free_slots(inv),
        "safeByPlace": stacks_by_place(verdicts, inv, "safe"),
        "moveByPlace": stacks_by_place(verdicts, inv, "move"),
        "recipesBelowGearset": sum(bool(r.get("tooLow")) for r in payload.get("recipes", [])),
        "sellSuggestions": {
            "offered": len(candidates),
            "againstAKeep": sum(wrong),
            "freeSlots": market["totalFreeSlots"],
            "againstAKeepInFreeSlots": sum(wrong[:market["totalFreeSlots"]]),
            "cleanupSellsSomethingKeptWhole": sum(r["action"] in SELL and r["itemId"] in whole for r in stored),
        },
        "hover": {"stacks": len(stacks),
                  "silent": sum(adv.verdict_key(e.item_id, e.hq) not in verdicts for e in stacks)},
        "price": {
            "sellLinesWithAPrice": len(priced),
            "differFromRulePrice": sum(k in ruled and v.get("askPrice") != ruled[k] for k, v in priced),
            "noRulePriceToCompare": sum(k not in ruled for k, _ in priced),
            "listings": len(market["reprice"]),
            "listingsWithKnownAskingPrice": sum(r["currentPrice"] is not None for r in market["reprice"]),
        },
        "toDo": {
            "entries": sum(not v.get("hoverOnly") for v in verdicts.values()),
            "keepOrLeave": sum(v["action"] in KEEP_OR_LEAVE and not v.get("hoverOnly") for v in verdicts.values()),
            "newRecipesCraftableNow": len(new_recipes),
            "newRecipesShown": len(shown),
        },
        "seconds": {"refresh": round(refresh, 1), "keepPress": None if press is None else round(press, 1)},
        "pricesChecked": market["pricesChecked"],
    }


def format_counts(c: dict) -> str:
    s, h, p, t, sec = c["sellSuggestions"], c["hover"], c["price"], c["toDo"], c["seconds"]
    free = c["freeSlotsByPlace"]

    def by_place(found: dict) -> str:
        return (f"bags {found['bags']}, saddlebag {found['saddlebag']}, "
                f"retainers {', '.join(map(str, found['retainers'])) or '-'}, armoury {found['armoury']}")

    return "\n".join([
        f"1. sell suggestions against a keep: {s['againstAKeep']} of {s['offered']} "
        f"({s['againstAKeepInFreeSlots']} of the first {s['freeSlots']}); "
        f"cleanup rows selling something kept whole: {s['cleanupSellsSomethingKeptWhole']}",
        f"2. stacks with no hover advice: {h['silent']} of {h['stacks']}",
        f"3. sell lines not showing the rule price: {p['differFromRulePrice']} of {p['sellLinesWithAPrice']} "
        f"({p['noRulePriceToCompare']} with none to compare); asking price known for "
        f"{p['listingsWithKnownAskingPrice']} of {p['listings']} listings",
        f"4. new recipes shown: {t['newRecipesShown']} of {t['newRecipesCraftableNow']}; "
        f"entries with something to do that mean keep or leave it: {t['keepOrLeave']} of {t['entries']}",
        f"5. seconds: refresh {sec['refresh']}, Keep press {sec['keepPress'] if sec['keepPress'] is not None else '-'}",
        f"6. safe stacks without proof: {c['safe']['withoutProof']} of {c['safe']['stacks']}",
        f"7. words per hover line: {c['words']['average']} on average over {c['words']['lines']} lines",
        f"8. free slots: bags {free['bags']}, saddlebag {free['saddlebag']}, "
        f"retainers {', '.join(map(str, free['retainers'])) or '-'}",
        f"9. safe stacks by place: {by_place(c['safeByPlace'])}",
        f"10. stacks to move by place: {by_place(c['moveByPlace'])}; "
        f"recipes above the saved gearset: {c['recipesBelowGearset']}",
    ] + ([] if c["pricesChecked"] else ["prices were not checked: counts that need them are not meaningful"]))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--state", type=Path, default=None, help="state.json to count (default: the plugin's)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR, help="the advisor's download cache")
    p.add_argument("--keep-file", type=Path, default=None, help="keep file (default: the advisor's)")
    p.add_argument("--answers", type=Path, default=None, help="glamour answers (default: the advisor's)")
    p.add_argument("--world", default=None, help="world or data center for prices")
    p.add_argument("--no-market", action="store_true", help="no price lookups")
    p.add_argument("--json", type=Path, default=None, help="also write the counts as JSON")
    args = p.parse_args(argv)
    state = args.state or adv.default_state_path()
    if not state.exists():
        adv.log(f"state.json not found at {state}; pass --state")
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="plan-counts-", ignore_cleanup_errors=True) as tmp:
            result = counts(args, Path(tmp))
    except CommandFailed as e:
        adv.log(f"error: {e}")
        return 2
    if args.json:
        adv.write_json_file(args.json, result)
    print(format_counts(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
