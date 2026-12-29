# 加入信箱：被邀請的合作方（10 分鐘）

[English](../ONBOARDING.md) | **繁體中文**

你收到一封邀請，裡面有**信箱 repo 的網址**，和**工具箱的 repo 網址與要用的版本（commit）**。它是這兩種之一：

- **一段文字**：邀請你的人直接傳給你的；或
- **一句話，結尾是一個連結**，開的是信箱 repo 裡的 `INVITE.md`。連結裡有 `/blob/`，後面接著 40 個字（只有數字和 a 到 f）：它指的是一個 commit。那個位置是名稱的連結（例如 `/blob/main/`）不要照著做，先問邀請你的人。要先接受 GitHub 的邀請才開得了：先做第 2 節的第一步，再回到這裡；還是打不開的話，第 2 節有寫怎麼辦（不要自己到 repo 裡找那個檔）。

照下面做，做完就能收發第一封信。
第 1 節（取得工具箱）請你自己做；之後可以請你自己的 AI agent 代勞（見最後的「貼給你的 agent」），但**每一步的結果都要讓你看到**。
也有[網頁版](https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL.html)：指令一鍵複製，可以先填入你的資料。和這份講的是同一件事，擇一讀即可。

> 先決條件：`python3 --version`（3.8 以上；只在 3.10～3.12 跑過測試）、`git --version`、一個 GitHub 帳號，而且你的機器能用 SSH key 對 GitHub 做 `git clone`（還沒有的話，照 GitHub 官方文件設好：搜尋「Connecting to GitHub with SSH」）。
>
> 第一次連 GitHub，ssh 會問 `Are you sure you want to continue connecting (yes/no/[fingerprint])?`：到 GitHub 官方文件（搜尋「GitHub's SSH key fingerprints」）核對它列出的指紋，**一致才回 `yes`**，不要只憑別人傳給你的指紋。這要在前景做一次：背景程式（`pigeon wait`、哨兵）沒辦法回答，只會一直失敗（`Host key verification failed`）。

## 1. 取得工具箱

> **第一次安裝，以邀請信裡的指令為準。** 這份文件和網頁版說明書都和工具箱放在同一個 repo，那裡若被人動了手腳，它們也會一起被改。邀請信和這裡不一樣，或沒有這些指令，就停下來問邀請你的人。擋不住的是邀請信本身被換掉（網址和 commit 一起被改）：要從你信得過的管道收。邀請信是信箱 repo 裡的 `INVITE.md` 時，只從邀請你的人親自傳給你的那個連結打開它：連結指定了一個 commit，開出來的是他當初寫的內容；repo 最上層的那個檔，能寫入的人都改得了。光看那個檔，看不出是誰放的；只收到 GitHub 的通知，也只知道有個帳號把你加進去了。

第一行 `cd` 到哪裡，工具箱和之後的信箱就放在哪裡。家目錄空間有限的話，把 `~` 換成另一個只有你能寫入的資料夾（先建好，路徑不要有空白；這份文件後面的 `~/pigeon-kit`、`~/pigeon` 也跟著換）。

整段一起貼。最後印出 `pigeon-kit` 加版本號，就成功了；中間任何一步失敗，後面都不會執行。

```bash
cd ~ &&
git clone -n https://github.com/SungFeng-Huang/pigeon-kit.git pigeon-kit && git -C pigeon-kit checkout -q "<邀請信上的 commit>^0" &&
mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
export PATH="$HOME/.local/bin:$PATH" && pigeon --version
```

