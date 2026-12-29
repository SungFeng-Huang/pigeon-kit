# 疑難排解

[English](../TROUBLESHOOTING.md) | **繁體中文**

**先跑 `pigeon doctor`。** 它檢查：Python 與 git、工具箱完整性（含多出來的檔、連結、編譯過的 Python）、設定檔、deny list，以及每個信箱的 clone、遠端連線、commit 身分（git 實際會用的作者與 committer）、`core.symlinks`、分支、人看過的基準、`CHANGED`、有沒有沒推上去的信（包括不是 pigeon 寄的 commit），最後是哨兵與通知。
`ok` 沒事、`info` 選配、`warn` 看一下、`FAIL` 要處理。找不到原因時，把 **`pigeon doctor <別名>`** 的輸出（不要附信件內容）貼給邀請你的人。要加別名：不加的 `pigeon doctor` 會列出這台機器上**每一個**信箱的別名、遠端網址與資料夾，那是別的合作對象的資訊，不該貼給這個對象。

結束碼：`0` 成功　`1` 失敗或被擋（包括連不到遠端的 `git pull failed`）　`2` 用法錯誤　`3` 已經有一個在跑／信已 commit 但還沒推上去／`pigeon push` 一開頭就連不到遠端（不知道有什麼待推）／`review-diff` 抓不到最新的遠端狀態　`4` 需要人決定（包括被 scope 拒絕的指令）　`5`（只有 `pigeon sentinel wait`）連續約 3 分鐘沒有哨兵：這段時間它會自己試著把哨兵拉起來（每分鐘一次），都拉不起來才是 5；`--no-ensure` 或 scoped session 的 `wait` 不去拉起，連續約 3 分鐘沒有哨兵就是 5（加了 `--max-seconds` 時，時間到了還沒有哨兵也是 5）。

文件裡的 `~/pigeon-kit`、`~/pigeon` 是預設的位置；裝在別的資料夾的話，換成那裡。

## 一、加入與連線

