"""Who sells what, and what trades for what (#12, step 1).

Read from the datamining sheets, the same way the rest of the advisor reads recipes. A shop
only counts when an NPC actually opens it: the walk starts at every NPC (ENpcBase.ENpcData)
and follows the menus the game uses to reach a shop:

  ENpcBase.ENpcData -> GilShop / SpecialShop directly
                    -> TopicSelect.Shop[]           (a "which shop?" menu)
                    -> PreHandler.Target            (a gate in front of a shop)
                    -> CustomTalk Script[].ScriptArg and SpecialLinks -> CustomTalkNestHandlers
                    -> InclusionShop -> InclusionShopCategory -> InclusionShopSeries -> SpecialShop
  FateShop (keyed by the NPC itself) -> SpecialShop[]

Teamcraft's shop extractor walks the same links (apps/data-extraction/src/extractors/
shops.extractor.ts). Gil shop prices are Item.PriceMid. SpecialShop costs are item ids only
when they are real items; small ids are currency indices (tomestones, scrips) that depend on
UseCurrencyType, and are kept as they are for now (step 4 resolves them).
"""
from __future__ import annotations

import pickle
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

try:
    from advisor import advisor as adv
except ImportError:   # run as a script: advisor/ itself is on sys.path
    import advisor as adv  # type: ignore[no-redef]

SHOP_SHEETS = ["ENpcBase", "ENpcResident", "GilShop", "GilShopItem", "SpecialShop", "TopicSelect",
               "PreHandler", "CustomTalk", "CustomTalkNestHandlers", "InclusionShop", "InclusionShopCategory",
               "InclusionShopSeries", "FateShop", "Level", "Map", "PlaceName"]

# Handler ids carry their kind in the high 16 bits.
GIL_SHOP, CUSTOM_TALK, SPECIAL_SHOP, TOPIC_SELECT, PRE_HANDLER, INCLUSION_SHOP = 0x04, 0x0B, 0x1B, 0x32, 0x36, 0x3A
LEVEL_TYPE_NPC = 8
MIN_REAL_ITEM = 100      # SpecialShop costs below this are currency indices, not item ids


HOUSING_PLACES = {"Mist", "The Lavender Beds", "The Goblet", "Shirogane", "Empyreum"}


def in_housing(place: str) -> bool:
    return place in HOUSING_PLACES or "Apartment" in place


def kind(handler: int) -> int:
    return handler >> 16


@dataclass
class Seller:
    npc: str
    place: str
    price: int
    locked: bool      # needs a quest, an achievement or a game state first


@dataclass
class Exchange:
    shop: int
    npcs: list[str]
    place: str
    costs: list[tuple[int, int]]      # (item id or currency index, count)
    rewards: list[tuple[int, int]]    # (item id, count)
    currency_type: int = 0            # SpecialShop.UseCurrencyType
    locked: bool = False


@dataclass
class ShopIndex:
    gil: dict[int, list[Seller]] = field(default_factory=dict)            # item -> who sells it for gil
    by_cost: dict[int, list[Exchange]] = field(default_factory=dict)      # item -> exchanges that take it
    by_reward: dict[int, list[Exchange]] = field(default_factory=dict)    # item -> exchanges that give it

    def rebuyable(self, item_id: int) -> list[Seller]:
        """Sellers anyone can buy from, cheapest first."""
        return sorted((s for s in self.gil.get(item_id, []) if not s.locked), key=lambda s: (s.price, s.npc))

    def typical_seller(self, item_id: int) -> tuple[Seller, int] | None:
        """The vendor to name in a note, and how many sell it at the lowest price. Only vendors with a
        known place outside the housing districts are named when there are any (anyone can reach a
        city; not everyone has a ward); among those the NPC name seen most often wins."""
        sellers = self.rebuyable(item_id)
        if not sellers:
            return None
        cheapest = [s for s in sellers if s.price == sellers[0].price]
        public = [s for s in cheapest if s.place and not in_housing(s.place)] or cheapest
        counts: dict[str, int] = defaultdict(int)
        for s in public:
            counts[s.npc] += 1
        best = min(public, key=lambda s: (-counts[s.npc], not s.place, s.npc, s.place))
        return best, len(cheapest)


def ensure_shop_sheets(cache_dir: Path, refresh: bool = False) -> Path:
    csv_dir = adv.ensure_sheets(cache_dir, refresh=refresh)
    for name in SHOP_SHEETS:
        path = csv_dir / f"{name}.csv"
        if refresh or not path.exists() or path.stat().st_size == 0:
            adv.log(f"downloading {name}.csv ...")
            path.write_text(adv.fetch_sheet_text(name), encoding="utf-8")
    return csv_dir


