# 查表：指令、旗標、環境變數、結束碼

[English](../REFERENCE.md) | **繁體中文**

第一次用請先看 [README.md](README.md)。任何指令後面加 `-h` 都能看完整用法，例如 `pigeon send -h`。

## 指令

```
pigeon join <repo-url> --git-email <noreply 位址>
                                          加入別人邀請你的信箱（clone＋設定）
pigeon create <別名> --other <對方的 GitHub 帳號> --git-email <noreply 位址>
                                          開一個新信箱給合作對象（你是 owner）；加上 --remote git@github.com:…，第一個 commit 裡就有給對方的邀請信（INVITE.md），最後一行說沒放時除外
pigeon invite <別名>                      印出邀請信，由你自己傳給對方（信箱裡沒有邀請信的時候；在你跑 pigeon create 的那台機器上，確認得了第一個 commit 裡的那份還適用的話，也印出可以改傳的那一句）
pigeon doctor [<別名>]                      檢查一切是否就緒（每次出狀況先跑它；貼給別人求助時加上別名）
pigeon new [<別名>[/<專案>]]               pull 並列出未讀信
pigeon seen <信id>... | --all              標已讀（同一個 id 出現在多個專案時寫 <專案>/<信id>）
pigeon send <別名>/<專案> <slug> <re-id|-> </絕對路徑/內文.md> [附件…]
pigeon wait [<別名>[/<專案>]]              背景等信（有新信才回來；不花 token）
pigeon projects [<別名>]                   列出信箱裡有哪些專案
pigeon push <別名>                          補推上次因網路失敗而只 commit 的信（重新檢查待推的內容與推送位址）
pigeon scan <別名> </絕對路徑/檔>…
                                          照 `send` 檢查附件的方式檢查要從別的路出去的檔（例如上傳）；什麼都不寄
pigeon review-diff <別名>                   會影響 agent 的檔被改動時：看差異（最後印出你剛看的 commit）
pigeon accept <別名> --commit <sha>         人讀完之後：把剛讀的那個 commit 記成「看過了」
pigeon sentinel ensure|status|wait|…       哨兵：沒人接的信箱事件會通知你
pigeon peers list|add|set|remove          管理本機登記的信箱（`set`：單獨改某個信箱的 deny／通知頻道／大小上限…）
pigeon config | verify | demo
```

`pigeon scan` 每個檔印一行，照你給的順序：`ok       sha256 <64 個十六進位字元>  <大小>  <路徑>`，或 `blocked  <路徑>`，底下是找到的東西。`ok` 底下以 `note:` 開頭的那一行是它沒看到的部分，不算擋下。路徑一律印成一行：裡面的換行寫成 `<U+000A>`，像金鑰的字寫成 `***`。結束碼 `0` 表示每個檔都是 `ok`，`1` 表示有檔是 `blocked`。參數被拒絕時（別名的位置放了路徑、路徑不是絕對路徑或不是檔案、檔在某個信箱的 clone 裡、檔讀不了、不認得的別名），結束碼 `1`，哪個檔都沒有那一行；有別名、沒給檔，結束碼 `2`。

## 旗標

標 ⚠ 的是**人**才可以決定的旗標（agent 不自己加；[AGENT.md](AGENT.md)）。

