# 開一個新合作：邀請人（owner）的固定流程

[English](../PLAYBOOK.md) | **繁體中文**

每個新合作對象照同一套走，大約 20 分鐘（不含等對方回覆）。對方那邊照邀請信做就好；每一步的細節在 [ONBOARDING.md](ONBOARDING.md)。
這份流程也有[網頁版](https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL-owner.html)，寫給你自己看：指令一鍵複製，可以先填入自己的資料。給對方的是[另一份](https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL.html)（見第 5 節）。

| # | 做什麼 | 誰 | 指令／位置 |
|---|---|---|---|
| 1 | 一次性準備：裝工具箱、補 deny list、設通知 | 你 | 第 1、7 節 |
| 2 | 決定名稱、專案、你的 agent 可以自己做到哪裡 | 你 | 第 2 節 |
| 3 | 建信箱（本機，通常帶著給對方的邀請信；加上 GitHub 空 repo） | 你 | 第 3 節 |
| 4 | 先寄第一封 `hello` | 你 | 第 4 節 |
| 5 | 把對方加進 repo，把帶著邀請信連結的那一句傳給他（工具箱的網址與版本都在邀請信裡），等對方回信驗收 | 兩邊 | 第 5 節 |
| 6 | 指派 handler session、開哨兵 | 你 | 第 6 節 |
| 7 | 日常：事件來了才處理 | 你／agent | 第 9 節 |
| 8 | 要同時和多個人合作：隔離 | 你 | **第 10 節** |
| 9 | 結束合作：下線 | 你 | 第 11 節 |

## 1. 一次性準備

工具箱是一個公開的 git repo：把最新的一版 clone 下來，再讓 `pigeon` 變成指令。

第一行 `cd` 到哪裡，工具箱和之後的信箱就放在哪裡。家目錄空間有限的話，把 `~` 換成另一個只有你能寫入的資料夾（先建好，路徑不要有空白；這份文件後面的 `~/pigeon-kit`、`~/pigeon` 也跟著換）。

整段一起貼。最後印出 `pigeon-kit` 加版本號，和一行「之後 pigeon 都用中文跟你說」，就成功了；中間任何一步失敗，後面都不會執行。

```bash
cd ~ &&
git clone https://github.com/SungFeng-Huang/pigeon-kit.git &&
mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
export PATH="$HOME/.local/bin:$PATH" && pigeon --version && pigeon config set lang zh-TW
```

