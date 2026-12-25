"""Tests for tools/itemodr_parse.py against a small synthetic ITEMODR.DAT.

Run: python -m pytest tools/test_itemodr_parse.py   (or python -m unittest)
No real DAT file is used; the synthetic one is built by build_dat().
"""
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import itemodr_parse as m  # noqa: E402

HEADER = bytes.fromhex("07006800053b0000cb1d000000000000")


def enc_list(coords):
    out = bytes([m.TAG_LIST, 4]) + struct.pack("<I", len(coords))
    for container, slot in coords:
        out += bytes([m.TAG_ENTRY, 4]) + struct.pack("<HH", slot, container)
    return out


def enc_retainers(retainers):
    out = bytes([m.TAG_RETAINERS, 4]) + struct.pack("<I", len(retainers))
    for rid, coords in retainers:
        out += bytes([m.TAG_RETAINER, 8]) + struct.pack("<Q", rid) + enc_list(coords)
    return out


def build_dat(lists, retainers=(), lead=0x8C, unknown=b"\x68\x00\x00\x00"):
    body = bytes([lead])
    if unknown is not None:
        body += bytes([m.TAG_UNKNOWN, len(unknown)]) + unknown
    for coords in lists:
        body += enc_list(coords)
    if retainers:
        body += enc_retainers(retainers)
    body += bytes([m.TAG_END]) + b"\x73" * 3  # the real file pads with XOR'd zeros
    return HEADER + bytes(b ^ m.XOR_KEY for b in body)


def grid(containers, slots):
    """Identity order: display i shows (i // slots, i % slots)."""
    return [(c, s) for c in range(containers) for s in range(slots)]


def reversed_grid(containers, slots):
    return list(reversed(grid(containers, slots)))


RETAINER_A = 0x1111111111111111  # synthetic RetainerId (state.json key form)
RETAINER_B = 0x0102030405060708


