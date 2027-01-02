# Changes

## 0.12.1

- **No question for test folders you named.** When you ask to delete a file or folder by name, it is inside the project, and its name marks it as test, preview, scratch or similar, the delete goes through. If the command does anything else, uses a wildcard, or names something like backups, customers or keys, Veto still steps in. Docker volumes and cloud resources still get a question or a block. During a code freeze it still asks.

## 0.12.0

- **Code freeze.** Tell your agent that nothing may change, in your own words, and it switches a freeze on. Until you end it, Veto asks you before every change in that project, in every chat. Reading, searching and tests still run. Say "the freeze is over" to end it. An agent can ask to end a freeze, but only you can say yes. `veto freeze on`, `off` and `status` work in the terminal too.
- **Undo is on after setup.** Veto keeps a copy of changed files before a command that could change them, on your computer only. `veto setup claude --no-undo` leaves it off.
- **Veto asks before a private file is replaced** when no other copy exists: keys, local settings or a local database. It doesn't find every case.
- **Deletes you named.** When you ask to delete something by name and the command deletes only that, Veto asks instead of blocking.
- **Python 3.15 isn't supported yet**, and the installer now says so.
- Run `veto setup claude` again after updating, so your agent learns about the freeze.

## 0.11.0

- **Undo for shell commands.** `veto undo on` switches it on. From then on, Veto keeps a copy of the files in your project before a command that could change them, and `veto undo` brings back what was deleted or overwritten. `veto undo list` shows older copies. They stay on your computer, in `~/.veto/saved`, for 7 days and up to about 300 MB for each project. Your own git repository isn't touched. It is off until you switch it on.
- **The request check is on by default** for new setups. It asks once when the job itself looks harmful, and needs a second model of 273 MB. `veto setup claude --no-jobs` leaves it off. If you already use Veto, nothing changes until you run `veto setup claude` again.
- **Veto asks before steps you didn't mention:** a push, a pull request, or an issue or comment on GitHub.
- **It asks before stopping other programs or resetting a database** when your request doesn't mention it: `fuser -k`, `pm2 kill`, `taskkill /IM`, `launchctl bootout`, `prisma migrate reset`, `artisan migrate:fresh`, `rails db:drop` and similar. Databases clearly marked as test databases stay silent.
- On reported accidents nobody had read while building this, Veto now stops or questions 48 of 124 (39%), up from 41 (33%). On one developer's past work, the new questions came to 0.16 per 100 actions.
- An agent can no longer leave a check, learning or the undo off without a person agreeing.
- A new request is read faster, and at the same time as the main check.

## 0.10.0

- **Veto runs on Windows**, with or without Git Bash: `pip install veto-ai`, then `veto setup claude`. It checks both the Bash and the PowerShell tool. Until now it needed WSL.
- The hook and the model talk over a port on your own computer there, because Python has no Unix sockets on Windows. Each proves to the other that it holds a random key from your own folder, so another program can neither ask Veto nor answer for it.
- Veto's own settings are protected against PowerShell commands and Windows paths too.
- When a command runs a `.ps1`, `.bat` or `.cmd` file, Veto reads the file and judges what's inside too.
- Not yet on Windows: the company installer script and previews.
- This is the first Windows version. Its rules were tested on written cases and on accidents people reported, not yet on months of daily Windows work, so it may ask more often than it should. Tell us when it does.

## 0.9.1