| 指令 | 旗標 | 作用 |
|---|---|---|
| 全域 | `--home <dir>` | 設定與狀態目錄（等同 `PIGEON_HOME`） |
| 全域 | `--scope <別名,…>` | 這個行程只看得到這些信箱。環境變數 `PIGEON_SCOPE` 是上限：`--scope` 只能再縮小，不能放寬或清掉 |
| 全域 | `--version` | 印版本號 |
| `join` | `--alias <別名>` | 這個信箱在本機的名字（不給：由 repo 名推出） |
| `join` `create` | `--me <署名>` | 你在信上的署名（不給：你的 GitHub 帳號名，取自 `--git-email` 的 noreply 位址；沒有給 noreply 位址就要自己寫） |
| `join` | `--role owner\|guest` `--other <署名>` | 只有 repo 裡沒有 `mailbox.json`、或它沒寫清楚是哪兩方時才要寫：你是哪一方、對方的署名 |
| `join` | ⚠ `--accept-steering` | 接受會影響 agent 的檔：人讀過那些檔之後才用 |
| `create` | `--other <對方的 GitHub 帳號>` | 對方在信上的署名（必填；也可以是別的短名字） |
| `create` | `--remote <網址>` `--project <專案>` | 信箱 repo 的網址（那個空的 repo 要自己到 GitHub 建）、一開始就建好的專案（可以寫好幾個） |
| `join` `create` | `--dir <資料夾>` | clone 放在哪裡（預設：工具箱旁邊的 `pigeon/<別名>`） |
| `join` `create` | `--git-email` `--git-name` | 這個信箱 clone 的 commit 身分（GitHub 上要用 noreply 位址） |
| `create` | `--lang en\|zh-TW` | 這個信箱的語言（裡面的 `README.md`、`PROTOCOL.md`，還有邀請信），對方讀的和你不一樣時用（不給：你自己的語言，見下面「語言」） |
| `join` | `--lang en\|zh-TW` | pigeon 跟你說話的語言，還沒設過才有作用（不給：和這個信箱一樣）。要換，隨時用 `pigeon config set lang` |
| `join` `create` `peers add` | `--branch` `--trailer` | 信箱的分支（不給：`join` 用 repo 的預設分支，另外兩個用 `main`）、加在每個 commit 訊息最後的一行 trailer（`名稱: 文字`，單行；它跟 commit 一起送出去，所以也過寄出前檢查） |
| `join` `create` `peers add` | `--require-noreply auto\|yes\|no` | 要不要檢查 noreply 位址（`auto`：遠端是 github.com 才檢查） |
| `join` `create` `peers add` | `--id-offset <時差>` | 信 id 用的時區，例如 `+08:00`（不給：`join` 和 `peers add` 照 `mailbox.json`，`create` 照這台機器） |
| `join` `create` `peers add` | `--force` | 覆蓋本機同名的信箱設定（`peers add`：沒再寫的選項保留舊值） |
| `invite` | `--project <專案>` | 填進邀請信的第一個專案（信箱裡只有一個專案時會自動帶入） |
| `invite` | `--kit-url <網址>` `--kit-commit <commit>` | 填進邀請信：工具箱的網址與 commit（不給：取自你正在用的這份工具箱） |
| `invite` | `--lang en\|zh-TW` | 這封邀請信的語言（不給：信箱的語言） |
| `seen` | `--all` | 全部標已讀 |
| `seen` | `--peer <別名>` `--project <專案>` | 只限這個信箱、這個專案 |
| `send` | `--peer <別名>` | 專案前面沒寫別名時，指明是哪個信箱 |
| `send` | `--new-project` | 允許寄到還不存在的專案（防打錯字） |
| `send` | `--auto` | 程式依固定格式產生的信，依 `policy.json` 檢查 |
| `send` `push` | ⚠ `--allow-internal` | deny list 命中仍寄出（`push` 推送前會從 commit 本身再掃一次，命中時同樣要它）：人看過那份確切的檔之後才用；金鑰與金鑰檔名沒有旗標能繞過 |
| `send` | ⚠ `--allow-clone-path` | 內文或附件取自某個信箱 clone 裡（預設擋，因為那是別的合作的資料）；scoped session 裡會被拒，要由人在沒有 scope 的 shell 下 |
| `send` | ⚠ `--allow-no-summary` | 允許第一行不是 `摘要：…` |
| `wait` | `--poll N` | 幾秒看一次（預設 60；等同 `PIGEON_POLL`） |
| `accept` | `--commit <sha>` | 記下人讀過的**那個** commit（`review-diff` 最後印的 sha）；不加時記的是 `origin/<分支>` 目前的樣子，而且不會先 fetch |
| `peers add` | `--clone <資料夾>` `--me` `--other` `--role owner\|guest` | 登記一個**已經存在**的 clone（不 clone、也不跑 `join` 的檢查；例如手動 clone 的、或搬了位置的） |
| `peers add` | `--seen <檔>` `--baseline-dir <資料夾>` | 沿用既有的已讀檔、基準資料夾（從較早的同類信箱工具接手時用） |
| `peers add` `peers set` | `--deny <檔>` | 這個信箱自己的 deny list（加在全域那份之外） |
| `peers set` | `--no-deny` `--notify` `--no-notify` `--trailer` `--require-noreply` `--max-bytes` | 單獨改某個信箱（[PLAYBOOK.md](PLAYBOOK.md)） |
| `sentinel ensure` | `--quiet` | 沒事就不出聲 |
| `sentinel ensure` `sentinel daemon` | `--poll N` | 哨兵幾秒一輪（預設 60）。`daemon` 是 `ensure` 在背景啟動的那支，平常不用自己跑 |
| `sentinel wait` | `--peer` `--max-seconds N` `--no-ensure` | 只等某個信箱；等不到事件就在 N 秒後印 `PIGEON_SENTINEL_IDLE` 並結束（那一刻沒有哨兵則印 `PIGEON_SENTINEL_DOWN`、結束碼 5）；不替我啟動哨兵 |
| `sentinel status` `sentinel events` | `--json` | 給程式讀的輸出 |
| `sentinel events` | `--all` | 最近 50 筆，含已經結案的 |
| `sentinel ack` | `--all` | 把還沒結案的事件全部結案 |
| `sentinel registry set` | `--watch` `--no-watch` | 這個專案要不要一直有人在等 |
| `sentinel registry set` | `--duty "<一句話>"` `--clear-duties` | 加一項進行中的職責（可以寫好幾個；有職責的專案就該有人在等）、清掉全部職責 |
| `sentinel registry set` | `--status active\|archived` `--note "<文字>"` | `archived`＝這個專案結束了，哨兵不再提醒；`registry show` 會印的備註 |
| `sentinel status` `sentinel events` `sentinel ack` `sentinel once` `sentinel registry` `sentinel registry show` `sentinel registry set` | `--peer <別名>` | 只管這個信箱 |
| `sentinel test-notify` | `--peer <別名>` | 用這個信箱自己的通知頻道測試 |
| `demo` | `--keep` | 演完不刪暫存資料夾 |

