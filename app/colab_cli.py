# -*- coding: utf-8 -*-
"""Google 官方 Colab CLI（google-colab-cli）的包裝，以及給本機測試用的模擬器。

所有子程序一律不開視窗（CREATE_NO_WINDOW）；授權網頁不讓 CLI 自己開瀏覽器，改由本機網頁顯示連結給使用者點。
"""
import base64, json, os, random, re, shutil, struct, subprocess, sys, tempfile, threading, time, zlib

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOISE = ("new version of Colab CLI", "colab update", "enable_update_check")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class CliError(RuntimeError):
    pass


class CliCanceled(CliError):
    """使用者放棄了這個指令（例如開機排隊中按「關閉 Colab」）。"""


def find_colab():
    here = os.path.dirname(sys.executable)
    for name in ("colab.exe", "colab"):
        p = os.path.join(here, name)
        if os.path.isfile(p):
            return p
    return shutil.which("colab") or ""


def _env():
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", NO_COLOR="1", TERM="dumb")
    # 不讓 CLI 自己開瀏覽器：webbrowser 模組會先試 BROWSER 指定的程式，這裡給一個什麼都不做、也不開視窗的指令。
    # （給不存在的指令會失敗，webbrowser 會接著改用系統預設瀏覽器，所以不能只寫 none。）
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    quiet = pyw if os.path.isfile(pyw) else sys.executable
    env["BROWSER"] = f'"{quiet}" -c pass %s'
    return env


def call_code(fn, arg):
    """產生給 exec 的程式碼：參數用 base64 包起來，提示詞裡有引號或換行也不會壞。"""
    b = base64.b64encode(json.dumps(arg, ensure_ascii=False).encode("utf-8")).decode()
    return (f'import sys, json, base64\nsys.path.insert(0, "/content")\nimport worker\n'
            f'worker.{fn}(json.loads(base64.b64decode("{b}").decode("utf-8")))\n')


def parse_call(code):
    m = re.search(r'worker\.(\w+)\(json\.loads\(base64\.b64decode\("([A-Za-z0-9+/=]*)"\)', code)
    return m.group(1), json.loads(base64.b64decode(m.group(2)).decode("utf-8"))


def clean(line):
    return ANSI.sub("", line).rstrip("\r\n")


class ExecResult:
    def __init__(self):
        self.result = None
        self.failed = None
        self.h3_failed = None
        self.lines = []


def parse_line(line, res, on_event):
    """解析 worker 的輸出協定，回傳是否為協定行。"""
    if "=" not in line:
        return False
    key, _, val = line.partition("=")
    key = key.strip()
    if key == "RESULT_JSON":
        try:
            res.result = json.loads(val)
        except ValueError:
            res.failed = "Colab 回傳的結果無法解讀"
    elif key == "STEP_FAILED":
        res.failed = val
    elif key == "H3_FAILED":
        res.h3_failed = val
    elif key in ("STAGE", "LOG", "HEARTBEAT", "PROGRESS"):
        pass
    else:
        return False
    on_event(key, val)
    return True


