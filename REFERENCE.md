# Reference: commands, flags, environment variables, exit codes

**English** | [繁體中文](zh-TW/REFERENCE.md)

New here? Start with [README.md](README.md). Every command explains itself with `-h`, for example `pigeon send -h`.

## Commands

```
pigeon join <repo-url> --git-email <noreply address>
                                          join a mailbox you were invited to (clone and set up)
pigeon create <alias> --other <their GitHub account> --git-email <noreply address>
                                          start a new mailbox for a collaborator (you are the owner); with --remote git@github.com:…, its first commit carries their invitation (INVITE.md), unless the last line it prints says why not
pigeon invite <alias>                     print the invitation, to send it yourself (for a mailbox that carries none; on the machine where you ran pigeon create, when it can confirm that the one in the first commit still holds, also the sentence to send instead)
pigeon doctor [<alias>]                   check that everything is in place (run it first when something is wrong; add the alias when others will read the output)
pigeon new [<alias>[/<project>]]          pull, and list the unread letters
pigeon seen <letter id>... | --all        mark as read (write <project>/<letter id> when several projects have that id)
pigeon send <alias>/<project> <slug> <re-id|-> </absolute/path/body.md> [attachment…]
pigeon wait [<alias>[/<project>]]         wait for mail in the background (returns when there is some; no tokens)
pigeon projects [<alias>]                 list the projects of a mailbox
pigeon push <alias>                       push a letter that was only committed because the network failed (checks the content and the push address again)
pigeon scan <alias> </absolute/path/file>…
                                          check files that leave another way (an upload) the way `send` checks an attachment; sends nothing
pigeon review-diff <alias>                when a file that can influence an agent was changed: show the difference (and the commit you looked at)
pigeon accept <alias> --commit <sha>      after a person has read it: record exactly that commit as read
pigeon sentinel ensure|status|wait|…      the sentinel: tells you about mail that nobody picks up
pigeon peers list|add|set|remove          the mailboxes this machine knows (`set`: the deny list, notification channel, size limit… of one of them)
pigeon config | verify | demo
```

`pigeon scan` prints one line for each file, in the order given: `ok       sha256 <64 hex digits>  <size>  <path>`, or `blocked  <path>` with what was found under it. A line under an `ok` that starts with `note:` names what could not be looked into, and does not block. A path is shown on one line: a line break in it is written `<U+000A>`, and what looks like a key in it `***`. It ends with `0` when every file is `ok` and with `1` when one is `blocked`. When an argument is refused (a path where the alias belongs, a path that is not absolute or not a file, a file inside a mailbox clone, a file that cannot be read, an alias it does not know), it ends with `1` and no file has a line; with an alias and no file, with `2`.

## Flags

A **person** decides about the flags marked ⚠ (an agent never adds them by itself; see [AGENT.md](AGENT.md)).

