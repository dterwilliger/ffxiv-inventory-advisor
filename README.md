# FFXIV Inventory Advisor

The FFXIV inventory helper: the Dalamud plugin `InventoryAdvisor` (`plugin/`), which writes the game's state to `state.json`, and the read-only Python advisor (`advisor/`), which reads that file and says what to do with each item (`cleanup`, `plan`, `bagmess`, `coffers`). It never changes anything in the game.

- **License:** [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0`). Copyright (C) 2026 dterwilliger.
- **Install & setup:** paste `https://github.com/dterwilliger/ffxiv-inventory-advisor/releases/latest/download/repo.json` into `/xlsettings` -> **Experimental** -> **Custom Plugin Repositories** to install, update (click **Update** in `/xlplugins`, or enable `/xlsettings` -> **Auto-Updates** -> **Auto-update all plugins**), and uninstall in `/xlplugins`; see [INSTALL.md](INSTALL.md) for full plugin and advisor setup.
- **What does not belong here:** real game data (personal `state.json`, real character or retainer names, or personal storage layouts: test fixtures are synthetic); passwords, tokens, or other secret values; notes about external automation or personal machines.

**History:** early issue numbers in code comments and docs (such as `(#33)`) come from earlier development history before this standalone repository was created; the design decisions carried forward are documented in [decisions/](decisions/). Until version 0.12.0.0 the plugin was called `CraftingLogDump` and its command was `/logdump`; see [how to upgrade](INSTALL.md#5-upgrade-from-craftinglogdump).

## Start here

See [INSTALL.md](INSTALL.md) to build and run the tool, [decisions/](decisions/) for how the plugin and advisor work and why, [advisor/README.md](advisor/README.md) for all advisor commands, and [plugin/README.md](plugin/README.md) for the plugin schema and options. Tests: `python -m pytest advisor tools` (offline, about 2 seconds).

## Status

**Status (2026-09-29):** in daily use. The plugin and the advisor's three commands (`cleanup`, `plan`, `bagmess`) have been used in live sessions on two characters; see `docs/roadmap.md` for what is next and `docs/feasibility-2026-09-17.md` for how we got here.

First working piece: `advisor/` is a read-only script that says, per bag item, which recipes use it, whether they are all done, and what it is worth. `python advisor/advisor.py cleanup` prints the retainer cleanup list (SAFE ingredients grouped by container in the game's Sort order, with a CRAFT / LIST / VENDOR / DISCARD / USE action; food and potions only when a recipe uses them, gear never). Single-purpose materials you can process now come out as CRAFT, and the ones you cannot yet are listed at the end with the reason. `python advisor/advisor.py plan` turns that list into a numbered checklist for one session (sell, deposit, withdraw, craft) that checks bag space, keeping room for venture rewards. `python advisor/advisor.py bagmess` gives every piece of gear one action (Best, Armoire, Glamour, Materia, Expert delivery, Synthesis, Sell). `python advisor/advisor.py coffers` says which job to open each gear coffer on, checked against what every job already owns in all storage. See [advisor/README.md](advisor/README.md).

## Scope

This repo is a standalone tool: the Dalamud plugin (`plugin/`) that dumps game state, and the
advisor (`advisor/`) that reads it. Anyone should be able to install and use it from this repo
alone. Keep it that way:

- **Belongs here:** the plugin, the advisor, their docs and tests, and generic hooks such as the
  plugin's [automation triggers](plugin/README.md#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100) (off by default),
  which any script can use.
- **Doesn't belong here:** anything about external automation or bots that drive the game, and notes about
  personal machines, accounts, or installs. If a bug shows up while using external automation with
  the plugin, the issue here describes only the plugin's behaviour, reproducible by hand.

## The idea (written 2026-07-21)

### The problem

I play FFXIV and I have problems managing my inventory. My bags fill up with gear,
materials, and drops, and for any given item I don't have a good way to decide what
to do with it. Existing third-party tools each solve a slice of the problem:

- Market board prices — tools already exist for this
- "What recipes can I make from this item" — tools already exist for this

But to my knowledge, nothing addresses the actual **bag mess** — especially for gear.
Nothing looks at an item *in the context of who I am as a player* and tells me what
to do with it.

### The core idea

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

### The first feature that matters

**Read my inventory while the game is open.**

Everything else depends on this, and even this alone is a huge step forward. If the
tool can see what's in my bags in (near) real time, the recommendation layer can come
later.

### Prior art / things to evaluate later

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

### Non-goals (for now)

- ~~Not building anything yet~~ (built: see Status above)
- ~~Not deciding on architecture~~ (decided 2026-09-17: a Dalamud plugin that dumps game
  state to a file, plus a read-only Python advisor that reads it)
