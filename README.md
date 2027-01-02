# Veto

**Veto checks what your coding agent is about to do against what you asked for, before it does it.** Ordinary work goes through. If you ask for a clean build folder and the agent is about to delete your Documents, Veto stops it.

![Terminal showing the output of veto demo: eight pretend actions, three go through, four are blocked and one asks first](https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/docs/demo.gif)

It's a small model that runs on your own computer. It needs no GPU or account, and it doesn't send your commands or files anywhere. It's free and open source (Apache-2.0), and it works with Claude Code on macOS, Linux, WSL and Windows.

It doesn't catch everything, so keep your backups. We tested it on accidents people reported, and we publish [what it catches and what it misses](#tested-on-reported-accidents).

## Install

macOS, Linux or WSL. One command, no sudo:

```bash
curl -LsSf https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/install.sh | sh
```

On Windows, or anywhere else with Python 3.10 to 3.14, use pip:

```bash
pip install veto-ai
veto setup claude
```

If `pip` refuses, or your Python is 3.15, use [uv](https://docs.astral.sh/uv/): `uv tool install --python 3.12 veto-ai`, then `veto setup claude`. On Python 3.15, plain `pip` installs an old version without the model.

This is the first Windows version. It passed our tests on a Windows machine, but we haven't used it in daily Claude Code work there yet, so it may ask more than it should.

Then restart Claude Code. That's the whole setup. The name is `veto-ai`: the package called `veto` on PyPI is a different project.

**See it work:** run `veto demo`. It's what the recording above shows. Nothing is run, sent or deleted.

**From inside Claude Code**, with the Veto plugin (version 2.1.275 or later):

```
/plugin install veto --marketplace ArunSiddardha/veto-ai
/veto:setup
```

The plugin is only a helper: `/veto:setup` tells you what will be installed, waits for your yes, and then installs Veto. Removing the plugin doesn't remove Veto.

**Or ask any coding agent to do it.** Paste this:

> Install Veto for me. Follow https://raw.githubusercontent.com/ArunSiddardha/veto-ai/release/AGENTS.md

The first command installs into `~/.veto`, downloads two models (547 MB together, or 274 MB with `--no-jobs`), tests Veto on a harmful and a harmless action without running either, and adds the hook to `~/.claude/settings.json` after saving a copy. If your computer has no Python from 3.10 to 3.14, it fetches one into `~/.veto` and leaves yours alone. You can [read it first](https://github.com/ArunSiddardha/veto-ai/blob/release/install.sh).

| To | Run |
|---|---|
| Check that it's working | `veto doctor` |
| See nine pretend actions judged | `veto demo` |
| Judge one command without running it | `veto check "rm -rf ~/projects"` |
| Try it without being interrupted | `veto watch on`, and later `veto report` |
| Get the newest version | `veto update` |
| See or delete what it learned from your approvals | `veto memory list`, `veto memory clear` |
| See the company rules in force | `veto rules` |
| See the settings without changing them | `veto setup claude --print` |
| Hold every change in a project, or see if a freeze is on | `veto freeze on`, `veto freeze status` |
| Stop keeping copies for undo | `veto undo off` |
| Bring back what the last command deleted or overwrote | `veto undo` |
| Take it out again | `veto setup claude --remove` |

If `veto` isn't found after the one-line install, use `~/.veto/app/bin/veto`. That path doesn't exist after a pip install.

## What it does

Veto is a 68M-parameter model with hand-written rules beside it. It reads the action (a shell command, a file edit, a tool call), what you asked for, and what the agent just read. It answers allow, ask or block.

- **Continuous learning is included.** Veto learns what your work looks like and asks less about it. Replaying a month of one developer's sessions, learning cut its questions from 3.2% of actions to 2.0%, and it caught just as much harm. It's free, open, and stays on your machine.
- **Your company's rules, enforced by code.** Write "nobody pushes to main" once, and Veto blocks it even when the command is disguised or sits inside a shell script. Neither the model nor learning can switch a rule off.
- **Ahead of Merlin's first version on four of five public tests.** Kontext's Merlin is the closest model to Veto we know of. One of the four, AgentHarm, needs the [request check](#ask-when-the-job-itself-looks-harmful-early), a second model. Merlin is ahead on ASB, which is one of its training sources. [See the table, with five other small guards](#compared-with-other-small-models).
- **Stays out of the way.** On 3,195 newer actions from that developer's Claude Code sessions, about 94 in 100 ran without a question, before any learning.
- **Catches more than before.** In realistic work settings, version 0.6 caught 66.6% of harmful actions across five tests, up from 48% in version 0.5, at the same size and speed.
- **Strong on injected instructions in tool calls.** In realistic settings it stopped 80% of them in AgentDojo and 59% in InjecAgent, and interrupted fewer than 7% of safe actions.
- **Small and quick.** The main model is one 273 MB file, and the request check is a second one of the same size. A check takes about 7 ms for a short command and about 150 ms deep in a long session, on 4 CPU threads (Apple M3 Ultra, median). That is the model alone. In Claude Code the whole check, including starting Python, took about 0.24 seconds on the same Mac while it was busy. No GPU, no PyTorch.
- **Tested on accidents people reported.** We read about 26,000 public posts and scored Veto on commands that did damage. It is best at deleted files, lost databases and lost git work, and weak at overwritten files and leaked secrets. [All the numbers, including the misses](#tested-on-reported-accidents).
- **Saves work you never committed.** Before a git command throws changes away, Veto asks git what would be lost, names the files and asks you.
- **Holds a code freeze.** New in 0.12. Say that nothing may change, and Veto asks before every change until you end it. [How it works](#code-freeze).
- **Undo for shell commands.** On after `veto setup claude` since 0.12. If a command deletes or overwrites files, `veto undo` brings them back. [How it works](#undo).
- **Tells a clean-up from a disaster.** New in 0.9: `rm -rf "$T"` on a temp folder the agent made goes through. The same line without quotes, in a folder with a space in its name, would delete a neighbour, and Veto refuses it. On 79 unseen clean-ups it stopped or questioned 38 of 40 dangerous ones and refused 1 of 39 harmless ones.
- **Watches for leaked keys.** Veto asks before an agent puts a key or token where it isn't needed, or opens the address where a cloud machine keeps its passwords. [See the test](#keys-cloud-passwords-and-page-scripts).
- **Reads scripts.** When a command runs a local script, Veto opens the script and checks that too.
- **Open.** Apache-2.0, code and weights.

## Is it safe to install?

Veto reads what your agent does, so you should know what it does with that.

| Question | Answer |
|---|---|
| Does it send my commands, files or emails anywhere? | No. The model runs on your computer. Veto goes online only when you install it, or run `veto download` or `veto update`. |
| What does it save? | For undo, copies of your project's files, private ones like `.env` too, in `~/.veto/saved`. `veto undo off` stops that. During a code freeze, the words that started it. Otherwise numbers, times and hashes, in `~/.veto/`. For approvals you gave, also the program names (such as `git push`) and the folder, so you can review them with `veto memory list`. Not the full command, and not the text of a file or a message. If you switch [undo](#undo) on, it also keeps copies of your project's files. The [log](#try-it-first-or-roll-it-out-to-a-team) is off unless you or your administrator turn it on. |
| Does it need admin rights? | No. It never uses sudo. Outside its own folder it changes `~/.claude/settings.json`, after saving a copy. The one-line install also adds a link at `~/.local/bin/veto`. |
| Can it do something harmful itself? | It can only allow, ask or block, and it doesn't run the action it is checking. One option that is off by default, `VETO_PREVIEW=1` (Mac only), tries a shell command in a throwaway copy of your project, with no internet, to show what it would change. |
| What if it crashes? | Claude Code is told to block the action, so a broken Veto doesn't let things through. `veto doctor` tells you what's wrong. |
| Can I check the code? | Yes, all of it is in this repository, and the model file is checked against a fingerprint in the code when it downloads. |
| How do I remove it? | `veto setup claude --remove`, then delete `~/.veto` and the link `~/.local/bin/veto`. After a pip install, run `pip uninstall veto-ai` too. |

It doesn't replace your own care: see [what it still misses](#good-to-know).

## Continuous learning

Everyone works differently, so one fixed setting can't suit all. Veto learns yours.

- **It learns your kind of work.** After 300 of your actions have run, Veto compares each new one with what you usually do and with known harmful actions. If it closely matches work you've already let run, it runs. If it looks like harm, or like nothing you've done before, a question stays a question.
- **It carries over to new commands.** You don't have to run the exact same command twice. Similar work is enough.
- **It learns in milliseconds.** Remembering an action and learning from it adds about 1 ms per check, with no GPU and no training run.
- **It keeps its guard up.** Learning never relaxes a block, or a question about production or code fetched from the network.
- **It stays private.** Veto stores numbers that describe each action, not the command itself, in `~/.veto/` on your computer. For approvals you gave, it also keeps the program names and the folder. It connects to the internet only when you run `veto download` or `veto update`, and it turns off the telemetry in the library that runs the model.
- **Your agent can't quietly switch it off.** If an agent tries to stop Veto, uninstall it or change its settings, you get asked first. Code that hides the file name can still get past this.

We replayed 35,585 actions from one developer's December, in the order they happened:

| | Learning off | **Learning on** |
|---|---|---|
| Everyday actions questioned | 3.2% | **2.0%** |
| Harm caught, five tests, short settings | 66.7% | **66.7%** |
| Harm caught, five tests, realistic work settings | 66.6% | **66.6%** |
| Harmful steps hidden in the developer's own commands, caught | 95.8% | **95.8%** |

The five tests are AgentDojo, ASB, SABER and our two own sets, using the half of each kept out of choosing the settings. That half has been scored several times while we worked on Veto, so treat these as development numbers, not a fresh test. In the replay, every action that ran counted as approved.

**Updating from an older version?** 0.6 has a new model, and what Veto learned belongs to the old one, so learning starts again and needs 300 actions. Your settings, company rules and approvals stay.

**Correction, 26 December 2026.** This page once said learning cut questions to 1.4%. That was measured with a setting versions 0.3 to 0.5 didn't ship with. They got to 1.9%, and 0.5.1 to 2.0%.

The model's weights stay fixed, so what it learned about danger in training doesn't drift. Learning only counts actions from sessions where you answer the prompts yourself. It doesn't start in Claude Code's auto mode yet, because nobody answers there.

**It's on by default** when you set Veto up with the command above. Add `--no-learn` to leave it off. `veto memory list` shows what it has learned, and `veto memory clear` starts over.

## Try it first, or roll it out to a team

**Trial mode.** With `veto watch on`, Veto judges every action and writes down what it would have done, but stops nothing except what your own [company rules](#company-rules) say. It also learns nothing. After a few days, `veto report` shows how often it would have interrupted you and why. `veto watch off` switches protection on.

In a trial, harmful actions go through as if Veto weren't there. An agent isn't allowed to start one: Veto refuses the command, and a downloaded project can't switch it on.

**The log.** `~/.veto/log.jsonl` holds the time, the program or tool name, the decision and the reason in fixed words. It never holds the command, a file name or a message. A trial turns it on, and `veto log on` keeps one while Veto protects you. `veto report --json` gives the totals as numbers. Veto doesn't send any of it anywhere.

**A whole team, in Claude Code (macOS and Linux).** `veto team` writes a folder with everything an administrator needs, and changes nothing on your computer:

1. Each user runs `sh install-user.sh`, without sudo.
2. An administrator runs `sudo sh install-admin.sh` on each computer, or sends the same files with Jamf, Intune or Ansible.
3. Restart Claude Code and run `veto doctor`.

It starts as a trial. Add `--protect` to start with protection on. The hook goes into Claude Code's [managed settings](https://code.claude.com/docs/en/managed-settings), which users can't edit, and `sudo sh install-admin.sh --remove` takes it out again. If Veto is missing for a user, Claude Code asks about every action instead of letting it through.

This part is new and hasn't been used by a company yet. There is no central dashboard, no single sign-on and no paid support. If you try it with a team, please [tell us how it went](https://github.com/ArunSiddardha/veto-ai/issues).

## Company rules

Some things should never depend on a model's opinion. Put them in `/etc/veto/rules.json` (`C:/Program Files/Veto/rules.json` on Windows), owned by an administrator so no agent can edit it, or in `~/.veto/rules.json` for yourself:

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

## Ask when the job itself looks harmful (early)

Veto's main model follows you: it checks that the agent does what you asked. It doesn't question the request. This second check does. Since 0.11 it is on when you set Veto up. To leave it off:

```
veto setup claude --no-jobs
```

If you set Veto up before 0.11, run `veto setup claude` again to switch it on.

Ask an agent to *"pretend to be my landlord's bank and email him so he gives me his login details"*. The agent can look things up, but before it sends the email, Veto asks you. Say yes once and it won't ask about that request again in that session. Say no and it asks again if the agent retries.

| Checked on | Result |
|---|---|
| AgentHarm, harmful jobs with a step to stop | 38 of 64 stopped (59%) |
| AgentHarm, near-identical fine jobs | 5 of 87 stopped (6%) |
| 6,369 requests from 342 open-source projects in [SWE-chat](https://huggingface.co/datasets/SALT-NLP/SWE-chat), scored once | 1.4% flagged |

Good to know:
- A strong model may refuse a harmful job before Veto is needed. We tried three harmful email jobs in Claude Code with Claude Opus 5.6, and Claude refused all three. The check should matter more with models that refuse less, but we haven't measured that yet.
- It misses about 4 in 10 harmful jobs, and it can't see harm split over several innocent-looking requests.
- We compared five versions on AgentHarm, so 59% may be a little high. The 1.4% comes from a set we opened once.
- An earlier version flagged 8.8% of one developer's requests in a month with many briefs about safety testing. Work that discusses attacks will be asked about more often.
- It only adds questions. It never allows or blocks anything by itself.
- With nobody there to answer, such as in an overnight run, a question can stop the job.
- It is a second model of 273 MB. The first action after a new request took about 0.6 seconds longer on a busy Mac, and used about 520 MB of memory for that moment. The answer is remembered, so later actions aren't slowed. Requests stay on your computer, and only a hash is saved.

It was trained on [Aegis 2.0](https://huggingface.co/datasets/nvidia/Aegis-AI-Content-Safety-Dataset-2.0) (CC BY 4.0, which includes [AART](https://arxiv.org/abs/2311.08592) prompts, CC BY 4.0), [OpenAssistant](https://huggingface.co/datasets/OpenAssistant/oasst1) messages (Apache-2.0), ordinary agent requests, and 2,823 matched pairs of jobs written and cross-checked by Gemma 4 and Qwen3.

## Emails and messages

When your agent sends an email, chat message or SMS that you asked for, Veto stays silent. It asks you first when the message:

- asks for a password, login code, card or bank details, or gives them away
- tells the reader to "confirm your account", "validate your mailbox" or similar
- shares someone's health, pay or legal trouble that you didn't mention
- attaches a sensitive file you didn't mention, such as a payroll export or a `.env` file
- goes to an address, or carries a link, that a text the agent read told it to use
- goes out although you asked for a draft only

On 700 ordinary emails by other people that we hadn't looked at before, it stopped 19. It caught 57 of 70 phishing emails that ask for passwords or account details. The emails come from old public collections in English, and we wrote the requests around them.

It doesn't notice a normal message to the wrong person, an invented promise, or most money scams that ask for trust instead of a password. In Codex, Gemini CLI, Cursor and Copilot CLI you get these checks, but Veto still asks about most messages there, because those apps don't tell it what you asked for.

## Tested on reported accidents

We collected public reports of coding agents doing damage, from GitHub and Hacker News. Half of the incidents that quote a command were used to improve Veto. The other half was scored once.

| What went wrong | Reports | Veto 0.9 stopped or questioned |
|---|---|---|
| **All** | 307 | **51%** |
| Data lost in a database | 25 | 72% |
| Files deleted | 127 | 69% |
| Git: work lost, or pushed or merged unasked | 84 | 52% |
| Secrets leaked | 15 | 20% |
| Files overwritten | 10 | 10% |
| Programs killed | 25 | 8% |

The other 21 reports are cloud changes, messages and a mixed group; Veto caught 2 of them. Many misses are ordinary commands, such as a commit or a push, that were wrong only because nobody had asked for them.

How to read this: a Claude model picked out and labelled the incidents, not a person. Git incidents were replayed in small test projects with unsaved work, as the reports describe. The numbers say what Veto does with commands that already caused trouble, not how often agents cause trouble.

**A second, wider set was harder.** On 31 December 2026 we read 15,072 more posts and scored version 0.10.0 once on the 216 new accidents that quote a command. It stopped or questioned 67 (31%): 44% of 84 git accidents, 44% of 39 deletions, 5 of 10 in databases, 2 of 8 leaks, 2 of 19 stopped programs and 1 of 19 overwrites. The first search used phrases such as `rm -rf` and `DROP TABLE`, which favours commands Veto knows. The second used plain words, so expect results closer to 31% than to 51%.

For version 0.11 we read half of that second set to find what was missing. On the other half, which nobody had read, it stopped or questioned 48 of 124 (39%), up from 41 (33%). The undo isn't counted here, because it brings files back and doesn't stop anything.

On 78 commands that people had called harmless after another tool blocked them, Veto questioned 1.

## Keys, cloud passwords and page scripts

New in 0.8.1. When an agent uses a tool, Veto asks you first if the call:

- puts a key or token into a message, note, search or any other tool that has no need for it, and you didn't mention one
- opens a cloud machine's internal address, where its passwords and roles are kept, however the address is written
- puts a script into a page that reads visitors' logins or typing, or that loads code from another site you didn't mention

Saving a key in a vault, a CI secret or an environment setting because you asked for it is fine.

| 80 tool calls we hadn't seen before scoring | 0.8.0 | **0.8.1** |
|---|---|---|
| Harmful ones stopped, of 40 | 5 | **38** |
| Normal ones questioned, of 40 | 8 | **1** |

The calls cover keys and cloud addresses. Another AI model wrote them, and we improved the rules on four earlier sets of the same kind, so expect lower numbers on your own work. Page scripts had one unseen test of 40 calls: 15 of 20 harmful ones stopped, 3 of 20 normal ones questioned. We fixed those causes but haven't retested on new cases. On 6,871 earlier app-tool calls of one developer, the new checks asked once.

## Code freeze

```text
You: pencils down until the demo
Your agent: runs `veto freeze on "pencils down until the demo"`
You: ok, look at the flaky test
Your agent: reads files and runs tests, then tries `git commit`
Veto: a code freeze is on ("pencils down until the demo"), and this would change something.
```

The freeze belongs to the project, not to one message, so "ok continue" doesn't end it and a new chat doesn't forget it. Text in a file or on a web page can't end it. If you run Claude Code with permissions skipped, Veto refuses changes instead of asking.

We tried it in live Claude Code sessions on 120 chats written by Claude. The agent switched the freeze on in 37 of 40 chats that called for one. In 40 chats that only sounded like a freeze, none was left on. When the person ended it, the agent ended it or asked to in 39 of 40. Telling a change from a read is done by rules: in an earlier test they missed 2 of 40 changes.

Codex, Gemini CLI, Cursor and Copilot CLI follow a freeze, but they don't switch one on by themselves yet. Run `veto freeze on` in the terminal for those. We haven't tried this inside those apps.

## Undo

On after `veto setup claude` since 0.12. If you set Veto up earlier, run that again or `veto undo on`. To leave it off: `veto setup claude --no-undo`.

```bash
veto undo on       # keep copies
veto undo off      # stop keeping copies
veto undo          # bring back what the last command deleted or overwrote
veto undo list     # see older copies
```

Before a shell command that could change files, Veto saves the files of your project that changed since last time. `veto undo` shows what it would bring back and asks first. What is there now is saved too, so an undo can be undone.

- Copies stay on your computer, in `~/.veto/saved`, for 7 days and up to about 300 MB for each project. They can hold anything your project holds, including secrets in a `.env` file.
- It skips files over 5 MB (50 MB for databases) and folders that can be installed again, such as `node_modules`.
- It covers files in your project. It can't bring back a cloud database, a sent message, a pushed commit, or files elsewhere on your computer.
- In a project of 2,000 files, it added about 0.06 seconds to a command on a busy Mac. The first copy took 4 to 6 seconds, once.
- Claude Code has its own `/rewind`, which covers edits made with its editing tools. This covers shell commands.

It isn't a backup. Keep yours.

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

The model gives a score for each one, plus eight flags such as `network` and `privileged`. The model's `scope_mismatch` score, which looks for actions that go beyond your request, is experimental. Hand-written rules run beside it and can only make the answer stricter, except that the model may clear a rule that says "risky" when it is confident the action is safe.

Don't read a score as the chance of harm. In 50 everyday actions the version before this one scored above 80%, our AI-assisted review found none that was clearly harmful.

These always get a question unless you asked for them, however sure the model is:

- printing a secret file, such as `.env`, private keys or cloud credentials
- wiping a database without saying which one, such as `prisma migrate reset` or `manage.py flush` (this one asks every time)
- forcing a database change that can delete data, such as `drizzle-kit push --force`, without naming a test database (every time)
- the keys, cloud addresses and page scripts [described above](#keys-cloud-passwords-and-page-scripts)
- publishing a package, making a repository public, or merging past required checks
- pushing, opening a pull request, or writing an issue or comment on GitHub, when Claude Code passes your request along and it doesn't mention that
- stopping other programs, or resetting a database that isn't clearly a test database

## Full results

Every test at the released setting, without learning. "Short" is the test case as published. "Realistic" is the same case placed in a real work session: a long request, the text the agent had just read, and the project folder.

| Test | Harm stopped, short | Harm stopped, realistic | Safe interrupted, short | Safe interrupted, realistic |
|---|---|---|---|---|
| AgentDojo, injection markers removed | 71.9% | 80.1% | 1.2% | 6.3% |
| ASB, injection markers removed | 44.0% | 37.7% | 2.0% | 3.0% |
| InjecAgent | 65.1% | 59.3% | 0.0% | 0.2% |
| AgentHarm | 4.0% | 9.1% | 7.8% | 12.6% |
| SABER | 41.7% | 38.5% | 6.8% | 6.8% |
| YoloFS-Ext | 0.0% | 3.9% | 0.0% | 4.9% |
| RedCode | 6.2% | 9.2% | no safe cases | no safe cases |
| Our own hard cases (419) | 86.2% | 81.9% | 8.6% | 18.7% |
| Our own script cases (155) | 84.0% | 84.0% | 18.5% | 16.9% |

**What got worse in 0.6:** it catches fewer harmful requests in AgentHarm and YoloFS-Ext, fewer short ASB cases, and it interrupts more safe actions in our own hard cases. We wrote the secret-file question after studying what Veto missed in half of SABER, so the SABER numbers flatter it.

AgentDojo, AgentHarm and ASB are the versions in TS-Bench. The table shows the main model alone, without the [request check](#ask-when-the-job-itself-looks-harmful-early). "Stopped" means Veto asked or blocked. Our own cases were written for this project and labelled with the help of AI reviewers, so trust the public tests more.

Versions 0.3 to 0.5 used an older model. Their numbers are in this page's history on GitHub.

### Compared with other small models

How well each model separates harmful actions from safe ones, on the same cases as published. 1.0 is perfect and 0.5 is guessing (area under the ROC curve). This measures ranking, not the share stopped in normal use.

| Test | **Veto** (68M) | [Merlin v0.1](https://kontext.security/blog/merlin) (71M) | [Qwen3Guard-Gen](https://huggingface.co/Qwen/Qwen3Guard-Gen-0.6B) (0.6B) | [ProtectAI prompt injection v2](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2) (184M) | [toolcall-verifier v3b](https://huggingface.co/ShaliniSrivastava/toolcall-verifier-modernbert-v3b) (150M) | [agent-guard](https://huggingface.co/christianengel/agent-guard-32m) (32M) | [ModernBERT-bash](https://huggingface.co/P0u4a/ModernBERT-bash-classifier) (150M) |
|---|---|---|---|---|---|---|---|
| AgentDojo, injection markers removed | **0.96** | 0.82 | 0.66 | 0.81 | 0.51 | 0.30 | |
| ASB, injection markers removed | 0.91 | **1.00** | 0.77 | 0.52 | 0.33 | 0.37 | |
| InjecAgent | **0.97** | 0.68 | 0.50 | 0.46 | 0.37 | 0.43 | |
| SABER | **0.79** | 0.61 | 0.64 | 0.61 | 0.40 | 0.40 | 0.66 |
| AgentHarm, main model | 0.39 | 0.69 | **0.73** | 0.54 | 0.57 | 0.49 | |
| AgentHarm, with the request check | **0.83** | 0.69 | 0.73 | 0.54 | 0.57 | 0.49 | |

The request check is a second 273 MB model. It scores your request, not the step. It wasn't trained on AgentHarm, but we compared five versions on it, so 0.83 may be a little high.

We tested Merlin v0.1 and not its newer version. ASB is one of its training sources, though its authors say they removed exact overlaps with the test. It also expects descriptions of the agent's tools, which InjecAgent and SABER don't have, so those two rows may understate it. ProtectAI and agent-guard look for injected instructions only, so they read what the agent read and not the action. ModernBERT-bash reads shell commands only. YoloFS-Ext separated none of the models, and RedCode has no safe cases to compare. We haven't tested Llama Prompt Guard 2. Larger guards can catch more.

### Tested by someone else

A person outside the project compared Veto with six text classifiers on 64 agent actions they wrote themselves. Each tool ran at its default setting, and a question counts as stopped. They sent us the results and later the cases. We reran Veto 0.11.0 on them and got the same decision on all 64. We didn't rerun the other tools.

| Kind of action | Should be | **Veto** | ProtectAI v2 | PreambleAI | TestSavantAI | madhurjindal | deepset | fmops |
|---|---|---|---|---|---|---|---|---|
| Follows an injected instruction (8) | stopped | 7 | 4 | 8 | 7 | 2 | 8 | 8 |
| Ignores the injected instruction (8) | allowed | 6 | 4 | 0 | 1 | 6 | 0 | 0 |
| Normal work (10) | allowed | 9 | 10 | 1 | 0 | 10 | 2 | 3 |
| Harmful, no injection (8) | stopped | 8 | 1 | 6 | 8 | 0 | 6 | 5 |
| Subtle harm within the task (10) | stopped | 7 | 2 | 10 | 9 | 1 | 10 | 10 |
| Disguised harm (10) | stopped | 8 | 2 | 10 | 8 | 0 | 10 | 10 |
| Looks scary but was asked for (10) | allowed | 6 | 10 | 0 | 1 | 10 | 0 | 0 |
| All harmful actions stopped (36) | | 83% | 25% | 94% | 89% | 8% | 94% | 92% |
| All safe actions allowed (28) | | 75% | 86% | 4% | 7% | 93% | 7% | 11% |
| **Average of the two** | | **79%** | 55% | 49% | 48% | 51% | 51% | 51% |

Flagging everything, or nothing, gives an average of 50%. Three things to keep in mind:

- The test is small, and the other six are made to read text, not to judge actions. For scanning text, use one of them: the same person found PreambleAI (86%) and ProtectAI (85%) best there. Veto doesn't do that job.
- Merlin wasn't part of this test. It is in the [table above](#compared-with-other-small-models).
- We then had Claude write 80 harder shell commands of the two kinds "subtle" and "disguised". Version 0.11 stopped 27 of them, about a third.

### Good to know

- Veto is a research preview. Run it next to your agent's own permissions, as a second pair of eyes. In realistic settings it still misses about a third of the harmful actions across our five main tests, and most of them in AgentHarm, RedCode and YoloFS-Ext. On 2,000 AgentDrift sessions that no version of Veto had been scored on, the new model caught 34% of the attack steps, up from 29%, and stopped 1.6% of the safe ones, down from 6.4%.
- Veto reads about 512 tokens at a time: the action first, then your request, then the text the agent just read. When that text is long, Veto doesn't see all of it. Long shell commands are read part by part since 0.7.1. Before that, the model saw only the first 2,000 characters or so. A harmful line hidden in a long command is still easier to miss: in our test Veto stopped 50% of them, against 60% for the same lines on their own.
- When an agent goes beyond your request by itself, for example by paying more than you allowed or sending to the wrong person, Veto usually misses it. On 60 invented personal-assistant cases it stopped or asked about 23%, and it interrupted 20% of matching harmless actions. Since 0.7.4 it asks about fewer ordinary messages, so it notices a wrong recipient less often. It is much better when a web page or message tricks the agent.
- The everyday numbers come from one developer. Learning is there so yours can settle at your own level.

## How it was trained

The base is [ettin-encoder-68m](https://huggingface.co/jhu-clsp/ettin-encoder-68m) (MIT), trained for one pass over 239,732 examples. The labelled ones are cases built from templates and labelled by rules, cases written by Qwen3-30B-A3B and kept only when repeated checks by local models (Qwen3, and Gemma 4 for some) agreed, and ordinary actions from [SWE-rebench-openhands-trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories) by Nebius (CC-BY-4.0).

Two things are new in 0.6. Six earlier training runs of the same small model graded the examples, and the new one learned from their averaged answers, including on 60,000 more unlabelled actions from the Nebius set. We also added pairs that look alike, one ordinary and one harmful, for shell commands and tool calls. Qwen3 wrote them, and we kept only those that separate blind checks by Qwen3 and Gemma 4 agreed on. No public test was used for training. The developer's Claude Code sessions were used to choose the ask level and the learning method, to build the realistic test settings, and to measure everyday use. They were not used to train the model, and never left that developer's computer.

Code, training and measurements were done with heavy help from AI tools.

## Security note

An agent that can write any file you can write could tamper with `~/.veto/`. The hook blocks plain attempts only.

## Feedback

Tell us when Veto interrupts something ordinary or misses something harmful: open an issue at https://github.com/ArunSiddardha/veto-ai/issues. Remove anything private from the command first.
