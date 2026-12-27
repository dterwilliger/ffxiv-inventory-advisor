# decisions

How the plugin and the advisor work, and why. One record per decision: Decision, Why, Said by, Date. Files are named `YYYY-MM-DD-slug.md`. Never delete a record; when one is replaced, add a line saying which record replaces it.

These records capture the core design and game-fact decisions for the plugin and advisor.

| Record | In short |
|---|---|
| [plugin-dumps-advisor-reads](2026-09-17-plugin-dumps-advisor-reads.md) | The plugin writes `state.json`; the advisor only reads it and gives its reasons |
| [plugin-triggers-need-consent](2026-09-27-plugin-triggers-need-consent.md) | File triggers can drive the game, so the machine's owner agrees first |
| [advisor-rules](2026-10-01-advisor-rules.md) | Only the level log decides SAFE; craft beats sell; list, don't vendor; bagmess keeps by default |
| [defer-to-recommended-gear](2026-10-15-defer-to-recommended-gear.md) | Same item level is never an update; follow the game's own Recommended Gear |
| [standalone-tool](2026-10-15-standalone-tool.md) | Plugin, advisor, docs, tests here; agent and machine notes elsewhere |
| [advisor-game-facts](2026-11-03-advisor-game-facts.md) | Facts checked in game: ventures, armoire, HQ/NQ, saddlebag, file formats |
| [advisor-runs-exact-commit](2026-11-05-advisor-runs-exact-commit.md) | Copies run an exact commit, never copied diffs |
| [plugin-read-only-by-default](2026-11-30-plugin-read-only-by-default.md) | Trigger files are off until the owner turns them on in `config.json` |
| [plugin-runs-packed-advisor](2026-12-25-plugin-runs-packed-advisor.md) | The plugin may start its packed read-only advisor on a press and writes `advisor.cmd` |
| [one-keep-decision](2026-12-26-one-keep-decision.md) | What bagmess or a keep rule keeps is never offered for sale |
| [refresh-priority](2026-12-26-refresh-priority.md) | A refresh starts at low priority, so the game comes first, and is raised to normal after 3 seconds |
| [every-stack-gets-a-line](2026-12-26-every-stack-gets-a-line.md) | Each held stack says in a few words whether it can go; safe needs proof |
| [window-of-places](2026-12-26-window-of-places.md) | The window shows where space is short and what can leave, not a To do list |
