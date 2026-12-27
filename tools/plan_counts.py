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
            out.append(listed[key] < 0 or line.get("summary", "").startswith("NOT CHECKED"))
        else:
            # A partly kept item reads KEEP with "Keep N.": offering what is over N is right.
            partly = line.get("summary", "").startswith("KEEP: Keep ")
            out.append(spare[key] < 0 or line.get("action") in ("CRAFT", "USE")
                       or (line.get("action") == "KEEP" and not partly))
    return out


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

    verdicts = read(tmp / "verdicts.json")["verdicts"]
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
    priced = [(k, v) for k, v in verdicts.items() if v["action"] == "LIST" and v.get("marketMin") is not None]
    new_recipes = {c["item"] for c in batch["crafts"]}
    shown = {name for name in new_recipes
             if any("NEW CHECKBOX" in v["summary"] and f"into {name} (" in v["summary"] for v in verdicts.values())}

    return {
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
            "differFromRulePrice": sum(k in ruled and v["marketMin"] != ruled[k] for k, v in priced),
            "noRulePriceToCompare": sum(k not in ruled for k, _ in priced),
            "listings": len(market["reprice"]),
            "listingsWithKnownAskingPrice": sum(r["currentPrice"] is not None for r in market["reprice"]),
        },
        "toDo": {
            "entries": len(verdicts),
            "keepOrLeave": sum(v["action"] in KEEP_OR_LEAVE for v in verdicts.values()),
            "newRecipesCraftableNow": len(new_recipes),
            "newRecipesShown": len(shown),
        },
        "seconds": {"refresh": round(refresh, 1), "keepPress": None if press is None else round(press, 1)},
        "pricesChecked": market["pricesChecked"],
    }


def format_counts(c: dict) -> str:
    s, h, p, t, sec = c["sellSuggestions"], c["hover"], c["price"], c["toDo"], c["seconds"]
    return "\n".join([
        f"1. sell suggestions against a keep: {s['againstAKeep']} of {s['offered']} "
        f"({s['againstAKeepInFreeSlots']} of the first {s['freeSlots']}); "
        f"cleanup rows selling something kept whole: {s['cleanupSellsSomethingKeptWhole']}",
        f"2. stacks with no hover advice: {h['silent']} of {h['stacks']}",
        f"3. sell lines not showing the rule price: {p['differFromRulePrice']} of {p['sellLinesWithAPrice']} "
        f"({p['noRulePriceToCompare']} with none to compare); asking price known for "
        f"{p['listingsWithKnownAskingPrice']} of {p['listings']} listings",
        f"4. new recipes shown: {t['newRecipesShown']} of {t['newRecipesCraftableNow']}; "
        f"To do entries that mean keep or leave it: {t['keepOrLeave']} of {t['entries']}",
        f"5. seconds: refresh {sec['refresh']}, Keep press {sec['keepPress'] if sec['keepPress'] is not None else '-'}",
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
