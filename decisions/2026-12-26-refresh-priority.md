# A refresh starts at low priority and is raised if it runs long

**Decision:** the plugin starts its packed advisor at below-normal priority and raises it to normal once a run has lasted 3 seconds. The 180-second limit stays. When a run still hits that limit and at least 90% of the PC's processor was in use during it, the message says so and asks the player to close or pause other heavy programs. This refines [the plugin runs the packed advisor on a press](2026-12-25-plugin-runs-packed-advisor.md).

**Why:** low priority gives the game the processor first, and most refreshes end within 3 seconds. But while normal-priority programs keep every core busy, Windows gives a below-normal process almost no turns, so refreshes were stopped at the limit. Measured on 4 logical cores with 12 busy processes: still not finished after 180 seconds at below-normal, 9 seconds with the raise. A stand-in for the game, doing fixed work 60 times a second on the same cores, kept the same frame times at either priority: the advisor uses one core for a few seconds.

**Said by:** nobody beforehand. The low priority came with the approved in-game refresh plan, which gave no reason for it; the rest was measured while fixing refreshes that timed out.

**Date:** 2026-12-26
