# Changes

## 0.2.1
- `veto update` gets the newest version and its model. It runs only when you ask, and keeps what Veto learned.
- Fixed: Veto asked too often just after learning began, because remembered actions were compared with themselves.
- Memories are marked with the model they belong to, so a future model can't misread them.

## 0.2.0
- Veto learns your kind of work from the actions you let run, and asks less about similar ones.

## 0.1.1
- `veto download` carries on after a dropped connection and checks every file.
