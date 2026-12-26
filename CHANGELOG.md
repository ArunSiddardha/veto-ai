# Changes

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