def _row_id(key: str) -> int:
    """'262144.3' (a subrow) and '262144' both give 262144."""
    return adv._to_int(key.split(".")[0])


def _values(row: dict[str, str], prefix: str) -> list[int]:
    return [v for k, raw in row.items() if k.startswith(prefix) and (v := adv._to_int(raw)) > 0]


def npc_shops(csv_dir: Path) -> dict[int, set[int]]:
    """Every NPC that opens a shop, with the GilShop and SpecialShop ids it reaches."""
    i = adv._to_int
    read = lambda name: adv.read_sheet(csv_dir / f"{name}.csv")   # noqa: E731
    topics = {i(r["#"]): _values(r, "Shop[") for r in read("TopicSelect")}
    handlers = {i(r["#"]): i(r.get("Target", "0")) for r in read("PreHandler")}
    nests: dict[int, list[int]] = defaultdict(list)
    for r in read("CustomTalkNestHandlers"):
        if (h := i(r.get("NestHandler", "0"))) > 0:
            nests[_row_id(r["#"])].append(h)
    talks: dict[int, list[int]] = {}
    for r in read("CustomTalk"):
        args = [i(v) for k, v in r.items() if k.endswith(".ScriptArg") and i(v) > 0]
        args += nests.get(i(r.get("SpecialLinks", "0")), [])
        talks[i(r["#"])] = args
    series: dict[int, list[int]] = defaultdict(list)
    for r in read("InclusionShopSeries"):
        if (sid := i(r.get("SpecialShop", "0"))) > 0:
            series[_row_id(r["#"])].append(sid)
    categories = {i(r["#"]): i(r.get("InclusionShopSeries", "0")) for r in read("InclusionShopCategory")}
    inclusion = {i(r["#"]): [s for c in _values(r, "Category[") for s in series.get(categories.get(c, 0), [])]
                 for r in read("InclusionShop")}
    fate = {i(r["#"]): _values(r, "SpecialShop[") for r in read("FateShop")}

    def reach(start: list[int]) -> set[int]:
        found: set[int] = set()
        seen: set[int] = set()
        todo = list(start)
        while todo:
            h = todo.pop()
            if h in seen:
                continue
            seen.add(h)
            k = kind(h)
            if k in (GIL_SHOP, SPECIAL_SHOP):
                found.add(h)
            elif k == TOPIC_SELECT:
                todo += topics.get(h, [])
            elif k == PRE_HANDLER:
                todo += [handlers.get(h, 0)]
            elif k == CUSTOM_TALK:
                todo += talks.get(h, [])
            elif k == INCLUSION_SHOP:
                todo += inclusion.get(h, [])
        return found

    out: dict[int, set[int]] = {}
    for r in read("ENpcBase"):
        npc = i(r["#"])
        shops = reach(_values(r, "ENpcData[") + fate.get(npc, []))
        if shops:
            out[npc] = shops
    return out


def npc_places(csv_dir: Path, npcs: set[int]) -> dict[int, str]:
    """Where each NPC stands: the first placed Level row's map name."""
    i = adv._to_int
    names = {i(r["#"]): r.get("Name", "") for r in adv.read_sheet(csv_dir / "PlaceName.csv")}
    maps = {i(r["#"]): names.get(i(r.get("PlaceName", "0")), "") for r in adv.read_sheet(csv_dir / "Map.csv")}
    out: dict[int, str] = {}
    for r in adv.read_sheet(csv_dir / "Level.csv"):
        npc = i(r.get("Object", "0"))
        if npc in npcs and npc not in out and i(r.get("Type", "0")) == LEVEL_TYPE_NPC:
            out[npc] = maps.get(i(r.get("Map", "0")), "")
    return out


