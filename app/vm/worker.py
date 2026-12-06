# -*- coding: utf-8 -*-
"""跑在 Colab VM 上的產圖工人。本機服務用 `colab upload` 放到 /content/tc/worker.py，再用 `colab exec` 呼叫：

    import sys; sys.path.insert(0, "/content/tc"); import worker; worker.setup({...})
    import sys; sys.path.insert(0, "/content/tc"); import worker; worker.generate({...})

輸出協定（每行一則，本機服務逐行解析）：
    STAGE=<代號>|<白話說明>        進入某個階段
    LOG=<文字>                     給使用者看的進度文字
    HEARTBEAT=<秒數>                長步驟每 15 秒一行，避免連線因無輸出中斷
    H3_FAILED=<原因>                MiniMax-H3 跑不動，本機會改用替代模型
    STEP_FAILED=<白話錯誤>          這一步失敗（原因已寫成白話）
    RESULT_JSON=<json>              這一步成功，最後一行
Civitai Key 不經過 exec 內容（exec 內容會被 CLI 寫進本機歷史紀錄），而是由本機上傳 /content/tc_secret.json（機器關閉時一起刪除）。
"""
import hashlib, json, os, random, shutil, socket, subprocess, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request

TC = "/content/tc"
COMFY = "/content/ComfyUI"
COMFY_VERSION = "v0.46.4"
COMFY_PORT = 8188
COMFY_URL = f"http://127.0.0.1:{COMFY_PORT}"
COMFY_TMP = "/content/comfy_tmp_output"
COMFY_LOG = "/content/tc/comfyui.log"
OUT = "/content/tc/out"
SECRET = "/content/tc_secret.json"
STOP = "/content/tc_stop"  # 本機按「中斷」時上傳，內容是要中斷的那一組代號
ZIT_CHUNK = 4  # ZIT 一次最多送 4 張給顯示卡，張數多時分批，T4 才不會記憶體不足
DRIVE_ROOT = "/content/drive/MyDrive"
DRIVE_DIR = "AI產圖"

HF_ZIT = "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files"
ZIT_SHARED = [
    ("text_encoders", "qwen_3_4b-018.safetensors", f"{HF_ZIT}/text_encoders/qwen_3_4b.safetensors"),
    ("vae", "ae.safetensors", f"{HF_ZIT}/vae/ae.safetensors"),
]
BUILTIN = {
    # dl_secs：第一次下載的預估秒數（2026-12-06 實測：Moody V7 Global 約 90 秒、Moody V7 734 秒、萌妹版約 18 分鐘；
    # 官方 ZIT 與 H3 是用建置總時間扣掉安裝與啟動推估）
    "h3": {"label": "MiniMax-H3", "family": "h3", "gb": 49.3, "dl_secs": 150, "files": [
        ("diffusion_models", "minimax_h3_image_pruned_int8_convrot.safetensors",
         "https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors"),
        ("text_encoders", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
         "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/main/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("vae", "minimax_h3_image_vae_fp16.safetensors",
         "https://huggingface.co/Comfy-Org/MiniMax-H3-Image/resolve/main/vae/minimax_h3_image_vae_fp16.safetensors"),
    ]},
    "moody_g": {"label": "Moody V7 Global", "family": "zit", "gb": 20.6, "civitai": True, "dl_secs": 90, "files": [
        ("diffusion_models", "moody-real-V7G_00004__clean.safetensors", "https://civitai.com/api/download/models/3009812")]},
    "moody": {"label": "Moody V7", "family": "zit", "gb": 20.6, "civitai": True, "dl_secs": 750, "files": [
        ("diffusion_models", "moodyRealMix_zitV7-019.safetensors", "https://civitai.com/api/download/models/3005060")]},
    "moody_xhs": {"label": "萌妹版", "family": "zit", "gb": 20.6, "civitai": True, "dl_secs": 1080, "files": [
        ("diffusion_models", "moody-real-V7SE-xhs_00001__clean.safetensors", "https://civitai.com/api/download/models/3092393?fileId=2971882")]},
    "zit": {"label": "Z-Image Turbo 官方版", "family": "zit", "gb": 20.6, "dl_secs": 90, "files": [
        ("diffusion_models", "z_image_turbo_bf16.safetensors", f"{HF_ZIT}/diffusion_models/z_image_turbo_bf16.safetensors")]},
}
ASPECTS = {
    "1:1": {"zit": (1024, 1024), "h3": (2048, 2048)},
    "2:3": {"zit": (832, 1248), "h3": (1664, 2496)},
    "3:2": {"zit": (1248, 832), "h3": (2496, 1664)},
    "3:4": {"zit": (896, 1184), "h3": (1792, 2368)},
    "4:3": {"zit": (1184, 896), "h3": (2368, 1792)},
    "9:16": {"zit": (768, 1344), "h3": (1536, 2720)},
    "16:9": {"zit": (1344, 768), "h3": (2720, 1536)},
}
ZIT_NEGATIVE = "low quality, bad anatomy, extra digits, missing digits, extra limbs, missing limbs, text, watermark"


