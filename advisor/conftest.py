"""Keeps the advisor tests away from the player's own files.

Every advisor module takes its default paths (verdicts.json in the plugin's folder, the keep, layout
and glamour files, the sheet cache) from APPDATA or the home folder, most of them while it is being
imported. So both point at a temporary folder before any advisor code loads, and a test that forgets
to pass a path writes there. Changing the environment rather than the advisor's own names also covers
older versions of the advisor, whose names differ.

No test may reach the network. The advisor survives a failed lookup, so a refused call alone would
pass unnoticed: the attempt itself fails the test.

Every advisor test file imports this module first. pytest loads it unasked, but tests are also copied
into an older checkout to see them fail there, and a copy without this file must stop at the import.
"""
from __future__ import annotations

import os
import socket
import tempfile
from pathlib import Path

import pytest

_folder = tempfile.TemporaryDirectory(prefix="advisor-tests-", ignore_cleanup_errors=True)
_home = Path(_folder.name)
os.environ["APPDATA"] = str(_home / "AppData" / "Roaming")
# Path.home() reads USERPROFILE on Windows and HOME elsewhere.
os.environ["USERPROFILE"] = os.environ["HOME"] = str(_home)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    tried: list = []

    def refuse(*args, **kwargs):
        tried.append(args)
        raise OSError("tests run offline")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    yield
    assert not tried, f"the test reached for the network: {tried}"
