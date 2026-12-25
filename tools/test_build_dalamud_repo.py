"""Tests for Dalamud custom plugin repository manifest generation."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from tools.build_dalamud_repo import (
    build_repo_entries,
    load_manifest,
    main as build_repo_main,
    normalize_tag_version,
    verify_plugin_zip,
)


def _sample_manifest(version: str = "0.12.1.0", api_level: int = 15) -> dict[str, object]:
    """Return a realistic DalamudPackager InventoryAdvisor.json manifest."""
    return {
        "Author": "dterwilliger",
        "Name": "Inventory Advisor",
        "InternalName": "InventoryAdvisor",
        "AssemblyVersion": version,
        "Description": "Writes state.json for Inventory Advisor and shows hover verdicts.",
        "ApplicableVersion": "any",
        "RepoUrl": "https://github.com/dterwilliger/ffxiv-inventory-advisor",
        "Tags": ["inventory", "crafting", "export", "json"],
        "DalamudApiLevel": api_level,
        "LoadRequiredState": 0,
        "LoadSync": False,
        "CanUnloadAsync": False,
        "LoadPriority": 0,
        "Punchline": "Writes your inventory to JSON and shows advice on hover.",
        "AcceptsFeedback": True,
    }


def _write_packaged_plugin(
    folder: Path,
    manifest: dict[str, object],
    *,
    zip_manifest: dict[str, object] | None = None,
    omit_entry: str | None = None,
) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "InventoryAdvisor.json"
    zip_path = folder / "latest.zip"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    embedded = manifest if zip_manifest is None else zip_manifest
    with zipfile.ZipFile(zip_path, "w") as zf:
        if omit_entry != "InventoryAdvisor.dll":
            zf.writestr("InventoryAdvisor.dll", b"MZ-fake-assembly")
        if omit_entry != "InventoryAdvisor.json":
            zf.writestr("InventoryAdvisor.json", json.dumps(embedded))
        if omit_entry != "InventoryAdvisor.deps.json":
            zf.writestr("InventoryAdvisor.deps.json", "{}")
    return manifest_path, zip_path


def test_build_repo_entries_reuses_manifest_and_sets_release_urls() -> None:
    """Generated repo.json reuses DalamudPackager fields and points to the versioned release zip."""
    manifest = _sample_manifest("0.12.1.0", 15)
    entries = build_repo_entries(manifest, last_update="1798220400")

    assert len(entries) == 1
    entry = entries[0]
    assert entry["InternalName"] == "InventoryAdvisor"
    assert entry["AssemblyVersion"] == "0.12.1.0"
    assert entry["DalamudApiLevel"] == 15
    assert entry["Tags"] == ["inventory", "crafting", "export", "json"]
    assert entry["IsHide"] is False
    assert entry["IsTestingExclusive"] is False
    expected_url = "https://github.com/dterwilliger/ffxiv-inventory-advisor/releases/download/v0.12.1.0/latest.zip"
    assert entry["DownloadLinkInstall"] == expected_url
    assert entry["DownloadLinkUpdate"] == expected_url
    assert entry["LastUpdate"] == "1798220400"


def test_verify_plugin_zip_rejects_missing_entry_and_version_mismatch(tmp_path: Path) -> None:
    """Packaging validation rejects incomplete archives or zips whose embedded manifest disagrees."""
    manifest = _sample_manifest("0.12.1.0", 15)
    _, missing_dll_zip = _write_packaged_plugin(tmp_path / "missing", manifest, omit_entry="InventoryAdvisor.dll")
    with pytest.raises(ValueError, match="InventoryAdvisor.dll"):
        verify_plugin_zip(missing_dll_zip, manifest)

    stale_zip_manifest = _sample_manifest("0.12.0.0", 15)
    _, mismatch_zip = _write_packaged_plugin(tmp_path / "mismatch", manifest, zip_manifest=stale_zip_manifest)
    with pytest.raises(ValueError, match="AssemblyVersion"):
        verify_plugin_zip(mismatch_zip, manifest)


def test_cli_writes_repo_json_and_enforces_expect_tag(tmp_path: Path) -> None:
    """CLI writes repo.json with the expected URL, honors --download-url, and rejects mismatched --expect-tag."""
    pkg_dir = tmp_path / "pkg"
    manifest = _sample_manifest("0.12.1.0", 15)
    manifest_path, zip_path = _write_packaged_plugin(pkg_dir, manifest)
    out_repo = tmp_path / "repo.json"

    rc = build_repo_main(
        [
            "--manifest",
            str(manifest_path),
            "--zip",
            str(zip_path),
            "--output",
            str(out_repo),
            "--last-update",
            "1798220400",
            "--expect-tag",
            "v0.12.1.0",
        ]
    )
    assert rc == 0
    written = json.loads(out_repo.read_text(encoding="utf-8"))
    assert len(written) == 1
    assert written[0]["DownloadLinkInstall"] == (
        "https://github.com/dterwilliger/ffxiv-inventory-advisor/releases/download/v0.12.1.0/latest.zip"
    )

    local_repo = tmp_path / "local-repo.json"
    rc_local = build_repo_main(
        [
            "--manifest",
            str(manifest_path),
            "--zip",
            str(zip_path),
            "--output",
            str(local_repo),
            "--download-url",
            "http://127.0.0.1:8765/latest.zip",
            "--last-update",
            "1798220400",
        ]
    )
    assert rc_local == 0
    local_written = json.loads(local_repo.read_text(encoding="utf-8"))
    assert local_written[0]["DownloadLinkInstall"] == "http://127.0.0.1:8765/latest.zip"
    assert local_written[0]["DownloadLinkUpdate"] == "http://127.0.0.1:8765/latest.zip"

    rc_bad_tag = build_repo_main(
        [
            "--manifest",
            str(manifest_path),
            "--zip",
            str(zip_path),
            "--output",
            str(tmp_path / "unused.json"),
            "--expect-tag",
            "v0.12.0.0",
        ]
    )
    assert rc_bad_tag == 1
    assert not (tmp_path / "unused.json").exists()


def test_normalize_tag_version_rejects_invalid_tags() -> None:
    """Release tags must match v<major>.<minor>.<patch>.<build>."""
    assert normalize_tag_version("v0.12.1.0") == "0.12.1.0"
    with pytest.raises(ValueError, match="start with 'v'"):
        normalize_tag_version("0.12.1.0")
    with pytest.raises(ValueError, match="must match"):
        normalize_tag_version("v0.12")


def test_load_manifest_rejects_missing_or_invalid_fields(tmp_path: Path) -> None:
    """load_manifest rejects missing required fields and non-HTTPS RepoUrl."""
    missing_field = _sample_manifest()
    del missing_field["Punchline"]
    missing_path = tmp_path / "missing-punchline.json"
    missing_path.write_text(json.dumps(missing_field), encoding="utf-8")
    with pytest.raises(ValueError, match="Punchline"):
        load_manifest(missing_path)

    bad_url = _sample_manifest()
    bad_url["RepoUrl"] = "http://insecure.example/repo"
    bad_url_path = tmp_path / "bad-url.json"
    bad_url_path.write_text(json.dumps(bad_url), encoding="utf-8")
    with pytest.raises(ValueError, match="https://"):
        load_manifest(bad_url_path)