| Command | Flag | What it does |
|---|---|---|
| all | `--home <dir>` | the folder for settings and state (the same as `PIGEON_HOME`) |
| all | `--scope <alias,…>` | this process sees only these mailboxes. The environment variable `PIGEON_SCOPE` is the ceiling: `--scope` can narrow it, never widen or clear it |
| all | `--version` | print the version |
| `join` | `--alias <alias>` | the name of this mailbox on this machine (default: from the name of the repository) |
| `join` `create` | `--me <name>` | the name you sign with (default: your GitHub account, from the noreply address in `--git-email`; required when that is not a noreply address) |
| `join` | `--role owner\|guest` `--other <name>` | only when the repository has no `mailbox.json`, or it does not say who the two parties are: which of them you are, and the name of the other |
| `join` | ⚠ `--accept-steering` | accept files that can influence an agent, after a person has read them |
| `create` | `--other <their GitHub account>` | the name the other side signs with (required; another short name will do) |
| `create` | `--remote <address>` `--project <project>` | the address of the mailbox repository (you create that empty repository on GitHub yourself); the projects to start with (can be given several times) |
| `join` `create` | `--dir <folder>` | where the clone goes (default: `pigeon/<alias>` next to the kit) |
| `join` `create` | `--git-email` `--git-name` | the commit identity of this mailbox clone (on GitHub, a noreply address) |
| `create` | `--lang en\|zh-TW` | the language of this mailbox (its `README.md`, its `PROTOCOL.md` and the invitation), when the other side reads another one than you (default: your own, see "Languages" below) |
| `join` | `--lang en\|zh-TW` | the language pigeon speaks with you, if you have not set one yet (default: that of this mailbox). `pigeon config set lang` changes it at any time |
| `join` `create` `peers add` | `--branch` `--trailer` | the branch of the mailbox (default: `join` takes the default branch of the repository, the others `main`); one trailer line at the end of every commit message (`Name: text`, one line; it goes out with the commit, so it passes the outbound check too) |
| `join` `create` `peers add` | `--require-noreply auto\|yes\|no` | whether to insist on a noreply address (`auto`: only when the remote is github.com) |
| `join` `create` `peers add` | `--id-offset <offset>` | the time zone of letter ids, for example `+08:00` (default: `join` and `peers add` follow `mailbox.json`, `create` follows this machine) |
| `join` `create` `peers add` | `--force` | replace a mailbox of the same name in your settings (`peers add`: what you do not repeat keeps its value) |
| `invite` | `--project <project>` | the first project named in the invitation (filled in by itself when the mailbox has only one) |
| `invite` | `--kit-url <address>` `--kit-commit <commit>` | the address and the commit of the kit in the invitation (default: those of the kit you are using) |
| `invite` | `--lang en\|zh-TW` | the language of this invitation (default: that of the mailbox) |
| `seen` | `--all` | mark everything as read |
| `seen` | `--peer <alias>` `--project <project>` | only in this mailbox, this project |
| `send` | `--peer <alias>` | which mailbox, when there is no alias in front of the project |
| `send` | `--new-project` | allow a project that does not exist yet (otherwise it is taken for a typo) |
| `send` | `--auto` | a letter that a program wrote in a fixed format, checked against `policy.json` |
| `send` `push` | ⚠ `--allow-internal` | send although the deny list matched (`push` scans the commits themselves once more before it pushes, and needs this flag as well when something matches): only after a person has looked at exactly that file. There is no flag for keys and the names of key files |
| `send` | ⚠ `--allow-clone-path` | the text or an attachment comes out of a mailbox clone (refused by default, because it belongs to another collaboration); a scoped session is refused, and a person runs it in a shell without a scope |
| `send` | ⚠ `--allow-no-summary` | the first line need not be `Summary: …` |
| `wait` | `--poll N` | look every N seconds (default 60; the same as `PIGEON_POLL`) |
| `accept` | `--commit <sha>` | record **the** commit that a person read (the sha `review-diff` printed at the end); without it, `origin/<branch>` as it is now, and nothing is fetched first |
| `peers add` | `--clone <folder>` `--me` `--other` `--role owner\|guest` | register a clone that **exists already** (no cloning, and none of the checks of `join`: for a clone you made by hand, or moved) |
| `peers add` | `--seen <file>` `--baseline-dir <folder>` | go on using an existing file of read letters and baseline folder (when you take over from an older tool of the same kind) |
| `peers add` `peers set` | `--deny <file>` | a deny list for this mailbox only (added to the general one) |
| `peers set` | `--no-deny` `--notify` `--no-notify` `--trailer` `--require-noreply` `--max-bytes` | change one mailbox only ([PLAYBOOK.md](PLAYBOOK.md)) |
| `sentinel ensure` | `--quiet` | say nothing when there is nothing to say |
| `sentinel ensure` `sentinel daemon` | `--poll N` | how many seconds one round of the sentinel takes (default 60). `daemon` is what `ensure` starts in the background; you do not normally run it yourself |
| `sentinel wait` | `--peer` `--max-seconds N` `--no-ensure` | wait for one mailbox only; give up after N seconds without an event and print `PIGEON_SENTINEL_IDLE` (`PIGEON_SENTINEL_DOWN` and exit code 5 when no sentinel is running at that moment); do not start the sentinel for me |
| `sentinel status` `sentinel events` | `--json` | output for programs |
| `sentinel events` | `--all` | the last 50, settled ones included |
| `sentinel ack` | `--all` | settle every open event |
| `sentinel registry set` | `--watch` `--no-watch` | whether somebody should always be waiting on this project |
| `sentinel registry set` | `--duty "<one sentence>"` `--clear-duties` | add a duty that is in progress (several are possible; a project with a duty should have somebody waiting); drop all duties |
| `sentinel registry set` | `--status active\|archived` `--note "<text>"` | `archived`: this project is over, and the sentinel stops reminding you; a note that `registry show` prints |
| `sentinel status` `sentinel events` `sentinel ack` `sentinel once` `sentinel registry` `sentinel registry show` `sentinel registry set` | `--peer <alias>` | this mailbox only |
| `sentinel test-notify` | `--peer <alias>` | test the notification channel of this mailbox |
| `demo` | `--keep` | keep the temporary folder at the end |

