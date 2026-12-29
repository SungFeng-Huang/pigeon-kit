# 安全說明：這套工具防什麼、不防什麼

[English](../SECURITY.md) | **繁體中文**

pigeon-kit 是**降低意外**的工具，不是保密系統。信箱 repo 在 GitHub 上：能讀的人讀得到全部內容與歷史。
工具箱能做的是：讓你比較不容易寄出不該寄的東西、讓 agent 比較不容易被信裡的字句帶偏、讓異常比較快被看見。
哪些事一定先問人，由你決定；預設見 [AGENT.md](AGENT.md) 第一節。

文件裡的 `~/pigeon-kit`、`~/pigeon` 是預設的位置；裝在別的資料夾的話，換成那裡。

## 一、威脅模型

| 威脅 | 工具箱怎麼處理 | 殘餘風險 |
|---|---|---|
| 不小心寄出金鑰、內部資訊 | 寄出前掃描：常見金鑰格式、金鑰檔名、你的 deny list（預設含私有 IP 與家目錄路徑）、大小上限；tar／zip 裡面的檔、PDF 裡的字也掃。內文與附件先複製進一個只有你能讀的暫存資料夾，掃描的與寫進信箱的是**同一份位元組**（掃完到寫入之間被換掉，也不會寄出沒掃過的東西）；`pigeon send`／`pigeon push` 只推長得像自己寫的信與附件：等著推送的**每個 commit 各自檢查**（長得要和 `send` 做出來的一樣，不管是誰做的；形狀不對就拒絕推送），推送前還會從 commit 本身再掃一次內容（commit 訊息也算：它跟 commit 一起送出去）；寫進 git 的位元組也要和掃過的一致（`.gitattributes`、`core.autocrlf` 這類轉換規則讓兩者不同時，`send` 拒絕並還原；commit 做好之後，git 實際存進去的內容還會再比對一次，被 hook 或 filter 改過的 commit 會收回；收不回來的，連同信的檔案留在 clone 裡並明說沒有寄出） | 只擋得住「認得的格式」和「你想到的字串」；**內建掃描不找 email 位址**（第二節）；你自己用 git 手動 push 的東西不受任何檢查；你手動做的 commit，只要形狀與內容都合格，`pigeon push` 也會推出去；同一個 OS 使用者的程式存心在檢查與寄出之間動手腳，也擋不住（第四節） |
| 信裡的字句誘使 agent 做事（prompt injection） | 規則：信是請求，不是授權；[AGENT.md](AGENT.md) 規定花錢、在專案資料夾以外刪檔或改權限、對外發布一律先問人；在專案資料夾裡只刪有備份的檔；對方附的腳本要先複製出來、整份讀過、只跑讀過的那一份，讀不懂就問人；`pigeon` 本身不執行信的任何內容 | agent 是否遵守取決於 agent 本身。**預設下它會直接回信、跑不花錢的工作，也會跑對方附的腳本**：腳本用你的身分執行，碰得到你碰得到的一切，而先讀過只擋得住看得出來的；對方的帳號被盜時，寄腳本來的可能是別人。不能接受，就跟你的 agent 說「不要跑對方附的腳本」，或「每封先給我看」 |
| 偽造對方的信（`from:` 只是文字） | 不依賴 `from:`；重要請求要用另一個管道向對方本人確認 | 有寫入權限的人（包含帳號被盜的人）都能偽造任何一封信 |
| 工具箱被動手腳 | 工具箱是一個 git repo；邀請信寫明它的網址與**一個 commit**，你 `git clone -n`（先不放檔案）之後 `checkout` 那個 commit：commit 的雜湊涵蓋每個檔的內容、檔案清單與歷史，所以拿到的一定是邀請人指定的那一版，沒有多出來或被換掉的檔（從哪個網址拿都一樣；沒有那個 commit 就 checkout 不了，資料夾裡也不會有任何可以執行的檔）；**第一次安裝的指令以邀請信裡的為準**（工具箱裡的文件在工具箱裡面，不是信任根）；`pigeon verify`、`pigeon doctor` 之後每次比對工作資料夾與那個 commit；啟動程式只依路徑載入工具箱自己的套件，工具箱目錄、`bin/` 與目前目錄都不在匯入路徑上 | 邀請信本身被換掉（網址與 commit 一起被改）就失效；工具箱不能自己第一次驗證自己；啟動程式管不到你自己環境裡已經被動過的部分：`PYTHONPATH`、`sitecustomize`、被換掉的 Python，或你自己把 `~/pigeon-kit` 換成指向別處的連結（第三節） |
| 信箱裡的特殊檔（`CLAUDE.md`、`.claude/`、腳本、hook 設定）影響 agent | `join` 時額外的檔、或和這份工具箱自己會寫的版本不一樣的 `README.md`／`PROTOCOL.md`／`mailbox.json`，先停下來讓人讀；之後這些檔和「人看過的版本」不同時發 `CHANGED`；人 `pigeon accept <別名> --commit <sha>` 記下的是他讀過的那個 commit（`pigeon review-diff` 最後印出），不是之後才抓到的新版本；`join` 也一樣：顯示給人讀的檔和之後記為已讀的檔綁在一起，加了 `--accept-steering` 重跑時，對方若在兩次之間改了那些檔，會再停一次（`這些檔和這個指令上次給你看的不一樣`）；第一次就帶 `--accept-steering` 也一樣不算數（這個指令還沒給你看過那些檔：什麼都不接受，先列出來並記下）；`review-diff` 抓不到遠端時會明說看的是上一次成功抓到的狀態（結束碼 3）；接受之前，agent 不得把它們當指示 | 人沒仔細看就接受了；`CHANGED` 期間 `pigeon send` 不會被擋 |
| 事後改寫歷史、偷偷改已寄出的信 | 協議只新增，`pigeon` 從不 force push；哨兵每輪拿上一輪看到的 commit 和這一輪看到的 commit 比對：前者還是不是後者的祖先、既有信／附件有沒有被改、被刪，發 `HISTORY` | **偵測，不阻止**：有寫入權限的人可以 force push；之後的調查是人的事。偵測比較的是哨兵前後兩輪看到的分支狀態：兩輪之間改了、又被另一個正常 commit 還原的，看不到 |
| 一個合作的資料混進另一個合作 | 一個合作一個 repo；scoped session；附件不得取自任何信箱 clone；每個信箱可再疊加自己的 deny 檔；各自獨立的已讀紀錄、基準、`policy.json`、事件、通知額度 | scope 是約定，不是作業系統邊界（第四節） |
| 對方檔案裡的控制字元操控你的終端機（清畫面、蓋掉已印出的字、雙向文字） | `pigeon review-diff` 印出對方寫的檔名與 diff 時，控制字元與會重排文字的字元一律顯示成 `<U+XXXX>`；diff 最多印 1 MB，其餘要自己用 `git diff` 看（訊息會寫指令） | 你自己用 `cat` 讀信，終端機怎麼處理就怎麼處理：不確定時用 `cat -v` |
| 已讀紀錄與基準被信箱裡的檔蓋掉或導向別處 | 已讀檔與基準資料夾必須在所有信箱 clone 之外，不只是這個信箱的（`peers add --seen` 或 `--baseline-dir` 指到 clone 裡會被拒絕，`pigeon doctor` 會把已經這樣設的標成 FAIL；寫入時也再檢查一次，而且一層一層看路徑：只要經過一個站在 clone 裡的連結，不論它今天指到哪裡（那是對方能改的），都算在 clone 裡，`refusing to write the seen file: …` 或 `the baseline: …`）；寫入時不順著連結（`refusing to write …: it is a symbolic link`），基準檔先寫成暫存檔再改名 | 同一個 OS 使用者的程式不受這些限制 |
| 信箱裡的符號連結把讀寫導到信箱外（讀走你的檔、寫進別處） | clone 以 `core.symlinks=false` 建立（連結在你這邊只會變成一般檔案）；`pigeon send` 寫入前逐層檢查路徑，遇到連結就拒絕（`refusing to use …: it is a symbolic link`）；`pigeon new` 不讀成了連結的信，只印 `SKIPPED …` | 有寫入權限的人放得進連結；是誰、為什麼放，要你自己追問 |
| `join` 被給了會執行程式或被當成選項的網址、或跳出資料夾的別名 | 網址以 `-` 開頭、用 `ext::` 這類 transport helper、含控制字元、（主機的網址）帶 `?` 或 `#`（token 常放在那裡），一律拒絕；`git clone` 用 `--` 隔開網址並設 15 分鐘上限；別名只能用英數、`_` 與 `-`，最多 31 字 | 網址指向誰，仍要你確認是邀請你的人給的 |
| 求助時貼出去的 `pigeon doctor`、邀請信帶出別的合作或帳密 | `pigeon doctor` 印網址與 git、ssh 的錯誤訊息時，把帳密（ssh 只印 `使用者:密碼@主機` 時也一樣）、`?`／`#` 後面的內容、任何位置的已知金鑰格式字串遮成 `***`（先遮再截斷；被截斷的那一截只留完整的字，長訊息尾端的 token 也留不下來）；沒指定別名時會列出本機每個信箱，所以求助時貼 `pigeon doctor <別名>`；`pigeon invite` 遇到含帳密、帶 `?`／`#`、或含金鑰格式字串的遠端網址就拒絕，並先驗證專案名、GitHub 帳號、`--kit-commit`（完整的 commit 雜湊）與 `--kit-url`（一行純文字、不帶帳密的 git 位址，不含 `<`、`>`、反引號）的格式，網址用 shell 引號包好，每個欄位只填一次（填進去的值不會再被當成欄位名稱處理）（邀請信是要被貼進終端機執行的）；`pigeon create` 只有在邀請信裡沒有要補的空格、工具箱和網址沒有要先看過的地方、信箱放在 GitHub 的 SSH 網址（這台機器的 git 也是 push 到那裡）而工具箱的網址是單純的網址、文字也通過信要過的檢查（金鑰格式、你的 deny list）時，才把它放進新信箱的第一個 commit（`INVITE.md`）。放進去之後它再從 commit 讀回來比對：git 存下來的和檢查過的不一樣，就重做一個不含它的 commit。有一項不成立，信箱照建、不放這個檔；這台機器的 git 如果還是自己往那個 commit 放了一個 `INVITE.md`，或自己多加了 commit（hook），`pigeon create` 就停下來、不建信箱。`pigeon invite` 只有在確認得了第一個 commit 裡的那份邀請信還適用時，才再印一次帶連結的那一句：那個 commit 是 `pigeon create` 在這台機器上記下的那一個、仍是歷史的起點，信箱仍放在 GitHub 的 SSH 網址、這台機器的 git 也還是 push 到那裡，它寫的專案還在，檔的內容就是 `pigeon invite` 今天替那個專案做出來的邀請信，這段文字也過得了信要過的檢查。印出的文字過不了檢查，或檢查沒辦法看它，它會說 | 貼出去的東西，貼之前自己看過 |
| 推到的不是被檢查的那個 repo | `send`／`push` 要求抓取位址與推送位址指向同一個 repo；不同就拒絕，`pigeon doctor` 標 FAIL（`this clone fetches from … but pushes to …`）。原因：pigeon 檢查的是抓取那邊還沒有的 commit，推到另一個 repo 會連抓取那邊的歷史一起補上去。「同一個」只在確定時才成立：GitHub 的位址不分協定（https／ssh）、連接埠（22、443）、帳號與 repo 名的大小寫、`.git`；其他主機照寫的比，使用者、連接埠、路徑、大小寫都要一樣（只有最後的 `/` 不算；`http(s)://` 網址的主機名稱不分大小寫、預設的連接埠可以省略，ssh 網址不行，因為 `~/.ssh/config` 可以讓它們連到不同的地方）；本機路徑看它實際指到哪裡。git 說不出推送位址時也拒絕（`could not tell where a push of this clone goes`） | 同一個 repo 有兩個只有你知道的別名時會被誤擋，兩邊改成同一個位址即可（寧可誤擋，不可誤放） |
| 遠端放了一個叫 `main` 或 `origin/main` 的 tag，讓 pigeon 讀到舊的 commit、漏掉新信或 `CHANGED`，或讓推送進退兩難 | pigeon 讀、拉、推都用完整的 ref 名稱（`refs/remotes/origin/<分支>`、`refs/heads/<分支>`；git 拿到短名稱時，tag 贏過分支）；目前分支也不靠 `--short`（同名 tag 存在時它會印出 `heads/main`） | 你自己下的 git 指令要自己寫完整名稱：`git log origin/main` 仍可能被同名 tag 遮蔽 |
| clone 的 hook 或 filter 在 commit 的當下改了內容，或 pull 在推送前改變了要推的東西 | commit 做出來之後再從 commit 本身檢查一次：檔案是檢查過的那些位元組、剛好多一個 commit、通過每個待推 commit 都要過的檢查（一封我方的信、訊息、每個檔的寄出前掃描，不論檔是誰放進去的）；不過的 commit 退回（`reset --soft`），退不回的連同檔案留下並明說（之後的 `push` 會把它當待推的 commit 再檢查，過不了的不推）；每次 pull 之後、push 之前再檢查一次 | hook 以你的身分執行，能做任何事，包括 push 之後才發生的；同一個 OS 使用者的程式不受限制 |
| 真實 email 寫進公開歷史 | 遠端（抓取的位址，或任何一個推送的位址）是 github.com 時，`join`、`create`、`send` 都檢查 noreply 位址；用 git 的 `insteadOf` 規則或 `~/.ssh/config` 幫 GitHub 取了別名（`git@github-work:…`）也一樣，看不出是哪台主機的網址也當作 GitHub；檢查的是 git 實際會用的身分（環境變數 `GIT_AUTHOR_EMAIL`、`GIT_COMMITTER_EMAIL` 比 clone 的 `user.email` 優先） | 只對 github.com；其他主機自己設 `require_noreply: "yes"`。在 GitHub 網頁上直接編輯信箱的檔案，不經過 `pigeon`，用的是帳號自己的 email 設定：不要在網頁上編輯 |
| 通知通道洩漏內容或被注入 | 通知只含別名、專案名、信 id、件數、經過的分鐘數、你在 registry 設的 `--duty` 原文、負責 session 的名稱，以及 `CHANGED`／`HISTORY` 事件裡被動到的檔案路徑，**不含信件內文與摘要**；遠端來的字串先去掉控制字元與連結／提及語法才進通知；webhook 網址不寫進設定檔，放在另一個檔（建議權限 600），或放在設定的 `url_env` 指名的環境變數（常駐的哨兵只從啟動它的 shell 帶進這一個變數；已經在跑的哨兵要 `pigeon sentinel stop` 再 `ensure` 才拿得到新設的變數）；webhook 必須自己回 2xx：轉址不跟隨、算沒送到，網址只收 `http`／`https` | 通知服務本身（Slack 等）看得到這些中繼資料；**不要把機密寫進 `--duty`、slug、專案名** |
| 狀態檔被其他使用者讀 | `pigeon` 建立的設定、狀態、紀錄檔與資料夾，權限都是 0600／0700（程式啟動時設 umask 077；資料夾另外明寫 0700，因為共用磁碟若設了預設 ACL，umask 不算數） | 同一個 OS 使用者的任何程式都讀得到；你自己事先建好的檔（例如放 webhook 網址的檔）權限要自己設；不認 Unix 權限的磁碟（某些網路掛載）擋不住別人 |

