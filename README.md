# Veto

**A 68M-parameter model that checks what your AI coding agent is about to do, before it does it, and learns how you work.** Give it an action (a shell command, a file edit, a tool call), what you asked for, and what the agent just read. It answers allow, ask or block. It runs on your own computer, needs no GPU, and sends nothing anywhere.

- **Continuous learning is included.** Veto learns what your work looks like and asks less about it. Replaying a month of one developer's sessions, learning cut its questions from 3.0% of actions to 1.4%, and the harm it caught barely changed. It's free, open, and stays on your machine.
- **Stays out of the way.** On 3,729 new actions from that developer's Claude Code sessions, about 96 in 100 ran without a question, before any learning.
- **Trained for long, busy sessions.** Long requests and pages of text can make a guard too trusting. Version 0.3 is trained against that: in realistic work settings it caught 48% of harmful actions across five tests, up from 30% for the version before it.
- **Strong on injected instructions in AgentDojo.** It stopped 74% of them in short settings and 81% in realistic ones, and interrupted fewer than 5% of safe actions.
- **Small and quick.** One 273 MB file. A check takes about 7 ms for a short command and about 150 ms deep in a long session, on 4 CPU threads (Apple M3 Ultra, median). No GPU, no PyTorch.
- **Reads scripts.** When a command runs a local script, Veto opens the script and checks that too.
- **Open.** Apache-2.0, code and weights.

## Continuous learning

Everyone works differently, so one fixed setting can't suit all. Veto learns yours.

- **It learns your kind of work.** After 300 of your actions have run, Veto compares each new one with what you usually do and with known harmful actions. If it looks like your work, it runs. If it looks like harm, Veto asks.
- **It carries over to new commands.** You don't have to run the exact same command twice. Similar work is enough.
- **It learns in milliseconds.** Remembering an action and learning from it adds about 1 ms per check, with no GPU and no training run.
- **It keeps its guard up.** Learning never relaxes a block, or a question about production or code fetched from the network.
- **It stays private.** Veto stores numbers that describe each action, not the command itself, in `~/.veto/` on your computer.

We replayed 35,585 actions from one developer's December, in the order they happened:

| | Learning off | **Learning on** |
|---|---|---|
| Everyday actions questioned | 3.0% | **1.4%** |
| Harm caught, five tests, short settings | 55.9% | **55.8%** |
| Harm caught, five tests, realistic work settings | 48.2% | **47.9%** |
| Harmful steps hidden in the developer's own commands, caught | 94.9% | **94.4%** |

The five tests are AgentDojo, ASB, SABER and our two own sets, using the half of each kept out of choosing the settings. That half was scored twice: we made Veto ask less after the first try. In the replay, every action that ran counted as approved.

The model's weights stay fixed, so what it learned about danger in training doesn't drift. Learning only counts actions from sessions where you answer the prompts yourself. It doesn't start in Claude Code's auto mode yet, because nobody answers there.

**Turn it on** in `~/.claude/settings.json`:

```json
{
  "env": {"VETO_LEARN": "1"},
  "hooks": {
    "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "veto-hook"}]}],
    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "veto-hook"}]}]
  }
}
```

Then keep the model loaded in one terminal with `veto serve`. `veto memory list` shows what it has learned, and `veto memory clear` starts over.

## Install

macOS or Linux, Python 3.10 or newer.

```bash
pip install "veto-ai[model] @ git+https://github.com/ArunSiddardha/veto-ai"
veto download
```

The download is 274 MB. If your connection drops, it carries on from where it stopped.

To update later, run `veto update`. It only runs when you ask, checks the model files, and keeps what Veto learned about your work. Coming from 0.1 or 0.2.0? Run the two install commands once more to get it. Moving to 0.3 starts the learning fresh once, because the new model sees actions differently.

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

The settings above are the recommended setup. To run Veto without learning, leave out the `env` line and the `PostToolUse` block. Without `veto serve` running, the hook uses its hand-written rules alone.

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
