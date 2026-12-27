# Install and first use

For Final Fantasy XIV on a Windows PC. Set aside about 5 minutes. You do not need Python or a terminal. Read [Safety and privacy](README.md#safety-and-privacy) first.

## What you need

- **FFXIV started through [XIVLauncher](https://goatcorp.github.io/)**, with Dalamud (its plugin system) turned on.

## 1. Install the plugin

1. In the game's chat box, type `/xlsettings` and press Enter.
2. Open the **Experimental** tab and scroll to **Custom Plugin Repositories**.
3. The first time, click **Ok, I have read and understood this warning** and wait 15 seconds. Dalamud shows this for every plugin from outside its own list.
4. Paste this address, click **+**, then **Save**:

   ```text
   https://github.com/dterwilliger/ffxiv-inventory-advisor/releases/latest/download/repo.json
   ```

5. Type `/xlplugins`, search for **Inventory Advisor**, click it and click **Install**.

   ![The Plugin Installer window with Inventory Advisor typed in the search box and listed below](docs/images/install-search-plugin.png)

The window opens by itself the first time. Later, type `/invadvisor open` in chat (or click **Open** on Inventory Advisor in `/xlplugins`); `/invadvisor close` closes it.

## 2. Open your storage once

The game shows a storage only after you open it. A row in the window says what is still to open.

- [ ] Log in to your character.
- [ ] Type `/saddlebag` to open your chocobo saddlebag. Do this once after every login.
- [ ] At a summoning bell, open each retainer's inventory and wait a few seconds.
- [ ] In an inn room, use the armoire, and open the glamour dresser.

Retainers, armoire and dresser are remembered. Open one again after you change it elsewhere.

## 3. Refresh and point at an item

1. In the window, click **Refresh** (or type `/invadvisor refresh`). The first time takes about half a minute, to download about 7 MB of game data; later ones take a few seconds.
2. Point at any item in your bags, armoury chest, saddlebag or retainers to see its advice. [Words you will see](README.md#words-you-will-see) explains them.

- **Market prices**, under **Settings**, is on: it sends item numbers and your world to Universalis, never your name.
- **Advice does not refresh by itself.** Press **Refresh** after changing your inventory. Answering in the window refreshes too.
- `/invadvisor help` lists the chat commands.

## Make it yours

1. Open a row, or use **Find an item**. Press **Keep** and the advisor stops offering that item. **Stop keeping** undoes it.
2. Where an item asks **Want this look?** (under **Your call**, or in **Find an item**), press **Yes** or **No**. **Undo** clears your answer.

A line that says **Kept by your rule** comes from a kind or an amount set with the [keep commands](advisor/README.md#keep-rules); change it there.

Answers apply to all copies, including high quality, across characters on this PC. They only change recommendations. **No** never discards anything.

### If something goes wrong

| You see | Do this |
|---|---|
| `No internet. Try again.` | Check your connection and press **Refresh** again. |
| `PC too busy.` | Close or pause heavy programs, such as a video export, then press **Refresh** again. |
| `Refreshed without prices.` | The advice updated. Try again later, or untick **Market prices**. |
| `No saved items yet.` | Log in to a character, wait a moment, and press **Refresh** again. |
| `Out of date. Refresh.` | An older or different advisor wrote the advice. Press **Refresh**. |
| `Advisor files missing.` | Reinstall **Inventory Advisor** in `/xlplugins`. |
| Nothing shows when you point at an item | Tick **Show advice on hover** under **Settings** (or type `/invadvisor verdicts on`). Food and potions no recipe uses, and soul crystals, show nothing. |
| A row says `open it once` or `open at a bell` | Open that storage, then press **Refresh** again. |

## Extra commands and customizing (optional)

The commands below use the same answers as the window. If you want to print full lists (`cleanup`, `plan`, `bagmess`, `coffers`, `market`, `ventures`, `batch`, `shops`), the plugin writes `advisor.cmd` in its config folder so you can run the packed advisor in PowerShell without installing Python:

```powershell
$advisor = "$env:APPDATA\XIVLauncher\pluginConfigs\InventoryAdvisor\advisor.cmd"
& $advisor cleanup
& $advisor bagmess
```

**Keep something.** The advisor will stop suggesting you get rid of it:

```powershell
& $advisor cleanup keep "Copper Ore"
& $advisor bagmess keep "Weathered Daggers"
```

Use `cleanup` for materials and `bagmess` for gear. Replace `keep` with `unkeep` to undo, or use `keep list` to see what you keep.

**Say which looks you want:** `& $advisor bagmess glamour yes "ITEM NAME"`.

**Tell `plan` where things go.** `plan` uses a storage layout with made-up retainer names until you make your own:

1. Press **Windows key + R**, type `%APPDATA%` and press Enter.
2. Make a folder called `ffxiv-advisor` there.
3. Copy `layout.json` from `%APPDATA%\XIVLauncher\installedPlugins\InventoryAdvisor\<version>\advisor\layout.json` (pick the newest version folder) into `%APPDATA%\ffxiv-advisor\`.
4. Open the copy in Notepad and replace `Kitaret`, `Ironkeeper` and `Quill'keeper` with your retainers' names.

Your layout, kept items and glamour answers live in `%APPDATA%\ffxiv-advisor\`. Files made earlier in `.config\ffxiv-advisor` in your user folder are still used where they are.

## Updating

Open `/xlplugins` and click **Update plugins**. To update automatically, turn on **Auto-update all plugins** under `/xlsettings` → **Auto-Updates**; it covers every plugin you have. The packed advisor updates with the plugin.

**After a game patch:** the advisor downloads the new item data by itself the next time you press **Refresh** (or run a command that reads `state.json`). `shops` reads no snapshot and still needs `--refresh-static` once if new items are missing.

## Removing

1. In `/xlplugins`, turn **Inventory Advisor** off and click its trash can icon.
2. In `/xlsettings` → **Experimental** → **Custom Plugin Repositories**, remove the address you added and click **Save**.
3. Delete what is left behind. Press **Windows key + R**, paste one line, press Enter and delete the folder that opens. A "cannot find" message means there is nothing to delete.

   | Paste this | What it holds |
   |---|---|
   | `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor` | the plugin's notes on your items, `config.json` and `advisor.cmd` |
   | `%APPDATA%\ffxiv-advisor` | your layout, kept items and glamour answers |
   | `%USERPROFILE%\.config\ffxiv-advisor` | the same, from earlier versions |
   | `%USERPROFILE%\.cache\ffxiv-advisor` | downloaded game data and prices |

## For developers: build from source and test

Skip this unless you are changing the code. If you built the plugin before and now install from the address above, first remove `%APPDATA%\XIVLauncher\devPlugins\InventoryAdvisor\` and its entry under `/xlsettings` → **Experimental** → **Dev Plugin Locations**, or both copies load.

**Build** needs the [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) (`Dalamud.NET.Sdk` 15.0.0, `net10.0-windows`, API level 15) and Python on `PATH` (to fetch the pinned x64 embeddable Python runtime into `plugin\InventoryAdvisor\obj\python-runtime` during the build). Pass `-p:BundlePythonRuntime=false` to build without Python or network access. To update the pinned Python version, update version, URL, and SHA-256 in `tools\python-runtime.json`. The build reads Dalamud's files from `%APPDATA%\XIVLauncher\addon\Hooks\dev\` (or `$env:DALAMUD_HOME`), which XIVLauncher fills the first time you start the game with Dalamud. Without that, download the `downloadUrl` ZIP listed by `curl.exe -s "https://kamori.goats.dev/Dalamud/Release/VersionInfo?track=release"` and extract it there.

From the repository root:

```powershell
dotnet build -c Release plugin\InventoryAdvisor
```

Copy the build output from `plugin\InventoryAdvisor\bin\Release\` (including the `python`, `advisor` and `tools` subfolders for in-game Refresh) to `%APPDATA%\XIVLauncher\devPlugins\InventoryAdvisor\`. Enable it under `/xlplugins` → **Dev Tools** → **Installed Dev Plugins**. If it is not listed, add the full path of the DLL under **Dev Plugin Locations**. After rebuilding, copy the files again and reload.

**Test** offline:

```powershell
python -m pip install pytest
python -m pytest advisor tools
dotnet test plugin\InventoryAdvisor.Tests
```

## Only if you used CraftingLogDump

New players can skip this. Until version 0.12.0.0 the plugin was called `CraftingLogDump`. With the game closed:

1. Move the old plugin out of `%APPDATA%\XIVLauncher\devPlugins\CraftingLogDump\` or `installedPlugins\CraftingLogDump\`, or both load. Remove its **Dev Plugin Locations** entry too.
2. Rename `%APPDATA%\XIVLauncher\pluginConfigs\CraftingLogDump\` to `InventoryAdvisor` before starting the game. It holds your settings and what was seen in your retainers, armoire and dresser.
3. Install the new plugin.

`/logdump` still works. A script that reads the old folder, or looks for `CraftingLogDump loaded` in `dalamud.log`, needs the new name. From a version before 0.11.0.0, automation triggers are now off until you type `/invadvisor triggers on`.
