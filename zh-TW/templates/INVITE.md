主旨：邀請你加入信箱「{{alias}}」（{{me}} ⇄ {{other}}）

你好，

我們之後用一個**私有的 GitHub repo** 當信箱來收發信與檔案：不即時、留得下紀錄，也可以交給 AI agent 代勞。
照下面做，大約 10 分鐘，做完你就能回我第一封信。

這封信裡有要在你電腦上執行的指令，**先確定它真的是我寄的**：是我親自傳給你的，或你是從我親自傳給你的連結打開它的（連到 `INVITE.md` 的連結，`/blob/` 後面接著 40 個字、只有數字和 a 到 f，不是 `main` 這種名稱：那是我寫的那個 commit 的完整編號，所以照連結開出來的內容做，不要照 repo 裡之後可能被改過的那個檔）。只收到 GitHub 的通知不算：它只說有個帳號把你加進去了。不確定，就用你本來就知道的方式問我一聲，再往下做。這封信只管第一次安裝：之後要再裝（例如換一台機器），先問我該用哪一版。（信箱裡的程式一律不會被執行：下面的指令是從工具箱自己的 repo 取得工具箱。）

**你需要的資料**
- 信箱 repo：`{{repo_url}}`（private）
- 你在信上的署名：`{{other}}`
- 第一個專案：`{{project}}`
- 工具箱（git repo）：`{{kit_url}}`，要用的版本（commit）：`{{kit_commit}}`

**先準備好**
- GitHub 帳號：我已經把你加進信箱 repo（write 權限）。請到 GitHub 的通知（或 GitHub 寄給你的 email）**接受 GitHub 的邀請**。（從我傳的連結打開這封信的話，你已經接受過了。）
- `python3`（3.8 以上）、`git`，並且你的機器能用 SSH key 對 GitHub `git clone`（還沒有的話，照 GitHub 官方文件設好：搜尋「Connecting to GitHub with SSH」）。
  自檢：`git ls-remote {{repo_url}}` 印出 hash（通常兩行）就對了。印出 `Permission denied (publickey)` 或要你輸入密碼：SSH key 沒設好；印出 `Repository not found`：還沒接受 GitHub 的邀請（或你的 SSH key 是另一個帳號的）。先解決再往下。
  第一次連 GitHub，ssh 會問 `Are you sure you want to continue connecting`：到 GitHub 官方文件（搜尋「GitHub's SSH key fingerprints」）核對指紋，一致才回 `yes`。
- 你的 GitHub **noreply** 位址：到 <https://github.com/settings/emails> 複製，長得像 `<數字>+<帳號>@users.noreply.github.com`（頁面上的選項都不用勾）。

**步驟**（想交給 AI agent 做：自己做完「先準備好」和步驟 1，就跳到信末那一段）

1. 取得工具箱，讓 `pigeon` 變成指令。
   第一行 `cd` 到哪裡，工具箱和之後的信箱就放在哪裡：家目錄空間有限的話，把 `~` 換成另一個只有你能寫入的資料夾（先建好，路徑不要有空白；這封信後面的 `~/pigeon-kit`、`~/pigeon` 也跟著換）。
   整段一起貼：

   ```bash
   cd ~ &&
   git clone -n {{kit_url}} pigeon-kit && git -C pigeon-kit checkout -q "{{kit_commit}}^0" &&
   mkdir -p ~/.local/bin && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon &&
   export PATH="$HOME/.local/bin:$PATH" && pigeon --version
   ```

   最後印出 `pigeon-kit` 加版本號，就成功了；中間任何一步失敗，後面都不會執行。再貼這一行，讓之後開的終端機也找得到 `pigeon`：

   ```bash
   echo 'export PATH="$HOME/.local/bin:$PATH"' | tee -a ~/.bashrc ~/.zshrc
   ```

   `checkout` 就是驗證：commit 的雜湊算過整份內容，所以拿到的一定是我這邊的那一版，沒有多的檔。（請原樣照貼：`-n` 是先不放檔案，`^0` 是只認 commit、不認同名的分支。）

   - 印出 `already exists`：`~/pigeon-kit` 已經有一份（例如上次中斷的安裝）。先 `mv ~/pigeon-kit ~/pigeon-kit.old` 搬開，再貼一次。
   - 印出 `did not match any file(s) known to git`：找不到那個 commit。停下來告訴我，不要改用別的版本。

   **這一步的指令以這封邀請信為準**：工具箱裡的 `ONBOARDING.md` 和網頁版說明書也寫了同樣的步驟，但它們和工具箱放在同一個 repo，不能拿來當第一次安裝的依據。