## 二、寄出前檢查的限制

- **金鑰格式**：只認得列舉過的兩種。① 有固定前綴的：OpenAI／Anthropic／OpenRouter 的 `sk-…`、`nvapi-…`、GitHub token、Hugging Face、AWS 存取金鑰 id、Slack token、Google API key、PEM 私鑰標頭。② 沒有前綴、靠**同一行前面的名稱**認的：S3（與 S3 相容儲存）的 secret，名稱是 `aws_secret_access_key`、`SecretAccessKey`、`secret_key` 這一類，後面接一長串像亂數的字（字母之間夾著數字）。名稱和值分在兩行、那串字裡有 `key`、`secret` 這類字（通常是變數名），就認不出來。自家內部 token 的格式它不認得：放進 deny list。
- **金鑰檔名**：`.env*`、`*.pem`、`id_rsa*`、`id_ed25519*`、`id_ecdsa*`、`*.p12`、`*.pfx`，**不分大小寫**（`ID_RSA`、`cert.PEM` 也擋），包含在 tar／zip 裡面的。
- **deny list**：每行一條**正規表示式**（所以 `.` 會比對任意字元，要字面的點寫 `\.`）、不分大小寫（用 Python `re.IGNORECASE` 的規則：`É` 與 `é` 算同一個字，但需要完整大小寫摺疊的對應，像 `ß` 與 `SS`，不算）、**逐行**比對檔案內容（LF、CRLF、單獨的 CR 都算換行，所以跨行的字串比對不到）。超過 4 MB 的單一一行會切成互相重疊的段落（重疊 512 位元組）來掃：比重疊更長的樣式可能被切開而漏掉，`^`、`$` 錨定的樣式在這種行上對到的是段落的頭尾，不是整行的頭尾。清單檔本身必須是 UTF-8：讀不了就拒絕寄信，不會默默略過。編碼過（base64）的內容看不到；壓縮檔、PDF、圖片見下面三條；檔名不在比對範圍內（檔名規則見上一條）。
- **壓縮檔**：`.tar`、`.tar.gz`/`.tgz`、`.tar.bz2`、`.tar.xz`、`.zip` 的成員會逐一掃描（解開後合計上限 500 MB，防 zip bomb）；Office 檔（`.docx`、`.xlsx`、`.pptx`）其實是 zip，一樣拆開來掃，比對的是讀者看到的字（一個詞中間換了格式也對得到；追蹤修訂裡刪掉的字還留在檔案裡，也會比對）；單獨壓縮的一個檔（`.gz`、`.bz2`、`.xz`）解開來掃。掃不進去的檔（壞掉的壓縮檔、加密的 zip）**不寄**。**只拆一層**：壓縮檔裡面的壓縮檔、Office 檔、PDF，以及 `.7z`、`.rar`、`.zst`、舊的 Office 檔（`.doc`、`.xls`、`.ppt`）和加了密碼的 Office 檔，沒有看過裡面就寄出，`pigeon send` 會印一行 `note: …` 說是哪幾個。
- **PDF**：把每一頁的字取出來掃，命中時說是第幾頁。取字靠這台機器上的 `pdftotext`（poppler）或 `gs`（Ghostscript），`pigeon doctor` 會說有沒有。兩個都沒有、這份 PDF 讀不了（加了密、壞了、太長），或某幾頁沒有字（掃描、圖片、空白頁），就看不到：**照樣寄出**，但會印一行 `note: …`，說是整份還是哪幾頁，請自己看過。頁面上的圖片裡的字也看不到，同下一條。在行尾被斷成兩截的字串對不到；檔案屬性（作者、標題）、註解、夾在 PDF 裡的附件，不一定看得到。
- **圖片**：裡面的字完全看不到，也不會提醒。截圖要自己看過再寄。其他二進位檔（資料檔、錄音、影片）也一樣，只看得到直接寫在檔案裡的字。
- **不找 email 位址**：內建的掃描**沒有** email 規則（也不找姓名、電話、帳號）。要擋公司的 email 網域，寫進 deny list（例如 `@corp\.example\.com`；`.` 要寫成 `\.`）。commit 用的 email 是另一件事，由 noreply 檢查處理（第一節的「真實 email」那一列）。
- **大小**：單檔預設上限 50 MB（十進位：50,000,000 位元組；GitHub 單檔上限 100 MB）。每個信箱可以改：`pigeon peers set <別名> --max-bytes <位元組>`。信本身（連同標頭）也受同一個上限。
- **內文必須是 UTF-8 文字**，第一行是 `摘要：…`（≤ 80 字）：這是方便讀者與 agent，不是安全檢查。
- **旗標**（都是**人**的決定，agent 不自己加）：`--allow-internal`（deny list 命中仍寄出；`pigeon send` 與 `pigeon push` 都有）只在人看過**那份確切的檔案**之後使用；`--allow-clone-path`（內文或附件取自信箱 clone 裡）；`--allow-no-summary`（沒有 `摘要：…` 第一行）。金鑰命中與金鑰檔名**沒有任何旗標能繞過**。
- **只推自己寫的**：`pigeon send` 與 `pigeon push` 推送前，會把 clone 裡「本機有、遠端沒有」的 **commit 一個一個**檢查（只看合起來的結果，會漏掉「一個 commit 加了東西、下一個又刪掉它」：兩個都會被推出去）。每個 commit 必須長得和 `pigeon send` 做出來的一樣：訊息是 `<你的署名>: <信 id>`（後面最多再接一行 `名稱: 文字` 的 trailer，即 `--trailer`；訊息本身也過一遍寄出前檢查）、只新增一封你這邊的信和同一個專案 `files/` 底下的附件（不核對信裡有沒有列到它們，也不重看摘要行：那只是方便讀者的格式，不是安全檢查）、都是一般檔案（不是可執行檔或連結）、需要 noreply 時作者與提交者都是 noreply 位址。形狀不對的 commit（訊息不對、動了別的檔、改過或刪掉檔、不只是一封信加它的附件）都讓它拒絕推送（`the clone holds commits that are not letters or attachments sent by pigeon`）。看的是 commit 的**形狀與內容**，不是誰做的：手動做出來、形狀與內容都合格的 commit 也會被推出去，所以你自己手動 commit 的東西，要自己先看過。長得對的 commit，推送前還會**從 commit 本身**（不是從工作目錄）把內容用寄出前檢查再掃一次（`commits that wait to be pushed hold what the outbound checks refuse`）：金鑰命中沒有旗標能繞過；deny list 命中時，人看過那些確切的檔之後才用 `pigeon push <別名> --allow-internal`。不確定遠端現況時也不推：`git fetch` 失敗就停下來，全新信箱的第一次 push 由人用 git 做；抓取與推送的位址指向不同的 repo 時也不推（pigeon 檢查的是抓取那邊還沒有的 commit）。這不是禁止你用 git：你要手動推當然可以，只是那一份不會經過上面的寄出前檢查。
- **從別的路出去的檔**（上傳、共用資料夾）：`pigeon scan <別名> </絕對路徑/檔>…` 照 `send` 檢查附件的方式檢查它們，什麼都不寄：檔名和內容，比對金鑰格式和那個信箱適用的 deny list，壓縮檔、PDF、圖片的限制同上。檔名是單獨比對的，不含前面的資料夾：deny list 裡為較長路徑寫的那一行，在這裡比對不到它。信另外有的東西（標頭、commit）不在裡面。它自己另有三點。信箱的大小上限不適用：500 MB 以內的檔才查，更大的直接擋。它沒有旗標：人能放行的是只被 deny list 擋下的檔，和寄信一樣。沒有程式逼 agent 跑它，或逼 agent 用它查過的那個檔：只有 `ok` 那一行印出它查過的內容的 sha256，可以和出去的那個檔比對。

