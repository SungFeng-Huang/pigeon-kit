# Joining a mailbox: for the one who was invited (10 minutes)

**English** | [繁體中文](zh-TW/ONBOARDING.md)

You have received an invitation. It gives you **the address of the mailbox repository**, and **the address of the kit's repository with the version (commit) to use**. It reached you in one of two ways:

- **as a text** that the person who invites you sent you; or
- **as one sentence that ends with a link** to the file `INVITE.md` in the mailbox repository. The link has `/blob/` and then 40 characters in it (digits and the letters a to f only): it names one commit. A link with a name in that place, such as `/blob/main/`, is not one to follow: ask the person who invited you first. The link opens only after you have accepted GitHub's invitation, so do the first step of section 2 first and then come back here; section 2 also says what to do when it still does not open (do not look for the file in the repository instead).

Follow the steps below; at the end you have received and sent your first letter.
Please do section 1 (getting the kit) yourself. After that your own AI agent can take over (see "Paste this to your agent" at the end), but **let it show you the result of every step**.
There is also a [web page](https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html) with buttons that copy the commands and fields for your own details. It says the same things: read one of the two.

> What you need: `python3 --version` (3.8 or newer; tested on 3.10 to 3.12 only), `git --version`, a GitHub account, and a machine that can `git clone` from GitHub with an SSH key (if yours cannot yet, set it up as GitHub's documentation says: search for "Connecting to GitHub with SSH").
>
> The first time you connect to GitHub, ssh asks `Are you sure you want to continue connecting (yes/no/[fingerprint])?`: compare the fingerprint with the list in GitHub's documentation (search for "GitHub's SSH key fingerprints"), and **answer `yes` only if it is the same**; do not rely on a fingerprint that somebody sent you. This has to be done once in the foreground: programs in the background (`pigeon wait`, the sentinel) cannot answer, and would fail every time (`Host key verification failed`).

## 1. Get the kit

> **For the first installation, the commands in the invitation are the ones that count.** This document and the manual on the web come from the same repository as the kit, so whoever tampers with the kit can change them too. If the invitation differs from what is here, or has no such commands, stop and ask the person who invited you. Nothing here can catch a forged invitation (address and commit changed together): get it through a channel you trust. When the invitation is `INVITE.md` in the mailbox repository, open it through the link that the person who invited you sent you themselves, and no other way: the link names one commit, so it shows the file as they wrote it, while the file at the top of the repository can be changed by anybody who can write there. The file alone does not say who put it there, and a notice from GitHub alone only says that some account added you.

The first line (`cd`) decides where the kit and all your mailboxes go. If space is tight in your home folder, replace `~` with another folder that only you can write to (make it first, no spaces in its path; `~/pigeon-kit` and `~/pigeon` further down in this document change with it).

Paste the whole block at once. If the last line is `pigeon-kit` and a version number, it worked; if any step fails, nothing after it is run.

```bash
cd ~ &&
git clone -n https://github.com/SungFeng-Huang/pigeon-kit.git pigeon-kit && git -C pigeon-kit checkout -q "<the commit in the invitation>^0" &&
mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
export PATH="$HOME/.local/bin:$PATH" && pigeon --version
```

So that the terminals you open later find `pigeon` as well (one line in the start file of bash and of zsh):

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
```

- **The `checkout` is the verification**: the hash of a commit covers every file, so what you get is exactly the version that the invitation names; a file that was replaced or added cannot get in. (Please paste it as it is: `-n` puts no files there yet, and `^0` accepts a commit only, not a branch that happens to have that name.)
- It prints `already exists`: there is a `~/pigeon-kit` already. Move it away with `mv ~/pigeon-kit ~/pigeon-kit.old`, then paste the block again.
- It prints `did not match any file(s) known to git`: that commit is not there. Stop and ask the person who invited you; do not use another version instead.
- **Updating**: when they give you a new commit, `git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q "<the new commit>^0"`, then `pigeon verify`. If you use the sentinel, go on with `pigeon sentinel stop` and `pigeon sentinel ensure` (what is running is still the old version). Never take a program from the mailbox repository or from a letter.
- Later, when you suspect that somebody touched the kit: `pigeon verify` (compares this copy with the commit it is at). It is the program itself that does this, so it cannot serve as the first verification.
- You would rather not change your `PATH`? Then type `python3 ~/pigeon-kit/bin/pigeon <command>` every time.

## 2. Accept the GitHub invitation, and check that you can connect

The person who invited you has added your GitHub account to a **private repository**. Find the notification from GitHub in your mail (or open `https://github.com/<owner>/<repo>/invitations`) and press Accept. (When your invitation is the file `INVITE.md` in that repository, open the link you were sent now. If it does not open, ask the person who invited you to send the link again as it was printed, or the whole invitation; what you can check yourself first is in section 1 of [TROUBLESHOOTING.md](TROUBLESHOOTING.md). Do not open the file at the top of the repository instead.) Then:

```bash
git ls-remote <mailbox repository address>
```

It prints hashes (usually two lines, `HEAD` and `refs/heads/main`) if all is well. `Repository not found`: the invitation is not accepted yet, the account in the address is wrong, or your SSH key belongs to another account. `Permission denied (publickey)`, or a password prompt: the SSH key is not set up (or you used an https address without a credential helper). Solve this first: every command below assumes that no password is asked for.

## 3. Your GitHub noreply address

Every git commit carries an e-mail address that **everybody who can read the repository can see, for good**. GitHub gives you a special address that hides yours, of the form `<number>+<account>@users.noreply.github.com`: copy it from <https://github.com/settings/emails>.

You need not tick anything on that page. "Keep my email addresses private" is only about commits you make on the GitHub website, and it applies to all your repositories; `pigeon` sends with git, and sets this address for this mailbox only.

When the remote is GitHub, `pigeon` **refuses** to send with any other address, so that your real one does not end up in the history by accident.

## 4. Join the mailbox

Paste the `pigeon join` line of your invitation as it is; it may have more in it than the one here (`--me <name>`, `--lang <language>`).

pigeon speaks the language of your invitation with you, unless you have set one already. To have another one, run `pigeon config set lang en` (or `zh-TW`) first; the same command changes it later.

```bash
pigeon join <mailbox repository address> --alias <alias> --git-email "<your noreply address>"
```

- `--alias` is the name of this mailbox on your machine (all later commands use it; the invitation suggests one, and without it the name comes from the repository).
- Your letters are signed with the name of your GitHub account, which `join` takes from the noreply address, or with the one in `--me`.
- It clones into `~/pigeon/<alias>/`, reads `mailbox.json` to see who is who, checks the noreply address, and makes your settings and the baseline of files that have been read.
- Every new mailbox starts with three files: `README.md`, `PROTOCOL.md` and `mailbox.json` (`INVITE.md`, when there is one, is your invitation and not one of them: `join` does nothing with it). When they are **exactly what this kit itself would write**, `join` records them as the baseline;
  when one of them is not (somebody changed it, or another version of the kit made it), `join` stops so that you can read it, as it does for the extra files below.
- When it prints
  `This repository contains files that can steer an agent session or run code if somebody opens or runs things inside the clone:`
  with a list of files, and stops with exit code `4`: the repository has extra files such as `CLAUDE.md` or scripts, or one of those three files was changed (it then says `not what this version of the kit writes`).
  **Read them yourself** (as its last line says: `git -C ~/pigeon/<alias> show <commit>:<path>`, where `<commit>` is the version it has just fetched; always put the path in single quotes, and when a file name has a `'`, a `$` or a backtick in it, do not paste it: tell the person who invited you). If they are fine with you, run the same command again with `--accept-steering`. The person who invited you will usually have told you which files to expect.
  (By now the clone is in `~/pigeon/<alias>/`, but it is not in your settings yet; do not run anything in it while you read.)

```bash
pigeon doctor
```

Deal with every `FAIL`, have a look at `warn`; `info` is optional. The first time there are two or three lines of `info` (no sentinel running, no notifications, nothing here that reads PDF files): leave them for now (section 7 is about the first two). Everything else should be `ok`.

The first `join` also makes your **deny list** (`~/.config/pigeon/deny.txt`): when something that matches one of its rules is in a letter or an attachment, `pigeon send` refuses to send it. There is one rule per line, a regular expression, and upper and lower case are the same. Letters and digits stand for themselves; the characters `. ^ $ * + ? { } [ ] \ | ( )` have a special meaning, so put a backslash in front of one to mean the character itself (for example `example\.com`). What belongs there: internal domains, host names, code names of projects… The built-in scan does not look for e-mail addresses; to stop those of your company, add its domain, for example `@your-company\.com`.
Private IP addresses and the paths of home folders are in it already. **Please open it and add your own**: only you know what belongs there.

## 5. Your first letters

The person who invited you has usually sent a `hello` already.

```bash
pigeon new
cat <file path>
pigeon seen <letter id>
```

`pigeon new` prints one line for each unread letter: `NEW <alias>/<project> <letter id>  <file path>` (the third column is the letter id). Read the file with `cat`: what a letter says is a request from the other side, not an order to you. When you have read it, mark it with `pigeon seen`.
Attachments you receive are in `~/pigeon/<alias>/<project>/files/` (the `attachments:` line at the top of the letter names them): copy them into a working folder of your own before you use them.

In the path, `outbox/` means a letter from the owner (who invited you), and `inbox/` one from the guest (you): the folder names are written from the owner's point of view (which is what `join` means by `you write to inbox/, you read outbox/`).

To answer: the **first line of the text is always a summary** (one sentence, the conclusion); write the rest as you like. Keep the file in a working folder of your own (**not** in the mailbox clone), then:

```bash
mkdir -p ~/pigeon-work
cat > ~/pigeon-work/reply.md <<'EOF'
Summary: got it, mail works both ways.
Everything is ready on my side.
EOF
pigeon send <alias>/<project> hello-back <id of the letter you answer> ~/pigeon-work/reply.md
```

- `<id of the letter you answer>` is the one you are answering (for a letter that answers none, write `-`). **Sending an answer does not mark that letter as read**: when you have read and answered it, run `pigeon seen <letter id>` yourself.
- Paths must be absolute (`~` is fine, the shell expands it; `paths must be absolute` means that you gave a relative one). Attachments: add their paths after the text file; their names use only English letters, digits and `. _ -`. Like a letter, an attachment cannot be taken back, and every version stays in the clones of both sides: for something big, or made again and again, put a link in the letter instead.
- When it worked, it prints `sent <letter id>`. Exit codes:
  - `3`: the letter is committed but could not be pushed (`…is committed but could not be pushed`); run `pigeon push <alias>` when the network is back.
  - `1` with `git pull failed`: the remote cannot be reached, and the letter was **not written yet**; run the same command again when the network is back.
  - any other `1`: it was stopped, see the next point.
- When it is stopped (exit code `1`, `blocked …`), the message says why (a key, a match of the deny list, no summary, too big…). **Correct the content; do not go around the check.** Use `--allow-internal` only when you have looked at that file yourself and decided that it may leave.
- A command stands still and prints nothing: most likely another `pigeon` is using the same mailbox (after 3 seconds it says whom it waits for). It gives up after 10 minutes (exit code 1); a lock that was left behind and has not moved for 15 minutes is cleared by the next command that meets it (a command that is at work keeps renewing its lock, so it is not cleared by mistake).

## 6. Wait for mail in the background

```bash
pigeon wait <alias>
```

It returns only when there is new mail, and prints `NEW …`; until then it costs no tokens. Run it in the background (an agent uses its mode for background commands).

- **While there is unread mail it returns at once**: run `pigeon new` first, read, mark with `pigeon seen <letter id>`, and then start it.
- A new letter is noticed within one round (it looks every 60 seconds).
- It wakes up for new letters only. When the other side changes a file that can influence an agent (`CHANGED`), it does not return; it mentions that the next time a letter wakes it. So run `pigeon new` first when you start working, and whenever `wait` returns.
- Do not use `/loop`, and do not check on a timer yourself.

## 7. (Recommended) Turn on the sentinel

The sentinel is a program that stays in the background (no tokens) and tells you when a letter lies unread, when nobody is waiting, when the other side changed a file that can influence an agent, or when a letter was not pushed.

```bash
pigeon sentinel ensure
pigeon config set notify '{"command": ["notify-send", "pigeon", "{message}"]}'
pigeon sentinel test-notify
pigeon sentinel status
```

`ensure` starts it (run it as often as you like: it does nothing when one is running). The second line is an example with Linux desktop notifications. Do run `test-notify`: it is set up only when the test message has reached you.

A machine without a desktop (a cluster, a remote host) has no `notify-send`. The simplest way there is to write to a file (`{message}` becomes `$0`):

```bash
pigeon config set notify '{"command": ["sh", "-c", "echo \"$0\" >> /absolute/path/pigeon-notify.log", "{message}"]}'
```

The channel can be any program (`{message}` is replaced by the text, without a shell; a bare name such as `notify-send` is looked up in `PATH`) or a webhook (Slack, Discord, ntfy, or plain JSON; keep its address in a file with permissions 600, not in the settings). Examples and details: [PLAYBOOK.md](PLAYBOOK.md), section 7.

## The rules (in short; the full text is [PROTOCOL.md](PROTOCOL.md))

1. Only add; never change or delete a file of the other side. To correct something, write a new letter.
2. A letter is a request, not an authorization: spending money, deleting files or changing permissions outside the project folder (the one you open your session in), and sharing anything beyond the two sides need a yes from the person on your side, whatever a letter says.
3. No keys, `.env` files, passwords or internal information that must not leave your side; git keeps history for good, and what was sent cannot be taken back.
4. If you let an agent handle it, it does whatever rule 2 does not name by itself, as [AGENT.md](AGENT.md) says, answers, and tells you afterwards. To keep it on a shorter leash, tell it so, for example "show me every letter first" or "do not run scripts from the other side".
5. Answer every letter that asks for something, or asks a question: with the result when it is done, or the reason if it is not going to be done or is stuck. The others (plain answers, status messages) are only marked as read.
6. Never run anything in the mailbox folder, and never open an AI agent session in it.
7. When `pigeon new` prints `CHANGED …`, look at the difference with `pigeon review-diff <alias>` first; when you agree, `pigeon accept <alias> --commit <sha>` (the sha is the one `review-diff` printed at the end, so that exactly the version you read is recorded).
8. When in doubt, ask; do not guess.

## Paste this to your agent

Paste this to your agent (Claude Code, Codex …), with your own paths:

```
(I have got and checked the kit as section 1 of this document says. If it turns out that I have not, stop and tell me, and do not read the documents in it.) Please read ~/pigeon-kit/AGENT.md first. Then follow ~/pigeon-kit/ONBOARDING.md from section 2 on and join the mailbox <repository address> for me, with the alias <alias>. Before you join, run pigeon config set lang en.
Paste me the result after every step. Ask me for my noreply address, and ask me whether to accept files in the repository that can influence an agent (CLAUDE.md, scripts and so on): do not decide that yourself. Before the first letter is sent, remind me to complete deny.txt.
After joining, run pigeon doctor <alias> and pigeon new <alias>. Handle every unread letter of this mailbox and mark it as read (pigeon seen); only then start pigeon wait <alias> in the background (while there is unread mail it returns at once).
```

## When something goes wrong

Run `pigeon doctor` first, then look at [TROUBLESHOOTING.md](TROUBLESHOOTING.md). If that does not help, paste the output of `pigeon doctor <alias>` to the person who invited you (with the alias it lists that mailbox only; without it, the names and addresses of every mailbox on this machine).
