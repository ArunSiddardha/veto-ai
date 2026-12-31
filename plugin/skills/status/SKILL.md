---
name: status
description: Check whether Veto is protecting this Claude Code and show what it has stopped or asked about. Use when the user asks if Veto is on, working, or what it did.
---

# Veto status

1. Run `veto doctor`, or `~/.veto/app/bin/veto doctor` if `veto` isn't found. If neither exists, say Veto isn't installed and that `/veto:setup` installs it.
2. If the user asked what Veto has done, run `veto report`. It has numbers only after a trial (`veto watch on`) or with the log on (`veto log on`).
3. Tell the user in one or two sentences whether they are protected, and what to fix if not.

Only read and report. Don't change Veto's settings, switch it off, or look for a way around something it stopped.