| 症狀 | 可能原因 → 處置 |
|---|---|
| `git clone failed. The invitation must be accepted…` ／ `Repository not found` | 還沒接受 GitHub 邀請；網址或帳號寫錯；你的 SSH key 屬於**另一個** GitHub 帳號。`ssh -T git@github.com` 會印出它認為你是誰，要和被邀請的帳號相同。`git said:` 裡有 `unable to write` 的話，是磁碟滿了。 |
| 對方傳來的那一句裡，`INVITE.md` 的連結打不開（GitHub 說找不到這一頁） | 還沒接受 GitHub 的邀請；瀏覽器登入的是另一個 GitHub 帳號，不是被邀請的那個；連結在傳的過程中少了一截（它的結尾是 `/INVITE.md`，前面是 `/blob/` 加 40 個字）；或邀請你的人還沒把信箱推上去。前三項自己查。還是打不開，就請邀請你的人把連結原樣再傳一次，或改傳整封邀請信。不要改開 repo 最上層的那個 `INVITE.md`：能寫入 repo 的人都改得了它。 |
| `Permission denied (publickey)`，或 `git ls-remote`、clone 要你輸入密碼、卡住 | SSH key 沒設好（照 GitHub 官方文件，搜尋「Connecting to GitHub with SSH」）或沒載入（`ssh-add -l`），或用了 https 網址又沒有 credential helper。先解決這個，`pigeon` 在背景的指令（`wait`、哨兵）不會問密碼，只會一直失敗。 |
| `pigeon doctor`：`remote … NOT reachable without a password prompt` | 同上；訊息尾巴會帶 git 的原始錯誤。 |
| 第一次連 GitHub 出現 `Are you sure you want to continue connecting`，或背景指令（`wait`、哨兵）一直 `Host key verification failed` | ssh 在確認對面真的是 GitHub：到 GitHub 官方文件核對指紋，一致才回 `yes`。背景程式不能回答這個問題，所以從沒接受過的主機要先在前景連一次（`git ls-remote <repo 網址>`）。 |
| `pigeon: command not found` | `~/.local/bin` 不在 `PATH`，或沒做 `ln -sf`。`export PATH="$HOME/.local/bin:$PATH"` 立刻生效，再把同一行加進 `~/.bashrc`（zsh、macOS 用 `~/.zshrc`）讓之後開的終端機也找得到（加完要開新的終端機才會生效）。不想設也可以每次打 `python3 ~/pigeon-kit/bin/pigeon <指令>`。 |
| 裝完最後一步印 `…/.local/bin/pigeon: Permission denied` | 你選的資料夾在不准執行程式的磁碟上（掛載成 `noexec`）：換一個資料夾，再裝一次。 |
| `python 3.x (3.8 or newer needed)` | 換新版 Python；`python3 --version`。 |
| `cannot use the settings in …: it is not valid JSON` | 設定檔 `~/.config/pigeon/config.json` 被手動改壞了，多半是多一個或少一個逗號、引號；訊息會說在第幾行。pigeon 什麼都沒改，也不會拿空的設定蓋掉它：把它改對就好。改不回來，就把檔案搬開，再用 `pigeon peers add` 把各個信箱登記回來（信箱的 clone 和已讀紀錄都還在）。**有自己的 deny list 的信箱，先用 `pigeon peers set <別名> --deny <檔>` 接回去，再寄信**：規則檔還在，但新的設定不知道它。 |
| `pigeon join` 或 `create` 結束碼 4、印 `… is not a GitHub noreply address` 或 `there is no --git-email` | 要給你的 GitHub noreply 位址：加上（或改正）`--git-email "<數字>+<帳號>@users.noreply.github.com"` 重跑同一個指令（位址在 <https://github.com/settings/emails>）。信箱不在 GitHub 上：加 `--me <署名>`。訊息若提到 `GIT_AUTHOR_EMAIL`／`GIT_COMMITTER_EMAIL`：是環境變數把 clone 的設定蓋掉了（git 以環境變數為準），要改的是環境變數，`env \| grep GIT_` 看得到。 |
| `pigeon join` 結束碼 4、印 `這個 repo 裡有檔案可能影響 agent session…` 並列出一串檔案 | repo 裡有可能影響 agent 的檔（`CLAUDE.md`、`.claude/`、腳本…），或 `README.md`／`PROTOCOL.md`／`mailbox.json` 和這份工具箱自己會寫的版本不一樣（標 `和這一版工具箱會寫的不一樣`）。用訊息裡印的 `git -C <clone> show <sha>:<路徑>`（那個 sha 是剛抓到的 commit，完整的 40 個字元）**自己讀過**，沒問題才加 `--accept-steering` 重跑。`join` 會記下它給你看的那些檔：如果對方在兩次之間改了它們，重跑會再停一次，說 `這些檔和這個指令上次給你看的不一樣`，什麼都沒接受；重新讀過再重跑。第一次就加 `--accept-steering` 也不算數：這個指令還沒給你看過那些檔，所以一樣什麼都不接受，改成列出檔案並記下來（印 `--accept-steering 只對這個指令已經給你看過的檔有效`）；先讀，再加旗標重跑同一個指令。 |
| `peer 'x' already exists` | 同名信箱已存在：`--alias <另一個名字>`，或確定要換掉就加 `--force`。 |
| `mailbox.json names A (owner) and B (guest), and … is neither`（或 `… does not tell which of them you are`） | 只看你的 GitHub 帳號名，分不出你是哪一方：信箱登記的兩個署名都不是它，或它可能是另一方取的署名。先看 `--git-email` 的位址有沒有貼錯；沒錯的話，被邀請的一方加 `--me B`，自己的信箱加 `--me A`，重跑同一個指令。 |
| `X exists and is not a git clone` ／ `X is a clone of …, not of …` | 那個資料夾已有別的東西（沒給 `--dir` 時，是工具箱旁邊的 `pigeon/<別名>`）：換 `--dir`，或搬走舊資料夾。 |
| `cannot use the folder X (…)` | 信箱預設放在工具箱旁邊，但那個位置你不能用（括號裡是原因）：用 `--dir <資料夾>` 換一個。 |
| `No space left on device` ／ `Disk quota exceeded` | 磁碟滿了，或你的額度用完了（括號裡是寫不進去的地方）：清出空間，再跑一次同一個指令。家目錄太小的話，照第六節的「裝好之後想搬到另一個資料夾」搬走。 |
| `bad alias '…'` | 別名只能用英數、`_`、`-`，最多 31 字。用 `--alias <名字>` 指定一個；不給 `--alias` 時別名是由 repo 名推出來的，推出來的不合就要自己指定。 |
| `the repository address '…' starts with "-"` ／ `the repository address uses a transport helper` | 那個網址會被 git 當成選項、或會去執行程式，`pigeon` 拒絕。用邀請信裡的 `git@github.com:…` 或 `https://github.com/…` 網址；邀請給的不是這種，先問邀請你的人。 |
| `git clone did not finish in 15 minutes` | clone 停住了（網路、等著輸入的提示、太大）。`pigeon` 已把它自己起的資料夾清掉；先用 `git ls-remote <網址>` 確認連得上、不問密碼，再重跑 `pigeon join`。 |
| `--remote contains a user name and password or a token`（`create`）／`the address of this mailbox's remote (…) contains a user name and password or a token`（`invite`）／`doctor` 的 `warn` | 遠端網址裡有帳密或 token：它會躺在 `.git/config` 的明文裡，也會被寫進邀請信、貼出去的 doctor。改成 SSH 網址，或不帶帳密的 https 網址加 git credential helper：`git -C <clone> remote set-url origin <網址>`。網址帶 `?` 或 `#`（token 常放在那裡）也一樣被拒絕（`the repository address has a "?" or "#" part`）。`pigeon` 印網址時會把帳密和 `?`／`#` 後面的內容遮成 `***`，但已經外流的 token 要自己作廢。 |

## 二、寄信（`pigeon send`）