class Interrupted(Exception):
    """使用者在網頁按了「中斷」。"""


class StepError(RuntimeError):
    """給使用者看的錯誤：訊息已是白話中文與處理方式。"""


def say(key, msg=""):
    print(f"{key}={msg}", flush=True)


def log(msg):
    say("LOG", msg)


class Beat:
    """長步驟每 15 秒印一行 HEARTBEAT，讓本機知道還在跑，也避免 exec 連線因無輸出中斷。"""

    def __init__(self):
        self.stop = threading.Event()

    def __enter__(self):
        self.t = time.time()
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        while not self.stop.wait(15):
            say("HEARTBEAT", round(time.time() - self.t))

    def __exit__(self, *a):
        self.stop.set()


def sh(cmd, err, secret="", timeout=None):
    try:
        r = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, shell=isinstance(cmd, str))
    except subprocess.TimeoutExpired:
        raise StepError(err + "（逾時）")
    if r.returncode != 0:
        out = (r.stdout or "") + (r.stderr or "")
        if secret:  # 先遮再截，避免 Key 剛好被截在邊界而漏出一半
            out = out.replace(secret, "***").replace(urllib.parse.quote(secret), "***")
        out = out[-1600:].replace("\n", " ")
        log("錯誤細節：" + out)
        raise StepError(err)
    return r.stdout


# ---------------------------------------------------------------- 機器與模型

def machine_info():
    q = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                       text=True, capture_output=True)
    gpu, vram = "", 0.0
    if q.returncode == 0 and q.stdout.strip():
        parts = q.stdout.strip().splitlines()[0].split(",")
        gpu = parts[0].strip()
        try:
            vram = float(parts[1]) / 1024
        except (IndexError, ValueError):
            pass
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3
    disk = shutil.disk_usage("/content").free / 1024**3
    return {"gpu": gpu, "vram_gb": round(vram, 1), "ram_gb": round(ram, 1), "disk_free_gb": round(disk, 1)}


def h3_ok(info):
    # 實測：L4（23 GB 顯示卡、52 GB 系統記憶體）可以；T4（15 GB、12 GB）載入文字編碼器時被系統終止。
    return info["vram_gb"] >= 20 and info["ram_gb"] >= 40 and info["disk_free_gb"] >= 60


def model_table(custom):
    """內建模型加上使用者自訂模型（只支援 Z-Image Turbo 架構的主模型檔）。"""
    table = dict(BUILTIN)
    for c in custom or []:
        key = c["key"]
        table[key] = {"label": c.get("label") or key, "family": "zit", "gb": 20.6, "civitai": is_civitai(c["url"]),
                      "files": [("diffusion_models", f"{key}.safetensors", c["url"])]}
    return table


def downloaded(folder, fname):
    p = f"{COMFY}/models/{folder}/{fname}"
    return os.path.isfile(p) and not os.path.isfile(p + ".aria2")


