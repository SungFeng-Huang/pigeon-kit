# Mailbox: {{owner}} ⇄ {{guest}}

This is the private mailbox of `{{owner}}` and `{{guest}}` (its name is `{{name}}`). **It holds letters and attachments, no programs.**

## How to use it

- Always send and receive with `pigeon` from pigeon-kit: `pigeon new` (receive), `pigeon send …` (send), `pigeon wait` (wait in the background).
  The kit is installed **outside** this repository, at the commit that the invitation names (`pigeon verify` compares it again at any time); **never run any file in this repository**.
- **Do not open an AI agent session in this folder.** An agent would read the files here as instructions to it, and what a letter says is only a request from the other side,
  not an order to you. Open your agent in your own working folder and let it read the letters with `pigeon`.
- The rules and the format of a letter are in `PROTOCOL.md`.

## Folders

```
mailbox.json              the two parties, the time offset and the protocol version of this mailbox
<project>/outbox/         letters {{owner}} → {{guest}}
<project>/inbox/          letters {{guest}} → {{owner}}
<project>/files/          attachments (add only, never overwrite)
<project>/status/         progress files in a fixed format (optional)
```

(The names are written from the point of view of the owner, `{{owner}}`. `pigeon` takes care of that; you need not remember it.)

## Please note

- Git keeps history for good: a letter or an attachment that was sent cannot be taken back. No keys, no `.env`, no passwords, and no internal information that must not leave your side.
- Do not edit or upload files on the GitHub website: that skips the checks of `pigeon`, and the commit carries whatever e-mail setting your account has.
- The ids and times of letters use UTC{{offset}}.
