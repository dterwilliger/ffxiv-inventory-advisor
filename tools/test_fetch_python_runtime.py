"""Offline tests for tools/fetch_python_runtime.py (TOF-31 pack-advisor)."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from tools.fetch_python_runtime import (
    DEFAULT_SPEC,
    is_runtime_ready,
    load_spec,
    patch_pth_file,
    prepare_runtime,
)


def _make_fake_runtime_zip(path: Path, *, include_license: bool = True) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("python.exe", b"MZ-fake-python")
        if include_license:
            zf.writestr("LICENSE.txt", "Python Software Foundation License\n")
        zf.writestr("python313._pth", "python313.zip\n.\n\n# Uncomment to run site.main() automatically\n#import site\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pinned_runtime_spec_is_valid():
    """TOF-31: version and SHA-256 are pinned in tools/python-runtime.json."""
    spec = load_spec(DEFAULT_SPEC)
    assert spec["version"].startswith("3.13.")
    assert spec["url"].startswith("https://www.python.org/")
    assert len(spec["sha256"]) == 64
    assert spec["pth_file"].endswith("._pth")
    assert "..\\advisor" in spec["pth_extra_lines"]
    assert ".." in spec["pth_extra_lines"]


def test_prepare_runtime_verifies_sha256_patches_pth_and_ships_license(tmp_path: Path):
    """TOF-31: prepare_runtime checks SHA-256, patches ._pth, ships LICENSE.txt, and is idempotent."""
    archive = tmp_path / "python-embed.zip"
    sha = _make_fake_runtime_zip(archive)
    spec = {
        "version": "3.13.17",
        "url": "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip",
        "sha256": sha,
        "pth_file": "python313._pth",
        "pth_extra_lines": ["..\\advisor", ".."],
    }
    dest = tmp_path / "runtime"
    out = prepare_runtime(spec, dest, archive_path=archive)
    assert out == dest.resolve()
    assert (dest / "python.exe").is_file()
    assert (dest / "LICENSE.txt").is_file()
    pth_lines = (dest / "python313._pth").read_text(encoding="utf-8").splitlines()
    assert "..\\advisor" in pth_lines
    assert ".." in pth_lines
    assert is_runtime_ready(dest, spec)

    # Second call reuses the prepared runtime without touching the archive.
    archive.unlink()
    assert prepare_runtime(spec, dest, archive_path=archive) == dest.resolve()


def test_prepare_runtime_rejects_sha256_mismatch_without_leaving_dest(tmp_path: Path):
    """TOF-31: a corrupted or tampered runtime archive fails loudly and leaves no output."""
    archive = tmp_path / "python-embed.zip"
    _make_fake_runtime_zip(archive)
    spec = {
        "version": "3.13.11",
        "url": "https://www.python.org/ftp/python/3.13.11/python-3.13.11-embed-amd64.zip",
        "sha256": "0" * 64,
        "pth_file": "python313._pth",
        "pth_extra_lines": ["..\\advisor", ".."],
    }
    dest = tmp_path / "runtime"
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        prepare_runtime(spec, dest, archive_path=archive)
    assert not dest.exists()


def test_patch_pth_file_is_idempotent(tmp_path: Path):
    pth = tmp_path / "python313._pth"
    pth.write_text("python313.zip\n.\n\n#import site\n", encoding="utf-8")
    patch_pth_file(pth, ["..\\advisor", ".."])
    first = pth.read_text(encoding="utf-8")
    patch_pth_file(pth, ["..\\advisor", ".."])
    assert pth.read_text(encoding="utf-8") == first
    assert first.splitlines().count("..\\advisor") == 1
    assert first.splitlines().count("..") == 1