def load_shops(csv_dir: Path, price_mid: dict[int, int]) -> ShopIndex:
    """Build the index. price_mid maps item id -> Item.PriceMid (the gil price)."""
    i = adv._to_int
    linked = npc_shops(csv_dir)
    residents = {i(r["#"]): r.get("Singular", "") for r in adv.read_sheet(csv_dir / "ENpcResident.csv")}
    places = npc_places(csv_dir, set(linked))
    by_shop: dict[int, list[int]] = defaultdict(list)
    for npc, shops in linked.items():
        if residents.get(npc):
            for s in shops:
                by_shop[s].append(npc)

    def who(shop: int) -> list[tuple[str, str]]:
        return sorted({(residents[n].title() if residents[n].islower() else residents[n], places.get(n, ""))
                       for n in by_shop.get(shop, [])})

    index = ShopIndex()
    # A shop behind a quest, or one that only opens during a seasonal event, is not "buy it back any time".
    shop_locked = {i(r["#"]): i(r.get("Quest", "0")) > 0 or i(r.get("FestivalId", "0")) > 0
                   for r in adv.read_sheet(csv_dir / "GilShop.csv")}
    gil: dict[int, dict[tuple[str, str], Seller]] = defaultdict(dict)
    for r in adv.read_sheet(csv_dir / "GilShopItem.csv"):
        shop, item = _row_id(r["#"]), i(r.get("Item", "0"))
        if item <= 0 or shop not in by_shop or price_mid.get(item, 0) <= 0:
            continue
        # StateRequired is not a lock: it holds patch numbers (100, 110, ...) on almost every row.
        locked = any(i(r.get(c, "0")) for c in ("QuestRequired[0]", "QuestRequired[1]", "AchievementRequired"))             or shop_locked.get(shop, False)
        for npc, place in who(shop):
            old = gil[item].get((npc, place))
            if old is None or (old.locked and not locked):
                gil[item][(npc, place)] = Seller(npc, place, price_mid[item], locked)
    index.gil = {item: list(sellers.values()) for item, sellers in gil.items()}

    by_cost: dict[int, list[Exchange]] = defaultdict(list)
    by_reward: dict[int, list[Exchange]] = defaultdict(list)
    for r in adv.read_sheet(csv_dir / "SpecialShop.csv"):
        shop = i(r["#"])
        if shop not in by_shop:
            continue
        people = who(shop)
        ctype = i(r.get("UseCurrencyType", "0"))
        slots = sorted({k.split("]")[0] + "]" for k in r if k.startswith("Item[")})
        for slot in slots:
            rewards = [(i(r.get(f"{slot}.Item[{n}]", "0")), i(r.get(f"{slot}.ReceiveCount[{n}]", "0")))
                       for n in range(2)]
            rewards = [(it, c) for it, c in rewards if it > 0 and c > 0]
            costs = [(i(r.get(f"{slot}.ItemCost[{n}]", "0")), i(r.get(f"{slot}.CurrencyCost[{n}]", "0")))
                     for n in range(3)]
            costs = [(it, c) for it, c in costs if it > 0 and c > 0]
            if not rewards or not costs:
                continue
            ex = Exchange(shop=shop, npcs=[p[0] for p in people], place=people[0][1] if people else "",
                          costs=costs, rewards=rewards, currency_type=ctype,
                          locked=i(r.get(f"{slot}.Quest", "0")) > 0 or i(r.get(f"{slot}.AchievementUnlock", "0")) > 0)
            for it, _ in costs:
                if it >= MIN_REAL_ITEM:
                    by_cost[it].append(ex)
            for it, _ in rewards:
                by_reward[it].append(ex)
    index.by_cost, index.by_reward = dict(by_cost), dict(by_reward)
    return index


CACHE_VERSION = 2


def _to_plain(index: ShopIndex) -> dict:
    """Builtins only, so the cache reads the same whether the advisor runs as a package or a script."""
    exchanges: list[Exchange] = []
    seen: dict[int, int] = {}
    for lists in (index.by_cost, index.by_reward):
        for exs in lists.values():
            for ex in exs:
                if id(ex) not in seen:
                    seen[id(ex)] = len(exchanges)
                    exchanges.append(ex)
    return {
        "gil": {k: [(s.npc, s.place, s.price, s.locked) for s in v] for k, v in index.gil.items()},
        "exchanges": [(e.shop, e.npcs, e.place, e.costs, e.rewards, e.currency_type, e.locked) for e in exchanges],
        "by_cost": {k: [seen[id(e)] for e in v] for k, v in index.by_cost.items()},
        "by_reward": {k: [seen[id(e)] for e in v] for k, v in index.by_reward.items()},
    }


def _from_plain(d: dict) -> ShopIndex:
    exchanges = [Exchange(shop, npcs, place, costs, rewards, ctype, locked)
                 for shop, npcs, place, costs, rewards, ctype, locked in d["exchanges"]]
    return ShopIndex(gil={k: [Seller(*s) for s in v] for k, v in d["gil"].items()},
                     by_cost={k: [exchanges[n] for n in v] for k, v in d["by_cost"].items()},
                     by_reward={k: [exchanges[n] for n in v] for k, v in d["by_reward"].items()})


