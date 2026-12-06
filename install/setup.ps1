# 寫真產圖機安裝程式（Windows 10／11）
#
# 一般使用者：在資料夾的 install 上按右鍵「在終端機中開啟」，貼上：
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
# AI 助理：可以分步驟執行，見 AGENTS.md。
#   -Step check     檢查 Python
#   -Step venv      建立 .venv 並安裝套件
#   -Step login     登入 Colab（要使用者在視窗裡貼授權碼，必須在看得到的終端機執行）
#   -Step key       輸入 Civitai Key（可略過，之後在網頁「設定」也能填）
#   -Step shortcut  建立桌面捷徑
#   -Step verify    驗證安裝結果
#   -Step all       全部（預設）
param([ValidateSet("all", "check", "venv", "login", "key", "shortcut", "verify")][string]$Step = "all")

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$Py = Join-Path $Venv "Scripts\python.exe"
$Pyw = Join-Path $Venv "Scripts\pythonw.exe"
$Colab = Join-Path $Venv "Scripts\colab.exe"
$App = Join-Path $Root "app"
$ShortcutName = "寫真產圖機.lnk"
# 桌面位置：測試時可用環境變數 TC_DESKTOP 指到別的資料夾，避免蓋掉真正的桌面捷徑
$Desktop = if ($env:TC_DESKTOP) { $env:TC_DESKTOP } else { [Environment]::GetFolderPath("Desktop") }

function Say($msg, $color = "Gray") { Write-Host $msg -ForegroundColor $color }
function Title($msg) { Write-Host ""; Write-Host "== $msg ==" -ForegroundColor Cyan }

function Find-Python {
    foreach ($cand in @(@("py", "-3"), @("python"))) {
        $exe = $cand[0]
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        $pargs = @()
        if ($cand.Count -gt 1) { $pargs += $cand[1] }
        # PowerShell 5.1 在 Stop 模式下，原生程式寫 stderr 會變成中止錯誤（例如 Microsoft Store 的 python 假捷徑）
        $ErrorActionPreference = "Continue"
        try { $ver = & $exe @pargs -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null } catch { $ver = $null }
        $ErrorActionPreference = "Stop"
        # 新版 Python 安裝管理員第一次執行 py 會先印「Downloading: …」再下載，只取最後一行像版本號的輸出
        $ver = @($ver | ForEach-Object { "$_".Trim() } | Where-Object { $_ -match '^\d+\.\d+$' }) | Select-Object -Last 1
        if ($LASTEXITCODE -eq 0 -and $ver) {
            $parts = $ver.Split(".")
            if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 10) { return @{ exe = $exe; args = $pargs; ver = $ver.Trim() } }
        }
    }
    return $null
}

function Step-Check {
    Title "1. 檢查 Python"
    $p = Find-Python
    if ($p) { Say "找到 Python $($p.ver)" "Green"; return $p }
    Say "沒有找到 Python 3.10 以上的版本。" "Yellow"
    Say "請安裝 Python 3.12：在終端機執行下面這行（或到 https://www.python.org/downloads/ 下載，安裝時勾選 Add python.exe to PATH）："
    Say "  winget install -e --id Python.Python.3.12" "White"
    Say "裝好後關掉這個視窗，重新執行安裝程式。"
    exit 1
}

function Step-Venv {
    $p = Step-Check
    Title "2. 建立執行環境並安裝套件（約 1 分鐘）"
    if (-not (Test-Path $Py)) {
        & $p.exe @($p.args) -m venv $Venv
        if ($LASTEXITCODE -ne 0) { throw "建立 .venv 失敗" }
    }
    & $Py -m pip install --disable-pip-version-check -q --upgrade pip
    & $Py -m pip install --disable-pip-version-check -q -r (Join-Path $Root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "安裝套件失敗，請確認網路後重新執行" }
    # 關掉 CLI 每次都印的「有新版本」提示
    $cfgDir = Join-Path $env:USERPROFILE ".config\colab-cli"
    New-Item -ItemType Directory -Force $cfgDir | Out-Null
    $settings = Join-Path $cfgDir "settings.json"
    if (-not (Test-Path $settings)) { '{"enable_update_check": false}' | Out-File -Encoding ascii $settings }
    Say "套件安裝完成：$(& $Py -m pip show google-colab-cli | Select-String '^Version')" "Green"
}

function Test-Login {
    if (-not (Test-Path $Colab)) { return $false }
    $env:PYTHONUTF8 = "1"
    # 只檢查、不登入：讓 CLI 想開瀏覽器時什麼都不做
    $old = $env:BROWSER
    $env:BROWSER = "`"$Pyw`" -c pass %s"
    $out = cmd /c "`"$Colab`" usage < NUL 2>&1"
    $env:BROWSER = $old
    return [bool]($out -match "balance")
}