這些檢查能擋住常見的疏忽，擋不住蓄意。預設下，agent 寄信之前沒有人會再看一次：**讓它開始收發之前，先把 deny list 補好**；內容特別敏感的合作，就要它每封先給你看。

## 三、工具箱的完整性與信任根

- **信任根**是邀請信：它寫明工具箱的 git 網址與**一個 commit**。它到對方手上有兩種方式：邀請人直接傳的一段文字，或邀請人傳的一個連結，開的是信箱第一個 commit 裡的 `INVITE.md`。連結指定了那個 commit，而且 `pigeon create` 是把檔案從那個 commit 讀回來比對過才印出連結的；所以邀請人把信箱推上去之後，開出來的就是邀請人的 `pigeon create` 寫的內容：能寫入信箱的人改得了 repo 最上層的那個檔，改不了連結開出來的內容。連結打不開的時候，請邀請人把當初印出來的那個連結原樣再傳一次，或直接傳整封邀請信；不要改拿 repo 最上層的那個檔。連結說不了它是誰傳的，所以要由邀請人親自傳（repo 裡的檔看不出是誰放的，GitHub 的通知也只說有個帳號把你加進去了）。邀請信只在加入時讀一次，之後 pigeon 不替你盯著那個檔（它不在 `CHANGED` 管的檔案裡）：日後重新安裝，請問邀請人要用哪個 commit，不要再從那個檔拿。照 [ONBOARDING.md](ONBOARDING.md) 第 1 節 `git clone -n`，再 `checkout` 那個 commit：commit 的雜湊涵蓋每個檔的內容、檔案清單與歷史，所以拿到的一定是邀請人指定的那一版，沒有多出來或被換掉的檔；網址是鏡像或轉貼也一樣，那裡沒有這個 commit 就 checkout 不了。`-n` 讓 clone 先不放檔案：在切到那個 commit 之前，你的電腦上沒有任何一個沒驗證過、可以執行的檔（就算把整段指令一次貼上也一樣）。`"<commit>^0"` 的 `^0` 讓 git 只認 commit：少了它，伺服器只要把預設分支取名成那串雜湊，`checkout` 就會取出那個分支現在的內容。repo 放在本機或共用磁碟時要寫成 `file:///…`：直接給路徑，git 只是複製檔案，不會重算雜湊（`pigeon invite` 會拒絕這種網址）。
  **第一次安裝的指令也以邀請信為準，不以工具箱裡的文件為準**：ONBOARDING.md 與說明書寫了同樣的步驟，但它們在工具箱裡面；工具箱被換掉時，裡面的文件會一起被換掉，換成少了一道檢查的版本也看不出來。邀請信和那些文件不一致、或邀請信沒有那幾行指令，就停下來問邀請你的人。
  **你是邀請人的話**，`README.md` 和 `PLAYBOOK.md` 的那一段直接拿公開 repo 上最新的一版，沒有誰先指定一個 commit：信任的是那個 repo 現在的內容。你發出去的邀請信會寫明你裝的是哪個 commit，對方拿到的和你一樣。
  **擋不住有人把整封邀請信換掉**（網址與 commit 一起被改）：邀請信要從你信得過的管道收（例如邀請你的人本人傳的訊息），不要照一個來路不明的轉貼做。
