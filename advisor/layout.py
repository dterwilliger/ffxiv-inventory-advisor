"""Storage layout: where plan may deposit each kind of item (#13).

Example storage layout (the retainer names
here are made up): bag-only items stay in the bags, Kitaret holds gear plus material overflow,
Ironkeeper holds crafting materials and Quill'keeper cooking materials. plan once sent Grade 6 Dark
Matter and a Saurian Tabard to Quill'keeper because it only looked for the retainer with the most
room. The layout now lives in one JSON file, so changing it changes plan's advice without a code change.

The file maps a kind of item to its places (`places`), and single items to a kind (`items`, names
with * as a wildcard). The kinds the advisor decides itself are listed in KINDS, in the order they
are tried. A place is Bag (never deposited), Saddlebag, or a retainer's name.
"""
from __future__ import annotations

import fnmatch
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path



def appdata_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")


def user_file(name: str) -> Path:
    """Where one of the player's own files (layout, keep, glamour answers) lives. The choice is per
    file, and an existing one under ~/.config is still read and written on Windows, so answers
    saved there are never split across two folders."""
    old = Path.home() / ".config" / "ffxiv-advisor" / name
    if os.name != "nt":
        return old
    new = appdata_dir() / "ffxiv-advisor" / name
    return old if old.exists() and not new.exists() else new


DEFAULT_LAYOUT = user_file("layout.json")
SEED_LAYOUT = Path(__file__).with_name("layout.json")

BAG = "Bag"
SADDLEBAG = "Saddlebag"
KINDS = ["gear", "materia", "consumables", "fishing tackle", "cooking materials", "crafting materials", "other"]
CONSUMABLE_CATEGORIES = {"Meal", "Medicine"}


class LayoutError(ValueError):
    pass


@dataclass
class Layout:
    places: dict[str, list[str]]
    items: list[tuple[str, str]] = field(default_factory=list)   # (name pattern, kind), file order
    source: str = ""

    def kind(self, data, item_id: int) -> str:
        """The kind an item belongs to: an `items` entry first, then the advisor's own kinds."""
        it = data.items.get(item_id)
        name = it.name if it else ""
        for pattern, kind in self.items:
            if fnmatch.fnmatchcase(name.lower(), pattern.lower()):
                return kind
        if not it:
            return "other"
        if it.equip_slot > 0:
            return "gear"
        if it.category == "Materia":
            return "materia"
        if it.category in CONSUMABLE_CATEGORIES:
            return "consumables"
        if it.category == "Fishing Tackle":
            return "fishing tackle"
        uses = data.uses.get(item_id) or []
        if uses:
            jobs = Counter(data.recipes[r].job for r in uses if r in data.recipes).most_common()
            if jobs and jobs[0][0] == "CUL" and (len(jobs) == 1 or jobs[1][1] < jobs[0][1]):
                return "cooking materials"
            return "crafting materials"
        return "other"

    def places_for(self, data, item_id: int) -> tuple[str, list[str]]:
        kind = self.kind(data, item_id)
        return kind, self.places.get(kind, self.places.get("other", []))


def parse_layout(raw: dict, source: str = "") -> Layout:
    if not isinstance(raw, dict) or not isinstance(raw.get("places"), dict):
        raise LayoutError(f"{source}: needs a \"places\" object (kind -> list of places)")
    places: dict[str, list[str]] = {}
    for kind, where in raw["places"].items():
        if isinstance(where, str):
            where = [where]
        if not isinstance(where, list) or not all(isinstance(w, str) and w.strip() for w in where):
            raise LayoutError(f"{source}: places for \"{kind}\" must be a list of names")
        places[kind.lower()] = [w.strip() for w in where]
    items = []
    for pattern, kind in (raw.get("items") or {}).items():
        if not isinstance(kind, str) or kind.lower() not in places:
            raise LayoutError(f"{source}: item \"{pattern}\" goes to kind \"{kind}\", which has no places")
        items.append((pattern, kind.lower()))
    return Layout(places=places, items=items, source=source)


def load_layout(path: Path | None = None) -> Layout:
    """The user's layout file when it exists, otherwise the seed shipped next to this file."""
    path = path or DEFAULT_LAYOUT
    if not path.exists():
        if path != DEFAULT_LAYOUT:
            raise LayoutError(f"{path}: no such layout file")
        path = SEED_LAYOUT
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LayoutError(f"{path}: {e}") from e
    layout = parse_layout(raw, str(path))
    if path == SEED_LAYOUT:
        layout.source = f"the default ({SEED_LAYOUT.name}; copy it to {DEFAULT_LAYOUT} to change it)"
    return layout
