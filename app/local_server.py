# -*- coding: utf-8 -*-
"""寫真產圖機本機服務。

桌面捷徑用 pythonw 執行本檔：啟動本機網頁服務（只聽 127.0.0.1）並開啟瀏覽器。
  - 網頁關掉約 2 分鐘後自動結束；正在產圖時會先做完、存好圖、關掉 Colab 機器才結束。
  - 每次啟動先關掉上次殘留的 Colab 機器（名稱以 tc- 開頭）。
  - 一批做完閒置 N 分鐘（預設 5）自動關 Colab 機器。
  - 設定（含 Civitai Key）存在 %APPDATA%\\TianCaiColab\\config.json。

命令列參數：--mock（模擬模式，不花 Colab 單元）、--port、--no-browser、--data <資料夾>。
"""
import argparse, collections, hashlib, json, logging, logging.handlers, mimetypes, os, random, re, sys, tempfile, threading, time, \
    urllib.parse, urllib.request, uuid, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
# 網頁在程式啟動時讀一次：之後改了程式檔，網頁和後端仍是同一版，不會出現「按鈕有了、後端沒有」
with open(os.path.join(HERE, "index.html"), "rb") as _f:
    INDEX_HTML = _f.read()
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "vm"))
import colab_cli  # noqa: E402
import guard  # noqa: E402
import worker as vm  # noqa: E402  只借用模型表與比例表，worker 本身在 Colab 上執行

try:
    from PIL import Image
except Exception:  # 沒有 Pillow 時縮圖直接送原圖
    Image = None

VERSION = "1.0.0"
APP_ID = "tiancai-colab"
DEFAULT_PORT = 17860
MAX_GROUPS = 100
MAX_PROMPT_CHARS = 2000
MAX_COUNT = 20  # 每組張數上限（網頁可自訂）
DRIVE_AUTH_SECS = 600  # 等使用者按雲端硬碟「允許」的時間
GALLERY_FILE = "_相簿紀錄.jsonl"
GPU_MODES = {"L4_THEN_T4": ["L4", "T4"], "L4": ["L4"], "T4": ["T4"]}
# 以下為預估用的假設值（實際以 colab usage 回報的每小時用量為準）
RATE_GUESS = {"T4": 1.8, "L4": 4.8}           # 每小時 Colab 單元
BOOT_GUESS = {"T4": 30, "L4": 150}            # 開機秒數（2026-12-06 實測：T4 約 7 秒；L4 要等 30 到 200 秒）
INSTALL_GUESS = 90                            # 新機器裝 ComfyUI 約 60 秒＋啟動約 30 秒
START_GUESS = 30                              # 同一台機器換模型：只要重新啟動 ComfyUI
PER_IMAGE = {("T4", "zit"): 50, ("L4", "zit"): 15, ("L4", "h3"): 15}  # 實測：T4 第二張起約 50 秒，H3 第二張起 15 秒
H3_FIRST = 134                                # H3 第一張要先載入模型
ZIT_FIRST = 60                                # ZIT 換模型後第一張多花的時間
CUSTOM_DL = {"civitai": 600, "other": 180}    # 自訂模型沒有實測值時的下載預估（保守）

log = logging.getLogger("tc")


class BootError(colab_cli.CliError):
    """開機、上傳、掛載、建置階段的失敗：整批標失敗並關機，不逐組重試。"""


class BootCanceled(BootError):
    """開機中使用者按了「關閉 Colab」：放棄開機，這組標成已取消，不算錯誤。"""


def recycle(path):
    """把檔案移到 Windows 資源回收筒（可以還原），不跳任何視窗。"""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(path) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted or os.path.exists(path):
        raise OSError(f"移到資源回收筒失敗（代碼 {rc}）")


def now_text(ts=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts or time.time()))


# ---------------------------------------------------------------- 提示詞整理

FLAG_RE = re.compile(r"(^|\s)--([a-z][a-z0-9-]*)(?:\s+(?!--)([^\s,;]+))?", re.I)


def split_groups(text):
    """一大段文字 → 多組提示詞：空一行或單獨一行 --- 分隔；同一組的多行合成一行。"""
    groups, cur = [], []
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        s = line.strip()
        if not s or re.fullmatch(r"-{3,}", s):
            if cur:
                groups.append(" ".join(cur))
                cur = []
            continue
        cur.append(s)
    if cur:
        groups.append(" ".join(cur))
    return groups


def parse_flags(prompt):
    """拿掉 --ar 2:3 這類參數（模型會把它畫成字）；回傳 (乾淨提示詞, 指定比例或 None)。"""
    aspect = None
    for m in FLAG_RE.finditer(prompt):
        if m.group(2).lower() in ("ar", "aspect") and m.group(3) and m.group(3).replace(" ", "") in vm.ASPECTS:
            aspect = m.group(3).replace(" ", "")
    clean = re.sub(r"\s+", " ", FLAG_RE.sub(" ", prompt)).strip()
    return clean, aspect


def h3_prompt_of(prompt):
    """MiniMax-H3 會把否定句與參數畫成圖上的字：拿掉否定片段，並在前面加「整張圖不要有文字」。"""
    t = FLAG_RE.sub(" ", prompt)
    t = re.sub(r"[（(][^()（）]*\b(?:no|without|not)\b[^()（）]*[)）]", " ", t, flags=re.I)
    t = re.sub(r"[,，]\s*(?:no|without|not)\s[^,，.。;；)）]*", "", t, flags=re.I)
    t = re.sub(r"(^|[.。;；]\s*)(?:no|without|avoid)\s[^.。;；]*[.。;；]?", r"\1", t, flags=re.I)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,，.。;；])", r"\1", t)
    t = re.sub(r"([,，.。;；])(?:\s*[,，.。;；])+", r"\1", t).strip()
    t = re.sub(r"^[,，.。;；\s]+|[,，;；\s]+$", "", t)
    return "A single natural photograph with no text, letters or captions anywhere in the image. " + t


def has_cjk(text):
    return re.search(r"[぀-ヿ㐀-鿿가-힯]", text) is not None


# ---------------------------------------------------------------- 設定

def default_out_dir():
    return os.path.join(os.path.expanduser("~"), "Pictures", "寫真產圖")


DEFAULTS = {"civitai_key": "", "gpu_mode": "L4_THEN_T4", "model": "auto", "idle_minutes": 5, "save_drive": True,
            "out_dir": "", "custom_models": [], "count": 1, "aspect": "2:3", "low_balance": 10}


class Config:
    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, "config.json")
        self.lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if os.path.isfile(self.path):
            try:
                self.data.update(json.load(open(self.path, encoding="utf-8")))
            except ValueError:
                log.warning("設定檔損壞，改用預設值")
        if not self.data.get("out_dir"):
            self.data["out_dir"] = default_out_dir()

    def get(self, k):
        with self.lock:
            return self.data.get(k, DEFAULTS.get(k))

    def update(self, changes):
        with self.lock:
            self.data.update(changes)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)

    def public(self):
        with self.lock:
            d = dict(self.data)
        key = d.pop("civitai_key", "")
        d["has_key"] = bool(key)
        d["key_tail"] = key[-4:] if len(key) >= 8 else ""
        return d


