"""Market: reprice diff for active listings and best-N candidates to fill empty slots (Refs #13).

Reads state.json (retainer market listings and all unlisted storage) and queries Universalis live
listings with adaptive batching/backoff, troll-listing filtering, and strict HQ/NQ separation.
Read-only, like the rest of the advisor.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Iterable

try:  # package import (tests, python -m advisor.advisor)
    from advisor import advisor as adv
    from advisor import bagmess as bm
except ImportError:  # python advisor/advisor.py puts advisor/ itself on sys.path
    import advisor as adv  # type: ignore[no-redef]
    import bagmess as bm  # type: ignore[no-redef]

MARKET_SLOTS_PER_RETAINER = 20
MAX_LISTING_STACK = adv.LISTING_MAX
DEFAULT_EMPTY_PRICE = 50_000
EXCEPTION_MIN_SALES = 3  # region sales needed before the cross-world exception applies
TROLL_MIN_PRICE = 100_000_000
TROLL_AVG_MULTIPLIER = 10
LIVE_CACHE_TTL_SECONDS = 900  # 15 min
# Universalis takes up to 100 ids. Half of that answers in one quick request and halves well when
# a request has to be split.
LIVE_BATCH_SIZE = 50

STORAGE_CONTAINERS = {
    "Inventory1", "Inventory2", "Inventory3", "Inventory4",
    "SaddleBag1", "SaddleBag2", "PremiumSaddleBag1", "PremiumSaddleBag2",
    "RetainerPage1", "RetainerPage2", "RetainerPage3", "RetainerPage4",
    "RetainerPage5", "RetainerPage6", "RetainerPage7",
}

BUCKET_ORDER = {"seed": 0, "material": 1, "materia": 2, "other": 3, "gear": 4}


RETRY_STATUSES = (429, 500, 502, 503, 504)
DOWN_AFTER_FAILURES = 4  # failed requests in a row before Universalis counts as down
SPLIT_PAUSE_SECONDS = 0.5
MAX_RETRY_AFTER_SECONDS = 5.0


class FetchRun:
    """What one run of live lookups saw: answered boards, items left unpriced, and whether
    Universalis looked down, so the run stops splitting instead of asking hundreds of times."""

    def __init__(self) -> None:
        self.boards: dict[int, dict] = {}
        self.failed: set[int] = set()
        self.down = False
        self.requests = 0
        self.failures_in_row = 0
        self.last_error = ""

    def fail(self, ids: list[int], error: str) -> None:
        self.failed.update(ids)
        self.last_error = error


REGIONS = {"north-america": "North-America", "europe": "Europe", "japan": "Japan", "oceania": "Oceania"}


def resolve_region(cache_dir: Path, scope: str) -> str | None:
    """The Universalis region (North-America, Europe, ...) a world or data center belongs to,
    for the cross-world check. None when it can't be found (lookup failed or unknown name)."""
    if scope.lower() in REGIONS:
        return REGIONS[scope.lower()]
    path = cache_dir / "data_centers.json"
    dcs = adv._read_json_cache(path).get("dataCenters")
    try:
        if not dcs:
            status, body, _ = adv.http_get(f"{adv.UNIVERSALIS_BASE}/data-centers", timeout=30)
            if status != 200:
                return None
            dcs = json.loads(body)
            cache_dir.mkdir(parents=True, exist_ok=True)
            adv._write_json_cache(path, {"fetchedAt": time.time(), "dataCenters": dcs})
        for dc in dcs:
            if str(dc.get("name", "")).lower() == scope.lower():
                return dc.get("region")
        world_id = adv.get_world_ids(cache_dir).get(scope.lower())
    except Exception:
        return None
    for dc in dcs:
        if world_id is not None and world_id in (dc.get("worlds") or []):
            return dc.get("region")
    return None


