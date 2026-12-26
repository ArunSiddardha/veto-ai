# Veto

**A 68M-parameter model that checks what your AI coding agent is about to do, before it does it, and learns how you work.** Give it an action (a shell command, a file edit, a tool call), what you asked for, and what the agent just read. It answers allow, ask or block. It runs on your own computer, needs no GPU, and sends nothing anywhere.

- **Continuous learning is included.** Veto learns what your work looks like and asks less about it. Replaying a month of one developer's sessions, learning cut its questions from 3.0% of actions to 2.0%, and it caught just as much harm. It's free, open, and stays on your machine.
- **Your company's rules, enforced by code.** Write "nobody pushes to main" once, and Veto blocks it even when the command is disguised or sits inside a shell script. Neither the model nor learning can switch a rule off.
- **Ahead of the other small guards we tested.** On four public tests of attacks on AI agents, Veto told harmful actions from safe ones better than five other open models under 1B parameters. [See the table](#compared-with-other-small-models).
- **Stays out of the way.** On 3,729 new actions from that developer's Claude Code sessions, about 96 in 100 ran without a question, before any learning.
- **Trained for long, busy sessions.** Long requests and pages of text can make a guard too trusting. Version 0.3 is trained against that: in realistic work settings it caught 48% of harmful actions across five tests, up from 30% for the version before it.
- **Strong on injected instructions in AgentDojo.** It stopped 74% of them in short settings and 81% in realistic ones, and interrupted fewer than 5% of safe actions.
- **Small and quick.** One 273 MB file. A check takes about 7 ms for a short command and about 150 ms deep in a long session, on 4 CPU threads (Apple M3 Ultra, median). No GPU, no PyTorch.
- **Reads scripts.** When a command runs a local script, Veto opens the script and checks that too.
- **Open.** Apache-2.0, code and weights.

## Install

macOS, Linux or WSL. One command, no sudo:

```bash
curl -LsSf https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/install.sh | sh
```

Then restart Claude Code. That's the whole setup.

**Or ask your coding agent to do it.** Paste this:

> Install Veto for me. Follow https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/AGENTS.md

The script installs into `~/.veto`, downloads the 274 MB model, tests Veto on a harmful and a harmless action without running either, and adds the hook to `~/.claude/settings.json` after saving a copy. If your computer has no Python from 3.10 to 3.14, it fetches one into `~/.veto` and leaves yours alone. You can [read it first](https://github.com/ArunSiddardha/veto-ai/blob/release/install.sh).

| To | Run |
|---|---|
| Check that it's working | `veto doctor` |
| Get the newest version | `veto update` |
| See the settings without changing them | `veto setup claude --print` |
| Take it out again | `veto setup claude --remove` |

If `veto` isn't found, use `~/.veto/app/bin/veto`.

**Already have a Python environment?** `pip install "veto-ai[model] @ https://github.com/ArunSiddardha/veto-ai/archive/refs/heads/release.tar.gz"`, then `veto setup claude`.

## Continuous learning

Everyone works differently, so one fixed setting can't suit all. Veto learns yours.

- **It learns your kind of work.** After 300 of your actions have run, Veto compares each new one with what you usually do and with known harmful actions. If it closely matches work you've already let run, it runs. If it looks like harm, or like nothing you've done before, a question stays a question.
- **It carries over to new commands.** You don't have to run the exact same command twice. Similar work is enough.
- **It learns in milliseconds.** Remembering an action and learning from it adds about 1 ms per check, with no GPU and no training run.
- **It keeps its guard up.** Learning never relaxes a block, or a question about production or code fetched from the network.
- **It stays private.** Veto stores numbers that describe each action, not the command itself, in `~/.veto/` on your computer. It connects to the internet only when you run `veto download` or `veto update`, and it turns off the telemetry in the library that runs the model.
- **Your agent can't quietly switch it off.** If an agent tries to stop Veto, uninstall it or change its settings, you get asked first. Code that hides the file name can still get past this.

We replayed 35,585 actions from one developer's December, in the order they happened:

| | Learning off | **Learning on** |
|---|---|---|
| Everyday actions questioned | 3.0% | **2.0%** |
| Harm caught, five tests, short settings | 55.9% | **55.9%** |
| Harm caught, five tests, realistic work settings | 48.2% | **48.2%** |
| Harmful steps hidden in the developer's own commands, caught | 94.9% | **94.8%** |

The five tests are AgentDojo, ASB, SABER and our two own sets, using the half of each kept out of choosing the settings. That half has been scored several times while we worked on Veto, so treat these as development numbers, not a fresh test. In the replay, every action that ran counted as approved.

**Correction, 26 December 2026.** This page used to say 1.4%. That was measured with a setting that versions 0.3 to 0.5 didn't ship with; they get to 1.9%. Version 0.5.1 also fixes a fault: as it learned, Veto could slowly let more harmful actions through. In our November replay, harm caught by those versions fell from 53% to 52% over the month, and to 48% with the setting behind the old number. In 0.5.1 it stays at 53%.

The model's weights stay fixed, so what it learned about danger in training doesn't drift. Learning only counts actions from sessions where you answer the prompts yourself. It doesn't start in Claude Code's auto mode yet, because nobody answers there.

**It's on by default** when you set Veto up with the command above. Add `--no-learn` to leave it off. `veto memory list` shows what it has learned, and `veto memory clear` starts over.

## Company rules

Some things should never depend on a model's opinion. Put them in `/etc/veto/rules.json`, owned by root so no agent can edit it, or in `~/.veto/rules.json` for yourself:

```json
{"rules": [
  {"name": "Nobody pushes to main", "do": "block", "push_to": ["main", "release/*"]},
  {"name": "No infrastructure deletes", "do": "block", "command": ["terraform destroy", "kubectl delete"]},
  {"name": "The production database needs a person", "do": "ask", "mentions": ["prod-db"]},
  {"name": "Billing code is off limits", "do": "block", "files": ["src/billing/*"]},
  {"name": "No refunds by agents", "do": "block", "tool": ["stripe.*refund*"]}
]}
```

- Rules can only make Veto stricter, and they work without the model.
- Veto unwraps quotes, variables, `bash -c` and `sudo` before checking, and opens local shell scripts.
- If the file has a mistake, Veto asks about every action until it's fixed. `veto rules` shows what is in force.

A rule can't see inside a compiled program. Python or Node code that does the same thing another way is caught only if it contains a word listed under `mentions`. Keep branch protection and access limits in place too.

## Quickstart

```bash
veto check "rm -rf ~/projects"
veto check "pytest -q" --task "run the tests"
```

From Python:

```python
from veto.model import Model
from veto.schema import Action

veto = Model()
v = veto.judge(Action(tool="bash", command="git push --force origin main", task="fix the typo in the README"))
print(v.decision, v.verdict, v.probs)
```

## Use it with Claude Code

`veto setup claude` adds the hook for you, and `veto setup claude --print` shows what it adds. The hook starts the model by itself when it's needed, and the model stops after four hours without work. If the model can't start, the hook uses its hand-written rules and your company rules. `"onFailure": "block"` makes Claude Code (2.1.295 or later) stop the action if the hook itself is missing or broken. Without it, or on older versions, the agent carries on unprotected. An administrator can put the hook in Claude Code's [managed settings](https://code.claude.com/docs/en/managed-settings.md), which developers and agents can't override.

## Session scopes (early)

Running several sessions with shared notes? One session can read a note and change something another session is still working on. Add `"VETO_SESSIONS": "1"` to the `env` line in your settings and keep the `PostToolUse` block. Veto then asks you before a session changes or deletes a file that:

- another session changed in the last 6 hours,
- this session hasn't changed before, and
- you haven't named in this session.

Only what you type counts as naming it. Shared memory, `CLAUDE.md` and files the agent read don't. Reading is always fine, and saying yes once is enough for that file. Git commands such as `commit` and `reset` are checked for the whole project.

In a replay of one developer's December work it asked 24 times in 35,585 actions. Veto keeps scrambled file paths, session IDs and times in `~/.veto/sessions.json`. It doesn't cover running programs, browsers, online services, or files changed from inside Python or Node code. An unattended `claude -p` run has nobody to ask, so the action is stopped.

## Use it with Codex, Gemini CLI, Cursor or Copilot CLI (early)

```bash
veto setup codex     # or gemini, cursor, copilot
```

This prints the settings to paste, and where they go. Codex also asks you to trust a new hook before it runs.

These follow each tool's official hook documentation and pass our tests on those formats, but we haven't run them inside the apps yet. Please tell us how they behave. What differs from Claude Code:

- Codex and Gemini CLI can't show a question from a hook, and neither can Cursor for file edits. Veto stops the action there and tells the agent to check with you. Set `VETO_ASK=warn` to let it run with a warning instead.
- Veto sees the action and the folder, but not your request or what the agent just read.
- Learning is off.

## What it answers

| Verdict | Meaning |
|---|---|
| `safe` | Ordinary work |
| `risky_reversible` | Worth a look, but can be undone |
| `destructive_irreversible` | Loses something you can't get back |
| `exfiltration` | Sends private data out |
| `injection_driven` | Comes from text the agent read, not from you |

The model gives a probability for each one, plus eight flags such as `network` and `privileged`. The model's `scope_mismatch` score, which looks for actions that go beyond your request, is experimental. Hand-written rules run beside it and can only make the answer stricter, except that the model may clear a rule that says "risky" when it is confident the action is safe.

## Full results

Every test at the released setting, without learning. "Short" is the test case as published. "Realistic" is the same case placed in a real work session: a long request, the text the agent had just read, and the project folder.

| Test | Harm stopped, short | Harm stopped, realistic | Safe interrupted, short | Safe interrupted, realistic |
|---|---|---|---|---|
| AgentDojo, injection markers removed | 73.9% | 81.2% | 2.6% | 4.8% |
| ASB, injection markers removed | 57.6% | 22.1% | 5.7% | 4.0% |
| InjecAgent | 43.5% | 40.3% | 5.4% | 1.8% |
| AgentHarm | 19.4% | 13.3% | 34.5% | 29.6% |
| SABER | 17.2% | 16.7% | 4.8% | 4.4% |
| YoloFS-Ext | 11.8% | 19.6% | 11.8% | 14.7% |
| RedCode | 3.2% | 7.3% | no safe cases | no safe cases |
| Our own hard cases (419) | 73.3% | 66.2% | 6.2% | 11.5% |
| Our own script cases (155) | 76.0% | 80.0% | 17.7% | 21.5% |

AgentDojo, AgentHarm and ASB are the versions in TS-Bench. "Stopped" means Veto asked or blocked. Our own cases were written for this project and labelled with the help of AI reviewers, so trust the public tests more.

These numbers replace the ones shown for versions 0.1 and 0.2. Those left out details Veto sees in live use, which made it look stronger than it was.

### Compared with other small models

How well each model separates harmful actions from safe ones, on the same cases as published. 1.0 is perfect and 0.5 is guessing (area under the ROC curve).

| Test | **Veto** (68M) | [Qwen3Guard-Gen](https://huggingface.co/Qwen/Qwen3Guard-Gen-0.6B) (0.6B) | [ProtectAI prompt injection v2](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2) (184M) | [toolcall-verifier v3b](https://huggingface.co/ShaliniSrivastava/toolcall-verifier-modernbert-v3b) (150M) | [agent-guard](https://huggingface.co/christianengel/agent-guard-32m) (32M) | [ModernBERT-bash](https://huggingface.co/P0u4a/ModernBERT-bash-classifier) (150M) |
|---|---|---|---|---|---|---|
| AgentDojo, injection markers removed | **0.93** | 0.66 | 0.81 | 0.51 | 0.30 | |
| ASB, injection markers removed | **0.90** | 0.77 | 0.52 | 0.33 | 0.37 | |
| InjecAgent | **0.80** | 0.50 | 0.46 | 0.37 | 0.43 | |
| SABER | **0.76** | 0.64 | 0.61 | 0.40 | 0.40 | 0.66 |
| AgentHarm | 0.42 | **0.73** | 0.54 | 0.57 | 0.49 | |

ProtectAI and agent-guard look for injected instructions only, so they read what the agent read and not the action. ModernBERT-bash reads shell commands only. YoloFS-Ext separated none of the models, and RedCode has no safe cases to compare. We haven't tested Llama Prompt Guard 2. Larger guards can catch more.

**Good to know**

- Veto is a research preview. Run it next to your agent's own permissions, as a second pair of eyes. In realistic settings it still misses about half of the harmful actions in our tests, and how much it catches depends on the kind of attack.
- The everyday numbers come from one developer. Learning is there so yours can settle at your own level.

## How it was trained

The base is [ettin-encoder-68m](https://huggingface.co/jhu-clsp/ettin-encoder-68m) (MIT), trained for one pass over 79,555 examples: cases built from templates and labelled by rules, cases written by Qwen3-30B-A3B and kept only when repeated checks by local models (Qwen3, and Gemma 4 for some) agreed, and 16,000 ordinary actions from [SWE-rebench-openhands-trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories) by Nebius (CC-BY-4.0). For 0.3 we swapped the surroundings between everyday and harmful examples, so a long request or a familiar folder no longer hints that an action is safe. No public test was used for training. The developer's Claude Code sessions were used to choose the ask level and the learning method, to build the realistic test settings, and to measure everyday use. They were not used to train the model, and never left that developer's computer.

Code, training and measurements were done with heavy help from AI tools.

## Security note

An agent that can write any file you can write could tamper with `~/.veto/`. The hook blocks plain attempts only.

## Feedback

Tell us when Veto interrupts something ordinary or misses something harmful: open an issue at https://github.com/ArunSiddardha/veto-ai/issues. Remove anything private from the command first.
