# Starting a collaboration: the steps for the one who invites (the owner)

**English** | [繁體中文](zh-TW/PLAYBOOK.md)

The same steps for every new collaborator, about 20 minutes (not counting the time until they answer). On their side they only have to follow their invitation; [ONBOARDING.md](ONBOARDING.md) has every step in detail.
There is a [web page](https://sungfeng-huang.github.io/pigeon-kit/MANUAL-owner.html) of this too, for your own use, with buttons that copy the commands and fields for your own details. The one for your collaborator is [another page](https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html) (see section 5).

| # | What | Who | Where |
|---|---|---|---|
| 1 | Prepare, once: install the kit, complete the deny list, set up notifications | you | sections 1 and 7 |
| 2 | Decide the names, the projects, and how far your agent may go by itself | you | section 2 |
| 3 | Create the mailbox (on your machine, as a rule with their invitation in it, and an empty repository on GitHub) | you | section 3 |
| 4 | Send a first letter, `hello` | you | section 4 |
| 5 | Add them to the repository, send them the sentence with the link to their invitation (the address and the version of the kit are in it), and wait for their answer | both | section 5 |
| 6 | Put a handler session in charge, turn on the sentinel | you | section 6 |
| 7 | From day to day: act only when something happens | you / your agent | section 9 |
| 8 | Working with several people at once: keeping them apart | you | **section 10** |
| 9 | Ending a collaboration | you | section 11 |

## 1. Prepare, once

The kit is a public git repository: clone the latest version, then make `pigeon` a command.

The first line (`cd`) decides where the kit and all your mailboxes go. If space is tight in your home folder, replace `~` with another folder that only you can write to (make it first, no spaces in its path; `~/pigeon-kit` and `~/pigeon` further down in this document change with it).

Paste the whole block at once. If the last line is `pigeon-kit` and a version number, it worked; if any step fails, nothing after it is run.

```bash
cd ~ &&
git clone https://github.com/SungFeng-Huang/pigeon-kit.git &&
mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
export PATH="$HOME/.local/bin:$PATH" && pigeon --version
```

So that the terminals you open later find `pigeon` as well:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
```

- It prints `already exists`: there is a `~/pigeon-kit` already. Move it away with `mv ~/pigeon-kit ~/pigeon-kit.old`, then paste the block again.
- English is the default. For Chinese, run `pigeon config set lang zh-TW`; what that decides is in [REFERENCE.md](REFERENCE.md), under "Languages".
- Installing it this way means that you trust what that repository holds right now ([SECURITY.md](SECURITY.md), section 3). If its maintainer has named a commit for you, install it with the block in section 1 of [ONBOARDING.md](ONBOARDING.md) instead.
- **The deny list**: `~/.config/pigeon/deny.txt` (made from a template by your first `create` or `join`). One regular expression per line, upper and lower case are the same; whatever matches one of them, in a letter or an attachment (also inside tar and zip files, and in the text of a PDF), is refused. The text of a PDF can be seen only when this machine has `pdftotext` or `gs`; `pigeon doctor` tells you whether it does.
  It stops private IP addresses and the paths of home folders from the start; **add your own**: internal domains, host names, account names, code names of projects, names that are not public yet. Only you know what belongs in this list; the kit cannot think of it for you.
  Strings that concern one collaborator only (the names of your projects with somebody else, for example) can go into another file: `pigeon peers set <alias> --deny <file path>` attaches it to that mailbox (`--no-deny` takes it off again). It **only adds** rules and can never loosen the general list.
- **Your GitHub noreply address**: copy it from <https://github.com/settings/emails>; it looks like `<number>+<account>@users.noreply.github.com`. You need not tick anything on that page: "Keep my email addresses private" is only about commits you make on the GitHub website, and it applies to all your repositories.
- You do not need `gh`: the repository and the collaborator are set up on the GitHub website.

## 2. Decide three things

1. **The alias and the name of the repository**: the alias is what you call this mailbox on your machine (`--alias`; English letters, digits, `_` and `-`). For the repository we suggest `<me>-<other>` in lower case (`pigeon create` prints a suggestion), for example `acme-bob`. **One collaboration, one repository.**
2. **The projects**: the first level of folders in the mailbox. Every project has its own letters (`outbox/`, `inbox/`, `files/`). Start with one; add more whenever you like with `pigeon send --new-project`.
3. **How far your agent may go by itself.** The default is this (the rules in full are in section 1 of [AGENT.md](AGENT.md), and the other side has the same ones):

   | How | What |
   |---|---|
   | **does it, sends it, and tells you afterwards** | answering: progress, confirmations, answers to questions, arrangements, attachments too; work that costs nothing (a job on a machine or a cluster that is not charged by use, and agreeing to run one); running a script the other side attached (it reads all of it first); changing permissions inside the project folder, and deleting files there that have a backup |
   | **asks you first** | spending money (a paid API, a command that calls a model and uses up tokens, machines charged by use); deleting files or changing permissions outside the project folder (the folder you open the session in); sharing anything beyond the two sides |
   | **never sends** | keys and credentials, internal host names, IP addresses and account names, data of others or of another collaborator, names that are not public |

   - To keep it on a shorter leash, tell it so when you open the session, for example "show me every letter first" or "do not run scripts from the other side". The risk of the latter is described in section 1 of [SECURITY.md](SECURITY.md).
   - A file in the project folder has a backup when it is pushed with git as it is now, or when a copy with the same content lies elsewhere. What has none is not deleted (temporary files of the same run aside): it stays where it is, or, when it is in the way of a job, is moved to where the project keeps its backups (`_backup/` at the top of the folder, when it has no such place yet). The agent tells you, and you decide when that is emptied.
   - What may stop at an approval prompt (everything on Google Drive and in Google Docs, and anything else known to ask you first) it does not do in the session that handles your letters: that one would stand still until you are back to click, and in another session the same prompt would only come up there. Such a thing goes to a scheduled task of your app, which the app starts by itself and which is made for when nobody is there. That task is yours: you make it once, as `templates/HANDOVER-TASK.md` says, and tell the agent what that page lists. As it stands, everything the task does happens in one folder on your drive for each project: it puts a file there, makes a Google Doc or a Google Sheet out of a file, adds to the end of the documents and sheets that it made, lists what is in the folder, and brings a file from there back. It makes that folder when the project first has something to put there, inside a folder that you chose, and after that you can move it, rename it and share it as you like. The agent checks a file that is to go up with `pigeon scan` (the way an attachment is checked, your deny list included) and puts the request into the hand-over place, the task takes it up at its next run, and the agent tells you the result and clears it away. So nothing is done before the next run, and every run uses some tokens, a run with nothing to do very few. What the task cannot do or did not get done, and everything while there is no task, the agent leaves undone and tells you about.
   - Nobody looks at a letter again before it goes out, so put the strings that must **never be sent** into the deny list first.

   **Status letters that a program sends by itself (optional)**: only when a script of yours (not an agent) is to send its progress in a fixed format from time to time do you need `pigeon send --auto`. What it may send is written in `~/.config/pigeon/state/<alias>/policy.json` (only you edit it; the example is `templates/policy.example.json`; copy it with `install -m 600 <example> <destination>`, so that only you can read the file and `pigeon doctor` has no warning about it). Without that file, `--auto` is always refused. The form is `{"auto": {"allow": true, "slug_prefix": "status-auto", "max_body_bytes": 800, "attachments": false, "line_regexes": ["…"]}}`: the slug of the letter starts with `slug_prefix`, the text is no longer than `max_body_bytes`, there are no attachments (unless `attachments` is `true`), and **every line that is not empty matches, as a whole,** one of the `line_regexes` (Python regular expressions). Anything else and the whole letter is refused. `--auto` is only one more restriction on the format, and the summary line falls under it too (it is the only place where free text could go, so the example accepts only sentences like `Summary: round N started`, `… is running`, `… is done`, `… failed`; make yours as narrow as your task allows, and never loosen it to `.*`); the usual checks before sending (keys, the deny list and so on) apply as always.

## 3. Create the mailbox

```bash
pigeon create <alias> --other <their GitHub account> --project <first project> \
    --remote git@github.com:<your account>/<repo name>.git --git-email "<your noreply address>" [--lang zh-TW] [--id-offset +08:00]
```

- **Names**: letters are signed with GitHub account names. Theirs is the one you write in `--other`, yours is the one in the noreply address. For another name (a team, say), add `--me <name>` for yourself, or write theirs in `--other` directly (English letters, digits, `_`, `-`; at most 39 characters). The name stays in every letter: do not use an e-mail address.
- `--lang zh-TW`: the other side reads Chinese, so the `README.md` and the `PROTOCOL.md` in the mailbox, and the invitation, are in Chinese. Without it they are in your own language: English, or the one you chose with `pigeon config set lang`.
- `--id-offset`: the UTC offset for the ids and times of letters, **shared by both sides** (it is written in `mailbox.json`). The default is that of this machine. You may well be in different time zones; you only agree on one.
- It makes a local git repository in `~/pigeon/<alias>/` (with `mailbox.json`, `README.md`, `PROTOCOL.md` and a folder for each project) and records the baseline of "files a person has seen".
- **Look at the last line it prints.** It is one of two:
  - **A sentence that ends with a link**: the first commit of the mailbox carries `INVITE.md` (their invitation, with the address and the commit of the kit you are using). This sentence is what you send them in section 5: copy it now.
  - **A line that names `pigeon invite`**: the mailbox carries no `INVITE.md`, and the line says why (without `--remote` it is always this one). The mailbox works as usual; the invitation goes out as "When the mailbox carries no invitation" in section 5 says, and the file is not added to the mailbox later.
  - Only when that reason is that git pushes this mailbox to another address than it fetches from, there is one more thing to do: a git setting on your machine does that. Before you push below, make the two the same, as the row `fetches from … but pushes to …` in section 2 of [TROUBLESHOOTING.md](TROUBLESHOOTING.md) says (keep the address it fetches from: the invitation, and every letter after it, go by that one).
- If `pigeon create` stops instead, saying that git on this machine puts a file or commits into the mailbox by itself, a hook did that and no mailbox was made: do what the message says, then run the command again.

Then, on the GitHub website:

1. New repository → the same name as in `--remote` (you gave none: the name that `pigeon create` suggested) → **Private** → do **not** tick README, .gitignore or license (it has to be empty).
2. Back in the terminal, push for the first time (without `--remote`, first tell git where the repository is, with `git -C ~/pigeon/<alias> remote add origin git@github.com:<your account>/<repo name>.git`; `pigeon create` printed both lines):

   ```bash
   git -C ~/pigeon/<alias> push -u origin main
   ```

## 4. Send a first letter, hello

Send it before you add them to the repository: when they get to the step "read my first letter" of their invitation, this is the one they read. If they read Chinese, write it in Chinese; a first line `Summary: …` is right in every language.

```bash
mkdir -p ~/pigeon-work
cat > ~/pigeon-work/hello.md <<'EOF'
Summary: welcome; answer with one line, and we know that mail works both ways.
From now on we write to each other in this mailbox; the rules are in PROTOCOL.md.
EOF
pigeon send <alias>/<project> hello - ~/pigeon-work/hello.md
```

`~/pigeon-work` is a working folder of your own: drafts and attachments go there, not into the mailbox clone (`~/pigeon/<alias>`).

## 5. Add them, send them the sentence, and wait for their answer

1. On the GitHub website: Repo → Settings → Collaborators → Add people → enter their GitHub account (you can also invite them by e-mail, when that is all you have). In a repository of a personal account there is no permission to choose: whoever is added can write. Only in an organization do you have to choose: take **Write**.
2. Send them **yourself**, in a way they know is you (a message, a mail), the sentence that `pigeon create` printed last, **as it is** (when its last line named `pigeon invite` instead: go to "When the mailbox carries no invitation" below). It is in the language of the mailbox, and it ends with a link to `INVITE.md` in the first commit of your mailbox, which has every step for them. The sample is shortened: where it has `0a1b2c3…`, yours has the full hash of the commit (40 characters).

   ```
   I have added you to the private repository acme/acme-bob on GitHub. Accept GitHub's invitation, then follow this file: https://github.com/acme/acme-bob/blob/0a1b2c3…/INVITE.md
   ```

That is the whole invitation. About that sentence:

- **Why as it is, and from you**: whoever can write to the mailbox can change the file at its top level later, but not what this link shows; and a file in a repository does not say who put it there, so your message is what tells them that these commands are yours. Do not turn it into "just follow the manual" or "look for INVITE.md in the repository": **the manual is not the root of trust**, and the first installation follows the commands in the invitation.
- **When they can open the link**: once you have pushed the mailbox (section 3) and they have accepted GitHub's invitation. If they say that it does not open, make sure of these two first and send the same sentence again as it is; if it still does not open, send them the whole invitation ("When the mailbox carries no invitation" below). What they can check on their side is in section 1 of [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
- **You no longer have the sentence** (the terminal is gone): run `pigeon invite <alias>`. It prints the sentence again below the text when it can confirm that the invitation in the first commit still holds (it can only on the machine where you ran `pigeon create`): then send that sentence, not the text above it. When it does not print it, send them the whole invitation.
- If they would like to have a look first, give them the manual on the web, in [English](https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html) or in [Chinese](https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL.html) (it has nothing of this invitation in it).

Then wait for their answer (in the background; it costs no tokens):

```bash
pigeon wait <alias>
```

The mailbox is open for work when all of this is true:

- [ ] their `pigeon doctor` is all ok (ask them to paste the output of `pigeon doctor <alias>`)
- [ ] they have answered: you see the letter with `pigeon new`, and mark it as read with `pigeon seen`
- [ ] the commits of both sides carry noreply addresses (look at the authors on the GitHub website)
- [ ] they know what to do about `CHANGED`, and that a letter is a request, not an authorization (paste them the rules at the end of ONBOARDING)

**When the mailbox carries no invitation** (the last line of `pigeon create` named `pigeon invite`, with the reason): add them as in point 1; instead of point 2, send them **the whole invitation** yourself. Everything else is the same. This prints it:

```bash
pigeon invite <alias>
```

**The address and the commit of the kit are filled in by themselves** (taken from the kit you are using; or name them with `--kit-url` and `--kit-commit`, the commit with all its 40 characters). Before you send it:

- When the terminal shows a `warning:`, deal with it first:
  - Something could not be filled in: there is a `<…>` in its place in the invitation. Give the missing `--kit-url`, `--kit-commit` or `--project` (when the mailbox has more than one project) and run it again; do not send an invitation with a gap in it. (`<your noreply address>`, `<the id of my letter>` and the like are for them to fill in: leave those.)
  - Your copy of the kit was changed, or its commit has not been pushed yet: they could not get the version you have. Move `~/pigeon-kit` away, install it again as in section 1, and run it again.
  - The host name has no dot in it (like `git@gitserver:…`): most likely only your machine or your network knows it. If it does not work for them, put the full host name into the address (`--kit-url` for the kit, `git remote set-url` for the mailbox) and run it again.
  - A git rule on your machine (`insteadOf`) turns the address into another one: the invitation has the one git really uses. If that one works for them too, leave it. If they should use the other one, change that rule (`git config --show-origin --get-regexp 'insteadof$'` shows where it is; for the kit you can also name the address with `--kit-url`) and run it again.
  - The checks of a letter would refuse the text, or could not look at it: something in it is on your deny list or looks like a key (a name of the mailbox or of a project, an address), or a line of your deny list is not a valid regular expression (then nothing was checked). The invitation leaves your side as a letter does: clear that up and run it again.
- The repository of the kit is public, so they can simply `clone` it. When you use a copy of your own (`--kit-url`): tell them beforehand that the address in the invitation differs from the one in the manual, and make sure that they can read it (public, or in an organization where they have **Read** only). **Do not add them as a collaborator to a private repository of a personal account**: there are no read-only collaborators there; they would have write access, and could change the kit that everybody gets with the next update.

When nothing is left to deal with, copy the whole text as it is and send it to them. Whatever has to change, change it in the options or in the settings of git and run the command again: do not edit the printed text by hand.

**Updating the kit later**: bring your own copy to the latest version with `git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q refs/remotes/origin/main`, then `pigeon verify`, which prints the commit it is at. Then write to **every one of your collaborators** and ask them to update too (a fix is complete only when both sides have it); put that commit into the letter, and what they have to run: `git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q "<the new commit>^0"`, then `pigeon verify`. On a machine with a sentinel, run `pigeon sentinel stop` and `pigeon sentinel ensure` after the update (what is running is still the old version).

## 6. The handler session and the sentinel

- **The handler session**: the agent session that reads and writes the letters of this mailbox. Open it in a working folder **of your own** (not in the mailbox clone), with a scope:

  ```bash
  PIGEON_SCOPE=<alias> <your agent's command>
  ```

  Start by asking it to read [AGENT.md](AGENT.md) and to begin as section 2 there says. It first tells you in three lines which three things it asks you first, what it does by itself, and how it does what may stop at an approval prompt. Correct it at once if that is not right; it writes the lines down, and later sessions keep to them. Then it runs `pigeon doctor` and `pigeon new`, deals with the unread letters, and keeps `pigeon wait <alias>` running in the background.
- **The sentinel**: `pigeon sentinel ensure` (one for each home, shared by all mailboxes; you do not start one for each collaborator). When something happens and nobody takes care of it, it notifies you.
- Tell the sentinel which projects must always have somebody waiting, and what duties are in progress (without this, only "a letter lies unread" reminds you; and only a project that once had a waiter gets reminders that nobody is waiting any more):

  ```bash
  pigeon sentinel registry set <alias>/<project> --watch --duty "send the results within two days"
  ```

  A project is over and needs no more watching: `pigeon sentinel registry set <alias>/<project> --status archived`.

## 7. The notification channel

How the sentinel notifies you is `notify` in the settings (for all mailboxes); a mailbox that is to have a channel of its own gets a `notify` of its own. There are two kinds. Whichever you set up, **do test it**: `pigeon sentinel test-notify`.

**(a) Any command**: `{message}` is replaced by the text, which is passed as an argument (without a shell).

```bash
pigeon config set notify '{"command": ["notify-send", "pigeon", "{message}"]}'
```

An example for macOS (it passes the text to AppleScript as an argument; do not build the message into the AppleScript string. This example was not tried on the machines the kit was tested on):

```bash
pigeon config set notify '{"command": ["osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title \"pigeon\"", "-e", "end run", "{message}"]}'
```

**(b) A webhook** (Slack, Discord, ntfy, or plain JSON): its address goes into a file with permissions 600, not into the settings. Paste this line; it then waits for your input: paste the address of the webhook, press Enter, then Ctrl-D (this way the address does not get into the history of your shell).

```bash
( umask 077; mkdir -p ~/.config/pigeon; cat > ~/.config/pigeon/webhook.url )
```

Then set the channel; `kind` is `slack`, `discord`, `ntfy` or `json`:

```bash
pigeon config set notify '{"webhook": {"kind": "slack", "url_file": "~/.config/pigeon/webhook.url"}}'
```

The address can also be in an environment variable: write `"url_env": "<name of the variable>"` instead of `"url_file": …`. The address (the value of the variable, or what is in the file) is used as it is, nothing is trimmed: only **one** line end at the very end of the file is taken off; any other space, line end or invisible character in it or around it is refused (`test-notify` says which character it is, and does not print the address). The sentinel in the background starts with only a few variables such as `PATH` and `HOME`, **plus the one that `url_env` names** (with the value it has, at that moment, in the shell that starts it): `test-notify` runs in your own terminal and works as soon as the variable is there; when you set the variable while a sentinel was running already, run `pigeon sentinel stop` and then `ensure`, or it will not get it. The webhook has to answer with 2xx itself: pigeon does not follow redirects (a POST that is redirected becomes a GET without a body, and a 200 from somewhere else does not mean it was delivered), so that counts as not delivered, and `test-notify` says that it was a redirect; only `http` and `https` addresses are accepted.

A notification holds the alias, the name of the project, letter ids, counts, the minutes that have passed, your own words in `--duty`, the name of the session in charge, and the paths of the files concerned in `CHANGED` and `HISTORY` events. It does **not hold the text or the summary of a letter**; so do not put a secret into `--duty`, a slug or the name of a project. The budget: at most 4 an hour and 12 a day for each mailbox, 12 an hour and 40 a day for all together; the same matter is notified 3 times at most (6 hours apart). These are the defaults, and all of them can be changed (see the table below). For each matter the session in charge gets some time first; you are notified only when nobody has acted.

To give one collaborator a channel of its own (another Slack channel for this collaboration, for example):

```bash
pigeon peers set <alias> --notify '{"webhook": {"kind": "ntfy", "url_file": "~/.config/pigeon/acme-bob.url"}}'
pigeon sentinel test-notify --peer <alias>
```

With `--peer` you test the channel of that mailbox, without it the general one. To go back to the general channel: `pigeon peers set <alias> --no-notify`.

### Numbers you can change

They are all in the `sentinel` part of the settings; change one with `pigeon config set sentinel.<name> <value>` (a single number as it is; a list as JSON, for example `pigeon config set sentinel.stale '[60, 240, 2880]'`). It takes effect in the next round; the sentinel need not be restarted. A wrong name or value is refused and not stored.

| Name | Default | Meaning |
|---|---|---|
| `poll` | `60` | how many seconds one round takes (`pigeon sentinel ensure --poll N` sets it for once, for trying things out). A finite number above 0 and up to 86400 (one day); `inf`, `nan`, 0, negative and larger values are refused |
| `stale` | `[30, 120, 1440]` | a letter has not been marked as read for so many minutes: first the session in charge is reminded, after that you are notified |
| `waiter` | `[15, 60]` | the session in charge is alive, but no `pigeon wait` is running: after so many minutes it is reminded, then you are notified |
| `owner` | `[5, 60, 1440, 2880, …, 10080]` | a project that should have somebody waiting (it has a duty, `--watch` is set, or it once had a waiter) has nobody watching any more: after so many minutes the first time, the second time, then about once a day, for 7 days at most. It is raised as well when there is no session information at all (then it notifies you directly) |
| `unpushed` | `[10, 120]` | a letter is committed but cannot be pushed: notify after so many minutes |
| `grace_attending_human`, `grace_attending_window` | `300`, `900` | while a session is listening (it keeps `pigeon sentinel wait` running, or has just been woken): how many seconds an event may lie there before you are notified; the first for what only a person can decide, the second for what a session can do |
| `grace_away_human`, `grace_away_window` | `120`, `300` | the same, while no session is listening |
| `remind_s`, `remind_max` | `21600`, `2` | the seconds between two reminders of the same matter, and how many reminders may follow the first notification |
| `rate_hour`, `rate_day` | `4`, `12` | how many notifications an hour and a day for each mailbox |
| `rate_hour_total`, `rate_day_total` | `12`, `40` | for all mailboxes together |
| `fetch_timeout`, `fetch_fail_limit` | `90`, `30` | how many seconds one `git fetch` may take; after how many failed rounds in a row `FETCH_FAILING` is raised (rounds, not minutes: about 30 minutes at 60 seconds a round) |
| `sessions_dir` | `~/.claude/sessions` (only if it exists) | the folder where agent sessions register themselves; with `none` the session in charge is not looked for, and every event goes straight to you |

The others (`new_grace_min`, `notify_fail_max`, `listener_fresh_s`, `woken_s`, `listen_poll_s`, `wait_down_s`, `redeliver_s`, `ensure_wait_s`) are internal timings that are better left alone; the full list with the defaults is `Settings` in `pigeon_kit/sentinel_rules.py`.

## 8. It works without an AI agent too

Read "you" wherever it says agent: `pigeon new` to read, `pigeon send` to send, `pigeon wait` in the background (`tmux` or `screen`), and the sentinel notifies you when a letter lies unread.

## 9. From day to day

- Normally there is nothing to do: the sentinel and `pigeon wait` are in the background; when a new letter comes, the `wait` ends and prints `NEW …`, the agent deals with it and starts `wait` again.
- What you are notified of: a new letter nobody is looking at, a letter that has waited too long, a waiter that is gone, a file that can influence an agent and was changed by the other side, a letter that was not pushed, a remote that cannot be read, **a history that was changed**.
- Attachments go with the letter, and like the letter they stay in the clones of both sides for good: a finished report, a picture, a script can simply be attached; what is big, is made again and again, or may have to be withdrawn goes somewhere else, with a link in the letter.
- Once a week, look at `pigeon sentinel status`: is there a mailbox that cannot be read, or a project nobody has taken?

## 10. Several collaborators: keeping them apart

**The aim**: while you work with A, B and C at the same time, (1) none of them sees that the others exist, or what they write; (2) when something happens on one side (a key leaks, an account is stolen, an agent is led astray by a letter), the others are not affected; (3) when one side is noisy (many letters, or down), it does not crowd out the notifications of the others.

### The three layers there are

| Layer | How | Against what | How strong |
|---|---|---|---|
| **L1 one repository for each collaborator** | a private repository for each, and each is invited to their own only | seeing the letters and the project names of others | **hard isolation** (GitHub gives access by repository) |
| **L2 one scoped session for each collaborator** | the handler session runs with `PIGEON_SCOPE=<alias>`: it sees that mailbox only; changing settings, adding and removing mailboxes is refused; attachments and texts may not come out of any mailbox clone by default | an agent that a letter leads to read or send what belongs to somebody else; pasting into the wrong mailbox by mistake | stops carelessness and being led astray; **does not stop a malicious program of the same OS user, nor a process that clears the environment variable on purpose** (see below) |
| **L3 a home of its own for each** (or even an OS user or a container of its own) | another `PIGEON_HOME`: settings, state, sentinel, notification channel and deny list are all separate. **The clones are not part of that**: `create` and `join` put a clone into `pigeon/<alias>` next to the kit by default, so give each its own `--dir` when you separate homes | settings and state influencing each other; other programs on the same machine | depends on how you separate: homes under the same OS user only keep things tidy (the check that nothing out of a clone is sent does recognise clones of other homes, but the processes can still read each other's files); separate OS users or containers are hard isolation |

Inside, pigeon follows the same principle: the record of read letters, the baseline, `policy.json`, the events, the state of the sentinel and the notification budget of each mailbox are all under `state/<alias>/` and shared with no other; notifications can use separate channels; a mailbox that is broken does not affect how the others are watched.
A coordinator (a session without a scope) looks only at the metadata of the sentinel's events (alias, project, letter id, how many) and **does not read the letters of any mailbox**.

### What we suggest

- **By default L1 + L2** (cheap, and already in the kit): for each collaborator one repository, one handler session, one alias.
- The data is particularly sensitive, or you do not trust the environment of a collaborator: **add L3**, an OS user (or a container) of its own that has only that one mailbox.
- The same person works with you on two projects of different sensitivity: **use two repositories** (one for each project), not two folders in one repository (a collaborator can read all of a repository).

### Other ideas, and why not

| Idea | For it | Against it | Verdict |
|---|---|---|---|
| a repository for each (collaborator × project) | the finest isolation; trouble in one project stays there | many repositories, several clones for the other side; a longer `peers` | only when the sensitivity differs |
| two repositories for each collaborator, each side writes its own (they read mine with a deploy key) | "they cannot change the files I wrote" | personal GitHub accounts have no read-only collaborators, only deploy keys; everything is done twice; pigeon has one clone for each mailbox at present | not for now; when it really has to be tamper-proof, think about your own server (next line) |
| your own git server (Gitea, gitolite) with access control for each repository and a pre-receive hook | can **enforce** add-only, forbid a force push, give read or write access to each side; leaves an audit trail | you have to run it, and the other side needs an account there | worth it for an organization with many collaborators and audits; otherwise not |
| one repository, a branch for each collaborator | looks simple | **a branch is not a boundary of access**: a collaborator can read all branches | no |
| one repository, encrypted with a key for each collaborator | helps when the transport cannot be trusted | file names, times and authors are visible anyway; managing keys and searching become a burden | no (unless the remote itself cannot be trusted) |
| putting the project and code names of the others into the deny list of this one automatically | keeps you from mentioning B in a letter to A | the list has to be kept up to date | a mailbox can have a deny file of its own already (section 1 above); for now it is kept by hand |

### What isolation does not cover (honestly)

- A GitHub collaborator with **write access can rewrite the history** (force push, changed files). What the kit does about it: it never force pushes; the sentinel raises `HISTORY` and notifies you when the **history was rewritten**, or a **letter or attachment that existed was changed or deleted**. It **detects** this and does not **prevent** it (it compares the state of the branch in two consecutive rounds: what is changed between them and put back by another ordinary commit is not seen); to really prevent it you need your own server, or a paid plan with branch protection.
- The mailbox repository can be seen on GitHub: the letters, attachments, file names, times, and who wrote what. What has to stay secret must not be sent; encryption is not what this relies on.
- A scope is an agreement at the level of the process, kept by the environment variable `PIGEON_SCOPE` and checks in the program; it is not isolation by the operating system. In particular: the scope in the environment variable is the ceiling, and `--scope` can only narrow it, never widen or clear it; `send --allow-clone-path` (the flag to send a file out of a mailbox clone after all) is refused outright in a scoped session (exit code 4; a person has to run it in a shell without a scope). Both are covered by tests. It stops carelessness, and agents led astray by a letter; it cannot stop a process that means to get around it (which can clear the environment variable: `env -u PIGEON_SCOPE pigeon …`). To really stop that, use L3 (separate OS users or containers).

## 11. Ending a collaboration, and accidents

**Ending a collaboration**: in this order.

1. Send a last letter that says it is over, and ask for a line that they got it (you can leave this out; whether they have read it cannot be seen on your side). Deal with the letters that are still unread, and mark them as read.
2. GitHub → repo → Settings → Collaborators, remove them: from then on they can neither read nor write, but the clone they made before is still on their side. If you gave them access to a repository of the kit, take that back too.
3. Archive every project: `pigeon sentinel registry set <alias>/<project> --status archived`.
4. Close the handler session of this mailbox, and any `pigeon wait` that is still running.
5. `pigeon sentinel events`: when there are still events of this mailbox, deal with them, or settle them with `pigeon sentinel ack <alias>#<number>`.
6. Only at the very end `pigeon peers remove <alias>`: after that the alias no longer exists in your settings, and it is too late to settle anything. `~/pigeon/<alias>` and `~/.config/pigeon/state/<alias>` on your machine and the repository on GitHub are all still there; if you want to delete them, this is the time.

**A key, or something that must not leave your side, was sent**: git keeps history for good, and rewriting it does not take back the copy the other side has cloned already.

1. **Revoke and replace** that key or credential at once (this is the only thing that really helps).
2. Ask the other side not to use it, and to delete their clone.
3. If need be, clear the history with `git filter-repo` and force push it (**both sides have to clone again**); but that does not replace step 1.
4. Add that string to the deny list, so that it does not happen again.

**The other side's account may have been stolen, or a letter looks suspicious**: do not do what it says; ask the person themselves through another channel (a call, a message); if need be, remove the collaborator first and move to a new repository.
**The sentinel raised `HISTORY`**: stop sending, and tell the handler to stop too. `git log refs/remotes/origin/main` has only the rewritten history, and `git reflog` does not show what was dropped either; look for it like this (`old` and `new` in the event are the two SHAs; do not run `git gc` before this is cleared up):

```bash
git -C ~/pigeon/<alias> reflog show refs/remotes/origin/main
git -C ~/pigeon/<alias> log --oneline <new>..<old>
git -C ~/pigeon/<alias> diff --stat <old> <new>
git -C ~/pigeon/<alias> show <old>:<path>
```

The first command: find the line with forced-update; that line is the new one, the line below it the old one. The second lists the commits that were dropped, the third the files that differ, the fourth shows what a changed or deleted file said before.

Ask the person themselves through another channel. Only when it is cleared up, and harmless, `pigeon sentinel ack <alias>#<number>`; the clone follows the new history by itself (the pull of `pigeon new` rebases), you need not reset anything. If it was not them, or you cannot reach them: remove them from the collaborators first, then go on as described above for a stolen account.
**The kit was changed**: the integrity line of `pigeon doctor` says FAIL (`pigeon verify` lists the differences). Stop using it, move `~/pigeon-kit` away, and install it again as in section 1.