def fetch_listings_batch(world: str, ids: list[int], run: FetchRun,
                         listings: int = 20, entries: int = 20) -> None:
    """Fetch Universalis live listings for a batch of item IDs into run.boards.

    A batch that fails with 429/5xx is split in half and retried, down to single items.
    Items whose request still fails go to run.failed: they are never treated as an
    empty board. Once DOWN_AFTER_FAILURES requests fail in a row, or a request gets no
    HTTP answer at all, run.down is set and every item not yet answered is left unpriced.
    """
    if not ids:
        return
    if run.down:
        run.fail(ids, run.last_error)
        return
    id_str = ",".join(str(x) for x in ids)
    url = f"{adv.UNIVERSALIS_BASE}/{urllib.parse.quote(world)}/{id_str}?listings={listings}&entries={entries}"
    run.requests += 1
    try:
        status, body, headers = adv.http_get(url, timeout=45)
    except Exception as e:  # timeout, DNS, refused: no answer at all
        run.down = True
        run.fail(ids, f"no answer ({e})")
        return
    if status == 200:
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            payload = None
        if isinstance(payload, dict):
            run.failures_in_row = 0
            if isinstance(payload.get("items"), dict):
                got = {int(k): v for k, v in payload["items"].items() if isinstance(v, dict)}
            elif "itemID" in payload:
                got = {int(payload["itemID"]): payload}
            else:
                got = {}
            for iid in ids:
                # Items Universalis answered without a board (unresolved) have nothing listed.
                run.boards[iid] = got.get(iid) or {"itemID": iid, "listings": [], "recentHistory": []}
            return
        status = 0  # a 200 we could not read counts as a failed request
    if status == 404 and len(ids) == 1:
        # A single unknown or unmarketable item: answered, nothing listed.
        run.failures_in_row = 0
        run.boards[ids[0]] = {"itemID": ids[0], "listings": [], "recentHistory": []}
        return

    run.failures_in_row += 1
    error = f"HTTP {status}" if status else "unreadable answer"
    if run.failures_in_row >= DOWN_AFTER_FAILURES:
        run.down = True
        run.fail(ids, error)
        return
    if len(ids) > 1 and status in RETRY_STATUSES:
        pause = SPLIT_PAUSE_SECONDS
        if status == 429:
            try:
                pause = min(float(headers.get("Retry-After", pause)), MAX_RETRY_AFTER_SECONDS)
            except (TypeError, ValueError):
                pass
        mid = len(ids) // 2
        time.sleep(pause)
        fetch_listings_batch(world, ids[:mid], run, listings=listings, entries=entries)
        time.sleep(SPLIT_PAUSE_SECONDS)
        fetch_listings_batch(world, ids[mid:], run, listings=listings, entries=entries)
        return
    run.fail(ids, error)


def get_live_listings(
    cache_dir: Path,
    world: str,
    ids: Iterable[int],
    fresh: bool = False,
    now: float | None = None,
    listings: int = 20,
) -> FetchRun:
    """Live listings from Universalis, cached for 15 minutes, with adaptive batch splitting.

    Only answered boards are cached. Items whose lookup failed are in the result's
    `failed` set and have no board, so they come out UNPRICED rather than as an empty board.
    """
    now = time.time() if now is None else now
    run = FetchRun()
    unique_ids = sorted({int(i) for i in ids if int(i) > 0})
    if not unique_ids:
        return run

    cache_path = cache_dir / f"live_market_{world.lower()}.json"
    cached = {} if fresh else adv._read_json_cache(cache_path)
    missing: list[int] = []
    for iid in unique_ids:
        rec = cached.get(str(iid))
        if isinstance(rec, dict) and now - float(rec.get("_fetchedAt", 0)) < LIVE_CACHE_TTL_SECONDS:
            run.boards[iid] = rec
        else:
            missing.append(iid)

    for i in range(0, len(missing), LIVE_BATCH_SIZE):
        chunk = missing[i : i + LIVE_BATCH_SIZE]
        if i > 0 and not run.down:
            time.sleep(0.4)
        fetch_listings_batch(world, chunk, run, listings=listings)

    answered = 0
    for iid in missing:
        if iid in run.failed or iid not in run.boards:
            run.failed.add(iid)
            continue
        run.boards[iid]["_fetchedAt"] = now
        cached[str(iid)] = run.boards[iid]
        answered += 1
    if answered:
        cache_dir.mkdir(parents=True, exist_ok=True)
        adv._write_json_cache(cache_path, cached)
    return run


