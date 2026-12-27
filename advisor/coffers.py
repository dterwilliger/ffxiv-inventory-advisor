"""Coffers: which job to open each gear coffer on (#12).

A gear coffer ("Skyruin Weapon Coffer (IL 710)") gives a piece for whatever job you are on when
you open it. The sheets do not list what each job gets, but the coffer's description gives the
slot, the level and the item level ("Required level: 100. IL: 710. Weapon type determined by
current job or class at time of opening"). The jobs it can serve are the ones that some item of
that slot, level and item level fits. The piece itself is named when an item at that level also
shares the coffer's name (Skyruin Cane), otherwise it is "an IL 710 weapon".

For every job that can use it, the coffer is compared with the best piece that job already owns
for that slot anywhere: equipped, armoury chest, bags, saddlebag, every retainer, the armoire and
the glamour dresser (#12, criterion 2: checking gearsets only once missed a
better Red Mage weapon on a retainer). A coffer is never recommended for a job that already owns
something with the same or a higher item level. Read-only, like the rest of the advisor.

When no job gains and the coffer can be traded, the advice is to sell it unopened, and the line
carries its market price on Daniel's world with how old that price is (#52). A job that is
covered only by a piece out of sight (a retainer, the saddlebag, the bags, the armoire or the
dresser) is always named, even without --all-jobs: that piece is what the 10-26 RDM case missed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
    from advisor import bagmess as bm
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]
    import bagmess as bm  # type: ignore[no-redef]

# "<slot> type determined by current job or class at time of opening" -> our slot names
SLOT_WORDS = {"Weapon": "MainHand", "Head gear": "Head", "Chest gear": "Body", "Hand gear": "Hands",
              "Leg gear": "Legs", "Foot gear": "Feet", "Earring": "Ears", "Necklace": "Neck",
              "Bracelet": "Wrists", "Ring": "Ring"}
SLOT_LABEL = {"MainHand": "weapon", "Head": "head", "Body": "body", "Hands": "hands", "Legs": "legs",
              "Feet": "feet", "Ears": "earring", "Neck": "necklace", "Wrists": "bracelet", "Ring": "ring"}
TYPE_RE = re.compile(r"(" + "|".join(SLOT_WORDS) + r") type determined by current job or class")
LEVEL_RE = re.compile(r"Required level: (\d+)\. IL: (\d+)\.")
RANGE_RE = re.compile(r"item level (\d+)(?: through | or )(\d+)|item level (\d+) ")
SHOWN = 3   # jobs named per line before "and N more"


@dataclass
class Coffer:
    id: int
    name: str
    slot: str
    level: int                     # required level; the lowest equip level of its pieces when not given
    ilvl: int                      # item level (the lowest, for "item level 18 through 21")
    untradable: bool = False
    price_low: int = 0             # what a vendor pays for the coffer itself
    jobs: frozenset[str] = frozenset()                  # jobs and classes some piece of it fits
    contents: dict[str, int] = field(default_factory=dict)   # job -> the piece, when its name matches


@dataclass
class CofferData:
    coffers: dict[int, Coffer]
    other: dict[int, tuple[str, str]] = field(default_factory=dict)   # coffers whose contents are fixed: name, what


def _stem(name: str, slot_word: str) -> str:
    """The word a coffer's pieces share with it: "Skyruin" in "Skyruin Weapon Coffer (IL 710)",
    "Figment" in "Figmental Weapon Coffer" (its pieces are "Figment of ...")."""
    head = name.split(" " + slot_word.split()[0])[0].split(" Coffer")[0].split("(")[0].strip()
    word = head.split()[0].lower() if head else ""
    if word in ("", "level"):
        return ""
    return word[:max(5, len(word) - 2)]


def load_coffers(csv_dir: Path, data: bm.GearData) -> CofferData:
    i, b = adv._to_int, adv._to_bool
    by_slot: dict[str, list[bm.Gear]] = defaultdict(list)
    for g in data.gear.values():
        by_slot[g.slot].append(g)
    coffers: dict[int, Coffer] = {}
    other: dict[int, tuple[str, str]] = {}
    for r in adv.read_sheet(csv_dir / "Item.csv"):
        name, desc = r.get("Name", ""), r.get("Description", "").replace("\n", " ")
        if "Coffer" not in name:
            continue
        iid = i(r["#"])
        kind = TYPE_RE.search(desc)
        if not kind:
            if "Required level:" in desc:
                other[iid] = (name, desc.split(".")[0])
            continue
        slot = SLOT_WORDS[kind.group(1)]
        lv = LEVEL_RE.search(desc)
        if lv:
            level, lo, hi = int(lv.group(1)), int(lv.group(2)), int(lv.group(2))
            cands = [g for g in by_slot[slot] if g.ilvl == lo and g.equip_level == level]
        else:
            rng = RANGE_RE.search(desc)
            if not rng:
                continue
            lo = int(rng.group(1) or rng.group(3))
            hi = int(rng.group(2) or rng.group(3))
            cands = [g for g in by_slot[slot] if lo <= g.ilvl <= hi and g.stats]
            level = min((g.equip_level for g in cands), default=1)
        stem = _stem(name, kind.group(1))
        contents: dict[str, int] = {}
        for g in sorted(cands, key=lambda g: g.id):
            if stem and stem in g.name.lower():
                for job in g.jobs:
                    contents.setdefault(job, g.id)
        coffers[iid] = Coffer(id=iid, name=name, slot=slot, level=level, ilvl=lo,
                              untradable=b(r.get("IsUntradable", "False")), price_low=i(r.get("PriceLow", "0")),
                              jobs=frozenset(j for g in cands for j in g.jobs), contents=contents)
    return CofferData(coffers=coffers, other=other)


# --------------------------------------------------------------------------
# The advice
# --------------------------------------------------------------------------

@dataclass
class Held:
    item_id: int
    where: str
    quantity: int = 1
    entry: adv.Entry | None = None   # the stack it was read from


@dataclass
class Option:
    job: str
    level: int
    gain: int                       # item levels gained over what it replaces
    replaces: bm.Piece | None       # None: the job owns nothing for that slot
    later: bool = False             # the job is below the coffer's level


@dataclass
class Advice:
    coffer: Coffer
    held: Held
    best: Option | None
    also: list[Option]
    later: list[Option]
    covered: list[tuple[str, int, bm.Piece]]   # jobs that already own as good or better: job, level, the piece
    glamour: list[str] = field(default_factory=list)   # jobs whose piece from it has no stats they use
    instead: str = ""
    elsewhere: set[str] = field(default_factory=set)   # covered jobs whose only covering piece is out of sight
    price: str = ""                 # market price, when the advice is to sell it unopened
    kept: bool = False              # the player keeps it: never opened, sold or used up


def held_coffers(state: dict, cdata: CofferData) -> tuple[list[Held], list[Held]]:
    """Every gear coffer held in the bags, saddlebag and retainer bags (market listings left out),
    and the coffers whose contents do not depend on the job."""
    rows: list[tuple[dict, str]] = [(r, "") for r in state.get("inventory", [])]
    for ret in (state.get("retainers") or {}).values():
        rows.extend((r, str(ret.get("name") or "retainer")) for r in ret.get("items", []))
    gear, fixed = [], []
    for row, owner in rows:
        c = str(row.get("container", ""))
        if not c.startswith(("Inventory", "SaddleBag", "PremiumSaddleBag", "RetainerPage")):
            continue
        iid = adv._to_int(str(row.get("itemId", 0))) % adv.HQ_ID_OFFSET
        p = bm.Piece(key=0, item_id=iid, hq=False, container=c, owner=owner)
        qty = adv._to_int(str(row.get("quantity", 1)), 1)
        e = adv.Entry(iid, qty, False, c, owner, adv._to_int(str(row.get("slot", -1)), -1))
        h = Held(item_id=iid, where=p.where, quantity=qty, entry=e)
        if iid in cdata.coffers:
            gear.append(h)
        elif iid in cdata.other:
            fixed.append(h)
    return gear, fixed


def _owned_best(pieces: list[bm.Piece], data: bm.GearData, job: str, slot: str, level: int) -> bm.Piece | None:
    """The piece the coffer's would replace: of what the job owns anywhere for that slot, wears at
    `level` and carries stats it uses, the highest item level (for rings, the weaker of the best two)."""
    own = [p for p in pieces if not p.unverified and data.gear[p.item_id].slot == slot
           and data.gear[p.item_id].equip_level <= level and data.fits(job, data.gear[p.item_id])
           and data.useful(job, data.gear[p.item_id])]
    own.sort(key=lambda p: (data.gear[p.item_id].ilvl, data.score(job, data.gear[p.item_id], p.hq), not p.stored),
             reverse=True)
    if slot == "Ring":   # two ring slots: with one ring owned, the other slot is empty
        return own[1] if len(own) >= 2 else None
    return own[0] if own else None


def in_sight(p: bm.Piece) -> bool:
    """Equipped or in the armoury chest: where a job's gear is looked for first."""
    return p.container == "EquippedItems" or p.container.startswith("Armory")