| 症狀 | 可能原因 → 處置 |
|---|---|
| 結束碼 1、`blocked by the outbound checks:` | 逐行看它指出的檔案與行號（PDF 是第幾頁）：**金鑰格式**、**deny list 命中**、**檔案太大**（訊息會寫你的上限，預設 50 MB）、**壓縮檔掃不進去**（壞掉、加密）。修正內容後重寄。deny list 命中而你確定那份檔可以離開（親眼看過），才加 `--allow-internal`；金鑰沒有旗標能繞過。 |
| 結束碼 1、`blocked: the attachment name '…' looks like key material` | 附件檔名像金鑰檔（`.env*`、`*.pem`、`id_rsa*`…，不分大小寫）。這一條沒有 `by the outbound checks:` 的標頭，也沒有旗標能繞過：換掉要寄的東西，或不寄。 |
| `paths must be absolute (start with /)` | 內文或附件給了相對路徑。用絕對路徑（`~/x` 由 shell 展開沒問題）。 |
| 結束碼 1、`git pull failed: …` | 信**沒有**被 commit，原樣重跑同一個指令是安全的。多半是連不到遠端（網路、SSH key、帳號被移出協作者），網路好了再跑。訊息含 `Cannot rebase onto multiple branches`、`no candidate for rebasing` 或 `cannot lock ref` 的話，是同一刻另一個 pigeon 程式（哨兵、`wait`）正好在 fetch 同一個 clone：pigeon 遇到這種情形會自己再試，最多試 3 次（中間分別等 1 秒、2 秒左右），3 次都撞上才會停下來，所以很少見到，原樣再跑一次就好。 |
| `this session is scoped to … needs an unscoped shell`（結束碼 4） | 這個行程是用 `PIGEON_SCOPE` 開的：不能 `join`、`create`、改設定、動哨兵、用 `--allow-clone-path`。請人在沒有 scope 的 shell 做。 |
| `the first line of the letter must be …` | 內文第一行寫 `摘要：<一句話結論>` 或 `Summary: <one sentence>`（≤ 80 字）。 |
| 寄出時印 `note: … was not checked (…)` | 附件裡有檢查看不到的東西，括號裡是原因。信不會因此被擋下：最後印出 `sent <信id>`，就是寄出去了。PDF：這台機器沒有 `pdftotext`（poppler）或 `gs`（Ghostscript），裝一個就看得到；它加了密；或那幾頁沒有字（掃描、圖片、空白頁）。壓縮檔裡面的壓縮檔、Office 檔或 PDF：只拆一層。`.7z`、`.rar`、舊的或加了密碼的 Office 檔：不會打開。那個檔請自己看過；不該寄的已經寄出去了，照 [PLAYBOOK.md](PLAYBOOK.md) 第 11 節處理。 |
| `attachment name 'x': use English letters, digits, . _ - only` | 把附件改成只有英數與 `. _ -` 的檔名。 |
| `blocked: … is inside a mailbox clone` | 內文或附件檔放在某個信箱 clone 裡，那裡的檔屬於某個合作，不能隨手帶去另一個。你自己的草稿放在工作資料夾（例如 `~/pigeon-work/`）就不會碰到。真的要寄那份檔，是**人**決定的事：`--allow-clone-path`（在 scoped session 裡會被拒，要在沒有 scope 的 shell 下）。 |
| `no project 'x' in this mailbox (known: …)` | 專案名打錯：`pigeon projects` 列出有哪些。確定要開新專案才加 `--new-project`。 |
| `the clone is on branch 'x', not 'main'` | 有人把 clone 切到別的分支：`git -C ~/pigeon/<別名> switch main`。 |
| `a letter with this name already exists` | 同一分鐘同一個 slug：換個 slug 或等一分鐘。 |
| 指令停著；3 秒後印 `waiting for another pigeon operation on this mailbox (…/mail.lock)` | 另一個 `pigeon` 正在動這個 clone：等它結束。拿不到鎖時，指令等 10 分鐘就放棄（結束碼 1，`another pigeon operation has held …`）；超過 15 分鐘沒有任何動靜的舊鎖，會被下一個遇到它的指令自動清掉（並印 `removed a lock that an earlier run left behind`）；正在做事的指令會一直更新那把鎖，所以做得久的操作不會被誤當成舊鎖。不想等：先確定沒有任何 `pigeon` 在跑（`ps -u $(id -u) -o pid,args \| grep '[p]igeon'` 沒有輸出；同機器的別人的行程不算），才 `rmdir <clone>/.git/mail.lock`。 |
| `automatic letters are not enabled…`／`line N … does not match any format the policy allows` | `--auto` 要靠人寫的 `~/.config/pigeon/state/<別名>/policy.json`（範例在 `zh-TW/templates/policy.example.json`）：沒有就拒絕，內文每一行都要完整符合其中一個格式。 |
| 結束碼 3：`the letter … is committed but could not be pushed` | 信已經 commit 在本機，只是沒推上去。網路好了（磁碟滿的話，清出空間了）再執行 `pigeon push <別名>`；再 `send` 一次會變成兩封。`push` 會重新檢查等著推的內容與推送位址，過了才推。訊息最後一行的 `git said:` 是 git 最後一次回的原因（`pigeon push` 失敗時也會印）。帳號、權限、GitHub 擋信這類不會自己好的原因，pigeon 一樣會重試五輪（輪與輪之間約 3 秒）才放棄；看 `git said:` 對照下面兩列。**不要改用單純的 `git push`**：那會跳過寄出前檢查。發現這封信其實不該寄出去：① `git -C ~/pigeon/<別名> fetch -q` 要成功（失敗就先等網路好，不然看到的是舊的狀態）。② `git -C ~/pigeon/<別名> log --stat refs/remotes/origin/<分支>..HEAD` 看等著推的 commit：什麼都沒印，就是其實已經送出去了，收不回來。③ 只有一個、就是這封信的話，`git -C ~/pigeon/<別名> reset -q HEAD~1` 把它退掉；檔案還留在資料夾裡，只刪第 ② 步列出的那幾個。不只一個、或看不懂，先不要推，請懂 git 的人幫忙。 |
| `git said:` 出現 `GH007: Your push would publish a private email address` | 你的 commit 用了真實 email。見下方「改寫還沒推上去的 commit 的作者」。 |
| `git said:` 出現 `Permission denied`／`Repository not found` | 你被移出協作者、repo 改名或搬了，或 SSH key 換了。向邀請人確認。 |
| `peers add` 說 `--seen: … lies inside a mailbox clone`（或 `--baseline-dir`）／`pigeon doctor` 的 `FAIL [別名] the seen file: …`／`refusing to write the seen file: … lies inside a mailbox clone`（或 `the baseline`） | 已讀檔或基準資料夾放在某個信箱 clone 裡：對方 push 的東西可能蓋掉它、或在它的位置放連結。搬到所有 clone 之外（預設就是 `~/.config/pigeon/state/<別名>/`），再用 `pigeon peers add <別名> --clone <資料夾> --me <署名> --other <署名> --role owner\|guest --force --seen <新位置>` 重新登記。寫入時也會再檢查一次：路徑要經過 clone 裡的連結、才解析到 clone 外面的，也算在 clone 裡，什麼都不會寫。 |
| `refusing to write …: it is a symbolic link`（`seen`、`accept`、`join`） | pigeon 自己的已讀檔或基準檔的位置被放了連結，什麼都沒寫。它們該在 `~/.config/pigeon/state/<別名>/`，那裡不該有連結：有人（或某個程式）動過你的設定資料夾，先查是誰，再刪掉連結重跑。 |
| `refusing to use …: it is a symbolic link` | 信箱裡有符號連結擋在要寫的路徑上（`outbox/`、`files/`、專案資料夾…）。信箱只該有一般檔案與資料夾，那個連結是有人放進去的，什麼都沒寫。向對方確認；`git -C <clone> log -- <路徑>` 看是誰加的。不要自己順著連結寫。 |
| 結束碼 1、`the clone holds commits that are not letters or attachments sent by pigeon (…), so nothing was pushed` | clone 裡有形狀不是 `pigeon send` 做出來的 commit（訊息不是 `<你的署名>: <信 id>`（後面最多再接一行 trailer）、動了信與附件以外的檔、改過或刪掉檔、不只是一封信加它的附件）：`pigeon` 只推自己檢查過的東西，所以 `send`、`push` 都拒絕。看的是 commit 的形狀與內容，不是誰做的：手動做出來、形狀與內容都合格的 commit 也會被推。每個 commit 單獨看：一個加了東西、下一個又把它刪掉的 commit，兩個都會被擋。`git -C <clone> log -p --cc refs/remotes/origin/<分支>..HEAD` 與 `git -C <clone> diff --stat refs/remotes/origin/<分支> HEAD` 看是什麼；不要的自己用 git 退掉（退法見上面「結束碼 3」那一列）；真的要寄的內容，放到 clone 以外的資料夾，用 `pigeon send` 重寄：自己用 git 推的東西沒有寄出前檢查，壓縮檔裡面的內容 `git log -p` 也看不到。 |
| 結束碼 1、`commits that wait to be pushed hold what the outbound checks refuse, so nothing was pushed` | 長得對的 commit，推送前會從 commit 本身再掃一次：發現金鑰格式、金鑰檔名、檔案太大，或（要人決定的）deny list 命中（commit 訊息也掃：它跟 commit 一起推出去）；訊息列出是哪個 commit 與檔案。金鑰類沒有旗標：不要的 commit 自己用 git 還原（先看 `git -C <clone> log -p --cc refs/remotes/origin/<分支>..HEAD`，確定丟的是哪些），再重寄。只有 deny list 命中、而且你親眼看過那些確切的檔，才加 `pigeon push <別名> --allow-internal`。 |
| 結束碼 1、`blocked: git would store … differently from the bytes that were checked` | `.gitattributes`、`core.autocrlf` 之類的轉換規則，會讓 git 存進去的位元組和掃描過的不同（例如把 CRLF 換成 LF）。信沒有寫出去、暫存區已還原。`git -C <clone> check-attr -a -- <路徑>` 看是哪條規則；附件可以先包成 `.tar.gz` 再寄，或請人調整規則。 |
| 結束碼 1、`blocked: the commit holds … differently from the bytes that were checked` | 信寫好之後，git 實際 commit 進去的內容和寄出前檢查過的位元組不一樣：通常是這個 clone 的 hook（`.git/hooks/pre-commit` 之類）或 filter 在 commit 的當下改了檔。訊息最後是 `The commit was taken back and nothing was sent`：commit 已經收回、信沒有寄出、暫存區已還原（hook 自己加進 commit 的檔會留在資料夾裡，沒被追蹤；看一眼裡面有什麼再刪）。看 `.git/hooks/` 與 `git -C <clone> config --get-regexp filter`，拿掉會改內容的那個再寄。同一條訊息也會出現在 commit 的**訊息**被 hook 改過（多了不該有的行）、hook 多做了別的 commit，或 hook 加進去的檔沒過寄出前檢查的時候。 |
| 結束碼 1、`The commit could NOT be taken back` | 上一列的情形，但 pigeon 沒辦法把 commit 退回去（例如 hook 讓分支被鎖住、`.git` 不能寫）：commit 和信的檔案**留在 clone 裡**，沒有寄出。之後的 `pigeon push` 會把它當成待推的 commit 重新檢查，過不了的（例如裡面有金鑰）不推；過得了的也不要直接推，先照下面退回去，再寄一次。訊息裡有 git 的原話與一行退回的指令：`git -C <clone> reset -q <前一個 commit>`（commit 退掉、檔案留在資料夾裡），再用 `git -C <clone> status --short` 找出那些檔、刪掉；hook 或 filter 修好之前不要再寄。訊息開頭若是 `The commit was taken back`，commit 已經退掉了，只是那些檔還留在暫存區，做法一樣。 |
| 結束碼 1、`blocked: this clone fetches from … but pushes to …`／`pigeon doctor` 的 `FAIL [別名] this clone fetches from …` | 這個 clone 抓取與推送用的是不同的 repo（`remote.origin.pushurl`、`pushInsteadOf` 設到了別處）。pigeon 檢查的是「抓取那邊還沒有的 commit」，推到另一個 repo 的東西就不是它檢查過的。一個信箱只有一個 repo：兩邊用同一個位址（協定不同沒關係，https 抓、ssh 推算同一個）：`git -C <clone> remote set-url origin <位址>`，再 `git -C <clone> config --unset-all remote.origin.pushurl`。留的通常是抓取的那個位址：對方在那裡。是 `pushInsteadOf` 規則造成的話，規則在你的 git 設定裡：`git config --show-origin --get-regexp 'insteadof$'` 會列出在哪個檔，到那裡拿掉它，或改到不再涵蓋這個位址。同一個 repo 因主機別名不同被誤判時，也請兩邊設成同一個位址（只有 GitHub 會把大小寫、`.git`、https／ssh 當成同一個 repo；別的主機，使用者、連接埠、路徑的大小寫都要一模一樣）。`git could not tell where a push of this clone goes`：git 沒說推送位址是什麼，pigeon 就當它不是同一個 repo，不推；`git -C <clone> remote -v` 看設定。 |
| `bad trailer '…'` ／ `blocked by the outbound checks` 裡有 `the commit message` | `--trailer` 是加在 pigeon 每個 commit 訊息最後的一行，格式 `名稱: 文字`（名稱是英數與 `-`，冒號後一個空格，文字 200 字內，最後不能是空格；不能有換行、tab 或看不見的字元）。commit 訊息會跟信一起被對方看到，所以也過寄出前檢查：裡面有金鑰格式或 deny list 的字，`send` 就拒絕。改掉：`pigeon peers set <別名> --trailer '<名稱: 文字>'`（`--trailer ''` 是不加）。 |
| 結束碼 1、`more than the 200 commits that pigeon looks at one by one wait to be pushed` | 等著推的 commit 多到不是正常寄信會有的量，pigeon 不逐一檢查。`git -C <clone> log -p --cc refs/remotes/origin/<分支>..HEAD` 自己看（`--stat` 看不到內容；`--cc` 讓 merge commit 也顯示內容），確定了用你自己的 git 推。 |
| `… lists more than … bytes of file names` | 對方往信箱推了數量大得不正常的檔案（正常的信箱只有幾百個檔）。pigeon 不把這麼長的清單讀進記憶體，所以停下來；用訊息裡印的 `git ls-tree -r --name-only <ref> \| head` 看是什麼，向對方問清楚。 |
| `git fetch failed in … cannot tell what is waiting to be pushed` ／ `cannot compare this clone with refs/remotes/origin/main … the first push of a new mailbox is done by hand` | `send`、`push` 要先 fetch 才知道有什麼待推：連不到遠端，或這個分支還沒出現在遠端（全新的空 repo）就不推。訊息最後一行的 `git said:` 是 git 的原話（網址裡的帳密已遮蔽）。網路好了再跑；全新信箱的第一次 push 由人用 git 做：`git -C <clone> push -u origin <分支>`。 |

