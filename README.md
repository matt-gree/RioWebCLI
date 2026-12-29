# rio: Project Rio from the terminal

Manage Rio Web's game modes, communities, Gecko codes, tags and bans from a menu, or with direct commands that suit scripts and agents. Both run the same code.

## Install

Needs Python 3.11 or later.

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
```

That makes `.venv/bin/rio`. For tab completion of commands and game mode names in zsh, put `rio` on your `PATH` and add this to `~/.zshrc` (`bash` and `fish` work too):

```bash
eval "$(rio completion zsh)"
```

## Use

`rio` alone opens the menu, which takes over the window while it's open. Choose a game mode, a community, a Gecko code or a tag and it opens as a form: Enter changes the line you're on, `s` saves. Nothing is sent until you've seen the change and said yes. In a date, the up and down arrows move it a day at a time.

Lists show what's current: ended modes, communities running nothing, Gecko codes no current mode has, and tags a mode doesn't have turn up when you search or choose "Show … more".

Type to search a list, Enter to choose, Esc to go back, Ctrl-C to quit. Tags are searched by what they do as well as by name. When you quit, it lists what you changed and the commands that do the same.

Or name the command:

```bash
rio mode list
rio mode show "S13 Superstars Off"
rio tag list bunting
rio mode ladder "S13 Superstars Off" --top 10
rio mode update "S13 Superstars Off" --end 2027-03-01 --add-tag "No Bunting"
rio mode create "S14 Superstars Off" -c "Project Rio" --type season --start 2027-03-02 --end 2027-06-01 --copy-from "S13 Superstars Off"
```

Communities and their members:

```bash
rio community list
rio community show "Netplay Superstars"
rio community create "Night Owls" --access private --description "Late games"
rio community update "Night Owls" --join-code new
rio community member list "Night Owls"
rio community member add "Night Owls" Flatbread Nuche
rio community member make-admin "Night Owls" Flatbread
rio community member new-keys "Night Owls"
```

`rio community member --help` lists the rest: `approve`, `remove`, `ban`, `unban` and more.

Gecko codes, and putting them on a game mode:

```bash
rio code list clock
rio code show "Pitch Clock"
rio code text "Pitch Clock" > clock.txt
rio code create "Pitch Clock" -c "Netplay Superstars" --authors Nuche --description "Adds a pitch clock" --file clock.txt
rio code publish "Pitch Clock" --version fix --file clock.txt --notes "Stops during replays"
rio code publish "Pitch Clock" --version new --beta --file clock2.txt --notes "Counts down from 15"
rio mode update "S13 Superstars Off" --add-code "Pitch Clock@2"
```

`rio code --help` lists the rest: `release`, `retire`, `replace`, `adopt`, `give`, `played` and more.

Tags, the rules that modes are made of:

```bash
rio tag list draft
rio tag show "Draft Snake 1211"
rio tag create "Pitch Limit" -c "Netplay Superstars" --description "Pitchers come out after 90 pitches"
rio tag update "Pitch Limit" --description "Pitchers come out after 100 pitches"
```

For Rio's staff:

```bash
rio mod ban Flatbread
rio mod unban Flatbread
rio mod check Flatbread
rio mod banned
rio mod submit-game ~/Downloads/game.json
rio mod delete-game 4075106891
```

- **Banning and unbanning** ask for your Rio Web email and password each time, because Rio Web doesn't take an API key for them. So a script can't do them.
- **Submitting a game** adds its result to the ladder of the mode it was played in, without its stats. Rio Web refuses a game that was already uploaded, but not one that was already submitted this way.
- **Deleting a game** takes its stats with it and leaves the players' ratings as they are.

Everywhere:

- **Leave something out** and it asks for just that. After a command that asked, it prints the full command line that does the same.
- **Names** ignore case, spaces and punctuation, and IDs work too.
- **Every change** is shown before it's made and needs a yes. `--dry-run` only shows it.
- **Bigger changes** need a name typed instead: what can't be undone, a ban, and what changes how other people's games play, such as a Gecko code fix that goes live in current modes or a new wording for a rule they have.
- **Dates** are Eastern time: `2027-03-01`, `03-01-2027`, `today` or `+30d`. A mode can also end `never`.

### From a script or an agent

- `--json` prints JSON on stdout. A mode that never ends has `"end": null`. Errors are JSON on stderr: `{"error": {"message", "hint", "code"}}`.
- Without a terminal, or with `--no-input`, it never asks. Missing inputs are all named in one error.
- A change needs `--yes`, which also stands in for typing a name. Run it with `--dry-run --json` first to see what it would do: for a Gecko code, `game_modes` lists the modes it reaches, and for a tag, `current_modes`.
- Without `--json`, a list in a pipe is tab-separated.
- Exit codes: 0 done, 1 failed, 2 wrong usage, 3 not allowed or no key, 130 cancelled.

### API key

Reading needs no key. Changes do:

```bash
rio key create
```

That signs in with your Rio Web email and password and saves the key it makes. Your password isn't saved. If you already have a key, use `rio key set`. `RIO_API_KEY` overrides the saved key.

**The live site doesn't take API keys yet**, so for now give it your Rio Key instead, the one the Rio client signs you in with:

```bash
rio key set-rio-key
```

`rio` says when a server needs the other kind of key. Once the live site takes API keys, `rio key create` makes one and forgets your Rio Key. Only servers you save a Rio Key for are sent it. With one, banning doesn't ask you to sign in, and `rio mod banned` doesn't work, because the older server can't list them.

### Another server

Set `RIO_API_URL` to use a test server. Each server's key is saved separately, so a test server never gets your real one. `rio key show` says which server and key are in use.

## Change it

| File in `src/rio_cli/` | What it does |
|---|---|
| `modes.py`, `communities.py`, `members.py`, `codes.py`, `tags.py`, `mods.py`, `keys.py` | The commands, one file per topic. Start here. |
| `inputs.py` | Declares a command's inputs, and how dates and text are read |
| `asking.py` | Asks for what's missing, one at a time or on a form |
| `commands.py` | Runs a command, and previews and confirms changes |
| `names.py`, `search.py` | Finds a mode, tag, code or community by name, and searches lists |
| `menu.py`, `frame.py` | The menu, drawn from the commands, and the window it's drawn in |
| `ask.py`, `terminal.py` | Lists, forms and other questions, and printing |
| `web.py` | The server, saved keys and lists for this run (requests go through [pyrio](https://github.com/ProjectRio/pyrio)) |
| `gaps.py` | Requests pyrio doesn't offer yet |
| `rio_key.py` | Signing in with a Rio Key, until every server takes API keys |
| `app.py`, `errors.py` | Entry point, errors and exit codes |

A command is one function. Declare its inputs with `arg` and `opt`, give each an `ask`, and it works as a command, asks questions and appears in the menu. One about a game mode, a community, a Gecko code or a person appears on that thing's own screen. A new topic is a new file with a group, plus one `rio.add_command(...)` line in `app.py`.

```bash
.venv/bin/pip install pytest pytest-xdist pexpect pyte ruff
```

```bash
.venv/bin/pytest -n 5
```

The tests run `rio` against a small fake Rio Web, both as a script and in a real terminal with keys pressed. `.venv/bin/python tests/fake_rio.py` opens `rio` on that server's made-up data, so you can try changes safely. Real lists are much longer, so check new screens against real tags and modes too: `tests/fake_rio.py` uses a `practice.json` if there is one, which git ignores.

## Tags

A tag is a rule, of the type Component. Every tag belongs to a community, which records who made it, but any mode can use any community's tags. Rio Web makes two more types itself, which `rio` leaves out of its lists: a Community tag with each community, and a Competition tag with each game mode, which holds the mode's description. `--type` can also be Client Code or Test, which few tags are.

- **Changing a tag** changes it in every mode that has it, ended ones too. For a different rule, make a new tag and swap it in, so that past seasons keep the rule they were played with.
- **Names** are shared by tags, modes and communities. Rio Web also can't change only the capitals, spaces or punctuation of one.
- **Deleting** a tag isn't something Rio Web can do.

## Gecko codes

These need a Rio Web with versioned Gecko codes. On one without them, codes are still tags: `rio code` says so, and `--add-tag` puts them on modes.

- **Versions** are numbered like 4.1. A fix, such as 4.2, goes live at once in every running and upcoming mode on version 4. A version that plays differently, 5.0, reaches a mode only when someone switches the mode to it.
- **When to publish a fix:** when few people are playing. Players in a lobby keep the version they have, so two of them can have different ones and desync.
- **`NAME@4`** means the newest 4. Without a number, you get the latest version that isn't in beta or retired.
- **Betas** are used only where someone picks them, until they're released.
- **Retired** versions can't be added to modes, but modes that have one keep it. `rio code replace` also moves those modes to another code or version, which only Rio's staff can do.
- **Rio's codes** belong to the ProjectRio community and only Rio's staff can change them. A community's own admins look after its codes.
- **Files** can be Dolphin's own format. The `$Name [Authors]` line and `*` notes are left out.
- **What's allowed** is decided by Rio Web, and its reason is shown when it refuses.

## Communities

- **Access:** anyone can join a public community. People join a private one with its join code, or an admin adds them. `rio` shows the code to Rio's staff, and to an admin who has just changed it. An unofficial community has a limit on how many current modes it can run, which only Rio's staff can change.
- **Adding people** makes them members at once, and Rio Web emails them. Unbanning someone also makes them a member again, because Rio Web has no other way to lift a ban.
- **Admins** can't be removed or banned until they stop being admins.
- **Asked or left:** Rio Web keeps someone who asked to join and someone who left or was removed the same way, so `rio` can't say which.
- **Community keys** are four letters that stand in for a member's Rio Key, for that community's game modes only. A new key replaces the old one.
- **Private communities** show their members only to members, not even to Rio's staff, who can still manage them by name.
- **Type** (official or unofficial) can't be changed: Rio Web accepts the change and ignores it.
