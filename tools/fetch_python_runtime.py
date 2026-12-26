"""Fetch and prepare the pinned python.org Windows x64 embeddable Python runtime.

Reads version, URL, SHA-256, and ._pth additions from tools/python-runtime.json
(the single source of truth). Extracts into an untracked build folder (default:
plugin/InventoryAdvisor/obj/python-runtime) so the runtime is never committed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SPEC = REPO_ROOT / "tools" / "python-runtime.json"
DEFAULT_DEST = REPO_ROOT / "plugin" / "InventoryAdvisor" / "obj" / "python-runtime"
STAMP_FILENAME = ".runtime-stamp.json"
REQUIRED_SPEC_KEYS = ("version", "url", "sha256", "pth_file", "pth_extra_lines")


def load_spec(path: Path = DEFAULT_SPEC) -> dict[str, Any]:
    """Load and validate the pinned Python runtime specification."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"Runtime spec must be a JSON object: {path}")
    for key in REQUIRED_SPEC_KEYS:
        if key not in data:
            raise ValueError(f"Runtime spec missing required key {key!r}: {path}")
    if not isinstance(data["version"], str) or not data["version"].strip():
        raise ValueError(f"Runtime spec version must be a non-empty string: {path}")
    if not isinstance(data["url"], str) or not data["url"].startswith("https://"):
        raise ValueError(f"Runtime spec url must start with https://: {path}")
    sha = str(data["sha256"]).strip().lower()
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError(f"Runtime spec sha256 must be 64 hex characters: {path}")
    if not isinstance(data["pth_file"], str) or not data["pth_file"].endswith("._pth"):
        raise ValueError(f"Runtime spec pth_file must end with ._pth: {path}")
    extra = data["pth_extra_lines"]
    if not isinstance(extra, list) or not all(isinstance(x, str) and x.strip() for x in extra):
        raise ValueError(f"Runtime spec pth_extra_lines must be a list of non-empty strings: {path}")
    return {
        "version": data["version"].strip(),
        "url": data["url"].strip(),
        "sha256": sha,
        "pth_file": data["pth_file"].strip(),
        "pth_extra_lines": [x.strip() for x in extra],
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def patch_pth_file(pth_path: Path, extra_lines: list[str]) -> None:
    """Ensure extra_lines appear in the embeddable runtime's ._pth file."""
    if not pth_path.is_file():
        raise FileNotFoundError(f"Expected ._pth file not found: {pth_path}")
    raw = pth_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    existing = {line.strip() for line in lines}
    to_add = [line for line in extra_lines if line not in existing]
    if not to_add:
        return
    insert_at = len(lines)
    for idx, line in enumerate(lines):
        if line.lstrip().startswith("#"):
            insert_at = idx
            break
    while insert_at > 0 and not lines[insert_at - 1].strip():
        insert_at -= 1
    new_lines = lines[:insert_at] + to_add + lines[insert_at:]
    pth_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8", newline="\n")


def is_runtime_ready(dest: Path, spec: dict[str, Any]) -> bool:
    """True when dest already holds the exact pinned runtime with patched ._pth and LICENSE.txt."""
    stamp_path = dest / STAMP_FILENAME
    if not stamp_path.is_file():
        return False
    try:
        stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if (
        stamp.get("version") != spec["version"]
        or str(stamp.get("sha256", "")).lower() != spec["sha256"]
        or stamp.get("pth_extra_lines") != spec["pth_extra_lines"]
    ):
        return False
    pth_path = dest / spec["pth_file"]
    if not (dest / "python.exe").is_file() or not (dest / "LICENSE.txt").is_file() or not pth_path.is_file():
        return False
    existing_lines = {line.strip() for line in pth_path.read_text(encoding="utf-8").splitlines()}
    return all(line in existing_lines for line in spec["pth_extra_lines"])


def download_file(url: str, dest_file: Path, timeout: int = 120) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "ffxiv-inventory-advisor-build"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest_file, "wb") as out:
        shutil.copyfileobj(resp, out)


def prepare_runtime(
    spec: dict[str, Any],
    dest: Path,
    *,
    archive_path: Path | None = None,
) -> Path:
    """Fetch (or reuse archive_path), verify SHA-256, extract, and patch ._pth into dest."""
    dest = dest.resolve()
    if is_runtime_ready(dest, spec):
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_root = Path(tempfile.mkdtemp(prefix=".python-runtime-", dir=str(dest.parent)))
    try:
        if archive_path is not None:
            zip_file = archive_path.resolve()
            if not zip_file.is_file():
                raise FileNotFoundError(f"Runtime archive not found: {zip_file}")
        else:
            zip_file = tmp_root / "python-embed.zip"
            download_file(spec["url"], zip_file)

        actual_sha = sha256_file(zip_file)
        if actual_sha != spec["sha256"]:
            raise ValueError(
                f"SHA-256 mismatch for Python {spec['version']} runtime: "
                f"expected {spec['sha256']}, got {actual_sha}"
            )

        stage_dir = tmp_root / "stage"
        stage_dir.mkdir()
        with zipfile.ZipFile(zip_file, "r") as zf:
            zf.extractall(stage_dir)

        for required in ("python.exe", "LICENSE.txt", spec["pth_file"]):
            if not (stage_dir / required).is_file():
                raise FileNotFoundError(f"Runtime archive missing required file {required!r}")

        patch_pth_file(stage_dir / spec["pth_file"], spec["pth_extra_lines"])

        stamp = {
            "version": spec["version"],
            "sha256": spec["sha256"],
            "pth_file": spec["pth_file"],
            "pth_extra_lines": spec["pth_extra_lines"],
        }
        (stage_dir / STAMP_FILENAME).write_text(
            json.dumps(stamp, indent=2) + "\n", encoding="utf-8", newline="\n"
        )

        if dest.exists():
            shutil.rmtree(dest)
        os.replace(stage_dir, dest)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and prepare the pinned embeddable Python runtime.")
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC, help="Path to python-runtime.json")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination directory for extracted runtime")
    parser.add_argument("--archive", type=Path, default=None, help="Use a local zip archive instead of downloading")
    args = parser.parse_args(argv)

    spec = load_spec(args.spec)
    was_ready = is_runtime_ready(args.dest.resolve(), spec)
    out = prepare_runtime(spec, args.dest, archive_path=args.archive)
    status = "up to date" if was_ready else "prepared"
    print(f"Python {spec['version']} embeddable runtime {status} at {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