**改寫還沒推上去的 commit 的作者**（只動「本機有、遠端沒有」的 commit；已經推出去的不要碰）：

```bash
git -C ~/pigeon/<別名> config user.email "<數字>+<帳號>@users.noreply.github.com" &&
git -C ~/pigeon/<別名> rebase --exec 'git commit --amend --no-edit --reset-author' refs/remotes/origin/<分支> &&
pigeon push <別名>
```

## 三、收信與 `wait`

| 症狀 | 可能原因 → 處置 |
|---|---|
| `pigeon wait` 一掛上去就結束 | 印出 `NEW …`：還有未讀的信。`pigeon new` 看是哪些，處理完 `pigeon seen <id>`（寄出回信不會自動標已讀），再重掛。印出別的訊息：是出錯了，照那句話在這份文件裡找。 |
| 對方寄了新信，`pigeon wait` 過了一會兒才回來 | 正常：它每 60 秒看一次（`--poll` 或 `PIGEON_POLL` 可調）。 |
| 對方動了 `CLAUDE.md` 之類的檔，`pigeon wait` 沒反應 | 正常：`wait` 只為新信醒來；`CHANGED` 要靠 `pigeon new`（開工、每次 `wait` 回來時跑）或哨兵發現。見下一節。 |
| `GitHub (the remote) has been unreachable for 30 minutes; stopping the wait` | 連續 30 分鐘 fetch 失敗：網路、SSH key 或權限問題。修好之後重掛；原因同第一節。訊息尾巴若有 `(the branch of <別名> is not on the remote)`，是連得上遠端、但那個分支不見了（被刪、改名，或從來沒推過）：前面會先印一次 `note: [<別名>] the remote has no branch main (…)`；向邀請人確認分支怎麼了。 |
| `note: [<別名>] the mailbox cannot be read (…)`／`stopping the wait: the mailbox of <別名> cannot be read` | fetch 成功，但信箱的檔案清單讀不出來（對方推了大得不正常的東西，見 `lists more than … bytes of file names`，或 git 讀失敗）：沒辦法知道有沒有新信，所以 `wait` 不會靜靜地一直等。先 `git -C <clone> ls-tree -r --name-only refs/remotes/origin/<分支> | head` 看是什麼，再向對方確認。 |
| `pigeon doctor` 的 `steering files could not be checked: …` | 比對會影響 agent 的檔時讀不到遠端分支的內容（空 repo、分支還沒 fetch 到，或清單大得不正常）：不算「相符」。先 `pigeon new` 抓一次；還是不行，原因就在後面那句話裡。 |
| `note: [別名] N folder(s) have names pigeon cannot use …` | 對方的專案資料夾名稱含空白、中文或其他符號（專案名只能用英數與 `. _ -`），裡面的信不會被列出來。請對方改名（`git mv`）；想先看內容，用訊息裡那行 `git … ls-tree` 指令。 |
| 對方說他寄了，我的 `pigeon new` 沒有 | 他那邊可能結束碼 3（還沒推上去）；或寄到別的專案／別名。`git -C ~/pigeon/<別名> fetch` 後 `git log refs/remotes/origin/<分支> --oneline -5`。 |
| 信 id 的日期和我的日曆對不上 | 信 id 與時間用信箱約定的 UTC 偏移（`mailbox.json` 的 `id_offset`），不是你機器的時區。 |
| `pigeon seen` 說分不出是哪個信箱 | 有多個信箱：加 `--peer <別名>`。 |
| `SKIPPED <別名>/<專案> <信 id>  (not read: …)` | 那封信的檔案是連結（或讀不到），`pigeon` 不讀它，所以不會把內容印給你或 agent。它仍算一封未讀：向對方確認；`git -C <clone> log -- <路徑>` 看是誰加的；要結案可以 `pigeon seen <專案>/<信 id>`。 |
| `note: [別名] N file(s) in inbox/ or outbox/ folders are not named like letters` | 那些檔的名稱不是 `YYYYMMDD-HHMM_slug.md`，不會被當成信列出來，也不算未讀。是對方要給你的東西的話，請他寫成信（附件放 `files/`）。 |
| `pigeon seen` 說 `… exists in several projects of mailbox …: name the one you mean` | 同一個信 id 在不同專案裡都有：寫 `pigeon seen <專案>/<信 id>`，或直接給 `pigeon new` 印出的檔案路徑。 |
| `pigeon seen` 說 `--project … contradicts …: name one project` | `--project` 和信 id 前面的專案名不同（例如 `--project p2 p1/<信 id>`）：只留一個。標錯專案的信會讓沒讀過的信看起來已讀，所以它不猜。 |
| `pigeon seen` 說 `there is no letter … from … in mailbox …` | id 打錯，或信剛到（先 `pigeon new` 抓下來）。不存在的 id 不再默默略過。 |

