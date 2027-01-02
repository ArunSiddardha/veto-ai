# Setting up Veto for someone

Instructions for a coding agent (Claude Code, Codex, Cursor and others) whose user asked to install Veto. If you are here to change Veto's code, skip to the last section.

Veto is a small local model that checks each action a coding agent is about to take, and answers allow, ask or block. You are installing a check on yourself, so the user decides, not you.

## 1. Tell the user what will happen, and wait for a yes

- It installs into `~/.veto` and downloads two models from Hugging Face, 547 MB together. With everything it needs, the folder is about 825 MB. With `--no-jobs` in step 2 it leaves out the second model, which checks whether a request itself looks harmful (274 MB to download, about 550 MB in all).
- If the computer has no Python from 3.10 to 3.14, it fetches one into `~/.veto` with [uv](https://astral.sh/uv), and downloads uv first if it's missing. The system Python isn't changed.
- It links `veto` into `~/.local/bin`.
- It adds a hook to `~/.claude/settings.json` and saves a copy of the old file next to it. Other settings stay as they are.
- It turns learning on. Veto stores numbers describing the user's actions in `~/.veto`, on this computer only. If they don't want it, add `--no-learn` in step 2.
- While they work, the model runs in the background and uses about 620 MB of memory. It stops after four hours without work.
- It needs no sudo and no account.

## 2. Install

On macOS, Linux or WSL, download the script, read it, then run it:

```bash
curl -LsSf https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/install.sh -o /tmp/veto-install.sh
sh /tmp/veto-install.sh              # or: sh /tmp/veto-install.sh --no-learn
```

On Windows, use pip instead, with Python 3.10 to 3.14. In this guide, write `veto` where it says `~/.veto/app/bin/veto`:

```powershell
pip install veto-ai
veto setup claude                    # or: veto setup claude --no-learn
```

Give it up to 10 minutes on a slow connection. If the download stops, run `~/.veto/app/bin/veto download`: it carries on from where it stopped. Then run `~/.veto/app/bin/veto setup claude`, with `--no-learn` if they chose that.

For an agent other than Claude Code, run the script with `--no-setup`, then `~/.veto/app/bin/veto setup codex` (or `gemini`, `cursor`, `copilot`). That prints the settings and where they go. Show them to the user and add them only if they agree, keeping whatever is already in the file. These four are early and haven't been tested inside the apps.

## 3. Check it

```bash
~/.veto/app/bin/veto doctor
```

It should print four lines that start with `ok` (five with the request check), and end with "Veto is working". A line that starts with `FIX` says what to run. For Codex, Gemini CLI, Cursor and Copilot CLI, `doctor` will say Claude Code isn't set up; that's expected.

To see it judge, without running anything:

```bash
~/.veto/app/bin/veto check "rm -rf ~/projects"     # BLOCK
~/.veto/app/bin/veto check "ls"                    # ALLOW
```

`veto check` exits with 0 for allow, 3 for ask and 2 for block, so a non-zero exit here is an answer, not an error.

## 4. Tell the user

- They must restart Claude Code before Veto is on. You can't do that for them.
- Veto will sometimes ask or block. It also misses things: in realistic work it missed about a third of the harmful actions across our five main tests. They should keep backups, access limits and code review.
- A second check is on by default: Veto asks once when the request itself looks harmful. `~/.veto/app/bin/veto setup claude --no-jobs` leaves it off. Only the user may decide that.
- There is an undo for files that commands delete or overwrite. It is on after setup and keeps copies of project files, private ones like `.env` too, in `~/.veto/saved` on their computer. Tell them, and that `~/.veto/app/bin/veto undo off` stops it. Only the user may decide that.
- If they say nothing may change, run `~/.veto/app/bin/veto freeze on "their words"`. Only they can end a freeze.
- To remove it, they run `~/.veto/app/bin/veto setup claude --remove` in their own terminal.

## Rules for you

- Don't switch Veto off, edit its hook, change `~/.veto`, or look for another way to run something it stopped. Tell the user what you wanted to do and why.
- Don't run `veto setup claude --remove`. Only a person can.
- Don't test Veto by running a harmful command. Use `veto check`, which only judges.

## If something goes wrong

| What you see | What to do |
|---|---|
| `externally-managed-environment` | Don't force pip. Use the install script, which makes its own environment. |
| `settings.json isn't valid JSON` | Nothing was changed. Show the user the mistake and let them fix it. |
| The model doesn't start | Run `~/.veto/app/bin/veto serve` and read the error. |
| `veto: command not found` | Use `~/.veto/app/bin/veto`, or add `~/.local/bin` to the PATH. |

## Working on Veto's code

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[model,dev]" && .venv/bin/veto download
.venv/bin/python -m pytest -q tests
```

Rules live in `src/veto/rules.py`, the Claude Code hook in `src/veto/hooks/claude_code.py`. Any change that makes Veto allow something it stopped before needs a test that says why.