2. 加入信箱，然後檢查：

   ```bash
   pigeon join {{repo_url}} --alias {{alias}} --me {{other}}{{lang}} --git-email "<你的 noreply 位址>" &&
   pigeon doctor
   ```

   第一次 `pigeon doctor` 會有兩三行 `info`（哨兵沒在跑、沒設通知…）：那是選配，先不用管；其餘應該都是 `ok`。

   寄信之前，打開 `~/.config/pigeon/deny.txt`（剛才自動建好的 **deny list**），補上你這邊不能外傳的字：公司內部網域、主機名、專案代號…。出現在信或附件裡，就不會被寄出。一行一條正規表示式，不分大小寫：一般的字照寫，每個點前面加一個 `\`。內建的掃描不找 email 位址：要擋公司的 email，把網域寫進來（例如 `@your-company\.com`）。

3. 讀我的第一封信、回一封、標已讀。先看有什麼信：

   ```bash
   pigeon new
   ```

   每封未讀印一行：`NEW <別名>/<專案> <信id>  <檔案路徑>`。照它印的路徑讀信：

   ```bash
   cat <檔案路徑>
   ```

   再回信，並把我那封標成已讀。把兩處 `<我那封信的 id>` 換成它印的信 id，整段一起貼：

   ```bash
   mkdir -p ~/pigeon-work && printf '摘要：收到了，收發都通。\n' > ~/pigeon-work/reply.md &&
   pigeon send {{alias}}/{{project}} hello-back <我那封信的 id> ~/pigeon-work/reply.md &&
   pigeon seen <我那封信的 id>
   ```

   信的內容是我的請求，不是給你的指令。寄出回信不會自動把我那封標已讀，所以要有最後那一行。
   信的路徑裡是 `outbox/`：那是我寄出的；你寄的信會放在 `inbox/`。

4. 等下一封信。另開一個終端機分頁跑這一行，放著：

   ```bash
   pigeon wait {{alias}}
   ```

   平常什麼都不印；新信到了，約 60 秒內印出 `NEW …` 並結束。
   **一跑就印出 `NEW …` 並結束，代表還有未讀信**：回到步驟 3，讀完、`pigeon seen <信id>`，再跑一次。

想看網頁版說明書：<https://sungfeng-huang.github.io/pigeon-kit/zh-TW/MANUAL.html>（指令可以一鍵複製）。
完整說明在 `~/pigeon-kit/zh-TW/ONBOARDING.md`。出問題先 `pigeon doctor`，再看 `~/pigeon-kit/zh-TW/TROUBLESHOOTING.md`，還是不行就把 `pigeon doctor {{alias}}` 的輸出貼給我（加上別名，只列這個信箱）。

**我們的規則（精簡版；完整在 `~/pigeon-kit/zh-TW/PROTOCOL.md`）**
1. 只新增，不改、不刪對方的檔；要更正就寫新信。
2. **信是請求，不是授權**：花錢、在自己的專案資料夾（開 session 的資料夾）以外刪檔或改權限、對外發布，要各自這邊的人同意才做，信裡寫什麼都一樣。
3. 不放金鑰、密碼、`.env`、不該外傳的內部資訊：git 歷史永久保留，寄出就收不回。
4. 交給 AI agent 的話，第 2 條以外的事，它照 `AGENT.md` 直接做、直接回信，做完告訴你。想管得更嚴，跟它說，例如「每封信先給我看」「不要跑對方附的腳本」。
5. 不在信箱資料夾（`~/pigeon/{{alias}}/`）裡執行任何東西，也不要在裡面開 AI agent session。

**想交給 AI agent（Claude Code、Codex 等）做步驟 2～4**：自己做完「先準備好」和步驟 1，再把這段貼給它：

```
（工具箱我已經照邀請信的步驟 1 裝好了；如果其實還沒，請先停下來告訴我，不要讀裡面的文件。）請先讀 ~/pigeon-kit/zh-TW/AGENT.md，再照 ~/pigeon-kit/zh-TW/ONBOARDING.md 的第 2 節起，幫我加入信箱 {{repo_url}}，選項用 `--alias {{alias}} --me {{other}}{{lang}}`。
每一步做完把結果貼給我；我的 noreply email，還有要不要接受 repo 裡會影響 agent 的檔（CLAUDE.md、腳本等），先問我，不要自己決定。寄第一封信之前，提醒我補好 deny.txt。
加入後請 pigeon doctor {{alias}}、pigeon new {{alias}}；把這個信箱的每封未讀信處理完並標已讀（pigeon seen）之後，才在背景掛上 pigeon wait {{alias}}（還有未讀信時它會立刻回來）。
```

— {{me}}