`--home` and `--scope` belong to all commands: write them after `pigeon`, before the command. How to use a scope: [PLAYBOOK.md](PLAYBOOK.md), section 10.

## Languages

English is the default. For Chinese, run `pigeon config set lang zh-TW` (`en` for English again); `pigeon doctor` says which one is set. Once one is set, by this command or by your first mailbox, only this command changes it.

| What | Its language |
|---|---|
| the notifications you get, and what `create`, `join` and the like tell you to do next | your own: the one that is set |
| a mailbox you create: its `README.md`, its `PROTOCOL.md` and the invitation | your own as well, or the one you name with `pigeon create --lang` because the other side reads that one. The mailbox keeps it; `pigeon invite --lang` prints a single invitation in another one |
| a mailbox you join | the one it was created in. If it is your first mailbox and you have not set a language, it becomes your own (or the one that the invitation names with `--lang`) |
| errors, warnings, `pigeon doctor` and `--help` | English for everybody, so that you can look them up and pass them on |
| the letters | one the other side reads (your agent follows [AGENT.md](AGENT.md) in this) |
| these documents | English at the top of the kit, Chinese in `zh-TW/`, with the same names and the same sections |

Where no language is written down (in the `mailbox.json` of a mailbox, or in settings that have a mailbox already), it counts as Chinese: an older version of the kit made it.

## Where things are

| What | Where | How to change it |
|---|---|---|
| the kit | `pigeon-kit/` in the folder you `cd`ed to when you installed it (written `~/pigeon-kit` in these documents) | decided when you install it |
| the mailboxes (they grow with every letter and attachment) | `pigeon/<alias>/` next to the kit (written `~/pigeon/<alias>` in these documents) | they follow the kit; `--dir` for a single one. Those you have do not move by themselves: `pigeon peers list` prints where each one is |
| settings and state (tiny) | `~/.config/pigeon/` | `PIGEON_HOME` |
| the command `pigeon` | `~/.local/bin/pigeon`, only a link | |

The folders that pigeon makes have permissions 0700: on a shared disk, nobody else can get in.

## Environment variables

| Variable | What it does |
|---|---|
| `PIGEON_HOME` | the folder for settings and state (default `~/.config/pigeon`; respects `XDG_CONFIG_HOME`); the same as `--home` |
| `PIGEON_SCOPE` | this process sees only these mailboxes (aliases, separated by commas); the same as `--scope` |
| `PIGEON_HOST` | the name under which waiters and the sentinel register this machine (default: the host name) |
| `PIGEON_SESSIONS_DIR` (or `CLAUDE_SESSIONS_DIR`) | the folder where agent sessions are registered (default `~/.claude/sessions`; `none`: do not look for the session in charge) |
| `PIGEON_POLL` | how often `pigeon wait` looks, in seconds (default 60) |
| `PIGEON_PUSH_DELAY` | seconds between two attempts to push (default 3) |
| `PIGEON_ALLOW_INTERNAL=1` | the same as `--allow-internal`: only after a person has looked at exactly that file |

## Exit codes

| Code | Meaning |
|---|---|
| `0` | it worked |
| `1` | failed or refused (also when the remote cannot be reached: `git pull failed`) |
| `2` | wrong usage |
| `3` | the letter is committed but not pushed yet; `pigeon push` could not reach the remote to begin with; `review-diff` could not get the latest state of the remote; `once` or `daemon` of the sentinel found one that is running already, or `stop` found it on another machine |
| `4` | a person has to decide (also: a command refused because of the scope; `create` or `join` stopped by the noreply rule or by files that can influence an agent) |
| `5` | only `pigeon sentinel wait`: no sentinel is running |

## Version

A version is a commit. `pigeon --version` prints the version number, and `pigeon verify` compares this copy of the kit with the commit it is at. How to update: [ONBOARDING.md](ONBOARDING.md), section 1 (if you are the one who invites: [PLAYBOOK.md](PLAYBOOK.md), section 5).
The protocol version is 1 (`protocol` in `mailbox.json`). Folders and letters are compatible with older mailboxes of the same kind that have no `mailbox.json` (`pigeon join … --role … --other …` joins such a repository).

## Running the tests yourself

```bash
cd ~/pigeon-kit
for t in tests/test_*.py; do python3 -B "$t" || break; done
```
