# 寫真產圖機

用你自己的 Google Colab 運算單元產圖。在電腦上打開一個網頁，貼上提示詞、按「開始產圖」，程式會自動開 Colab GPU 機器、裝好模型、產圖，把圖存到你的電腦與你自己的雲端硬碟，做完幾分鐘後自動關機。

- 不用開 Colab 筆記本，不用懂程式。
- 以後只要點兩下桌面的「寫真產圖機」。
- 沒有背景常駐程式：關掉網頁約 2 分鐘後程式自己結束；正在產圖時會先做完、存好、關掉 Colab 才結束。
- 只支援 Windows 10／11。

## 需要準備

1. Google 帳號，且有 Colab 運算單元（Colab Pro、Pro+ 或隨用隨付）。
2. 選用：Civitai 帳號與 Civitai Key（要用 Moody 系列模型才需要）。

## 安裝

### 方法一：請 AI 助理幫你裝（推薦）

打開能操作你電腦的 AI 程式助理（Claude Code、Codex、Antigravity 等；網頁版的聊天對話不能裝），貼上這段話：

```
幫我安裝 https://github.com/howufu2024-bit/Colab-Photographs
```

AI 會自己下載程式，照 [AGENTS.md](AGENTS.md) 一步一步帶你做。你不用自己下載 ZIP。遇到要你本人操作的地方（登入 Google、複製授權碼、貼 Civitai Key），AI 會停下來教你。

### 方法二：自己裝

1. 下載這個專案（綠色 Code 按鈕 → Download ZIP），解壓縮到固定位置，例如 `D:\寫真產圖機`。之後不要搬動這個資料夾。
2. 打開資料夾裡的 `install`，在空白處按右鍵「在終端機中開啟」（Windows 10 是按住 Shift 再按右鍵，選「在這裡開啟 PowerShell 視窗」），貼上：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

3. 照畫面指示完成：
   - 沒有 Python 時，會告訴你一行安裝指令。
   - 登入 Colab：瀏覽器登入 Google、按允許、複製授權碼，貼回終端機。
   - Civitai Key：可以現在貼，也可以之後在網頁「設定」裡填。
   - 完成後桌面會出現「寫真產圖機」。

## 每天怎麼用

有截圖的完整教學：[使用教學](docs/教學.md)。

1. 點兩下桌面的「寫真產圖機」，瀏覽器會開啟產圖網頁。
2. 貼上提示詞，一組一段，段與段之間空一行。一次最多 100 組。
3. 選每組張數（1 到 4，或在「自訂」填 1 到 20）、比例、模型、GPU，畫面會顯示預估時間與預估花費。
4. 按「開始產圖」，進度區會依序顯示：開機 → 雲端硬碟 → 建置 → 產圖 → 閒置 → 已關機。
5. 雲端硬碟授權：每次開機會出現黃色提示，點「開啟 Google 授權頁」→ 選帳號 → 按「允許」→ 回來按「我已允許」。不想存雲端可以按「這次略過」，或在設定裡關掉。授權會等 10 分鐘；沒來得及按或按了略過，之後可以按黃色提示的「重新連接雲端硬碟」，不用重開機。等你授權的同時，機器已經在背景安裝與下載模型，晚一點按不會多花建置時間。
6. 做完的圖會出現在相簿，原圖存在電腦的「圖片\寫真產圖」資料夾，並同時存在雲端硬碟「我的雲端硬碟\AI產圖\日期」。
7. 一批做完後 Colab 會閒置 5 分鐘再自動關機，這段時間送出新的提示詞會直接接著做，不用再等開機。
8. 不要的圖：按相簿卡片上的「刪除」；要一次刪很多張，按相簿右上角「選取多張」，點圖片勾選（或「全選目前顯示的」），再按「刪除選取的」。電腦上的原圖會移到資源回收筒（可以還原），相簿紀錄一起移除；雲端硬碟那份不會刪，要到雲端硬碟自己刪。

## 模型

| 選項 | 需要 | 說明 |
|---|---|---|
| 自動 | 無 | 開到 L4 用 MiniMax-H3；T4 有 Civitai Key 用 Moody V7 Global，否則用官方 Z-Image Turbo |
| MiniMax-H3 | L4 | 寫實度最高，只能在 L4 跑；跑不動時自動改用替代模型 |
| Moody V7 Global／Moody V7／萌妹版 | Civitai Key | Z-Image Turbo 架構的寫實微調模型 |
| Z-Image Turbo 官方版 | 無 | 不需要 Key |
| 自訂模型 | 視來源 | 在「設定 → 自訂模型」貼上 Z-Image Turbo 架構主模型檔的下載連結 |

第一次用某個模型要先下載，時間差很多：Moody V7 Global 約 1.5 分鐘，Moody V7 約 12 分鐘，萌妹版約 18 分鐘。網頁的預估時間會依模型分別計算，下載過一次後改用你自己的實測時間。