## 四、`CHANGED` 一直出現

`CHANGED <路徑>` 代表會影響 agent 的檔（`CLAUDE.md`、`AGENTS.md`、`.claude/`、腳本、`PROTOCOL.md`、`README.md`、`mailbox.json`…）和**人看過的版本**不同。

1. `pigeon review-diff <別名>`：看差異原文。
2. 同意才 `pigeon accept <別名> --commit <sha>`（sha 是 `review-diff` 最後印出的那個 commit：記下的就是人讀過的那一版；不加 `--commit` 時記的是 `origin/<分支>` 目前的樣子，哨兵或 `pigeon new` 在中間抓到的新東西也會一起算進去）；不同意就別接受，並向對方問清楚為什麼動它。
3. `review-diff` 印 `warning: [別名] git fetch failed, so what follows is the state of the last fetch that worked` 而且結束碼是 3：這次抓不到遠端，你看到的是上一次抓到的狀態，不是對方現在的。先修好連線再看一次，不要照這份接受。diff 超過 1 MB 時，它印 `the diff is longer than … bytes and was cut here` 與讀完整份的 git 指令；檔案裡的控制字元會顯示成 `<U+XXXX>`：那是對方的檔案裡真的有的字元，不是亂碼。
4. 接受之後又出現：表示又被改了（`git log -- <路徑>` 看是誰、什麼時候）。如果對方例行會改 `README.md` 之類的檔，請他不要動；哨兵對同一組變動只通知一次。
5. `CHANGED (no baseline recorded: review, then `pigeon accept <別名>`)`：這邊還沒有記錄過任何「看過的版本」（沒有經過 `pigeon join` 的 clone，或基準檔不見了），所以沒有檔名可報。哨兵通知這一種的時候，文字是 `信箱裡有可能影響 session 的檔，但這邊還沒有記錄過看過的基準版本`，同樣不列檔名。照 1、2 做：`pigeon review-diff <別名>` 讀過，同意才 `pigeon accept <別名> --commit <sha>`。