- **這份工具箱就是它所在的那個 commit**：`pigeon verify`（`pigeon doctor` 也會跑）用 `git status` 比對工作資料夾與 commit，報出改過的檔、缺的檔、多出來的檔、被換成連結的檔，以及被 `.gitignore` 藏起來的編譯過的 Python（`__pycache__`、`.pyc`）。啟動程式 `bin/pigeon` 只依路徑載入 `pigeon_kit/` 套件，不把工具箱目錄、`bin/` 或目前目錄放進匯入路徑，所以一個名為 `json.py` 的多餘檔案不會取代標準模組；它也不載入任何已編譯的 `.pyc`（執行前先把 bytecode 快取位置指到不存在的地方），所以夾帶進去的編譯檔不會被執行（有測試守著）。多出來的檔本身仍是這份工具箱被動過的徵兆。
- **啟動程式擋的是目前目錄、工具箱目錄和多出來的 `.pyc`，擋不住你自己環境裡已經被動過的部分**：`PYTHONPATH`、`sitecustomize`／`usercustomize`、被換掉的 `python3`，或你自己把 `~/pigeon-kit` 換成指向別處的符號連結。那是同一個使用者的環境已經不可信的情形，超出這個工具箱能保證的範圍（和第四節同理）。
- `pigeon verify`、`pigeon doctor` 是之後的日常檢查，**不能**當第一次驗證（被改過的程式可以說謊）：第一次的驗證是 `checkout` 那一步，由 git 做。
- **升級**：邀請人給你新的 commit，就 `git -C ~/pigeon-kit fetch -q && git -C ~/pigeon-kit checkout -q "<新的 commit>^0"`，再 `pigeon verify`。有開哨兵的話，接著 `pigeon sentinel stop`、`pigeon sentinel ensure`：在跑的還是舊的那一版。不要 `git pull`：它跟著分支走，等於信任那個分支現在的樣子，而不是邀請人給你的那個 commit；也不要從信箱 repo 或任何信裡拿程式。你自己是邀請人時怎麼更新，見 [PLAYBOOK.md](PLAYBOOK.md) 第 5 節。
- **工具箱要裝在只有你能寫入的資料夾**：換得掉工具箱的人，就換得掉你執行的程式。在共用磁碟上，先用 `namei -l <資料夾>` 看它和上面每一層的權限（沒有這個指令就用 `ls -ld` 一層一層看）：`drwx------`、`drwxr-x---` 可以；後六格裡有 `w`（像整組共用的 `drwxrwx---`）就不行。上面的每一層也要看，因為能寫入那一層的人，可以把底下的資料夾整個換掉（最後一格是 `t` 的例外，像 `/tmp`）。避不開時，等於你信任所有能寫入那一層的人。
- **能寫工具箱 repo 的人，就能換掉大家下次更新時拿到的程式**：只給維護者。個人帳號的 private repo 沒有唯讀的協作者（GitHub 的規則），所以不要為了讓合作對象讀得到，就把他加成工具箱 repo 的協作者；設成 public，或放到組織底下只給 Read。
- 工具箱與信箱 repo **刻意分開**：信箱 repo 只有資料；設定檔在 clone 之外（`~/.config/pigeon`），對方無法透過信箱改變你的工具怎麼運作。
- 工具箱只用 Python 標準庫與 git，沒有第三方相依；它自己不連網，網路只經過 git（clone、fetch、push）和你設定的通知 webhook。