def model_ready(spec):
    files = spec["files"] + (ZIT_SHARED if spec["family"] == "zit" else [])
    return all(downloaded(f, n) for f, n, _ in files)


def pick_model(choice, info, has_key, table):
    """choice：auto 或模型代號。回傳 (模型代號, 說明)。照天菜的順序：L4 用 MiniMax-H3，否則有 Civitai Key 用 Moody V7 Global，否則官方 Z-Image Turbo。"""
    def civitai_ok(key):
        return has_key or model_ready(table[key])
    if choice == "h3":
        if not h3_ok(info):
            raise StepError(f"MiniMax-H3 需要 L4（顯示卡記憶體 20 GB、系統記憶體 40 GB 以上），這台是 {info['gpu'] or '沒有 GPU'}。"
                            "請把模型改成「自動」或其他模型，或把 GPU 設定改成「只用 L4」。")
        return "h3", "手動指定 MiniMax-H3"
    if choice in table and choice != "auto":
        if table[choice].get("civitai") and not civitai_ok(choice):
            raise StepError(f"{table[choice]['label']} 要從 Civitai 下載，請先在設定填入 Civitai Key，或把模型改成「自動」。")
        return choice, f"手動指定 {table[choice]['label']}"
    if h3_ok(info):
        return "h3", f"這台是 {info['gpu']}，自動使用 MiniMax-H3"
    if civitai_ok("moody_g"):
        return "moody_g", "有 Civitai Key，自動使用 Moody V7 Global"
    return "zit", "沒有 Civitai Key，自動使用官方 Z-Image Turbo"


def fallback_model(has_key, table):
    return "moody_g" if (has_key or model_ready(table["moody_g"])) else "zit"


def install_comfy():
    if not os.path.isfile(f"{COMFY}/main.py"):
        sh(["git", "-c", "advice.detachedHead=false", "clone", "-q", "--depth", "1", "--branch", COMFY_VERSION,
            "https://github.com/Comfy-Org/ComfyUI.git", COMFY], "下載 ComfyUI 失敗，請再按一次產圖重試。", timeout=300)
    if not os.path.isfile(f"{TC}/.deps_ok"):
        sh([sys.executable, "-m", "pip", "install", "-q", "uv"], "安裝 uv 失敗，請再按一次產圖重試。", timeout=300)
        req = open(f"{COMFY}/requirements.txt").read().splitlines()
        skip = ("torch", "torchvision", "torchaudio")
        req = [l for l in req if l.split("=")[0].split("<")[0].split(">")[0].strip() not in skip]
        open("/tmp/tc_req.txt", "w").write("\n".join(req))
        sh(["uv", "pip", "install", "--system", "--no-cache", "-r", "/tmp/tc_req.txt"], "安裝 ComfyUI 套件失敗，請再按一次產圖重試。",
           timeout=900)
        open(f"{TC}/.deps_ok", "w").close()
    if shutil.which("aria2c") is None:
        sh("apt-get -y install -qq aria2", "安裝下載工具 aria2 失敗，請再按一次產圖重試。", timeout=300)


