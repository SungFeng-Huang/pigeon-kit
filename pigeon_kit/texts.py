"""What pigeon says in the language of whoever uses it: its notifications, and what a command prints when the next step is a
person's (`create`, `join`, `config set lang` ...). `pigeon config set lang` chooses the language, see config.Config.language.

One table for each language of config.LANGS, with the same keys and the same {fields}. What is not here is in English for
everybody: errors, warnings, `doctor`, `--help`. They are looked up in the documents, and pasted to the other side, as they are.
"""
from __future__ import annotations

from typing import Any, Dict

from .config import LANGS

TEXT: Dict[str, Dict[str, str]] = {
    'en': {
        # ------------------------------------------------------------------ notifications (see sentinel_rules.describe)
        'NEW_PROJECT': 'new project {project} has no owner, {unread} unread{age}',
        'OWNER_DOWN': 'nobody has watched {project} for {down} min{who}, {unread} unread{duty}',
        'WAITER_DOWN': 'no `pigeon wait` on {project} for {down} min, {unread} unread{who}',
        'NEW': 'new letter {letter} in {project}, nobody is watching{who}',
        'STALE': 'letter {letter} in {project} has been unread for {age_min} min',
        'CHANGED': 'the other side changed {n} file(s) that can steer a session ({file0}{more}); review, then pigeon accept',
        'CHANGED_NOBASE': 'the mailbox has files that can steer a session, but no reviewed baseline is recorded yet; '
                          'review them (pigeon review-diff), then pigeon accept',
        'FETCH_FAILING': 'the mailbox repository could not be read {fails} times in a row (git fetch failed, or the '
                          'branch could not be read after it)',
        'UNPUSHED': '{commits} local commit(s) not pushed for about {minutes} min: run pigeon push followed by the '
                    'mailbox alias in the brackets above',
        'HISTORY': 'the history of the mailbox repository changed: {what}{paths}. Do not send until you know '
                   'who did it and why (SECURITY.md, section 8; git reflog show refs/remotes/origin/main)',
        'history_rewritten': 'the remote was rewritten (force push)',
        'history_modified': 'letters or attachments that already existed were changed',
        'history_deleted': 'letters or attachments that already existed were deleted',
        'age': ' (earliest about {m} min ago)', 'who_owner': ' (owner session "{name}")',
        'who_gone': ' (the previous owner session "{name}" is gone)', 'duty': '; open duty: {d}', 'more': '...',
        'head': '[{peer}] {n} mailbox item(s) nobody has picked up:',
        'head_re': '(reminder) [{peer}] {n} mailbox item(s) nobody has picked up:',
        'bullet': '- ',
        'more_items': '- ...and {n} more',
        'foot': 'Details: `pigeon sentinel events`. Letters stop being reported once read and marked seen (`pigeon new`, '
                '`pigeon seen`); other events once resolved or acknowledged (`pigeon sentinel ack`).',
        'test': 'Test message from the pigeon sentinel: if you can read this, notifications work.',
        'started': 'The pigeon sentinel is running: I will tell you about mailbox events nobody picks up; otherwise quiet.',

        # ------------------------------------------------------------------------------------- what a command says
        'name_en': 'English', 'name_zh-TW': 'Chinese',
        'lang_set': 'from now on pigeon speaks English with you: the notifications, what to do next, and the mailboxes you create '
                    'with their invitations (for somebody who reads another language: `pigeon create ... --lang <language>`). '
                    'The documents: {docs}',
        'no_peers': 'no peers yet. Start with `pigeon join <repo-url>` (you were invited) or `pigeon create` (you invite).',
        'deny_made': 'created {path} from the example: add the strings that must never leave your side',
        'created': 'created the mailbox {alias} in {clone} (you are {me}, the guest will be {other}; projects: {projects})',
        'create_next': 'next: create the EMPTY private repository on GitHub (suggested name: {suggested}), then push once:\n'
                       '  git -C {clone} push -u origin {branch}',
        'create_next_no_remote': 'next: create an empty PRIVATE repository on GitHub (suggested name: {suggested}), then:\n'
                                 '  git -C {clone} remote add origin <ssh url>\n  git -C {clone} push -u origin {branch}',
        'create_then': 'then send a first letter, add the other party to the repository on GitHub (with write access), and '
                       'send them this (their invitation is INVITE.md in the first commit of the mailbox, and the link '
                       'shows that one):\n  {sentence}',
        'create_then_print': 'then invite the other party with write access and send them the text from `pigeon invite '
                             '{alias}` (the mailbox carries no INVITE.md: {why})',
        'no_invite_remote': 'no --remote was given',
        'no_invite_kit': 'this copy of the kit was not made with `git clone`, so its address and its commit are not known',
        'no_invite_warn': 'see the warnings below',
        'no_invite_address': 'the address of the mailbox is not an SSH address on GitHub, written as '
                             'git@github.com:owner/name.git',
        'no_invite_elsewhere': 'git on this machine pushes this mailbox to another address than it fetches from (`pushurl`, or '
                          'a `pushInsteadOf` rule)',
        'no_invite_kit_address': 'the address this copy of the kit was cloned from is not a plain one (a server with a '
                                 'name of its own, no % in it)',
        'no_invite_pushed': 'it is not known whether the commit of this copy of the kit is on a branch of its `origin`',
        'no_invite_name': 'one of its projects is called INVITE.md',
        'no_invite_git': 'git on this machine did not put the file into the commit as it was written (an ignore rule, a '
                         'filter or a hook)',
        'tell_them': 'I have added you to the private repository {repo} on GitHub. Accept GitHub\'s invitation, then follow '
                     'this file: {link}',
        'invite_sentence': 'note: the first commit of this mailbox carries this invitation as INVITE.md (with {project} as '
                           'the first project). Instead of the text, you can send them this:\n  {sentence}',
        'invite_not_the_same': 'note: the first commit of this mailbox carries an invitation as INVITE.md, but it is not '
                               'the text above (it is the one from when the mailbox was made). Send the text above.',
        'invite_lang': 'note: this invitation is in {its}, the language of the mailbox. For one in {own}: `pigeon invite {alias} '
                       '--lang {code}`',
        'joined': 'joined {alias} as {me} (you write to {outgoing}/, you read {incoming}/). Baseline: {n} steering file(s) at '
                  '{commit}.',
        'lang_stays': 'pigeon goes on speaking {own} with you, the language that you have set. For {other}: `pigeon config set lang {code}`',
        'join_next': 'next: `pigeon doctor`, then `pigeon new` and send a first letter (see {doc}, step 5)',
        'steer_changed': 'These are not the files that this command showed you last time: the other side changed something '
                         'since. Nothing was accepted. Read them again.',
        'steer_unseen': '--accept-steering counts only for files that this command has shown you first, and it has not shown '
                        'you these yet. Nothing was accepted.',
        'steer_head': 'This repository contains files that can steer an agent session or run code if somebody opens or runs '
                      'things inside the clone:',
        'steer_odd': '(not what this version of the kit writes: another kit version, or somebody edited it)',
        'steer_foot': 'Read them first (`git -C {clone} show {commit}:<path>`: that commit is what was fetched just now). Nothing '
                      'in the mailbox is ever run by pigeon. If you are fine with them, run the same command again with '
                      '--accept-steering: it records them only if they are still exactly these.',
        'demo_letter': 'Summary: hello bob, this is the first letter\n\nWelcome.\n',
        'demo_answer': 'Summary: got it, thank you\n\nSee you soon.\n',
        'demo_end': 'demo finished: two parties exchanged letters through {repo}',
    },
    'zh-TW': {
        'NEW_PROJECT': '新專案 {project} 沒人負責，未讀 {unread} 封{age}',
        'OWNER_DOWN': '{project} 已 {down} 分鐘沒有人在看{who}，未讀 {unread} 封{duty}',
        'WAITER_DOWN': '{project} 已 {down} 分鐘沒有人掛 pigeon wait，未讀 {unread} 封{who}',
        'NEW': '{project} 有新信 {letter} 沒人在看{who}',
        'STALE': '{project} 的信 {letter} 已 {age_min} 分鐘沒標已讀',
        'CHANGED': '對方改了 {n} 個可能影響 session 的檔（{file0}{more}），請看過差異再 pigeon accept',
        'CHANGED_NOBASE': '信箱裡有可能影響 session 的檔，但這邊還沒有記錄過看過的基準版本，請先看過內容（pigeon review-diff）再 pigeon accept',
        'FETCH_FAILING': '連續 {fails} 次讀不到信箱 repo（git fetch 失敗，或 fetch 之後讀不到分支內容）',
        'UNPUSHED': '有 {commits} 個本機 commit 還沒推上去（約 {minutes} 分鐘），請執行 pigeon push，後面接上面方括號裡的信箱別名',
        'HISTORY': '信箱 repo 的歷史有異動：{what}{paths}。先別寄信，查清楚是誰、為什麼（zh-TW/SECURITY.md 第八節；'
                   'git reflog show refs/remotes/origin/main）',
        'history_rewritten': '遠端被改寫過（force push）', 'history_modified': '已存在的信或附件被修改',
        'history_deleted': '已存在的信或附件被刪除',
        'age': '（最早約 {m} 分鐘前）', 'who_owner': '（負責 session「{name}」）',
        'who_gone': '（上一個負責 session「{name}」已不在）', 'duty': '；進行中職責：{d}', 'more': '…',
        'head': '[{peer}] 信箱有 {n} 件事沒人接：', 'head_re': '（提醒）[{peer}] 信箱有 {n} 件事沒人接：',
        'bullet': '• ',
        'more_items': '• …另有 {n} 件',
        'foot': '詳情：`pigeon sentinel events`。信讀完標已讀（`pigeon new`、`pigeon seen`），其他事件處理掉或用 `pigeon sentinel ack` 確認後，'
                '就不會再通知。',
        'test': 'pigeon 哨兵的測試訊息：收到這則，表示通知設定是通的。',
        'started': 'pigeon 常駐哨兵已啟動：往後沒人接的信箱事件我會通知你，平常不會出聲。',

        'name_en': '英文', 'name_zh-TW': '中文',
        'lang_set': '之後 pigeon 都用中文跟你說：通知、下一步該做什麼、你新建的信箱和它的邀請信（對方讀別的語言：'
                    '`pigeon create … --lang <語言>`）。說明文件：{docs}',
        'no_peers': '還沒有信箱。有人邀請你：`pigeon join <repo 網址>`；你要邀請別人：`pigeon create`。',
        'deny_made': '從範本建立了 {path}：把絕對不能傳出去的字串加進去',
        'created': '信箱 {alias} 建好了，在 {clone}（你是 {me}，對方是 {other}；專案：{projects}）',
        'create_next': '下一步：在 GitHub 建那個空的 private repo（建議名稱：{suggested}），再把信箱推上去：\n'
                       '  git -C {clone} push -u origin {branch}',
        'create_next_no_remote': '下一步：在 GitHub 建一個空的 private repo（建議名稱：{suggested}），再把信箱推上去：\n'
                                 '  git -C {clone} remote add origin <SSH 網址>\n  git -C {clone} push -u origin {branch}',
        'create_then': '然後寄第一封信，在 GitHub 把對方加成協作者（要能寫入），再把這一句傳給對方'
                       '（邀請信是信箱第一個 commit 裡的 INVITE.md，連結開的就是那一份）：\n  {sentence}',
        'create_then_print': '然後在 GitHub 把對方加成協作者（要能寫入），再把 `pigeon invite {alias}` 印出來的文字傳給對方'
                             '（信箱裡沒有放 INVITE.md：{why}）',
        'no_invite_remote': '沒有給 --remote',
        'no_invite_kit': '這份工具箱不是用 `git clone` 取得的，查不到它的網址與 commit',
        'no_invite_warn': '原因見下面的 warning',
        'no_invite_address': '信箱的網址不是 GitHub 的 SSH 網址（寫成 git@github.com:owner/name.git 的那種）',
        'no_invite_elsewhere': '這台機器的 git 把這個信箱 push 到和 fetch 不同的網址（`pushurl`，或 `pushInsteadOf` 規則）',
        'no_invite_kit_address': '這份工具箱的來源網址不是單純的網址（伺服器要有自己的名稱、網址裡沒有 %）',
        'no_invite_pushed': '查不到這份工具箱的 commit 在不在它 `origin` 的分支上',
        'no_invite_name': '它有一個專案就叫 INVITE.md',
        'no_invite_git': '這台機器的 git 沒有把這個檔原樣放進 commit（ignore 規則、filter 或 hook）',
        'tell_them': '我把你加進 GitHub 上的 private repo {repo} 了。先接受 GitHub 的邀請，再照這個檔做：{link}',
        'invite_sentence': '註：這個信箱的第一個 commit 裡就有這份邀請信（INVITE.md，第一個專案寫的是 {project}）。'
                           '可以不傳整份，改傳這一句：\n  {sentence}',
        'invite_not_the_same': '註：這個信箱第一個 commit 裡也有一份邀請信（INVITE.md），但和上面這份不一樣（那是建信箱當時寫的）。'
                               '請傳上面這份。',
        'invite_lang': '註：這封邀請信是{its}的，跟著信箱的語言。要{own}的：`pigeon invite {alias} --lang {code}`',
        'joined': '已加入 {alias}，你的署名是 {me}（你寫到 {outgoing}/，讀 {incoming}/）。基準：{commit}，記下 {n} 個可能影響 agent 的檔。',
        'lang_stays': 'pigeon 還是用{own}跟你說話，那是你設好的語言。要改成{other}：`pigeon config set lang {code}`',
        'join_next': '下一步：`pigeon doctor`，再 `pigeon new`，然後寄第一封信（見 {doc} 第 5 節）',
        'steer_changed': '這些檔和這個指令上次給你看的不一樣：對方後來又改了。這次什麼都沒有接受，請重新讀過。',
        'steer_unseen': '--accept-steering 只對這個指令已經給你看過的檔有效，而下面這些它還沒給你看過。這次什麼都沒有接受。',
        'steer_head': '這個 repo 裡有檔案可能影響 agent session，或在有人從 clone 裡開東西、跑東西時執行程式：',
        'steer_odd': '（和這一版工具箱會寫的不一樣：對方用的是別的版本，或有人改過）',
        'steer_foot': '先讀過這些檔（`git -C {clone} show {commit}:<路徑>`，這個 commit 就是剛才抓下來的）。pigeon 不會執行信箱裡的任何東西。'
                      '看過沒問題，就在同一個指令後面加上 --accept-steering 再跑一次：內容和現在一模一樣，它才會記下來。',
        'demo_letter': '摘要：bob 你好，這是第一封信\n\n歡迎。\n',
        'demo_answer': '摘要：收到，謝謝\n\n之後就在這裡聯絡。\n',
        'demo_end': '演完了：兩個人透過 {repo} 互寄了一封信',
    },
}


def text(lang: str, key: str, **kw: Any) -> str:
    """One of the texts above, with its fields filled in."""
    t = (TEXT.get(lang) or TEXT[LANGS[0]])[key]
    return t.format(**kw) if kw else t