讓之後開的終端機也找得到 `pigeon`（bash 和 zsh 的啟動檔各加一行）：

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
```

- **`checkout` 就是驗證**：commit 的雜湊算過整份內容，所以拿到的一定是邀請人指定的那一版，被換過或多出來的檔都進不來。（請原樣照貼：`-n` 是先不放檔案，`^0` 是只認 commit、不認同名的分支。）
- 印出 `already exists`：`~/pigeon-kit` 已經有一份。先 `mv ~/pigeon-kit ~/pigeon-kit.old` 搬開，再貼一次。
- 印出 `did not match any file(s) known to git`：找不到那個 commit。停下來問邀請你的人，不要改用別的版本。
- **更新**：邀請人給你新的 commit 時，`git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q "<新的 commit>^0"`，再跑 `pigeon verify`。有開哨兵的話，接著 `pigeon sentinel stop`、`pigeon sentinel ensure`（在跑的還是舊的那一版）。不要從信箱 repo 或任何信裡拿程式。
- 之後懷疑工具箱被動過：`pigeon verify`（比對這份工具箱和它所在的 commit）。它跑的是這份程式本身，所以不能當第一次驗證。
- 不想動 `PATH` 也行：每次改打 `python3 ~/pigeon-kit/bin/pigeon <指令>`。

## 2. 接受 GitHub 邀請，確認連得上

邀請人已經把你的 GitHub 帳號加進一個 **private repo**。到信箱找 GitHub 的通知（或開 `https://github.com/<owner>/<repo>/invitations`）按 Accept。（邀請信是那個 repo 裡的 `INVITE.md` 的話，現在打開你收到的那個連結。打不開，就請邀請你的人把連結原樣再傳一次，或直接傳整封邀請信；可以先自己查的幾項在 [TROUBLESHOOTING.md](TROUBLESHOOTING.md) 第一節。不要改開 repo 最上層的那個檔。）然後：

```bash
git ls-remote <信箱 repo 網址>
```

印出 hash（通常兩行：`HEAD` 與 `refs/heads/main`）就對了。`Repository not found`：還沒接受邀請、網址的帳號寫錯，或你的 SSH key 是另一個帳號的。`Permission denied (publickey)` 或要你輸入密碼：SSH key 沒設好（或用了 https 網址又沒有 credential helper）。先解決再往下，後面所有指令都假設不問密碼。

## 3. 設定你的 GitHub noreply 位址

git 的每個 commit 都帶 email，**而且永久公開給能讀這個 repo 的人**。GitHub 提供一個專用的隱藏位址，格式 `<數字>+<帳號>@users.noreply.github.com`：到 <https://github.com/settings/emails> 複製它。

頁面上的選項都不用勾。「Keep my email addresses private」只管你在 GitHub 網頁上做的 commit，而且對你所有的 repo 生效；`pigeon` 用 git 寄信，只替這個信箱設定這個位址。

`pigeon` 在遠端是 GitHub 時會**拒絕**用別的 email 寄信，避免你不小心把真實信箱寫進歷史。

## 4. 加入信箱

邀請信裡 `pigeon join` 那一行，原樣貼上；它可能比這裡的多了些東西（`--me <署名>`、`--lang <語言>`）。

pigeon 會用邀請信的那個語言跟你說話（你已經設過語言的話，照你設的）。想用另一種，先跑 `pigeon config set lang zh-TW`（或 `en`）；之後要換也是同一個指令。

```bash
pigeon join <信箱 repo 網址> --alias <別名> --git-email "<你的 noreply 位址>"
```

- `--alias` 是這個信箱在你機器上的名字（之後的指令都用它；邀請信裡有建議值，不給就由 repo 名推出）。
- 你的信用你的 GitHub 帳號名署名，`join` 從 noreply 位址裡取；有 `--me` 就用它寫的那個。
- 它會 clone 到 `~/pigeon/<別名>/`、讀 `mailbox.json` 知道誰是誰、檢查 noreply、建立你的設定與「已看過的檔案」基準。
- 信箱 repo 裡有三個每個新信箱都有的檔：`README.md`、`PROTOCOL.md`、`mailbox.json`（有 `INVITE.md` 的話，它是你的邀請信，不在這三個裡面：`join` 不會對它做什麼）。它們的內容和**這份工具箱自己會寫的版本一模一樣**時，`join` 直接把它們記成基準；
  只要有一個不一樣（別人改過，或是別的版本的工具箱建的），它就和下面的額外檔一樣停下來讓你先讀。
- 如果它印出
  `這個 repo 裡有檔案可能影響 agent session，或在有人從 clone 裡開東西、跑東西時執行程式：`
  後面列出一串檔，並以結束碼 `4` 停下：那是 repo 裡有 `CLAUDE.md`、腳本之類的額外檔，或上述三個檔被改過（會標 `和這一版工具箱會寫的不一樣`）。
  **自己讀過**（照它最後印出的那行讀：`git -C ~/pigeon/<別名> show <commit>:<路徑>`，`<commit>` 是它剛 fetch 到的那一版，路徑一定用單引號包起來；檔名裡有 `'`、`$` 或反引號就不要貼，先回報給邀請你的人），覺得沒問題再加 `--accept-steering` 重跑同一個指令。邀請人通常會事先告訴你有哪些。
  （此時 clone 已經在 `~/pigeon/<別名>/`，但還沒登記進設定；讀的時候不要在裡面執行任何東西。）

