"""模擬「同意了但第一次掛載失敗」：按我已允許後應自動重試並接上。用法：python -I drive_once_check.py <埠>"""
import json, sys, time, urllib.request

B = f"http://127.0.0.1:{sys.argv[1]}"
sys.stdout.reconfigure(encoding="utf-8")


def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(B + path, data=data, headers={"X-TC": "1", "Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=30).read().decode("utf-8"))


def wait(cond, secs=120):
    t = time.time()
    while time.time() - t < secs:
        s = api("/api/status")
        if cond(s):
            return s
        time.sleep(0.2)
    raise SystemExit("逾時：" + json.dumps(api("/api/status")["drive"], ensure_ascii=False))


api("/api/jobs", {"text": "25 歲韓國女性，白色針織上衣，寫真攝影", "count": 1, "aspect": "2:3"})
wait(lambda s: s["drive"]["state"] == "auth")
api("/api/drive/continue", {})
states = []
t = time.time()
while time.time() - t < 60:
    s = api("/api/status")
    if not states or states[-1] != s["drive"]["state"]:
        states.append(s["drive"]["state"])
    if s["drive"]["state"] in ("ok", "failed"):
        break
    time.sleep(0.2)
print("雲端硬碟狀態變化：", " → ".join(states))
print("紀錄：", [l["text"] for l in s["logs"] if "雲端硬碟" in l["text"]][-3:])
s = wait(lambda s: s["phase"] == "ready", 120)
print("產圖完成，machine.drive =", s["machine"]["drive"])
api("/api/quit", {"force": True})
