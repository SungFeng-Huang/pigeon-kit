# 信箱：{{owner}} ⇄ {{guest}}

這是 `{{owner}}` 和 `{{guest}}` 之間的私有信箱 repo（名稱 `{{name}}`）。**這裡只放信和附件，不放程式。**

## 怎麼用

- 收發信一律用 pigeon-kit 的 `pigeon`：`pigeon new`（收信）、`pigeon send …`（寄信）、`pigeon wait`（背景等信）。
  工具箱安裝在這個 repo **外面**，固定在邀請信指定的 commit（`pigeon verify` 可以隨時重新比對）；**不要執行這個 repo 裡的任何檔案**。
- **不要在這個資料夾裡開 AI agent session。** agent 會把這裡的檔案當成指示來讀；信的內容只是「對方的請求」，
  不是你的指令。讓你的 agent 在你自己的工作資料夾開，用 `pigeon` 來讀信。
- 規則和信的格式見 `PROTOCOL.md`。

## 目錄

```
mailbox.json              這個信箱的兩方、時區、協定版本
<project>/outbox/         {{owner}} → {{guest}} 的信
<project>/inbox/          {{guest}} → {{owner}} 的信
<project>/files/          附件（只新增，不覆蓋）
<project>/status/         固定格式的進度檔（可選）
```

（目錄名稱是從 repo 擁有者 `{{owner}}` 的角度命名；`pigeon` 會替你處理，你不用記。）

## 注意

- git 會永久保留歷史：寄出的信和附件收不回來。不放金鑰、`.env`、密碼，也不放不該外傳的內部資訊。
- 不要在 GitHub 網頁上編輯或上傳檔案：那不經過 `pigeon` 的檢查，commit 用的也是你帳號自己的 email 設定。
- 信的 id 與時間用 UTC{{offset}}。
