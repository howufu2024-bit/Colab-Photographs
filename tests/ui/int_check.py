"""模擬模式驗證「中斷這組」與「全部停止」。用法：python -I int_check.py <埠> <截圖檔>"""
import json, sys, time, urllib.request
from playwright.sync_api import sync_playwright

B = f"http://127.0.0.1:{sys.argv[1]}"
sys.stdout.reconfigure(encoding="utf-8")
TEXT = "25 歲韓國女性，白色針織上衣，寫真攝影\n\n23 歲日本女性，淺藍色洋裝，寫真攝影\n\n22 歲韓國女性，米色毛衣，寫真攝影"


def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(B + path, data=data, headers={"X-TC": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=30).read().decode("utf-8"))


def wait(cond, secs=180):
    t = time.time()
    while time.time() - t < secs:
        s = api("/api/status")
        if cond(s):
            return s
        time.sleep(0.3)
    raise SystemExit("逾時：" + api("/api/status")["phase_text"])


def round_(pg, btn, label, shot=None):
    r = api("/api/jobs", {"text": TEXT, "count": 6, "aspect": "2:3"})
    bid = r["batch"]
    wait(lambda s: s["phase"] == "generating" and any(j["status"] == "running" and j["batch"] == bid for j in s["jobs"]))
    time.sleep(1.5)
    pg.wait_for_timeout(1200)
    if shot:
        pg.screenshot(path=shot, full_page=False)
    pg.click(btn)
    s = wait(lambda s: not any(j["status"] in ("running", "queued") for j in s["jobs"]))
    print(f"--- {label}")
    for j in s["jobs"]:
        if j["batch"] == bid:
            print("  組", j["index"], j["status"], j["note"] or "", "圖", j["done_images"])
    print("  機器還開著：", s["machine"] is not None)


with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium", headless=True, args=["--use-angle=d3d11", "--ignore-gpu-blocklist"])
    pg = b.new_page(viewport={"width": 1320, "height": 980})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: (errs.append("對話框：" + d.message) if False else None, d.accept()))
    pg.goto(B + "/")
    pg.wait_for_timeout(1500)
    api("/api/settings", {"save_drive": False})
    print("閒置時兩鈕停用：", pg.is_disabled("#bInt"), pg.is_disabled("#bIntAll"))
    round_(pg, "#bInt", "中斷這組", sys.argv[2])
    round_(pg, "#bIntAll", "全部停止")
    print("網頁錯誤：", errs or "無")
    api("/api/quit", {"force": True})
    b.close()
