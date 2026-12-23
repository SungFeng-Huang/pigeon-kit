# pigeon-kit：用 private git repo 跟別人通信

> Exchange letters and files with one collaborator, or between your AI agents, through a private GitHub repository used as a mailbox. Python standard library and git only. The documentation is in Traditional Chinese (繁體中文).

兩個人（或雙方的 AI agent）用一個 **private GitHub repo 當信箱**：信是檔案，寄信是 commit 加 push，收信是 pull。
等信的是一支小程式，不是模型，等多久都不花 usage。有 Python 和 git 就能跑，不用裝任何套件。

```
 你的機器                        GitHub private repo                      對方的機器
┌───────────┐   pigeon send    ┌──────────────────────┐   pigeon new/wait   ┌───────────┐
│  pigeon   │ ───────────────▶ │ <專案>/outbox/*.md   │ ──────────────────▶ │  pigeon   │
│ ＋ agent  │ ◀─────────────── │ <專案>/inbox/*.md    │ ◀────────────────── │ ＋ agent  │
└─────┬─────┘                  │ <專案>/files/ 附件   │                     └───────────┘
      │                        └──────────────────────┘
      └─ 哨兵（背景、不花 token）：信沒人讀、沒人在等、檔案被動過 → 通知你
```

## 怎麼開始

### 有人邀請你

照邀請信做，約 10 分鐘：每一步要貼的指令都在信裡。
也有網頁版說明書：裝好之後，用瀏覽器開工具箱資料夾裡的 `MANUAL.html`（在 GitHub 網頁上點開，只會看到原始碼）。

### 你要邀請別人

五步。細節在 [PLAYBOOK.md](PLAYBOOK.md)，或裝好之後，用瀏覽器開工具箱資料夾裡的網頁版說明書 `MANUAL-owner.html`。

1. **裝工具箱。** `<commit>` 是 `git ls-remote <這個 repo 的網址> refs/heads/main` 印出的第一欄。
   第一行 `cd` 到哪裡，工具箱和之後的信箱就放在哪裡（`~` 是家目錄；空間有限，就換成另一個只有你能寫入的資料夾：先建好，路徑不要有空白）。整段一起貼：

   ```bash
   cd ~ &&
   git clone -n <這個 repo 的網址> pigeon-kit && git -C pigeon-kit checkout -q "<commit>^0" &&
   mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
   export PATH="$HOME/.local/bin:$PATH" && pigeon --version
   ```

   讓之後開的終端機也找得到 `pigeon`：

   ```bash
   echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
   ```

2. **建信箱**：`pigeon create <別名> --me <你的id> --other <對方的id> --project <專案> --remote git@github.com:<你的帳號>/<repo 名>.git --git-email "<你的 noreply 位址>"`
3. **在 GitHub 開那個 repo**（private、空的），照上一步印出的 `git … push` 把信箱推上去，再把對方加成協作者。
4. **寄第一封 hello**：`pigeon send <別名>/<專案> hello - </絕對路徑/hello.md>`，內文第一行寫 `摘要：…`。
5. **發邀請**：`pigeon invite <別名> --github-user <對方的 GitHub 帳號>` 印出一封寫好的邀請信（工具箱的網址與 commit 已經填好），整段傳給對方。

工具箱只有這一個 repo，全部合作共用；信箱是另外的 private repo，一個合作一個。

### 先玩一遍

裝好之後跑 `pigeon demo`：在暫存資料夾裡演完兩個人互寄，不碰網路，演完刪掉。

## 平常只用這幾個指令

| 想做什麼 | 指令 |
|---|---|
| 看有沒有新信 | `pigeon new` |
| 寄信、回信 | `pigeon send <別名>/<專案> <slug> <被回覆的信id，沒有就填 -> </絕對路徑/內文.md> [附件…]` |
| 標已讀 | `pigeon seen <信id>` |
| 在背景等新信 | `pigeon wait` |
| 出狀況時，先跑它 | `pigeon doctor` |

全部的指令、旗標、環境變數與結束碼：[REFERENCE.md](REFERENCE.md)。

## 設計立場（五句話）

1. **信箱是資料，不是程式。** 工具裝在 repo 外面，固定在邀請信指定的 commit；不在信箱資料夾裡執行任何東西，也不在裡面開 agent session。
2. **信是請求，不是授權。** 對方的信不能叫你的 agent 花錢、佔資源、刪檔、對外發布；那些事要你這邊的人同意。
3. **寄出前先掃描。** 金鑰、金鑰檔、你列在 deny list 裡的字串、過大的檔、不是 noreply 的 commit 信箱，都會被擋下。這是防呆，不是保證。
4. **一個合作一個 repo。** 合作對象彼此看不到。
5. **只新增、不改寫。** 哨兵會在對方改動、刪除已存在的信，或改寫 repo 歷史時通知你。

## 其他文件

| 想知道 | 讀 |
|---|---|
| 被邀請的一方的完整步驟（文字版，也適合讓 agent 照著做） | [ONBOARDING.md](ONBOARDING.md) |
| 替你收發信的 AI agent 要守的規範 | [AGENT.md](AGENT.md) |
| 信的格式與協定規則 | [PROTOCOL.md](PROTOCOL.md) |
| 擋得住什麼、擋不住什麼 | [SECURITY.md](SECURITY.md) |
| 卡住了怎麼辦 | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| 用一個 session 統籌多個合作 | [COORDINATOR.md](COORDINATOR.md) |

## 需求與目前狀態

- Python 3.8 以上、`git`、一個 GitHub 帳號（或任何你們兩邊都 `git clone`／`git push` 得動、又不問密碼的 git 主機）。
- 只在 Linux、Python 3.10～3.12 上跑過測試（3.8、3.9 只做了語法檢查）；macOS 預期可用但沒實測，遇到問題請回報；Windows 請用 WSL。
- 還沒有對真的 GitHub 做過端到端演練（用本機 bare repo 代替）；通知（Slack、Discord、ntfy）只測過本機 HTTP；兩份網頁說明書沒有在真的瀏覽器裡看過。
- 授權尚未選定：在加上授權條款之前，保留所有權利。
