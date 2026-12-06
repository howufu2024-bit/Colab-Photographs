"""模擬模式驗證：開機排隊中，「關閉 Colab」按鈕變成「放棄開機」，按下後放棄開機（2026-12-07）。
用法：先用 TC_FAKE_FAIL=l4slow 啟動模擬伺服器（設定 GPU 為先 L4 再 T4），再執行 python -I abort_check.py <埠> <截圖資料夾>"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

port, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
B = f"http://127.0.0.1:{port}"
sys.stdout.reconfigure(encoding="utf-8")


def api(path, body=None):
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(),
                               headers={"X-TC": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=10).read().decode("utf-8"))


with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium", headless=True, args=["--use-angle=d3d11", "--ignore-gpu-blocklist"])
    pg = b.new_page(viewport={"width": 1320, "height": 980})
    errs, dialogs = [], []
    pg.on("pageerror", lambda e: errs.append(str(e)))

    def on_dialog(d):
        dialogs.append(d.message)
        d.accept()
    pg.on("dialog", on_dialog)
    pg.goto(B + "/")
    pg.wait_for_timeout(1200)
    print("開機前按鈕：", pg.inner_text("#bStop"), "| 停用", pg.is_disabled("#bStop"))
    api("/api/settings", {"gpu_mode": "L4_THEN_T4"})
    api("/api/jobs", {"text": "A 25-year-old Japanese woman, morning street portrait", "count": 1, "aspect": "2:3"})
    t = time.time()
    while api("/api/status")["phase"] != "starting" and time.time() - t < 20:
        time.sleep(0.3)
    t1 = time.time()
    pg.wait_for_function("document.getElementById('bStop').textContent === '放棄開機'", timeout=8000)
    print(f"開機中按鈕（{time.time() - t1:.1f} 秒後網頁更新）：", pg.inner_text("#bStop"), "| 停用", pg.is_disabled("#bStop"))
    pg.screenshot(path=os.path.join(out, "abort-1-開機中.png"))
    pg.click("#bStop")
    t = time.time()
    while time.time() - t < 15:
        s = api("/api/status")
        if s["phase"] == "off" and s["queue"]["active"] == 0:
            break
        time.sleep(0.3)
    pg.wait_for_timeout(2000)
    print("確認視窗：", dialogs)
    print("按下後：", s["phase"], s["phase_text"], "| 這組", s["jobs"][-1]["status"], s["jobs"][-1].get("note"),
          "| 機器", s["machine"], "| 按鈕", pg.inner_text("#bStop"), "停用", pg.is_disabled("#bStop"))
    pg.screenshot(path=os.path.join(out, "abort-2-已放棄.png"))
    print("網頁錯誤：", errs or "無")
    b.close()