def model_options(cfg):
    opts = [{"key": "auto", "label": "自動（L4 用 MiniMax-H3，有 Key 用 Moody V7 Global，否則官方版）", "needs_key": False}]
    for k in ("h3", "moody_g", "moody", "moody_xhs", "zit"):
        spec = vm.BUILTIN[k]
        opts.append({"key": k, "label": spec["label"] + ("（只限 L4）" if k == "h3" else ""), "needs_key": bool(spec.get("civitai")),
                     "custom": False})
    for c in cfg.get("custom_models") or []:
        opts.append({"key": c["key"], "label": c["label"] + "（自訂）", "needs_key": vm.is_civitai(c["url"]), "custom": True,
                     "url": c["url"]})
    return opts


# ---------------------------------------------------------------- 主狀態

class Studio:
    def __init__(self, args, colab):
        self.args = args
        self.colab = colab
        self.cfg = Config(args.data)
        self.lock = threading.RLock()
        self.cv = threading.Condition(self.lock)
        self.jobs = []
        self.images = []
        self.group_seq = 0
        self.logs = collections.deque(maxlen=400)
        self.phase, self.phase_text, self.stage, self.stage_started = "off", "Colab 尚未開機", "", None
        self.machine = None
        self.drive = {"state": "off", "url": "", "msg": ""}
        self.drive_enter = threading.Event()
        self.drive_retry = False
        self.cur_token = None
        self.idle_since = None
        self.stop_now = False
        self.boot_abort = False  # 開機中按「關閉 Colab」：放棄開機
        self.usage = {}
        self.session_spent = 0.0
        self.last_ping = time.time()
        self.pinged = False
        self.said_bye = False
        self.orphans = []  # 關機指令失敗、還要再確認的機器名稱
        self.quit_mode = None  # None、"graceful"（做完再關）、"force"（取消剩下的）
        self.cancel = threading.Event()
        self.pending_remove = []
        self.started = time.time()
        self.alerts = collections.deque(maxlen=20)
        os.makedirs(self.out_dir(), exist_ok=True)
        os.makedirs(os.path.join(args.data, "thumbs"), exist_ok=True)
        self._load_gallery()
        self._load_history()

    # ---------- 小工具 ----------
    def out_dir(self):
        return self.cfg.get("out_dir")

    def say(self, text, level="info"):
        with self.lock:
            self.logs.append({"t": now_text(), "text": text, "level": level})
        (log.warning if level == "error" else log.info)(text)

    def set_phase(self, phase, text):
        with self.lock:
            self.phase, self.phase_text = phase, text
            if phase not in ("setup",):
                self.stage, self.stage_started = "", None
        self.say(text)

    def alert(self, text):
        with self.lock:
            self.alerts.append({"id": uuid.uuid4().hex[:8], "t": now_text(), "text": text})
        self.say(text, "error")

    # ---------- 相簿 ----------
    def _gallery_path(self):
        return os.path.join(self.out_dir(), GALLERY_FILE)

    def _load_gallery(self):
        self.images = []
        path = self._gallery_path()
        if not os.path.isfile(path):
            return
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if os.path.isfile(os.path.join(self.out_dir(), rec.get("file", ""))):
                    self.images.append(rec)

    def _add_image(self, rec):
        with self.lock:
            self.images.append(rec)
            with open(self._gallery_path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def delete_images(self, ids):
        """從相簿刪除：原圖移到資源回收筒（模擬模式直接刪），縮圖刪掉，紀錄檔重寫。雲端硬碟那份不動。"""
        if not isinstance(ids, list) or not ids or len(ids) > 500:
            raise ValueError("要刪除的圖不正確")
        want = {i for i in ids if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{12}", i)}
        root = os.path.realpath(self.out_dir())
        with self.lock:
            recs = [r for r in self.images if r["id"] in want]
        if not recs:
            raise ValueError("找不到這些圖，可能已經刪過了")
        removed, failed = [], []
        for r in recs:
            full = os.path.realpath(os.path.join(root, r["file"]))
            if not full.startswith(root + os.sep):
                failed.append(r["id"])
                continue
            try:
                if os.path.isfile(full):
                    if self.colab.mock:
                        os.remove(full)
                    else:
                        recycle(full)
                tp = os.path.join(self.args.data, "thumbs", r["id"] + ".jpg")
                if os.path.isfile(tp):
                    os.remove(tp)
                removed.append(r["id"])
            except Exception as e:
                log.warning("刪除 %s 失敗：%s", r["file"], e)
                failed.append(r["id"])
        with self.lock:
            gone = set(removed)
            self.images = [r for r in self.images if r["id"] not in gone]
            tmp = self._gallery_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                for r in self.images:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            os.replace(tmp, self._gallery_path())
        self.say(f"從相簿刪除 {len(removed)} 張" + ("（已移到資源回收筒）" if not self.colab.mock else "")
                 + (f"，{len(failed)} 張刪除失敗" if failed else ""))
        return {"removed": len(removed), "failed": len(failed)}

    def image_by_id(self, image_id):
        with self.lock:
            return next((r for r in self.images if r["id"] == image_id), None)

    # ---------- 提示詞歷史 ----------
    def _history_path(self):
        return os.path.join(self.args.data, "prompt_history.json")

    def _load_history(self):
        try:
            self.history = json.load(open(self._history_path(), encoding="utf-8"))
        except (OSError, ValueError):
            self.history = []

    def _remember(self, text):
        with self.lock:
            self.history = [h for h in self.history if h["text"] != text]
            self.history.insert(0, {"text": text, "t": now_text()})
            del self.history[50:]
            json.dump(self.history, open(self._history_path(), "w", encoding="utf-8"), ensure_ascii=False)

    # ---------- 送出與取消 ----------
    def submit(self, text, count, aspect):
        if aspect not in vm.ASPECTS:
            raise ValueError("比例只能是 " + "、".join(vm.ASPECTS))
        count = int(count)
        if not 1 <= count <= MAX_COUNT:
            raise ValueError(f"每組張數只能是 1 到 {MAX_COUNT}")
        groups = split_groups(text)
        if not groups:
            raise ValueError("沒有偵測到提示詞")
        if len(groups) > MAX_GROUPS:
            raise ValueError(f"一次最多 {MAX_GROUPS} 組，這次有 {len(groups)} 組")
        if not self.colab.available():
            raise ValueError("找不到 Colab CLI。請重新執行安裝（install\\setup.ps1）。")
        rejected = []
        for i, g in enumerate(groups, 1):
            if len(g) > MAX_PROMPT_CHARS:
                raise ValueError(f"第 {i} 組超過 {MAX_PROMPT_CHARS} 字，請縮短")
            why = guard.check(g)
            if why:
                rejected.append(f"第 {i} 組：{why}")
        if rejected:
            raise ValueError("\n".join(rejected))
        bid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        with self.cv:
            if self.quit_mode:
                raise ValueError("程式正在結束，請重新點桌面捷徑開啟")
            n = 0
            for i, g in enumerate(groups, 1):
                clean, own = parse_flags(g)
                if not clean:
                    continue
                self.group_seq += 1
                self.jobs.append({"id": uuid.uuid4().hex[:10], "batch": bid, "index": i, "total": len(groups), "prompt": clean,
                                  "aspect": own or aspect, "count": count, "status": "queued", "created": time.time(),
                                  "started": None, "finished": None, "error": None, "images": [], "done_images": 0,
                                  "note": None, "seq": self.group_seq})
                n += 1
            self.stop_now = False
            self.cv.notify_all()
        self._remember(text.strip())
        self.say(f"送出 {n} 組提示詞，每組 {count} 張")
        return bid, n

    def cancel_queued(self):
        n = 0
        with self.cv:
            for j in self.jobs:
                if j["status"] == "queued":
                    j["status"], j["finished"] = "canceled", time.time()
                    n += 1
            self.cv.notify_all()
        if n:
            self.say(f"取消 {n} 組排隊中的提示詞")
        return n

    def interrupt(self, all_jobs=False):
        """請 VM 停掉正在產的這一組（已完成的圖照樣下載），機器不關。
        all_jobs=False：「中斷這組」，排隊的照跑；True：「全部停止」，排隊的一起取消。"""
        n = self.cancel_queued() if all_jobs else 0
        with self.lock:
            running = next((j for j in self.jobs if j["status"] == "running"), None)
            token = self.cur_token if (running and self.phase == "generating" and self.machine) else None
            name = self.machine["name"] if self.machine else None
            if running and token:
                running["interrupting"] = True
                running["note"] = "中斷中…"
        if not token:
            return {"canceled": n, "interrupting": False}
        self.say("中斷目前這組：通知 Colab 停止產圖")

        def send():
            fd, tmp = tempfile.mkstemp(suffix=".txt", dir=self.args.data)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(token)
                self.colab.upload(name, tmp, vm.STOP)
            except Exception as e:
                self.say(f"中斷指令送出失敗：{str(e)[:160]}", "error")
            finally:
                os.remove(tmp)
        threading.Thread(target=send, daemon=True).start()
        return {"canceled": n, "interrupting": True}

    def request_stop(self):
        """按「關閉 Colab」：取消排隊，目前這組做完就關機。
        開機階段（申請 GPU、上傳程式）按的話直接放棄開機，已經配到的機器馬上關（2026-12-07 站長要求）。"""
        n = self.cancel_queued()
        with self.cv:
            aborting = self.phase == "starting"
            if aborting:
                self.boot_abort = True
            else:
                self.stop_now = True
            self.cv.notify_all()
        if aborting:
            self.say("放棄開機：停止申請 Colab 機器")
        return {"canceled": n, "abort_boot": aborting}

    def request_quit(self, force):
        with self.cv:
            self.quit_mode = "force" if force else (self.quit_mode or "graceful")
            self.cv.notify_all()
        if force:
            self.cancel_queued()
            self.cancel.set()
            self.drive_enter.set()
        self.say("收到結束指令：" + ("立即關閉 Colab 並結束" if force else "做完目前的工作、關閉 Colab 後結束"))

    def ping(self):
        with self.cv:
            self.last_ping = time.time()
            self.pinged = True
            self.said_bye = False
            if self.quit_mode == "graceful":
                self.quit_mode = None
                self.say("網頁重新連上，取消自動結束")

    def bye(self):
        with self.cv:
            self.said_bye = True

    # ---------- 用量 ----------
    def refresh_usage(self):
        try:
            u = self.colab.usage()
        except Exception as e:
            with self.lock:
                self.usage = dict(self.usage, error=str(e)[:200], at=time.time())
            return
        with self.lock:
            u["at"] = time.time()
            self.usage = u
            if self.machine and self.machine.get("start_balance") is not None:
                self.session_spent = max(0.0, self.machine["start_balance"] - u["balance"])

    # ---------- 主迴圈 ----------
    def _next_job(self):
        for j in self.jobs:
            if j["status"] == "queued":
                return j
        return None

    def driver(self):
        while True:
            with self.cv:
                job = self._next_job()
                action = None
                if self.drive_retry:
                    self.drive_retry = False
                    if self.machine and not self.machine.get("drive") and not self.quit_mode and not self.stop_now:
                        action = "drive"  # 在兩組之間或閒置時重新授權，不跟產圖同時跑
                if action:
                    pass
                elif job and not self.quit_mode == "force":
                    action = "job"
                elif self.machine:
                    idle = self.cfg.get("idle_minutes") * 60
                    if self.stop_now or self.quit_mode or (self.idle_since and time.time() - self.idle_since >= idle):
                        action = "stop"
                elif self.orphans:
                    action = "orphans"
                elif self.quit_mode:
                    action = "exit"
                if action is None:
                    if self.machine and self.idle_since is None:
                        self.idle_since = time.time()
                    self.cv.wait(timeout=1)
                    continue
            if action == "drive":
                with self.cv:
                    self.idle_since = None
                try:
                    self._mount_drive()
                except Exception as e:
                    log.exception("重新連接雲端硬碟失敗")
                    self.say(f"重新連接雲端硬碟失敗：{str(e)[:160]}", "error")
                with self.cv:
                    if not self._next_job():
                        self.idle_since = time.time()
                        self.set_phase("ready", f"閒置 {self.cfg.get('idle_minutes')} 分鐘後自動關閉 Colab")
            elif action == "job":
                self._process(job)
            elif action == "stop":
                self._stop_machine("使用者按下關閉" if self.stop_now else ("程式結束" if self.quit_mode else
                                   f"閒置 {self.cfg.get('idle_minutes')} 分鐘"))
                with self.cv:
                    self.stop_now = False
            elif action == "orphans":
                self._retry_orphans()
            else:
                self.say("Colab 已關閉，本機服務結束")
                time.sleep(1.5)
                os._exit(0)

    def _fail_queued(self, msg):
        with self.cv:
            for j in self.jobs:
                if j["status"] in ("queued", "running"):
                    j["status"], j["error"], j["finished"] = "error", msg, time.time()

    def _process(self, job):
        with self.cv:
            job["status"], job["started"] = "running", time.time()
            self.idle_since = None
        try:
            if not self.machine:
                self._start_machine()
            self._ensure_model()
            self._generate(job)
            status, err = ("canceled", None) if job.get("interrupted") else ("done", None)
        except BootCanceled:
            status, err = "canceled", None
            job["note"] = "已放棄開機"
            self.cancel_queued()
            if self.machine:
                self._stop_machine("使用者放棄開機")
            else:
                self.set_phase("off", "已放棄開機，Colab 沒有開")
            with self.lock:
                self.boot_abort = False
        except BootError as e:
            # 開機、準備、建置失敗：整批標失敗，不要每一組都重開一次機
            status, err = "error", str(e)
            if self.quit_mode != "force":
                self.alert(err)
            self._fail_queued(err)
            if self.machine:
                self._stop_machine("準備失敗，不讓機器空轉")
        except colab_cli.CliError as e:
            status, err = "error", str(e)
            if self.quit_mode != "force":
                self.alert(err)
            if "連線中斷" in err and self.machine:
                self._check_machine_alive()
        except Exception as e:
            log.exception("產圖失敗")
            status, err = "error", f"{type(e).__name__}: {e}"[:300]
        with self.cv:
            if job["status"] == "running":
                job["status"], job["error"], job["finished"] = status, err, time.time()
            if not self._next_job():
                self.idle_since = time.time()
                if self.machine:
                    self.set_phase("ready", f"這批做完了，閒置 {self.cfg.get('idle_minutes')} 分鐘後自動關閉 Colab")

    # ---------- 開機與建置 ----------
    def _check_quit(self):
        if self.quit_mode == "force":
            raise BootError("使用者結束程式，已停止開機")
        if self.boot_abort:
            raise BootCanceled("已放棄開機")

    def _boot_canceled(self):
        return self.quit_mode == "force" or self.boot_abort

    def _start_machine(self):
        if self.quit_mode != "force":
            self.cancel.clear()
        with self.lock:
            self.boot_abort = False
        self._check_quit()
        order = GPU_MODES.get(self.cfg.get("gpu_mode"), ["L4", "T4"])
        self.refresh_usage()
        start_balance = self.usage.get("balance")
        low = float(self.cfg.get("low_balance") or 0)
        if start_balance is not None and start_balance < low:
            raise BootError(f"Colab 剩餘 {start_balance:.1f} 單元，低於你設定的下限 {low:g}，沒有開機。"
                            "可到設定調低下限，或到 Colab 購買運算單元。")
        stamp = time.strftime("%m%d%H%M%S")
        gpu = name = None
        for i, g in enumerate(order):
            self._check_quit()
            name = f"tc-{stamp}-{g.lower()}"  # 每次申請用不同名稱，失敗留下的機器才找得到
            self.set_phase("starting", f"開機中：申請 {g} 機器（約 30 秒）")
            try:
                self.colab.new(name, g, cancel=self._boot_canceled)
                gpu = g
                break
            except colab_cli.CliCanceled:
                self._stop_if_exists(name)  # CLI 被殺掉時 Colab 端可能已經配好機器
                self._check_quit()
                raise BootCanceled("已放棄開機")
            except colab_cli.CliError as e:
                self.say(f"申請 {g} 失敗：{str(e)[-160:]}", "error")
                self._stop_if_exists(name)
                if i + 1 < len(order):
                    self.say(f"搶不到 {g}，改用 {order[i + 1]}")
        if not gpu:
            self.set_phase("error", "開機失敗")
            raise BootError("Colab 開機失敗：" + ("目前搶不到 L4，可把 GPU 設定改成「先 L4 再 T4」或「只用 T4」。"
                                                if order == ["L4"] else "目前沒有可用的 GPU 機器，請稍後再試。"))
        with self.lock:
            self.machine = {"name": name, "gpu": gpu, "started": time.time(), "start_balance": start_balance,
                            "model": None, "choice": None, "label": "", "family": "", "fallback": "zit", "drive": False}
            self.session_spent = 0.0
        self.say(f"已開機：{gpu}（{name}）")
        try:
            self._check_quit()
            self._upload_files()
            self._check_quit()
            if self.cfg.get("save_drive"):
                # 先在機器背景開始建置，再等使用者授權雲端硬碟：授權慢的時候機器不會空轉（2026-12-06 B3）
                self._setup_begin(self._model_choice())
                self._mount_drive()
            else:
                with self.lock:
                    self.drive = {"state": "skipped", "url": "", "msg": "設定為不存雲端硬碟，圖只存在電腦"}
            self._check_quit()
        except BootError:
            raise
        except Exception as e:
            raise BootError(f"開機後準備失敗：{str(e)[:200]}")

    def _upload_files(self):
        name = self.machine["name"]
        self.set_phase("starting", "上傳產圖程式到 Colab")
        self.colab.upload(name, os.path.join(HERE, "vm", "worker.py"), "/content/worker.py")
        key = self.cfg.get("civitai_key")
        if key:
            fd, tmp = tempfile.mkstemp(suffix=".json", dir=self.args.data)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump({"civitai_key": key}, f)
                self.colab.upload(name, tmp, "/content/tc_secret.json")
            finally:
                os.remove(tmp)

    def _mount_drive(self):
        self.drive_enter.clear()
        self.drive_enter.skipped = False
        with self.lock:
            self.drive = {"state": "waiting", "url": "", "msg": "連接雲端硬碟中"}
        self.set_phase("drive_auth", "連接雲端硬碟：等待 Google 授權")

        def on_url(url):
            with self.lock:
                self.drive = {"state": "auth", "url": url, "msg": "請點連結，選你的 Google 帳號並按「允許」，再回來按「我已允許」"}
            self.say("需要雲端硬碟授權：請在網頁上點授權連結")
        ok, msg = self.colab.drivemount(self.machine["name"], on_url, self.drive_enter, timeout=DRIVE_AUTH_SECS)
        with self.lock:
            pressed = self.drive.get("state") == "verifying"  # 使用者按了「我已允許」（不是略過、不是逾時）
        if not ok and pressed and self.quit_mode != "force":
            # 實測（2026-12-06 18:04）：按完允許立刻掛載會 mount failed，再掛一次不用重新同意、15 秒就接上，
            # 是授權還沒傳到機器上。等 5 秒自動重試一次；若又要授權，黃色提示會再出現。
            self.say("雲端硬碟第一次沒接上，5 秒後自動再試一次")
            time.sleep(5)
            self.drive_enter.clear()
            with self.lock:
                self.drive = {"state": "verifying", "url": "", "msg": "第一次沒接上，自動再試一次（約 10 到 20 秒）"}
            # 不用同意時 CLI 不會停下來等 Enter，直接掛載；要同意時 on_url 會再顯示黃色提示等使用者
            ok, msg = self.colab.drivemount(self.machine["name"], on_url, self.drive_enter, timeout=DRIVE_AUTH_SECS)
        with self.lock:
            if self.drive.get("state") != "skipped":  # 使用者按了「略過」就維持略過的說明
                if ok:
                    self.drive = {"state": "ok", "url": "", "msg": "圖會同時存到雲端硬碟「我的雲端硬碟／AI產圖」"}
                else:
                    self.drive = {"state": "failed", "url": "", "msg": f"雲端硬碟沒有接上（{msg}），這次圖只存在電腦"}
            self.machine["drive"] = ok
        self.say(self.drive["msg"], "info" if ok else "error")

    def drive_continue(self):
        with self.lock:
            if self.drive.get("state") == "auth":
                # 送出 Enter 後 Colab 還要把授權帶到機器上再掛載，實測約 10 到 20 秒；先讓網頁知道已收到
                self.drive = {"state": "verifying", "url": "", "msg": "已收到，正在確認授權並連接雲端硬碟（約 10 到 20 秒）"}
        self.drive_enter.set()

    def drive_retry_request(self):
        with self.cv:
            if not self.machine:
                raise ValueError("Colab 還沒開機，開機時會自動要求雲端硬碟授權")
            if not self.cfg.get("save_drive"):
                raise ValueError("設定為不存雲端硬碟。要存的話，先到「設定」把「存到雲端硬碟」改成「要」")
            if self.machine.get("drive"):
                raise ValueError("雲端硬碟已經接上了")
            self.drive_retry = True
            self.drive = {"state": "waiting", "url": "", "msg": "這組做完後重新連接雲端硬碟"}
            self.cv.notify_all()
        self.say("排入重新連接雲端硬碟（目前這組做完後開始）")

    def drive_skip(self):
        with self.lock:
            self.drive = {"state": "skipped", "url": "", "msg": "這次略過雲端硬碟，圖只存在電腦"}
        self.drive_enter.skipped = True  # 模擬器用：略過＝沒有授權
        self.drive_enter.set()

    def _model_choice(self):
        choice = self.cfg.get("model")
        custom = self.cfg.get("custom_models") or []
        if choice not in ("auto",) and choice not in vm.BUILTIN and not any(c["key"] == choice for c in custom):
            choice = "auto"
        return choice

    def _ensure_model(self):
        choice = self._model_choice()
        with self.lock:
            m = self.machine
            if m["model"] and m["choice"] == choice:
                return
        self._setup(choice)

    def _setup_arg(self, choice):
        return {"model": choice, "custom": self.cfg.get("custom_models") or [], "has_key": bool(self.cfg.get("civitai_key")),
                "dl_hints": self.dl_hints()}

    def _setup_begin(self, choice):
        """在機器背景開始建置（幾秒就回來）。之後 _setup() 只要等它做完。"""
        m = self.machine
        res = self.colab.exec_stream(m["name"], colab_cli.call_code("setup_start", self._setup_arg(choice)),
                                     lambda k, v: self.say(v) if k == "LOG" else None, silence_limit=120, cancel=self.cancel)
        if res.failed or not res.result:
            raise BootError("建置失敗：" + (res.failed or "沒有結果"))
        with self.lock:
            m["bg_choice"] = choice

    def _setup(self, choice):
        m = self.machine
        self.set_phase("setup", "建置中：安裝 ComfyUI、下載模型、啟動")
        arg = self._setup_arg(choice)
        if m.get("bg_choice") != choice:
            self._setup_begin(choice)
        with self.lock:
            m["bg_choice"] = None

        def on_event(k, v):
            if k == "STAGE":
                code, _, title = v.partition("|")
                with self.lock:
                    self.stage, self.stage_started, self.phase_text = code, time.time(), "建置中：" + title
                self.say(title)
            elif k == "LOG":
                self.say(v)
        res = self.colab.exec_stream(m["name"], colab_cli.call_code("setup_wait", arg), on_event, silence_limit=300, cancel=self.cancel)
        if res.failed or not res.result:
            raise BootError("建置失敗：" + (res.failed or "沒有結果"))
        r = res.result
        with self.lock:
            m.update({"model": r["model"], "choice": choice, "label": r["label"], "family": r["family"],
                      "fallback": r.get("fallback", "zit"), "gpu_name": r.get("info", {}).get("gpu", "")})
            if not m.get("drive") and r.get("drive"):
                m["drive"] = True
            if r.get("drive") and self.drive.get("state") != "ok":
                # 機器上其實已接上（例如之前授權過），網頁狀態跟著改，不要再顯示「沒接上」
                self.drive = {"state": "ok", "url": "", "msg": "圖會同時存到雲端硬碟「我的雲端硬碟／AI產圖」"}
        dl = (r.get("timings") or {}).get("download")
        if dl and dl >= 20:  # 少於 20 秒表示檔案原本就在機器上，不算實測下載時間
            measured = dict(self.cfg.get("dl_measured") or {})
            measured[r["model"]] = int(dl)
            self.cfg.update({"dl_measured": measured})
        self.say(f"建置完成：{r['label']}（{r.get('why', '')}）")

    # ---------- 產圖 ----------
    def _generate(self, job, retried=False):
        m = self.machine
        fam = m["family"]
        used = h3_prompt_of(job["prompt"]) if fam == "h3" else job["prompt"]
        if fam == "h3" and has_cjk(job["prompt"]):
            job["note"] = "MiniMax-H3 看不懂中文，建議改用英文提示詞"
        self.set_phase("generating", f"產圖中：第 {job['index']}/{job['total']} 組（{m['label']}）")
        ts = time.localtime()
        arg = {"model": m["model"], "family": fam, "prompt": job["prompt"], "used_prompt": used, "aspect": job["aspect"],
               "count": job["count"], "stamp": time.strftime("%Y%m%d-%H%M%S", ts), "day": time.strftime("%Y-%m-%d", ts),
               "seq": job["seq"], "custom": self.cfg.get("custom_models") or [], "remove": list(self.pending_remove)}
        with self.lock:
            self.cur_token = f"{arg['stamp']}_{job['seq']}"  # 按「中斷」時上傳到 VM 的代號

        def on_event(k, v):
            if k == "PROGRESS":
                self.say(f"第 {job['index']} 組：完成 {v} 張")
            elif k == "LOG":
                self.say(v)
            elif k == "H3_FAILED":
                self.say("MiniMax-H3 跑不動：" + v, "error")
        res = self.colab.exec_stream(m["name"], colab_cli.call_code("generate", arg), on_event, silence_limit=240, cancel=self.cancel)
        self.pending_remove = []
        if res.h3_failed and not retried:
            fb = m["fallback"]
            self.say(f"改用 {vm.BUILTIN[fb]['label']} 繼續")
            self._setup(fb)
            with self.lock:
                m["choice"] = self.cfg.get("model")  # 這台機器之後都用替代模型，避免每組重試 H3
            return self._generate(job, retried=True)
        if res.failed or not res.result:
            raise colab_cli.CliError(res.failed or "產圖沒有結果")
        files = res.result.get("files", [])
        if res.result.get("drive"):
            with self.lock:
                if self.machine:
                    self.machine["drive"] = True
                if self.drive.get("state") != "ok":
                    self.drive = {"state": "ok", "url": "", "msg": "圖會同時存到雲端硬碟「我的雲端硬碟／AI產圖」"}
        for i, f in enumerate(files, 1):
            rel = f"{f['day']}/{f['name']}"
            local = os.path.join(self.out_dir(), f["day"], f["name"])
            os.makedirs(os.path.dirname(local), exist_ok=True)
            self.set_phase("generating", f"下載第 {job['index']} 組第 {i}/{len(files)} 張到電腦")
            self.colab.download(m["name"], f["remote"], local)
            self.pending_remove.append(f["remote"])
            rec = {"id": uuid.uuid4().hex[:12], "file": rel, "name": f["name"], "prompt": job["prompt"], "used_prompt": f["used_prompt"],
                   "model": m["model"], "model_label": m["label"], "gpu": m["gpu"], "width": f["width"], "height": f["height"],
                   "aspect": job["aspect"], "seed": f["seed"], "batch": job["batch"], "group": job["index"], "drive": f.get("drive", ""),
                   "created": time.time(), "created_text": now_text()}
            self._add_image(rec)
            with self.lock:
                job["images"].append(rec["id"])
                job["done_images"] += 1
        with self.lock:
            self.cur_token = None
        if res.result.get("interrupted"):
            with self.lock:
                job["interrupted"] = True
                job["note"] = f"已中斷，完成 {len(files)}/{job['count']} 張"
            self.say(f"第 {job['index']} 組已中斷：完成 {len(files)}/{job['count']} 張")
            return
        self.say(f"第 {job['index']} 組完成：{len(files)} 張，{res.result.get('secs', 0)} 秒")

    # ---------- 關機 ----------
    def _stop_machine(self, why):
        with self.lock:
            m = self.machine
        if not m:
            return
        self.set_phase("stopping", f"關閉 Colab 機器（{why}）")
        ok = False
        for _ in range(3):
            try:
                ok = self.colab.stop(m["name"])
            except Exception as e:
                self.say(f"關機指令失敗：{e}", "error")
            if ok:
                break
            time.sleep(5)
        with self.lock:
            self.machine = None
            self.idle_since = None
            self.pending_remove = []
            self.drive = {"state": "off", "url": "", "msg": ""}
        if ok:
            self.set_phase("off", "Colab 已關閉，不再消耗運算單元")
        else:
            # 不能就這樣忘掉：放進待確認清單，driver 會持續重試，確認關掉之前程式不會結束
            with self.lock:
                if m["name"] not in self.orphans:
                    self.orphans.append(m["name"])
            self.alert(f"Colab 機器 {m['name']} 關機指令失敗，會每 30 秒重試；也可以到 colab.research.google.com 右上角「管理工作階段」手動終止")
            self.set_phase("stopping", "關機指令失敗，重試中")
        self.refresh_usage()

    def _stop_if_exists(self, name):
        """開機失敗時，Colab 端可能其實已經配好機器：查到就關掉，避免留下沒人管的機器。"""
        try:
            if name in self.colab.sessions():
                self.say(f"關掉申請失敗但已建立的機器 {name}")
                if not self.colab.stop(name):
                    with self.lock:
                        self.orphans.append(name)
        except Exception as e:
            self.say(f"確認 {name} 是否存在時失敗：{e}", "error")

    def _retry_orphans(self):
        time.sleep(30)
        with self.lock:
            names = list(self.orphans)
        try:
            alive = set(self.colab.sessions())
        except Exception as e:
            self.say(f"確認殘留機器失敗：{e}", "error")
            return
        for n in names:
            gone = n not in alive
            if not gone:
                try:
                    gone = self.colab.stop(n)
                except Exception as e:
                    self.say(f"重試關閉 {n} 失敗：{e}", "error")
            if gone:
                with self.lock:
                    self.orphans = [x for x in self.orphans if x != n]
                self.say(f"已確認 {n} 關閉")
        with self.lock:
            if not self.orphans and not self.machine:
                self.phase, self.phase_text = "off", "Colab 已關閉，不再消耗運算單元"

    def _check_machine_alive(self):
        """連線中斷時確認機器還在不在；不在了（被 Colab 回收）就清掉狀態，下一組會重新開機。"""
        try:
            alive = self.machine["name"] in self.colab.sessions()
        except Exception:
            return
        if not alive:
            self.alert("Colab 機器已被關閉（閒置或用量限制），下一組會重新開機")
            with self.lock:
                self.machine = None
                self.pending_remove = []
                self.drive = {"state": "off", "url": "", "msg": ""}
            self.set_phase("off", "Colab 機器已關閉")

    def cleanup_leftovers(self):
        try:
            names = [n for n in self.colab.sessions() if n.startswith("tc-")]
        except Exception as e:
            self.say(f"檢查殘留機器失敗：{e}", "error")
            return
        for n in names:
            self.say(f"關閉上次殘留的 Colab 機器 {n}")
            try:
                self.colab.stop(n)
            except Exception as e:
                self.say(f"關閉 {n} 失敗：{e}", "error")

    # ---------- 背景監看 ----------
    def monitor(self):
        last_usage = 0
        while True:
            time.sleep(3)
            now = time.time()
            with self.cv:
                silent = now - self.last_ping
                # 網頁送了「關閉」就 2 分鐘；只是沒心跳（瀏覽器把背景分頁凍結）給 15 分鐘，避免網頁還開著程式就結束
                limit = 120 if self.said_bye else (900 if self.pinged else 300)
                if silent > limit and not self.quit_mode:
                    self.quit_mode = "graceful"
                    self.cv.notify_all()
                    self.say("網頁已關閉，做完目前的工作、關閉 Colab 後自動結束")
                    if self.drive.get("state") in ("waiting", "auth"):  # 沒有人能按「我已允許」了
                        self.drive = {"state": "skipped", "url": "", "msg": "網頁已關閉，這次略過雲端硬碟，圖只存在電腦"}
                        self.drive_enter.set()
                machine_on = self.machine is not None
            if now - last_usage > (60 if machine_on else 600):
                last_usage = now
                threading.Thread(target=self.refresh_usage, daemon=True).start()

    # ---------- 給網頁的狀態 ----------
    def dl_secs(self, key):
        """某個模型第一次下載的預估秒數：有上次實測值用實測值，否則用內建表（2026-12-06 B2）。"""
        measured = (self.cfg.get("dl_measured") or {}).get(key)
        if measured:
            return int(measured)
        if key in vm.BUILTIN:
            return int(vm.BUILTIN[key].get("dl_secs") or 180)
        c = next((c for c in self.cfg.get("custom_models") or [] if c["key"] == key), None)
        return CUSTOM_DL["civitai" if c and vm.is_civitai(c["url"]) else "other"]

    def dl_hints(self):
        keys = list(vm.BUILTIN) + [c["key"] for c in self.cfg.get("custom_models") or []]
        return {k: self.dl_secs(k) for k in keys}

    def est_base(self):
        """依目前設定與機器狀態算出預估的基準：每張秒數、建置秒數、費率。網頁與伺服器共用這一套。"""
        m = self.machine
        order = GPU_MODES.get(self.cfg.get("gpu_mode"), ["L4", "T4"])
        gpu = m["gpu"] if m else order[0]
        choice = self._model_choice()
        need_setup = not (m and m.get("model") and m.get("choice") == choice)
        if not need_setup:
            key = m["model"]
        elif choice == "auto":
            key = "h3" if gpu == "L4" else ("moody_g" if self.cfg.get("civitai_key") else "zit")
        else:
            key = choice
        fam = vm.BUILTIN[key]["family"] if key in vm.BUILTIN else "zit"
        per = PER_IMAGE.get((gpu, fam), 35)
        if need_setup:
            dl = self.dl_secs(key)
            setup = (START_GUESS if m else BOOT_GUESS[gpu] + INSTALL_GUESS) + dl + (H3_FIRST if fam == "h3" else ZIT_FIRST)
        else:
            dl, setup = 0, 0
        rate = (self.usage.get("rate") if m and self.usage.get("rate") else RATE_GUESS[gpu])
        return {"gpu": gpu, "model": key, "per_image": per, "setup_secs": setup, "dl_secs": dl, "rate": rate,
                "idle_secs": self.cfg.get("idle_minutes") * 60, "includes_setup": need_setup}

    def estimate(self, jobs):
        """預估排隊中工作的時間與單元（假設值，實際以 colab usage 為準）。"""
        images = sum(j["count"] for j in jobs if j["status"] in ("queued", "running"))
        if not images:
            return None
        b = self.est_base()
        secs = images * b["per_image"] + b["setup_secs"]
        return {"images": images, "secs": round(secs), "units": round((secs + b["idle_secs"]) * b["rate"] / 3600, 2),
                "gpu": b["gpu"], "rate": b["rate"], "per_image": b["per_image"], "includes_setup": b["includes_setup"]}

    def status(self):
        with self.lock:
            jobs = [dict(j) for j in self.jobs]
            m = dict(self.machine) if self.machine else None
            st = {"version": VERSION, "mock": self.colab.mock, "phase": self.phase, "phase_text": self.phase_text,
                  "stage": self.stage, "stage_secs": round(time.time() - self.stage_started) if self.stage_started else None,
                  "drive": dict(self.drive), "usage": dict(self.usage), "session_spent": round(self.session_spent, 2),
                  "quit_mode": self.quit_mode, "logs": list(self.logs)[-60:], "alerts": list(self.alerts),
                  "image_count": len(self.images), "out_dir": self.out_dir(), "orphans": list(self.orphans),
                  "save_drive": bool(self.cfg.get("save_drive"))}
        if m:
            m.pop("start_balance", None)
            m["up_secs"] = round(time.time() - m["started"])
        st["machine"] = m
        idle = self.cfg.get("idle_minutes") * 60
        st["idle_left"] = max(0, round(idle - (time.time() - self.idle_since))) if (m and self.idle_since) else None
        active = [j for j in jobs if j["status"] in ("queued", "running")]
        running = next((j for j in jobs if j["status"] == "running"), None)
        cur_bid = active[0]["batch"] if active else (jobs[-1]["batch"] if jobs else None)
        cur = [j for j in jobs if j["batch"] == cur_bid] if cur_bid else []
        st["queue"] = {"active": len(active), "batch": cur_bid, "batch_total": len(cur),
                       "batch_finished": sum(1 for j in cur if j["status"] in ("done", "error", "canceled")),
                       "batch_errors": sum(1 for j in cur if j["status"] == "error"),
                       "running": ({"index": running["index"], "total": running["total"], "prompt": running["prompt"],
                                    "count": running["count"], "done_images": running["done_images"], "note": running["note"],
                                    "elapsed": round(time.time() - running["started"])} if running else None)}
        st["jobs"] = [{k: j[k] for k in ("id", "batch", "index", "total", "prompt", "aspect", "count", "status", "error",
                                         "done_images", "note", "seq", "images")}
                      | {"elapsed": round((j["finished"] or time.time()) - j["started"]) if j["started"] else None}
                      for j in jobs[-100:]]
        st["estimate"] = self.estimate(jobs)
        st["est_base"] = self.est_base()  # 網頁送出前的預估也用這一套，不在網頁另寫公式
        return st

    def image_list(self):
        with self.lock:
            imgs = list(self.images)
        return [{k: r.get(k) for k in ("id", "name", "file", "prompt", "used_prompt", "model", "model_label", "gpu", "width",
                                       "height", "aspect", "seed", "batch", "group", "drive", "created_text")} for r in reversed(imgs)]

    def thumb(self, rec):
        full = os.path.join(self.out_dir(), rec["file"])
        if Image is None:
            return full, "image/png"
        tp = os.path.join(self.args.data, "thumbs", rec["id"] + ".jpg")
        if not os.path.isfile(tp):
            try:
                im = Image.open(full)
                im.thumbnail((480, 480))
                im.convert("RGB").save(tp, "JPEG", quality=82)
            except Exception:
                return full, "image/png"
        return tp, "image/jpeg"


# ---------------------------------------------------------------- 設定 API

def apply_settings(studio, body):
    cfg = studio.cfg
    ch = {}
    if "civitai_key" in body:
        key = str(body["civitai_key"] or "").strip()
        if key and not re.fullmatch(r"[A-Za-z0-9_\-]{16,128}", key):
            raise ValueError("Civitai Key 格式不對：應是 32 個英文數字左右的字串，請到 Civitai 重新複製")
        ch["civitai_key"] = key
        if not key:  # 刪掉 Key：目前選的模型若需要 Key，改回自動，避免下次白開一次機
            opt = next((o for o in model_options(cfg.data) if o["key"] == cfg.get("model")), None)
            if opt and opt.get("needs_key"):
                ch["model"] = "auto"
    if "gpu_mode" in body:
        if body["gpu_mode"] not in GPU_MODES:
            raise ValueError("GPU 設定只能是 L4_THEN_T4、L4、T4")
        ch["gpu_mode"] = body["gpu_mode"]
    if "model" in body:
        keys = [o["key"] for o in model_options(cfg.data)]
        if body["model"] not in keys:
            raise ValueError("沒有這個模型")
        ch["model"] = body["model"]
    if "idle_minutes" in body:
        n = int(body["idle_minutes"])
        if not 1 <= n <= 30:
            raise ValueError("閒置關機時間只能是 1 到 30 分鐘")
        ch["idle_minutes"] = n
    if "low_balance" in body:
        n = float(body["low_balance"])
        if not 0 <= n <= 1000:
            raise ValueError("餘額下限只能是 0 到 1000")
        ch["low_balance"] = n
    if "save_drive" in body:
        ch["save_drive"] = bool(body["save_drive"])
    if "count" in body and 1 <= int(body["count"]) <= MAX_COUNT:
        ch["count"] = int(body["count"])
    if "aspect" in body and body["aspect"] in vm.ASPECTS:
        ch["aspect"] = body["aspect"]
    if "out_dir" in body:
        d = os.path.abspath(os.path.expanduser(str(body["out_dir"]).strip() or default_out_dir()))
        if d != os.path.abspath(cfg.get("out_dir")):
            if studio.machine or any(j["status"] in ("queued", "running") for j in studio.jobs):
                raise ValueError("產圖中不能換存檔資料夾，請等這批做完、Colab 關閉後再改")
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                raise ValueError(f"無法建立資料夾 {d}，請換一個位置")
            ch["out_dir"] = d
    cfg.update(ch)
    if "out_dir" in ch:
        with studio.lock:
            studio._load_gallery()
    if "civitai_key" in ch:
        studio.say("已儲存 Civitai Key" if ch["civitai_key"] else "已刪除 Civitai Key")
        if studio.machine:
            studio.say("新的 Key 會在下次開機時使用")


def add_custom_model(studio, body):
    label = str(body.get("label") or "").strip()[:40]
    url = str(body.get("url") or "").strip()
    if not label:
        raise ValueError("請填模型名稱")
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.netloc:
        raise ValueError("下載連結要以 https:// 開頭")
    if vm.is_civitai(url) and re.match(r"^/models/\d+", u.path):
        mv = re.search(r"modelVersionId=(\d+)", u.query)
        if not mv:
            raise ValueError("這是 Civitai 的模型頁面網址。請在模型頁面右側的下載按鈕上按右鍵「複製連結」，"
                             "網址會是 https://civitai.com/api/download/models/數字")
        url = f"https://civitai.com/api/download/models/{mv.group(1)}"
    custom = list(studio.cfg.get("custom_models") or [])
    if any(c["url"] == url for c in custom):
        raise ValueError("這個連結已經加過了")
    if len(custom) >= 20:
        raise ValueError("自訂模型最多 20 個")
    key = "c_" + hashlib.sha1(url.encode()).hexdigest()[:10]
    custom.append({"key": key, "label": label, "url": url})
    studio.cfg.update({"custom_models": custom})
    studio.say(f"新增自訂模型：{label}")
    return key


def remove_custom_model(studio, key):
    custom = [c for c in studio.cfg.get("custom_models") or [] if c["key"] != key]
    ch = {"custom_models": custom}
    measured = dict(studio.cfg.get("dl_measured") or {})
    if measured.pop(key, None) is not None:  # 下載實測值跟著模型一起刪
        ch["dl_measured"] = measured
    if studio.cfg.get("model") == key:
        ch["model"] = "auto"
    studio.cfg.update(ch)


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    studio = None
    server_version = "TianCaiColab"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def _host_ok(self):
        # 防 DNS rebinding：只接受 127.0.0.1 或 localhost
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _file(self, path, ctype, download_name=None):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self._err(404, "找不到檔案")
        extra = {"Cache-Control": "private, max-age=86400"}
        if download_name:
            extra["Content-Disposition"] = "attachment; filename*=UTF-8''" + urllib.parse.quote(download_name)
        self._send(200, data, ctype, extra)

    def do_GET(self):
        if not self._host_ok():
            return self._err(403, "forbidden")
        s = self.studio
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        p = u.path
        if p in ("/", "/index.html"):
            return self._send(200, INDEX_HTML, "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        if p in ("/logo.png", "/favicon.ico"):
            return self._file(os.path.join(HERE, "logo.png"), "image/png")
        if p == "/api/hello":
            return self._send(200, {"app": APP_ID, "version": VERSION})
        if p == "/api/status":
            return self._send(200, s.status())
        if p == "/api/settings":
            pub = s.cfg.public()
            return self._send(200, {"settings": pub, "models": model_options(s.cfg.data), "aspects": list(vm.ASPECTS),
                                    "gpu_modes": list(GPU_MODES)})
        if p == "/api/images":
            return self._send(200, {"images": s.image_list()})
        if p == "/api/history":
            return self._send(200, {"history": s.history})
        if p == "/api/log":
            return self._send(200, {"logs": list(s.logs)})
        m = re.fullmatch(r"/(img|thumb)/([0-9a-f]{12})", p)
        if m:
            rec = s.image_by_id(m.group(2))
            if not rec:
                return self._err(404, "找不到圖片")
            if m.group(1) == "thumb":
                path, ctype = s.thumb(rec)
                return self._file(path, ctype)
            return self._file(os.path.join(s.out_dir(), rec["file"]), "image/png", rec["name"] if q.get("dl") else None)
        return self._err(404, "not found")

    def do_POST(self):
        if not self._host_ok():
            return self._err(403, "forbidden")
        # 防跨站請求：一般網站無法替表單加自訂標頭（會被瀏覽器擋在預檢），只有本機網頁會帶
        if self.headers.get("X-TC") != "1":
            return self._err(403, "forbidden")
        s = self.studio
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return self._err(400, "資料格式錯誤")
        if not isinstance(body, dict):
            return self._err(400, "資料格式錯誤")
        p = urllib.parse.urlparse(self.path).path
        try:
            if p == "/api/ping":
                s.ping()
                return self._send(200, {"ok": True})
            if p == "/api/bye":
                s.bye()
                return self._send(200, {"ok": True})
            if p == "/api/jobs":
                bid, n = s.submit(body.get("text", ""), body.get("count", 1), body.get("aspect", "2:3"))
                s.cfg.update({"count": int(body.get("count", 1)), "aspect": body.get("aspect", "2:3")})
                return self._send(200, {"batch": bid, "groups": n})
            if p == "/api/interrupt":
                return self._send(200, s.interrupt(bool(body.get("all"))))
            if p == "/api/cancel":
                return self._send(200, {"canceled": s.cancel_queued()})
            if p == "/api/machine/stop":
                return self._send(200, s.request_stop())
            if p == "/api/drive/continue":
                s.drive_continue()
                return self._send(200, {"ok": True})
            if p == "/api/drive/retry":
                s.drive_retry_request()
                return self._send(200, {"ok": True})
            if p == "/api/drive/skip":
                s.drive_skip()
                return self._send(200, {"ok": True})
            if p == "/api/settings":
                apply_settings(s, body)
                return self._send(200, {"settings": s.cfg.public(), "models": model_options(s.cfg.data)})
            if p == "/api/models/custom":
                key = add_custom_model(s, body)
                return self._send(200, {"key": key, "models": model_options(s.cfg.data)})
            if p == "/api/images/delete":
                return self._send(200, s.delete_images(body.get("ids")))
            if p == "/api/models/custom/delete":
                remove_custom_model(s, str(body.get("key", "")))
                return self._send(200, {"models": model_options(s.cfg.data), "settings": s.cfg.public()})
            if p == "/api/usage/refresh":
                s.refresh_usage()
                return self._send(200, {"usage": s.usage})
            if p == "/api/alerts/dismiss":
                with s.lock:
                    keep = [a for a in s.alerts if a["id"] != body.get("id")]
                    s.alerts.clear()
                    s.alerts.extend(keep)
                return self._send(200, {"ok": True})
            if p == "/api/open_folder":
                os.startfile(s.out_dir()) if hasattr(os, "startfile") else None
                return self._send(200, {"ok": True})
            if p == "/api/quit":
                s.request_quit(bool(body.get("force")))
                return self._send(200, {"ok": True})
        except (ValueError, TypeError) as e:
            return self._err(400, str(e) if isinstance(e, ValueError) else "資料格式錯誤")
        except Exception as e:
            log.exception("處理 %s 失敗", p)
            return self._err(500, f"程式發生錯誤（{type(e).__name__}），細節在 %APPDATA%\\TianCaiColab\\server.log")
        return self._err(404, "not found")


# ---------------------------------------------------------------- 啟動

def existing_instance(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/hello", timeout=2) as r:
            return json.loads(r.read()).get("app") == APP_ID
    except Exception:
        return False


_MUTEX = None


def acquire_single_instance(port):
    """Windows 具名 mutex：同一個連接埠只允許一份服務。非 Windows 一律回 True。"""
    global _MUTEX
    if os.name != "nt":
        return True
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    _MUTEX = k32.CreateMutexW(None, False, f"Local\\TianCaiColab-{port}")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


class ExclusiveServer(ThreadingHTTPServer):
    """不允許別的程式綁同一個連接埠（Windows 的 SO_REUSEADDR 會讓兩份程式同時聽同一個埠）。"""
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def setup_logging(data_dir):
    h = logging.handlers.RotatingFileHandler(os.path.join(data_dir, "server.log"), maxBytes=1_000_000, backupCount=3,
                                             encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--mock", action="store_true", help="模擬模式：不呼叫 Colab，不花運算單元")
    ap.add_argument("--mock-speed", type=float, default=20.0)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--data", default="")
    args = ap.parse_args()
    if not args.data:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        args.data = os.path.join(base, "TianCaiColab-mock" if args.mock else "TianCaiColab")
    os.makedirs(args.data, exist_ok=True)
    setup_logging(args.data)
    url = f"http://127.0.0.1:{args.port}/"
    if not acquire_single_instance(args.port):
        # 已經在執行（連點兩下捷徑時第一份可能還沒開始聽連接埠）：等它就緒後只開網頁，不再啟動第二份
        for _ in range(40):
            if existing_instance(args.port):
                break
            time.sleep(0.25)
        if not args.no_browser:
            webbrowser.open(url)
        return
    colab = colab_cli.FakeColab(args.mock_speed) if args.mock else colab_cli.RealColab()
    if args.mock:  # 模擬模式的假圖不要混進真正的相簿
        cfg_path = os.path.join(args.data, "config.json")
        try:
            existing = json.load(open(cfg_path, encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
        if not existing.get("out_dir"):
            existing["out_dir"] = os.path.join(args.data, "mock_out")
            json.dump(existing, open(cfg_path, "w", encoding="utf-8"), ensure_ascii=False)
    studio = Studio(args, colab)
    Handler.studio = studio
    try:
        httpd = ExclusiveServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        log.error("連接埠 %s 被占用：%s", args.port, e)
        raise SystemExit(f"連接埠 {args.port} 被其他程式占用")
    httpd.daemon_threads = True
    studio.say(f"本機服務啟動 {url}（{'模擬模式' if args.mock else 'Colab 模式'}，版本 {VERSION}）")
    threading.Thread(target=studio.cleanup_leftovers, daemon=True).start()
    threading.Thread(target=studio.refresh_usage, daemon=True).start()
    threading.Thread(target=studio.driver, daemon=True).start()
    threading.Thread(target=studio.monitor, daemon=True).start()
    if not args.no_browser:
        webbrowser.open(url)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