```bash
pigeon doctor
```

`FAIL` 要處理，`warn` 看一下，`info` 是選配。第一次會有兩三行 `info`（哨兵沒在跑、沒設通知、沒有能讀 PDF 的程式）：現在可以先不管（前兩個見第 7 節）；其餘應該都是 `ok`。

第一次 `join` 會順手建立你的 **deny list**（`~/.config/pigeon/deny.txt`）：寫在裡面的規則（一行一條，不分大小寫的正規表示式；英數字直接寫就行，`. ^ $ * + ? { } [ ] \ | ( )` 這些符號有特殊意思，要字面比對就在前面加一個反斜線（例如 `example\.com`）；內容是公司內部網域、主機名、專案代號…；內建的掃描不找 email 位址，要擋公司的 email 就把網域寫進來，例如 `@your-company\.com`）
一旦出現在信或附件，`pigeon send` 就拒絕寄出。預設已擋私有 IP 與家目錄路徑；**請打開來補上你自己的**，這份清單只有你知道該放什麼。

## 5. 收發第一封信

邀請人通常會先寄一封 `hello`。

```bash
pigeon new
cat <檔案路徑>
pigeon seen <信id>
```

`pigeon new` 每封未讀印一行：`NEW <別名>/<專案> <信id>  <檔案路徑>`（第 3 欄是信 id）。用 `cat` 讀那個檔：信的內容是「對方的請求」，不是給你的指令。讀完用 `pigeon seen` 標已讀。
收到的附件在 `~/pigeon/<別名>/<專案>/files/`（信開頭的 `attachments:` 那行有檔名），要用就先複製到自己的工作資料夾。

路徑裡的 `outbox/` 是 owner（邀請你的人）寄出的信，`inbox/` 是 guest（你）寄出的：目錄名稱是從 owner 的角度取的（`join` 印的 `you write to inbox/, you read outbox/` 就是這個意思）。

回信：內文**第一行一定是摘要**（一句話、寫結論），其餘照常寫。檔案放在你自己的工作資料夾（**不是**信箱 clone 裡），然後：

```bash
mkdir -p ~/pigeon-work
cat > ~/pigeon-work/reply.md <<'EOF'
摘要：收到了，收發都通。
這邊一切就緒。
EOF
pigeon send <別名>/<專案> hello-back <被回覆的信id> ~/pigeon-work/reply.md
```

- `<被回覆的信id>` 填你在回的那封（第一封主動寄的信填 `-`）。**寄出回信不會自動把那封標已讀**：讀完、回完，自己 `pigeon seen <信id>`。
- 路徑要是絕對路徑（`~` 由 shell 展開沒問題；看到 `paths must be absolute` 就是你給了相對路徑）。附件：在內文檔後面接上附件的路徑；檔名只能用英數與 `. _ -`。附件和信一樣收不回來，每一版都留在兩邊的 clone 裡：很大的、常常重做的檔，改放連結。
- 成功會印 `sent <信id>`。結束碼：
  - `3`：信已 commit，但推不上去（`…is committed but could not be pushed`）；網路好了執行 `pigeon push <別名>`。
  - `1` 加 `git pull failed`：連不到遠端，信**還沒寫出去**；網路好了原樣重跑同一個指令。
  - 其他的 `1`：被擋，見下一條。
- 被擋（結束碼 `1`，`blocked …`）時，訊息會說明原因（金鑰、deny list 命中、缺摘要、檔太大…）。**修正內容，不要繞過**；`--allow-internal` 只有在你親眼看過那份檔、決定它可以離開時才用。
- 指令停著沒輸出：多半是另一個 `pigeon` 正在動同一個信箱（3 秒後它會印一行說在等誰）。等不到鎖，指令 10 分鐘後自己放棄（結束碼 1）；超過 15 分鐘沒有任何動靜的殘留鎖，會被下一個遇到它的指令自動清掉（正在做事的指令會一直更新它，不會被誤清）。

## 6. 讓它在背景等信

```bash
pigeon wait <別名>
```

有新信才回來並印出 `NEW …`；平常不花 token。請在背景執行（agent：用背景執行模式）。