def load_shops_cached(cache_dir: Path, price_mid: dict[int, int], refresh: bool = False) -> ShopIndex:
    """load_shops, kept as a pickle of plain data next to the sheets so cleanup does not reread
    ~30 MB on every run. It is rebuilt whenever any sheet it was made from changes."""
    csv_dir = ensure_shop_sheets(cache_dir, refresh=refresh)
    sources = [csv_dir / f"{n}.csv" for n in SHOP_SHEETS + ["Item"]]
    stamp = (CACHE_VERSION, tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sources))
    path = cache_dir / "shops.pickle"
    try:
        with open(path, "rb") as f:
            saved_stamp, plain = pickle.load(f)
        if saved_stamp == stamp:
            return _from_plain(plain)
    except Exception:   # missing, truncated or from an older layout: rebuild
        pass
    index = load_shops(csv_dir, price_mid)
    try:
        with open(path, "wb") as f:
            pickle.dump((stamp, _to_plain(index)), f)
    except OSError:
        pass
    return index


def _people(npcs: list[tuple[str, str]], limit: int = 3) -> str:
    shown = [f"{n} ({p})" if p else n for n, p in npcs[:limit]]
    more = len(npcs) - limit
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def describe(item_id: int, index: ShopIndex, names: dict[int, str]) -> list[str]:
    """Plain-English lines: who sells it for gil, what it trades for, and what it is traded from."""
    name = lambda i: names.get(i, f"#{i}")   # noqa: E731
    out: list[str] = []
    open_ = index.rebuyable(item_id)
    locked = [s for s in index.gil.get(item_id, []) if s.locked]
    if open_:
        price = open_[0].price
        out.append(f"sold for {price:,} gil by " + _people([(s.npc, s.place) for s in open_]))
    if locked:
        out.append(f"also sold by {len(locked)} vendor(s) behind a quest, an achievement or a seasonal event")
    if not open_ and not locked:
        out.append("no NPC sells it for gil")
    takes = index.by_cost.get(item_id, [])
    if takes:
        rewards = sorted({name(r) for ex in takes for r, _ in ex.rewards})
        npcs = sorted({(n, ex.place) for ex in takes for n in ex.npcs})
        out.append(f"trades for {len(rewards)} item(s) at " + _people(npcs, 2) + ": " + ", ".join(rewards[:6])
                   + (f" and {len(rewards) - 6} more" if len(rewards) > 6 else ""))
    gives = index.by_reward.get(item_id, [])
    if gives:
        costs = sorted({f"{c} {name(i)}" if i >= MIN_REAL_ITEM else f"{c} of currency {i}" for ex in gives
                        for i, c in ex.costs})
        out.append("obtained by exchange for " + "; ".join(costs[:4]) + (" ..." if len(costs) > 4 else ""))
    return out


def run_shops(argv: list[str]) -> int:
    import argparse
    p = argparse.ArgumentParser(prog=adv.command("shops"),
                                description="Who sells an item for gil, and what it trades for.")
    p.add_argument("items", nargs="+", help="item names (case-insensitive, exact or unique substring)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where the datamining sheets are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--refresh-static", action="store_true", help="re-download the datamining sheets")
    p.add_argument("--json", type=Path, default=None, help="also write the result as JSON")
    p.add_argument("--no-table", action="store_true", help="do not print to stdout")
    args = p.parse_args(argv)
    csv_dir = ensure_shop_sheets(args.cache_dir, refresh=args.refresh_static)
    data = adv.load_static(csv_dir)
    index = load_shops(csv_dir, {k: v.price_mid for k, v in data.items.items()})
    names = {k: v.name for k, v in data.items.items()}
    rc = 0
    found: list[dict] = []

    def say(line: str) -> None:
        if not args.no_table:
            print(line)

    for query in args.items:
        q = query.lower()
        hits = [k for k, n in names.items() if n.lower() == q] or [k for k, n in names.items() if q in n.lower()]
        if len(hits) != 1:
            say(f"{query}: {'no item' if not hits else str(len(hits)) + ' items'} match")
            found.append({"query": query, "matches": len(hits), "itemId": None, "name": None, "lines": []})
            rc = 1
            continue
        lines = describe(hits[0], index, names)
        found.append({"query": query, "matches": 1, "itemId": hits[0], "name": names[hits[0]], "lines": lines})
        say(names[hits[0]])
        for line in lines:
            say("  " + line)
    if args.json:
        adv.write_json_file(args.json, {"meta": adv.result_meta("shops"), "items": found})
    return rc
