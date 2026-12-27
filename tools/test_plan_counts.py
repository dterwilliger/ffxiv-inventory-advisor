"""tools/plan_counts.py prints the advice plan's counts and no names (2026-12-26). Made-up data."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see advisor/conftest.py)

import json

from advisor import advisor as adv

from advisor import test_advisor as ta
from advisor import test_keeping as tk
from tools import plan_counts

DYE = 40008


def _add_a_dye(csv_dir):
    """A dye no recipe uses: nothing proves it can go."""
    for sheet, extra in (("Item", {"#": DYE, "Name": "Test Dye", "ItemUICategory": 55, "IsUntradable": False, "EquipSlotCategory": 0}),
                         ("ItemUICategory", {"#": 55, "Name": "Dye"})):
        path = csv_dir / f"{sheet}.csv"
        rows = adv.read_sheet(path)
        rows.append(dict(rows[0], **extra))
        tk._write(path, list(rows[0]), [list(r.values()) for r in rows])


def test_counts_name_nothing_and_change_nothing(tmp_path, capsys):
    cache = tmp_path / "cache"
    tk._sheets(cache / "csv")
    ta.write_mini_shop_sheets(cache / "csv")   # the advisor runs as its own process, so every sheet is on disk
    _add_a_dye(cache / "csv")
    state = tk._state(tmp_path, bags=[(999999, 1), (tk.COPPER_ORE, 20), (tk.SEEDS, 1), (DYE, 1)], ironkeeper=tk.KEPT_HAUL + [(tk.PIECE, 50)])
    keep = tk._keep_file(tmp_path, **tk.RECORDED)
    before = keep.read_bytes(), state.read_bytes()
    out = tmp_path / "counts.json"
    assert plan_counts.main(["--state", str(state), "--keep-file", str(keep), "--cache-dir", str(cache),
                             "--no-market", "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    counts = json.loads(out.read_text(encoding="utf-8"))
    # The plan's targets (2026-12-26): no stack called safe without proof, lines of six words or fewer.
    assert counts["safe"]["withoutProof"] == 0 and counts["safe"]["stacks"] > 0
    assert counts["words"]["lines"] > 0 and counts["words"]["average"] <= 6
    # Offered: the seeds, the ore and the 50 pieces over the amount; none of them is kept.
    assert counts["sellSuggestions"]["offered"] == 3 and counts["sellSuggestions"]["againstAKeep"] == 0
    # Every stack has an answer (2026-12-26), the seeds and the item the sheets do not know yet included.
    assert counts["hover"] == {"stacks": 12, "silent": 0}
    assert "sell suggestions against a keep: 0 of 3" in printed
    # 4 stacks in the bags and 8 on Ironkeeper, out of 140 and 175 slots.
    assert counts["freeSlotsByPlace"] == {"bags": 136, "saddlebag": 70, "retainers": [175, 167]}
    # TOF-74: what each row of the window counts. Every safe stack is in exactly one place, and
    # nothing of the empty retainer's is counted.
    assert counts["safeByPlace"]["bags"] + sum(counts["safeByPlace"]["retainers"]) == counts["safe"]["stacks"]
    assert counts["safeByPlace"]["retainers"][0] == 0
    names = [r[1] for r in tk.EXTRA] + ["Copper Ore", "Fixture Character", *tk.RETAINERS.values()]
    assert not [n for n in names if n in printed or n in out.read_text(encoding="utf-8")]
    assert (keep.read_bytes(), state.read_bytes()) == before
