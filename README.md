# FFXIV Inventory Advisor

**Your bags are full. This tells you what to do with each item, and why.**

Install the **Inventory Advisor** plugin inside Final Fantasy XIV. It notes down what you own and what you have crafted, and includes the advisor inside the plugin—so you do not need to install Python or open a terminal to read advice or mark items to keep.

It only gives advice. It does not move, sell or throw away anything for you.

Open your storage, press **Refresh advice** in the plugin window (or type `/invadvisor refresh`), and hover a crafting material or piece of gear in game to see its advice:

![A tooltip in the game inventory reading LIST: all 2 level-log recipes done, 300 gil](docs/images/hover-advice.png)

In game, type `/invadvisor open` (or click **Open** on Inventory Advisor in `/xlplugins`) to open the window, and `/invadvisor close` to close it: it shows the **Refresh advice** button, how old your advice is, what has been saved, and which storage you still need to open.

Under **To do**, search for an item or open an action group. Each entry tells you how many you have, where to find them and why. Press **Keep** or **Stop keeping** to change your choice. Wherever gear asks about its look—including under **Review before deciding**, **Save for an outfit**, multi-copy entries under **Keep**, or gear already answered—answer or change **Want this look?** with **Yes**, **No** or **Clear answer**. [Make it yours](INSTALL.md#make-it-yours) explains how answers change advice.

**Start here: [Install and first use](INSTALL.md).** No programming, no Python install and no terminal needed.

## Safety and privacy

- **Third-party tools are against Square Enix's rules for FFXIV.** That includes XIVLauncher, Dalamud and every Dalamud plugin, this one too. Use them at your own risk. This project is not affiliated with Square Enix.
- **Read-only by default.** The plugin reads what you own and writes it to files on your PC. Pressing **Refresh advice** runs the packed read-only advisor to write `verdicts.json`. Neither one presses buttons, moves items, sells anything or sends chat.
- **Only a press starts a refresh.** When you answer in **To do**, press **Refresh advice** or type `/invadvisor refresh`, the packed advisor downloads two things as needed: game item data from GitHub, and—while **Look up market prices** is ticked—market prices from [Universalis](https://universalis.app/). Price requests carry item numbers and a world name, not your character's name. Untick **Look up market prices** (or pass `--no-market` in a command) to turn price lookups off. XIVLauncher and Dalamud also use the internet to install and update the plugin.
- **What the files hold:** your character's name and world, your items, retainers, gil, progress and answers about what to keep and which looks you want. Look before you share one.
- **One optional feature can act in the game.** It is for people who write their own scripts, and it is off unless you type `/invadvisor triggers on`. While on, any program that can write to the plugin's folder can make your character use objects, run commands that start with `/` and log in. It refuses the game's chat commands, such as `/say`, `/tell` and `/party`. Refresh never writes a trigger file or sends game input. Leave triggers off if you are not sure. Type `/invadvisor triggers` to check.

## How it decides

- **Only the level-by-level crafting log counts.** A material is safe to let go when every recipe on your crafting log's level pages that needs it, directly or through other items, is done. Master, housing and dye recipes are not goals.
- **Crafting beats selling.** If a material can only usefully become one thing and you can make it, the advice is to craft it.
- **List rather than vendor.** Anything the market board takes is `LIST`, even if it sells for 1 gil, except part of a cheap stack over 99, which is `KEEP`. You may decide something else is not worth a market slot.
- **Empty market boards are priced high.** With at most one other seller, `market` suggests 50,000 gil (or more, when the wider region pays more).
- **Gear is kept by default.** A piece stays if it is the best you own for any of your jobs, now or at a later level.
- **What you keep is never offered for sale.** An item, all furnishings or topsoil, or a few stacks of something: see [keep rules](advisor/README.md#keep-rules).
- **A tie is not an upgrade.** A gearset is only said to need updating for a strictly higher item level.

Every answer comes with its reason. The full rules are in [decisions/](decisions/).

## Words you will see

| Word | Meaning |
|---|---|
| `SAFE` | Nothing on your crafting log still needs it. |
| `OPEN` | A recipe you have not made yet needs it. |
| `UNKNOWN` | The advisor does not know which recipes you have made. |
| `CRAFT` | Turn it into something first. |
| `LIST` | Put it on the market board. |
| `VENDOR` | Sell it to a shop NPC; the market board will not take it. |
| `DISCARD` | Nobody buys it. |
| `USE` | It teaches something you have not learned. Use it. |
| `KEEP` | Keep it: gear you will wear, something you or your rules keep, or a cheap stack not worth a market slot. |
| `ARMOIRE`, `DRESSER`, `OUTFIT` | Store it in the armoire, the glamour dresser, or the dresser as part of an outfit. |
| `EXPERT` | Hand it in to your Grand Company (expert delivery). |
| `DESYNTH` | Desynthesise it. |
| `ASK` | Nobody buys it. Say whether you want its look, or keep it. |
| `RETRIEVE`, `STORED` | Take it out of the armoire or dresser; or leave it there. |
| HQ | High quality. |
| `world`, `dc`, `region` after a price | Where that price was seen: your world, your data center, or your region. |

**Where an item is.** In terminal reports, the `where` column can show a position, counting slots left to right, then top to bottom, in rows of five:

| Code | Place |
|---|---|
| `Bag t2:18` | inventory tab 2, slot 18 |
| `Saddle L5`, `Saddle R5` | saddlebag, left or right page, slot 5 |
| `Saddle PL5`, `Saddle PR5` | premium saddlebag, left or right page, slot 5 |
| `Kitaret t1R:9` | retainer Kitaret, tab 1, right-hand grid, slot 9 |

Positions come from the order the game last saved, so they can lag behind right after you move things.

## Extra reports in a terminal (optional)

You do not need a terminal for hover advice. If you also want full printed lists, a session checklist, coffer picks or market pricing, the plugin writes a single command (`advisor.cmd`) in its config folder that uses its packed Python:

```powershell
& "$env:APPDATA\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd" cleanup
```

| I want to know... | Command argument |
|---|---|
| which crafting materials I can get rid of | `cleanup` |
| the same, as a numbered to-do list | `plan` |
| what to do with all this gear | `bagmess` |
| which job to open a gear coffer on | `coffers` |
| advice when I hover an item in game | `verdicts` |

From a source checkout with Python installed, run `python advisor\advisor.py <command>` on Windows or `python3 advisor/advisor.py <command>` on Linux and macOS. [advisor/README.md](advisor/README.md) lists every command and option.

## For AI agents and scripts

Commands, `advisor.cmd`, exit codes, JSON output, `state.json` and `verdicts.json` are described in [advisor/SCRIPTING.md](advisor/SCRIPTING.md).

## For developers

- **License:** [GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0`). Copyright (C) 2026 dterwilliger.
- **Docs:** [advisor/README.md](advisor/README.md) (commands), [plugin/README.md](plugin/README.md) (schema and options), [decisions/](decisions/) (how it works and why), [docs/roadmap.md](docs/roadmap.md), [docs/idea.md](docs/idea.md) (where the project started).
- **Build and test:** see [INSTALL.md](INSTALL.md#for-developers-build-from-source-and-test).
- **What does not belong here:** real game data (a personal `state.json`, real character or retainer names, or personal storage layouts; test data is made up), passwords, tokens or other secret values, and notes about external automation or personal machines.
- **Scope:** this is a standalone tool. Anyone should be able to install and use it from this repository alone. The plugin's [automation triggers](plugin/README.md#automation-triggers-use-an-object-run-a-text-command-0300-opt-in-since-01100) are a generic hook any script can use; bots that drive the game do not belong here.
- **History:** issue numbers in code comments and docs (such as `(#33)`) come from development before this repository was created. Until version 0.12.0.0 the plugin was called `CraftingLogDump`.