function Step-Login {
    Title "3. 登入 Colab"
    if (Test-Login) { Say "已經登入 Colab。" "Green"; cmd /c "`"$Colab`" usage < NUL 2>NUL" | Select-String "balance|rate"; return }
    Say "接下來會顯示一個 Google 網址（也可能自動開啟瀏覽器）："
    Say "  1. 用你要拿來產圖的 Google 帳號登入，按「允許」"
    Say "  2. 網頁會顯示一串授權碼，按複製"
    Say "  3. 回到這個視窗，在 Enter the authorization code 後面按右鍵貼上，按 Enter"
    Say "這個帳號需要有 Colab 運算單元（Colab Pro 或隨用隨付）。" "Yellow"
    $env:PYTHONUTF8 = "1"
    & $Colab usage
    if (-not (Test-Login)) { throw "登入沒有完成，請重新執行：powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Step login" }
    Say "登入完成。" "Green"
}

function Step-Key {
    Title "4. Civitai Key（可略過）"
    $has = & $Py -I (Join-Path $App "tools.py") has-key
    if ($has -eq "yes") { Say "已經設定過 Civitai Key。" "Green"; return }
    Say "有 Civitai Key 才能用 Moody V7 Global、Moody V7、萌妹版；沒有也能用官方 Z-Image Turbo 與 MiniMax-H3。"
    Say "申請方式："
    Say "  1. 到 https://civitai.com 註冊並登入（可用 Google 帳號）"
    Say "  2. 右上角頭像 → Settings（或直接開 https://civitai.com/user/account）"
    Say "  3. 拉到最下面「API Keys」→「Add API key」→ 取個名字 → Save → 複製那串 Key"
    $sec = Read-Host -AsSecureString "貼上 Civitai Key 後按 Enter（略過請直接按 Enter）"
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    if ([string]::IsNullOrWhiteSpace($plain)) { Say "略過。之後可以在網頁右上角「設定」填。"; return }
    $env:TC_KEY = $plain.Trim()
    & $Py -I (Join-Path $App "tools.py") save-key
    Remove-Item Env:TC_KEY
}

function Step-Shortcut {
    Title "5. 建立桌面捷徑"
    $icon = Join-Path $App "icon.ico"
    if (-not (Test-Path $icon)) { & $Py -I (Join-Path $App "tools.py") make-icon | Out-Null }
    $desktop = $Desktop
    $lnk = Join-Path $desktop $ShortcutName
    $shell = New-Object -ComObject WScript.Shell
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $Pyw
    $s.Arguments = "`"$(Join-Path $App 'local_server.py')`""
    $s.WorkingDirectory = $App
    $s.Description = "寫真產圖機：開啟產圖網頁"
    if (Test-Path $icon) { $s.IconLocation = $icon }
    $s.Save()
    Say "已建立桌面捷徑：$lnk" "Green"
}

function Step-Verify {
    Title "驗證"
    $ok = $true
    foreach ($f in @($Py, $Pyw, $Colab, (Join-Path $App "local_server.py"))) {
        if (Test-Path $f) { Say "  有  $f" "Green" } else { Say "  缺  $f" "Red"; $ok = $false }
    }
    if (Test-Login) { Say "  Colab 已登入" "Green" } else { Say "  Colab 尚未登入（執行 -Step login）" "Yellow"; $ok = $false }
    $lnk = Join-Path $Desktop $ShortcutName
    if (Test-Path $lnk) { Say "  桌面捷徑存在" "Green" } else { Say "  沒有桌面捷徑（執行 -Step shortcut）" "Yellow"; $ok = $false }
    $tests = Join-Path $Root "tests"
    $r = cmd /c "`"$Py`" -I -m unittest discover -s `"$tests`" -q 2>&1"
    if ($LASTEXITCODE -eq 0) { Say "  內建測試通過" "Green" } else { Say "  內建測試失敗：$($r | Select-Object -Last 3)" "Red"; $ok = $false }
    if ($ok) { Say "安裝完成。" "Green" } else { Say "還有步驟沒完成。" "Yellow" }
    return $ok
}

switch ($Step) {
    "check" { Step-Check | Out-Null }
    "venv" { Step-Venv }
    "login" { Step-Login }
    "key" { Step-Key }
    "shortcut" { Step-Shortcut }
    "verify" { if (-not (Step-Verify)) { exit 1 } }  # 失敗時結束碼 1，AI 才不會只看結束碼就誤判成功
    "all" {
        Step-Venv; Step-Login; Step-Key; Step-Shortcut
        if (Step-Verify) {
            Title "以後怎麼用"
            Say "以後只要點兩下桌面的「寫真產圖機」就會開啟產圖網頁。" "White"
            Say "不用開任何背景程式：關掉網頁約 2 分鐘後程式會自己結束；Colab 機器做完會自動關閉。" "White"
            $go = Read-Host "現在開啟嗎？（Y/N）"
            if ($go -match "^[Yy]") { Start-Process -FilePath $Pyw -ArgumentList "`"$(Join-Path $App 'local_server.py')`"" -WorkingDirectory $App }
        }
    }
}
