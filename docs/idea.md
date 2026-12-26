# The idea (written 2026-07-21)

## The problem

I play FFXIV and I have problems managing my inventory. My bags fill up with gear,
materials, and drops, and for any given item I don't have a good way to decide what
to do with it. Existing third-party tools each solve a slice of the problem:

- Market board prices — tools already exist for this
- "What recipes can I make from this item" — tools already exist for this

But to my knowledge, nothing addresses the actual **bag mess** — especially for gear.
Nothing looks at an item *in the context of who I am as a player* and tells me what
to do with it.

## The core idea

A tool that reads my inventory and, for each item, gives **two or three concrete
recommendations** for what to do with it:

- Sell it to a vendor
- Discard it
- Put it on the market board
- (Keep it, desynth it, turn it in, etc.)

The recommendations are grounded in **player context, expressed as text**:

- Who I am as a player and what my goals in the game are
- My level(s)
- What I have and haven't accomplished

So the same item gets different advice for different players — a leveling piece of
gear is "keep" for someone mid-leveling that job and "sell" for someone who's capped
and geared.

## The first feature that matters

**Read my inventory while the game is open.**

Everything else depends on this, and even this alone is a huge step forward. If the
tool can see what's in my bags in (near) real time, the recommendation layer can come
later.

## Prior art / things to evaluate later

There may well be existing tools that do part or all of this — that's fine, this repo
exists to get the idea out of my head. Leads to check when this becomes active
(unverified, from memory, not researched):

- **Dalamud plugin ecosystem** (XIVLauncher) — plugins like Allagan Tools can read
  and track inventory in-game
- **FFXIV Teamcraft** — desktop app that can sync inventory; also covers recipes
- **Universalis** — market board price data/API
- **Garland Tools** — item/recipe database

The gap to confirm: none of these (AFAIK) do goal-aware, per-item "here's what *you*
should do with this" recommendations.

## Non-goals (for now)

- ~~Not building anything yet~~ (built: see Status above)
- ~~Not deciding on architecture~~ (decided 2026-09-17: a Dalamud plugin that dumps game
  state to a file, plus a read-only Python advisor that reads it)
