"""Parse ITEMODR.DAT (the FFXIV client's per-character item display order).

Answers "for memory position (container, slot), what is the on-screen
position?" for the player's bags, the armoury chest, the saddlebag and
each retainer. Works with the game closed; read-only.

Format (verified 2026-09-19 against Teamcraft's parser,
apps/electron/src/dat/dat-files-watcher.ts method parseItemOrder, and
against FFXIV_CHR<id>/ITEMODR.DAT on a 7.3x client; the
byte layout is written up in docs/itemodr-format.md):

  * 16-byte header (not XOR'd), then the body XOR'd with 0x73, same
    scheme as tools/itemfdr_parse.py.
  * Body: one skipped byte (observed 0x8C = 140, the bag size), then
    tagged records until tag 0x73:
      0x56  unknown block: one length byte, then that many bytes, skipped
      0x6E  a flat list: size byte (must be 4), uint32 LE count, then
            count entries each "0x69, size byte 4, slot uint16 LE,
            container uint16 LE"
      0x4E  retainers: size byte 4, uint32 LE count, then per retainer
            "0x52, size byte 8, 8-byte retainer id, 0x6E list"
  * Successive 0x6E lists map in order to OWNERS below (Player first).
    Teamcraft's name order has 16 entries including ArmoryWaist, but a
    post-6.0 client (belts removed) writes 15 lists; on the real file the
    12th list has 50 entries (the ring armoury's size, state.json has a
    ring at slot 48) and the last two are 2 x 35 (the two saddlebags),
    so the 16-name order is off by one from ArmoryWaist on. This module
    names lists by OWNERS (15) when 15 lists are present and by
    OWNERS_LEGACY_16 when 16 are. The order of the nine 35-entry
    armoury lists between MainHand and Rings is taken from Teamcraft and
    is not verifiable from sizes alone.
  * Entry i of a list is display position i and names the memory slot
    shown there. The container value is RELATIVE to the owner (0..3 for
    the bags, 0..1 for a saddlebag, 0..6 for a retainer, 0 for an
    armoury slot); this module converts to and from the absolute
    InventoryType ids used by FFXIVClientStructs and by the plugin's
    state.json.

Tab layout: the player bags are 4 tabs of 35 (7 rows x 5 columns), the
saddlebag is 2 pages of 35. The retainer window's tab size is NOT
verified (#23): Teamcraft draws 5 tabs of 35, the memory layout is 7
pages of 25. For retainers this module returns the flat display index
and both candidate readings, labelled; the caller decides.

Usage:
  python tools/itemodr_parse.py <ITEMODR.DAT> [--json out.json]
      [--lookup <container> <slot> [--retainer <id>]]

  <container> is an InventoryType id (0..3, 4000, 4001, 4100, 4101,
  10000..10006) or its ClientStructs name (Inventory1, SaddleBag2,
  RetainerPage3, ...). <slot> is the 0-based memory slot. --retainer
  takes the RetainerId as decimal (state.json key) or 0x-prefixed hex.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import dataclass, field
from typing import Iterable

XOR_KEY = 0x73
HEADER_LEN = 16

TAG_UNKNOWN = 0x56
TAG_LIST = 0x6E
TAG_ENTRY = 0x69
TAG_RETAINERS = 0x4E
TAG_RETAINER = 0x52
TAG_END = 0x73

# Owners of successive 0x6E lists, in file order. Verified sizes on the real
# file (2026-09-19): 140, 50, 35 x9, 50, 26, 70, 70.
OWNERS = (
    "Player",
    "ArmoryMain",
    "ArmoryHead",
    "ArmoryBody",
    "ArmoryHand",
    "ArmoryLegs",
    "ArmoryFeet",
    "ArmoryOff",
    "ArmoryEar",
    "ArmoryNeck",
    "ArmoryWrist",
    "ArmoryRing",
    "ArmorySoulCrystal",
    "SaddleBag",
    "PremiumSaddlebag",
)
# Teamcraft's INVENTORY_NAMES, used only when a file has 16 lists (pre-6.0
# layout with a belt armoury).
OWNERS_LEGACY_16 = OWNERS[:5] + ("ArmoryWaist",) + OWNERS[5:]
_OWNER_ORDERS = {len(OWNERS): OWNERS, len(OWNERS_LEGACY_16): OWNERS_LEGACY_16}
RETAINER_OWNER = "Retainer"

# Absolute InventoryType ids (FFXIVClientStructs InventoryType.cs, verified
# 2026-09-19). For each owner: the absolute id of relative container 0 and
# how many containers the owner spans.
_OWNER_BASE = {
    "Player": (0, 4),
    "SaddleBag": (4000, 2),
    "PremiumSaddlebag": (4100, 2),
    RETAINER_OWNER: (10000, 7),
    "ArmoryMain": (3500, 1),
    "ArmoryHead": (3201, 1),
    "ArmoryBody": (3202, 1),
    "ArmoryHand": (3203, 1),
    "ArmoryWaist": (3204, 1),
    "ArmoryLegs": (3205, 1),
    "ArmoryFeet": (3206, 1),
    "ArmoryOff": (3200, 1),
    # ClientStructs: ArmoryEar = 3207, ArmoryNeck = 3208. Teamcraft's own
    # enum has these two the other way round, and the file position of the
    # two armoury lists comes from Teamcraft's name order, so the ear/neck
    # pairing is UNVERIFIED. Bags, saddlebag and retainers are unaffected.
    "ArmoryEar": (3207, 1),
    "ArmoryNeck": (3208, 1),
    "ArmoryWrist": (3209, 1),
    "ArmoryRing": (3300, 1),
    "ArmorySoulCrystal": (3400, 1),
}

INVENTORY_TYPE_NAMES = {
    "Inventory1": 0, "Inventory2": 1, "Inventory3": 2, "Inventory4": 3,
    "ArmoryOffHand": 3200, "ArmoryHead": 3201, "ArmoryBody": 3202,
    "ArmoryHands": 3203, "ArmoryWaist": 3204, "ArmoryLegs": 3205,
    "ArmoryFeets": 3206, "ArmoryEar": 3207, "ArmoryNeck": 3208,
    "ArmoryWrist": 3209, "ArmoryRings": 3300, "ArmorySoulCrystal": 3400,
    "ArmoryMainHand": 3500,
    "SaddleBag1": 4000, "SaddleBag2": 4001,
    "PremiumSaddleBag1": 4100, "PremiumSaddleBag2": 4101,
    **{f"RetainerPage{i + 1}": 10000 + i for i in range(7)},
}
_ID_TO_NAME = {v: k for k, v in INVENTORY_TYPE_NAMES.items()}

SLOTS_PER_CONTAINER = 35  # bags, saddlebag pages, armoury: 7 rows x 5 columns
RETAINER_PAGE_SLOTS = 25


class ItemOdrError(ValueError):
    """The file does not follow the layout this parser understands."""


@dataclass(frozen=True)
class Coords:
    """One list entry: the memory slot shown at this display position."""
    container: int  # relative to the owner (see module docstring)
    slot: int


@dataclass
class Retainer:
    retainer_id: int          # little-endian uint64 (matches state.json keys)
    id_hex_teamcraft: str     # bytes reversed then hex, as Teamcraft stores it
    entries: list[Coords]


@dataclass
class UnknownBlock:
    offset: int  # into the decoded body
    payload: bytes


@dataclass
class ItemOdr:
    header: bytes
    lead_byte: int
    lists: dict[str, list[Coords]] = field(default_factory=dict)
    retainers: list[Retainer] = field(default_factory=list)
    unknown_blocks: list[UnknownBlock] = field(default_factory=list)
    raw_lists: list[list[Coords]] = field(default_factory=list)  # every 0x6E list, file order
    owner_order: tuple[str, ...] = ()  # the names applied to raw_lists

    @property
    def unnamed_lists(self) -> list[list[Coords]]:
        return self.raw_lists[len(self.owner_order):]


@dataclass(frozen=True)
class TabSlot:
    """A 1-based tab and 1-based slot within that tab."""
    tab: int
    slot: int
    tab_size: int
    verified: bool
    note: str

    def as_dict(self) -> dict:
        return {"tab": self.tab, "slot": self.slot, "tab_size": self.tab_size,
                "verified": self.verified, "note": self.note}


@dataclass(frozen=True)
class DisplayPosition:
    owner: str
    retainer_id: int | None
    container: int            # absolute InventoryType id
    slot: int
    display_index: int        # 0-based, flat, across the owner's tabs
    readings: tuple[TabSlot, ...]

    def as_dict(self) -> dict:
        return {
            "owner": self.owner,
            "retainer_id": self.retainer_id,
            "container": self.container,
            "container_name": _ID_TO_NAME.get(self.container),
            "slot": self.slot,
            "display_index": self.display_index,
            "readings": [r.as_dict() for r in self.readings],
        }


# --------------------------------------------------------------------------
# Decoding
# --------------------------------------------------------------------------

class _Reader:
    def __init__(self, body: bytes):
        self.body = body
        self.pos = 0

    def u8(self) -> int:
        if self.pos >= len(self.body):
            raise ItemOdrError(f"unexpected end of file at body offset {self.pos}")
        v = self.body[self.pos]
        self.pos += 1
        return v

    def take(self, n: int) -> bytes:
        if self.pos + n > len(self.body):
            raise ItemOdrError(f"unexpected end of file at body offset {self.pos}")
        v = self.body[self.pos:self.pos + n]
        self.pos += n
        return v

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def expect_size(self, expected: int) -> None:
        s = self.u8()
        if s != expected:
            raise ItemOdrError(f"size byte {s} at body offset {self.pos - 1}, expected {expected}")

    def expect_tag(self, expected: int) -> None:
        t = self.u8()
        if t != expected:
            raise ItemOdrError(
                f"tag 0x{t:02X} at body offset {self.pos - 1}, expected 0x{expected:02X}")


def decode_body(raw: bytes) -> bytes:
    if len(raw) < HEADER_LEN:
        raise ItemOdrError("file shorter than the 16-byte header")
    return bytes(b ^ XOR_KEY for b in raw[HEADER_LEN:])


def _read_list(r: _Reader) -> list[Coords]:
    r.expect_size(4)
    count = r.u32()
    out = []
    for _ in range(count):
        r.expect_tag(TAG_ENTRY)
        r.expect_size(4)
        slot = r.u16()
        container = r.u16()
        out.append(Coords(container=container, slot=slot))
    return out


def _read_retainers(r: _Reader) -> list[Retainer]:
    r.expect_size(4)
    count = r.u32()
    out = []
    for _ in range(count):
        r.expect_tag(TAG_RETAINER)
        r.expect_size(8)
        id_bytes = r.take(8)
        r.expect_tag(TAG_LIST)
        out.append(Retainer(
            retainer_id=struct.unpack("<Q", id_bytes)[0],
            id_hex_teamcraft=id_bytes[::-1].hex(),
            entries=_read_list(r),
        ))
    return out


def parse_bytes(raw: bytes) -> ItemOdr:
    header = raw[:HEADER_LEN]
    body = decode_body(raw)
    r = _Reader(body)
    odr = ItemOdr(header=header, lead_byte=r.u8())
    while True:
        tag_offset = r.pos
        tag = r.u8()
        if tag == TAG_END:
            break
        if tag == TAG_UNKNOWN:
            n = r.u8()
            odr.unknown_blocks.append(UnknownBlock(offset=tag_offset, payload=r.take(n)))
        elif tag == TAG_LIST:
            odr.raw_lists.append(_read_list(r))
        elif tag == TAG_RETAINERS:
            odr.retainers.extend(_read_retainers(r))
        else:
            raise ItemOdrError(f"unexpected tag 0x{tag:02X} at body offset {tag_offset}")
    # Name the lists. A 15-list file is the current layout; 16 is the
    # pre-6.0 layout with a belt armoury; anything else gets the current
    # names as far as they go and the rest stays unnamed.
    odr.owner_order = _OWNER_ORDERS.get(len(odr.raw_lists), OWNERS)
    odr.lists = dict(zip(odr.owner_order, odr.raw_lists))
    return odr


def parse(path: str) -> ItemOdr:
    with open(path, "rb") as f:
        return parse_bytes(f.read())


# --------------------------------------------------------------------------
# Lookup: memory (container, slot) -> display position
# --------------------------------------------------------------------------

def container_id(value: int | str) -> int:
    """Accept an InventoryType id or ClientStructs name; return the id."""
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text in INVENTORY_TYPE_NAMES:
        return INVENTORY_TYPE_NAMES[text]
    try:
        return int(text, 0)
    except ValueError:
        raise ItemOdrError(f"unknown container {value!r}") from None


def owner_of(container: int) -> tuple[str, int]:
    """Return (owner, relative container) for an absolute InventoryType id."""
    for owner, (base, span) in _OWNER_BASE.items():
        if base <= container < base + span:
            return owner, container - base
    raise ItemOdrError(f"container {container} is not covered by ITEMODR.DAT")


def _tab_slot(display_index: int, tab_size: int, verified: bool, note: str) -> TabSlot:
    return TabSlot(tab=display_index // tab_size + 1, slot=display_index % tab_size + 1,
                   tab_size=tab_size, verified=verified, note=note)


def readings_for(owner: str, display_index: int) -> tuple[TabSlot, ...]:
    if owner == "Player":
        return (_tab_slot(display_index, SLOTS_PER_CONTAINER, True,
                          "4 tabs of 35 (7x5); the single-window view is the flat index + 1"),)
    if owner in ("SaddleBag", "PremiumSaddlebag"):
        return (_tab_slot(display_index, SLOTS_PER_CONTAINER, True,
                          "2 pages of 35 (left, right)"),)
    if owner == RETAINER_OWNER:
        return (
            _tab_slot(display_index, SLOTS_PER_CONTAINER, False,
                      "candidate A: 5 tabs of 35, Teamcraft's drawing, unconfirmed (#23)"),
            _tab_slot(display_index, RETAINER_PAGE_SLOTS, False,
                      "candidate B: 7 tabs of 25, the memory page layout, unconfirmed (#23)"),
        )
    # Armoury: one 7x5 grid per slot type; tab is always 1.
    return (_tab_slot(display_index, SLOTS_PER_CONTAINER, False,
                      "armoury: single 35-slot grid, list-to-slot pairing unverified"),)


class DisplayOrder:
    """Inverse maps built from a parsed ItemOdr."""

    def __init__(self, odr: ItemOdr):
        self.odr = odr
        self._index: dict[str, dict[Coords, int]] = {
            owner: self._invert(entries) for owner, entries in odr.lists.items()
        }
        self._retainer_index: dict[int, dict[Coords, int]] = {
            ret.retainer_id: self._invert(ret.entries) for ret in odr.retainers
        }
        self.duplicates: dict[str, list[Coords]] = {
            owner: self._dupes(entries) for owner, entries in odr.lists.items()
            if self._dupes(entries)
        }

    @staticmethod
    def _invert(entries: Iterable[Coords]) -> dict[Coords, int]:
        out: dict[Coords, int] = {}
        for i, c in enumerate(entries):
            out.setdefault(c, i)  # first occurrence wins if the file repeats one
        return out

    @staticmethod
    def _dupes(entries: list[Coords]) -> list[Coords]:
        seen: set[Coords] = set()
        return [c for c in entries if c in seen or seen.add(c)]  # type: ignore[func-returns-value]

    def retainer_ids(self) -> list[int]:
        return list(self._retainer_index)

    def lookup(self, container: int | str, slot: int,
               retainer_id: int | None = None) -> DisplayPosition | None:
        """Display position of memory (container, slot), or None if absent.

        Raises ItemOdrError for a container the file does not cover, or
        for a retainer container without a retainer_id / with an unknown
        retainer_id.
        """
        cid = container_id(container)
        owner, rel = owner_of(cid)
        if owner == RETAINER_OWNER:
            if retainer_id is None:
                raise ItemOdrError("retainer containers need a retainer_id")
            table = self._retainer_index.get(retainer_id)
            if table is None:
                raise ItemOdrError(f"retainer {retainer_id} is not in this ITEMODR.DAT")
        else:
            table = self._index.get(owner)
            if table is None:
                return None
        idx = table.get(Coords(container=rel, slot=slot))
        if idx is None:
            return None
        return DisplayPosition(owner=owner, retainer_id=retainer_id, container=cid,
                               slot=slot, display_index=idx,
                               readings=readings_for(owner, idx))


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def to_json(odr: ItemOdr) -> dict:
    return {
        "header_hex": odr.header.hex(),
        "lead_byte": odr.lead_byte,
        "unknown_blocks": [{"offset": b.offset, "payload_hex": b.payload.hex()}
                           for b in odr.unknown_blocks],
        "lists": {owner: [{"container": c.container, "slot": c.slot} for c in entries]
                  for owner, entries in odr.lists.items()},
        "list_count": len(odr.raw_lists),
        "unnamed_lists": [[{"container": c.container, "slot": c.slot} for c in entries]
                          for entries in odr.unnamed_lists],
        "retainers": [{
            "retainer_id": r.retainer_id,
            "id_hex_teamcraft": r.id_hex_teamcraft,
            "entries": [{"container": c.container, "slot": c.slot} for c in r.entries],
        } for r in odr.retainers],
    }


def summarise(odr: ItemOdr) -> str:
    lines = [f"header {odr.header.hex()}  lead byte 0x{odr.lead_byte:02X} ({odr.lead_byte})"]
    for b in odr.unknown_blocks:
        lines.append(f"unknown 0x56 block @{b.offset}: {len(b.payload)} bytes {b.payload.hex()}")
    for owner, entries in odr.lists.items():
        containers = sorted({c.container for c in entries})
        lines.append(f"{owner:>18}: {len(entries):4d} entries, containers {containers}")
    for extra in odr.unnamed_lists:
        lines.append(f"{'(unnamed list)':>18}: {len(extra):4d} entries")
    if len(odr.raw_lists) not in _OWNER_ORDERS:
        lines.append(f"WARNING: {len(odr.raw_lists)} lists, expected {sorted(_OWNER_ORDERS)}; "
                     "names after Player may be wrong")
    for r in odr.retainers:
        containers = sorted({c.container for c in r.entries})
        lines.append(f"retainer {r.retainer_id} (0x{r.retainer_id:016x}, teamcraft {r.id_hex_teamcraft}): "
                     f"{len(r.entries)} entries, containers {containers}")
    order = DisplayOrder(odr)
    for owner, dupes in order.duplicates.items():
        lines.append(f"WARNING {owner}: repeated entries {dupes[:5]}")
    return "\n".join(lines)


def _parse_retainer_arg(text: str | None) -> int | None:
    return None if text is None else int(text, 0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("path", help="ITEMODR.DAT to read")
    ap.add_argument("--json", metavar="OUT", help="write the parsed structure as JSON")
    ap.add_argument("--lookup", nargs=2, metavar=("CONTAINER", "SLOT"),
                    help="display position of memory (container, slot)")
    ap.add_argument("--retainer", metavar="ID",
                    help="RetainerId for a --lookup into RetainerPage1..7 (decimal or 0x hex)")
    args = ap.parse_args(argv)

    odr = parse(args.path)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(to_json(odr), f, indent=1)
    if args.lookup:
        order = DisplayOrder(odr)
        pos = order.lookup(container_id(args.lookup[0]), int(args.lookup[1], 0),
                           _parse_retainer_arg(args.retainer))
        if pos is None:
            print("not in the display order")
            return 1
        print(json.dumps(pos.as_dict(), indent=1))
        return 0
    print(summarise(odr))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ItemOdrError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
