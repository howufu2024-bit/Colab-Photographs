# 給 AI 助理的安裝說明

使用者把這個 repo 交給你（Claude、Codex、Antigravity 或其他 AI 程式助理），目的通常是「幫我安裝」。請照本檔帶使用者完成安裝。使用者多半不是工程師：用台灣繁體中文、一步一句、說清楚要他按哪裡。

## 規則

1. 只支援 Windows 10／11。其他系統請直接告訴使用者目前不支援。
2. 不要讀取、印出或要求使用者把 Civitai Key 貼到對話裡。Key 由使用者自己在終端機（`setup.ps1 -Step key`）或網頁「設定」輸入。
3. Colab 登入需要使用者在看得到的終端機貼授權碼，你的工具通常無法互動輸入：請使用者自己執行該步驟。
4. 不要替使用者在 Google 或 Civitai 的授權頁按「允許」。
5. 不要啟動 Colab 產圖（會花使用者的運算單元），除非使用者明確要求試產。
6. 安裝位置要固定：桌面捷徑指向 repo 內的 `.venv` 與 `app`，裝完後資料夾不能搬。若 repo 在暫存位置，先建議搬到例如 `D:\寫真產圖機` 再裝。

## 步驟

在 repo 根目錄執行（PowerShell）：

1. 檢查 Python：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step check
   ```
   失敗時請使用者安裝 Python 3.12（`winget install -e --id Python.Python.3.12`，或 python.org 下載並勾選 Add python.exe to PATH），裝好後重開終端機再檢查。
2. 建立環境與安裝套件（你可以代為執行，約 1 分鐘）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step venv
   ```
3. 登入 Colab（使用者本人執行）：請使用者在 `install` 資料夾按右鍵「在終端機中開啟」，貼上：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Step login
   ```
   告訴使用者：瀏覽器登入 Google → 按允許 → 複製授權碼 → 貼回終端機按 Enter。帳號需要有 Colab 運算單元（Colab Pro 或隨用隨付）。
4. Civitai Key（選用，使用者本人執行）：先教申請——登入 civitai.com → 右上角頭像 → Settings（https://civitai.com/user/account）→ 最下方 API Keys → Add API key → 複製。然後請使用者執行 `-Step key` 貼上，或跳過，之後在網頁「設定」填。
5. 建立桌面捷徑（你可以代為執行）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step shortcut
   ```
6. 驗證（你可以代為執行），全部顯示綠色才算完成：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step verify
   ```

## 完成後要告訴使用者

1. 以後只要點兩下桌面「寫真產圖機」，會開啟產圖網頁。
2. 沒有背景程式：關掉網頁約 2 分鐘後程式自動結束；Colab 機器做完閒置 5 分鐘自動關機。
3. 每次開機會要求雲端硬碟授權一次：點網頁黃色提示的「開啟 Google 授權頁」→ 允許 → 回來按「我已允許」。
4. 圖存在電腦「圖片\寫真產圖」與雲端硬碟「我的雲端硬碟\AI產圖」。

## 排錯

- 紀錄檔：`%APPDATA%\TianCaiColab\server.log`。
- 「找不到 Colab CLI」：重跑 `-Step venv`。
- 「讀不到 Colab 用量」：重跑 `-Step login`。
- 網頁打不開：確認 `.venv\Scripts\pythonw.exe` 存在，重跑 `-Step shortcut`。
- 不花錢檢查網頁：`.venv\Scripts\python.exe app\local_server.py --mock`（模擬模式）。
