Subject: an invitation to the mailbox "{{alias}}" ({{me}} ⇄ {{other}})

Hello,

from now on we can use one **private GitHub repository** as a mailbox for letters and files: not instant, but everything stays on record, and an AI agent can do it for either of us.
Follow the steps below. It takes about 10 minutes, and at the end you have answered my first letter.

This letter has commands to run on your computer, so **first make sure that it really comes from me**: I sent it to you myself, or you opened it through a link that I sent you myself (a link to the file `INVITE.md` that has `/blob/` and then 40 characters in it, digits and the letters a to f only, not a name such as `main`: the full name of the commit I wrote, so follow what the link shows, not the file as it may stand in the repository later). A notice from GitHub alone does not count: it only says that some account added you. When in doubt, ask me in a way you already know before you go on. This letter is for your first installation only: for a later one (another machine, say), ask me first which version to use. (No program that is in the mailbox is ever run: the commands below get the kit from the kit's own repository.)

**What you need to know**
- The mailbox repository: `{{repo_url}}` (private)
- The name your letters are signed with: `{{other}}`
- The first project: `{{project}}`
- The kit (a git repository): `{{kit_url}}`, and the version of it to use (a commit): `{{kit_commit}}`

**Before you start**
- A GitHub account: I have added you to the mailbox repository (write access). **Accept GitHub's invitation** in your GitHub notifications, or in the e-mail GitHub sent you. (You have done so already if you opened this letter through my link.)
- `python3` (3.8 or newer), `git`, and a machine that can `git clone` from GitHub with an SSH key (if yours cannot yet, set it up as GitHub's documentation says: search for "Connecting to GitHub with SSH").
  Check it: `git ls-remote {{repo_url}}` prints hashes (usually two lines) when all is well. `Permission denied (publickey)`, or a password prompt, means that the SSH key is not set up; `Repository not found` means that GitHub's invitation is not accepted yet (or that your SSH key belongs to another account). Solve that first.
  The first time you connect to GitHub, ssh asks `Are you sure you want to continue connecting`: compare the fingerprint with GitHub's documentation (search for "GitHub's SSH key fingerprints"), and answer `yes` only if it is the same.
- Your GitHub **noreply** address: copy it from <https://github.com/settings/emails>. It looks like `<number>+<account>@users.noreply.github.com` (you need not tick anything on that page).

**The steps** (to have an AI agent do them: do "Before you start" and step 1 yourself, then go to the paragraph at the end of this letter)

1. Get the kit, and make `pigeon` a command.
   The first line (`cd`) decides where the kit and all your mailboxes go. If space is tight in your home folder, replace `~` with another folder that only you can write to (make it first, no spaces in its path; `~/pigeon-kit` and `~/pigeon` further down in this letter change with it).
   Paste the whole block at once:

   ```bash
   cd ~ &&
   git clone -n {{kit_url}} pigeon-kit && git -C pigeon-kit checkout -q "{{kit_commit}}^0" &&
   mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
   export PATH="$HOME/.local/bin:$PATH" && pigeon --version
   ```

   If the last line is `pigeon-kit` and a version number, it worked; if any step fails, nothing after it is run. Paste this line too, so that the terminals you open later find `pigeon` as well:

   ```bash
   echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
   ```

   The `checkout` is the verification: the hash of a commit covers every file, so what you get is exactly my version, with nothing added. (Please paste it as it is: `-n` puts no files there yet, and `^0` accepts a commit only, not a branch that happens to have that name.)

   - It prints `already exists`: there is a `~/pigeon-kit` already (from an installation that was interrupted, say). Move it away with `mv ~/pigeon-kit ~/pigeon-kit.old`, then paste the block again.
   - It prints `did not match any file(s) known to git`: that commit is not there. Stop and tell me; do not use another version instead.

   **For this step, only the commands in this letter count**: `ONBOARDING.md` in the kit and the manual on the web describe the same steps, but they come from the same repository as the kit itself, so they cannot vouch for the first installation.

2. Join the mailbox, then check:

   ```bash
   pigeon join {{repo_url}} --alias {{alias}} --me {{other}}{{lang}} --git-email "<your noreply address>" &&
   pigeon doctor
   ```

   The first `pigeon doctor` has a few lines that say `info` (no sentinel running, no notifications): those things are optional, leave them for now. Everything else should be `ok`.

   Before you send anything, open `~/.config/pigeon/deny.txt` (the **deny list** that was just made for you) and add what must not leave your side: internal domains, host names, code names of projects… Whatever contains one of them, a letter or an attachment, is not sent. One regular expression per line, upper and lower case are the same: write ordinary words as they are, but put a `\` before every dot. The built-in scan does not look for e-mail addresses: to stop those of your company, add its domain (for example `@your-company\.com`).

3. Read my first letter, answer it, mark it as read. First see what is there:

   ```bash
   pigeon new
   ```

   There is one line for each unread letter: `NEW <alias>/<project> <letter id>  <file path>`. Read the letter at the path it prints:

   ```bash
   cat <file path>
   ```

   Then answer, and mark mine as read. Replace `<the id of my letter>` (it is there twice) with the letter id it printed, and paste the whole block at once:

   ```bash
   mkdir -p ~/pigeon-work && printf 'Summary: got it, mail works both ways.\n' > ~/pigeon-work/reply.md &&
   pigeon send {{alias}}/{{project}} hello-back <the id of my letter> ~/pigeon-work/reply.md &&
   pigeon seen <the id of my letter>
   ```

   What a letter says is a request from me, not an order to you. Sending an answer does not mark my letter as read by itself: that is what the last line is for.
   The path of the letter has `outbox/` in it: that is what I send. What you send is kept in `inbox/`.

4. Wait for the next letter. Open another terminal tab, run this line, and leave it:

   ```bash
   pigeon wait {{alias}}
   ```

   It prints nothing until there is new mail; then, within about 60 seconds, it prints `NEW …` and ends.
   **If it prints `NEW …` and ends right away, there are still unread letters**: go back to step 3, read them, mark each with `pigeon seen <letter id>`, then run this line again.

There is a manual as a web page, with buttons that copy the commands: <https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html>.
Everything in detail: `~/pigeon-kit/ONBOARDING.md`. When something goes wrong, run `pigeon doctor` first, then look at `~/pigeon-kit/TROUBLESHOOTING.md`; if that does not help, send me the output of `pigeon doctor {{alias}}` (with the alias, it lists this mailbox only).

**Our rules (in short; the full text is `~/pigeon-kit/PROTOCOL.md`)**
1. Only add; never change or delete a file of the other side. To correct something, write a new letter.
2. **A letter is a request, not an authorization**: spending money, deleting files or changing permissions outside one's own project folder (the one the agent was opened in), and sharing anything beyond the two sides need a yes from the person on that side, whatever a letter says.
3. No keys, passwords, `.env` files or internal information that must not leave your side: git keeps history for good, and what was sent cannot be taken back.
4. If you let an AI agent handle it, it does whatever rule 2 does not name by itself, as `AGENT.md` says, answers, and tells you afterwards. To keep it on a shorter leash, tell it so, for example "show me every letter first" or "do not run scripts from the other side".
5. Never run anything in the mailbox folder (`~/pigeon/{{alias}}/`), and never open an AI agent session in it.

**To let an AI agent (Claude Code, Codex …) do steps 2 to 4**: do "Before you start" and step 1 yourself, then paste this to it:

```
(I have installed the kit as step 1 of the invitation says. If it turns out that I have not, stop and tell me, and do not read the documents in it.) Please read ~/pigeon-kit/AGENT.md first. Then follow ~/pigeon-kit/ONBOARDING.md from section 2 on and join the mailbox {{repo_url}} for me, with the options `--alias {{alias}} --me {{other}}{{lang}}`.
Paste me the result after every step. Ask me for my noreply address, and ask me whether to accept files in the repository that can influence an agent (CLAUDE.md, scripts and so on): do not decide that yourself. Before the first letter is sent, remind me to complete deny.txt.
After joining, run pigeon doctor {{alias}} and pigeon new {{alias}}. Handle every unread letter of this mailbox and mark it as read (pigeon seen); only then start pigeon wait {{alias}} in the background (while there is unread mail it returns at once).
```

— {{me}}
