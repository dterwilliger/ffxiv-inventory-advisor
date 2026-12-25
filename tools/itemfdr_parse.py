"""Parse ITEMFDR.DAT (the FFXIV client's item-finder cache) into JSON.

Works with the game CLOSED. Found by inspection on 2026-09-17 against
FFXIV_CHR<id>/ITEMFDR.DAT (patch 7.3x client):

  * 16-byte header, then the body XOR'd with 0x73 (same scheme as the other
    FFXIV_CHR .DAT files).
  * The body is a sequence of blocks. Each block is N x uint32 item ids
    followed by N x uint16 quantities, then a short header for the next
    block. HQ items are stored as itemId + 1,000,000.
  * Observed blocks: three retainers (189 slots each = 14 equipped + 175
    bag, each preceded by an 8-byte retainer id), the chocobo saddlebag
    (140 slots: two 35-slot pages plus the two premium pages), and the
    glamour dresser (800 slots, quantities not meaningful).
  * NOT in the file: the main bags, armoury chest, currencies, crystals.

The 140-slot block was first taken for the main bags. Checked against the
plugin's state.json on 2026-10-01: all 126 filled slots match the saddlebag
on item, HQ and quantity, and none match the 118 items in the bags.

The block offsets below were found by scanning for runs of item-like
words. They will move if the number of retainers changes, so a real
implementation should scan rather than hard-code. Freshness is unknown:
the file is rewritten on some in-game trigger (retainer access or the
item search window), not continuously.

Usage: python itemfdr_parse.py <path to ITEMFDR.DAT> [out.json]
"""
import json
import struct
import sys

XOR_KEY = 0x73
HQ_OFFSET = 1_000_000


def is_item_id(v: int) -> bool:
    return 100 <= v <= 60_000 or HQ_OFFSET + 100 <= v <= HQ_OFFSET + 60_000


def find_runs(body: bytes, min_words: int = 6, min_real: int = 3):
    """Yield (offset, word_count) for runs of item-like uint32 words."""
    o = 0
    while o < len(body) - 4:
        n = real = 0
        p = o
        while p + 4 <= len(body):
            v = struct.unpack_from("<I", body, p)[0]
            if v != 0 and not is_item_id(v):
                break
            n += 1
            real += is_item_id(v)
            p += 4
        if n >= min_words and real >= min_real:
            yield o, n
            o = p + 2 * n  # skip the quantity array
        else:
            o += 1


def parse(path: str):
    raw = open(path, "rb").read()
    body = bytes(b ^ XOR_KEY for b in raw[16:])
    blocks = []
    for offset, n in find_runs(body):
        ids = [struct.unpack_from("<I", body, offset + 4 * i)[0] for i in range(n)]
        qoff = offset + 4 * n
        qty = [struct.unpack_from("<H", body, qoff + 2 * i)[0] for i in range(n)]
        kind = {189: "retainer", 140: "saddlebag"}.get(n, "glamour_dresser" if n >= 800 else "unknown")
        blocks.append({
            "offset": offset,
            "slots": n,
            "kind": kind,
            "items": [
                {"slot": i, "id": v % HQ_OFFSET, "hq": v >= HQ_OFFSET, "qty": qty[i]}
                for i, v in enumerate(ids) if v
            ],
        })
    return blocks


if __name__ == "__main__":
    blocks = parse(sys.argv[1])
    out = sys.argv[2] if len(sys.argv) > 2 else None
    text = json.dumps(blocks, indent=1)
    if out:
        open(out, "w").write(text)
    for b in blocks:
        print(f"{b['kind']:>17} @0x{b['offset']:05x}: {len(b['items'])}/{b['slots']} slots filled")