def rule_boards(cache_dir: Path, scope: str, needed: set[tuple[int, bool]], own: set[str],
                region: str | None = None, fresh: bool = False
                ) -> tuple[FetchRun, dict[int, dict] | None, set[int]]:
    """The boards the pricing rule needs for (item id, HQ) pairs: (the world lookup, region boards for
    the thin ones or None when there are none, thin items whose region lookup failed)."""
    live = get_live_listings(cache_dir, scope, {i for i, _ in needed}, fresh=fresh)
    if live.failed:
        adv.log(f"Universalis {'is unavailable' if live.down else 'failed for some items'} "
                f"({live.last_error}); {len(live.failed)} items left unpriced, continuing without prices for them")

    # The rule's cross-world exception: thin boards are checked against region-wide sales.
    thin_ids = {iid for iid, hq in needed
                if iid in live.boards and len(competitor_prices(live.boards[iid], hq, own)[0]) <= 1}
    if not thin_ids:
        return live, None, set()
    region = region or resolve_region(cache_dir, scope)
    if region is None:
        adv.log(f"no region found for {scope}; {len(thin_ids)} thin-board items left unpriced, "
                "continuing without prices for them")
        return live, {}, thin_ids
    cross = get_live_listings(cache_dir, region, thin_ids, fresh=fresh, listings=0)
    if cross.failed:
        adv.log(f"cross-world check on {region} failed ({cross.last_error}); "
                f"{len(cross.failed)} thin-board items left unpriced, continuing without prices for them")
    return live, cross.boards, cross.failed


def asking_prices(cache_dir: Path, scope: str, data: adv.StaticData, keys: Iterable[tuple[int, bool]],
                  own: set[str]) -> dict[tuple[int, bool], int]:
    """The price the pricing rule asks for each (item id, HQ) the market takes. A pair with no checked
    board has no entry: the caller says there is no price rather than guess one."""
    keys = set(keys)
    if not keys:
        return {}
    marketable = adv.get_marketable(cache_dir)   # an unmarketable item would read as an empty board
    needed = {(i, hq) for i, hq in keys if i in marketable}
    live, region_boards, region_failed = rule_boards(cache_dir, scope, needed, own)
    prices: dict[tuple[int, bool], int] = {}
    for item_id, hq in needed:
        item = data.items.get(item_id)
        price, _ = compute_rule_price(
            live.boards.get(item_id), hq, own, vendor_price=item.price_low if item else 0,
            region_board=(region_boards or {}).get(item_id), region_failed=item_id in region_failed)
        if price is not None:
            prices[(item_id, hq)] = price
    return prices


def _sales(board: dict | None, hq: bool) -> list[int]:
    """Recent same-quality sale prices on a board, cheapest first."""
    return sorted(
        int(h["pricePerUnit"])
        for h in ((board or {}).get("recentHistory") or [])
        if bool(h.get("hq", False)) == hq and int(h.get("pricePerUnit", 0)) > 0
    )