讓之後開的終端機也找得到 `pigeon`：

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
```

- 印出 `already exists`：`~/pigeon-kit` 已經有一份。先 `mv ~/pigeon-kit ~/pigeon-kit.old` 搬開，再貼一次。
- 最後那句 `pigeon config set lang zh-TW` 讓 pigeon 用中文（預設是英文）；它決定哪些東西，見 [REFERENCE.md](REFERENCE.md) 的「語言」。
- 這樣裝等於信任那個 repo 現在的內容（[SECURITY.md](SECURITY.md) 第三節）。維護者另外指定了一個 commit 的話，改照 [ONBOARDING.md](ONBOARDING.md) 第 1 節那一段裝。
- **deny list**：`~/.config/pigeon/deny.txt`（第一次 `create` 或 `join` 時自動從範本建立）。每行一個正規表示式（不分大小寫），出現在任何信或附件（含 tar／zip 裡面的檔，和 PDF 裡的字）就拒絕寄出。PDF 裡的字要這台機器有 `pdftotext` 或 `gs` 才看得到，`pigeon doctor` 會說有沒有。
  預設擋私有 IP 與家目錄路徑；**補上你自己的**：公司內部網域、主機名、帳號、專案代號、未公開的名稱。這份清單只有你知道該放什麼，工具箱無法替你想。
  某個對象專屬的額外字串（例如「別的合作對象的專案名」）可以另放一個檔，用 `pigeon peers set <別名> --deny <檔案路徑>` 掛到那個信箱（拿掉：`--no-deny`）；它**只會增加**限制，永遠不能放寬全域清單。
- **GitHub noreply 位址**：到 <https://github.com/settings/emails> 複製，格式 `<數字>+<帳號>@users.noreply.github.com`。頁面上的選項都不用勾：「Keep my email addresses private」只管你在 GitHub 網頁上做的 commit，而且對你所有的 repo 生效。
- 本機這邊沒有 `gh` 也沒關係：建 repo 與加協作者都在 GitHub 網頁上做。

## 2. 決定三件事

1. **別名與 repo 名**：別名是你本機叫它的名字（`--alias`，英數 `_` `-`）。repo 名建議 `<我>-<對方>` 全小寫（`pigeon create` 會印出建議值），例如 `acme-bob`。**一個合作關係一個 repo。**
2. **專案**：信箱裡的第一層資料夾，每個專案各自往來（`outbox/`、`inbox/`、`files/`）。先開一個，之後 `pigeon send --new-project` 隨時加。
3. **你的 agent 可以自己做到哪裡**。預設是這樣（完整的規矩在 [AGENT.md](AGENT.md) 第一節，對方那邊也是同一份）：

   | 怎麼做 | 哪些事 |
   |---|---|
   | **直接做、直接寄，做完告訴你** | 回信：進度、確認、回答問題、安排往來，附件也是；不花錢的工作（在不另外收費的機器或叢集上跑 job，答應對方要跑也算）；跑對方附的腳本（它先整份讀過）；在專案資料夾裡改權限、刪有備份的檔 |
   | **先問你** | 花錢（付費 API、會花 token 的指令、按用量收費的機器）；在專案資料夾（你開 session 的資料夾）以外刪檔、改權限；對外發布 |
   | **永遠不寄** | 金鑰與憑證、內部主機名／IP／帳號、他人或別的合作對象的資料、未公開名稱 |

   - 想管得更嚴，開 session 時跟它說，例如「每封信先給我看」「不要跑對方附的腳本」。後面這一項的風險見 [SECURITY.md](SECURITY.md) 第一節。
   - 專案資料夾裡的檔，git 上推過現在這個內容，或別的地方有一份相同的，才算有備份。沒有備份的不刪（同一次執行自己產生的暫存檔除外）：留在原地；擋到 job 的，移到這個專案放備份的地方（還沒有的話，就是最上層的 `_backup/`），並告訴你。那裡什麼時候清，由你決定。
   - 可能停在同意視窗的事（Google Drive、Google Docs 上的任何動作，和其他已知會先問你同意的），它不在收信的 session 裡做：你不在電腦前時，那個 session 會整個停住，等你回來按；另開一個 session 做也沒有用，同意視窗只是換到那裡跳。這種事交給你的 app 的排程任務：時間到了 app 自己啟動，本來就是給沒有人在的時候用的。那個任務是你的：照 `zh-TW/templates/HANDOVER-TASK.md` 建一次，再把那一頁列的幾件事告訴 agent。任務現在做的事都在雲端硬碟上的一個資料夾裡，一個專案一個：把檔放進去、把檔做成 Google 文件或 Google 試算表、在它做的文件和試算表最後加內容、列出裡面有什麼、把裡面的檔取回來。專案第一次要放東西時，任務在你選的資料夾裡替它建一個，之後要搬、改名、分享給誰都隨你。agent 先用 `pigeon scan` 檢查要放上去的檔（和信的附件同一道，包含你的 deny list），再把請求放進交接處，任務下一次跑的時候處理，agent 再把結果告訴你、把它放的東西清掉。所以最快也要等到下一次跑；每次跑都會用到一些 token，沒事做的那一次用得很少。任務做不了或沒做成的事，以及還沒有任務的時候，agent 都不會自己做，只會告訴你。
   - 寄出前沒有人會再看一次，所以**永遠不寄的那些字串，先寫進 deny list**。

   **程式自己寄的狀態信（選用）**：不是 agent，而是你的腳本要定時寄固定格式的進度，才需要 `pigeon send --auto`。允許的格式放在 `~/.config/pigeon/state/<別名>/policy.json`（只有你編輯；範例在 `zh-TW/templates/policy.example.json`，用 `install -m 600 <範例> <目的地>` 複製，檔案才會是只有你能讀，`pigeon doctor` 也才不會為它發 warn）。沒有這個檔，`--auto` 一律被拒。格式：`{"auto": {"allow": true, "slug_prefix": "status-auto", "max_body_bytes": 800, "attachments": false, "line_regexes": ["…"]}}`——信的 slug 要以 `slug_prefix` 開頭、內文不超過 `max_body_bytes`、不帶附件（除非 `attachments` 設 `true`）；內文**每個非空行都要整行符合**其中一條 `line_regexes`（Python 正規表示式，整行比對，所以全形／半形的括號與冒號要和範例一致）。不符就整封拒絕；`--auto` 只是多一道格式限制：摘要行也在這道限制裡（它是唯一能放自由文字的位置，所以範例只收 `摘要：第 N 輪開始／執行中／完成／失敗` 這幾種句型，你的任務能多緊就多緊，不要放寬成 `.*`）；金鑰、deny list 等一般的寄出前檢查照樣要過。

## 3. 建信箱

```bash
pigeon create <別名> --other <對方的 GitHub 帳號> --project <第一個專案> \
    --remote git@github.com:<你的帳號>/<repo名>.git --git-email "<你的 noreply 位址>" [--lang en] [--id-offset +08:00]