## 五、哨兵與通知

| 症狀 | 可能原因 → 處置 |
|---|---|
| `pigeon sentinel ensure` 結束碼 4 | 它會說原因：在 Slurm job 裡（請從登入節點起）；`<home>/sentinel/disabled` 存在（刪掉）。 |
| `pigeon sentinel …` 結束碼 1、印 `no peers configured yet` | 還沒有任何信箱：`ensure`、`status`、`test-notify` 都要先有一個；先 `pigeon join` 或 `pigeon create`。 |
| `pigeon sentinel status`：not running | `pigeon sentinel ensure`；失敗就看 `~/.config/pigeon/sentinel/daemon.log` 和 `daemon.out`（若設了 `PIGEON_HOME`，在那底下）。 |
| 沒收到通知 | ① `pigeon sentinel test-notify` 通不通？沒設頻道（`pigeon doctor` 會用 `info` 提醒）。② 通知指令找不到：哨兵以乾淨環境啟動，只保留 `PATH`、`HOME`、`SSH_AUTH_SOCK` 等少數變數（例外：webhook 設定裡用 `url_env` 指名的網址變數，會從啟動哨兵的那個 shell 帶進去；變數是哨兵已經在跑之後才設的，要 `pigeon sentinel stop` 再 `ensure` 才拿得到）；指令名會用那個 `PATH` 找，找不到就改寫成絕對路徑（`test-notify` 是在你自己的終端機裡跑的，用的是你的環境變數，所以它通過了不代表哨兵也找得到：直接寫絕對路徑最保險）；桌面通知（`notify-send`）還要 `DISPLAY`、`DBUS_SESSION_BUS_ADDRESS`，哨兵不帶，這時改用 webhook（[PLAYBOOK.md](PLAYBOOK.md) 第 7 節）；寫進檔案只留紀錄，不會叫醒你。③ 有寬限時間：事件成立之後，要人處理的事等 2～5 分鐘，session 能處理的等 5～15 分鐘，沒人理才通知；而「信放著沒人讀」這種事件本身還要先累積 3～5 分鐘才成立，所以一封沒人讀的信大約 7～18 分鐘後才通知你（沒有 session 在處理時約 7～8 分鐘）。④ 額度用完：每個信箱每小時 4 則、每天 12 則，全部合計每小時 12 則、每天 40 則。⑤ webhook 回的是轉址（3xx）：pigeon 不跟隨轉址，算沒送到（`test-notify` 的訊息會有 `(a redirect: not followed)`）；改用轉址之後的最終網址。⑥ 通知服務暫時不通：同一件事連續失敗 5 次後先擱置約 6 小時再試，不會從此放棄。⑦ 你的網路要經過 HTTP proxy 才出得去：哨兵的乾淨環境不含 `http_proxy`／`https_proxy`／`no_proxy`（proxy 網址常帶帳密，所以不自動帶），webhook 會失敗，而在你終端機裡跑的 `test-notify` 卻會成功；改用 `command` 通知，在指令裡自己指定 proxy（例如 `curl -x <proxy> …`；proxy 要帳密的話，不要寫進設定檔）。 |
| 同一件事一直通知 | 預設同一件事最多通知 3 次（第一次之後每隔 6 小時提醒一次，最多兩次；用 `sentinel.remind_s`、`sentinel.remind_max` 調，見 [PLAYBOOK.md](PLAYBOOK.md) 第 7 節）。把事情處理好，事件會自己結案（信標了已讀、又有人在等、`CHANGED` 接受了、信推上去了、讀得到遠端了）；只有 `HISTORY` 要自己結案：`pigeon sentinel ack <別名>#<編號>`。 |
| 一直說「沒人在看」，但我有掛 `pigeon wait` | ① `pigeon doctor` 說 `ps` 不可用：哨兵看不到行程，只能靠登記檔。② `wait` 跑在別的 `PIGEON_HOME` 或別的機器（家目錄不共用）：哨兵看不到它。③ `wait` 已經結束（有新信就會結束）卻沒重掛。 |
| `FETCH_FAILING`（連續 30 輪、預設約 30 分鐘取不到遠端），但我手動 `git fetch` 是好的 | 兩種常見原因。① 哨兵啟動時繼承了當時 shell 的 `SSH_AUTH_SOCK`，那個 ssh-agent 之後不見了（登出、連線斷）：在有 agent 的 shell 裡 `pigeon sentinel stop` 再 `pigeon sentinel ensure`；或在 `~/.ssh/config` 指定不依賴 agent 的 `IdentityFile`。② fetch 本身成功，但之後讀不到信箱分支的內容（遠端 repo 還是空的、分支被刪或改名）：事件文字會寫 `fetch 之後讀不到分支內容`；`git -C ~/pigeon/<別名> ls-tree refs/remotes/origin/<分支>` 也會失敗或什麼都不印。 |
| 兩台機器共用同一個家目錄，擔心起了兩個哨兵 | 不會：同一個 home 只有一個評估者（鎖加心跳）；第二台 `ensure` 會說「已經有一個在跑」；萬一鎖被別的行程搶走，原來那個哨兵會在 `daemon.log` 寫 `lost the daemon lock` 並自己停下，之後什麼都不再寫。心跳是另一條執行緒每約 15 秒寫一次的，評估一輪要好幾分鐘也不會被當成死掉；`daemon.log` 偶爾出現 `heartbeat not written (daemon.lock could not be checked): …` 只表示那一次沒寫成（磁碟忙、共用目錄慢），下一次會再試，不必處理，連續出現才要查那個目錄。手動 `pigeon sentinel once` 評估期間也算評估者：已經有哨兵在跑就不跑（結束碼 3），跑到一半鎖被搶走就停下（結束碼 1）。`PIGEON_HOST` 可給這台機器指定名字。 |
| `HISTORY` | 信箱的歷史被改寫，或既有的信／附件被改、被刪（哨兵比較的是前後兩輪看到的分支狀態：兩輪之間改了、又被另一個正常 commit 還原的，看不到）。**先別寄信**。`git log refs/remotes/origin/<分支>` 與 `git reflog` 看不到被丟掉的東西；用 `git -C <clone> reflog show refs/remotes/origin/<分支>` 找 forced-update 那一行（事件也直接給了 `old`／`new`），再 `git log --oneline <新>..<舊>`、`git diff --stat <舊> <新>`、`git show <舊>:<路徑>`，向對方確認；處置見 [SECURITY.md](SECURITY.md) 第 8 節與 [PLAYBOOK.md](PLAYBOOK.md) 第 11 節。 |
| `PIGEON_SENTINEL_DOWN`（`pigeon sentinel wait` 結束碼 5） | 沒有哨兵活著：`pigeon sentinel status`，再在沒有 scope 的 shell 跑 `pigeon sentinel ensure`；失敗就看 `daemon.log`。沒加 `--max-seconds` 時要連續約 3 分鐘沒有哨兵才會印；加了就在時間到的那一刻判斷。 |
| `pigeon sentinel ack` 說 `there is no event number N` | 編號打錯，什麼都沒確認。`pigeon sentinel events --all` 看真正的編號，或寫 `<別名>#<編號>`。 |
| 想暫時關掉哨兵 | `pigeon sentinel stop`，再 `touch ~/.config/pigeon/sentinel/disabled`（刪掉恢復；否則 agent 開工步驟裡的 `ensure` 會把它拉起來）。 |
| 想看哨兵做了什麼 | `pigeon sentinel events --all`、`pigeon sentinel status --json`、`daemon.log`。 |