def is_civitai(url):
    """只有主機名稱真的是 civitai.com 才算（civitai.com.evil.net 這類不算），避免把 Key 送到別的網站。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("civitai.com", "www.civitai.com")


def civitai_url(url, key):
    if not is_civitai(url) or not key:
        return url
    return url + ("&" if "?" in url else "?") + "token=" + urllib.parse.quote(key)


def download_model(spec, key):
    files = spec["files"] + (ZIT_SHARED if spec["family"] == "zit" else [])
    for folder, fname, url in files:
        d = f"{COMFY}/models/{folder}"
        os.makedirs(d, exist_ok=True)
        if downloaded(folder, fname):
            log(f"已存在：{fname}")
            continue
        t = time.time()
        log(f"下載中：{fname}")
        hint = ("Civitai Key 錯誤、失效，或這個模型需要先在 Civitai 網站登入同意下載。" if is_civitai(url)
                else "網路暫時不穩，再按一次產圖會從中斷處續傳。")
        sh(["aria2c", "-q", "-c", "-x", "16", "-s", "16", "-k", "1M", "--console-log-level=error", "-d", d, "-o", fname,
            civitai_url(url, key)], f"{fname} 下載失敗：{hint}", secret=key, timeout=3600)
        size = os.path.getsize(f"{d}/{fname}")
        if size < 1_000_000:
            os.remove(f"{d}/{fname}")
            raise StepError(f"{fname} 下載到的不是模型檔：{hint}")
        log(f"完成：{fname} {size / 1e9:.1f} GB，{time.time() - t:.0f} 秒")


def port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def comfy_alive():
    try:
        with urllib.request.urlopen(COMFY_URL + "/system_stats", timeout=5) as r:
            json.loads(r.read())
        return True
    except Exception:
        return False


def start_comfy():
    if comfy_alive():
        log("ComfyUI 已在執行")
        return
    subprocess.run(["pkill", "-9", "-f", "[C]omfyUI/main.py"])
    for _ in range(30):
        if not port_open(COMFY_PORT):
            break
        time.sleep(1)
    os.makedirs(COMFY_TMP, exist_ok=True)
    logf = open(COMFY_LOG, "w")
    proc = subprocess.Popen([sys.executable, f"{COMFY}/main.py", "--listen", "127.0.0.1", "--port", str(COMFY_PORT),
                             "--dont-print-server", "--output-directory", COMFY_TMP],
                            cwd=COMFY, stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
    t = time.time()
    while not comfy_alive():
        if proc.poll() is not None:
            log("ComfyUI 錯誤：" + open(COMFY_LOG).read()[-1500:].replace("\n", " "))
            raise StepError("ComfyUI 啟動失敗。請按「關閉 Colab」後再產圖一次。")
        if time.time() - t > 600:
            raise StepError("ComfyUI 超過 10 分鐘沒有啟動，請按「關閉 Colab」後再產圖一次。")
        time.sleep(2)


def drive_ok():
    return os.path.isdir(DRIVE_ROOT)


def read_key():
    try:
        return str(json.load(open(SECRET, encoding="utf-8")).get("civitai_key", "")).strip()
    except Exception:
        return ""


def setup(cfg):
    """開機後的建置：安裝、下載模型、啟動 ComfyUI。cfg：{"model": "auto"|代號, "custom": [...]}。可重複執行，已完成的步驟會跳過。"""
    t0 = time.time()
    try:
        os.makedirs(TC, exist_ok=True)
        key = read_key()
        table = model_table(cfg.get("custom"))
        info = machine_info()
        log(f"GPU：{info['gpu'] or '無'}，顯示卡記憶體 {info['vram_gb']} GB，系統記憶體 {info['ram_gb']} GB")
        model, why = pick_model(cfg.get("model", "auto"), info, bool(key), table)
        log(f"模型：{table[model]['label']}（{why}）")
        timings = {}
        # 預估下載時間：本機傳來的（可能是上次實測值）優先，其次是內建表
        dl = (cfg.get("dl_hints") or {}).get(model) or table[model].get("dl_secs")
        if dl:
            dl_text = f"約 {max(1, round(dl / 60))} 分鐘" if dl >= 90 else "約 1 分鐘"
        else:
            dl_text = "Civitai 來源較慢，約 5 到 15 分鐘" if table[model].get("civitai") else "約 2 到 5 分鐘"
        steps = [("install", "安裝 ComfyUI（第一次約 1 分鐘）", install_comfy),
                 ("download", f"下載模型（約 {table[model]['gb']} GB，第一次{dl_text}）", lambda: download_model(table[model], key)),
                 ("start", "啟動 ComfyUI（約 30 秒）", start_comfy)]
        for k, title, fn in steps:
            say("STAGE", f"{k}|{title}")
            t = time.time()
            with Beat():
                fn()
            timings[k] = round(time.time() - t)
        say("RESULT_JSON", json.dumps({"model": model, "label": table[model]["label"], "family": table[model]["family"],
                                       "why": why, "info": info, "timings": timings, "drive": drive_ok(),
                                       "fallback": fallback_model(bool(key), table), "secs": round(time.time() - t0)},
                                      ensure_ascii=False))
    except StepError as e:
        say("STEP_FAILED", str(e))
    except Exception as e:
        log(traceback.format_exc()[-1500:].replace("\n", " | "))
        say("STEP_FAILED", f"建置時發生未預期的錯誤：{type(e).__name__}。請按「關閉 Colab」後再產圖一次。")


SETUP_OUT = "/content/tc/setup.out"   # 背景建置的輸出（同一套 STAGE／LOG／RESULT_JSON 協定）
SETUP_PID = "/content/tc/setup.pid"
SETUP_CFG = "/content/tc/setup_cfg.json"


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except (OSError, TypeError):
        return False
    try:  # 已結束但還沒被回收的程序不算活著
        return open(f"/proc/{pid}/stat").read().split()[2] != "Z"
    except OSError:
        return False


def _bg_pid():
    try:
        return int(open(SETUP_PID).read().strip())
    except (OSError, ValueError):
        return None


def setup_start(cfg):
    """在背景程序開始建置，幾秒內就結束這次 exec。

    雲端硬碟掛載（colab drivemount）和 exec 共用同一個 kernel、一次只能跑一段；
    建置放到背景程序，kernel 就空出來，可以一邊等使用者授權雲端硬碟、一邊下載模型（2026-12-06 B3）。"""
    try:
        os.makedirs(TC, exist_ok=True)
        pid = _bg_pid()
        running = bool(pid and _pid_alive(pid))
        if running:
            try:
                same = json.load(open(SETUP_CFG, encoding="utf-8")) == cfg
            except (OSError, ValueError):
                same = False
            if not same:  # 建置中途換了模型：停掉舊的再重來（aria2 會從已下載的部分續傳）
                log("模型設定改了，重新開始背景建置")
                try:
                    os.killpg(pid, 9)
                except OSError:
                    pass
                for _ in range(20):
                    if not _pid_alive(pid):
                        break
                    time.sleep(0.5)
                running = False
        if running:
            log("背景建置已在進行")
        else:
            json.dump(cfg, open(SETUP_CFG, "w", encoding="utf-8"), ensure_ascii=False)
            out = open(SETUP_OUT, "w", encoding="utf-8")
            proc = subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), "setup-bg", SETUP_CFG],
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            open(SETUP_PID, "w").write(str(proc.pid))
            log("已在背景開始建置")
        say("RESULT_JSON", json.dumps({"started": True}))
    except Exception as e:
        say("STEP_FAILED", f"無法開始背景建置：{type(e).__name__}。請按「關閉 Colab」後再產圖一次。")


def setup_wait(cfg=None):
    """跟著背景建置的輸出逐行轉印，直到出現 RESULT_JSON 或 STEP_FAILED。輸出格式與 setup() 相同。"""
    pos, last, t0 = 0, time.time(), time.time()

    def read_new(final=False):
        """讀出新寫入的完整行；final 時連最後沒有換行的那行也算。回傳 True 表示已看到結果。"""
        nonlocal pos, last
        try:
            with open(SETUP_OUT, "rb") as f:
                f.seek(pos)
                data = f.read()
        except OSError:
            return False, False
        if not final:
            data = data[:data.rfind(b"\n") + 1]  # 最後一行還沒寫完，下次再讀
        pos += len(data)
        for raw in data.decode("utf-8", "replace").splitlines():
            if not raw.strip():
                continue
            print(raw, flush=True)
            last = time.time()
            if raw.startswith("RESULT_JSON=") or raw.startswith("STEP_FAILED="):
                return bool(data), True
        return bool(data), False

    while True:
        got, done = read_new()
        if done:
            return
        pid = _bg_pid()
        if not (pid and _pid_alive(pid)) and not got:
            time.sleep(1)  # 背景程序已結束：再讀一次，避免漏掉最後幾行
            if read_new(final=True)[1]:
                return
            say("STEP_FAILED", "背景建置意外結束。請按「關閉 Colab」後再產圖一次。")
            return
        if time.time() - last > 15:
            say("HEARTBEAT", round(time.time() - t0))
            last = time.time()
        time.sleep(1)


# ---------------------------------------------------------------- 產圖

def zit_workflow(unet, prompt, w, h, count, seed, prefix):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b-018.safetensors", "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ZIT_NEGATIVE}},
        "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": count}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["4", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0],
                                                   "seed": seed, "steps": 8, "cfg": 1, "sampler_name": "res_multistep",
                                                   "scheduler": "simple", "denoise": 1}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": prefix}},
    }


def h3_workflow(prompt, w, h, seed, prefix):
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": BUILTIN["h3"]["files"][0][1], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": BUILTIN["h3"]["files"][1][1], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": BUILTIN["h3"]["files"][2][1]}},
        "5": {"class_type": "MiniMaxH3ImageConditioning", "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt, "width": w, "height": h}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["5", 1],
                                                   "seed": seed, "steps": 6, "cfg": 1, "sampler_name": "euler",
                                                   "scheduler": "simple", "denoise": 1}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}},
    }


def comfy(path, data=None, timeout=60, raw=False):
    req = urllib.request.Request(COMFY_URL + path, data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return body if raw else json.loads(body)


def queue(wf):
    try:
        return comfy("/prompt", {"prompt": wf})["prompt_id"]
    except urllib.error.HTTPError as e:
        raise StepError("ComfyUI 拒絕這個工作：" + e.read().decode("utf-8", "replace")[:300])


def stop_requested(token):
    try:
        with open(STOP, encoding="utf-8") as f:
            return f.read().strip() == token
    except OSError:
        return False


def interrupt_comfy():
    for path, data in (("/queue", {"clear": True}), ("/interrupt", {})):
        try:
            comfy(path, data, timeout=15, raw=True)
        except Exception:
            pass


def wait(pid, limit=1200, token=None):
    t0, fails = time.time(), 0
    while True:
        if token and stop_requested(token):
            interrupt_comfy()
            raise Interrupted()
        try:
            hist = comfy(f"/history/{pid}", timeout=30)
            fails = 0
        except Exception:
            fails += 1
            if fails >= 10:
                raise StepError("ComfyUI 沒有回應（記憶體不足時會被系統終止）。")
            hist = {}
        if pid in hist:
            break
        if time.time() - t0 > limit:
            raise StepError(f"超過 {limit // 60} 分鐘沒有完成，已放棄這一組。")
        time.sleep(1.5)
    st = hist[pid].get("status", {})
    if st.get("status_str") == "error":
        msg = ""
        for m in st.get("messages", []):
            if m and m[0] == "execution_error":
                msg = str(m[1].get("exception_message", ""))[:300]
        if "out of memory" in msg.lower() or "allocation" in msg.lower():
            raise StepError("顯示卡記憶體不足。請改用較小的比例，或每組張數改少。")
        raise StepError("產圖失敗：" + (msg or "ComfyUI 回報錯誤"))
    return [im for o in hist[pid].get("outputs", {}).values() for im in o.get("images", [])]


def fetch(im):
    q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
    return comfy("/view?" + q, timeout=120, raw=True)


def save(data, job, idx, w, h, seed, used):
    """存到 VM 暫存（給本機下載）與雲端硬碟（有掛載時）。回傳檔案紀錄。"""
    day = job.get("day") or time.strftime("%Y-%m-%d")
    name = f"{job['stamp']}_g{job['seq']:03d}_{idx}.png"
    os.makedirs(f"{OUT}/{day}", exist_ok=True)
    remote = f"{OUT}/{day}/{name}"
    with open(remote, "wb") as f:
        f.write(data)
    drive_path = ""
    if drive_ok():
        try:
            d = f"{DRIVE_ROOT}/{DRIVE_DIR}/{day}"
            os.makedirs(d, exist_ok=True)
            shutil.copyfile(remote, f"{d}/{name}")
            drive_path = f"{DRIVE_DIR}/{day}/{name}"
        except OSError as e:
            log(f"存到雲端硬碟失敗（{type(e).__name__}），這張只存在電腦")
    return {"remote": remote, "name": name, "day": day, "seed": seed, "width": w, "height": h, "used_prompt": used,
            "drive": drive_path, "bytes": len(data)}


def generate(job):
    """產一組圖。job：{"model","family","prompt","used_prompt","aspect","count","stamp","seq","day","custom","remove"}。"""
    t0 = time.time()
    try:
        for p in job.get("remove") or []:  # 上一組本機已下載完的暫存檔
            if p.startswith(OUT + "/") and os.path.isfile(p):
                os.remove(p)
        if not comfy_alive():
            log("ComfyUI 沒有在執行，重新啟動")
            with Beat():
                start_comfy()
        fam = job["family"]
        w, h = ASPECTS[job["aspect"]][fam]
        table = model_table(job.get("custom"))
        spec = table[job["model"]]
        if not model_ready(spec):
            raise StepError("模型檔不完整，請按「關閉 Colab」後再產圖一次，會重新下載。")
        prefix = f"tc_{job['stamp']}_{job['seq']}"
        token = f"{job['stamp']}_{job['seq']}"
        if os.path.exists(STOP) and not stop_requested(token):
            os.remove(STOP)  # 之前某一組留下的中斷旗標
        used = job.get("used_prompt") or job["prompt"]
        files = []
        interrupted = False
        try:
            with Beat():
                if fam == "h3":
                    for i in range(job["count"]):
                        if stop_requested(token):
                            raise Interrupted()
                        seed = random.randint(1, 2**48)
                        try:
                            ims = wait(queue(h3_workflow(used, w, h, seed, f"{prefix}_{i}")), token=token)
                        except StepError as e:
                            if not comfy_alive() or "記憶體" in str(e):
                                say("H3_FAILED", str(e))
                                return
                            raise
                        if not ims:
                            raise StepError("ComfyUI 沒有產出圖片")
                        files.append(save(fetch(ims[0]), job, i + 1, w, h, seed, used))
                        say("PROGRESS", f"{i + 1}/{job['count']}")
                else:
                    done = 0
                    while done < job["count"]:
                        if stop_requested(token):
                            raise Interrupted()
                        n = min(ZIT_CHUNK, job["count"] - done)
                        seed = random.randint(1, 2**48)
                        ims = wait(queue(zit_workflow(spec["files"][0][1], used, w, h, n, seed, f"{prefix}_{done}")), token=token)
                        if not ims:
                            raise StepError("ComfyUI 沒有產出圖片")
                        for im in ims:
                            done += 1
                            files.append(save(fetch(im), job, done, w, h, seed, used))
                        say("PROGRESS", f"{done}/{job['count']}")
        except Interrupted:
            interrupted = True
            log(f"已中斷，這組完成 {len(files)} 張")
        if os.path.exists(STOP):
            os.remove(STOP)
        say("RESULT_JSON", json.dumps({"files": files, "secs": round(time.time() - t0), "drive": drive_ok(),
                                       "interrupted": interrupted}, ensure_ascii=False))
    except StepError as e:
        say("STEP_FAILED", str(e))
    except Exception as e:
        log(traceback.format_exc()[-1500:].replace("\n", " | "))
        say("STEP_FAILED", f"產圖時發生未預期的錯誤：{type(e).__name__}")


def cleanup(paths):
    """本機下載完後刪掉 VM 暫存檔，避免磁碟被塞滿。"""
    n = 0
    for p in paths:
        if p.startswith(OUT + "/") and os.path.isfile(p):
            os.remove(p)
            n += 1
    say("RESULT_JSON", json.dumps({"removed": n}))


def forget_key():
    if os.path.isfile(SECRET):
        os.remove(SECRET)
    say("RESULT_JSON", "{}")


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "setup-bg":
    # setup_start() 開的背景程序：照原本的 setup() 跑，輸出寫進 SETUP_OUT
    setup(json.load(open(sys.argv[2], encoding="utf-8")))