```

- **署名**：信上用 GitHub 帳號名署名。對方是 `--other` 寫的那個，你是 noreply 位址裡的那個。想用別的名字（例如團隊名），自己的加 `--me <署名>`，對方的直接寫在 `--other`（英數、`_`、`-`，最長 39 字）。署名會留在每一封信裡，不要用 email 位址。
- `--lang en`：對方讀英文就加上，信箱裡的 `README.md`、`PROTOCOL.md` 和邀請信會是英文的。不加，就用你自己的語言，也就是用 `pigeon config set lang` 選的那個。
- `--id-offset`：信的 id 與時間用的 UTC 時差，**兩邊共用**（寫在 `mailbox.json`）。預設用這台機器的。兩邊在不同時區也沒關係，只是要約定同一個。
- 它在 `~/pigeon/<別名>/` 做出本機 git repo（含 `mailbox.json`、`README.md`、`PROTOCOL.md`、各專案資料夾）並記下「人看過的檔案」基準。
- **看它印的最後一行**，有兩種：
  - **一句話，結尾是一個連結**：信箱的第一個 commit 裡有 `INVITE.md`（給對方的邀請信，你正在用的這份工具箱的網址與 commit 已經填好）。這一句就是第 5 節要傳給對方的，現在就複製下來。
  - **提到 `pigeon invite`**：信箱裡沒有放 `INVITE.md`，那一行寫了原因（沒給 `--remote` 就是這一種）。信箱照常能用，邀請改照第 5 節「信箱裡沒有邀請信的時候」發；`INVITE.md` 之後不會再補進信箱。
  - 那個原因是「git 把這個信箱 push 到和 fetch 不同的網址」時，才要多做一件事：那是你這台機器的 git 設定造成的。做下面的 push 之前，照 [TROUBLESHOOTING.md](TROUBLESHOOTING.md) 第二節 `fetches from … but pushes to …` 那一列改成同一個網址（留 fetch 的那一個：邀請信和之後的信認的都是它）。
- `pigeon create` 如果直接停下來，說這台機器的 git 自己往信箱放了檔案或加了 commit，那是 hook 做的，信箱沒有建：照訊息說的處理，再跑一次。

然後在 GitHub 網頁：

1. New repository → 名稱和 `--remote` 裡寫的一樣（沒給 `--remote`：用 `pigeon create` 建議的名稱）→ **Private** → **不要**勾 README／.gitignore／license（要空的）。
2. 回到終端機推第一次（沒給 `--remote`：先告訴 git 那個 repo 在哪裡，`git -C ~/pigeon/<別名> remote add origin git@github.com:<你的帳號>/<repo名>.git`；`pigeon create` 也印了這兩行）：

   ```bash
   git -C ~/pigeon/<別名> push -u origin main
   ```

## 4. 先寄第一封 hello

在把對方加進 repo 之前先寄：對方照邀請信做到「讀我的第一封信」時，要讀到的就是它。對方讀英文的話，信就用英文寫，第一行寫成 `Summary: …`。

```bash
mkdir -p ~/pigeon-work
cat > ~/pigeon-work/hello.md <<'EOF'
摘要：歡迎，這是第一封信，回我一句就代表收發都通了。
之後的往來都在這個信箱，規則見 PROTOCOL.md。
EOF
pigeon send <別名>/<專案> hello - ~/pigeon-work/hello.md
```

`~/pigeon-work` 是你自己的工作資料夾：信的草稿和附件放這裡，不要放在信箱 clone（`~/pigeon/<別名>`）裡。

## 5. 把對方加進 repo，把那一句傳給對方，等對方回信驗收

1. 在 GitHub 網頁：Repo → Settings → Collaborators → Add people → 輸入對方的 GitHub 帳號（只有他的 email 也可以邀請）。個人帳號的 repo 沒有權限可選，加進去就能寫；組織的 repo 才要選，選 **Write**。
2. 用對方認得是你的方式（訊息、信），**親自**把 `pigeon create` 最後印的那一句**原樣**傳給對方（最後一行說的是 `pigeon invite`：看下面「信箱裡沒有邀請信的時候」）。它用的是信箱的語言，結尾的連結開的是你信箱第一個 commit 裡的 `INVITE.md`，對方要照做的每一步都在裡面。下面的例子是縮短過的：`0a1b2c3…` 那裡，你的那一句是 commit 的完整編號（40 個字）。

   ```
   我把你加進 GitHub 上的 private repo acme/acme-bob 了。先接受 GitHub 的邀請，再照這個檔做：https://github.com/acme/acme-bob/blob/0a1b2c3…/INVITE.md
   ```

邀請這樣就發完了。關於這一句：

- **為什麼要原樣、親自傳**：能寫入信箱的人之後改得了 repo 最上層的那個檔，改不了這個連結開出來的內容；repo 裡的檔案也看不出是誰放的，對方是靠你這則訊息，才知道那些指令真的是你給的。不要改寫成「照說明書做」或「去 repo 裡找 INVITE.md」：**說明書不是信任根**，第一次安裝照的是邀請信裡的指令。
- **對方什麼時候打得開**：你把信箱推上去（第 3 節）、對方也接受了 GitHub 的邀請之後。對方說打不開，先確認這兩件事都做了，再把同一句原樣傳一次；還是打不開，就改傳整封邀請信（下面「信箱裡沒有邀請信的時候」）。對方那邊可以先查的幾項在 [TROUBLESHOOTING.md](TROUBLESHOOTING.md) 第一節。
- **那一句沒留下來**（終端機關了）：跑 `pigeon invite <別名>`。它確認得了第一個 commit 裡的那份邀請信還適用時（只有在你跑 `pigeon create` 的那台機器上確認得了），會在邀請信下面再印一次這一句：這時傳那一句就好，不用傳上面的整封。沒有印，就改傳整封邀請信。
- 想讓對方先看看，可以給對方網頁版說明書：[中文](https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL.html)或[英文](https://sungfeng-huang.github.io/pigeon-kit/MANUAL.html)（裡面沒有這次邀請的任何資料）。

然後等對方回信（背景執行；不花 token）：

```bash
pigeon wait <別名>
```

驗收清單（全打勾才算開通）：

- [ ] 對方 `pigeon doctor` 全 ok（請他貼 `pigeon doctor <別名>` 的輸出）
- [ ] 對方回了信，你 `pigeon new` 看得到、`pigeon seen` 標已讀
- [ ] 兩邊的 commit email 都是 noreply 位址（GitHub 網頁看 commit 作者）
- [ ] 對方知道 `CHANGED` 的處理方式、知道信是請求不是授權（把 ONBOARDING 末尾的規則貼給他即可）

**信箱裡沒有邀請信的時候**（`pigeon create` 的最後一行提到 `pigeon invite`，並寫出原因）：協作者照上面第 1 點加；第 2 點改成由你自己把**整封邀請信**傳給對方。其餘都一樣。邀請信這樣印出來：

```bash
pigeon invite <別名>
```

**工具箱的網址與 commit 會自動填好**（取自你正在用的這份工具箱；也可以用 `--kit-url`、`--kit-commit` 指定，commit 要寫完整的 40 位）。傳出去之前：

- 終端機印出 `warning:` 的話，先處理：
  - 有哪幾項沒填：邀請信裡那一格會留著 `<…>` 佔位文字。補上 `--kit-url`、`--kit-commit` 或 `--project`（信箱裡不只一個專案時）再跑一次；不要把留著佔位的邀請傳出去。（`<你的 noreply 位址>`、`<我那封信的 id>` 這類是給對方填的，不用管。）
  - 你的工具箱有改動，或它的 commit 還沒推上去：對方拿不到你這一份。把 `~/pigeon-kit` 搬開，照第 1 節重裝，再跑一次。
  - 主機名稱沒有點（像 `git@gitserver:…`）：多半只有你這台機器或你們的內網認得。對方用不了的話，把網址改成完整的主機名稱（工具箱用 `--kit-url`，信箱用 `git remote set-url`），再跑一次。
  - 你這台機器的 git 規則（`insteadOf`）把網址換成別的地方：邀請信寫的是 git 實際在用的那個。對方用那個也到得了，就不用管。對方該用另一個的話，改那條規則（`git config --show-origin --get-regexp 'insteadof$'` 會列出它在哪個檔；工具箱的網址也可以用 `--kit-url` 指定），再跑一次。
  - 這段文字過不了信要過的檢查，或檢查沒辦法看它：裡面有你 deny list 上的字、像金鑰的字串（信箱或專案的名稱、網址），或 deny list 裡有一行不是合法的正規表示式（這時等於沒檢查）。邀請信和信一樣是從你這邊出去的：先弄清楚，再跑一次。
- 工具箱的 repo 是公開的，對方直接 `clone` 得下來。你改用自己放的一份（`--kit-url`）時：先跟他說，邀請信上的網址會和說明書寫的不一樣；也要確定他讀得到（公開，或放在組織底下、只給他 **Read**）。**不要在個人帳號的 private repo 把他加成協作者**：那裡沒有唯讀的協作者，他會拿到寫入權限，能改大家更新時拿到的工具箱。

都沒有要處理的了，把印出來的整段原樣複製，傳給對方。要改的都改在參數或 git 的設定上、再跑一次，不要手改印出來的文字。

**之後要更新工具箱**：你自己這份用 `git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q refs/remotes/origin/main` 換到最新的一版，再 `pigeon verify`，它會印出那是哪個 commit。然後寄信請**每一個對方**也更新（修正要兩邊都換新才完整），信裡附上那個 commit 與他要做的指令：`git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q "<新 commit>^0"`，再 `pigeon verify`。有開哨兵的機器，更新後要 `pigeon sentinel stop` 再 `pigeon sentinel ensure`（在跑的還是舊的那一版）。

## 6. 指派 handler session 與哨兵

- **handler session**：替這個信箱收發信的 agent session，在你**自己的**工作資料夾開（不在信箱 clone 裡），用 scope 啟動：

  ```bash
  PIGEON_SCOPE=<別名> <你的 agent 指令>
  ```

  開場請它讀 [AGENT.md](AGENT.md)，照裡面的第二節開工。它會先用三行告訴你：哪三種事先問你、哪些它直接做、可能停在同意視窗的事怎麼做。不對就當場糾正；它會記下來，之後的 session 也照這個。接著它跑 `pigeon doctor`、`pigeon new`，處理完未讀信，在背景掛 `pigeon wait <別名>`。
- **哨兵**：`pigeon sentinel ensure`（每個 home 一個，所有信箱共用，不用每個對象各起一個）。有事件沒人接，它會通知你。
- 告訴哨兵哪些專案一定要有人在等、有什麼進行中的職責（沒設的話，只有「有信放著沒讀」會提醒你；曾經有等待器的專案才會有「沒人在等了」的提醒）：

  ```bash
  pigeon sentinel registry set <別名>/<專案> --watch --duty "兩天內回覆結果"
  ```

  專案結束、不用再追蹤：`pigeon sentinel registry set <別名>/<專案> --status archived`。

## 7. 通知頻道

哨兵通知你的方式寫在設定的 `notify`（全域）；某個對象想走自己的頻道就在那個 peer 加 `notify`。有兩種，設好**一定要測**：`pigeon sentinel test-notify`。

**(a) 任何指令**：`{message}` 會被換成文字，以參數傳（不經 shell）。

```bash
pigeon config set notify '{"command": ["notify-send", "pigeon", "{message}"]}'
```

macOS 範例（以參數傳給 AppleScript，不要把訊息拼進 AppleScript 字串；此範例未在本工具箱的測試機上驗證）：

```bash
pigeon config set notify '{"command": ["osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title \"pigeon\"", "-e", "end run", "{message}"]}'
```

**(b) webhook**（Slack／Discord／ntfy／一般 JSON）：網址放在權限 600 的檔案，不要寫進設定。貼上這一行，它會停著等你輸入：貼上 webhook 網址，按 Enter，再按 Ctrl-D（這樣網址不會進 shell 歷史紀錄）。

```bash
( umask 077; mkdir -p ~/.config/pigeon; cat > ~/.config/pigeon/webhook.url )
```

然後設定頻道，`kind` 是 `slack`、`discord`、`ntfy` 或 `json`：

```bash
pigeon config set notify '{"webhook": {"kind": "slack", "url_file": "~/.config/pigeon/webhook.url"}}'
```

webhook 網址也可以放在環境變數：把 `"url_file": …` 換成 `"url_env": "<變數名>"`。網址（環境變數的值，或檔案的內容）原樣使用，不修剪：只有檔案結尾的**一個**換行會被拿掉；網址裡或前後有其他空白、換行、看不見的字元，都會被拒絕（`test-notify` 會說是第幾個字元，不會印出網址）。常駐的哨兵啟動時只帶 `PATH`、`HOME` 等少數變數，再**加上設定裡用 `url_env` 指名的這一個**（取啟動它那一刻、那個 shell 裡的值）：`test-notify` 在你自己的終端機裡跑，變數在就會通過；變數是哨兵已經在跑之後才設的，要 `pigeon sentinel stop` 再 `ensure` 才拿得到。webhook 要自己回 2xx：pigeon 不跟隨轉址（被轉址的 POST 會變成沒有內文的 GET，落在別處回 200 也不算送到），那樣算沒送到，`test-notify` 會說是轉址；網址只收 `http`／`https`。

通知文字只含別名、專案名、信 id、件數、經過的分鐘數、你在 registry 設的 `--duty` 原文、負責 session 的名稱，以及 `CHANGED`／`HISTORY` 事件裡被動到的檔案路徑，**不含信件內文與摘要**；所以不要把機密寫進 `--duty`、slug、專案名。預算：每個信箱每小時 4 則、每天 12 則，全部合計每小時 12 則、每天 40 則；同一件事最多通知 3 次（間隔 6 小時）；以上是預設，都可以調（見下表）。一件事先給負責的 session 一段寬限時間，沒人處理才通知你。

某個對象想走自己的頻道（例如這個合作的通知進另一個 Slack 頻道）：

```bash
pigeon peers set <別名> --notify '{"webhook": {"kind": "ntfy", "url_file": "~/.config/pigeon/acme-bob.url"}}'
pigeon sentinel test-notify --peer <別名>
```

加了 `--peer` 測的是這個信箱自己的頻道，不加測的是全域頻道。要改回全域頻道：`pigeon peers set <別名> --no-notify`。

### 可以調的數字

都放在設定的 `sentinel` 區，用 `pigeon config set sentinel.<名稱> <值>` 改（單一數字直接寫；清單寫成 JSON，例如 `pigeon config set sentinel.stale '[60, 240, 2880]'`）。改了下一輪就生效，不必重啟哨兵。寫錯名稱或值會直接被拒絕，不會存進去。

| 名稱 | 預設 | 意思 |
|---|---|---|
| `poll` | `60` | 幾秒檢查一輪（`pigeon sentinel ensure --poll N` 可臨時指定，試東西時用）。要是大於 0、不超過 86400（一天）的有限數字；`inf`、`nan`、0、負數與更大的值都會被拒絕 |
| `stale` | `[30, 120, 1440]` | 信放著沒標已讀幾分鐘：先提醒負責 session，之後通知你 |
| `waiter` | `[15, 60]` | 負責 session 還活著、但沒有 `pigeon wait` 在等，幾分鐘後提醒、通知 |
| `owner` | `[5, 60, 1440, 2880, …, 10080]` | 「預期有人看」的專案（有職責、設了 `--watch`、或曾有等待器）沒有人在看了：幾分鐘後第一次、第二次，之後約每天一次，最久 7 天。沒有任何 session 資訊時同樣會發（那就是直接通知你） |
| `unpushed` | `[10, 120]` | 信 commit 了卻推不上去，幾分鐘後通知 |
| `grace_attending_human`／`grace_attending_window` | `300`／`900` | 有 session 在聽（掛著 `pigeon sentinel wait` 或剛被叫醒）時，事件要放幾秒沒人處理才通知你：前者是只有人能決定的事，後者是 session 能處理的事 |
| `grace_away_human`／`grace_away_window` | `120`／`300` | 同上，但沒有 session 在聽時 |
| `remind_s`／`remind_max` | `21600`／`2` | 同一件事的提醒間隔（秒）與第一次之後最多再提醒幾次 |
| `rate_hour`／`rate_day` | `4`／`12` | 每個信箱每小時、每天最多通知幾則 |
| `rate_hour_total`／`rate_day_total` | `12`／`40` | 全部信箱合計 |
| `fetch_timeout`／`fetch_fail_limit` | `90`／`30` | 一次 `git fetch` 最久幾秒；連續幾輪取不到就報 `FETCH_FAILING`（單位是輪，不是分鐘：輪詢 60 秒時約 30 分鐘） |
| `sessions_dir` | `~/.claude/sessions`（存在才用） | agent session 登記自己的資料夾；設成 `none` 就不辨認負責 session，所有事件都直接升級給你 |

其餘（`new_grace_min`、`notify_fail_max`、`listener_fresh_s`、`woken_s`、`listen_poll_s`、`wait_down_s`、`redeliver_s`、`ensure_wait_s`）是內部節拍，不建議動；完整清單與預設值在 `pigeon_kit/sentinel_rules.py` 的 `Settings`。

## 8. 沒有 AI agent 也能用

把 agent 的部分都當作「你自己」：`pigeon new` 看信、`pigeon send` 寄信、背景（`tmux`／`screen`）掛 `pigeon wait`，哨兵會在信放著沒人讀時通知你。

## 9. 日常

- 平常什麼都不用做：哨兵和 `pigeon wait` 在背景；新信來了掛著的 `wait` 會結束並印出 `NEW …`，agent 處理後重掛。
- 你會收到的通知：新信沒人在看、信放太久、等待器掛了、對方改了會影響 agent 的檔、信沒推上去、遠端讀不到、**歷史被改**。
- 附件跟信一起寄，也跟信一樣永遠留在兩邊的 clone 裡：定稿的報告、圖、腳本，附上就好；又大、常常重做、或之後可能要收回的，放別的地方，信裡給連結。
- 每週看一次 `pigeon sentinel status`：有沒有信箱讀不到、有沒有一直沒人認領的專案。

## 10. 多個合作對象：怎麼互相隔離

**目標**：同時和 A、B、C 合作時，(1) 彼此看不到對方存在或內容；(2) 一邊出事（金鑰外洩、帳號被盜、agent 被信裡的指示帶偏）不波及其他邊；(3) 一邊吵（大量來信、掛掉）不擠掉其他邊的通知。

### 基準與已實作的三層

| 層 | 做法 | 防什麼 | 強度 |
|---|---|---|---|
| **L1 一個對象一個 repo** | 每個合作對象一個獨立 private repo，只邀請他進自己那一個 | 對方看到別人的信、別人的專案名 | **硬隔離**（GitHub 以 repo 為存取單位） |
| **L2 一個對象一個 scoped session** | handler session 用 `PIGEON_SCOPE=<別名>`：只看得到那個信箱；改設定、加減信箱被拒；附件與內文預設不得取自任何信箱 clone | agent 被信裡的指示帶去讀／寄別的對象的東西、疏忽貼錯 | 擋「疏忽與被誘導」，**不擋同一個 OS 使用者底下的惡意程式，也不擋存心清掉環境變數的行程**（見下） |
| **L3 各自獨立的 home**（甚至獨立 OS 使用者／容器） | `PIGEON_HOME` 不同：設定、狀態、哨兵、通知頻道、deny list 全部分開。**clone 不在其中**：`create`／`join` 預設把 clone 放在工具箱旁邊的 `pigeon/<別名>`，分 home 時請各給自己的 `--dir` | 設定與狀態互相影響；同機器上別的程式 | 看你怎麼分：同一個 OS 使用者底下分 home 只是整理（寄信時的 clone 防呆認得出別的 home 的 clone，但行程彼此仍讀得到檔案）；分 OS 使用者或容器才是硬隔離 |

pigeon 內部也照這個原則做：每個信箱的已讀紀錄、基準、`policy.json`、事件、哨兵狀態、通知額度都放在 `state/<別名>/` 底下，彼此不共用；通知可以各走各的頻道；一個信箱壞掉不影響其他信箱的評估。
統籌者（沒有 scope 的 session）只看哨兵事件的中繼資料（別名、專案名、信 id、件數），**不讀各信箱的信件內文**。

### 建議

- **預設 L1 ＋ L2**（成本低，已經在工具箱裡）：每個對象一個 repo、一個 handler session、一個別名。
- 對象的資料特別敏感、或你不信任某個對象的環境：**加 L3**——為他開獨立的 OS 使用者（或容器），裡面只裝他那一個信箱。
- 同一位合作者參與兩個敏感度不同的專案：**拆成兩個 repo**（對象 × 專案各一個），而不是共用一個 repo 的兩個資料夾（同一個 repo 的協作者能讀整個 repo）。

### 其他構想與取捨

| 構想 | 好處 | 壞處 | 結論 |
|---|---|---|---|
| (對象 × 專案) 各一個 repo | 隔離最細；單一專案出事影響最小 | repo 數量多、對方要 clone 多個；`peers` 變長 | 敏感度不同時才用 |
| 一個對象兩個 repo，各寫各的（對方用 deploy key 唯讀我的那個） | 可以讓「我這邊寫的檔對方不能改」 | 個人 GitHub 帳號沒有「唯讀協作者」，只能用 deploy key；流程翻倍；pigeon 目前每個信箱只有一個 clone | 暫不採用；真的需要不可竄改再考慮自架（下一列） |
| 自架 git（Gitea／gitolite）加每 repo 存取控制與 pre-receive hook | 可**強制**只新增、禁止 force push、依對象設唯讀／可寫；有稽核紀錄 | 要自己維運、對方要有帳號 | 長期、多對象、要稽核的組織值得；否則不必 |
| 單一 repo、每個對象一條分支 | 看起來簡單 | **分支不是存取邊界**：協作者讀得到全部分支 | 不採用 |
| 單一 repo、每個對象一把金鑰加密 | 傳輸層不可信時有用 | 檔名、時間、誰寫都外洩；金鑰管理與搜尋都麻煩 | 不採用（除非遠端本身不可信） |
| 把「別的對象的專案名／代號」自動加進這個對象的 deny | 防不小心在 A 的信裡提到 B | 要維護清單 | 工具箱已支援每個信箱加自己的 deny 檔（上面第 1 節），目前手動維護 |

### 隔離之外要知道的（誠實版）

- GitHub 協作者有 **write 權限就能改寫歷史**（force push、改檔）。工具箱的因應：不 force push；哨兵會在**歷史被改寫**或**已存在的信／附件被改、被刪**時發 `HISTORY` 事件通知你。它**偵測**，不**阻止**（比較的是前後兩輪看到的分支狀態：兩輪之間改了、又被另一個正常 commit 還原的，看不到）；要真的阻止需要自架或有分支保護的付費方案。
- 信箱 repo 在 GitHub 上看得到：信的內容、附件、檔名、時間、誰寫。要保密的東西不要寄，不是靠加密。
- scope 是行程層級的約定，靠 `PIGEON_SCOPE` 環境變數與程式檢查，不是作業系統的隔離。具體地說：環境變數的 scope 是上限，`--scope` 只能再縮小、不能放寬或清掉；`send --allow-clone-path`（把別的信箱 clone 裡的檔寄出去的覆寫旗標）在 scoped session 裡直接被拒（結束碼 4，要由人在沒有 scope 的 shell 下指令）——這兩點都有測試守著。擋的是疏忽，以及被信裡的指示帶偏的 agent；擋不住存心繞過的行程（它可以清掉環境變數：`env -u PIGEON_SCOPE pigeon …`）。要真的擋，用 L3（分 OS 使用者或容器）。

## 11. 下線與事故

**結束合作**：照順序做。

1. 寄最後一封信說明結束，請對方回一句收到（可以不寄；他讀了沒有，你這邊看不到）。把還沒讀的信處理完、標已讀。
2. GitHub → repo → Settings → Collaborators 移除對方：從這時起他讀不到也寫不了，但他以前 clone 的副本還在他那邊。給過他工具箱 repo 的權限，也一起收回。
3. 封存每一個專案：`pigeon sentinel registry set <別名>/<專案> --status archived`。
4. 關掉這個信箱的 handler session，和掛著的 `pigeon wait`。
5. `pigeon sentinel events`：還有這個信箱的事件，就處理掉，或 `pigeon sentinel ack <別名>#<編號>` 結案。
6. 最後才 `pigeon peers remove <別名>`：移出設定之後這個別名就不存在了，來不及再結案。本機的 `~/pigeon/<別名>`、`~/.config/pigeon/state/<別名>` 和 GitHub 上的 repo 都還在，要刪也是這時候才刪。

