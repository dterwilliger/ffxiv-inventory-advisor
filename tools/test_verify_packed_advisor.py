"""Offline tests for tools/verify_packed_advisor.py (TOF-31 pack-advisor)."""

from __future__ import annotations

from advisor import conftest  # noqa: F401  (keep first, see advisor/conftest.py)

import json
import os
import zipfile
from pathlib import Path

import pytest

from advisor import advisor as adv
from tools.verify_packed_advisor import (
    REQUIRED_ADVISOR_FILES,
    build_isolated_env,
    build_synthetic_fixture,
    normalize_report_json,
    report_specs,
    verify_zip_contents,
)


def _write_valid_zip(zip_path: Path, *, omit: set[str] | None = None, extra: dict[str, bytes] | None = None) -> None:
    omit = omit or set()
    entries: dict[str, bytes] = {
        "InventoryAdvisor.dll": b"dll",
        "InventoryAdvisor.deps.json": b"{}",
        "InventoryAdvisor.json": json.dumps({"InternalName": "InventoryAdvisor", "AssemblyVersion": "0.13.0.0"}).encode("utf-8"),
        "python/python.exe": b"exe",
        "python/LICENSE.txt": b"PSF",
        "python/python313._pth": b"python313.zip\n.\n..\\advisor\n..\n",
        **{name: b"# ok\n" for name in REQUIRED_ADVISOR_FILES},
    }
    for name in omit:
        entries.pop(name, None)
    if extra:
        entries.update(extra)
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)


def test_verify_zip_contents_accepts_complete_zip_and_rejects_gaps_or_leaks(tmp_path: Path):
    """TOF-31: release zip must carry advisor, tools, runtime, and LICENSE.txt, and no tests or build stamps."""
    ok_zip = tmp_path / "ok.zip"
    _write_valid_zip(ok_zip)
    manifest = verify_zip_contents(ok_zip, "python313._pth")
    assert manifest["AssemblyVersion"] == "0.13.0.0"

    no_license = tmp_path / "no-license.zip"
    _write_valid_zip(no_license, omit={"python/LICENSE.txt"})
    with pytest.raises(ValueError, match="python/LICENSE.txt"):
        verify_zip_contents(no_license, "python313._pth")

    leaked_test = tmp_path / "leaked-test.zip"
    _write_valid_zip(leaked_test, extra={"advisor/test_advisor.py": b"# test"})
    with pytest.raises(ValueError, match="forbidden entries"):
        verify_zip_contents(leaked_test, "python313._pth")

    leaked_stamp = tmp_path / "leaked-stamp.zip"
    _write_valid_zip(leaked_stamp, extra={"python/.runtime-stamp.json": b"{}"})
    with pytest.raises(ValueError, match="forbidden entries"):
        verify_zip_contents(leaked_stamp, "python313._pth")


def test_normalize_report_json_strips_only_run_times():
    """TOF-31: parity check ignores run-time timestamps but catches any real payload difference."""
    a = {"version": 1, "advisorVersion": "0.13.0.0", "writtenAt": "2026-12-25T10:00:00Z", "verdicts": {"5106:nq": {"action": "LIST"}}}
    b = {"version": 1, "advisorVersion": "0.13.0.0", "writtenAt": "2026-12-25T10:00:05Z", "verdicts": {"5106:nq": {"action": "LIST"}}}
    c = {"version": 1, "advisorVersion": "0.13.0.0", "writtenAt": "2026-12-25T10:00:05Z", "verdicts": {"5106:nq": {"action": "KEEP"}}}
    assert normalize_report_json("verdicts", a) == normalize_report_json("verdicts", b)
    assert normalize_report_json("verdicts", a) != normalize_report_json("verdicts", c)

    m1 = {"meta": {"mode": "cleanup", "generatedAt": "2026-12-25T10:00:00+0000", "header": "cleanup: state.json written 5 min ago (x)"}}
    m2 = {"meta": {"mode": "cleanup", "generatedAt": "2026-12-25T10:01:00+0000", "header": "cleanup: state.json written 6 min ago (x)"}}
    assert normalize_report_json("cleanup", m1) == normalize_report_json("cleanup", m2)


def test_every_report_runs_on_the_fixtures_own_sheets(tmp_path: Path, monkeypatch, capsys):
    """The parity check must not depend on the network: a sheet the fixture lacks would be downloaded."""
    asked: list[str] = []

    def no_download(url: str, timeout: int = 60):
        asked.append(url)
        raise OSError(f"offline: {url}")

    monkeypatch.setattr(adv, "http_get", no_download)
    state_path, cache_dir, itemodr_path = build_synthetic_fixture(tmp_path)
    for mode, report_args, json_path in report_specs(state_path, cache_dir, itemodr_path, tmp_path):
        assert adv.run(report_args) == 0, mode
        assert json_path.is_file(), mode
    assert asked == []


def test_build_isolated_env_strips_python_from_path(tmp_path: Path, monkeypatch):
    """TOF-31: packed parity runs without any system Python on PATH."""
    py_dir = tmp_path / "sys_py"
    other_dir = tmp_path / "other_bin"
    py_dir.mkdir()
    other_dir.mkdir()
    (py_dir / ("python.exe" if os.name == "nt" else "python3")).write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", os.pathsep.join([str(py_dir), str(other_dir)]))

    env = build_isolated_env(tmp_path / "home", strip_system_python=True)
    path_entries = env["PATH"].split(os.pathsep)
    assert str(py_dir) not in path_entries
    assert str(other_dir) in path_entries