`--home` 和 `--scope` 是全域旗標，放在 `pigeon` 後面、指令前面。scope 的用法見 [PLAYBOOK.md](PLAYBOOK.md) 第 10 節。

## 語言

pigeon 預設用英文。要用中文：`pigeon config set lang zh-TW`（改回英文是 `en`）；現在設的是哪一種，`pigeon doctor` 會說。設好之後（用這個指令，或由你的第一個信箱決定），只有這個指令能改它。

| 什麼 | 用哪個語言 |
|---|---|
| 給你的通知，還有 `create`、`join` 這些指令告訴你的下一步 | 你自己的語言，就是設的那一種 |
| 你建的信箱：裡面的 `README.md`、`PROTOCOL.md`，還有邀請信 | 也是你自己的語言；對方讀另一種的話，用 `pigeon create --lang` 指定。信箱建好就不變，`pigeon invite --lang` 可以單獨印一封另一種的邀請信 |
| 你加入的信箱 | 它建立時的那一種。它是你的第一個信箱、你也還沒設過語言的話，就成為你自己的語言（邀請信的指令用 `--lang` 指定了另一種，就是那一種） |
| 錯誤、警告、`pigeon doctor`、`--help` | 一律英文，方便查，也方便貼給別人看 |
| 信 | 對方看得懂的語言（你的 agent 會照 [AGENT.md](AGENT.md) 做） |
| 這些文件 | 英文在工具箱最上層，中文在 `zh-TW/`，檔名和章節都一樣 |

沒有寫明語言的（信箱的 `mailbox.json`，或已經有信箱的設定），一律算中文：那是舊版的工具箱做的。

## 東西放在哪裡

| 東西 | 位置 | 怎麼換 |
|---|---|---|
| 工具箱 | 安裝時 `cd` 到的資料夾裡的 `pigeon-kit/`（文件裡寫成 `~/pigeon-kit`） | 安裝時決定 |
| 信箱（會隨著信和附件變大） | 工具箱旁邊的 `pigeon/<別名>/`（文件裡寫成 `~/pigeon/<別名>`） | 跟著工具箱；單獨一個信箱用 `--dir`。已經建好的不會自己搬：`pigeon peers list` 會印每個信箱在哪裡 |
| 設定與狀態（很小） | `~/.config/pigeon/` | `PIGEON_HOME` |
| `pigeon` 這個指令 | `~/.local/bin/pigeon`，只是一個連結 | |

pigeon 建的資料夾權限是 0700：放在共用磁碟上，別人也進不去。

## 環境變數

| 變數 | 作用 |
|---|---|
| `PIGEON_HOME` | 設定與狀態目錄（預設 `~/.config/pigeon`，尊重 `XDG_CONFIG_HOME`）；等同 `--home` |
| `PIGEON_SCOPE` | 這個行程只看得到這些信箱（逗號分隔的別名）；等同 `--scope` |
| `PIGEON_HOST` | 等待器與哨兵登記用的這台機器的名字（預設主機名） |
| `PIGEON_SESSIONS_DIR`（或 `CLAUDE_SESSIONS_DIR`） | agent session 的登記檔目錄（預設 `~/.claude/sessions`；設 `none` 就不偵測負責者） |
| `PIGEON_POLL` | `pigeon wait` 每幾秒看一次（預設 60） |
| `PIGEON_PUSH_DELAY` | 推送失敗重試的間隔秒數（預設 3） |
| `PIGEON_ALLOW_INTERNAL=1` | 同 `--allow-internal`：只在人看過那份確切檔案之後用 |

## 結束碼

| 碼 | 意思 |
|---|---|
| `0` | 成功 |
| `1` | 失敗或被擋（包括連不到遠端的 `git pull failed`） |
| `2` | 用法錯誤 |
| `3` | 信已 commit 但還沒推上去；`pigeon push` 一開頭就連不到遠端；`review-diff` 抓不到最新的遠端狀態；哨兵的 `once`、`daemon` 發現已經有一個在跑，或 `stop` 發現它跑在別台機器上 |
| `4` | 需要人決定（包括被 scope 拒絕的指令；`create` 或 `join` 因為 noreply 規則、或會影響 agent 的檔而停下） |
| `5` | 只有 `pigeon sentinel wait`：沒有哨兵在跑 |

## 版本

版本就是 commit。`pigeon --version` 印版本號，`pigeon verify` 重新比對這份工具箱與它所在的 commit；更新的做法見 [ONBOARDING.md](ONBOARDING.md) 第 1 節（你是邀請人的話，見 [PLAYBOOK.md](PLAYBOOK.md) 第 5 節）。
協定版本 1（`mailbox.json` 的 `protocol`）。目錄與信的格式和較早、沒有 `mailbox.json` 的同類信箱相容（`pigeon join … --role … --other …` 可以加入那種 repo）。

## 自己跑測試

```bash
cd ~/pigeon-kit
for t in tests/test_*.py; do python3 -B "$t" || break; done
```