def advise(coffer: Coffer, held: Held, pieces: list[bm.Piece], data: bm.GearData, levels: dict[str, int]) -> Advice:
    opts: list[Option] = []
    covered: list[tuple[str, int, bm.Piece]] = []
    glamour: list[str] = []
    elsewhere: set[str] = set()
    for job, lvl in sorted(levels.items()):
        if job not in coffer.jobs:
            continue
        content = data.gear.get(coffer.contents.get(job, 0))
        if content is None and (job in bm.CRAFTERS or job in bm.GATHERERS):
            continue    # crafters and gatherers only when the coffer's own pieces name them
        if content is not None and not data.fits(job, content):
            continue
        if content is not None and not data.useful(job, content):
            glamour.append(job)     # Figment of Showtime: item level 1, no stats, only the look
            continue
        at = max(lvl, coffer.level)
        have = _owned_best(pieces, data, job, coffer.slot, at)
        have_ilvl = data.gear[have.item_id].ilvl if have else 0
        if have is not None and have_ilvl >= coffer.ilvl:
            covered.append((job, lvl, have))
            near = _owned_best([p for p in pieces if in_sight(p)], data, job, coffer.slot, at)
            if near is None or data.gear[near.item_id].ilvl < coffer.ilvl:
                elsewhere.add(job)
            continue
        opts.append(Option(job=job, level=lvl, gain=coffer.ilvl - have_ilvl, replaces=have, later=lvl < coffer.level))
    now = sorted((o for o in opts if not o.later), key=lambda o: (-o.gain, -o.level, o.job))
    later = sorted((o for o in opts if o.later), key=lambda o: (-o.level, -o.gain, o.job))
    a = Advice(coffer=coffer, held=held, best=now[0] if now else None, also=now[1:], later=later, covered=covered,
               glamour=glamour, elsewhere=elsewhere)
    if a.best is None:
        a.instead = instead(coffer, data, later, bool(glamour))
    return a