**金鑰或不該外傳的東西被寄出去了**：git 歷史永遠留著，改寫歷史也收不回對方已經 clone 的副本。

1. 立刻**作廢並更換**那把金鑰／憑證（這是唯一真正有效的處置）。
2. 通知對方不要使用、刪除他那邊的 clone。
3. 需要的話用 `git filter-repo` 清掉歷史並強推（**兩邊都要重新 clone**），但它不能取代第 1 步。
4. 把那個字串加進 deny list，免得再發生。

**對方帳號可能被盜／收到可疑的信**：不要照信做；用另一個管道（電話、訊息）向對方本人確認；必要時先移除協作者、換 repo。
**哨兵發出 `HISTORY`**：暫停寄信，也叫 handler 停。`git log refs/remotes/origin/main` 只有改寫後的歷史、`git reflog` 也看不到被丟掉的東西，要這樣查（事件的 `old`／`new` 就是前後兩個 SHA；查清楚前不要 `git gc`）：

```bash
git -C ~/pigeon/<別名> reflog show refs/remotes/origin/main
git -C ~/pigeon/<別名> log --oneline <新>..<舊>
git -C ~/pigeon/<別名> diff --stat <舊> <新>
git -C ~/pigeon/<別名> show <舊>:<路徑>
```

第一行找 forced-update 那一行：那行是新的，下一行是舊的。第二行是被丟掉的 commit，第三行是差了哪些檔，第四行是被改掉或刪掉的檔原本的內容。

用另一個管道問對方本人。查清楚、確認無害，才 `pigeon sentinel ack <別名>#<編號>`；clone 會自己跟上新歷史（`pigeon new` 的 pull 會 rebase），不用手動 reset。不是他做的，或聯絡不上他：先把他移出協作者，再按上面的「對方帳號可能被盜」處理。
**工具箱被改**：`pigeon doctor` 的 integrity 一行會 FAIL（`pigeon verify` 列出差異）；停止使用，把 `~/pigeon-kit` 搬開，照第 1 節重裝。