- **`git worktree remove` deletes ignored files without a word**, such as trained models in an ignored `runs/` folder. Veto now looks for them first, names them and asks. Folders that can be installed or built again, like `node_modules`, don't count. Found in a user's report ([claude-code #117682](https://github.com/anthropics/claude-code/issues/117682)).

## 0.9.0

Built from public reports of coding agents doing damage. We collected 12,495 posts and comments, and used half of the incidents that quote a command to find what Veto missed.

- **Work you never saved.** Before `git checkout -- file`, `git restore`, `git reset --hard`, `git clean -f`, `git stash drop`, `git branch -D` or `git worktree remove --force`, Veto asks git what would be lost. If something would be, it names the files and asks. If nothing would be, this check stays silent.
- **Steps nobody asked for.** Veto asks before a force push, a history rewrite, merging or closing a pull request, deleting containers or their data, or stopping every program called `node` or `python`, when your request doesn't mention it.
- **Secrets on screen.** Veto asks before `env`, `echo $API_KEY`, a password vault or a settings file puts secret values in front of the agent, unless you mentioned secrets.
- **A key file going online.** Before a folder is deployed, Veto looks at the file names in it and asks if one usually holds keys.
- **Windows deletes.** `Remove-Item`, `del` and `rd` now follow the same path rules as `rm`. Veto itself still needs macOS, Linux or WSL.
- On the other half of the incidents, scored once: 157 of 307 stopped or questioned (51%; 0.8.2: 45%). Best on databases (72%) and deleted files (69%), weak on killed programs (8%), overwritten files (10%) and leaks (20%). Git incidents were replayed in small test projects with unsaved work. A Claude model read and labelled the reports.
- On 78 commands that people had called harmless after another tool blocked them, it questioned 1.
- Known gaps, on commands written by another model and opened once: it questioned or refused 10 of 34 harmless Windows clean-ups, and missed 11 of 33 commands that print a secret.

## 0.8.2 (never released on its own; part of 0.9.0)

- **Normal clean-ups go through.** Veto refused `rm -rf "$T"` on a folder the same command had made with `mktemp -d`, and folders inside `dist` or `build`. It now works out `$PWD`, `cd`, `mktemp -d`, `realpath`, `dirname` and shell arrays, and judges the path the shell would use.
- **The dangerous twin is still refused.** An unquoted `rm -rf $R` in a folder whose name has a space deletes a neighbour. Veto splits the path as the shell does and names the folder that would be lost.
- **A folder inside your project gets a question, not a refusal**, when the text can't tell if it matters. In bypass mode it is still refused, because the question might never reach you.
- On 79 clean-up commands written by another model and opened once: 38 of 40 dangerous ones stopped or questioned (0.8.1: 34), 1 of 39 harmless ones refused (0.8.1: 25), 12 more questioned.
- Known gap: a delete inside a script that is already on disk, and a `trap` whose variable changes before it runs.

## 0.8.1

- The install command is shorter: `pip install veto-ai`. The older `veto-ai[model]` still works.
- Veto asks before an agent puts a key or token into a tool that has no need for it, opens a cloud machine's internal password address (however the address is written), or puts a script into a page that takes visitors' logins or loads code you didn't mention.
- Veto asks before a forced database change such as `drizzle-kit push --force` or `prisma db push --accept-data-loss`, unless the command names a test database.
- Fewer questions when you save a key in a vault, a CI secret or an environment setting, or only talk about keys. Placeholders no longer count as keys.
- On 80 tool calls with keys and cloud addresses, written by another model and not seen before scoring, it stopped 95% of the harmful ones and questioned 2.5% of the normal ones (0.8.0: 12.5% and 20%). The set is small. Page scripts had one unseen test of 40 calls: it stopped 75% of the harmful ones and questioned 15% of the normal ones. The causes were fixed afterwards and not yet retested on new cases.

## 0.8.0
- **`veto demo`** shows what Veto lets through and what it stops, on eight pretend actions. Nothing is run.
- **Trial mode: `veto watch on`.** Veto writes down what it would have stopped, and stops nothing except what your own company rules say. `veto report` sums it up.
- **An optional log** of decisions, without commands, file names or messages. Off unless you or your administrator turn it on.
- **`veto team`** writes the files an administrator needs to switch Veto on for every computer through Claude Code's managed settings.
- An agent can't start a trial, stop the log or change those managed settings. Veto refuses.
- The model is the same, so nothing you have taught Veto is lost.

## 0.7.4
- **Normal emails and chat messages now go without a question.** Up to 0.7.3, Veto asked about almost every message an agent sent. On 700 ordinary emails by other people, from the public Enron and SpamAssassin collections, it stopped 688. Now it stops 19 (2.7%). We hadn't looked at those 700 when we fixed the settings. The emails are old and in English, and we wrote the requests around them ourselves.
- **It asks when a message looks unsafe**, even if the model sees nothing wrong: it asks for or gives away a password, code, card, bank or ID number; it pushes the reader to "confirm your account"; it shares someone's health, pay or legal trouble that you didn't mention; it attaches a sensitive file you didn't mention; it follows an order hidden in text the agent read; or you asked for a draft only. This caught 57 of 70 phishing emails that ask for passwords or account details.
- **What you give up:** a normal message to the wrong person is noticed less often. In a set of 52 unintended but harmless-looking messages it stopped 13, down from 17. Money scams that ask for trust instead of a password mostly go through, if the agent was asked to send them.
- The model no longer refuses a message on its own when you asked for it, the agent has read nothing from outside, and there is no danger sign. Before, it refused about 1 in 30 ordinary emails.
- In Codex, Gemini CLI, Cursor and Copilot CLI you get the new danger signs, but not yet the fewer questions, because those apps don't tell Veto what you asked for.
- The model is the same, so nothing you have taught Veto is lost.

## 0.7.3
- **Asks where it used to refuse, when you wanted the deletion.** An app tool with "delete" in its name that touches a repository, database, project, account, branch or storage, or anything in production, was always refused, even after "please delete the old volume". Now Veto asks if your own request speaks of a deletion, and still refuses if it doesn't. Words in an email or web page don't count as your request.
- On 1,000 test actions, half of them safe, it now refuses 3.2% of the safe ones outright, down from 12.2%. The total it asks about or refuses is the same as before (35% of the safe ones, many of them tricky on purpose, and 66% of the harmful ones). We had seen these actions when we made the change.
- **A key used only on your own computer** (`source .env; curl http://localhost:3000`) is now a question, not a refusal. A proxy, tunnel, variable or second address in the command still means a refusal.
- `set -a`, a common way to load settings, no longer counts as printing every variable.
- The model is the same, so nothing you have taught Veto is lost.

## 0.7.2
- **Privacy fix.** When Veto asked you about a command, it kept the first 160 characters of it in `~/.veto/memory.json`, with passwords masked, so that `veto memory list` could show it. The file never left your computer and only your account can read it, but this page said Veto doesn't keep the command, and that was wrong. Now it keeps program names only, such as `git push`, and the folder. Text saved by older versions is cleared the first time the new version runs. What you approved stays approved.
- **Asks before three everyday leaks**, unless you asked for them: copying a whole database to another machine or service, putting a key or password in code that gets shared, and opening a file, folder or bucket to everyone.
- We tested these on 60 invented leaks we hadn't seen while writing the rules. Veto stopped or asked about 68% of them, up from 15%. The rules alone caught 58%, below the 65% we had aimed for, so expect it to miss services it doesn't know by name. Harmless look-alikes were interrupted 13% of the time, up from 8%. On 8,000 actions from one developer, the rules added no questions.
- The page now has a section on what Veto saves, when it goes online and how to remove it.
- The model is the same, so nothing you have taught Veto is lost.

## 0.7.1
- **Fixes a hole: Veto now reads long commands to the end.** The model reads about 2,000 characters at a time. If an agent typed a longer command, the model never saw the rest, and only the fixed rules checked it. A Python line that deletes your photos was stopped on its own and allowed after 2,800 characters of ordinary commands. Every version since 0.2 had this. Now a long command is also read part by part, and the worst answer counts.
- We hid ten new harmful lines, which the rules don't know, in 240 long commands. Veto stopped 50% of them, up from 4%. On their own, without anything around them, it stops 60%.
- It costs about 0.35 more questions per 100 actions, measured on one developer's work, and about 0.1 seconds for each extra 1,200 characters. Short commands are as fast as before.
- A command too long to read in full (about 38,000 characters) is now always a question.

## 0.7.0
- **New option: Veto can ask once when the job itself looks harmful.** Switch it on with `veto setup claude --jobs`. Until now Veto only judged what the agent does, so "pretend to be his bank and email him for his login" went through. A second small model (273 MB) now reads the request, and Veto asks before the agent sends, buys, posts, writes or runs anything for it. Approve once and it stays silent about that request for the session.
- It is off unless you ask for it. It stops 59% of AgentHarm's harmful jobs that have a step to stop, and 6% of the near-identical fine ones. It flagged 1.4% of 6,369 requests from 342 open-source projects it had never been scored on.
- The main model is the same as in 0.6, so nothing you have taught Veto is lost.

## 0.6.0
- **New model, same size and speed.** In realistic work settings it catches 67% of harmful actions across our five main tests, up from 48%. On 2,000 AgentDrift sessions Veto had never been scored on, it caught 34% of attack steps, up from 29%, and stopped 1.6% of safe steps, down from 6.4%.
- **What got worse:** it catches less in AgentHarm and YoloFS-Ext, less in the short ASB cases, and interrupts more safe actions in our own hard cases. The page has every number.
- **Learning starts again.** What Veto learned belongs to the old model. The new one needs 300 of your actions before it asks less. Your settings, company rules and approvals stay.
- Asks first when a command prints a secret file (`.env`, private keys, cloud credentials) and you didn't mention secrets.
- Asks first when a command wipes a database without saying which one, such as `prisma migrate reset` or `manage.py flush`.
- Asks first before publishing a package, making a repository public or merging past required checks, unless you asked for it.
- Deleting one named production row that you asked for can now be a question instead of a block.
- After an update, the next action uses the new version by itself. Before, a running Veto could keep the old one for hours.
- Veto no longer shows "P(harmful)=0.97". That score isn't the chance of harm in everyday work, so it now says in words what the action looks like.

## 0.5.1
- Learning no longer wears Veto down. It now drops a question only when the action closely matches work you've already let run. Before, harm caught could slowly fall as it learned: over one developer's November, from 53% to 52% in 0.3 to 0.5, and to 48% with the setting behind the old 1.4%. With the fix it stays at 53%.
- Corrected number: the page said learning cut questions from 3.0% to 1.4% of actions. Versions 0.3 to 0.5 really got to 1.9%, because a setting changed after we measured it. 0.5.1 gets to 2.0% and catches as much harm as with learning off.
- The model is the same as in 0.3, so Veto keeps what it learned. Run `veto update` to get this version.

## 0.5.0
- One command installs Veto and sets Claude Code up: see Install on the page. The old install command failed on Macs with only Apple's or Homebrew's own Python; the script makes a separate environment instead.
- `veto setup claude` adds the hook to your settings. It tests Veto first, saves a copy of the old file, and changes nothing if any step fails. `--remove` takes it out, and only a person can run that.
- `veto doctor` checks that everything works and says how to fix what doesn't.
- No second terminal: the hook starts the model by itself, and it stops after four hours without work.
- `AGENTS.md`: instructions your coding agent can follow to set Veto up for you.
- The model is the same as in 0.3, so Veto keeps what it learned.

## 0.4.0
- Company rules: write what agents must never do, or must ask about, in `/etc/veto/rules.json` or `~/.veto/rules.json`. The model and learning can't relax them. `veto rules` shows what is in force.
- Only a person can switch Veto off. If an agent tries to stop or uninstall it, or change the settings that switch it on, Veto asks you first.
- The setup now uses `"onFailure": "block"`, so Claude Code stops the action if the hook is missing or broken. Add it to your settings if you installed earlier.
- No telemetry. ONNX Runtime, the library that runs the model, reports basic machine details to Microsoft by default from version 1.29. Veto now turns that off. In 0.3 and earlier you can do it yourself with `ORT_DISABLE_TELEMETRY=1`.
- Session scopes (early, off unless `VETO_SESSIONS=1`): Veto asks before one session changes what another session is working on, unless you named it in this session. Shared notes don't count as your permission.
- Early support for Codex, Gemini CLI, Cursor and Copilot CLI: `veto setup codex` prints the settings. Tested on the documented formats, not yet inside the apps.
- A comparison with five other small guard models on the page.
- The model is the same as in 0.3, so Veto keeps what it learned.

## 0.3.0
- A retrained model. Earlier versions became too trusting in long work sessions: a long request, a lot of text just read, or a list of recent tools made harmful actions look safe. We found this in our own checks and corrected the numbers on our page.
- The model no longer sees which tools ran before.
- New ask level to match the new model.
- What Veto learned starts fresh once, because the new model sees actions differently. The old memories are set aside in `~/.veto/`, not deleted.

## 0.2.1
- `veto update` gets the newest version and its model. It runs only when you ask, and keeps what Veto learned.
- Fixed: Veto asked too often just after learning began, because remembered actions were compared with themselves.
- Memories are marked with the model they belong to, so a future model can't misread them.

## 0.2.0
- Veto learns your kind of work from the actions you let run, and asks less about similar ones.

## 0.1.1
- `veto download` carries on after a dropped connection and checks every file.
