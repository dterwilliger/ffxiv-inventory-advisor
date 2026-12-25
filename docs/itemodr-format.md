# ITEMODR.DAT byte layout

Refs #21. Verified 2026-09-19 against Teamcraft's parser
(`apps/electron/src/dat/dat-files-watcher.ts`, method `parseItemOrder`, staging
branch) and against `FFXIV_CHR<id>/ITEMODR.DAT` written by the
7.3x client (15,141 bytes). Parser: `tools/itemodr_parse.py`.

The file is the per-character item display order: for the player's bags, each
armoury slot, the two saddlebags and each retainer it lists, in on-screen
order, which memory slot is shown at each display position. It is rewritten by
the client on sort and on manual moves and can be read with the game closed.

## Encoding

| Offset | Size | Content |
|---|---|---|
| 0 | 16 | Header, not XOR'd. Observed `07 00 68 00 05 3b 00 00 cb 1d 00 00 00 00 00 00`. Meaning unknown; `0x3b05` = 15109 = file length minus 32, `0x1dcb` may be a checksum. Same scheme as ITEMFDR.DAT. |
| 16 | rest | Body, every byte XOR'd with `0x73`. |

Everything below is in decoded body bytes. Multi-byte integers are little
endian. A trailing run of raw `0x00` bytes decodes to `0x73`, which is the end
tag, so the first `0x73` tag ends parsing.

## Body

| Field | Size | Content |
|---|---|---|
| lead byte | 1 | Skipped by Teamcraft. Observed `0x8C` = 140, the bag slot count. Unknown whether it is ever anything else. |
| records | | Tagged records until tag `0x73`. |

### Record tags

`0x56` unknown block: one length byte, then that many bytes. Observed once,
right after the lead byte, length 4, payload `68 00 00 00` (= 104). Meaning
unknown.

`0x6E` list: size byte (must be 4), uint32 count, then `count` entries. Each
entry is tag `0x69`, size byte (must be 4), uint16 slot, uint16 container.
Note the order: slot first, then container. Entry `i` is display position `i`
(0-based, flat across tabs) and says which memory slot is shown there.

`0x4E` retainers: size byte (must be 4), uint32 retainer count, then per
retainer: tag `0x52`, size byte (must be 8), 8 bytes of retainer id, then a
`0x6E` list for that retainer's 175 bag slots. The 8 id bytes read as a
little-endian uint64 are the `RetainerId` the plugin writes as the key of
`retainers` in `state.json` (verified: all three ids matched). Teamcraft
reverses the bytes and keeps a hex string; that is the same number written
big-endian.

`0x73` end of data.

Any other tag is an error.

### Container values are relative to the owner

The `container` field is not an InventoryType id. It is the container index
within the owner: 0..3 for the four player bags (`Inventory1..4` = 0..3), 0..1
for a saddlebag (`SaddleBag1/2` = 4000/4001, `PremiumSaddleBag1/2` =
4100/4101), 0..6 for a retainer (`RetainerPage1..7` = 10000..10006), always 0
for an armoury slot. Teamcraft subtracts the owner's base id before matching;
the parser does the same in `owner_of()`. InventoryType ids verified against
`FFXIVClientStructs/FFXIV/Client/Game/InventoryType.cs`.

### Which list is which

Lists are named by position. The real file has **15** lists:

| # | Owner | Entries observed | Containers |
|---|---|---|---|
| 1 | Player | 140 | 0..3 |
| 2 | ArmoryMain (3500) | 50 | 0 |
| 3 | ArmoryHead (3201) | 35 | 0 |
| 4 | ArmoryBody (3202) | 35 | 0 |
| 5 | ArmoryHand (3203) | 35 | 0 |
| 6 | ArmoryLegs (3205) | 35 | 0 |
| 7 | ArmoryFeet (3206) | 35 | 0 |
| 8 | ArmoryOff (3200) | 35 | 0 |
| 9 | ArmoryEar (3207) | 35 | 0 |
| 10 | ArmoryNeck (3208) | 35 | 0 |
| 11 | ArmoryWrist (3209) | 35 | 0 |
| 12 | ArmoryRing (3300) | 50 | 0 |
| 13 | ArmorySoulCrystal (3400) | 26 | 0 |
| 14 | SaddleBag (4000, 4001) | 70 | 0..1 |
| 15 | PremiumSaddlebag (4100, 4101) | 70 | 0..1 |

Teamcraft's name table has 16 entries with `ArmoryWaist` between Hand and
Legs. Belts were removed in patch 6.0 and the current client writes no list
for them, so from that point Teamcraft's names are shifted by one (its
"ArmorySoulCrystal" would be the 70-entry saddlebag list). The 15-name order
above is Teamcraft's minus Waist, and the sizes support it: list 12 has 50
entries and `state.json` holds a ring at `ArmoryRings` slot 48; lists 14 and
15 are 2 x 35, the two saddlebags. The parser applies the 16-name order only
when a file has 16 lists.

Every list in the real file is a full permutation of its owner's slots (no
repeats, no gaps), including all three retainer lists (175 entries, containers
0..6, slots 0..24).

## Unknowns

* The header fields and the `0x56` block payload.
* Whether the lead byte is always 140.
* The order of the nine 35-entry armoury lists (3 to 11) and the ear/neck
  pairing. Teamcraft's own ContainerType enum has ArmoryNeck = 3207 and
  ArmoryEar = 3208, the reverse of ClientStructs; the parser uses ClientStructs
  and marks armoury readings unverified. Bags, saddlebags and retainers are
  unaffected.
* Retainer tab size (#23). Teamcraft draws 5 tabs of 7 x 5 = 35; the memory
  layout is 7 pages of 25. The parser returns the flat display index plus both
  readings labelled `verified: false`; the caller picks once the in-game
  window has been checked.
* Whether a display position can be empty in the game's eyes: the lists are
  full permutations, so an empty on-screen slot is simply a memory slot with
  no item. The parser does not know which slots hold items; join with
  `state.json` for that.

## Converting a display index to a tab and slot

Player bags: 4 tabs of 35 (7 rows x 5 columns), `tab = index // 35 + 1`,
`slot = index % 35 + 1`; the single-window "140" view is `index + 1`.
Saddlebag: 2 pages of 35 (left, right). Armoury: one 7 x 5 grid per slot
type, ring and main-hand grids being 50. Retainers: see Unknowns.
