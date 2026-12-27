"""tools/plan_counts.py prints the advice plan's counts and no names (2026-12-26). Made-up data."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see advisor/conftest.py)

import json

from advisor import test_advisor as ta
from advisor import test_keeping as tk
from tools import plan_counts


def test_counts_name_nothing_and_change_nothing(tmp_path, capsys):
    cache = tmp_path / "cache"
    tk._sheets(cache / "csv")
    ta.write_mini_shop_sheets(cache / "csv")   # the advisor runs as its own process, so every sheet is on disk
    state = tk._state(tmp_path, bags=[(999999, 1), (tk.COPPER_ORE, 20), (tk.SEEDS, 1)], ironkeeper=tk.KEPT_HAUL + [(tk.PIECE, 50)])
    keep = tk._keep_file(tmp_path, **tk.RECORDED)
    before = keep.read_bytes(), state.read_bytes()
    out = tmp_path / "counts.json"
    assert plan_counts.main(["--state", str(state), "--keep-file", str(keep), "--cache-dir", str(cache),
                             "--no-market", "--json", str(out)]) == 0
    printed = capsys.readouterr().out
    counts = json.loads(out.read_text(encoding="utf-8"))
    # Offered: the seeds, the ore and the 50 pieces over the amount; none of them is kept.
    assert counts["sellSuggestions"]["offered"] == 3 and counts["sellSuggestions"]["againstAKeep"] == 0
    # Silent: the seeds, and the item the sheets do not know yet, which the timed Keep press passes over.
    assert counts["hover"] == {"stacks": 11, "silent": 2}
    assert "sell suggestions against a keep: 0 of 3" in printed
    names = [r[1] for r in tk.EXTRA] + ["Copper Ore", "Fixture Character", *tk.RETAINERS.values()]
    assert not [n for n in names if n in printed or n in out.read_text(encoding="utf-8")]
    assert (keep.read_bytes(), state.read_bytes()) == before
