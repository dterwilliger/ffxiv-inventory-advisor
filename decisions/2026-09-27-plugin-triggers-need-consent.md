# The plugin's file triggers are an automation channel; the machine's owner agrees before they are installed

**Decision:** the plugin reads trigger files in its config folder (`interact.txt` uses the nearest named object such as a Summoning Bell, `command.txt` runs one slash command and refuses plain chat, and later `open_recipe.txt` and `login.txt`). Because anyone who can write to that folder can drive the game, the machine's owner must agree before a build with triggers is installed. An interaction checks that the object really opened before it reports success.

**Why:** synthesized keyboard input never reaches the game, so file triggers are the only reliable way for a script to act. That same reach makes them a risk on someone else's machine.

**Said by:** Daniel, 2026-09-27.

**Date:** 2026-09-27
