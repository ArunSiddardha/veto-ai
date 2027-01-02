---
name: setup
description: Install Veto, a local safety check for Claude Code, on this computer. Runs only when the user types /veto:setup.
disable-model-invocation: true
---

# Set up Veto

Veto is a small local model that checks each action before Claude Code takes it, and answers allow, ask or block. This plugin doesn't contain the check itself. It helps the user install it.

## 1. Check whether it's already here

Run `veto doctor`, or `~/.veto/app/bin/veto doctor` if `veto` isn't found. If it ends with "Veto is working", tell the user and stop.

## 2. Say what will happen, and wait for a yes

- On macOS, Linux and WSL it installs into `~/.veto`, about 825 MB with both models.
- It downloads two models from Hugging Face, 547 MB together. `--no-jobs` leaves out the second one, which asks once when a request itself looks harmful. If there is no Python from 3.10 to 3.14, it fetches one into `~/.veto`.
- It adds a hook to `~/.claude/settings.json` and saves a copy of the old file.
- It uses about 620 MB of memory while they work.
- It stores numbers describing their actions in `~/.veto`, on this computer only, so it can ask less over time. `--no-learn` turns that off.
- It needs no sudo and no account.

Don't go on without a clear yes.

## 3. Install

macOS, Linux or WSL. Download the script, read it, then run it:

```bash
curl -LsSf https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/install.sh -o /tmp/veto-install.sh
sh /tmp/veto-install.sh
```

Windows, with Python 3.10 to 3.14:

```powershell
pip install veto-ai
veto setup claude
```

Add `--no-learn` or `--no-jobs` to the last command if the user chose that.

## 4. Check it and report

Run `veto doctor` (or `~/.veto/app/bin/veto doctor`). Show the user what it printed. If a line starts with `FIX`, do what it says or explain it.

Then tell them:

- Restart Claude Code to switch Veto on.
- `veto demo` shows nine pretend actions. Nothing is run.
- `veto watch on` tries it without stopping anything, and `veto report` shows what it would have done.
- Undo is on: Veto keeps copies of project files on their computer, private ones like `.env` too, so `veto undo` can bring back what a command deleted. `veto undo off` stops it.
- It misses things, so keep backups and access limits.
- Removing this plugin doesn't remove Veto. For that, they run `veto setup claude --remove` in their own terminal.

Never test Veto by running a harmful command. Use `veto check "<command>"`, which only judges.