### 模型授權

本工具不包含、也不散布任何模型檔案，模型都是在你自己的 Colab 機器上從原始網址下載。各模型的授權以官方頁面為準，使用前請自行確認並遵守（以下為 2026-12-06 查閱的摘要，不是法律意見）：

| 模型 | 授權 | 重點 |
|---|---|---|
| [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo) | Apache 2.0 | 可商用 |
| [MiniMax-H3-Image](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image) | MiniMax 社群授權 | 授權地區排除歐盟、英國、韓國、美國；年營收超過 100 萬美元或提供託管服務要另取得書面授權；公開 AI 生成內容時要清楚揭露；不得用產出結果訓練其他模型 |
| [Moody Real Mix](https://civitai.com/models/621441)（Moody V7 Global、Moody V7、萌妹版） | Civitai 作者授權 | 需標註作者 catlover1937；不得販售產出的圖片；不得分享合併或衍生模型 |
| [ComfyUI](https://github.com/comfyanonymous/ComfyUI) | GPL-3.0 | 本工具只在你的 Colab 機器上從官方 repo 下載執行，不修改、不散布 |

本工具的程式碼採 [MIT 授權](LICENSE)。

## GPU 與花費

| 設定 | 說明 |
|---|---|
| 先搶 L4，搶不到改 T4 | 預設 |
| 只用 L4 | 搶不到就不產圖 |
| 只用 T4 | 較便宜，不能跑 MiniMax-H3 |

- 網頁上方會顯示 Colab 剩餘運算單元、每小時用量、這次已花多少。
- 設定裡可以設「餘額低於幾單元就不開機」。
- 第一次開機要下載模型（約 20 到 50 GB，在 Colab 機器上下載，不佔你的網路），之後每張約 15 到 40 秒。

## 常見問題

- **網頁打不開／顯示連不到本機服務**：程式已經結束，重新點桌面捷徑即可。
- **按了產圖一直停在開機**：Colab 暫時沒有 GPU，可以把 GPU 改成「只用 T4」再試。
- **圖片在哪裡**：相簿右上角「開啟資料夾」。
- **想確認 Colab 有沒有關**：網頁上方顯示「Colab 未開機」就是已關；也可以到 colab.research.google.com 右上角「管理工作階段」查看。
- **紀錄檔**：`%APPDATA%\TianCaiColab\server.log`。

## 內容規則

產圖前會檢查提示詞：描寫未成年人（18 歲以下）的裸露或性內容，一律不產圖。

## 移除

1. 先登出 Colab（要在刪資料夾之前做）：在專案資料夾按右鍵「在終端機中開啟」（Windows 10：Shift＋右鍵「在這裡開啟 PowerShell 視窗」），貼上下面這行按 Enter：
   ```powershell
   .\.venv\Scripts\colab.exe logout
   ```
   Google 登入存在 Windows 的「認證管理員」，只刪資料夾不會清掉。如果資料夾已經刪了，或登出後認證管理員裡還有：開「控制台 → 認證管理員 → Windows 認證」，在「一般認證」找到名稱有 `google-colab-cli` 的項目（可能有兩個），逐一按「移除」。如果你另外也在用 Colab 命令列工具，登出後要重新登入。
2. 刪掉桌面的「寫真產圖機」。
3. 刪掉整個專案資料夾。
4. 刪掉 `%APPDATA%\TianCaiColab`（設定與 Civitai Key）。
5. 刪掉 `%USERPROFILE%\.config\colab-cli`（Colab 命令列工具的設定與執行紀錄）。
6. 選做：刪掉 `%LOCALAPPDATA%\pip\cache`（安裝套件時的下載快取，約 60 MB）。Python 本身是你自己裝的，要移除請到「設定 → 應用程式」。
7. 已產出的圖在「圖片\寫真產圖」，雲端硬碟那份在「我的雲端硬碟\AI產圖」，要不要刪由你決定。

以上資料夾的路徑可以直接貼到檔案總管上方的網址列，按 Enter 就會打開。

## 開發者

- 模擬模式（不花運算單元）：`.venv\Scripts\python.exe app\local_server.py --mock`
- 測試：`.venv\Scripts\python.exe -I -m unittest discover -s tests`、`.venv\Scripts\python.exe -I tests\scenario_mock.py`
- 網頁實操測試（Playwright）：見 `tests\ui\說明.md`
- 架構：本機服務 `app/local_server.py` 透過 Google 官方 [Colab CLI](https://pypi.org/project/google-colab-cli/) 開機、上傳 `app/vm/worker.py`、逐組 `colab exec` 產圖、`colab download` 取回原圖。

©2026 [霍家私塾](https://huobest.com/)
