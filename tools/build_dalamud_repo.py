"""Build the Dalamud custom plugin repository manifest (repo.json).

Reuses Dalamud.NET.Sdk / DalamudPackager's packaged InventoryAdvisor.json and
latest.zip so players can install, update, and uninstall Inventory Advisor
from /xlplugins with one custom repository URL.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO_ROOT / "plugin" / "InventoryAdvisor" / "bin" / "Release" / "InventoryAdvisor" / "InventoryAdvisor.json"
DEFAULT_ZIP = REPO_ROOT / "plugin" / "InventoryAdvisor" / "bin" / "Release" / "InventoryAdvisor" / "latest.zip"
DEFAULT_OUTPUT = REPO_ROOT / "repo.json"

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
REQUIRED_MANIFEST_STRINGS = (
    "Author",
    "Name",
    "InternalName",
    "AssemblyVersion",
    "Description",
    "ApplicableVersion",
    "RepoUrl",
    "Punchline",
)


def load_manifest(path: Path) -> dict[str, Any]:
    """Load and validate a packaged Dalamud plugin manifest JSON file."""
    if not path.is_file():
        raise FileNotFoundError(f"Plugin manifest not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Plugin manifest must be a JSON object: {path}")
    for key in REQUIRED_MANIFEST_STRINGS:
        val = data.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"Plugin manifest missing non-empty string field {key!r}: {path}")
    if not VERSION_RE.match(data["AssemblyVersion"]):
        raise ValueError(f"Invalid AssemblyVersion {data['AssemblyVersion']!r}; expected four-part version like 0.12.1.0")
    api_level = data.get("DalamudApiLevel")
    if isinstance(api_level, bool) or not isinstance(api_level, int) or api_level <= 0:
        raise ValueError(f"Invalid DalamudApiLevel {api_level!r}: {path}")
    if not data["RepoUrl"].startswith("https://"):
        raise ValueError(f"RepoUrl must start with https://: {data['RepoUrl']!r}")
    return data


def normalize_tag_version(tag: str) -> str:
    """Extract the four-part version from a release tag like v0.12.1.0."""
    if not tag.startswith("v"):
        raise ValueError(f"Release tag must start with 'v' (got {tag!r})")
    version = tag[1:]
    if not VERSION_RE.match(version):
        raise ValueError(f"Release tag {tag!r} must match v<major>.<minor>.<patch>.<build>")
    return version


def verify_plugin_zip(zip_path: Path, manifest: dict[str, Any]) -> None:
    """Verify latest.zip contains the built DLL, deps.json, and matching manifest."""
    if not zip_path.is_file():
        raise FileNotFoundError(f"Plugin package zip not found: {zip_path}")
    internal_name = manifest["InternalName"]
    required_entries = {
        f"{internal_name}.dll",
        f"{internal_name}.json",
        f"{internal_name}.deps.json",
    }
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        missing = sorted(required_entries - names)
        if missing:
            raise ValueError(f"{zip_path} is missing required archive entries: {', '.join(missing)}")
        embedded = json.loads(zf.read(f"{internal_name}.json").decode("utf-8-sig"))
    if not isinstance(embedded, dict):
        raise ValueError(f"Embedded {internal_name}.json inside {zip_path} is not a JSON object")
    for key in ("InternalName", "AssemblyVersion", "DalamudApiLevel", "RepoUrl"):
        if embedded.get(key) != manifest.get(key):
            raise ValueError(
                f"Zip manifest mismatch for {key}: zip has {embedded.get(key)!r}, "
                f"packaged manifest has {manifest.get(key)!r}"
            )


def default_download_url(repo_url: str, version: str, asset_name: str = "latest.zip") -> str:
    """Return the versioned GitHub Release download URL for latest.zip."""
    return f"{repo_url.rstrip('/')}/releases/download/v{version}/{asset_name}"


def build_repo_entries(
    manifest: dict[str, Any],
    *,
    download_url: str | None = None,
    last_update: str | int | None = None,
) -> list[dict[str, Any]]:
    """Build the Dalamud custom plugin repository JSON array from a packaged manifest."""
    link = download_url or default_download_url(manifest["RepoUrl"], manifest["AssemblyVersion"])
    if not link.startswith(("https://", "http://")) or not link.endswith(".zip"):
        raise ValueError(f"Download URL must be an http(s) URL ending in .zip (got {link!r})")
    timestamp = str(int(time.time())) if last_update is None else str(int(last_update))
    if int(timestamp) <= 0:
        raise ValueError(f"LastUpdate must be a positive Unix epoch timestamp (got {timestamp!r})")

    entry = dict(manifest)
    entry["IsHide"] = False
    entry["IsTestingExclusive"] = False
    entry["DownloadLinkInstall"] = link
    entry["DownloadLinkUpdate"] = link
    entry["LastUpdate"] = timestamp
    return [entry]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the Dalamud custom plugin repository manifest (repo.json)."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Packaged InventoryAdvisor.json path")
    parser.add_argument("--zip", type=Path, default=DEFAULT_ZIP, help="Packaged latest.zip path")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Destination repo.json path")
    parser.add_argument("--download-url", default=None, help="Override DownloadLinkInstall and DownloadLinkUpdate")
    parser.add_argument("--last-update", default=None, help="Explicit Unix epoch timestamp string for LastUpdate")
    parser.add_argument("--expect-tag", default=None, help="Require release tag v<AssemblyVersion> to match manifest")
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(args.manifest)
        if args.expect_tag is not None:
            expected_version = normalize_tag_version(args.expect_tag)
            if manifest["AssemblyVersion"] != expected_version:
                raise ValueError(
                    f"Tag {args.expect_tag!r} expects AssemblyVersion {expected_version!r}, "
                    f"but manifest has {manifest['AssemblyVersion']!r}"
                )
        verify_plugin_zip(args.zip, manifest)

        entries = build_repo_entries(
            manifest,
            download_url=args.download_url,
            last_update=args.last_update,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(
            f"Wrote {args.output}: {manifest['InternalName']} {manifest['AssemblyVersion']} "
            f"(API {manifest['DalamudApiLevel']}) -> {entries[0]['DownloadLinkInstall']}"
        )
        return 0
    except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
