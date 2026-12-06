# 給 AI 助理的安裝說明

使用者把這個 repo 的網址（https://github.com/howufu2024-bit/Colab-Photographs）交給你（Claude Code、Codex、Antigravity 或其他能在使用者電腦上執行指令的 AI 程式助理），目的通常是「幫我安裝」。請照本檔帶使用者完成安裝，**從下載程式開始都由你做**，使用者不用自己下載 ZIP。使用者多半不是工程師：用台灣繁體中文、一步一句、說清楚要他按哪裡。

如果你是不能在使用者電腦上執行指令的聊天介面（例如網頁版的對話），請直接告訴使用者：要改用 Claude Code、Codex 或 Antigravity 這類能操作電腦的 AI 助理，或照 README「方法二：自己裝」。

## 規則

1. 只支援 Windows 10／11。其他系統請直接告訴使用者目前不支援。
2. 不要讀取、印出或要求使用者把 Civitai Key 貼到對話裡。Key 由使用者自己在終端機（`-Step key`）或網頁「設定」輸入。
3. Colab 登入需要使用者在看得到的終端機貼授權碼，你的工具通常無法互動輸入：請使用者自己執行該步驟。
4. 不要替使用者在 Google 或 Civitai 的授權頁按「允許」。
5. 不要啟動 Colab 產圖（會花使用者的運算單元），除非使用者明確要求試產。
6. 安裝位置裝完後不能搬：桌面捷徑指向資料夾裡的 `.venv` 與 `app`。不要裝在桌面、下載或暫存資料夾。

## 步驟

順序：你先做 0 到 2 → 請使用者做 3、4 → 使用者說做完後，你做 5、6。

所有指令都在 PowerShell 執行。0 以外的指令都要先切到安裝資料夾（repo 根目錄）。

0. 取得程式（由你代為下載）：
   - 位置：預設 `D:\寫真產圖機`，沒有 D 槽就用 `C:\寫真產圖機`。開始前用一句話問使用者「要裝在 D:\寫真產圖機 嗎？」，使用者沒意見就用預設。
   - 資料夾已經存在：
     - 裡面有 `.git`：表示之前裝過，執行 `git -C "<位置>" pull` 更新，接著從步驟 2 繼續。
     - 沒有 `.git`：不要覆蓋，改用另一個新名稱（例如 `D:\寫真產圖機2`），並告訴使用者。
   - 電腦有 git（`git --version` 有回應）：
     ```powershell
     git clone https://github.com/howufu2024-bit/Colab-Photographs.git "D:\寫真產圖機"
     ```
   - 沒有 git：用 PowerShell 下載 ZIP 解壓縮（不用另外裝 git）：
     ```powershell
     $dst = "D:\寫真產圖機"; $zip = Join-Path $env:TEMP "Colab-Photographs.zip"; $tmp = Join-Path $env:TEMP "Colab-Photographs-unzip"
     Invoke-WebRequest -UseBasicParsing https://github.com/howufu2024-bit/Colab-Photographs/archive/refs/heads/main.zip -OutFile $zip
     Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
     Move-Item -LiteralPath (Join-Path $tmp "Colab-Photographs-main") $dst
     Remove-Item -LiteralPath $zip, $tmp -Recurse -Force
     ```
1. 檢查 Python（需要 3.10 以上，3.12 到 3.15 實測可用）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step check
   ```
   失敗時請使用者安裝 Python 3.12（`winget install -e --id Python.Python.3.12`，或 python.org 下載並勾選 Add python.exe to PATH），裝好後重開終端機再檢查。第一次執行可能先下載 Python，要等約 30 秒。
2. 建立環境與安裝套件（約 1 分鐘）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step venv
   ```
3. 登入 Colab（使用者本人執行）。請使用者：
   1. 用檔案總管打開安裝資料夾（例如 `D:\寫真產圖機`）。
   2. Windows 11：在空白處按右鍵，選「在終端機中開啟」。Windows 10：按住 Shift 再按右鍵，選「在這裡開啟 PowerShell 視窗」。
   3. 貼上下面這行，按 Enter：
      ```powershell
      powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step login
      ```
   4. 瀏覽器登入要拿來產圖的 Google 帳號 → 按允許 → 複製授權碼 → 貼回終端機按 Enter。帳號需要有 Colab 運算單元（Colab Pro 或隨用隨付）。

   如果畫面直接顯示「已經登入 Colab」：這台電腦之前登入過（登入存在 Windows 認證管理員，跟著 Windows 帳號走）。問使用者要不要用同一個 Google 帳號；要換帳號，請他先執行 `.\.venv\Scripts\colab.exe logout`，再執行一次上面的登入指令。
4. Civitai Key（選用，使用者本人執行）：先教申請——登入 civitai.com → 右上角頭像 → Settings（https://civitai.com/user/account）→ 最下方 API Keys → Add API key → 複製。然後請使用者在同一個終端機執行下面這行貼上 Key；不想設定就直接按 Enter 略過，之後在網頁「設定」填：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step key
   ```
5. 建立桌面捷徑：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step shortcut
   ```
6. 驗證：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install\setup.ps1 -Step verify
   ```
   結束碼 0、最後一行是「安裝完成。」才算完成；結束碼 1 時，看「缺」「尚未」「失敗」那幾行，回到對應步驟重做。

## 完成後要告訴使用者

1. 以後只要點兩下桌面「寫真產圖機」，會開啟產圖網頁。
2. 沒有背景程式：關掉網頁約 2 分鐘後程式自動結束；Colab 機器做完閒置 5 分鐘自動關機。
3. 每次開機會要求雲端硬碟授權一次：點網頁黃色提示的「開啟 Google 授權頁」→ 允許 → 回來按「我已允許」。
4. 圖存在電腦「圖片\寫真產圖」與雲端硬碟「我的雲端硬碟\AI產圖」。
5. 安裝資料夾不要搬動；要移除時照 README「移除」做。

## 排錯

- 紀錄檔：`%APPDATA%\TianCaiColab\server.log`。
- 「找不到 Colab CLI」：重跑 `-Step venv`。
- 「讀不到 Colab 用量」：重跑 `-Step login`。
- 網頁打不開：確認 `.venv\Scripts\pythonw.exe` 存在，重跑 `-Step shortcut`。
- 不花錢檢查網頁：`.venv\Scripts\python.exe app\local_server.py --mock`（模擬模式）。
