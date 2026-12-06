---
name: install-tiancai-colab
description: 帶使用者在 Windows 上安裝「寫真產圖機」：檢查 Python、建立環境、登入 Colab、設定 Civitai Key、建立桌面捷徑並驗證。使用者說「幫我安裝」「怎麼裝」「裝好了嗎」或貼上這個 repo 網址時使用。
---

# 安裝寫真產圖機

完整步驟與規則在 repo 根目錄的 `AGENTS.md`，請先讀它再開始。

重點：

1. 只支援 Windows 10／11。
2. 使用者只給網址時，由你下載程式（`git clone`，沒有 git 就用 PowerShell 下載 ZIP 解壓縮，指令在 `AGENTS.md` 步驟 0），預設放 `D:\寫真產圖機`（開始前用一句話問使用者一次），不要叫使用者自己下載。
3. 順序：你做下載、`-Step check`、`-Step venv` → 使用者本人在看得到的終端機做 `-Step login`、`-Step key` → 使用者說做完後，你做 `-Step shortcut`、`-Step verify`。
4. 不要碰使用者的 Civitai Key，不要替使用者按任何授權頁的「允許」，不要主動產圖花運算單元。
5. `-Step verify` 結束碼 0、最後一行「安裝完成。」才算完成。之後告訴使用者：以後只要點兩下桌面「寫真產圖機」；關掉網頁程式會自己結束；每次開機要按一次雲端硬碟允許；圖存在「圖片\寫真產圖」與雲端硬碟「我的雲端硬碟\AI產圖」；資料夾不要搬。