## 四、scope 的誠實說明

`PIGEON_SCOPE`／`--scope` 讓一個行程**只看得到**指定的信箱：看不到其他別名（打錯或點名別的別名，只會得到 `unknown peer`）、不能改設定、不能加減信箱，附件與內文預設也不能取自任何信箱的 clone。環境變數的 scope 是上限：`--scope` 只能再縮小，不能放寬或清掉；`--allow-clone-path`（人的覆寫旗標）在 scoped session 裡會被拒絕，要由人在沒有 scope 的 shell 下。它擋的是：

- agent 被信裡的指示帶去讀或寄別的合作對象的東西；
- 人或 agent 的疏忽（貼錯信箱、附錯檔）。

它**不是**作業系統層級的隔離：同一個 OS 使用者下的任何程式都可以直接讀 `~/.config/pigeon` 和各個 clone。要擋住懷有惡意的同機程式，需要不同的 OS 使用者或容器（[PLAYBOOK.md](PLAYBOOK.md) 第 10 節 L3）。

## 五、GitHub 這一側

- 私有 repo 對「有權限的人」是透明的：擁有者、所有協作者；以及 GitHub 本身（合規、事故處理、備份）。
- **寫入權限的人可以**：clone 整份歷史、改檔、force push，並在 repo 設定允許時 fork。請把「協作者」想成「可以帶走整份歷史、也可以改寫它的人」。
- 刪掉 repo 不等於收回：別人的 clone、fork、快取、備份可能還在。
- 憑證：用 SSH key，只放在需要的機器上；**不要**把 token 寫進 remote 網址（會出現在 `.git/config` 和行程列表）；`pigeon invite` 看到含帳密的網址會拒絕印邀請信，`pigeon join`、`pigeon doctor` 印網址時把帳密遮成 `***`，`doctor` 並提醒你改掉。帳號請開雙重驗證。
- 一個合作對象一個 repo，是 GitHub 上唯一真正的存取邊界（分支不是；[PLAYBOOK.md](PLAYBOOK.md) 第 10 節）。