def instead(coffer: Coffer, data: bm.GearData, later: list[Option], look: bool = False) -> str:
    """What to do with a coffer no job gains from now (#12, criterion 3)."""
    if later:
        o = later[0]
        return f"keep it for {o.job} ({o.level} now): an upgrade once {o.job} reaches level {coffer.level}"
    if not coffer.untradable:
        return ("your call: sell it unopened on the market board (it can be traded)"
                + (", or open it on the job whose look you want" if look else ""))
    if look:
        return "open it on the job whose look you want, or keep it"
    pieces = [data.gear[i] for i in set(coffer.contents.values()) if i in data.gear]
    if pieces and all(g.desynth for g in pieces):
        return "open it on any job and desynthesise the piece"
    if coffer.price_low > 0:
        return f"sell it to a vendor ({coffer.price_low} gil)"
    if pieces and all(g.price_low > 0 for g in pieces):
        return "open it on any job and sell the piece to a vendor"
    return "keep it, or open it for the look (glamour dresser): nobody buys it"


SELL_UNOPENED = "your call: sell it unopened on the market board"
KEPT_COFFER = "keep it: you keep this item (cleanup keep list)"
WIDER = {"dc": "the data center", "region": "the region"}   # where a price comes from when the world has none


def _ago(ms: float | None, now: datetime) -> str:
    if not ms:
        return "age unknown"
    minutes = max(int((now.timestamp() - ms / 1000) // 60), 0)
    if minutes < 120:
        return f"{minutes} min old"
    if minutes < 48 * 60:
        return f"{minutes // 60} hours old"
    return f"{minutes // (24 * 60)} days old"


def price_text(entry: dict | None, scope: str, world_id: int | None, now: datetime | None = None) -> str:
    """The coffer's market price on `scope` (#52, criterion 1): the lowest listing with the age of
    that listing data (when the world was last uploaded to Universalis), else the last sale with
    its age, else that there is none."""
    now = now or datetime.now(timezone.utc)
    if not entry:
        return f"no price on {scope}: Universalis has no listing or sale there"
    uploads = {int(u.get("worldId", 0)): u.get("timestamp") for u in entry.get("worldUploadTimes") or []}
    price, label, _, note = adv.market_estimate(entry, False)
    if price is not None:
        key = label.split()[-1]       # "world", "dc", "region", or "avg world" for a skipped troll
        listing = ((entry.get("nq") or {}).get("minListing") or {}).get(key) or {}
        wid = listing.get("worldId", world_id if key == "world" else None)
        where = scope if key == "world" else WIDER[key]
        kind = "sales average" if label.startswith("avg") else "lowest listing"
        text = f"{kind} {price:,} gil on {where}, {_ago(uploads.get(wid) if wid else None, now)}"
        return text + (f"; {note}" if note else "")
    sale = ((entry.get("nq") or {}).get("recentPurchase") or {})
    for key in ("world", "dc", "region"):
        if (sale.get(key) or {}).get("price"):
            where = scope if key == "world" else WIDER[key]
            return (f"nothing listed on {scope}; last sold for {int(sale[key]['price']):,} gil on {where}, "
                    f"{_ago(sale[key].get('timestamp'), now)}")
    return f"no price on {scope}: Universalis has no listing or sale there"


def _piece_text(p: bm.Piece | None, data: bm.GearData) -> str:
    if p is None:
        return "nothing (no piece for that slot)"
    g = data.gear[p.item_id]
    return f"{g.name}{' HQ' if p.hq else ''} (IL {g.ilvl}, {p.where})"


def _content_text(coffer: Coffer, job: str, data: bm.GearData) -> str:
    g = data.gear.get(coffer.contents.get(job, 0))
    return g.name if g else f"an IL {coffer.ilvl} {SLOT_LABEL[coffer.slot]}"


def _more(parts: list[str], shown: int = SHOWN) -> str:
    return "; ".join(parts[:shown]) + (f"; and {len(parts) - shown} more" if len(parts) > shown else "")


def format_advice(a: Advice, data: bm.GearData, every_job: bool = False) -> list[str]:
    c = a.coffer
    qty = f" x{a.held.quantity}" if a.held.quantity > 1 else ""
    out = [f"{c.name}{qty} ({a.held.where}): level {c.level}, {SLOT_LABEL[c.slot]}, IL {c.ilvl}"]
    shown = 10**6 if every_job else SHOWN
    if a.kept:
        out.append(f"  {a.instead}")
        return out
    if a.best:
        o = a.best
        out.append(f"  OPEN ON {o.job} ({o.level}): {_content_text(c, o.job, data)} (IL {c.ilvl}) for the "
                   f"{SLOT_LABEL[c.slot]} slot, replacing {_piece_text(o.replaces, data)}, +{o.gain} IL")
        if a.also:
            out.append("  also an upgrade for: " + _more(
                [f"{o.job} ({o.level}, +{o.gain} IL over {_piece_text(o.replaces, data)})" for o in a.also], shown))
    else:
        whys = []
        if a.glamour:
            whys.append("its pieces are only a look (no stats your jobs use)")
        if a.covered:
            whys.append(f"{len(a.covered)} jobs already have as good or better")
        if a.later:
            whys.append(f"{len(a.later)} jobs are below level {c.level}")
        line = f"  NO JOB GAINS: {'; '.join(whys) or 'none of your jobs can use it'}. Instead: {a.instead}"
        if a.instead.startswith(SELL_UNOPENED):
            each = " each" if a.held.quantity > 1 else ""
            line += f". Market price{each}: {a.price or 'not looked up (--no-market)'}"
        out.append(line)
    if a.later and (a.best or len(a.later) > 1):
        out.append("  later: " + _more([f"{o.job} ({o.level}) once it reaches {c.level}, +{o.gain} IL" for o in a.later], shown))
    if a.covered:
        # A job covered only by a piece out of sight is always named (#52, criterion 2); the rest
        # fill up to SHOWN and are counted after that.
        ordered = sorted(a.covered, key=lambda t: (t[0] not in a.elsewhere, -t[1], t[0]))
        parts = [f"{j} ({lvl}) has {_piece_text(p, data)}" for j, lvl, p in ordered]
        out.append("  already covered: " + _more(parts, max(shown, len(a.elsewhere))))
    return out


def header_lines(state: dict, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    written = adv.parse_written_at(str(state.get("writtenAt", "")))
    age = None if written is None else int((now - written).total_seconds() // 60)
    ch = state.get("character") or {}
    first = "coffers: " + (f"state.json written {age} min ago" if age is not None else "state.json age unknown")
    if ch.get("name"):
        first += f"; {ch['name']} @ {ch.get('world')}"
    retainers = len(state.get("retainers") or {})
    seen = []
    for section, label in (("armoire", "armoire"), ("glamourDresser", "glamour dresser")):
        rec = state.get(section)
        at = adv.parse_written_at(str((rec or {}).get("seenAt", "")))
        if rec is None or at is None:
            seen.append(f"{label} (not seen yet)")
        else:
            seen.append(f"{label} (as of {adv.format_age(at, now)})")
    saddle_read = adv.saddlebag_read_from_state(state)
    places = ["equipped", "armoury chest", "bags"] + (["saddlebag"] if saddle_read else []) + [f"{retainers} retainers"] + seen
    lines = [first, "searched for what each job owns: " + ", ".join(places)]
    if not saddle_read:
        lines.append(f"WARNING: {adv.SADDLEBAG_WARNING}")
    if age is not None and age > adv.STALE_MINUTES:
        lines.append(f"WARNING: dump is {age} min old")
    return lines


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=adv.command("coffers"),
        description="Which job to open each gear coffer on: every unopened gear coffer in the bags, saddlebag and "
                    "retainers, the job it should be opened on, the slot it fills, its item level and what it "
                    "replaces. A job that already owns as good or better anywhere (retainers, armoire and dresser "
                    "included) is never recommended. When no job gains, it says what to do instead.")
    p.add_argument("--state", type=Path, default=None, help="InventoryAdvisor state.json (default: the plugin's)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where the datamining sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true", help="re-download the datamining sheets")
    p.add_argument("--all-jobs", action="store_true", help="name every job on each line, not just the first few")
    p.add_argument("--world", default=None, help="world or data center for prices (default: the character's world)")
    p.add_argument("--no-market", action="store_true", help="skip Universalis: no price on sell-unopened lines")
    p.add_argument("--keep-file", type=Path, default=None,
                   help=f"items you keep, set with the cleanup keep command (default {adv.DEFAULT_KEEP})")
    p.add_argument("--json", type=Path, default=None, help="also write the advice as JSON")
    p.add_argument("--no-table", action="store_true", help="do not print to stdout")
    return p


def run_coffers(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    state_path = args.state or adv.default_state_path()
    if not state_path.exists():
        adv.log(f"state.json not found at {state_path}; pass --state")
        return 2
    with open(state_path, encoding="utf-8-sig") as f:
        state = json.load(f)
    gv = str(state.get("gameVersion") or "").strip()
    csv_dir = bm.ensure_gear_sheets(args.cache_dir, refresh=args.refresh_static, game_version=gv)
    data = bm.load_gear(csv_dir)
    cdata = load_coffers(csv_dir, data)
    pieces = bm.pieces_from_state(state, data)
    levels = bm.played_jobs({str(k): adv._to_int(str(v)) for k, v in (state.get("jobLevels") or {}).items()})
    held, fixed = held_coffers(state, cdata)
    rules = adv.report_rules(args.keep_file, state)
    # No kind covers a coffer, so an id or an amount is all that keeps one.
    units = adv.kept_units(replace(rules, kinds=set()), None, [h.entry for h in held])
    advice = []
    for h in held:
        keep = units.get(id(h.entry), 0)
        for quantity, kept in ((keep, True), (h.quantity - keep, False)):
            if quantity <= 0:
                continue
            a = advise(cdata.coffers[h.item_id], replace(h, quantity=quantity), pieces, data, levels)
            if kept:
                a.kept, a.best, a.also, a.later, a.instead = True, None, [], [], KEPT_COFFER
            advice.append(a)
    sell = [a for a in advice if a.instead.startswith(SELL_UNOPENED)]
    if sell and not args.no_market:
        scope = args.world or (state.get("character") or {}).get("world") or adv.DEFAULT_SCOPE
        try:
            market = adv.get_market(args.cache_dir, scope, [a.coffer.id for a in sell])
            try:
                world_id = adv.get_world_ids(args.cache_dir).get(scope.lower())
            except Exception as e:  # only the age needs it
                adv.log(f"world list lookup failed ({e}); prices without their age")
                world_id = None
            for a in sell:
                a.price = price_text(market.get(a.coffer.id), scope, world_id)
        except Exception as e:  # network trouble should not kill the advice
            adv.log(f"market lookup failed ({e}); continuing without prices")
            for a in sell:
                a.price = f"could not be fetched from Universalis ({e})"

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    saddle_read = adv.saddlebag_read_from_state(state)
    out = header_lines(state)
    if not state.get("jobLevels"):
        out.append("WARNING: no job levels in the dump (plugin older than 0.2.0.0?), so no job can be recommended")
    out += ["", f"== Gear coffers ({len(advice)}) =="]
    if not advice:
        out.append("no unopened gear coffers in the bags, saddlebag or retainers" if saddle_read else
                   "no unopened gear coffers in the bags or retainers (saddlebag was not read; open it once in game)")
    for a in advice:
        out += format_advice(a, data, args.all_jobs)
    if fixed:
        out += ["", f"== Other coffers ({len(fixed)}): the contents do not depend on the job =="]
        out += [f"  {cdata.other[h.item_id][0]} ({h.where}): {cdata.other[h.item_id][1]}" for h in fixed]
    if not args.no_table:
        print("\n".join(out))
    if args.json:
        def opt(o: Option) -> dict:
            return {"job": o.job, "level": o.level, "gain": o.gain, "replaces": _piece_text(o.replaces, data)}
        rows = [{"itemId": a.coffer.id, "name": a.coffer.name, "where": a.held.where, "slot": a.coffer.slot,
                 "level": a.coffer.level, "ilvl": a.coffer.ilvl,
                 "openOn": opt(a.best) if a.best else None, "also": [opt(o) for o in a.also],
                 "later": [opt(o) for o in a.later], "instead": a.instead, "price": a.price,
                 "covered": [{"job": j, "level": lvl, "has": _piece_text(p, data), "onlyElsewhere": j in a.elsewhere}
                             for j, lvl, p in a.covered]}
                for a in advice]
        adv.write_json_file(args.json, {"meta": adv.result_meta("coffers", state.get("writtenAt"), saddle_read),
                                        "coffers": rows})
    return 0
