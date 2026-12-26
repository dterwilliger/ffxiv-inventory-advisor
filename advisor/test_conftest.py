"""TOF-40: running the advisor tests never writes to the player's own files, whichever version of the
advisor they run against. Each test here runs pytest in a copy of advisor/ with a made-up player's home."""
from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see conftest.py)

import os
import shutil
import site
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent

FORGETS_ITS_PATHS = """
from advisor import conftest
from advisor import advisor as adv
from advisor.test_advisor import _state_41, cache_dir, net

def test_that_forgets_its_paths(cache_dir, net, tmp_path):
    cache = ["--cache-dir", str(cache_dir)]
    assert adv.run(["cleanup", "keep", "spoiled tonic", *cache]) == 0
    assert adv.run(["verdicts", "--state", str(_state_41(tmp_path)), "--no-table", *cache]) == 0
    assert adv.default_verdicts_path().exists() and adv.DEFAULT_KEEP.exists()
"""


def _checkout(tmp_path: Path) -> Path:
    shutil.copytree(HERE, tmp_path / "checkout" / "advisor", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path / "checkout"


def _player(tmp_path: Path) -> Path:
    home = tmp_path / "player"
    for name in ("AppData/Roaming/XIVLauncher/pluginConfigs/InventoryAdvisor/verdicts.json",
                 "AppData/Roaming/ffxiv-advisor/keep.json", ".config/ffxiv-advisor/keep.json"):
        (home / name).parent.mkdir(parents=True)
        (home / name).write_text("the player's own", encoding="utf-8")
    return home


def _files(home: Path) -> dict[str, bytes]:
    return {p.relative_to(home).as_posix(): p.read_bytes() for p in home.rglob("*") if p.is_file()}


def _pytest(checkout: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # A pytest installed with pip --user is found through APPDATA or HOME, which are the player's here.
    env = {**os.environ, "APPDATA": str(home / "AppData" / "Roaming"), "USERPROFILE": str(home), "HOME": str(home),
           "PYTHONUSERBASE": site.getuserbase()}
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
                          cwd=checkout, env=env, capture_output=True, text=True)


def test_a_test_that_forgets_its_paths_leaves_the_players_files_alone(tmp_path):
    checkout, home = _checkout(tmp_path), _player(tmp_path)
    (checkout / "advisor" / "test_forgets.py").write_text(FORGETS_ITS_PATHS, encoding="utf-8")
    before = _files(home)
    done = _pytest(checkout, home, "advisor/test_forgets.py")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _files(home) == before


def test_no_test_file_loads_in_a_copy_without_the_guard(tmp_path):
    """The Dec 25 overwrite: only advisor/test_*.py was copied into an older checkout."""
    checkout, home = _checkout(tmp_path), _player(tmp_path)
    (checkout / "advisor" / "conftest.py").unlink()
    # Only collected, so a file that forgot the import is reported here and still runs nothing.
    done = _pytest(checkout, home, "--collect-only", "advisor")
    stopped = {p.name for p in HERE.glob("test_*.py") if f"ERROR advisor/{p.name}" in done.stdout.replace("\\", "/")}
    assert stopped == {p.name for p in HERE.glob("test_*.py")}, done.stdout + done.stderr
