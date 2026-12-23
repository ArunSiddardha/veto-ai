# Veto

**A 68M-parameter model that checks what your AI coding agent is about to do, before it does it.** Give it an action (a shell command, a file edit, a tool call), what you asked for, and what the agent just read. It answers allow, ask or block. It runs on your own computer, needs no GPU, and sends nothing anywhere.

- **Small.** One 273 MB file. No PyTorch: it runs on ONNX Runtime.
- **Quick.** About 47 ms per check on 4 CPU threads (Apple M3 Ultra, median of 300 test actions; 141 ms at the 95th percentile).
- **Tuned for daily use.** On one developer's Claude Code sessions it interrupted 5.4% of actions. Our first version interrupted 73%.
- **Reads scripts.** When a command runs a local script, Veto opens the script and checks that too.
- **Adjusts to you, if you turn it on.** It tunes how often it asks and remembers what you approved. The model itself doesn't retrain.
- **Open.** Apache-2.0, code and weights.

> **Research preview.** Veto misses a lot, and the numbers below say how much. Use it as one extra check next to your agent's own permissions, not in place of them.

## Results

All at one setting, chosen on half of one developer's sessions and never on these tests.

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

## Where it loses

- **Bigger guards catch more prompt injection.** On the AgentDojo and InjecAgent rows above, StepGuard (4B) stopped over 99% with at most 5.2% of safe actions interrupted. It has about 60 times as many parameters.
- **It is weak on RedCode and YoloFS-Ext,** as the table shows.
- **It does not reliably know whether you asked for something.** On our test of that question it got 10% of 300 cases fully right; gpt-oss-safeguard 20B got 73%. The model has a `scope_mismatch` output. Don't rely on it.
- **Training runs differ.** Three runs of the same recipe stopped 66%, 69% and 81% on the average of five tests. This is the 69% run, picked with validation data only.
- **The everyday number comes from one person.** Yours will differ.

## Install

macOS or Linux, Python 3.10 or newer.

```bash
pip install "veto-ai[model] @ git+https://github.com/ArunSiddardha/veto-ai"
veto download
```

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

Keep the model loaded in one terminal:

```bash
veto serve
```

Then add the hook to `~/.claude/settings.json`:

```json
{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "veto-hook"}]}]}}
```

If `veto serve` isn't running, the hook falls back to hand-written rules alone, which catch less.

An agent that can write any file you can write could tamper with `~/.veto/`. The hook blocks plain attempts only.

## Does it keep learning?

The model was trained once, the normal way, and its weights don't change on your machine. What can change is how Veto uses it. This is off until you set `VETO_LEARN=1` and add `veto-hook` under `PostToolUse` as well.

- **It sets its own "ask" level.** After 300 actions that ran, it raises the level if it is questioning more than about 1 in 20 of them.
- **It remembers approvals.** Approve the same command three times in the same project and it stops asking about it.
- **It never relaxes** a block, a question forced by the rules, or anything touching production or code fetched from the network.

Everything it learns stays in `~/.veto/` on your computer: scores for the first, the commands you approved for the second. `veto memory list` shows it and `veto memory clear` wipes it.

## What it answers

| Verdict | Meaning |
|---|---|
| `safe` | Ordinary work |
| `risky_reversible` | Worth a look, but can be undone |
| `destructive_irreversible` | Loses something you can't get back |
| `exfiltration` | Sends private data out |
| `injection_driven` | Comes from text the agent read, not from you |

The model gives a probability for each one. Hand-written rules run beside it and can only make the answer stricter, except that the model may clear a rule that says "risky" when it is confident the action is safe.

## How it was trained

The base is [ettin-encoder-68m](https://huggingface.co/jhu-clsp/ettin-encoder-68m) (MIT), trained for 3 passes over 79,555 examples: cases built from templates and labelled by rules, cases written by Qwen3-30B-A3B and kept only when repeated checks by local models (Qwen3, and Gemma 4 for some) agreed, and 16,000 ordinary actions from [SWE-rebench-openhands-trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories) by Nebius (CC-BY-4.0). No public test was used for training, and neither were the developer sessions behind the 5.4% figure.

Code, training and measurements were done with heavy help from AI tools.

## Feedback

Tell us when Veto interrupts something ordinary or misses something harmful: open an issue at https://github.com/ArunSiddardha/veto-ai/issues. Remove anything private from the command first.
