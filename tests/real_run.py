# -*- coding: utf-8 -*-
"""真機測試（會花 Colab 單元）：python -I tests/real_run.py --gpu T4 --model auto --text-file prompts.txt --count 1

以獨立資料夾啟動本機服務（不開瀏覽器、不存雲端硬碟、閒置 1 分鐘關機），送出提示詞，記錄每個階段的時間，
做完等自動關機，最後一定送「結束」並再確認沒有殘留的 tc- 機器。
"""
import argparse, json, os, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
COLAB = os.path.join(ROOT, ".venv", "Scripts", "colab.exe")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def call(port, path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-TC": "1"}, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gpu", default="T4")
    ap.add_argument("--model", default="auto")
    ap.add_argument("--text-file", required=True)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--aspect", default="2:3")
    ap.add_argument("--port", type=int, default=17890)
    ap.add_argument("--limit", type=int, default=1800)
    ap.add_argument("--data", default="")
    ap.add_argument("--floor", type=float, default=0, help="Colab 餘額低於這個數字就強制結束")
    a = ap.parse_args()
    data = a.data or tempfile.mkdtemp(prefix="tc_real_")
    os.makedirs(data, exist_ok=True)
    json.dump({"gpu_mode": a.gpu, "model": a.model, "idle_minutes": 1, "save_drive": False, "low_balance": 0,
               "out_dir": os.path.join(data, "out")}, open(os.path.join(data, "config.json"), "w", encoding="utf-8"))
    print("DATA", data, flush=True)
    p = subprocess.Popen([PY, "-I", os.path.join(ROOT, "app", "local_server.py"), "--no-browser", "--port", str(a.port), "--data", data],
                         creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    try:
        for _ in range(50):
            try:
                call(a.port, "/api/hello")
                break
            except Exception:
                time.sleep(0.3)
        text = open(a.text_file, encoding="utf-8").read()
        print("SUBMIT", call(a.port, "/api/jobs", {"text": text, "count": a.count, "aspect": a.aspect}), flush=True)
        last_phase, seen = None, 0
        while time.time() - t0 < a.limit:
            call(a.port, "/api/ping", {})
            st = call(a.port, "/api/status")[1]
            logs = call(a.port, "/api/log")[1]["logs"]
            for l in logs[seen:]:
                print(f"[{time.time() - t0:6.0f}s] {l['t'][11:]} {l['text']}", flush=True)
            seen = len(logs)
            if st["phase"] != last_phase:
                last_phase = st["phase"]
                print(f"PHASE {time.time() - t0:.0f}s {st['phase']} usage={st['usage'].get('balance')} rate={st['usage'].get('rate')}",
                      flush=True)
            if st["queue"]["active"] == 0 and st["jobs"] and st["machine"] is None and st["phase"] == "off":
                break
            bal = st["usage"].get("balance")
            if a.floor and bal is not None and bal < a.floor:
                print(f"BUDGET 餘額 {bal} 低於上限 {a.floor}，強制結束", flush=True)
                break
            time.sleep(3)
        st = call(a.port, "/api/status")[1]
        print("JOBS", json.dumps([{k: j[k] for k in ("status", "done_images", "elapsed", "error")} for j in st["jobs"]], ensure_ascii=False))
        print("IMAGES", json.dumps([(i["name"], i["model"], i["width"], i["height"], i["seed"]) for i in call(a.port, "/api/images")[1]["images"]]))
        call(a.port, "/api/usage/refresh", {})
        print("USAGE_END", call(a.port, "/api/status")[1]["usage"], "spent", st["session_spent"], flush=True)
    finally:
        try:
            call(a.port, "/api/quit", {"force": True})
            p.wait(180)
        except Exception:
            p.kill()
        env = dict(os.environ, PYTHONUTF8="1")
        out = subprocess.run([COLAB, "sessions"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                             creationflags=NO_WINDOW).stdout
        for line in out.splitlines():
            if line.startswith("[tc-"):
                name = line[1:line.index("]")]
                print("LEFTOVER -> stop", name, flush=True)
                subprocess.run([COLAB, "stop", "-s", name], capture_output=True, env=env, creationflags=NO_WINDOW)
        print("FINAL_SESSIONS", subprocess.run([COLAB, "sessions"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                               env=env, creationflags=NO_WINDOW).stdout.strip().splitlines()[-1:], flush=True)
        print(f"TOTAL {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
