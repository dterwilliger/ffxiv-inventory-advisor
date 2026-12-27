"""BAG MESS: what to do with every piece of gear the character holds (#33).

The philosophy is Banesworth's, from "FFXIV: How to Manage Your Inventory" on Late to the
Party Finder: Best, Armoire, Glamour, Materia, Expert delivery, Synthesis, Sell. Each piece
goes down the list and the first step that applies is its action. Materia is a side step
listed on any piece it applies to. The goal is free inventory space, the armoury chest
first. Read-only, like the rest of the advisor: it never touches the game.

Inputs: the InventoryAdvisor state.json (gear with spiritbond and materia, job levels,
gearsets) and the datamining sheets Item, Cabinet, ClassJobCategory, EquipSlotCategory and
GCSupplyDutyReward. Glamour answers live in a small JSON file the player edits through
`bagmess glamour yes|no <item>`. Gear the player keeps (`bagmess keep <item>`,
#9) shares cleanup's keep file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
    from advisor import decision
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]
    import decision  # type: ignore[no-redef]

GEAR_SHEETS = ["Item", "Cabinet", "ClassJob", "ClassJobCategory", "EquipSlotCategory", "GCSupplyDutyReward",
               "MirageStoreSetItem"]
STORED_CONTAINERS = {"Armoire": "Armoire", "GlamourDresser": "Glamour dresser"}   # plugin 0.4.0.0, #36

# BaseParam ids. The job category alone is not enough: plenty of old accessories are "All
# Classes", so a tank choker would count as best for a scholar or a carpenter. A piece also
# has to carry stats the job uses (checked 2026-09-27, #33).
CRAFTING_STATS = {11, 70, 71}      # CP, Craftsmanship, Control
GATHERING_STATS = {10, 72, 73}     # GP, Gathering, Perception
MAIN_STATS = {1, 2, 4, 5}          # Strength, Dexterity, Intelligence, Mind
SCALING_MAIN_STATS = {55}          # "Main Attribute" on scaling gear: counts as any job's main stat
COMBAT_SUBSTATS = {6, 19, 22, 27, 44, 45, 46}   # Piety, Tenacity, Direct Hit, Critical Hit, Determination, Skill/Spell Speed
PHYSICAL_DAMAGE_BONUS, MAGIC_DAMAGE_BONUS = 12, 13
# The plugin's recommended-gear slot names -> ours (#36 follow-up)
GAME_SLOTS = {"MainHand": "MainHand", "OffHand": "OffHand", "Head": "Head", "Body": "Body", "Hands": "Hands",
              "Legs": "Legs", "Feet": "Feet", "Ears": "Ears", "Neck": "Neck", "Wrists": "Wrists",
              "RingLeft": "Ring", "RingRight": "Ring"}

DEFAULT_WINDOW = 5          # "best soon": a piece the job will wear within this many levels
MAX_LEVEL = 100
LEVEL_CAPS = {"BLU": 80, "BST": 50}    # limited jobs that stop short of MAX_LEVEL
FULL_SPIRITBOND = 10000     # raw SpiritbondOrCollectability for 100%
EXPERT_RARITIES = {2: "green", 3: "blue", 7: "pink"}   # the post: pink, green or blue names
RELIC_RARITY = 4            # purple: every relic weapon line and relic tool, their replicas, and the Eternity Ring
RELIC_WHY = "relic (purple name): never thrown away; the glamour dresser can hold it to free the slot"
DESYNTH_LEVEL = 30          # the item's repair class must be level 30 (AutoRetainer's TaskDesynthItems, 2026-10-01)
EXPERT_MIN_RANK = 6         # the Expert Delivery tab appears at Grand Company rank 6 (AutoRetainer's GCContinuation)
DEFAULT_ANSWERS = adv.user_file("glamour.json")
KEPT_WHY = "you keep it (bagmess keep)"   # #9: quest and keepsake pieces, never asked about again
# #42: without a complete armoire read, a piece the armoire takes may already have a copy there.
ARMOIRE_NOT_READ = "armoire not read: use the armoire at an inn once, then run bagmess again"
ASK_GLAMOUR_WHY = "nobody buys it: `glamour yes` sends it to the dresser, `glamour no` discards it, `keep` keeps it"

# A base class shares its level with its job; judge gear for the job when it is unlocked.
CLASS_TO_JOBS = {
    "GLA": ["PLD"], "PGL": ["MNK"], "MRD": ["WAR"], "LNC": ["DRG"], "ARC": ["BRD"],
    "CNJ": ["WHM"], "THM": ["BLM"], "ACN": ["SMN", "SCH"], "ROG": ["NIN"],
}
CRAFTERS = ["CRP", "BSM", "ARM", "GSM", "LTW", "WVR", "ALC", "CUL"]
GATHERERS = ["MIN", "BTN", "FSH"]
CRAFTER_BY_CLASSJOB_ID = {8 + i: abbr for i, abbr in enumerate(CRAFTERS)}   # ClassJob rows 8-15

# EquipSlotCategory column -> the slot name used here (rings share one pool of two).
SLOT_COLUMNS = [("MainHand", "MainHand"), ("OffHand", "OffHand"), ("Head", "Head"), ("Body", "Body"),
                ("Gloves", "Hands"), ("Waist", "Waist"), ("Legs", "Legs"), ("Feet", "Feet"),
                ("Ears", "Ears"), ("Neck", "Neck"), ("Wrists", "Wrists"), ("FingerL", "Ring"),
                ("FingerR", "Ring"), ("SoulCrystal", "SoulCrystal")]
SLOT_ORDER = ["MainHand", "OffHand", "Head", "Body", "Hands", "Legs", "Feet", "Ears", "Neck", "Wrists", "Ring"]
GEARSET_SLOT = {"MainHand": "MainHand", "OffHand": "OffHand", "Head": "Head", "Body": "Body", "Hands": "Hands",
                "Legs": "Legs", "Feet": "Feet", "Ears": "Ears", "Neck": "Neck", "Wrists": "Wrists",
                "RingRight": "Ring", "RingLeft": "Ring"}
ARMOURY_ORDER = ["ArmoryMainHand", "ArmoryOffHand", "ArmoryHead", "ArmoryBody", "ArmoryHands", "ArmoryLegs",
                 "ArmoryFeets", "ArmoryEar", "ArmoryNeck", "ArmoryWrist", "ArmoryRings"]

# Actions, in the order the steps are tried.
KEEP, ARMOIRE, DRESSER, EXPERT, DESYNTH, ASK = "KEEP", "ARMOIRE", "DRESSER", "EXPERT", "DESYNTH", "ASK"
RETRIEVE, STORED = "RETRIEVE", "STORED"      # verdicts for pieces in the armoire or glamour dresser (#36)
OUTFIT = "OUTFIT"                             # part of an outfit glamour: register it in the dresser (#39)
ACTION_ORDER = [RETRIEVE, KEEP, ARMOIRE, DRESSER, OUTFIT, EXPERT, DESYNTH, "LIST", "VENDOR", "DISCARD", ASK, STORED]

LEGEND = """BAG MESS, the order every piece is checked in (Banesworth, Late to the Party Finder):
  B  KEEP     Best: the game's own Recommended Gear pick for one of your jobs at its current level
              (gear the game cannot see, in bags, retainers or storage, counts when it ranks higher),
              or one it will be the best piece for at any later level, up to 100. Jobs you have not unlocked
              count from the level they start at, since each arrives with its own gear. Ties are all kept.
              Gear several jobs share counts for each. {lookahead}
              Relics (purple names: every expansion's relic weapons and tools, the Eternity Ring) are always kept.
  R  KEEP     an unfinished crafting-log recipe needs it (a Blunt weapon for its Vintage recipe, say).
  K  KEEP     you keep it (bagmess keep "ITEM NAME"): named once on the "kept" line at the end.
  A  ARMOIRE  the armoire takes it: it leaves your bags and comes back any time.
  G  DRESSER  you said you want its look (bagmess glamour yes "ITEM NAME"): glamour dresser.
  M  (side)   convert gear at 100% spiritbond into materia; retrieve melded materia before a piece leaves.
  E  EXPERT   hand it to your Grand Company's expert delivery for seals. Only gear it accepts: a green, blue or
              pink name and a vendor sell price, at Grand Company rank 6 or higher.
  S  DESYNTH  desynthesise it with the crafter that repairs it.
  S  SELL     LIST it whenever the market board takes it, whatever the price; VENDOR only when it cannot
              be listed; DISCARD it when nobody will take it.
     ASK      something is still open, so it stays until you say: its look was never answered, a gear set
              uses it, or materia is in it. Also a piece nobody would take: tell the tool whether you want the
              look first, or keep it (bagmess keep "ITEM NAME"). Also (A) a piece the armoire takes while the plugin has no
              complete armoire read ("armoire not read"): it may already be there, so it can't be stored or let go.
     OUTFIT   (G) part of an outfit glamour: register it in the glamour dresser with the rest of the outfit
              (pieces can be added one at a time since 7.4). glamour no "NAME" lets it go on down.
              A piece whose slot in the registered outfit is already filled goes on down too.
     RETRIEVE a piece in the armoire or glamour dresser is the best piece a job has at its current level:
              take it back out. Stored pieces that are only best later stay where they are.
Anything that is not KEEP frees a slot. To see every step for one item:
  {command} --explain "ITEM NAME"
To answer or keep:  {command} glamour yes|no "ITEM NAME"   {command} keep "ITEM NAME"
"""


# --------------------------------------------------------------------------
# Static data
# --------------------------------------------------------------------------

@dataclass
class Gear:
    id: int
    name: str
    ilvl: int
    equip_level: int
    jobs: frozenset[str]
    slot: str
    rarity: int = 1
    untradable: bool = False
    unique: bool = False
    indisposable: bool = False
    price_low: int = 0
    desynth: bool = False
    repair_job: str = ""
    glamour_ok: bool = True
    stats: frozenset[int] = frozenset()
    values: dict[int, int] = field(default_factory=dict)      # BaseParam -> value (NQ)
    hq_values: dict[int, int] = field(default_factory=dict)   # BaseParam -> extra value when HQ
    dmg_phys: int = 0
    dmg_mag: int = 0
    defense: int = 0     # physical defense (NQ)


@dataclass
class GearData:
    gear: dict[int, Gear]
    armoire: set[int] = field(default_factory=set)
    seals: dict[int, int] = field(default_factory=dict)   # item level -> expert delivery seals
    primary_stat: dict[str, int] = field(default_factory=dict)   # job abbreviation -> BaseParam id
    role: dict[str, int] = field(default_factory=dict)           # job abbreviation -> ClassJob.Role
    starting_level: dict[str, int] = field(default_factory=dict) # job abbreviation -> level it starts at
    parent: dict[str, str] = field(default_factory=dict)         # job abbreviation -> the class it grows from
    outfits: dict[int, list[int]] = field(default_factory=dict)  # outfit item id -> its pieces (MirageStoreSetItem)
    outfit_names: dict[int, str] = field(default_factory=dict)   # outfit item id -> name
    outfit_slots: dict[int, dict[int, int]] = field(default_factory=dict)  # outfit id -> {slot index: piece}

    def outfit_of(self, item_id: int) -> list[int]:
        """The outfits a piece belongs to."""
        if not hasattr(self, "_outfit_of"):
            index: dict[int, list[int]] = defaultdict(list)
            for oid, parts in self.outfits.items():
                for part in parts:
                    index[part].append(oid)
            self._outfit_of = dict(index)
        return self._outfit_of.get(item_id, [])

    def role_group(self, job: str) -> tuple:
        """Jobs that climb the same gear: crafters, gatherers, else ClassJob role plus main stat
        (tanks; strength melee; dexterity melee; physical ranged; casters; healers)."""
        if job in CRAFTERS:
            return ("crafters",)
        if job in GATHERERS:
            return ("gatherers",)
        return (self.role.get(job, 0), self.primary_stat.get(job, 0))

    def fits(self, job: str, g: Gear) -> bool:
        """The job can wear the piece and the piece carries stats the job uses."""
        if job not in g.jobs:
            return False
        if g.stats & CRAFTING_STATS:
            return job in CRAFTERS
        if g.stats & GATHERING_STATS:
            return job in GATHERERS
        if job in CRAFTERS or job in GATHERERS:
            return not (g.stats & MAIN_STATS)
        mains = g.stats & MAIN_STATS
        return not mains or self.primary_stat.get(job, 0) in mains

    def score(self, job: str, g: Gear, hq: bool) -> tuple:
        """Our ranking for gear the game's own Recommended Gear cannot see (bags, retainers, armoire,
        dresser) and for future levels: weapon damage, scaling gear, the job's main stat (crafters and
        gatherers: their three stats), Vitality, then equip level, defense and item level. HQ bonuses
        are included. Substats are left out: on 2026-09-29 the game picked Aetherial Raptorskin
        Armguards (no substats, equip level 47) over Temple Gloves (24 substats, equip level 45) at equal
        Strength and Vitality, and Aurum Leg Guards over Temple Boots the same way."""
        v = dict(g.values)
        if hq:
            for k, x in g.hq_values.items():
                v[k] = v.get(k, 0) + x
        combat = job not in CRAFTERS and job not in GATHERERS
        magic = self.primary_stat.get(job, 0) in (4, 5)
        dmg = (g.dmg_mag + v.get(MAGIC_DAMAGE_BONUS, 0)) if magic else (g.dmg_phys + v.get(PHYSICAL_DAMAGE_BONUS, 0))
        if job in CRAFTERS:
            main = sum(v.get(k, 0) for k in CRAFTING_STATS)
        elif job in GATHERERS:
            main = sum(v.get(k, 0) for k in GATHERING_STATS)
        else:
            main = v.get(self.primary_stat.get(job, 0), 0)
        return (dmg if g.slot == "MainHand" else 0, 1 if g.stats & SCALING_MAIN_STATS else 0, main,
                v.get(3, 0) if combat else 0, g.equip_level, g.defense + v.get(21, 0), g.ilvl, hq)

    def tie_key(self, job: str, g: Gear, hq: bool) -> tuple:
        """Pieces equal on weapon damage, scaling, main stat, item level and HQ are a tie and all kept
        (Daniel, 2026-09-27: substats decide those, not the tool)."""
        sc = self.score(job, g, hq)
        return (sc[0], sc[1], sc[2], g.ilvl, hq)

    def useful(self, job: str, g: Gear) -> bool:
        """The piece carries the stats that make the job better: crafting stats for a crafter,
        gathering stats for a gatherer, the job's main stat for a combat job. Worth taking out of
        storage; a stat-less glamour piece or a level 1 shield is not."""
        if job in CRAFTERS:
            return bool(g.stats & CRAFTING_STATS)
        if job in GATHERERS:
            return bool(g.stats & GATHERING_STATS)
        # Scaling gear (Azeyma's Earrings, Neophyte's Ring) carries BaseParam 55, "main attribute",
        # which is whatever the wearer's main stat is.
        return self.primary_stat.get(job, 0) in g.stats or bool(g.stats & SCALING_MAIN_STATS)


def ensure_gear_sheets(cache_dir: Path, refresh: bool = False, base_ready: bool = False,
                       game_version: str | None = None) -> Path:
    """base_ready: the caller has already run ensure_sheets, so those are not downloaded again."""
    if not base_ready:
        adv.ensure_sheets(cache_dir, refresh=refresh, game_version=game_version)
    return adv.ensure_sheet_set(
        cache_dir,
        GEAR_SHEETS,
        refresh=refresh,
        skip_refresh=adv.SHEETS,
        game_version=game_version,
    )


def _gear_to_plain(data: GearData) -> dict:
    plain = {f.name: getattr(data, f.name) for f in fields(GearData)}
    plain["gear"] = adv.rows_of(Gear, data.gear)
    return plain


def _gear_from_plain(plain: dict) -> GearData:
    return GearData(**{**plain, "gear": {k: Gear(*v) for k, v in plain["gear"].items()}})


def load_gear(csv_dir: Path) -> GearData:
    return adv.load_parsed(csv_dir, "gear", GEAR_SHEETS, [adv.__file__, __file__],
                           _parse_gear, _gear_to_plain, _gear_from_plain)


def _parse_gear(csv_dir: Path) -> GearData:
    i = adv._to_int
    b = adv._to_bool
    slots: dict[int, str] = {}
    for r in adv.read_sheet(csv_dir / "EquipSlotCategory.csv"):
        for col, name in SLOT_COLUMNS:
            if i(r.get(col, "0")) == 1:
                slots[i(r["#"])] = name
                break
    categories: dict[int, frozenset[str]] = {}
    for r in adv.read_sheet(csv_dir / "ClassJobCategory.csv"):
        categories[i(r["#"])] = frozenset(k for k, v in r.items() if k not in ("#", "Name") and b(v))
    gear: dict[int, Gear] = {}
    names: dict[int, str] = {}
    for r in adv.read_sheet(csv_dir / "Item.csv"):
        iid = i(r["#"])
        names[iid] = r.get("Name", "")
        slot = slots.get(i(r.get("EquipSlotCategory", "0")))
        if iid <= 0 or slot in (None, "SoulCrystal", "Waist"):
            continue
        gear[iid] = Gear(
            id=iid,
            name=r.get("Name", ""),
            ilvl=i(r.get("LevelItem", "0")),
            equip_level=i(r.get("LevelEquip", "1")),
            jobs=categories.get(i(r.get("ClassJobCategory", "0")), frozenset()),
            slot=slot,
            rarity=i(r.get("Rarity", "1")),
            untradable=b(r.get("IsUntradable", "False")),
            unique=b(r.get("IsUnique", "False")),
            indisposable=b(r.get("IsIndisposable", "False")),
            price_low=i(r.get("PriceLow", "0")),
            desynth=i(r.get("Desynth", "0")) > 0,
            repair_job=CRAFTER_BY_CLASSJOB_ID.get(i(r.get("ClassJobRepair", "0")), ""),
            glamour_ok=b(r.get("IsGlamorous", "False")),
            stats=frozenset(v for v in (i(r.get(f"BaseParam[{n}]", "0")) for n in range(6)) if v > 0),
            values={i(r.get(f"BaseParam[{n}]", "0")): i(r.get(f"BaseParamValue[{n}]", "0"))
                    for n in range(6) if i(r.get(f"BaseParam[{n}]", "0")) > 0},
            hq_values={i(r.get(f"BaseParamSpecial[{n}]", "0")): i(r.get(f"BaseParamValueSpecial[{n}]", "0"))
                       for n in range(6) if i(r.get(f"BaseParamSpecial[{n}]", "0")) > 0},
            dmg_phys=i(r.get("DamagePhys", "0")),
            dmg_mag=i(r.get("DamageMag", "0")),
            defense=i(r.get("DefensePhys", "0")),
        )
    armoire = {i(r.get("Item", "0")) for r in adv.read_sheet(csv_dir / "Cabinet.csv")} - {0}
    seals = {i(r["#"]): i(r.get("SealsExpertDelivery", "0")) for r in adv.read_sheet(csv_dir / "GCSupplyDutyReward.csv")}
    jobs = adv.read_sheet(csv_dir / "ClassJob.csv")
    primary = {r.get("Abbreviation", ""): i(r.get("PrimaryStat", "0")) for r in jobs}
    role = {r.get("Abbreviation", ""): i(r.get("Role", "0")) for r in jobs}
    by_id = {i(r["#"]): r.get("Abbreviation", "") for r in jobs}
    starting = {r["Abbreviation"]: i(r.get("StartingLevel", "1"), 1) for r in jobs if r.get("Abbreviation")}
    parent = {r["Abbreviation"]: by_id.get(i(r.get("ClassJobParent", "0")), "") or r["Abbreviation"]
              for r in jobs if r.get("Abbreviation")}
    outfits: dict[int, list[int]] = {}
    outfit_slots: dict[int, dict[int, int]] = {}
    outfit_path = csv_dir / "MirageStoreSetItem.csv"
    if outfit_path.exists():
        for r in adv.read_sheet(outfit_path):
            cols = [i(v) for k, v in r.items() if k != "#"]   # MainHand ... Ring, the plugin's slot indices
            pieces = [v for v in cols if v > 0]
            if i(r["#"]) > 0 and pieces:
                outfits[i(r["#"])] = pieces
                outfit_slots[i(r["#"])] = {n: v for n, v in enumerate(cols) if v > 0}
    return GearData(gear=gear, armoire=armoire, seals=seals, primary_stat=primary, role=role,
                    starting_level=starting, parent=parent, outfits=outfits, outfit_slots=outfit_slots,
                    outfit_names={oid: names.get(oid, f"outfit {oid}") for oid in outfits})


# --------------------------------------------------------------------------
# The character's gear
# --------------------------------------------------------------------------

@dataclass
class Piece:
    key: int            # position in the dump, unique per physical piece
    item_id: int
    hq: bool
    container: str
    owner: str = ""     # retainer name, "" for the player
    spiritbond: int = 0
    materia: int = 0    # melded materia count
    slot: int = -1      # slot within its container, to match the game's recommended picks
    glamour: int = 0    # glamour item projected onto it, 0 when none
    outfit: int = 0     # the dresser outfit this piece was expanded from, 0 otherwise
    unverified: bool = False   # an outfit piece whose slot the plugin could not confirm: never competes

    @property
    def equipped(self) -> bool:
        return self.container == "EquippedItems"

    @property
    def stored(self) -> bool:
        """In the armoire or the glamour dresser: takes no inventory slot."""
        return self.container in STORED_CONTAINERS

    @property
    def group(self) -> str:
        c = self.container
        if c == "EquippedItems":
            return "Equipped"
        if c in STORED_CONTAINERS:
            return STORED_CONTAINERS[c]
        if c.startswith("Armory"):
            return "Armoury chest"
        if c.startswith("Inventory"):
            return adv.BAGS_GROUP
        if c.startswith("SaddleBag") or c.startswith("PremiumSaddleBag"):
            return adv.SADDLE_GROUP
        return self.owner or "retainer"

    @property
    def where(self) -> str:
        if self.container.startswith("Armory"):
            return "Armoury " + self.container[len("Armory"):].replace("Feets", "Feet").replace("Rings", "Ring")
        if self.container.startswith("RetainerPage"):
            return f"{self.group} page {self.container[len('RetainerPage'):]}"
        return self.group


def pieces_from_state(state: dict, data: GearData) -> list[Piece]:
    """Every gear piece in equipped gear, the armoury chest, bags, saddlebag and retainer
    bags. Retainer market listings and retainer equipment are left out (already selling,
    or the retainer is wearing it)."""
    rows: list[tuple[dict, str]] = [(r, "") for r in state.get("inventory", [])]
    for ret in (state.get("retainers") or {}).values():
        rows.extend((r, str(ret.get("name") or "retainer")) for r in ret.get("items", []))
    out = []
    for row, owner in rows:
        c = str(row.get("container", ""))
        if not (c == "EquippedItems" or c.startswith(("Armory", "Inventory", "SaddleBag", "PremiumSaddleBag", "RetainerPage"))):
            continue
        iid = adv._to_int(str(row.get("itemId", 0)))
        hq = bool(row.get("hq", False))
        if iid >= adv.HQ_ID_OFFSET:
            iid, hq = iid - adv.HQ_ID_OFFSET, True
        if iid not in data.gear:
            continue
        out.append(Piece(key=len(out), item_id=iid, hq=hq, container=c, owner=owner,
                         spiritbond=adv._to_int(str(row.get("spiritbond", 0))),
                         materia=len(row.get("materia") or []), slot=adv._to_int(str(row.get("slot", -1)), -1),
                         glamour=adv._to_int(str(row.get("glamourId", 0)))))
    # The armoire and glamour dresser as last seen (plugin 0.4.0.0, #36). An outfit in the dresser is
    # stored under the outfit's own item id, so it is expanded into its pieces.
    for section, container in (("armoire", "Armoire"), ("glamourDresser", "GlamourDresser")):
        for it in (state.get(section) or {}).get("items", []):
            iid = adv._to_int(str(it.get("itemId", 0)))
            hq = bool(it.get("hq", False))
            subs = [iid]
            if container == "GlamourDresser" and iid in data.outfits:
                filled = it.get("outfitSlots")
                slots = data.outfit_slots.get(iid, {})
                # Plugin 0.6.0.0 says which slots of an outfit are filled (partial outfits since 7.4, #39).
                subs = [slots[n] for n in filled if n in slots] if filled is not None else list(data.outfits[iid])
            for sub in subs:
                if sub in data.gear:
                    out.append(Piece(key=len(out), item_id=sub, hq=hq and sub == iid, container=container,
                                     outfit=iid if sub != iid else 0,
                                     unverified=container == "GlamourDresser" and iid in data.outfits
                                     and it.get("outfitSlots") is None))
    return out


def played_jobs(job_levels: dict[str, int]) -> dict[str, int]:
    """Jobs with a level, a base class folded into its job once the job is unlocked."""
    levels = {k: v for k, v in job_levels.items() if v > 0}
    for cls, jobs in CLASS_TO_JOBS.items():
        if cls in levels and any(j in levels for j in jobs):
            del levels[cls]
    return levels


def job_of(abbr: str, levels: dict[str, int]) -> str:
    """A gearset saved for a base class counts for its job when that is what is played."""
    if abbr in levels:
        return abbr
    for j in CLASS_TO_JOBS.get(abbr, []):
        if j in levels:
            return j
    return abbr


# --------------------------------------------------------------------------
# The decision
# --------------------------------------------------------------------------

@dataclass
class Verdict:
    piece: Piece
    action: str
    why: str
    side: list[str] = field(default_factory=list)       # materia steps
    gap: str = ""      # why a piece nothing needs is still ASK: "look", "gearset" or "materia"
    trace: list[tuple[str, bool, str]] = field(default_factory=list)   # (letter, applies, text)
    gearsets: list[str] = field(default_factory=list)   # gearset names that use this piece
    seals: int = 0
    market: str = ""


def _rank(p: Piece, g: Gear, gearset_keys: set[int], data: GearData, job: str) -> tuple:
    """Higher is better: our score for the job, then a carried copy over a stored one, then the
    copy already worn or saved in a gearset or sitting in the armoury, so a duplicate in the bags
    is the one that goes."""
    return (*data.score(job, g, p.hq), not p.stored, p.equipped, p.key in gearset_keys,
            p.container.startswith("Armory"), -p.key)


def pick_best(cands: list[Piece], data: GearData, slot: str, gearset_keys: set[int], job: str = "") -> list[Piece]:
    """The best piece (two for rings), plus every different item tied with the last one picked
    (see GearData.tie_key). Another copy of an item already picked is a duplicate, not a tie."""
    ordered = sorted(cands, key=lambda p: _rank(p, data.gear[p.item_id], gearset_keys, data, job), reverse=True)
    need = 2 if slot == "Ring" else 1
    picked: list[Piece] = []
    for p in ordered:
        g = data.gear[p.item_id]
        if len(picked) >= need:
            last = picked[need - 1]
            if data.tie_key(job, g, p.hq) != data.tie_key(job, data.gear[last.item_id], last.hq):
                break
            if any(q.item_id == p.item_id and q.hq == p.hq for q in picked):
                continue
        elif g.unique and any(q.item_id == p.item_id for q in picked):
            continue    # two rings, but only one copy of a unique ring can be worn
        picked.append(p)
    return picked


def gearset_members(pieces: list[Piece], gearsets: list[dict]) -> dict[int, list[str]]:
    """Piece key -> names of the gearsets that use it. A gearset names an item id and HQ flag,
    not a physical piece, so references go to the copies worn or in the armoury first."""
    refs: dict[tuple[int, bool], list[str]] = defaultdict(list)
    for gs in gearsets:
        for it in gs.get("items", []):
            if it.get("slot") in GEARSET_SLOT:
                refs[(int(it["itemId"]), bool(it.get("hq")))].append(str(gs.get("name") or f"gearset {gs.get('id', 0) + 1}"))
    out: dict[int, list[str]] = {}
    copies: dict[tuple[int, bool], list[Piece]] = defaultdict(list)
    for p in pieces:
        copies[(p.item_id, p.hq)].append(p)
    for k, names in refs.items():
        ps = sorted(copies.get(k, []), key=lambda p: (p.stored, not p.equipped, not p.container.startswith("Armory"), p.key))
        if not ps:
            continue
        # Several gearsets naming the same item usually share one copy (a ring for five jobs).
        distinct_per_set: dict[str, int] = defaultdict(int)
        for n in names:
            distinct_per_set[n] += 1
        need = max(distinct_per_set.values())
        for p in ps[:need]:
            out.setdefault(p.key, []).extend(sorted(set(names)))
    return out


def horizon(job: str, level: int, levels: dict[str, int], data: GearData, window: int | None,
            role_lookahead: bool) -> int:
    """How far ahead a job looks. Daniel, 2026-09-27: err on the side of keeping, so by default
    every level up to the cap. Narrowing is opt-in: --window N stops N levels ahead, and
    --role-lookahead stops at the highest job in the same role (at least 5 levels ahead)."""
    cap = LEVEL_CAPS.get(job, MAX_LEVEL)
    if window is None and not role_lookahead:
        return cap
    h = level + (window if window is not None else DEFAULT_WINDOW)
    if role_lookahead:
        group = data.role_group(job)
        h = max([h] + [lvl for j, lvl in levels.items() if data.role_group(j) == group])
    return min(h, cap)


def locked_jobs(job_levels: dict[str, int], data: GearData) -> dict[str, int]:
    """Jobs and classes not unlocked yet, with the level each starts at. A job that grows out of a
    class (Paladin from Gladiator) is covered by its class. Each one arrives with a gear set for
    its starting level (Daniel, 2026-09-27), so only gear above that level is of use to it."""
    out = {}
    for abbr, start in data.starting_level.items():
        if abbr == "ADV" or job_levels.get(abbr, 0) > 0 or data.parent.get(abbr, abbr) != abbr:
            continue
        out[abbr] = start
    return out


def best_map(pieces: list[Piece], data: GearData, levels: dict[str, int], window: int | None,
             gearset_keys: set[int], role_lookahead: bool = False,
             job_gearset_keys: dict[str, set[int]] | None = None,
             locked: dict[str, int] | None = None,
             recommended: dict | None = None,
             later: dict[tuple[str, str], dict[int, list[Piece]]] | None = None,
             ) -> tuple[dict[int, list[str]], dict[tuple[str, str], list[Piece]], set[tuple[str, str]]]:
    """Piece key -> reasons it is best ("DRG 61" now, "DRG at 63" soon), and the best pieces
    now per (job, slot) for the gearset check. When `later` is given it is filled with the best
    pieces at each future level up to the horizon, per (job, slot), so a piece that is not best
    can name what beats it (#11). At each level, pieces whose stats suit the job win. When the job
    owns none that do, the piece its own gearset uses still counts (#33: her
    Astrologian wears Wolf Earrings, which carry only a crafting stat), but nothing else does,
    so a crafter is never told to wear gathering trousers."""
    job_gearset_keys = job_gearset_keys or {}
    reasons: dict[int, list[str]] = defaultdict(list)
    now_best: dict[tuple[str, str], list[Piece]] = {}
    game_slots: set[tuple[str, str]] = set()
    by_slot: dict[str, list[Piece]] = defaultdict(list)
    for p in pieces:
        if not p.unverified:
            by_slot[data.gear[p.item_id].slot].append(p)
    at = {(p.container, p.slot): p for p in pieces if not p.stored}
    for job, lvl in sorted(levels.items()):
        top = horizon(job, lvl, levels, data, window, role_lookahead)
        game = game_picks(recommended, job, lvl, at, data)
        for slot, ps in by_slot.items():
            wearable = [p for p in ps if job in data.gear[p.item_id].jobs]
            if not wearable:
                continue
            fitting = [p for p in wearable if data.fits(job, data.gear[p.item_id])]

            def best_at(level: int) -> list[Piece]:
                pool = [p for p in fitting if data.gear[p.item_id].equip_level <= level]
                if level > lvl:
                    # Scaling gear (Neophyte's Ring, Azeyma's Earrings) is not assumed to hold up at levels
                    # the job has not reached: keep the real gear for those (Daniel, 2026-09-29).
                    pool = [p for p in pool if not data.gear[p.item_id].stats & SCALING_MAIN_STATS] or pool
                # Pieces carrying the stats the job uses always beat stat-less ones, whatever the item
                # level: a stat-less glamour set in the dresser must never push out real gear (#36).
                pool = [p for p in pool if data.useful(job, data.gear[p.item_id])] or pool
                pool = pool or [p for p in wearable if data.gear[p.item_id].equip_level <= level
                                and p.key in job_gearset_keys.get(job, set())]
                return pick_best(pool, data, slot, gearset_keys, job)

            now = best_at(lvl)
            if game is not None:
                # Daniel, 2026-09-29: best now is whatever the game's own Recommended Gear picks. It only
                # sees the armoury chest and equipped gear, so a piece elsewhere counts only when our
                # ranking puts it above the game's pick. When the game had candidates and picked nothing
                # (a shield for a job with a two-handed weapon), nothing is best there.
                picks = game.get(slot, [])
                seen = [p for p in fitting if (p.equipped or p.container.startswith("Armory"))
                        and data.gear[p.item_id].equip_level <= lvl]
                if picks:
                    top_pick = max(data.score(job, data.gear[p.item_id], p.hq) for p in picks)
                    now = picks + [p for p in now if p not in picks and not (p.equipped or p.container.startswith("Armory"))
                                   and data.score(job, data.gear[p.item_id], p.hq) > top_pick]
                    # A second player, 2026-10-15: what the job's gearset saves at the same item level as the game's
                    # pick is kept too. The game's own button keeps it, though its record named another piece.
                    top_ilvl = max(data.gear[p.item_id].ilvl for p in picks)
                    now += [p for p in fitting if p not in now and p.key in job_gearset_keys.get(job, set())
                            and data.gear[p.item_id].ilvl >= top_ilvl and data.gear[p.item_id].equip_level <= lvl]
                    game_slots.add((job, slot))
                elif seen:
                    now = []
                    game_slots.add((job, slot))
            if game is None and now:
                # Daniel, 2026-10-15: with no usable record of the game's picks (it moved, or is from another
                # level), our ranking passed over his Armorer's and Culinarian's saved Archaeoskin Breeches of
                # Gathering (i65) for crafting legs, though the game picks those breeches. What the job's
                # gearset saves stays best unless something with a higher item level beats it.
                top_ilvl = max(data.gear[p.item_id].ilvl for p in now)
                now = now + [p for p in wearable if p not in now and p.key in job_gearset_keys.get(job, set())
                             and data.gear[p.item_id].equip_level <= lvl and data.gear[p.item_id].ilvl >= top_ilvl]
            now_best[(job, slot)] = now
            for p in now:
                reasons[p.key].append(f"{job} {lvl}" + (" (the game's pick)" if game and p in game.get(slot, []) else ""))
            now_keys = {p.key for p in now}
            for future in range(lvl + 1, top + 1):
                picks = best_at(future)
                if later is not None:
                    later.setdefault((job, slot), {})[future] = picks
                for p in picks:
                    g = data.gear[p.item_id]
                    tag = f"{job} at {g.equip_level}"
                    if p.key not in now_keys and g.equip_level > lvl and tag not in reasons[p.key]:
                        reasons[p.key].append(tag)
    for job, start in sorted((locked or {}).items()):
        top = horizon(job, start, levels, data, window, role_lookahead)
        for slot, ps in by_slot.items():
            # Everything owned still competes (a level 1 Neophyte's Ring outranks old rings for a job
            # that starts at 1); only a winner above the starting level gets credit, because the job's
            # own starting gear covers the rest (reviewer finding, 2026-09-27).
            fitting = [p for p in ps if data.fits(job, data.gear[p.item_id])]
            for future in range(start + 1, top + 1):
                pool = [q for q in fitting if data.gear[q.item_id].equip_level <= future]
                pool = [q for q in pool if not data.gear[q.item_id].stats & SCALING_MAIN_STATS] or pool
                pool = [q for q in pool if data.useful(job, data.gear[q.item_id])] or pool
                for p in pick_best(pool, data, slot, gearset_keys, job):
                    g = data.gear[p.item_id]
                    tag = f"{job} at {g.equip_level} (not unlocked yet)"
                    if g.equip_level > start and tag not in reasons[p.key]:
                        reasons[p.key].append(tag)
    return dict(reasons), now_best, game_slots


def game_picks(recommended: dict | None, job: str, level: int, at: dict, data: GearData) -> dict[str, list[Piece]] | None:
    """The game's Recommended Gear picks for a job as pieces, by slot. None when the plugin has no
    record for the job, it was taken at another level, or a picked slot no longer holds that item
    (the armoury changed since): then our own ranking decides."""
    rec = (recommended or {}).get(job)
    if not rec or adv._to_int(str(rec.get("level", 0))) != level:
        return None
    out: dict[str, list[Piece]] = defaultdict(list)
    for it in rec.get("items", []):
        slot = GAME_SLOTS.get(str(it.get("slot")))
        if not slot:
            continue
        p = at.get((str(it.get("container")), adv._to_int(str(it.get("containerSlot", -1)), -1)))
        if p is None or p.item_id != adv._to_int(str(it.get("itemId", 0))) or p.item_id not in data.gear:
            return None
        if p not in out[slot]:
            out[slot].append(p)
    return out


def _outclassed(p: Piece, data: GearData, levels: dict[str, int], now_best: dict[tuple[str, str], list[Piece]],
                later: dict[tuple[str, str], dict[int, list[Piece]]] | None = None,
                window: int | None = None, role_lookahead: bool = False) -> str:
    """Why a piece is not best, per job: the piece that beats it, with its item level and where it is
    (#11). For a job below the piece's equip level that is the winner at that level; "cannot wear it
    until level N" only when that level is past how far the job looks ahead."""
    g = data.gear[p.item_id]
    jobs = [j for j in levels if data.fits(j, g)]
    if not jobs:
        return ("none of your jobs can wear it" if not any(j in g.jobs for j in levels)
                else "its stats suit none of your jobs")
    jobs.sort(key=lambda j: (g.equip_level > levels[j], -levels[j], j))   # jobs that could wear it now first
    parts = []
    for j in jobs:
        if g.equip_level > levels[j]:
            when = f"{j} at {g.equip_level}"
            best = (later or {}).get((j, g.slot), {}).get(g.equip_level)
            if best is None:
                # Daniel's Stonegold Degen (#11): only say this when the level is out of reach.
                top = horizon(j, levels[j], levels, data, window, role_lookahead)
                cap = LEVEL_CAPS.get(j, MAX_LEVEL)
                beyond = (f", past level {cap}, where {j} stops" if g.equip_level > cap
                          else f", past the level {top} lookahead")
                parts.append(f"{j} {levels[j]} cannot wear it until level {g.equip_level}{beyond}")
                continue
        else:
            when, best = f"{j} {levels[j]}", now_best.get((j, g.slot)) or []
        if any(q.item_id == p.item_id and q.hq == p.hq for q in best):
            copy = next(q for q in best if q.item_id == p.item_id and q.hq == p.hq)
            parts.append(f"{when} already keeps another copy ({copy.where})")
        elif best:
            top_piece = best[-1]
            tg = data.gear[top_piece.item_id]
            parts.append(f"{tg.name}{' HQ' if top_piece.hq else ''} (IL {tg.ilvl}, {top_piece.where}) beats it for {when}")
    if len(parts) > 2:
        parts = parts[:2] + [f"{len(parts) - 2} more"]
    return "not best: " + "; ".join(parts)


def decide(pieces: list[Piece], data: GearData, job_levels: dict[str, int], gearsets: list[dict],
           answers: dict[str, set[int]] | None = None, window: int | None = None,
           role_lookahead: bool = False, include_locked: bool = True,
           recommended: dict | None = None,
           recipe_needs: dict[int, str] | None = None,
           progress: dict | None = None,
           kept: set[int] | None = None,
           armoire_read: bool = True) -> tuple[list[Verdict], list[str]]:
    """Run BAG MESS over every piece. Returns a verdict per piece (equipped pieces included,
    always KEEP) and the gearset updates: slots where a gearset is not using the best piece.

    recipe_needs maps an item id to the unfinished level-log recipe that needs it (#41); such a
    piece is KEEP at step R, right after Best. None skips the step (no completion data).

    progress is the plugin's 0.7.0.0 section (Grand Company rank, desynthesis quest). None means an
    older dump: both are assumed done and the trace says so.

    kept holds the item ids the player keeps (`bagmess keep`, #9): every carried copy is
    KEEP at step K, after Best and Recipe, so it is never an action or ASK again.

    armoire_read False means the dump has no complete armoire read (#42): a piece the armoire takes is
    ASK at step A, since whether a copy is already there decides between ARMOIRE and the steps below."""
    answers = answers or {"yes": set(), "no": set()}
    levels = played_jobs(job_levels)
    members = gearset_members(pieces, gearsets)
    job_keys: dict[str, set[int]] = defaultdict(set)
    name_jobs: dict[str, set[str]] = defaultdict(set)
    for gs in gearsets:
        name_jobs[str(gs.get("name") or f"gearset {gs.get('id', 0) + 1}")].add(job_of(str(gs.get("classJob", "")), levels))
    for key, names in members.items():
        for n in names:
            for j in name_jobs.get(n, ()):
                job_keys[j].add(key)
    locked = locked_jobs(job_levels, data) if include_locked else {}
    later: dict[tuple[str, str], dict[int, list[Piece]]] = {}
    reasons, now_best, game_slots = best_map(pieces, data, levels, window, set(members), role_lookahead, job_keys,
                                             locked, recommended, later)
    crafters = {c: job_levels.get(c, 0) for c in CRAFTERS}
    gc_rank = (progress or {}).get("grandCompanyRank") if progress else None
    desynth_quest = (progress or {}).get("desynthesisUnlocked") if progress else None
    armoire_taken: set[int] = set()
    in_armoire = {p.item_id for p in pieces if p.container == "Armoire"}
    in_dresser = {p.item_id for p in pieces if p.container == "GlamourDresser" and not p.outfit}
    registered = {p.outfit for p in pieces if p.outfit}
    # Outfit slots the plugin confirms are filled (#10): (outfit, piece), NQ or HQ alike.
    filled = {(p.outfit, p.item_id) for p in pieces if p.outfit and not p.unverified}
    owned = {p.item_id for p in pieces if not p.outfit}
    verdicts = []
    for p in sorted(pieces, key=lambda p: (not p.equipped, p.key)):
        g = data.gear[p.item_id]
        v = Verdict(piece=p, action="", why="", gearsets=members.get(p.key, []))
        if p.stored:
            # Daniel, 2026-09-29 (#36): a stored piece competes for Best. Take it out only when it is
            # the best piece a job has at its current level and no carried piece covers that slot.
            place = STORED_CONTAINERS[p.container].lower()
            short = []
            for (job, slot), best_now in now_best.items():
                if p not in best_now or not data.useful(job, g):
                    continue
                # Take it out unless carried pieces at least as good already fill the slot (two for rings).
                mine = data.score(job, g, p.hq)
                covered = sum(1 for q in best_now if not q.stored and data.score(job, data.gear[q.item_id], q.hq) >= mine)
                if covered < (2 if slot == "Ring" else 1):
                    short.append(f"{job} {levels.get(job, '?')}")
            if short:
                v.action, v.why = RETRIEVE, f"best for {', '.join(short)} now; take it out of the {place}"
            else:
                later = reasons.get(p.key, [])
                v.action, v.why = STORED, ("stays in the " + place + (f" (best later: {', '.join(later)})" if later else ""))
            v.trace.append(("B", v.action == RETRIEVE, v.why))
            verdicts.append(v)
            continue
        if p.spiritbond >= FULL_SPIRITBOND:
            v.side.append("convert to materia (100% spiritbond)")
        # B
        best = reasons.get(p.key, [])
        if p.equipped:
            v.trace.append(("B", True, "you are wearing it"))
            v.action, v.why = KEEP, "wearing it"
        elif best:
            now = [r for r in best if " at " not in r]
            soon = [r for r in best if " at " in r]
            text = ("best for " + ", ".join(now) if now else "") + ("; " if now and soon else "") + \
                   ("best soon: " + ", ".join(soon) if soon else "")
            v.trace.append(("B", True, text))
            v.action, v.why = KEEP, text
        else:
            v.trace.append(("B", False, _outclassed(p, data, levels, now_best, later, window, role_lookahead)))
            # Daniel, 2026-09-27: relic weapons from every expansion are kept in some form.
            # Raid and tomestone weapons are blue, so purple weapons are the relic lines. The
            # only purple piece that is not a weapon or tool is the Eternity Ring, kept too.
            if g.rarity == RELIC_RARITY:
                v.trace.append(("B", True, RELIC_WHY))
                v.action, v.why = KEEP, RELIC_WHY
        # R: gear an unfinished crafting-log recipe needs (Daniel, 2026-09-29, #41: a Blunt weapon
        # for its Vintage recipe). Cleanup never lists gear, so bagmess keeps these itself.
        if not v.action and recipe_needs is not None:
            need = recipe_needs.get(p.item_id)
            if need:
                v.trace.append(("R", True, f"an unfinished crafting-log recipe needs it: {need}"))
                v.action, v.why = KEEP, f"needed for {need}"
            else:
                v.trace.append(("R", False, "no unfinished crafting-log recipe needs it"))
        # K: the player keeps it (#9: quest and keepsake pieces that came back as ASK on every review).
        # It wins over Best and Recipe too, so the piece is named once, on the kept line.
        if p.item_id in (kept or ()) and not p.equipped:
            v.trace.append(("K", True, KEPT_WHY))
            v.action, v.why = KEEP, KEPT_WHY
        if v.action:
            verdicts.append(v)
            continue
        # A: the armoire holds one copy of an item (Daniel, 2026-09-29: a further copy cascades down)
        if p.item_id in data.armoire and not armoire_read:
            v.trace.append(("A", True, ARMOIRE_NOT_READ))
            v.action, v.why = ASK, ARMOIRE_NOT_READ
            verdicts.append(v)
            continue
        if p.item_id in data.armoire and p.item_id not in armoire_taken and p.item_id not in in_armoire:
            armoire_taken.add(p.item_id)
            v.trace.append(("A", True, "the armoire takes it"))
            v.action, v.why = ARMOIRE, "the armoire takes it"
        else:
            v.trace.append(("A", False, "the armoire already holds one" if p.item_id in in_armoire
                            else "already sending one copy to the armoire" if p.item_id in data.armoire
                            else "the armoire does not take it"))
        # G
        if not v.action:
            if p.item_id in data.armoire:
                # Daniel, 2026-09-29: armoire items never go to the dresser; they glamour from the armoire.
                v.trace.append(("G", False, "an armoire item: its look is used straight from the armoire"))
            elif p.item_id in in_dresser:
                v.trace.append(("G", False, "the glamour dresser already holds its look"))
            elif (outfit := outfit_flag(p, data, answers, registered, filled, owned)) is not None:
                # Daniel, 2026-09-29 (#39): a piece of an outfit glamour is flagged at G for the player to choose.
                v.trace.append(("G", *outfit))
                if outfit[0]:
                    v.action, v.why = OUTFIT, outfit[1]
            elif p.item_id in answers.get("yes", set()):
                v.trace.append(("G", True, "you want its look"))
                v.action, v.why = DRESSER, "you want its look"
            elif p.item_id in answers.get("no", set()):
                v.trace.append(("G", False, "you said no to its look"))
            elif g.glamour_ok:
                v.trace.append(("G", False, 'not asked yet; bagmess glamour yes "ITEM NAME" makes it DRESSER'))
            else:
                v.trace.append(("G", False, "cannot be used as glamour"))
        # M
        if p.materia:
            v.side.append(f"retrieve {p.materia} materia first")
        v.trace.append(("M", bool(v.side), "; ".join(v.side) if v.side else "no materia to convert or retrieve"))
        # E
        if not v.action:
            # Only gear the Grand Company accepts (Daniel, 2026-09-27: otherwise the E step is skipped):
            # a green, blue or pink name, a vendor sell price and rank 6; seals come from its item level.
            # Checked against the game's own Expert Delivery list on 2026-10-01: 286 of 286 pieces agree.
            # Calamity Salvager gear and off-hand tools are accepted, whatever the wikis and AllaganLib say.
            colour = EXPERT_RARITIES.get(g.rarity)
            seals = data.seals.get(g.ilvl, 0)
            if not colour:
                v.trace.append(("E", False, "white or purple name, no expert delivery"))
            elif gc_rank is not None and gc_rank < EXPERT_MIN_RANK:
                v.trace.append(("E", False, f"expert delivery opens at Grand Company rank {EXPERT_MIN_RANK}, you are rank {gc_rank}"))
            elif g.price_low <= 0:
                v.trace.append(("E", False, "no vendor sell price, so expert delivery refuses it"))
            elif seals <= 0:
                v.trace.append(("E", False, f"no seal value for item level {g.ilvl}"))
            else:
                v.seals = seals
                rank_note = "" if gc_rank is not None else "; Grand Company rank unknown, assumed 6 or higher"
                v.trace.append(("E", True, f"{colour}, {seals} seals{rank_note}"))
                v.action, v.why = EXPERT, f"{colour}: {seals} seals"
        # S (desynthesis)
        if not v.action:
            if not g.desynth:
                v.trace.append(("S", False, "cannot be desynthesised"))
            elif desynth_quest is False:
                v.trace.append(("S", False, "desynthesis is locked until the quest Gone to Pieces is done"))
            elif crafters.get(g.repair_job, 0) < DESYNTH_LEVEL:
                v.trace.append(("S", False, f"needs {g.repair_job or 'a crafter'} at level {DESYNTH_LEVEL}, "
                                            f"you are {crafters.get(g.repair_job, 0)}"))
            else:
                quest_note = "" if desynth_quest else "; Gone to Pieces assumed done"
                v.trace.append(("S", True, f"desynthesise as {g.repair_job} (level {crafters[g.repair_job]}){quest_note}"))
                v.action, v.why = DESYNTH, f"as {g.repair_job}"
        # S (sell) is decided once market prices are in, see apply_sell.
        verdicts.append(v)
    return verdicts, gearset_updates(pieces, data, levels, gearsets, now_best, members, game_slots)


def listable(p: Piece, g: Gear, marketable: set[int] | None) -> tuple[bool, str]:
    """Whether this copy can go on the market board, and why not. The item must be tradable and
    marketable, and the copy must never have been worn: gear with any spiritbond is market
    prohibited (Daniel, 2026-09-29: his Gajaskin Circlet HQ at spiritbond 1). A copy carrying a
    glamour is treated as not listable too, until checked in game."""
    if g.untradable:
        return False, "cannot be traded"
    if marketable is not None and g.id not in marketable:
        return False, "the market board does not take it"
    if p.spiritbond > 0:
        return False, "worn (spiritbond), so the market board refuses it"
    if p.glamour:
        return False, "it carries a glamour"
    return True, ""


def outfit_flag(p: Piece, data: GearData, answers: dict[str, set[int]], registered: set[int],
                filled: set[tuple[int, int]], owned: set[int]) -> tuple[bool, str] | None:
    """None when the piece belongs to no outfit or the player said no to the piece itself. Otherwise the
    G step: (True, OUTFIT note) naming the outfit and its empty slot, or (False, why it goes on down):
    the player said no to its outfit, or the registered outfit already holds this piece (#10)."""
    oids = data.outfit_of(p.item_id)
    if not oids or p.item_id in answers.get("no", set()):
        return None
    wanted = [o for o in oids if o not in answers.get("no", set())]
    if not wanted:
        return False, "you said no to its outfit"
    open_ = [o for o in wanted if (o, p.item_id) not in filled]
    if not open_:
        # Daniel, 2026-10-22 (#10): Botanist's Attire had every slot filled and still asked for HQ duplicates.
        names = ", ".join(data.outfit_names.get(o, f"outfit {o}") for o in wanted)
        return False, f"its slot in {names} is already filled in the dresser"
    oid = next((o for o in open_ if o in registered), open_[0])
    parts = data.outfits[oid]
    name = data.outfit_names.get(oid, f"outfit {oid}")
    slot = data.gear[p.item_id].slot.lower()
    if oid in registered:
        if any(o == oid for o, _ in filled):
            return True, f"part of {name}: its {slot} slot in the dresser is empty; add it"
        # Plugin older than 0.6.0.0: no word on which slots are filled.
        return True, f"part of {name}, already registered in the dresser: add it if its {slot} slot is empty"
    have = sum(1 for part in parts if part in owned)
    return True, (f"part of {name}, not in the dresser yet, so its {slot} slot is empty: "
                  f"you have {have} of {len(parts)} pieces; register it in the glamour dresser")


OR_LIST = "or list it"


def apply_sell(verdicts: list[Verdict], data: GearData, market: dict[int, dict | None] | None,
               marketable: set[int] | None = None) -> None:
    """Daniel, 2026-09-27 (#34): a listing always beats a vendor sale, whatever the price.
    LIST whenever the market board takes the piece; VENDOR only when it cannot be listed.
    marketable None means unknown (--no-market), and then any tradable piece is LIST."""
    for v in verdicts:
        g = data.gear[v.piece.item_id]
        can_list, why_not = listable(v.piece, g, marketable)
        price, scope, _ = adv.summarise_market((market or {}).get(g.id), v.piece.hq)
        if v.action == DESYNTH and can_list and price is not None:
            # Desynthesis stays ahead of selling (#34); the price is shown so a valuable piece can be sold instead.
            v.market = f"{price:,} {scope}"
            v.side.append(f"{OR_LIST}: market {v.market}")
        if v.action:
            continue
        glamour_unasked = any(t[0] == "G" and t[2].startswith("not asked") for t in v.trace)
        if can_list:
            v.market = f"{price:,} {scope}" if price is not None else ""
            v.action, v.why = "LIST", f"market {v.market}" if v.market else "list it on the market board (no price data)"
        elif g.price_low > 0:
            v.action, v.why = "VENDOR", f"{why_not}; vendor pays {g.price_low}"
        elif g.indisposable:
            v.action, v.why = KEEP, "cannot be sold or discarded"
        elif glamour_unasked:
            # Discarding cannot be undone and nobody pays for it, so the look decides (G).
            v.action, v.gap = ASK, "look"
            v.why = ASK_GLAMOUR_WHY
        else:
            v.action, v.why = "DISCARD", "nobody buys it"
        v.trace.append(("S", True, f"{v.action}: {v.why}"))


GAP_WHY = {"look": "want its look?", "gearset": "a gear set still uses it.", "materia": "materia is still in it."}
ROUTE_WORDS = {EXPERT: "hand it in for seals", DESYNTH: "desynthesize it", "LIST": "put it on the market board",
               "VENDOR": "sell it to a shop", "DISCARD": "discard it"}


def hold_unproven(verdicts: list[Verdict], data: GearData) -> None:
    """A piece leaves only when nothing about it is open (2026-12-26): no gear set uses it, its look
    was answered or cannot be used, and no materia is in it. Otherwise it is ASK, and the reason
    names what is open and the route that waits behind the answer."""
    for v in verdicts:
        if v.action not in DISPOSALS:
            continue
        unasked = data.gear[v.piece.item_id].glamour_ok and any(
            step == "G" and text.startswith("not asked") for step, _, text in v.trace)
        materia = any(step.startswith(("convert", "retrieve")) for step in v.side)
        gap = "look" if unasked else "gearset" if v.gearsets else "materia" if materia else ""
        if not gap:
            continue
        v.why = f"{GAP_WHY[gap]} If not, {ROUTE_WORDS[v.action]} ({v.why})"
        v.action, v.gap = ASK, gap
        v.trace.append(("S", True, f"{v.action}: {v.why}"))


def gear_line(v: Verdict) -> tuple[str, str]:
    """(decision, the few words hover shows) for one piece."""
    if v.action == ASK:
        return decision.ASK, "Your call: " + {"look": "want this look?", "gearset": "still in a gearset",
                                              "materia": "take materia out first"}.get(v.gap, "armoire not read yet")
    if v.action == ARMOIRE:
        return decision.MOVE, "Store it: armoire"
    if v.action in (DRESSER, OUTFIT):
        return decision.MOVE, "Store it: glamour dresser"
    if v.action in DISPOSALS:
        return decision.SAFE, ""
    if v.action == STORED:
        return decision.KEEP, "Keep: stored"
    job = re.match(r"best for ([A-Z]{3})", v.why)
    if v.action == RETRIEVE:
        return decision.KEEP, f"Take out: best for {job[1]}" if job else "Take out: a job needs it"
    soon = re.match(r"best soon: ([A-Z]{3}) at (\d+)", v.why)
    text = ("you wear it" if v.why == "wearing it" else f"best for your {job[1]}" if job
            else f"for {soon[1]} at {soon[2]}" if soon else "your choice" if v.why == KEPT_WHY
            else "relic" if v.why == RELIC_WHY else "a recipe needs it" if v.why.startswith("needed for") else "")
    return decision.KEEP, f"Keep: {text}" if text else "Keep"


def gearset_updates(pieces: list[Piece], data: GearData, levels: dict[str, int], gearsets: list[dict],
                    now_best: dict[tuple[str, str], list[Piece]], members: dict[int, list[str]],
                    game_slots: set[tuple[str, str]] | None = None) -> list[str]:
    """One line per gearset slot where a better piece is owned than the one saved."""
    lines = []
    for gs in gearsets:
        job = job_of(str(gs.get("classJob", "")), levels)
        name = str(gs.get("name") or f"gearset {gs.get('id', 0) + 1}")
        saved: dict[str, list[tuple[int, bool]]] = defaultdict(list)
        for it in gs.get("items", []):
            s = GEARSET_SLOT.get(str(it.get("slot")))
            if s:
                saved[s].append((int(it["itemId"]), bool(it.get("hq"))))
        for slot in SLOT_ORDER:
            best = now_best.get((job, slot)) or []
            if not best:
                continue
            n = 2 if slot == "Ring" else 1
            zero = (0,) * 8
            have = sorted((data.score(job, data.gear[i], hq) if i in data.gear else zero for i, hq in saved.get(slot, [])),
                          reverse=True)
            have = (have + [zero] * n)[:n]
            if slot == "OffHand" and not saved.get(slot) and any(s == "MainHand" for s in saved):
                continue   # two-handed main hand: nothing goes in the off hand
            worst_saved = min(have)
            from_game = (job, slot) in (game_slots or set())
            for p in best:
                g = data.gear[p.item_id]
                if (p.item_id, p.hq) in saved.get(slot, []):
                    continue   # already saved
                if not from_game and data.score(job, g, p.hq) <= worst_saved:
                    continue   # no better than what is saved (a tie is not an update)
                if from_game and any(i in data.gear and data.gear[i].ilvl >= g.ilvl for i, hq in saved.get(slot, [])):
                    continue   # A second player, 2026-10-15: at the same item level the game's own button keeps what
                    # she saved, though its record named another piece (Nameless Togi vs Rainbow Bolero HQ,
                    # Red Boots vs Archaeoskin Shoes HQ, all i115). Only a higher item level is an update.
                if not data.useful(job, g):
                    continue   # a stat-less piece is never worth putting in a gearset
                lines.append(f"{name} ({job} {levels.get(job, '?')}), {slot}: {g.name}{' HQ' if p.hq else ''} "
                             f"(i{g.ilvl}, {p.where})")
    return lines


# --------------------------------------------------------------------------
# Glamour answers
# --------------------------------------------------------------------------

def report_answers(path: Path | None, state: dict) -> dict[str, set[int]]:
    if path is None and not DEFAULT_ANSWERS.exists():
        raw = state.get("glamour") or {}
        return {key: {i for i in raw.get(key) or [] if type(i) is int and i > 0} for key in ("yes", "no")}
    return load_answers(path or DEFAULT_ANSWERS)


def load_answers(path: Path, *, editing: bool = False) -> dict[str, set[int]]:
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        return {key: {int(x) for x in raw.get(key, [])} for key in ("yes", "no")}
    except FileNotFoundError:
        return {"yes": set(), "no": set()}
    except (OSError, ValueError, AttributeError, TypeError) as e:
        if editing:
            raise RuntimeError(f"Cannot read {path}; look answers were not changed") from e
        return {"yes": set(), "no": set()}


def save_answers(path: Path, answers: dict[str, set[int]]) -> None:
    adv.write_json_atomic(path, {"yes": sorted(answers["yes"]), "no": sorted(answers["no"])})


def match_items(data: GearData, query: str, held: set[int] | None = None) -> list[Gear]:
    """Gear whose name matches the query: exact name first, else a substring, preferring gear held."""
    q = query.strip().lower()
    if q.isdigit() and int(q) in data.gear:
        return [data.gear[int(q)]]
    exact = [g for g in data.gear.values() if g.name.lower() == q]
    if exact:
        return exact
    found = [g for g in data.gear.values() if q in g.name.lower()]
    if held is not None:
        mine = [g for g in found if g.id in held]
        if mine:
            return mine
    return found


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

COLUMNS = [("item", 36), ("ilvl", 4), ("lvl", 3), ("where", 16), ("action", 7), ("why", 60)]


def why_text(v: Verdict, *, base: str | None = None, side: list[str] | None = None) -> str:
    """The reason with what has to happen first: materia steps and gearsets still using the piece."""
    why = v.why if base is None else base
    side = v.side if side is None else side
    extra = list(side) if v.action != KEEP else [s for s in side if s.startswith("convert")]
    if v.gearsets and v.action != KEEP:
        extra.append("in gearset " + ", ".join(v.gearsets) + " (update it first)")
    if not extra:
        return why
    return (why.rstrip(".") if base is not None else why) + "; " + "; ".join(extra)


def _row(v: Verdict, data: GearData) -> list[str]:
    g = data.gear[v.piece.item_id]
    return [g.name + (" HQ" if v.piece.hq else ""), str(g.ilvl), str(g.equip_level), v.piece.where, v.action,
            why_text(v)]


def format_rows(rows: list[list[str]]) -> str:
    widths = [max(len(h), min(w, max((len(r[i]) for r in rows), default=0))) for i, (h, w) in enumerate(COLUMNS)]
    def fit(s: str, w: int) -> str:
        return s if len(s) <= w else s[:w - 1] + "~"
    lines = ["  ".join(h.ljust(w) for (h, _), w in zip(COLUMNS, widths)).rstrip(),
             "  ".join("-" * w for w in widths)]
    for r in rows:
        cells = [fit(c, w) if i < len(r) - 1 else c for i, (c, w) in enumerate(zip(r, widths))]
        lines.append("  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip())
    return "\n".join(lines)


def group_order(v: Verdict, retainers: list[str]) -> tuple:
    p = v.piece
    groups = ["Armoury chest", adv.BAGS_GROUP, adv.SADDLE_GROUP] + retainers + list(STORED_CONTAINERS.values())
    g = groups.index(p.group) if p.group in groups else len(groups)
    c = ARMOURY_ORDER.index(p.container) if p.container in ARMOURY_ORDER else 0
    return (g, c, ACTION_ORDER.index(v.action) if v.action in ACTION_ORDER else 99)


def lookahead_text(window: int | None, role_lookahead: bool, include_locked: bool) -> str:
    if window is None and not role_lookahead:
        text = "best looks at every level up to 100"
    elif role_lookahead:
        text = (f"best looks {window if window is not None else DEFAULT_WINDOW} levels ahead, "
                "or to your highest job in the same role (--role-lookahead)")
    else:
        text = f"best looks only {window} levels ahead (--window)"
    return text + ("" if include_locked else "; jobs not unlocked are ignored (--unlocked-only)")


def format_report(verdicts: list[Verdict], updates: list[str], data: GearData, header: list[str],
                  retainers: list[str], show_keep: bool, legend: bool, lookahead: str = "") -> str:
    out = list(header)
    if legend:
        note = "" if lookahead.startswith("best looks at every level") else f"This run: {lookahead}."
        out += ["", LEGEND.format(lookahead=note, command=adv.command("bagmess")).rstrip()]
    listed = [v for v in verdicts if not v.piece.equipped]
    groups: dict[str, list[Verdict]] = defaultdict(list)
    for v in sorted(listed, key=lambda v: (group_order(v, retainers), -data.gear[v.piece.item_id].ilvl,
                                           data.gear[v.piece.item_id].name)):
        groups[v.piece.group].append(v)
    for name, vs in groups.items():
        if name in STORED_CONTAINERS.values():
            out_now = [v for v in vs if v.action == RETRIEVE]
            out += ["", f"== {name} ({len(vs)} pieces of gear: {len(out_now)} to take out) =="]
            out.append(format_rows([_row(v, data) for v in out_now]) if out_now else "nothing to take out")
            continue
        keep = [v for v in vs if v.action == KEEP]
        shown = [v for v in vs if v.why != KEPT_WHY] if show_keep else [v for v in vs if v.action != KEEP]
        out += ["", f"== {name} ({len(vs)} pieces: {len(vs) - len(keep)} to move out, {len(keep)} to keep) =="]
        if shown:
            out.append(format_rows([_row(v, data) for v in shown]))
        else:
            out.append("nothing to move out")
    relics = [v for v in listed if v.why == RELIC_WHY]
    if relics:
        out += ["", f"== Relics ({len(relics)}, kept: the glamour dresser can hold them to free the slot) =="]
        out += [f"  {data.gear[v.piece.item_id].name} (i{data.gear[v.piece.item_id].ilvl}, {v.piece.where})" for v in relics]
    converts = [v for v in verdicts if any(s.startswith("convert") for s in v.side)]
    if converts:
        out += ["", f"== Convert to materia ({len(converts)} pieces at 100% spiritbond, kept or not) =="]
        out += [f"  {data.gear[v.piece.item_id].name}{' HQ' if v.piece.hq else ''} ({v.piece.where})" for v in converts]
    if updates:
        out += ["", f"== Gearsets to update ({len(updates)}): you own a better piece than the one saved =="]
        out += ["  " + u for u in updates]
    retrieve = [v for v in listed if v.action == RETRIEVE]
    listed = [v for v in listed if not v.piece.stored]      # stored pieces take no slot
    ask = [v for v in listed if v.gap == "look" or (v.action not in (KEEP, ARMOIRE, DRESSER, ASK) and any(
        t[0] == "G" and t[2].startswith("not asked") for t in v.trace))]
    counts = defaultdict(int)
    for v in listed:
        counts[v.action] += 1
    counts[RETRIEVE] = len(retrieve)
    freed = len(listed) - counts[KEEP] - counts[ASK] - len(retrieve)
    out += ["", "actions: " + ", ".join(f"{a} {counts[a]}" for a in ACTION_ORDER if counts[a])
            + f"; {freed} slots freed; {sum(v.seals for v in listed if v.action == EXPERT):,} seals"]
    mine = [v for v in listed if v.why == KEPT_WHY]
    if not show_keep and counts[KEEP] - len(mine):
        out.append(f"{counts[KEEP] - len(mine)} pieces kept (best, recipe or relic) are not listed; --show-keep lists them")
    if mine:
        names: dict[str, int] = defaultdict(int)
        for v in mine:
            names[data.gear[v.piece.item_id].name + (" HQ" if v.piece.hq else "")] += 1
        out.append("kept: " + ", ".join(n + (f" x{c}" if c > 1 else "") for n, c in sorted(names.items())))
        out.append(f'stop keeping one: {adv.command("bagmess unkeep")} "ITEM NAME"')
    if ask:
        out.append(f"glamour: {len(ask)} of the pieces moving out could go in the glamour dresser instead; "
                   f'mark the ones you want with: {adv.command("bagmess glamour yes")} "ITEM NAME"')
    return "\n".join(out)


def format_explain(verdicts: list[Verdict], data: GearData, ids: set[int]) -> str:
    out = []
    for v in verdicts:
        if v.piece.item_id not in ids:
            continue
        g = data.gear[v.piece.item_id]
        jobs = " ".join(sorted(g.jobs)) if len(g.jobs) <= 12 else f"{len(g.jobs)} classes and jobs"
        out.append(f"{g.name}{' HQ' if v.piece.hq else ''} (item level {g.ilvl}, equip level {g.equip_level}, "
                   f"{g.slot}; {jobs}) in {v.piece.where}: {v.action}")
        if v.gearsets:
            out.append(f"  in gearset {', '.join(v.gearsets)}")
        for letter, applies, text in v.trace:
            out.append(f"  {letter} {'yes' if applies else 'no '}  {text}")
    return "\n".join(out) if out else "no piece of that item is in the dump"


# --------------------------------------------------------------------------
# Hover lines for verdicts.json
# --------------------------------------------------------------------------

# The game's hover reports only item id and HQ, so copies of one item share a line. It leads with the
# action that loses the least, so a kept copy is never presented as one to destroy.
HOVER_ORDER = [KEEP, RETRIEVE, STORED, ARMOIRE, DRESSER, OUTFIT, ASK, EXPERT, DESYNTH, "LIST", "VENDOR", "DISCARD"]
DISPOSALS = {EXPERT, DESYNTH, "LIST", "VENDOR", "DISCARD"}
# Plain words for verdicts.json (in-game hover tip and the plugin window); bagmess CLI keeps command hints for agents.
HOVER_WHY_PLAIN = {
    KEPT_WHY: "You chose to keep this item.",
    ARMOIRE_NOT_READ: "armoire not read: use the armoire at an inn once, then press Refresh",
    ASK_GLAMOUR_WHY: (
        "nobody buys it: choose in Inventory Advisor "
        "(Yes recommends the glamour dresser, No recommends discarding, or Keep)"
    ),
}


def hover_why_text(v: Verdict, asking: int | None = None) -> str:
    """Plain-word reason for verdicts.json, preserving materia steps and gearset warnings. A sale shows
    the asking price in place of the cheapest listing bagmess's own report names."""
    base = adv.price_words(asking) if v.action == "LIST" else HOVER_WHY_PLAIN.get(v.why, v.why)
    price = f"at {asking:,} gil" if asking is not None else "(no price)"
    side = [f"{OR_LIST} {price}" if s.startswith(OR_LIST) else s for s in v.side]
    return re.sub(r"\bvendor pays (\d+)", r"a shop pays \1 gil", why_text(v, base=base, side=side))


def sell_keys(verdicts: list[Verdict]) -> set[tuple[int, bool]]:
    """(item id, HQ) of every piece a hover line offers for sale."""
    return {(v.piece.item_id, v.piece.hq) for v in verdicts
            if not v.piece.unverified and (v.action == "LIST" or any(s.startswith(OR_LIST) for s in v.side))}


def hover_entries(verdicts: list[Verdict], data: GearData, market: dict[int, dict | None] | None,
                  unchecked: list[str] = [],
                  prices: dict[tuple[int, bool], int] | None = None) -> dict[str, dict]:
    """verdicts.json entries for gear, keyed like cleanup's. unchecked names the keep checks that could not run:
    any advice to dispose of a piece then becomes ASK."""
    copies: dict[str, list[Verdict]] = defaultdict(list)
    for v in verdicts:
        if not v.piece.unverified:   # an outfit slot nobody saw filled is no copy the player has
            copies[adv.verdict_key(v.piece.item_id, v.piece.hq)].append(v)
    out = {}
    for key, vs in copies.items():
        vs.sort(key=lambda v: HOVER_ORDER.index(v.action))
        lines: dict[tuple[str, str], list[str]] = defaultdict(list)
        for v in vs:
            asking = (prices or {}).get((v.piece.item_id, v.piece.hq))
            lines[(v.action, hover_why_text(v, asking))].append(v.piece.where)
        if len(lines) == 1:
            action, why = next(iter(lines))
            summary = f"{adv.HEADINGS[action]}: {why}"
        else:
            summary = f"{len(vs)} copies differ. " + " | ".join(
                f"{adv.HEADINGS[action]} {len(places)} ({', '.join(dict.fromkeys(places))}): {why}"
                for (action, why), places in lines.items())
        action = vs[0].action
        if unchecked and any(v.action in DISPOSALS for v in vs):
            summary = f"Not checked ({', '.join(unchecked)}), do not get rid of it yet. {summary}"
            action = ASK if action in DISPOSALS else action
        ask_look = any(v.gap == "look" or v.action == OUTFIT for v in vs)
        first = vs[0].piece
        price = adv.summarise_market((market or {}).get(first.item_id), first.hq)[0]
        asking = (prices or {}).get((first.item_id, first.hq))
        decided, texts, stacks = [], [], []
        for v in vs:
            d, text = gear_line(v)
            if unchecked and v.action in DISPOSALS | {ASK}:
                d, text = decision.ASK, "Not checked yet: keep it"
            elif d == decision.SAFE:
                average = decision.average_price((market or {}).get(first.item_id), first.hq)
                text = decision.safe_line("job", 1, average if v.action == "LIST" else None, asking)
            decided.append(d)
            texts.append(text)
            if not v.piece.stored:
                stack = {"container": v.piece.container, "slot": v.piece.slot, "amount": 1, "decision": d}
                if v.piece.owner:
                    stack["retainer"] = v.piece.owner
                if d == decision.MOVE:
                    stack["to"] = "armoire" if v.action == ARMOIRE else "glamour dresser"
                stacks.append(stack)
        if decision.differ(decided):
            text = decision.differ_line(decided)
            for stack, why in zip(stacks, (t for v, t in zip(vs, texts) if not v.piece.stored)):
                stack["line"] = why
        else:
            text = texts[0]
        out[key] = {"itemId": first.item_id, "hq": first.hq, "name": data.gear[first.item_id].name,
                    "action": action, "summary": summary, "marketMin": price,
                    "askPrice": (prices or {}).get((first.item_id, first.hq)),
                    "quantity": len(vs), "where": list(dict.fromkeys(v.piece.where for v in vs)),
                    "askLook": ask_look, "line": text, "remove": decision.combine(decided), "stacks": stacks}
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    cmd = adv.command("bagmess")
    p = argparse.ArgumentParser(
        prog=cmd,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=f"""BAG MESS for gear: one action per piece in the armoury chest, bags, saddlebag, retainers,
armoire and glamour dresser. Each piece goes down the list and the first step that applies wins:
Best (KEEP), Recipe (KEEP), Armoire, Glamour (DRESSER, OUTFIT), Materia (side step), Expert
delivery, Synthesis (DESYNTH), Sell (LIST, VENDOR, DISCARD, or ASK when only the look is left).
Stored pieces are RETRIEVE or STORED. The printed legend explains each step; --no-legend hides it.

  {cmd} glamour yes "NAME"     you want its (or the outfit's) look: DRESSER
  {cmd} glamour no "NAME"      you don't: it goes on down the list
  {cmd} glamour forget "NAME"  clear the answer
  {cmd} glamour list           your answers
  {cmd} keep "NAME"            keep it: never an action or ASK again
  {cmd} unkeep "NAME"          stop keeping it (also: keep forget "NAME")
  {cmd} keep list              what you keep (also: keep --list)""")
    p.add_argument("--state", type=Path, default=None, help="InventoryAdvisor state.json (default: the plugin's)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where sheets and market responses are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true", help="re-download the datamining sheets")
    p.add_argument("--world", default=None, help="world or data center for prices (default: the character's world)")
    p.add_argument("--no-market", action="store_true", help="skip Universalis: no prices, every tradable piece is LIST")
    p.add_argument("--window", type=int, default=None,
                   help="only look this many levels ahead (default: every level up to 100)")
    p.add_argument("--role-lookahead", action="store_true",
                   help=f"only look ahead to your highest job in the same role (at least {DEFAULT_WINDOW} levels)")
    p.add_argument("--unlocked-only", action="store_true",
                   help="ignore jobs you have not unlocked yet")
    p.add_argument("--answers", type=Path, default=None, help=f"glamour answers file (default {DEFAULT_ANSWERS})")
    p.add_argument("--keep-file", type=Path, default=None,
                   help=f"items you keep, set with the bagmess keep command (default {adv.DEFAULT_KEEP})")
    p.add_argument("--show-keep", action="store_true", help="also list the pieces kept as best")
    p.add_argument("--no-legend", action="store_true", help="leave out the BAG MESS legend")
    p.add_argument("--explain", default=None, metavar="ITEM", help="every step for one item (name, part of a name, or id)")
    p.add_argument("--json", type=Path, default=None, help="also write the verdicts as JSON")
    p.add_argument("--no-table", action="store_true", help="do not print to stdout")
    return p


def run_glamour(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog=adv.command("bagmess glamour"),
                                description="Record whether you want a piece's look (DRESSER) or not. An outfit "
                                            "name answers for every piece of that outfit.")
    p.add_argument("answer", choices=["yes", "no", "forget", "list"],
                   help="yes: send it to the dresser; no: let it go on down the list; forget: clear the answer; "
                        "list: show your answers")
    p.add_argument("item", nargs="*", help="item or outfit name, part of a name, or id")
    p.add_argument("--answers", type=Path, default=DEFAULT_ANSWERS, help=f"where answers are stored (default: {DEFAULT_ANSWERS})")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where the datamining sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    args = p.parse_args(argv)
    data = load_gear(ensure_gear_sheets(args.cache_dir))
    answers = load_answers(args.answers, editing=True)
    if args.answer == "list":
        for key in ("yes", "no"):
            names = sorted([data.gear[i].name for i in answers[key] if i in data.gear]
                           + [data.outfit_names[i] + " (outfit)" for i in answers[key] if i in data.outfit_names])
            print(f"{key}: " + (", ".join(names) if names else "none"))
        return 0
    query = " ".join(args.item)
    if not query:
        adv.log("name an item")
        return 2
    q = query.strip().lower()
    outfits = [o for o, n in data.outfit_names.items() if n.lower() == q] or \
              ([o for o, n in data.outfit_names.items() if q in n.lower()] if not match_items(data, query) else [])
    if len(outfits) == 1:
        oid = outfits[0]
        for key in ("yes", "no"):
            answers[key].discard(oid)
        if args.answer in ("yes", "no"):
            answers[args.answer].add(oid)
        save_answers(args.answers, answers)
        print(f"{data.outfit_names[oid]} (outfit, {len(data.outfits[oid])} pieces): glamour {args.answer}")
        return 0
    found = match_items(data, query)
    if len(found) != 1:
        adv.log(f"{len(found)} gear items match {query!r}" + (": " + ", ".join(g.name for g in found[:10]) if found else ""))
        return 1
    iid = found[0].id
    for key in ("yes", "no"):
        answers[key].discard(iid)
    if args.answer in ("yes", "no"):
        answers[args.answer].add(iid)
    save_answers(args.answers, answers)
    print(f"{found[0].name}: glamour {args.answer}")
    return 0


def run_keep(argv: list[str], forget: bool = False) -> int:
    """bagmess keep <item> | keep forget <item> | unkeep <item> | keep list (#9). Kept gear is stored
    by item id in cleanup's keep file, so one file holds everything the player keeps."""
    prog = adv.command("bagmess " + ("unkeep" if forget else "keep"))
    p = argparse.ArgumentParser(prog=prog,
                                description="Stop keeping a piece of gear." if forget else
                                "Keep a piece of gear (a quest or keepsake piece): it is never an action or ASK "
                                "again and is named once on the kept line. bagmess unkeep undoes it.")
    p.add_argument("item", nargs="*", help="item name, part of a name, or id" +
                   ("" if forget else "; or 'list'; or 'forget <item>'"))
    if not forget:
        p.add_argument("--list", action="store_true", help="show the gear you keep")
    p.add_argument("--keep-file", type=Path, default=adv.DEFAULT_KEEP,
                   help=f"where kept items are stored (default: {adv.DEFAULT_KEEP})")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where the datamining sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    args = p.parse_args(argv)
    data = load_gear(ensure_gear_sheets(args.cache_dir))
    ids = adv.load_keep(args.keep_file, editing=True)
    words = list(args.item)
    if words[:1] == ["forget"]:
        forget, words = True, words[1:]
    if getattr(args, "list", False) or words == ["list"]:
        names = sorted(data.gear[i].name for i in ids if i in data.gear)
        print("kept gear: " + (", ".join(names) if names else "none"))
        return 0
    query = " ".join(words)
    if not query:
        adv.log("name an item")
        return 2
    found = match_items(data, query, ids if forget else None)
    if len(found) != 1:
        adv.log(f"{len(found)} gear items match {query!r}" + (": " + ", ".join(g.name for g in found[:10]) if found else "")
                + ("" if found else f'; for materials, food and potions use: {adv.command("cleanup keep")} "ITEM NAME"'))
        return 1
    iid = found[0].id
    if forget:
        ids.discard(iid)
    else:
        ids.add(iid)
    adv.save_keep(args.keep_file, ids)
    print(f"{found[0].name}: " + ("no longer kept" if forget else "kept, bagmess will not move it"))
    return 0


def armoire_complete(state: dict) -> bool:
    """The dump holds a complete armoire read (plugin 0.9.0.0, #42). Older plugins could save a partial
    read the game reports as loaded, so a list without the flag is not trusted."""
    rec = state.get("armoire") or {}
    return rec.get("complete") is True and adv.parse_written_at(str(rec.get("seenAt", ""))) is not None


def header_lines(state: dict, levels: dict[str, int], lookahead: str, scope: str | None, now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    written = adv.parse_written_at(str(state.get("writtenAt", "")))
    age = None if written is None else int((now - written).total_seconds() // 60)
    ch = state.get("character") or {}
    first = "bagmess: " + (f"state.json written {age} min ago" if age is not None else "state.json age unknown")
    if ch.get("name"):
        first += f"; {ch['name']} @ {ch.get('world')}"
    lines = [first, f"{len(levels)} jobs; {lookahead}; {len(state.get('gearsets') or [])} gearsets; "
             f"prices: {scope or 'off'}"]
    parts = []
    for section, label, how in (("armoire", "armoire", "use the armoire at an inn"),
                                ("glamourDresser", "glamour dresser", "open the glamour dresser")):
        rec = state.get(section)
        seen = adv.parse_written_at(str((rec or {}).get("seenAt", "")))
        if rec is None or seen is None:
            parts.append(f"{label}: " + ("no complete read yet" if section == "armoire" else "not seen yet") + f" ({how} once)")
            continue
        ago = adv.format_age(seen, now)
        if section != "armoire":
            parts.append(f"{label}: {len(rec.get('items', []))} items as of {ago}")
        elif armoire_complete(state):
            # #42: seenAt is the plugin's last complete armoire read, not the time of the write.
            parts.append(f"{label}: {len(rec.get('items', []))} items, seen {ago}")
        else:
            parts.append(f"{label}: {len(rec.get('items', []))} items, seen {ago}, not confirmed complete ({how} once)")
    lines.append("; ".join(parts))
    rec = state.get("recommended") or {}
    if rec:
        times = [adv.parse_written_at(str(r.get("computedAt", ""))) for r in rec.values()]
        times = [t for t in times if t]
        ago = f", as of {adv.format_age(max(times), now)}" if times else ""
        lines.append(f"best now: the game's own Recommended Gear for {len(rec)} classes and jobs{ago}")
    else:
        lines.append("best now: our own ranking (plugin 0.5.0.0 adds the game's Recommended Gear; /invadvisor recommend)")
    if not adv.saddlebag_read_from_state(state):
        lines.append(f"WARNING: {adv.SADDLEBAG_WARNING}")
    if not state.get("jobLevels"):
        lines.append("WARNING: no job levels in the dump (plugin older than 0.2.0.0?), so nothing can be best")
    if age is not None and age > adv.STALE_MINUTES:
        lines.append(f"WARNING: dump is {age} min old")
    return lines


def recipe_needs_for(state: dict, pieces: list[Piece], cache_dir: Path, refresh: bool = False,
                     sdata: adv.StaticData | None = None) -> dict[int, str] | None:
    """Item id -> the first unfinished level-log recipe that needs it, directly or downstream, for
    every carried piece a recipe uses (#41). The same OPEN check cleanup makes, through
    advisor.analyse. None when the dump has no completion data."""
    completed = state.get("completedRecipes")
    if completed is None:
        return None
    gv = str(state.get("gameVersion") or "").strip()
    sdata = sdata or adv.load_static(adv.ensure_sheets(cache_dir, refresh=refresh, game_version=gv))
    ids = sorted({p.item_id for p in pieces if not p.stored and sdata.uses.get(p.item_id)})
    probe = [adv.Stack(item_id=i, hq=False, quantity=1, locations=[]) for i in ids]
    rows = adv.analyse(probe, sdata, {int(r) for r in completed}, None, None)
    return {r["itemId"]: r["openExamples"][0] for r in rows if r["verdict"] == "OPEN" and r["openExamples"]}


def job_levels_of(state: dict) -> dict[str, int]:
    return {str(k): adv._to_int(str(v)) for k, v in (state.get("jobLevels") or {}).items()}


def evaluate(state: dict, *, cache_dir: Path, answers: Path | None, keep_file: Path | None, refresh: bool = False,
             no_market: bool = False, world: str | None = None, window: int | None = None,
             role_lookahead: bool = False, include_locked: bool = True, sdata: adv.StaticData | None = None
             ) -> tuple[GearData, list[Verdict], list[str], str | None, dict[int, dict | None] | None, list[str]]:
    """A verdict for every gear piece in the dump, with prices: (sheets, verdicts, gearset updates,
    market scope, market entries, keep checks that could not run). sdata is the recipe sheets when the
    caller has already loaded them."""
    gv = str(state.get("gameVersion") or "").strip()
    data = load_gear(ensure_gear_sheets(cache_dir, refresh=refresh, base_ready=sdata is not None, game_version=gv))
    pieces = pieces_from_state(state, data)
    try:
        needs = recipe_needs_for(state, pieces, cache_dir, refresh, sdata)
    except Exception as e:  # step R is skipped, and the export marks disposal advice unchecked
        adv.log(f"recipe check skipped ({e})")
        needs = None
    rules = adv.report_rules(keep_file, state)
    verdicts, updates = decide(pieces, data, job_levels_of(state), state.get("gearsets") or [],
                               report_answers(answers, state), window=window,
                               role_lookahead=role_lookahead, include_locked=include_locked,
                               recommended=state.get("recommended"), recipe_needs=needs,
                               progress=None if "progress" in (state.get("errors") or []) else state.get("progress"),
                               kept=rules.ids | set(rules.amounts), armoire_read=armoire_complete(state))
    scope = None
    market = None
    marketable = None
    if not no_market:
        scope = world or (state.get("character") or {}).get("world") or adv.DEFAULT_SCOPE
        ids = {v.piece.item_id for v in verdicts if v.action in ("", DESYNTH) and not data.gear[v.piece.item_id].untradable}
        try:
            marketable = adv.get_marketable(cache_dir)
            market = adv.get_market(cache_dir, scope, [i for i in ids if i in marketable])
        except Exception as e:  # network trouble should not kill the verdicts
            adv.log(f"market lookup failed ({e}); continuing without prices")
    apply_sell(verdicts, data, market, marketable)
    errors = state.get("errors") or []
    unchecked = [label for label, failed in (
        ("crafting recipes", needs is None),
        ("job levels", "jobLevels" in errors or not state.get("jobLevels")),
        ("gear sets", "gearsets" in errors)) if failed]
    if not unchecked:   # otherwise the advice already says it is not checked
        hold_unproven(verdicts, data)
    return data, verdicts, updates, scope, market, unchecked


def run_bagmess(argv: list[str]) -> int:
    if argv and argv[0] == "glamour":
        return run_glamour(argv[1:])
    if argv and argv[0] in ("keep", "unkeep"):
        return run_keep(argv[1:], forget=argv[0] == "unkeep")
    args = build_parser().parse_args(argv)
    state_path = args.state or adv.default_state_path()
    if not state_path.exists():
        adv.log(f"state.json not found at {state_path}; pass --state")
        return 2
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
    data, verdicts, updates, scope, _, _ = evaluate(
        state, cache_dir=args.cache_dir, answers=args.answers, keep_file=args.keep_file,
        refresh=args.refresh_static, no_market=args.no_market, world=args.world, window=args.window,
        role_lookahead=args.role_lookahead, include_locked=not args.unlocked_only)
    pieces = [v.piece for v in verdicts]
    job_levels = job_levels_of(state)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    saddle_read = adv.saddlebag_read_from_state(state)
    if args.json:
        rows = [{"itemId": v.piece.item_id, "name": data.gear[v.piece.item_id].name, "hq": v.piece.hq,
                 "where": v.piece.where, "group": v.piece.group, "action": v.action, "why": v.why,
                 "side": v.side, "gearsets": v.gearsets, "seals": v.seals,
                 "trace": [{"step": s, "applies": a, "text": t} for s, a, t in v.trace]} for v in verdicts]
        adv.write_json_file(args.json, {"meta": adv.result_meta("bagmess", state.get("writtenAt"), saddle_read),
                                        "pieces": rows, "gearsetUpdates": updates})
    if args.no_table:
        return 0
    if args.explain:
        if not saddle_read:
            print(f"WARNING: {adv.SADDLEBAG_WARNING}")
        held = {p.item_id for p in pieces}
        found = match_items(data, args.explain, held)
        print(format_explain(verdicts, data, {g.id for g in found}))
        return 0
    retainers = [str(r.get("name")) for r in (state.get("retainers") or {}).values()]
    look = lookahead_text(args.window, args.role_lookahead, not args.unlocked_only)
    print(format_report(verdicts, updates, data, header_lines(state, played_jobs(job_levels), look, scope),
                        retainers, args.show_keep, not args.no_legend, look))
    return 0
