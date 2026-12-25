# The plugin is read-only until its owner turns the triggers on

**Decision:** a fresh install of the plugin only reads the game and writes its JSON files. The trigger files (`open_recipe.txt`, `interact.txt`, `command.txt`, `login.txt`) are ignored until `enableAutomationTriggers` is set in the plugin's `config.json`, by `/invadvisor triggers on` or by hand. A missing or unreadable setting means off. This builds on [plugin-triggers-need-consent](2026-09-27-plugin-triggers-need-consent.md): the owner's agreement is now a setting, not only a choice of build.

**Why:** the plugin is to go public, and people should be able to use it on its own.

**Said by:** Daniel, in #15 ("People should be able to use my plugin independently of having any agent drive it"), Refs #3.

**Date:** 2026-11-30