class RealColab:
    """呼叫真正的 colab 指令。"""

    mock = False

    def __init__(self, exe=None):
        self.exe = exe or find_colab()

    def available(self):
        return bool(self.exe) and os.path.isfile(self.exe)

    def _run(self, args, timeout=120, stdin_text=None):
        try:
            r = subprocess.run([self.exe] + args, input=stdin_text, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, env=_env(), creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise CliError(f"colab {args[0]} 超過 {timeout} 秒沒有回應")
        out = "\n".join(clean(l) for l in (r.stdout + "\n" + r.stderr).splitlines() if l.strip() and not any(n in l for n in NOISE))
        return r.returncode, out

    def usage(self):
        code, out = self._run(["usage"], timeout=60)
        info = {"raw": out[-500:]}
        m = re.search(r"balance:\s*([\d.]+)", out)
        if m:
            info["balance"] = float(m.group(1))
        m = re.search(r"rate:\s*([\d.]+)", out)
        if m:
            info["rate"] = float(m.group(1))
        m = re.search(r"Active assignments:\s*(\d+)", out)
        if m:
            info["active"] = int(m.group(1))
        if "balance" not in info:
            raise CliError("讀不到 Colab 用量：" + out[-200:])
        return info

    def sessions(self):
        code, out = self._run(["sessions"], timeout=60)
        names = re.findall(r"^\[([^\]]+)\]", out, re.M)
        return [n for n in names if n != "colab"]

    def new(self, name, gpu, cancel=None):
        """申請機器。cancel 是一個函式，回傳 True 就殺掉申請中的 CLI 並丟 CliCanceled（2026-12-07：排 L4 可能等好幾分鐘）。
        CLI 被殺掉時 Colab 端可能已經配好機器，呼叫端要自己查並關掉。"""
        p = subprocess.Popen([self.exe, "new", "-s", name, "--gpu", gpu], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=_env(),
                             creationflags=NO_WINDOW)
        chunks = []
        reader = threading.Thread(target=lambda: chunks.append(p.stdout.read()), daemon=True)
        reader.start()
        t0 = time.time()
        while p.poll() is None:
            if cancel and cancel():
                p.kill()
                p.wait(10)
                raise CliCanceled(f"已放棄申請 {gpu} 機器")
            if time.time() - t0 > 360:
                p.kill()
                p.wait(10)
                raise CliError("colab new 超過 360 秒沒有回應")
            time.sleep(0.5)
        reader.join(10)
        out = "\n".join(clean(l) for l in "".join(chunks).splitlines() if l.strip() and not any(n in l for n in NOISE))
        code = p.returncode
        if code != 0 or "READY" not in out:
            raise CliError(out[-400:] or f"開 {gpu} 機器失敗")

    def stop(self, name):
        code, out = self._run(["stop", "-s", name], timeout=120)
        return code == 0

    def upload(self, name, local, remote):
        code, out = self._run(["upload", "-s", name, local, remote], timeout=300)
        if code != 0 or "Uploaded" not in out:
            raise CliError("上傳失敗：" + out[-300:])

    def download(self, name, remote, local):
        code, out = self._run(["download", "-s", name, remote, local], timeout=300)
        if code != 0 or not os.path.isfile(local):
            raise CliError("下載失敗：" + out[-300:])

    def exec_stream(self, name, code_text, on_event, silence_limit=240, cancel=None):
        """執行一段 Python，逐行回報。超過 silence_limit 秒沒有任何輸出視為斷線。"""
        res = ExecResult()
        proc = subprocess.Popen([self.exe, "exec", "-s", name, "--timeout", "0"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=_env(),
                                creationflags=NO_WINDOW)
        proc.stdin.write(code_text)
        proc.stdin.close()
        last = [time.time()]

        def watchdog():
            while proc.poll() is None:
                if time.time() - last[0] > silence_limit or (cancel is not None and cancel.is_set()):
                    proc.kill()
                    return
                time.sleep(2)
        threading.Thread(target=watchdog, daemon=True).start()
        for raw in proc.stdout:
            last[0] = time.time()
            line = clean(raw)
            if not line.strip() or any(n in line for n in NOISE):
                continue
            res.lines.append(line)
            del res.lines[:-60]
            parse_line(line, res, on_event)
        proc.wait()
        if res.result is None and res.failed is None and res.h3_failed is None:
            tail = " ".join(res.lines[-4:])[-300:]
            res.failed = "和 Colab 的連線中斷或逾時" + (f"（{tail}）" if tail else "")
        return res

    def drivemount(self, name, on_url, enter, timeout=300):
        """掛載雲端硬碟。需要使用者同意時呼叫 on_url(網址)，等 enter 事件後送出 Enter。回傳 (成功, 訊息)。"""
        proc = subprocess.Popen([self.exe, "drivemount", "-s", name], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=_env(),
                                creationflags=NO_WINDOW)
        out, url, t0 = [], [None], time.time()

        def feeder():
            # 等使用者在網頁按「我已同意」；逾時就送 Enter 讓 CLI 結束（掛載會失敗，圖仍存電腦）
            while proc.poll() is None:
                if enter.wait(1) or time.time() - t0 > timeout:
                    try:
                        proc.stdin.write("\n")
                        proc.stdin.flush()
                    except OSError:
                        pass
                    return
        threading.Thread(target=feeder, daemon=True).start()

        def killer():
            # 送了 Enter 之後 CLI 仍卡住（網路請求沒回應等）就強制結束，不讓整個流程卡死
            while proc.poll() is None:
                if time.time() - t0 > timeout + 90:
                    proc.kill()
                    return
                time.sleep(2)
        threading.Thread(target=killer, daemon=True).start()
        for raw in proc.stdout:
            line = clean(raw)
            out.append(line)
            m = re.search(r"https://accounts\.google\.com/\S+", line)
            if m and not url[0]:
                url[0] = m.group(0)
                on_url(url[0])
        proc.wait()
        text = "\n".join(out)
        if "Mounted at" in text:
            return True, "已掛載"
        return False, (text.strip().splitlines() or ["掛載失敗"])[-1][:200]


# ---------------------------------------------------------------- 模擬器（不花 Colab 單元，測網頁與流程用）

def fake_png(w, h, seed):
    rnd = random.Random(seed)
    c1 = [rnd.randint(40, 220) for _ in range(3)]
    c2 = [rnd.randint(40, 220) for _ in range(3)]
    raw = bytearray()
    for y in range(h):
        k = y / max(1, h - 1)
        raw.append(0)
        raw.extend(bytes(int(c1[i] * (1 - k) + c2[i] * k) for i in range(3)) * w)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))


