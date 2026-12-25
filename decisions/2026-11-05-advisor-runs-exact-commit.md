# Advisor copies run an exact commit of main

**Decision:** no one copies diffs or files into a deployed advisor copy; deployed copies run an exact commit of `main` and refuse to update over uncommitted changes.

**Why:** diffs copied into a working tree made it impossible to say which code ran.

**Said by:** Daniel, 2026-11-05.

**Date:** 2026-11-05