## 六、其他

- **想從頭來過**：`pigeon peers remove <別名>`（只從設定移除），確定不要了再自己刪 `~/pigeon/<別名>` 與 `~/.config/pigeon/state/<別名>`，然後重新 `pigeon join`。
- **換電腦**：在新機器重新安裝工具箱（有人邀請你的話，先問他現在該用哪個 commit：邀請信上的是第一次安裝用的）、`pigeon join`；**寄信之前，先把舊機器的 `~/.config/pigeon/deny.txt` 拷過來**（`join` 建的只是範本）；替某個信箱另外掛過 deny 檔的，那個檔也拷過來，用 `pigeon peers set <別名> --deny <檔案路徑>` 再掛一次。通知也要重新設。已讀紀錄也不會跟著走，會把舊信再列成未讀一次，用 `pigeon seen --all --peer <別名>` 一次標完。
- **裝好之後想搬到另一個資料夾**（例如家目錄快滿了）：`<新的資料夾>` 先建好，要只有你能寫入，路徑不要有空白。有開哨兵就先 `pigeon sentinel stop`。
  1. 把工具箱複製過去，讓 `pigeon` 改指到新的那一份：

     ```bash
     cd <新的資料夾> && mkdir pigeon-kit && cp -R ~/pigeon-kit/. pigeon-kit && ln -sf "$PWD/pigeon-kit/bin/pigeon" ~/.local/bin/pigeon && pigeon verify
     ```

     印出 `ok:` 開頭的一行就成功了，這時才刪掉舊的 `~/pigeon-kit`。沒印出來的話，舊的還能用：`ln -sf ~/pigeon-kit/bin/pigeon ~/.local/bin/pigeon` 接回去。
  2. 已經有信箱的話，再把信箱搬過去：

     ```bash
     cd <新的資料夾> && mv ~/pigeon . && ln -s "$PWD/pigeon" ~/pigeon
     ```

     原來的 `~/pigeon` 會變成連結，不要刪：設定裡記的路徑靠它才找得到信箱。

  要用哨兵的話，最後再 `pigeon sentinel ensure`。