class FakeColab:
    """模擬 Colab CLI 的行為與時間（縮短 speed 倍）。環境變數 TC_FAKE_FAIL 可模擬：l4（搶不到 L4）、h3（H3 跑不動）、drive（不同意）。"""

    mock = True

    def __init__(self, speed=20.0):
        self.speed = speed
        self.root = tempfile.mkdtemp(prefix="tc_fake_vm_")
        self.alive = {}
        self.balance = 100.0
        self.fail = set(filter(None, os.environ.get("TC_FAKE_FAIL", "").split(",")))
        self.mounted = False  # 模擬：有按「我已允許」才算接上雲端硬碟
        self.stop_token = None  # 模擬：上傳到 /content/tc_stop 的中斷代號
        self.lock = threading.Lock()

    def available(self):
        return True

    def _sleep(self, secs):
        time.sleep(secs / self.speed)

    def usage(self):
        with self.lock:
            rate = sum(4.8 if g == "L4" else 1.8 for g in self.alive.values())
            return {"balance": round(self.balance, 2), "rate": rate, "active": len(self.alive)}

    def sessions(self):
        return list(self.alive)

    def new(self, name, gpu, cancel=None):
        # l4slow：模擬 L4 排隊很久（模擬時間 600 秒），用來測開機中按「關閉 Colab」
        wait = 600 if (gpu == "L4" and "l4slow" in self.fail) else 40
        t_end = time.time() + wait / self.speed
        while time.time() < t_end:
            if cancel and cancel():
                raise CliCanceled(f"已放棄申請 {gpu} 機器")
            time.sleep(0.05)
        if gpu == "L4" and "l4" in self.fail:
            raise CliError("No L4 available")
        with self.lock:
            self.alive[name] = gpu
            self.mounted = False
            self._granted = False
            self.balance -= 0.05

    def stop(self, name):
        with self.lock:
            self.alive.pop(name, None)
        return True

    def upload(self, name, local, remote):
        self._sleep(2)
        if remote == "/content/tc_stop":
            with open(local, encoding="utf-8") as fh:
                self.stop_token = fh.read().strip()

    def download(self, name, remote, local):
        self._sleep(2)
        shutil.copyfile(os.path.join(self.root, remote.lstrip("/").replace("/", "_")), local)

    def exec_stream(self, name, code_text, on_event, silence_limit=240, cancel=None):
        res = ExecResult()
        if name not in self.alive:
            res.failed = "和 Colab 的連線中斷或逾時（機器已關閉）"
            return res
        fn, arg = parse_call(code_text)

        def emit(k, v):
            parse_line(f"{k}={v}", res, on_event)
        gpu = self.alive[name]
        if fn == "setup_start":
            # 模擬背景建置：記下開始時間，setup_wait 只等剩下的時間
            with self.lock:
                self.bg = getattr(self, "bg", {})
                old = self.bg.get(name)
                if not old or old[1] != arg:
                    self.bg[name] = (time.time(), arg)
            self._sleep(3)
            emit("RESULT_JSON", json.dumps({"started": True}))
            return res
        if fn == "setup_wait":
            with self.lock:
                started, sarg = getattr(self, "bg", {}).pop(name, (time.time(), arg))
            elapsed = (time.time() - started) * self.speed  # 換算成模擬的秒數
            model = sarg.get("model", "auto")
            if model == "auto":
                model = "h3" if gpu == "L4" else ("moody_g" if sarg.get("has_key") else "zit")
            emit("LOG", f"GPU：{'NVIDIA L4' if gpu == 'L4' else 'Tesla T4'}（模擬）")
            for k, title, secs in (("install", "安裝 ComfyUI（第一次約 1 分鐘）", 60),
                                   ("download", "下載模型（第一次約 2 到 5 分鐘）", 170), ("start", "啟動 ComfyUI（約 30 秒）", 30)):
                emit("STAGE", f"{k}|{title}")
                left = max(0.0, secs - elapsed)
                elapsed = max(0.0, elapsed - secs)
                self._sleep(left)
            emit("RESULT_JSON", json.dumps({"model": model, "label": model, "family": "h3" if model == "h3" else "zit",
                                            "why": "模擬", "info": {"gpu": gpu}, "timings": {}, "drive": self.mounted,
                                            "fallback": "moody_g" if sarg.get("has_key") else "zit"}))
            return res
        if fn == "setup":
            model = arg.get("model", "auto")
            if model == "auto":
                model = "h3" if gpu == "L4" else ("moody_g" if arg.get("has_key") else "zit")
            emit("LOG", f"GPU：{'NVIDIA L4' if gpu == 'L4' else 'Tesla T4'}（模擬）")
            for k, title, secs in (("install", "安裝 ComfyUI（第一次約 1 分鐘）", 60),
                                   ("download", "下載模型（第一次約 2 到 5 分鐘）", 170), ("start", "啟動 ComfyUI（約 30 秒）", 30)):
                emit("STAGE", f"{k}|{title}")
                self._sleep(secs)
            emit("RESULT_JSON", json.dumps({"model": model, "label": model, "family": "h3" if model == "h3" else "zit",
                                            "why": "模擬", "info": {"gpu": gpu}, "timings": {}, "drive": self.mounted,
                                            "fallback": "moody_g" if arg.get("has_key") else "zit"}))
        elif fn == "generate":
            if arg["family"] == "h3" and "h3" in self.fail:
                self._sleep(30)
                emit("H3_FAILED", "顯示卡記憶體不足（模擬）")
                return res
            files = []
            per = 16 if arg["family"] == "h3" else (12 if gpu == "L4" else 35)
            w, h = (256, 384) if arg["aspect"] in ("2:3", "9:16", "3:4") else ((384, 256) if arg["aspect"] in ("3:2", "16:9", "4:3") else (320, 320))
            token, interrupted = f"{arg['stamp']}_{arg['seq']}", False
            for i in range(arg["count"]):
                if self.stop_token == token:
                    interrupted = True
                    break
                self._sleep(per)
                seed = random.randint(1, 2**31)
                remote = f"/content/tc/out/{arg['day']}/{arg['stamp']}_g{arg['seq']:03d}_{i + 1}.png"
                with open(os.path.join(self.root, remote.lstrip("/").replace("/", "_")), "wb") as f:
                    f.write(fake_png(w, h, seed))
                files.append({"remote": remote, "name": os.path.basename(remote), "day": arg["day"], "seed": seed, "width": w,
                              "height": h, "used_prompt": arg.get("used_prompt") or arg["prompt"],
                              "drive": f"AI產圖/{arg['day']}/{os.path.basename(remote)}" if self.mounted else "", "bytes": 0})
                emit("PROGRESS", f"{i + 1}/{arg['count']}")
            with self.lock:
                self.balance -= 0.01 * arg["count"]
            self.stop_token = None
            emit("RESULT_JSON", json.dumps({"files": files, "secs": per * arg["count"], "drive": self.mounted, "interrupted": interrupted}))
        else:
            emit("RESULT_JSON", "{}")
        return res

    def drivemount(self, name, on_url, enter, timeout=300):
        if getattr(self, "_granted", False):  # 模擬：之前已同意，不用再按
            self._sleep(10)
            self.mounted = True
            return True, "已掛載"
        on_url("https://accounts.google.com/o/oauth2/v2/auth?fake=1")
        t0 = time.time()
        while not enter.wait(0.5):
            if time.time() - t0 > timeout:
                return False, "逾時（模擬）"
        if "drive" in self.fail:
            return False, "mount failed（模擬）"
        if getattr(enter, "skipped", False):
            return False, "未授權（模擬：按了略過）"
        if "drive_once" in self.fail and not getattr(self, "_granted", False):
            self._granted = True  # 模擬：同意了但授權還沒傳到機器，第一次掛載失敗
            return False, "ValueError: mount failed（模擬）"
        self.mounted = True
        return True, "已掛載"
