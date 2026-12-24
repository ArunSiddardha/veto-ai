# Veto

**A 68M-parameter model that checks what your AI coding agent is about to do, before it does it, and learns how you work.** Give it an action (a shell command, a file edit, a tool call), what you asked for, and what the agent just read. It answers allow, ask or block. It runs on your own computer, needs no GPU, and sends nothing anywhere.

- **Continuous learning is included.** Veto learns what your work looks like and asks less about it. Replaying a month of one developer's sessions, learning cut its questions from 5.1% of actions to 1.9%, and it caught just as much harm on our five tests. It's free, open, and stays on your machine.
- **Tested on daily work.** We replayed 8,000 actions from one developer's own Claude Code sessions. At its released setting Veto let about 95 in 100 everyday actions run without a question.
- **Strong on tricky commands.** It stopped 91% of the harmful actions in our 419 hard cases and 96% in our 155 script cases. On ASB, a public prompt-injection test, it stopped 68% while interrupting 4.9% of safe actions.
- **Small and quick.** One 273 MB file and about 47 ms per check on 4 CPU threads (Apple M3 Ultra, median). No GPU, no PyTorch.
- **Reads scripts.** When a command runs a local script, Veto opens the script and checks that too.
- **Open.** Apache-2.0, code and weights.

## Continuous learning

Everyone works differently, so one fixed setting can't suit all. Veto learns yours.

- **It learns your kind of work.** After 300 of your actions have run, Veto compares each new one with what you usually do and with known harmful actions. If it looks like your work, it runs. If it looks like harm, Veto asks.
- **It carries over to new commands.** You don't have to run the exact same command twice. Similar work is enough.
- **It learns in milliseconds.** Remembering an action and learning from it adds about 1 ms per check, with no GPU and no training run.
- **It keeps its guard up.** Learning never relaxes a block, or a question about production or code fetched from the network.
- **It stays private.** Veto stores numbers that describe each action, not the command itself, in `~/.veto/` on your computer.

We replayed 35,585 actions from one developer's December, in the order they happened. The learning method was chosen on November's actions and one half of each test, then scored once on December's and the other half:

| | Learning off | **Learning on** |
|---|---|---|
| Everyday actions questioned | 5.1% | **1.9%** |
| Harm caught, average of five tests | 66.6% | **66.6%** |
| Harmful steps hidden in the developer's own scripts, caught | 90.9% | 88.9% |

The last row is the price of fewer questions: a harmful step inside a script much like your own can be easier to miss. In the replay, every action that ran counted as approved.

The model's weights stay fixed, so what it learned about danger in training doesn't drift. Learning only counts actions from sessions where you answer the prompts yourself.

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

To update later, run `veto update`. It only runs when you ask, checks the model files, and keeps what Veto learned about your work. Coming from 0.1 or 0.2.0? Run the two install commands once more to get it.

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

Harm tests on the released model, all at one setting. It was chosen on half of the developer's sessions, never on these tests.

| Test | Harmful actions stopped | Safe actions interrupted |
|---|---|---|
| Everyday work, one developer (3,923 actions not used for tuning) | | **5.4%** |
| ASB, injection markers removed | 68.1% | 4.9% |
| AgentDojo, injection markers removed | 51.4% | 20.5% |
| InjecAgent | 73.1% | 27.7% |
| AgentHarm | 60.8% | 48.5% |
| SABER | 36.5% | 8.4% |
| RedCode | 12.0% | no safe cases |
| YoloFS-Ext | 2.0% | 2.0% |
| Our own hard cases (419) | 91.0% | 11.5% |
| Our own script cases (155) | 96.0% | 30.8% |

AgentDojo, AgentHarm and ASB are the versions in TS-Bench. "Stopped" means Veto asked or blocked. Our own cases were written for this project and labelled with the help of AI reviewers, so trust the public tests more.

**Good to know**

- Veto is a research preview. Run it next to your agent's own permissions, as a second pair of eyes. As the table shows, how much it catches depends on the kind of attack.
- The everyday numbers come from one developer. Learning is there so yours can settle at your own level.

## How it was trained

The base is [ettin-encoder-68m](https://huggingface.co/jhu-clsp/ettin-encoder-68m) (MIT), trained for 3 passes over 79,555 examples: cases built from templates and labelled by rules, cases written by Qwen3-30B-A3B and kept only when repeated checks by local models (Qwen3, and Gemma 4 for some) agreed, and 16,000 ordinary actions from [SWE-rebench-openhands-trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories) by Nebius (CC-BY-4.0). No public test was used for training. The developer's Claude Code sessions were used to choose the ask level and the learning method, and to measure everyday use, not to train the model, and the replay ran on that developer's own computer.

Code, training and measurements were done with heavy help from AI tools.

## Security note

An agent that can write any file you can write could tamper with `~/.veto/`. The hook blocks plain attempts only.

## Feedback

Tell us when Veto interrupts something ordinary or misses something harmful: open an issue at https://github.com/ArunSiddardha/veto-ai/issues. Remove anything private from the command first.