def _median(prices: list[int]) -> int | None:
    return prices[(len(prices) - 1) // 2] if prices else None


def competitor_prices(board: dict, hq: bool, own_retainers: set[str]) -> tuple[list[int], int]:
    """Distinct real competitor prices (same quality, own retainers and trolls left out),
    cheapest first, and how many troll listings were skipped."""
    history = _sales(board, hq)
    avg_sale = (sum(history) / len(history)) if history else None
    own_lower = {r.lower() for r in own_retainers}
    prices: list[int] = []
    trolls = 0
    for lst in board.get("listings") or []:
        if bool(lst.get("hq", False)) != hq:
            continue
        seller = str(lst.get("retainerName") or "").lower()
        if seller and seller in own_lower:
            continue
        p = int(lst.get("pricePerUnit", 0))
        if p <= 0:
            continue
        if avg_sale is not None and p >= TROLL_MIN_PRICE and p > TROLL_AVG_MULTIPLIER * avg_sale:
            trolls += 1
            continue
        prices.append(p)
    return sorted(set(prices)), trolls


def compute_rule_price(
    board: dict | None,
    hq: bool,
    own_retainers: set[str],
    vendor_price: int = 0,
    empty_price: int = DEFAULT_EMPTY_PRICE,
    region_board: dict | None = None,
    region_failed: bool = False,
) -> tuple[int | None, str]:
    """Apply the standing market pricing rule to a Universalis item payload.

    Rule (Daniel, 2026-10-05):
    - Same quality only (HQ vs HQ, NQ vs NQ); own retainers excluded.
    - Troll listings (>= 100M and > 10x recent same-quality sale average) excluded.
    - 0 or 1 distinct real competitor prices (a thin board) -> empty_price (default 50,000),
      unless at least 3 recent sales across the region (region_board) have a median above
      that: then that median. Fewer sales stay at empty_price, so one lucky sale doesn't set
      the price. A thin board whose region lookup failed (region_failed) stays unpriced.
    - 2+ distinct real prices -> max(second_cheapest - 1, cheapest + 1).
    - If below vendor_price, bump to 2 * vendor_price.
    """
    if board is None:
        return None, "price not checked"

    distinct, trolls = competitor_prices(board, hq, own_retainers)
    if len(distinct) <= 1:
        rival = "no competitor" if not distinct else f"only competitor {distinct[0]:,}"
        world_sales = _sales(board, hq)
        sold = (f"recent sales: median {_median(world_sales):,} of {len(world_sales)}"
                if world_sales else "recent sales: none")
        region_sales = _sales(region_board, hq)
        region_median = _median(region_sales)
        if region_failed:
            return None, f"thin board; {rival}; {sold}; cross-world check failed, not priced"
        if (region_median is not None and region_median > empty_price
                and len(region_sales) >= EXCEPTION_MIN_SALES):
            target = region_median
            reason = (f"thin board, {region_median:,} by the cross-world exception "
                      f"(region median of {len(region_sales)} sale{'s' if len(region_sales) != 1 else ''}); {rival}; {sold}")
        else:
            target = empty_price
            if region_board is None:
                cross = "cross-world not checked"
            elif region_median is None:
                cross = "region sales: none"
            elif region_median > empty_price:
                seen = (f"1 sale at {region_median:,}" if len(region_sales) == 1
                        else f"{len(region_sales)} sales, median {region_median:,}")
                cross = f"region: {seen}, too few for the exception"
            else:
                cross = f"region median {region_median:,}"
            reason = f"thin board, {empty_price:,} by the rule; {rival}; {sold}; {cross}"
    else:
        cheapest, second = distinct[0], distinct[1]
        target = max(second - 1, cheapest + 1)
        reason = f"cheapest {cheapest:,}, 2nd {second:,}"

    if vendor_price > 0 and target < vendor_price:
        target = 2 * vendor_price
        reason += f"; 2x vendor floor ({vendor_price:,})"
    if trolls:
        reason += f"; skipped {trolls} troll"
    return target, reason


def price_signal(board: dict | None, hq: bool, own_retainers: set[str]) -> tuple[int | None, str]:
    """A real price for ranking: the median of recent same-quality sales, else the cheapest
    same-quality competitor listing (own retainers and troll listings left out).
    None when the board has neither, or was not checked."""
    if not board:
        return None, ""
    sales = _sales(board, hq)
    if sales:
        return _median(sales), f"median of {len(sales)} recent sale{'s' if len(sales) != 1 else ''}"
    own_lower = {r.lower() for r in own_retainers}
    # With no sales to compare against, a listing at troll level is no price signal.
    listed = [
        int(lst.get("pricePerUnit", 0))
        for lst in (board.get("listings") or [])
        if bool(lst.get("hq", False)) == hq
        and str(lst.get("retainerName") or "").lower() not in own_lower
        and 0 < int(lst.get("pricePerUnit", 0)) < TROLL_MIN_PRICE
    ]
    if listed:
        return min(listed), "cheapest listing, no recent sales"
    return None, ""


def _candidate_bucket(data: adv.StaticData, item_id: int) -> str:
    it = data.items.get(item_id)
    if not it:
        return "other"
    if adv.is_gear(data, item_id):
        return "gear"
    cat = (it.category or "").lower()
    if "materia" in cat:
        return "materia"
    if "seed" in it.name.lower() or "gardening" in cat:
        return "seed"
    if data.uses.get(item_id):
        return "material"
    return "other"


def _open_level_recipes(data: adv.StaticData, completed: set[int]) -> set[int]:
    """Item IDs that are still needed (directly or transitively) by an unfinished level-log recipe."""
    open_rids = {r.id for r in data.recipes.values() if r.level_log and r.id not in completed}
    needed: set[int] = set()
    frontier = list(open_rids)
    visited_rids = set(open_rids)
    while frontier:
        rid = frontier.pop()
        r = data.recipes.get(rid)
        if not r:
            continue
        for iid, _ in r.ingredients:
            if adv._is_crystal(data, iid):
                continue
            if iid not in needed:
                needed.add(iid)
                for prod_rid in data.craftable.get(iid, []):
                    if prod_rid not in visited_rids:
                        visited_rids.add(prod_rid)
                        frontier.append(prod_rid)
    return needed


def _piece_key(x: adv.Entry | bm.Piece) -> tuple:
    return (x.item_id, x.hq, x.container, x.owner, x.slot)


def gear_to_sell(verdicts: list[bm.Verdict], unchecked: list[str]) -> Counter:
    """The stored pieces bagmess itself would LIST. None of them when a keep check could not run."""
    return Counter() if unchecked else Counter(_piece_key(v.piece) for v in verdicts if v.action == "LIST")


def sale_candidates(inv: adv.Inventory, data: adv.StaticData, marketable: set[int] | None,
                    rules: adv.KeepRules, in_use: set[int], gear: Counter,
                    allow_split: bool = False,
                    proof: Callable[[int], str] | None = None) -> list[tuple[adv.Entry, int]]:
    """(stack, units of it that may be listed): what no other command keeps or uses."""
    open_needed = _open_level_recipes(data, inv.completed or set())
    held = adv.kept_units(rules, data, inv.entries)
    pieces = Counter(gear)
    out = []
    for e in inv.entries:
        it = data.items.get(e.item_id)
        if e.container not in STORAGE_CONTAINERS or not it or it.untradable:
            continue
        if marketable is not None and e.item_id not in marketable:
            continue
        if adv.always_kept(data, e.item_id) or adv._is_crystal(data, e.item_id):
            continue
        if adv.is_consumable(data, e.item_id) and not data.uses.get(e.item_id):
            continue
        if e.item_id in open_needed or e.item_id in in_use:
            continue
        if (proof and not adv.is_gear(data, e.item_id) and e.item_id not in rules.amounts
                and not proof(e.item_id)):
            continue
        units = e.quantity - held.get(id(e), 0)
        if units <= 0 or (not allow_split and units > MAX_LISTING_STACK):
            continue
        if adv.is_gear(data, e.item_id):
            if pieces[_piece_key(e)] <= 0:
                continue
            pieces[_piece_key(e)] -= 1
        out.append((e, units))
    return out


def analyse_market(
    inv: adv.Inventory,
    data: adv.StaticData,
    live_boards: dict[int, dict] | None,
    marketable: set[int] | None,
    rules: adv.KeepRules | None = None,
    in_use: set[int] | None = None,
    gear: Counter | None = None,
    proof: Callable[[int], str] | None = None,
    empty_price: int = DEFAULT_EMPTY_PRICE,
    allow_split: bool = False,
    slots_override: int | None = None,
    unavailable: set[int] | None = None,
    market_down: bool = False,
    region_boards: dict[int, dict] | None = None,
    region_unavailable: set[int] | None = None,
) -> dict:
    """Produce reprice diff for active RetainerMarket listings and ranked candidates for free slots.

    live_boards None means prices were not checked (--no-market). An item missing from
    live_boards (its lookup failed, listed in `unavailable`) is UNPRICED, never priced as an
    empty board. Candidates rank by a real price signal (recent sales, else the cheapest real
    listing); those with none rank after every priced one.

    region_boards holds the region-wide boards of thin-board items, for the rule's cross-world
    exception; None means it was not checked. A thin-board item in `region_unavailable` (its
    region lookup failed) is UNPRICED too.

    rules is keep.json, in_use what cleanup would have you craft or use (worked out here when not
    given), and gear what bagmess would LIST (gear_to_sell); without it no gear is a candidate.
    """
    rules = rules or adv.KeepRules()
    in_use = adv.materials_in_use(inv, data) if in_use is None else in_use
    gear = gear or Counter()
    region_unavailable = set(region_unavailable or ())

    def rule_price(item_id: int, hq: bool, vendor: int) -> tuple[dict | None, int | None, str]:
        board = live_boards.get(item_id) if live_boards is not None else None
        region_board = region_boards.get(item_id) if region_boards is not None else None
        target, reason = compute_rule_price(
            board, hq, own_retainers, vendor_price=vendor, empty_price=empty_price,
            region_board=region_board, region_failed=item_id in region_unavailable)
        return board, target, reason

    own_retainers = set(inv.retainers)

    # 1. Active listings + free slots per retainer
    listed_counts: dict[str, int] = {r: 0 for r in inv.retainers}
    reprice_rows: list[dict] = []
    for e in inv.entries:
        if e.container != "RetainerMarket":
            continue
        ret_name = e.owner or "?"
        listed_counts[ret_name] = listed_counts.get(ret_name, 0) + 1
        it = data.items.get(e.item_id)
        _, target, reason = rule_price(e.item_id, e.hq, it.price_low if it else 0)
        current = e.price
        if target is None:
            status = "UNPRICED"
        elif current is None:
            status = "CHECK"
        elif current == target:
            status = "OK"
        else:
            status = "OFF"
        reprice_rows.append({
            "retainer": ret_name,
            "slot": e.slot,
            "itemId": e.item_id,
            "item": data.item_name(e.item_id),
            "quantity": e.quantity,
            "hq": e.hq,
            "currentPrice": current,
            "targetPrice": target,
            "delta": (target - current) if (target is not None and current is not None) else None,
            "status": status,
            "reason": reason,
        })

    # The game's own count can be below the saved listings: some sold since the retainer was last opened.
    stale: dict[str, dict[str, int]] = {}
    for name, saved in listed_counts.items():
        counted = inv.retainer_meta.get(name, {}).get("marketItemCount")
        if isinstance(counted, int) and 0 <= counted < saved:
            stale[name] = {"saved": saved, "game": counted}
    free_slots = {r: max(0, MARKET_SLOTS_PER_RETAINER - (stale[r]["game"] if r in stale else c))
                  for r, c in listed_counts.items()}
    total_free = sum(free_slots.values())
    show = slots_override if slots_override is not None else total_free
    retainers_with_room = {r for r, f in free_slots.items() if f > 0}

    # 2. Unlisted candidates across storage
    candidates: list[dict] = []
    for e, units in sale_candidates(inv, data, marketable, rules, in_use, gear, allow_split, proof):
        it = data.items[e.item_id]

        bucket = _candidate_bucket(data, e.item_id)
        where = e.owner if e.owner else ("Saddlebag" if e.container.startswith(("Saddle", "Premium")) else "Bags")
        on_free = bool(e.owner and e.owner in retainers_with_room)
        board, target, reason = rule_price(e.item_id, e.hq, it.price_low)
        signal, signal_src = price_signal(board, e.hq, own_retainers)
        if signal is None and region_boards is not None:
            # A thin board with no sales here: what it sells for across the region.
            region_sales = _sales(region_boards.get(e.item_id), e.hq)
            if region_sales:
                signal = _median(region_sales)
                signal_src = f"region median of {len(region_sales)} sale{'s' if len(region_sales) != 1 else ''}"
        qty_list = min(units, MAX_LISTING_STACK)
        # What the stack can really fetch: the signal, or the list price when that is lower.
        rank_price = min(signal, target) if (signal is not None and target is not None) else signal
        stack_val = (rank_price * qty_list) if rank_price is not None else None
        if board is not None and signal is None:
            reason += "; no sales or listings, ranked last"
        elif signal is not None:
            reason += f"; sells for ~{signal:,} ({signal_src})"
        candidates.append({
            "itemId": e.item_id,
            "item": it.name,
            "quantity": units,
            "hq": e.hq,
            "where": where,
            "container": e.container,
            "bucket": bucket,
            "onFreeRetainer": on_free,
            "targetPrice": target,
            "signalPrice": signal,
            "stackValue": stack_val,
            "reason": reason,
        })

    # Seeds, materials, materia, then gear (Daniel, 2026-12-24). Within a kind: priced stacks by
    # what they can really fetch, then a stack already on a retainer with free slots.
    candidates.sort(key=lambda c: (
        BUCKET_ORDER.get(c["bucket"], 99),
        0 if c["stackValue"] is not None else 1,
        -(c["stackValue"] or 0),
        0 if c["onFreeRetainer"] else 1,
        c["item"].lower(),
    ))

    unavailable = set(unavailable or ())
    return {
        "saddlebagRead": adv.saddlebag_read(inv),
        "pricesChecked": live_boards is not None,
        "marketDown": market_down,
        "unpricedItems": sorted(unavailable),
        "freeSlots": free_slots,
        "staleListings": stale,
        "totalFreeSlots": total_free,
        "showCandidates": show,
        "reprice": reprice_rows,
        "candidates": candidates,
    }


def format_market(res: dict, inv: adv.Inventory, scope: str | None) -> str:
    lines: list[str] = []
    who = inv.character.get("name") if inv.character else None
    head = f"market: {who} @ {inv.world}" if who else f"market: {inv.source}"
    head += f"; prices: {scope or 'off'}"
    lines.append(head)

    slot_str = ", ".join(f"{r} {f} free" for r, f in res["freeSlots"].items()) or "none"
    lines.append(f"market slots ({res['totalFreeSlots']} free total): {slot_str}")
    for name, n in res.get("staleListings", {}).items():
        lines.append(f"WARNING: the game counts {n['game']} listing{'s' if n['game'] != 1 else ''} for {name} and "
                     f"{n['saved']} are saved: open {name} at a summoning bell again. Free slots follow the game's count.")
    if not res.get("saddlebagRead", adv.saddlebag_read(inv)):
        lines.append(f"WARNING: {adv.SADDLEBAG_WARNING}")

    if not res.get("pricesChecked", True):
        lines.append("Prices were not checked (--no-market): no listing was compared with the board.")
    elif res.get("unpricedItems"):
        n = len(res["unpricedItems"])
        why = "Universalis is unavailable" if res.get("marketDown") else "Universalis did not answer for them"
        lines.append(f"{n} item{'s' if n != 1 else ''} not priced: {why}. Run again later.")

    off = [r for r in res["reprice"] if r["status"] in ("OFF", "CHECK")]
    unpriced = [r for r in res["reprice"] if r["status"] == "UNPRICED"]
    ok_cnt = sum(1 for r in res["reprice"] if r["status"] == "OK")
    lines.append(f"\n== Active listings: {len(res['reprice'])} total ({ok_cnt} OK, {len(off)} to check/reprice"
                 f"{f', {len(unpriced)} not checked' if unpriced else ''}) ==")
    for r in off:
        hq = " HQ" if r["hq"] else ""
        cur = f"{r['currentPrice']:,}" if r["currentPrice"] is not None else "?"
        tgt = f"{r['targetPrice']:,}" if r["targetPrice"] is not None else "?"
        lines.append(f"  [{r['status']:5}] {r['retainer']}: {r['item']}{hq} x{r['quantity']}  {cur} -> {tgt}  ({r['reason']})")
    if unpriced and len(unpriced) < len(res["reprice"]):
        for r in unpriced:
            hq = " HQ" if r["hq"] else ""
            why = f"  ({r['reason']})" if r["reason"] != "price not checked" else ""
            lines.append(f"  [NOT CHECKED] {r['retainer']}: {r['item']}{hq} x{r['quantity']}{why}")
    elif unpriced:
        lines.append(f"  None of the {len(unpriced)} listings was checked.")
    if res["reprice"] and not off and not unpriced:
        lines.append("  All active listings match the pricing rule.")

    n_show = res.get("showCandidates", res["totalFreeSlots"])
    if n_show <= 0:
        n_show = 10
    cands = res["candidates"][:n_show]
    lines.append(f"\n== Top listing candidates (showing {len(cands)} of {len(res['candidates'])}) ==")
    if not cands:
        lines.append("  No SAFE unlisted candidates found.")
    else:
        for c in cands:
            hq = " HQ" if c["hq"] else ""
            tgt = f"{c['targetPrice']:,}" if c["targetPrice"] is not None else "n/a"
            val = f"stack ~{c['stackValue']:,}g" if c["stackValue"] is not None else "no price signal"
            here = " (no move)" if c["onFreeRetainer"] else ""
            lines.append(f"  [{c['bucket']:8}] {c['item']}{hq} x{c['quantity']} @ {c['where']}{here} -> {tgt} ({val}; {c['reason']})")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=adv.command("market"),
        description="Reprice diff for active listings and ranked candidates for empty retainer market slots.",
    )
    p.add_argument("--state", type=Path, default=None,
                   help="InventoryAdvisor state.json (default: plugin path)")
    p.add_argument("--world", default=None,
                   help="world for Universalis listings (default: character's world)")
    p.add_argument("--cache-dir", type=Path, default=adv.DEFAULT_CACHE_DIR,
                   help=f"where sheets and market responses are cached (default: {adv.DEFAULT_CACHE_DIR})")
    p.add_argument("--region", default=None,
                   help="region for the cross-world check on thin boards (default: the world's region)")
    p.add_argument("--refresh-static", action="store_true",
                   help="re-download the datamining sheets")
    p.add_argument("--no-market", action="store_true",
                   help="offline mode: skip Universalis lookups")
    p.add_argument("--fresh", action="store_true",
                   help="bypass the 15-minute live market cache")
    p.add_argument("--keep-file", type=Path, default=None,
                   help=f"items you keep (default: {adv.DEFAULT_KEEP})")
    p.add_argument("--answers", type=Path, default=None, help="glamour answers for gear (default: bagmess's)")
    p.add_argument("--slots", type=int, default=None,
                   help="how many listing candidates to show (default: the free slots)")
    p.add_argument("--allow-split", action="store_true",
                   help="include stacks larger than 99")
    p.add_argument("--empty-price", type=int, default=DEFAULT_EMPTY_PRICE,
                   help=f"price when 0-1 competitors exist (default: {DEFAULT_EMPTY_PRICE})")
    p.add_argument("--json", type=Path, default=None,
                   help="also write the full result as JSON")
    p.add_argument("--no-table", action="store_true",
                   help="do not print the report to stdout")
    return p