def fifteen_lists():
    """Player, 11 armoury lists, soul crystal, saddlebag, premium saddlebag."""
    lists = [reversed_grid(4, 35)]           # Player, reversed so lookups are non-trivial
    lists += [grid(1, 50)]                   # ArmoryMain
    lists += [grid(1, 35) for _ in range(9)]  # Head .. Wrist
    lists += [grid(1, 50), grid(1, 26)]      # Ring, SoulCrystal
    lists += [grid(2, 35), reversed_grid(2, 35)]  # SaddleBag, PremiumSaddlebag
    return lists


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.raw = build_dat(
            fifteen_lists(),
            retainers=[(RETAINER_A, reversed_grid(7, 25)), (RETAINER_B, grid(7, 25))],
        )
        self.odr = m.parse_bytes(self.raw)
        self.order = m.DisplayOrder(self.odr)

    def test_header_and_lead_byte(self):
        self.assertEqual(self.odr.header, HEADER)
        self.assertEqual(self.odr.lead_byte, 0x8C)
        self.assertEqual(len(self.odr.unknown_blocks), 1)
        self.assertEqual(self.odr.unknown_blocks[0].payload, b"\x68\x00\x00\x00")

    def test_lists_named_in_order(self):
        self.assertEqual(list(self.odr.lists), list(m.OWNERS))
        self.assertEqual(len(self.odr.lists["Player"]), 140)
        self.assertEqual(len(self.odr.lists["ArmoryMain"]), 50)
        self.assertEqual(len(self.odr.lists["ArmoryRing"]), 50)
        self.assertEqual(len(self.odr.lists["ArmorySoulCrystal"]), 26)
        self.assertEqual(len(self.odr.lists["SaddleBag"]), 70)
        self.assertEqual(len(self.odr.lists["PremiumSaddlebag"]), 70)
        self.assertEqual(self.odr.unnamed_lists, [])

    def test_entry_field_order_is_slot_then_container(self):
        # Player list is reversed: display 0 shows container 3, slot 34.
        self.assertEqual(self.odr.lists["Player"][0], m.Coords(container=3, slot=34))

    def test_sixteen_lists_use_legacy_names(self):
        lists = fifteen_lists()
        lists.insert(5, grid(1, 35))  # a belt armoury between Hand and Legs
        odr = m.parse_bytes(build_dat(lists))
        self.assertEqual(list(odr.lists), list(m.OWNERS_LEGACY_16))
        self.assertEqual([(c.container, c.slot) for c in odr.lists["ArmoryWaist"]], grid(1, 35))
        self.assertEqual(len(odr.lists["PremiumSaddlebag"]), 70)

    def test_odd_list_count_keeps_unnamed(self):
        odr = m.parse_bytes(build_dat(fifteen_lists() + [grid(1, 5)]))
        self.assertEqual(len(odr.raw_lists), 16)  # 16 -> legacy names apply
        odr = m.parse_bytes(build_dat(fifteen_lists() + [grid(1, 5), grid(1, 6)]))
        self.assertEqual(len(odr.unnamed_lists), 2)
        self.assertIn("WARNING", m.summarise(odr))

    def test_retainer_ids_both_forms(self):
        ids = [r.retainer_id for r in self.odr.retainers]
        self.assertEqual(ids, [RETAINER_A, RETAINER_B])
        self.assertEqual(self.odr.retainers[1].id_hex_teamcraft, "0102030405060708")
        # Teamcraft's reversed-bytes hex string is the big-endian rendering of
        # the little-endian uint64, so the two agree on the same number.
        for r in self.odr.retainers:
            self.assertEqual(int(r.id_hex_teamcraft, 16), r.retainer_id)

    def test_player_lookup(self):
        # Reversed grid: (container 0, slot 0) is display index 139.
        pos = self.order.lookup("Inventory1", 0)
        self.assertEqual(pos.display_index, 139)
        self.assertEqual(pos.container, 0)
        self.assertEqual(len(pos.readings), 1)
        self.assertEqual((pos.readings[0].tab, pos.readings[0].slot), (4, 35))
        self.assertTrue(pos.readings[0].verified)
        # (container 3, slot 34) is display index 0 -> tab 1 slot 1
        pos = self.order.lookup(3, 34)
        self.assertEqual(pos.display_index, 0)
        self.assertEqual((pos.readings[0].tab, pos.readings[0].slot), (1, 1))
        # Numeric string containers are accepted too.
        self.assertEqual(self.order.lookup("3", 34).display_index, 0)

    def test_saddlebag_lookup_uses_absolute_ids(self):
        pos = self.order.lookup("SaddleBag2", 4)      # 4001 -> relative 1
        self.assertEqual(pos.display_index, 35 + 4)
        self.assertEqual((pos.readings[0].tab, pos.readings[0].slot), (2, 5))
        pos = self.order.lookup(4100, 0)             # PremiumSaddleBag1, reversed list
        self.assertEqual(pos.owner, "PremiumSaddlebag")
        self.assertEqual(pos.display_index, 69)

    def test_retainer_lookup_gives_flat_index_and_two_candidates(self):
        pos = self.order.lookup("RetainerPage4", 3, retainer_id=RETAINER_B)  # 10003 -> rel 3
        self.assertEqual(pos.display_index, 3 * 25 + 3)  # 78
        self.assertEqual(len(pos.readings), 2)
        a, b = pos.readings
        self.assertEqual((a.tab_size, a.tab, a.slot), (35, 3, 9))   # 78 = 2*35 + 8
        self.assertEqual((b.tab_size, b.tab, b.slot), (25, 4, 4))   # 78 = 3*25 + 3
        self.assertFalse(a.verified)
        self.assertFalse(b.verified)
        # Reversed retainer: (page 1, slot 0) is display 174.
        pos = self.order.lookup(10000, 0, retainer_id=RETAINER_A)
        self.assertEqual(pos.display_index, 174)

    def test_retainer_lookup_errors(self):
        with self.assertRaises(m.ItemOdrError):
            self.order.lookup("RetainerPage1", 0)
        with self.assertRaises(m.ItemOdrError):
            self.order.lookup("RetainerPage1", 0, retainer_id=12345)

    def test_missing_entry_is_none(self):
        self.assertIsNone(self.order.lookup("Inventory1", 200))

    def test_uncovered_container_errors(self):
        with self.assertRaises(m.ItemOdrError):
            self.order.lookup(2000, 0)  # Currency
        with self.assertRaises(m.ItemOdrError):
            m.container_id("NoSuchContainer")

    def test_owner_of(self):
        self.assertEqual(m.owner_of(0), ("Player", 0))
        self.assertEqual(m.owner_of(3), ("Player", 3))
        self.assertEqual(m.owner_of(4001), ("SaddleBag", 1))
        self.assertEqual(m.owner_of(4101), ("PremiumSaddlebag", 1))
        self.assertEqual(m.owner_of(10006), ("Retainer", 6))
        self.assertEqual(m.owner_of(3500), ("ArmoryMain", 0))

    def test_duplicates_reported(self):
        lists = fifteen_lists()
        lists[0] = [(0, 0)] * 140
        order = m.DisplayOrder(m.parse_bytes(build_dat(lists)))
        self.assertIn("Player", order.duplicates)
        self.assertEqual(order.lookup(0, 0).display_index, 0)  # first occurrence

    def test_bad_size_byte(self):
        raw = bytearray(build_dat([grid(1, 2)]))
        # body offset: lead(1) + 0x56 block(2+4) + tag(1) -> size byte at body 8
        raw[m.HEADER_LEN + 8] = 5 ^ m.XOR_KEY
        with self.assertRaises(m.ItemOdrError):
            m.parse_bytes(bytes(raw))

    def test_unexpected_tag(self):
        raw = bytearray(build_dat([grid(1, 2)]))
        raw[m.HEADER_LEN + 1] = 0x99 ^ m.XOR_KEY
        with self.assertRaises(m.ItemOdrError):
            m.parse_bytes(bytes(raw))

    def test_truncated(self):
        with self.assertRaises(m.ItemOdrError):
            m.parse_bytes(self.raw[:-40])
        with self.assertRaises(m.ItemOdrError):
            m.parse_bytes(b"\x00" * 5)

    def test_json_roundtrip_shape(self):
        j = m.to_json(self.odr)
        self.assertEqual(j["list_count"], 15)
        self.assertEqual(j["retainers"][0]["retainer_id"], RETAINER_A)
        self.assertEqual(j["lists"]["Player"][0], {"container": 3, "slot": 34})
        json.dumps(j)  # must be serialisable


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "ITEMODR.DAT")
        with open(self.path, "wb") as f:
            f.write(build_dat(fifteen_lists(), retainers=[(RETAINER_A, grid(7, 25))]))

    def tearDown(self):
        self.tmp.cleanup()

    def test_summary_and_json(self):
        out = os.path.join(self.tmp.name, "out.json")
        self.assertEqual(m.main([self.path, "--json", out]), 0)
        with open(out, encoding="utf-8") as f:
            j = json.load(f)
        self.assertEqual(len(j["lists"]), 15)
        self.assertEqual(j["retainers"][0]["retainer_id"], RETAINER_A)

    def test_lookup_cli(self):
        self.assertEqual(m.main([self.path, "--lookup", "Inventory1", "0"]), 0)
        self.assertEqual(m.main([self.path, "--lookup", "RetainerPage2", "0",
                                 "--retainer", str(RETAINER_A)]), 0)
        self.assertEqual(m.main([self.path, "--lookup", "RetainerPage2", "0",
                                 "--retainer", hex(RETAINER_A)]), 0)
        self.assertEqual(m.main([self.path, "--lookup", "Inventory1", "999"]), 1)


if __name__ == "__main__":
    unittest.main()