## 六、中繼資料

repo 名、專案資料夾名、信的 slug、時間、誰寫的、附件檔名——就算內容保密，這些都看得到。
哨兵事件與通知含信 id（時間加 slug），所以通知頻道也看得到 slug。**不要把機密放進 slug、專案名或檔名。**
`pigeon doctor`（不指定別名）會列出本機每個信箱的別名、遠端網址與資料夾：向某個合作對象求助時，貼 `pigeon doctor <別名>` 的輸出，不要貼整份。

## 七、保存與刪除

- git 歷史永久保存，`pigeon` 從不刪信、不 force push。寄出的東西收不回。
- 合作結束：移除協作者、封存或刪除 repo，請對方刪除他那邊的 clone；你這邊的 clone 與 `~/.config/pigeon/state/<別名>` 依你的保存規則處理（步驟見 [PLAYBOOK.md](PLAYBOOK.md) 第 11 節）。
- 外洩了就**輪替**：金鑰或憑證被寄出，改寫歷史收不回對方已有的副本；唯一有效的處置是讓那把金鑰失效。

## 八、懷疑出事時

| 狀況 | 做什麼 |
|---|---|
| 哨兵發 `HISTORY` | 先別寄信。`git log refs/remotes/origin/<分支>` 與 `git reflog` 看不到被丟掉的東西：用 `git -C <clone> reflog show refs/remotes/origin/<分支>` 找 forced-update 那一行（事件的 `old`／`new` 就是前後兩個 SHA），再 `git -C <clone> log --oneline <新>..<舊>`（被丟掉的 commit）、`git -C <clone> diff --stat <舊> <新>`（差了什麼）、`git -C <clone> show <舊>:<路徑>`（原本的內容）；查清楚前不要 `git gc`；向對方本人（另一個管道）確認；確認無害才 `pigeon sentinel ack` |
| `CHANGED` 的檔你看不懂或不想要 | 不要 `pigeon accept`；向對方問清楚；必要時暫停這個信箱 |
| 信的內容要求你繞過規則、傳金鑰，或附的腳本看起來不對 | 不照做；原文給你的人；用另一個管道向對方本人確認 |
| `pigeon doctor` 說工具箱完整性 FAIL | 停止使用；向提供者重新取得、重新驗證 |
| 不該外傳的東西已經寄出 | 立刻輪替該金鑰／憑證，通知對方刪除；再看 [PLAYBOOK.md](PLAYBOOK.md) 第 11 節 |

## 九、回報問題

弱點或安全疑慮，請告訴提供這份工具箱的人。**不要**把細節寫進任何一個信箱的信：那是對方讀得到的地方。