- **想換語言**：`pigeon config set lang zh-TW`（或 `en`），通知、指令告訴你的下一步、之後新建的信箱都跟著換；只換一封邀請信，用 `pigeon invite <別名> --lang en`。信箱裡的 `README.md`、`PROTOCOL.md` 用哪一種，建信箱時就定了（`pigeon create --lang`）。錯誤訊息、`pigeon doctor`、`--help` 一律是英文。
- **平台**：Linux（實測過）；macOS 預期可用但還沒實測；Windows 請用 WSL。
- **工具箱完整性 FAIL**：`pigeon verify` 會列出哪些檔被改、缺、多，以及被換成連結的檔、被 `.gitignore` 藏起來的編譯過的 Python（`__pycache__`、`.pyc`）。停止使用：`mv ~/pigeon-kit ~/pigeon-kit.old` 搬開，再重新安裝：有人邀請你，照 [ONBOARDING.md](ONBOARDING.md) 第 1 節做，commit 用你現在問邀請人拿到的那一個（邀請信上的是第一次安裝用的）；你是邀請人，用 [PLAYBOOK.md](PLAYBOOK.md) 第 1 節的那一段。
- **取得工具箱時，`git clone` 說 `destination path '…/pigeon-kit' already exists`**：`~/pigeon-kit` 已經有一份（例如上次中斷的安裝）。`mv ~/pigeon-kit ~/pigeon-kit.old` 搬開，再把安裝的那一段整段貼一次。只是要更新，不用重新 clone：見 [ONBOARDING.md](ONBOARDING.md) 第 1 節的「更新」（你是邀請人的話，見 [PLAYBOOK.md](PLAYBOOK.md) 第 5 節）。
- **`git checkout` 說 `did not match any file(s) known to git`**：邀請信上的 commit 在那個 repo 裡找不到：網址不對、commit 抄漏了字（要完整的 40 個字元），或邀請人還沒把那個 commit 推上去。**停下來問邀請你的人**，不要改用別的版本。
