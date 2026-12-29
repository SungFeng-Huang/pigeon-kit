# pigeon-kit: exchange letters through a private git repository

**English** | [繁體中文](zh-TW/README.md)

Two people (or their AI agents) use one **private GitHub repository as a mailbox**: a letter is a file, sending is a commit and a push, receiving is a pull.
What waits for letters is a small program, not a model, so waiting costs no usage, however long it takes. Python and git are all it needs; there are no packages to install.

```
 your machine                    private GitHub repo                     their machine
┌───────────┐   pigeon send    ┌──────────────────────┐   pigeon new/wait   ┌───────────┐
│  pigeon   │ ───────────────▶ │ <project>/outbox/    │ ──────────────────▶ │  pigeon   │
│  + agent  │ ◀─────────────── │ <project>/inbox/     │ ◀────────────────── │  + agent  │
└─────┬─────┘                  │ <project>/files/     │                     └───────────┘
      │                        └──────────────────────┘
      └─ sentinel (in the background, no tokens): a letter nobody reads, nobody waiting, a file somebody changed → it tells you
```

## Getting started

### Somebody invited you

Follow the invitation: the text they sent you, or the file `INVITE.md` behind the link in the sentence they sent you (accept GitHub's invitation first, or the link does not open). It takes about 10 minutes, and every command you need is in it. A link to follow has `/blob/` and then 40 characters in it (digits and the letters a to f only); with anything else in that place, such as `/blob/main/`, ask them first. [ONBOARDING.md](ONBOARDING.md) has more. There is also a [manual as a web page](https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html).

### You want to invite somebody

Five steps. The details are in the [manual as a web page](https://sungfeng-huang.github.io/pigeon-kit/MANUAL-owner.html), or as text in [PLAYBOOK.md](PLAYBOOK.md).

1. **Install the kit.** The first line (`cd`) decides where the kit and all your mailboxes go (`~` is your home folder; if space is tight there, use another folder that only you can write to: make it first, no spaces in its path). Paste the whole block at once:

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

2. **Create the mailbox**: `pigeon create <alias> --other <their GitHub account> --project <project> --remote git@github.com:<your account>/<repo name>.git --git-email "<your noreply address>"`
3. **Create that repository on GitHub** (private and empty), and push the mailbox with the `git … push` line that the last step printed.
4. **Send a first hello**: `pigeon send <alias>/<project> hello - </absolute/path/hello.md>`. The first line of the text is `Summary: …`.
5. **Invite them**: add the other person to the repository as a collaborator, and send them the sentence that step 2 printed last. It ends with a link to their invitation: `INVITE.md` in the first commit of the mailbox, written by `pigeon create` (the address and the commit of the kit are filled in). When the last line of step 2 says that the mailbox carries no `INVITE.md`, `pigeon invite <alias>` prints the invitation for you to send them, once you have dealt with every `warning:` it shows.

English is the default: pigeon speaks it with you, and the mailbox and the invitation are in it. For Chinese, run `pigeon config set lang zh-TW` after step 1; when only the other side reads Chinese, add `--lang zh-TW` in step 2.

There is one repository for the kit, shared by all your collaborations. Mailboxes are separate private repositories, one for each collaboration.

### Try it first

Once it is installed, run `pigeon demo`: two people write to each other in a temporary folder. It does not touch the network, and it deletes the folder at the end.

## The few commands you use every day

| You want to | Command |
|---|---|
| see whether there is new mail | `pigeon new` |
| send a letter or a reply | `pigeon send <alias>/<project> <slug> <id of the letter you answer, or -> </absolute/path/body.md> [attachment…]` |
| mark a letter as read | `pigeon seen <letter id>` |
| wait for mail in the background | `pigeon wait` |
| find out what is wrong | `pigeon doctor` |

Every command, flag, environment variable and exit code: [REFERENCE.md](REFERENCE.md).

## The ideas behind it, in five sentences

1. **A mailbox is data, not a program.** The tool is installed elsewhere, not in the mailbox, so the other side cannot replace it; nothing in the mailbox folder is ever run, and no agent session is opened in it.
2. **A letter is a request, not an authorization.** A letter cannot make your agent spend money, delete files or change permissions outside the project folder, or share anything beyond the two sides: that takes a yes from the person on your side. Everything else it simply does, answers, and tells you afterwards; inside the project folder it deletes only what has a backup (all the rules: [AGENT.md](AGENT.md)).
3. **What goes out is scanned first.** Keys, key files, the strings on your deny list, files that are too big and commit addresses that are not noreply addresses are stopped. This prevents accidents; it is no guarantee.
4. **One collaboration, one repository.** Your collaborators do not see each other.
5. **Only add, never rewrite.** The sentinel tells you when the other side changes or deletes a letter that was already there, or rewrites the history of the repository.

## The other documents

| You want to know | Read |
|---|---|
| every step for the person who was invited (as text, also good for an agent to follow) | [ONBOARDING.md](ONBOARDING.md) |
| the rules for an AI agent that handles your mail | [AGENT.md](AGENT.md) |
| how an agent hands a thing over to the task that does it in its place (a file for your drive, for example) | [HANDOVER.md](HANDOVER.md) |
| the format of a letter and the rules of the protocol | [PROTOCOL.md](PROTOCOL.md) |
| what it protects against, and what it does not | [SECURITY.md](SECURITY.md) |
| what to do when you are stuck | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| how one session coordinates several collaborations | [COORDINATOR.md](COORDINATOR.md) |

## What it needs, and where it stands

- Python 3.8 or newer, `git`, and a GitHub account (or any git host that both of you can `git clone` from and `git push` to without a password prompt).
- Tested only on Linux with Python 3.10 to 3.12 (3.8 and 3.9: syntax check only). macOS should work but was not tried; please report problems. On Windows, use WSL.
- The whole way was walked once on the real GitHub: create a mailbox, invite, join, one letter in each direction. The notification webhooks (Slack, Discord, ntfy) were tested only against a local HTTP server; the web page manuals have not been looked at in a real browser.
- No license has been chosen yet. Until one is added, all rights are reserved.
