"""模擬模式驗證相簿刪除；另外單獨測 recycle()（會在資源回收筒留下一個測試檔）。用法：python -I tests/ui/del_check.py <埠> <暫存測試檔路徑>"""
import json, os, sys, time, urllib.request
from playwright.sync_api import sync_playwright

B = f"http://127.0.0.1:{sys.argv[1]}"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "app"))
sys.stdout.reconfigure(encoding="utf-8")


def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(B + path, data=data, headers={"X-TC": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=30).read().decode("utf-8"))


# 1. recycle() 單獨測（真的移到資源回收筒）
import local_server  # noqa: E402
t = sys.argv[2]
with open(t, "w") as f:
    f.write("x")
local_server.recycle(t)
print("recycle 後檔案還在：", os.path.exists(t))

# 2. 網頁刪除
api("/api/settings", {"save_drive": False})
api("/api/jobs", {"text": "25 歲韓國女性，白色針織上衣，寫真攝影", "count": 3, "aspect": "2:3"})
tt = time.time()
while time.time() - tt < 120:
    s = api("/api/status")
    if s["image_count"] >= 3 and s["phase"] == "ready":
        break
    time.sleep(0.5)
with sync_playwright() as p:
    b = p.chromium.launch(channel="chromium", headless=True, args=["--use-angle=d3d11", "--ignore-gpu-blocklist"])
    pg = b.new_page(viewport={"width": 1320, "height": 980})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("dialog", lambda d: d.accept())
    pg.goto(B + "/")
    pg.wait_for_timeout(2500)
    before = api("/api/images")["images"]
    target = before[0]
    full = os.path.join(api("/api/status")["out_dir"], target["file"])
    print("刪除前：", len(before), "張，檔案存在", os.path.exists(full))
    pg.click(".tile .acts button.del >> nth=0")
    pg.wait_for_timeout(2500)
    after = api("/api/images")["images"]
    print("刪除後：", len(after), "張，檔案存在", os.path.exists(full), "，畫面張數", pg.locator(".tile").count())
    print("提示：", pg.inner_text("#toast"))
    try:
        api("/api/images/delete", {"ids": ["../../etc"]})
    except urllib.error.HTTPError as e:
        print("錯誤代號 →", e.code)
    try:
        api("/api/images/delete", {"ids": [target["id"]]})
    except urllib.error.HTTPError as e:
        print("重複刪 →", e.code, json.loads(e.read().decode("utf-8"))["error"])
    print("網頁錯誤：", errs or "無")
    b.close()
api("/api/quit", {"force": True})
