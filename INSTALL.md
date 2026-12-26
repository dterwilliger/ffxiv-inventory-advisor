# Install and first use

For Final Fantasy XIV on a Windows PC. Set aside about 15 minutes. Read [Safety and privacy](README.md#safety-and-privacy) first.

## What you need

- **FFXIV started through [XIVLauncher](https://goatcorp.github.io/)**, with Dalamud (its plugin system) turned on.
- **Python 3.11 or newer**, a free program that runs the advisor. Get it from [python.org/downloads](https://www.python.org/downloads/windows/). On the installer's first screen, tick **Add python.exe to PATH**, then install.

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

No window opens after installing. That is expected: the plugin works in the background. To see what it is doing, click **Open** on Inventory Advisor in `/xlplugins`. The window shows what has been saved, whether there is advice, and which storage you still need to open.

## 2. First five minutes in game

The plugin can only note down what the game has loaded, so open each of your storage places once.

- [ ] Log in to your character.
- [ ] Type `/saddlebag` to open your chocobo saddlebag. Do this once after every login.
- [ ] At a summoning bell, open each retainer's inventory and wait a few seconds.
- [ ] In an inn room, use the armoire, and open the glamour dresser.
- [ ] Type `/invadvisor`. A chat line starting `[Inventory Advisor] Wrote state.json` lists what it saved. Check that the number of retainers is right.

`/invadvisor help` lists the other commands.

The retainers, armoire and dresser are remembered. Open one again after you change what is in it.

## 3. Open a terminal in the advisor folder

A terminal is a window where you type a command and press Enter.

1. [Download the advisor](https://github.com/dterwilliger/ffxiv-inventory-advisor/archive/refs/heads/main.zip).
2. Right-click the downloaded file, choose **Extract All**, and extract it somewhere you will find it, such as your Documents folder.
3. Open the extracted folders until you see `README.md` and a folder called `advisor`.
4. Right-click an empty part of that window and choose **Open in Terminal**. (On Windows 10: click the address bar, type `powershell`, press Enter.)

## 4. Get your advice

Copy each line, paste it into the terminal (right-click pastes) and press Enter.

```powershell
python advisor\advisor.py cleanup
python advisor\advisor.py bagmess
python advisor\advisor.py verdicts
```

- `cleanup` lists crafting materials: what to craft, list or sell.
- `bagmess` lists gear: what to store, hand in or sell.
- `verdicts` puts the advice for materials and gear on your screen: hover an item in game to see it. An item with no advice shows no line.

The first run downloads about 55 MB of game data, so give it a minute. The words are explained in [Words you will see](README.md#words-you-will-see).

**Advice does not refresh by itself.** After you play for a while, run the command again. The hover line says how old it is.

### If something goes wrong

| You see | Do this |
|---|---|
| `python` is not recognized, or the Microsoft Store opens | Install Python again and tick **Add python.exe to PATH**. Then open a new terminal. |
| `can't open file ... advisor.py` | The terminal is in the wrong folder. Repeat [step 3](#3-open-a-terminal-in-the-advisor-folder). |
| `state.json not found` | Log in with the plugin installed and type `/invadvisor`. |
| `WARNING: saddlebag was not read` | Type `/saddlebag` in game, then run the command again. |
| `WARNING: dump is 30 min old` (or similar) | Log in, type `/invadvisor`, and run the command again. |

### Try it without your own data

This runs on a made-up character, so you can see what advice looks like. Because the sample is old, the age warning is expected.

```powershell
python advisor\advisor.py cleanup --state advisor\fixtures\state.json --no-market --no-positions
```

## Make it yours

**Keep something.** The advisor will stop suggesting you get rid of it.

```powershell
python advisor\advisor.py cleanup keep "Copper Ore"
python advisor\advisor.py bagmess keep "Weathered Daggers"
```

Use `cleanup` for materials and `bagmess` for gear. Replace `keep` with `unkeep` to undo, or use `keep list` to see what you keep.

**Say which looks you want.** `python advisor\advisor.py bagmess glamour yes "ITEM NAME"`.

**Tell `plan` where things go.** `plan` uses a storage layout with made-up retainer names until you make your own:

1. Press **Windows key + R**, type `%APPDATA%` and press Enter.
2. Make a folder called `ffxiv-advisor` there.
3. Copy `advisor\layout.json` from the advisor folder into it.
4. Open the copy in Notepad and replace `Kitaret`, `Ironkeeper` and `Quill'keeper` with your retainers' names.

Your layout, kept items and glamour answers live in `%APPDATA%\ffxiv-advisor\`, outside the advisor folder. Files made earlier in `.config\ffxiv-advisor` in your user folder are still used where they are.

## Updating

**The plugin:** open `/xlplugins` and click **Update plugins**. To update automatically, turn on **Auto-update all plugins** under `/xlsettings` → **Auto-Updates**; it covers every plugin you have.

**The advisor:** download it again ([step 3](#3-open-a-terminal-in-the-advisor-folder)) and use the new folder. Your settings are stored elsewhere and stay. Update both together.

**After a game patch:** add `--refresh-static` to a command once to download the new item data.

## Removing

1. In `/xlplugins`, turn **Inventory Advisor** off and click its trash can icon.
2. In `/xlsettings` → **Experimental** → **Custom Plugin Repositories**, remove the address you added and click **Save**.
3. Delete the advisor folder you extracted, and the downloaded ZIP.
4. Delete what is left behind. Press **Windows key + R**, paste one line, press Enter and delete the folder that opens. A "cannot find" message means there is nothing to delete.

   | Paste this | What it holds |
   |---|---|
   | `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor` | the plugin's notes on your items |
   | `%APPDATA%\ffxiv-advisor` | your layout, kept items and glamour answers |
   | `%USERPROFILE%\.config\ffxiv-advisor` | the same, from earlier versions |
   | `%USERPROFILE%\.cache\ffxiv-advisor` | downloaded game data and prices |

Python stays installed. Remove it under Windows **Settings** → **Apps** if nothing else uses it.

## For developers: build from source and test

Skip this unless you are changing the code. If you built the plugin before and now install from the address above, first remove `%APPDATA%\XIVLauncher\devPlugins\InventoryAdvisor\` and its entry under `/xlsettings` → **Experimental** → **Dev Plugin Locations**, or both copies load.

**Build** needs the [.NET 10 SDK](https://dotnet.microsoft.com/en-us/download/dotnet/10.0) (`Dalamud.NET.Sdk` 15.0.0, `net10.0-windows`, API level 15). The build reads Dalamud's files from `%APPDATA%\XIVLauncher\addon\Hooks\dev\` (or `$env:DALAMUD_HOME`), which XIVLauncher fills the first time you start the game with Dalamud. Without that, download the `downloadUrl` ZIP listed by `curl.exe -s "https://kamori.goats.dev/Dalamud/Release/VersionInfo?track=release"` and extract it there.

From the repository root:

```powershell
dotnet build -c Release plugin\InventoryAdvisor
```

Copy `InventoryAdvisor.dll`, `InventoryAdvisor.json` and `InventoryAdvisor.deps.json` from `plugin\InventoryAdvisor\bin\Release\` to `%APPDATA%\XIVLauncher\devPlugins\InventoryAdvisor\`. Enable it under `/xlplugins` → **Dev Tools** → **Installed Dev Plugins**. If it is not listed, add the full path of the DLL under **Dev Plugin Locations**. After rebuilding, copy the files again and reload.

**Test** the advisor offline (needs `pytest`):

```powershell
python -m pip install pytest
python -m pytest advisor tools
```

## Only if you used CraftingLogDump

New players can skip this. Until version 0.12.0.0 the plugin was called `CraftingLogDump`. With the game closed:

1. Move the old plugin out of `%APPDATA%\XIVLauncher\devPlugins\CraftingLogDump\` or `installedPlugins\CraftingLogDump\`, or both load. Remove its **Dev Plugin Locations** entry too.
2. Rename `%APPDATA%\XIVLauncher\pluginConfigs\CraftingLogDump\` to `InventoryAdvisor` before starting the game. It holds your settings and what was seen in your retainers, armoire and dresser.
3. Install the new plugin and download the advisor again, so both are the same version.

`/logdump` still works. A script that reads the old folder, or looks for `CraftingLogDump loaded` in `dalamud.log`, needs the new name. From a version before 0.11.0.0, automation triggers are now off until you type `/invadvisor triggers on`.
