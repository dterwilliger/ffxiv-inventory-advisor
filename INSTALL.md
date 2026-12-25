# Install and Setup Guide

This guide covers getting the code, building and installing the `InventoryAdvisor` Dalamud plugin, and running the read-only Python inventory advisor. Licensed under the GNU Affero General Public License v3.0 ([LICENSE](LICENSE)).

## Requirements

- **Final Fantasy XIV** on Windows with **XIVLauncher / Dalamud** (API level 15)
- **.NET 10.0 SDK** (required by `Dalamud.NET.Sdk` 15.0.0, `net10.0-windows`) to build the plugin
- **Python 3.11+** to run the advisor (uses the Python standard library only; `pytest` is needed only to run the offline test suite)

## 1. Get the code

Clone the repository or download and unpack a source ZIP from the repository page, then open a terminal in the repository root.

## 2. Build and install the Dalamud plugin

### Prepare Dalamud assemblies

`Dalamud.NET.Sdk` reads Dalamud assemblies (`Dalamud.dll`, `FFXIVClientStructs.dll`, `Lumina*.dll`, etc.) from `%APPDATA%\XIVLauncher\addon\Hooks\dev\` (or `$env:DALAMUD_HOME`).

XIVLauncher populates `%APPDATA%\XIVLauncher\addon\Hooks\dev\` automatically the first time you launch the game with Dalamud enabled. If you have not launched with Dalamud yet, download the release archive manually or point `DALAMUD_HOME` at an existing Dalamud folder:

```powershell
curl.exe -s "https://kamori.goats.dev/Dalamud/Release/VersionInfo?track=release"
# Download the "downloadUrl" ZIP from the JSON and extract it into %APPDATA%\XIVLauncher\addon\Hooks\dev\
```

### Build

From the repository root:

```powershell
cd plugin\InventoryAdvisor
dotnet build -c Release
```

Output lands in `plugin\InventoryAdvisor\bin\Release\`: `InventoryAdvisor.dll`, `InventoryAdvisor.json`, `InventoryAdvisor.deps.json`, and `InventoryAdvisor\latest.zip` (`TreatWarningsAsErrors` is enabled).

### Install and enable in Dalamud

Copy the built files into Dalamud's dev plugins folder:

- Destination: `%APPDATA%\XIVLauncher\devPlugins\InventoryAdvisor\`
- Files from `plugin\InventoryAdvisor\bin\Release\`:
  - `InventoryAdvisor.dll`
  - `InventoryAdvisor.json`
  - `InventoryAdvisor.deps.json`

Then enable the plugin in game:

1. Open `/xlplugins` -> **Dev Tools** -> **Installed Dev Plugins** and enable **Inventory Advisor**.
2. If it does not appear, open `/xlsettings` -> **Experimental** -> **Dev Plugin Locations**, add the full path to `InventoryAdvisor.dll`, save, and check `/xlplugins` again.
3. Run `/invadvisor` in chat to trigger an immediate export. Check `/xllog` if you need to inspect plugin log lines.

By default, the plugin is read-only toward the game: it writes `state.json` (and `retainers.json` / `stored.json`) to `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\` every 30 seconds while logged in, and ignores automation trigger files unless you explicitly opt in with `/invadvisor triggers on`. See [plugin/README.md](plugin/README.md) for the full schema and options.

After rebuilding the plugin, copy the updated files over and reload it in `/xlplugins` (or restart the game).

## 3. Run the Python advisor

The advisor reads `state.json` and never modifies the game. From the repository root:

```powershell
python advisor\advisor.py cleanup
python advisor\advisor.py plan
python advisor\advisor.py bagmess
python advisor\advisor.py coffers
```

By default, the advisor reads `%APPDATA%\XIVLauncher\pluginConfigs\InventoryAdvisor\state.json`. To point at a different file (for example, the included synthetic test fixture):

```powershell
python advisor\advisor.py cleanup --state advisor\fixtures\state.json --no-market
```

On first run, the advisor always downloads and caches static game sheets locally (even when `--no-market` is passed; `--no-market` only skips Universalis market price lookups). Use `--cache-dir` to choose the cache location and `--refresh-static` to refresh sheets after a game patch.

### Customize your storage layout

`advisor/layout.json` is a sample layout using synthetic retainer names. To configure your own retainers for `advisor.py plan`:

1. Copy `advisor/layout.json` to `~/.config/ffxiv-advisor/layout.json` (or pass `--layout PATH`).
2. Replace the sample retainer names (`Kitaret`, `Ironkeeper`, `Quill'keeper`) with your own retainer names and adjust which item categories go where.

Keep personal `state.json` and `layout.json` files outside the repository.

## 4. Verify with offline tests

To run the offline test suite against synthetic fixtures:

```powershell
python -m pytest advisor tools
```

## 5. Upgrade from CraftingLogDump

Until version 0.12.0.0 the plugin was called `CraftingLogDump`. Change the plugin, its settings folder and the advisor together: the new advisor looks for `state.json` in the new settings folder, where the old plugin never writes it. With the game closed:

1. Move the old plugin out of Dalamud's folders, or both plugins load side by side. It is in `%APPDATA%\XIVLauncher\devPlugins\CraftingLogDump\`, or in `%APPDATA%\XIVLauncher\installedPlugins\CraftingLogDump\` if it was copied there.
2. Rename `%APPDATA%\XIVLauncher\pluginConfigs\CraftingLogDump\` to `InventoryAdvisor`. It holds your settings and what was last seen in your retainers, armoire and glamour dresser. Do this before you start the game with the new plugin, which creates an empty folder of that name when it loads.
3. Update your copy of this repository, so the plugin and the advisor come from the same version, then build, install and enable the plugin as in [section 2](#2-build-and-install-the-dalamud-plugin). If you had added the old `.dll` under **Dev Plugin Locations**, replace that path.
4. Run `/invadvisor`, then `python advisor\advisor.py cleanup`. Its first line should say `state.json` was written moments ago.

`/logdump` still works. A script that reads files from the old settings folder, or looks for `CraftingLogDump loaded` in `dalamud.log`, needs the new name. If you come from a version before 0.11.0.0, the automation trigger files are now off until you run `/invadvisor triggers on`.