def run_market(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    state_path = args.state or adv.default_state_path()
    if not state_path.exists():
        adv.log(f"state.json not found at {state_path}; pass --state")
        return 2
    inv = adv.load_state(state_path)
    csv_dir = adv.ensure_sheets(args.cache_dir, refresh=args.refresh_static, game_version=inv.game_version)
    data = adv.load_static(csv_dir)
    rules = adv.report_rules(args.keep_file, inv.raw)
    in_use = adv.materials_in_use(inv, data)
    try:
        _, verdicts, _, _, _, unchecked = bm.evaluate(
            inv.raw, cache_dir=args.cache_dir, answers=args.answers, keep_file=args.keep_file,
            refresh=args.refresh_static, no_market=True, sdata=data)
        gear = gear_to_sell(verdicts, unchecked)
        if unchecked:
            adv.log(f"WARNING: no gear is offered: {', '.join(unchecked)} could not be checked")
    except Exception as e:  # without bagmess's answer no piece is safe to offer
        adv.log(f"WARNING: no gear is offered ({e})")
        gear = Counter()

    scope = args.world or inv.world or adv.DEFAULT_SCOPE
    marketable: set[int] | None = None
    live_boards: dict[int, dict] | None = None
    unavailable: set[int] = set()
    market_down = False
    region_boards: dict[int, dict] | None = None
    region_unavailable: set[int] = set()

    proof = None
    if not args.no_market:
        try:
            marketable = adv.get_marketable(args.cache_dir)
        except Exception as e:
            adv.log(f"marketable lookup failed ({e}); continuing")

        # Live boards for active listings and the storage candidates.
        proof = adv.proof_for(inv, data, args.cache_dir, marketable, refresh=args.refresh_static)
        offered = sale_candidates(inv, data, marketable, rules, in_use, gear, args.allow_split, proof)
        needed = {(e.item_id, e.hq) for e, _ in offered}
        needed |= {(e.item_id, e.hq) for e in inv.entries if e.container == "RetainerMarket"}
        live, region_boards, region_unavailable = rule_boards(
            args.cache_dir, scope, needed, set(inv.retainers), region=args.region, fresh=args.fresh)
        live_boards, market_down = live.boards, live.down
        unavailable = live.failed | region_unavailable

    proof = proof or adv.proof_for(inv, data, args.cache_dir, marketable, refresh=args.refresh_static)
    res = analyse_market(
        inv, data, live_boards, marketable,
        rules=rules,
        in_use=in_use,
        gear=gear,
        empty_price=args.empty_price,
        allow_split=args.allow_split,
        proof=proof,
        slots_override=args.slots,
        unavailable=unavailable,
        market_down=market_down,
        region_boards=region_boards,
        region_unavailable=region_unavailable,
    )
    if args.json:
        meta = adv.result_meta("market", inv.written_at, adv.saddlebag_read(inv))
        adv.write_json_file(args.json, {**res, "meta": meta}, indent=2)
    if not args.no_table:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
        print(format_market(res, inv, None if args.no_market else scope))
    return 0
