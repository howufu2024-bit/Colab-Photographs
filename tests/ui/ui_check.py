"""模擬模式驗證：自訂張數、重新連接雲端硬碟按鈕。用法：python -I ui_check.py <埠> <截圖資料夾>"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

port, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
B = f"http://127.0.0.1:{port}"
sys.stdout.reconfigure(encoding="utf-8")


def st():
    return json.loads(urllib.request.urlopen(B + "/api/status", timeout=10).read().decode("utf-8"))


def wait(cond, secs=90):
    t = time.time()
    while time.time() - t < secs:
        s = st()
        if cond(s):
            return s
        time.sleep(0.5)
    raise SystemExit("逾時：" + json.dumps({"phase": st()["phase"], "drive": st()["drive"]}, ensure_ascii=False))


with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium", headless=True, args=["--use-angle=d3d11", "--ignore-gpu-blocklist"])
    pg = b.new_page(viewport={"width": 1320, "height": 980})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(B + "/")
    pg.wait_for_timeout(1500)
    print("標題", pg.title(), "|", pg.inner_text("h1"))
    pg.fill("#countCustom", "6")
    pg.dispatch_event("#countCustom", "change")
    pg.wait_for_timeout(800)
    s = json.loads(urllib.request.urlopen(B + "/api/settings").read().decode("utf-8"))
    print("自訂 6 → 設定 count =", s["settings"]["count"], "| 1 鈕亮著：", pg.eval_on_selector('#segCount button[data-v="1"]', "e => e.classList.contains('on')"))
    pg.fill("#countCustom", "25")
    pg.dispatch_event("#countCustom", "change")
    pg.wait_for_timeout(800)
    print("填 25 → 提示：", pg.inner_text("#toast"), "| count 仍為", json.loads(urllib.request.urlopen(B + "/api/settings").read().decode("utf-8"))["settings"]["count"])
    pg.click('#segCount button[data-v="1"]')
    pg.wait_for_timeout(500)
    print("按 1 → 自訂欄：", repr(pg.input_value("#countCustom")))
    pg.fill("#prompt", "25 歲韓國女性，及肩黑色長髮，白色針織上衣，咖啡廳窗邊自然光，寫真攝影")
    pg.click("#bGo")
    wait(lambda s: s["drive"]["state"] == "auth")
    pg.wait_for_timeout(1500)
    pg.screenshot(path=os.path.join(out, "m1-授權提示.png"), full_page=True)
    pg.click("button:has-text(\"這次略過\")")
    wait(lambda s: s["drive"]["state"] == "skipped" and s["machine"] is not None)
    pg.wait_for_timeout(2000)
    pg.screenshot(path=os.path.join(out, "m2-略過後.png"), full_page=True)
    pg.click("button:has-text(\"重新連接雲端硬碟\")")
    s = wait(lambda s: s["drive"]["state"] == "auth")
    print("按重新連接 → 狀態", s["drive"]["state"], "| phase", s["phase"])
    pg.wait_for_timeout(1500)
    pg.screenshot(path=os.path.join(out, "m3-重新授權.png"), full_page=True)
    pg.click("button:has-text(\"我已允許\")")
    s = wait(lambda s: s["drive"]["state"] == "ok")
    print("按我已允許 → 狀態", s["drive"]["state"], "| machine.drive", s["machine"]["drive"])
    s = wait(lambda s: s["image_count"] >= 1 and s["phase"] == "ready", 120)
    print("產圖完成 phase", s["phase"])
    r = urllib.request.Request(B + "/api/drive/retry", data=b"{}", headers={"X-TC": "1", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(r)
        print("已接上時再按：竟然成功（不應該）")
    except urllib.error.HTTPError as e:
        print("已接上時再按 →", e.code, json.loads(e.read().decode("utf-8")))
    print("網頁錯誤：", errs or "無")
    urllib.request.urlopen(urllib.request.Request(B + "/api/quit", data=b"{}", headers={"X-TC": "1", "Content-Type": "application/json"}))
    b.close()