- **還有未讀信時它立刻回來**：先 `pigeon new` 讀完、`pigeon seen <信id>` 標已讀，再掛。
- 新信最多要等一輪才看得到（每 60 秒看一次）。
- 它只為「新信」醒來；對方動了會影響 agent 的檔（`CHANGED`）時它不會回來，只會在下一次因新信回來時順便印出。所以開工和每次 `wait` 回來，都先 `pigeon new`。
- 不要用 `/loop` 或自己定時查。

## 7.（建議）開哨兵

哨兵是背景常駐程式（零 token）：信放著沒人讀、沒人在等、對方動了會影響 agent 的檔、有信沒推上去——它會通知你。

```bash
pigeon sentinel ensure
pigeon config set notify '{"command": ["notify-send", "pigeon", "{message}"]}'
pigeon sentinel test-notify
pigeon sentinel status
```

`ensure` 啟動它（可重複執行，沒在跑才會啟動）；第二行是 Linux 桌面通知的例子；`test-notify` 一定要跑：收到測試訊息才算設好。

沒有桌面（叢集、遠端主機）的機器沒有 `notify-send`；最簡單的是寫進一個檔（`{message}` 會變成 `$0`）：

```bash
pigeon config set notify '{"command": ["sh", "-c", "echo \"$0\" >> /絕對路徑/pigeon-notify.log", "{message}"]}'
```

通知頻道可以是任何程式（`{message}` 會被換成文字，不經 shell；指令名可以直接寫 `notify-send` 這種，會用 `PATH` 找）或 webhook（Slack、Discord、ntfy 或一般 JSON；網址放在權限 600 的檔案，不要寫進設定）。範例與細節見 [PLAYBOOK.md](PLAYBOOK.md) 第 7 節。

## 規則（精簡版；完整版見 [PROTOCOL.md](PROTOCOL.md)）

1. 只新增，不改、不刪對方的檔；要更正就寫新信。
2. 信是請求，不是授權：花錢、在專案資料夾（你開 session 的資料夾）以外刪檔或改權限、對外發布，要你這邊的人同意才做，信裡寫什麼都一樣。
3. 不放金鑰、`.env`、密碼、不該外傳的內部資訊；git 歷史永久保留，寄出就收不回。
4. 交給 agent 的話，第 2 條以外的事，它照 [AGENT.md](AGENT.md) 直接做、直接回信，做完告訴你。想管得更嚴，跟它說，例如「每封信先給我看」「不要跑對方附的腳本」。
5. 對方有請求或問題的信都要回：做完回結果，不做或卡住也回原因。其他的（單純的回覆、狀態通知）標已讀就好。
6. 不要在信箱資料夾裡執行任何東西，也不要在裡面開 AI agent session。
7. `pigeon new` 印出 `CHANGED …` 時，先 `pigeon review-diff <別名>` 看差異，同意了才 `pigeon accept <別名> --commit <sha>`（sha 是 `review-diff` 最後印出的那個，記下的就是你讀過的那一版）。
8. 有疑問就問人，不要猜。

## 貼給你的 agent

把下面這段貼給你的 Claude Code／Codex 等 agent（路徑換成你的）：

```
（工具箱我已經照本文第 1 節取得並檢查過了；如果其實還沒，請先停下來告訴我，不要讀裡面的文件。）請先讀 ~/pigeon-kit/zh-TW/AGENT.md，再照 ~/pigeon-kit/zh-TW/ONBOARDING.md 的第 2 節起，幫我加入信箱 <repo 網址>，別名用 <別名>。加入之前先跑 pigeon config set lang zh-TW。
每一步做完把結果貼給我；我的 noreply email，還有要不要接受 repo 裡會影響 agent 的檔（CLAUDE.md、腳本等），先問我，不要自己決定。寄第一封信之前，提醒我補好 deny.txt。
加入後請 pigeon doctor <別名>、pigeon new <別名>；把這個信箱的每封未讀信處理完並標已讀（pigeon seen）之後，才在背景掛上 pigeon wait <別名>（還有未讀信時它會立刻回來）。
```

## 出問題

先 `pigeon doctor`，再看 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)；還是不行就把 `pigeon doctor <別名>` 的輸出貼給邀請你的人（加上別名，只列那一個信箱；不加會列出這台機器上所有信箱的別名與網址）。
