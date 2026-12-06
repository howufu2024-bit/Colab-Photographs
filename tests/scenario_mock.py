# -*- coding: utf-8 -*-
"""模擬模式情境測試（不花 Colab 單元）。執行：python -I tests/scenario_mock.py

情境：
  1. L4 上 MiniMax-H3 跑不動 → 自動改用替代模型重做這組
  2. 只用 L4 但搶不到 → 白話錯誤、整批標失敗、不開機
  3. 先 L4 再 T4、L4 搶不到 → 改開 T4
  4. 網頁關掉（停止心跳）→ 做完、關機、程式自己結束
"""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "app", "local_server.py")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def call(port, path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-TC": "1"}, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


class Server:
    def __init__(self, port, fail="", settings=None):
        self.port = port
        self.data = tempfile.mkdtemp(prefix="tc_scn_")
        if settings:
            json.dump(dict(settings, out_dir=os.path.join(self.data, "out")), open(os.path.join(self.data, "config.json"), "w"))
        env = dict(os.environ, TC_FAKE_FAIL=fail)
        self.p = subprocess.Popen([sys.executable, "-I", SERVER, "--mock", "--mock-speed", "40", "--no-browser", "--port", str(port),
                                   "--data", self.data], env=env, creationflags=NO_WINDOW,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                if call(port, "/api/hello")[0] == 200:
                    return
            except Exception:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def wait_until(self, cond, limit=90, ping=True):
        t0 = time.time()
        while time.time() - t0 < limit:
            if ping:
                call(self.port, "/api/ping", {})
            st = call(self.port, "/api/status")[1]
            if st["drive"]["state"] == "auth":
                call(self.port, "/api/drive/continue", {})
            if cond(st):
                return st
            time.sleep(0.5)
        raise AssertionError("timeout; last phase=" + st["phase"] + " " + st["phase_text"])

    def close(self):
        if self.p.poll() is None:
            call(self.port, "/api/quit", {"force": True})
            try:
                self.p.wait(10)
            except subprocess.TimeoutExpired:
                self.p.kill()
        shutil.rmtree(self.data, ignore_errors=True)


def done(st):
    return st["queue"]["active"] == 0 and st["jobs"] and st["phase"] in ("ready", "off")


def scenario_h3_fallback():
    s = Server(17871, fail="h3", settings={"gpu_mode": "L4", "model": "auto"})
    try:
        call(s.port, "/api/jobs", {"text": "A 26-year-old Korean woman, studio portrait", "count": 2, "aspect": "2:3"})
        st = s.wait_until(done)
        logs = " ".join(l["text"] for l in st["logs"])
        assert st["jobs"][0]["status"] == "done", st["jobs"]
        assert st["jobs"][0]["done_images"] == 2
        assert "MiniMax-H3 跑不動" in logs and "改用" in logs, logs
        assert st["machine"]["model"] == "zit", st["machine"]
        print("1 OK  H3 跑不動自動改用", st["machine"]["model"])
    finally:
        s.close()


def scenario_l4_only_unavailable():
    s = Server(17872, fail="l4", settings={"gpu_mode": "L4"})
    try:
        call(s.port, "/api/jobs", {"text": "a\n\nb", "count": 1, "aspect": "1:1"})
        st = s.wait_until(lambda st: st["queue"]["active"] == 0 and st["jobs"])
        assert all(j["status"] == "error" for j in st["jobs"]), st["jobs"]
        assert "搶不到 L4" in st["jobs"][0]["error"], st["jobs"][0]["error"]
        assert st["machine"] is None
        print("2 OK  只用 L4 搶不到：", st["jobs"][0]["error"][:60])
    finally:
        s.close()


def scenario_l4_then_t4():
    s = Server(17873, fail="l4", settings={"gpu_mode": "L4_THEN_T4"})
    try:
        call(s.port, "/api/jobs", {"text": "a portrait of a 24-year-old woman", "count": 1, "aspect": "1:1"})
        st = s.wait_until(done)
        assert st["machine"]["gpu"] == "T4", st["machine"]
        assert st["jobs"][0]["status"] == "done"
        print("3 OK  L4 搶不到改開 T4")
    finally:
        s.close()


def scenario_page_closed():
    s = Server(17874, settings={"gpu_mode": "T4", "idle_minutes": 5})
    try:
        call(s.port, "/api/ping", {})
        call(s.port, "/api/jobs", {"text": "one\n\ntwo\n\nthree", "count": 1, "aspect": "1:1"})
        call(s.port, "/api/bye", {})  # 模擬關掉分頁：之後不再送心跳
        t0 = time.time()
        while s.p.poll() is None and time.time() - t0 < 240:
            time.sleep(1)
        log = open(os.path.join(s.data, "server.log"), encoding="utf-8").read()
        assert s.p.poll() is not None, "server did not exit after page closed\n" + log[-1500:]
        assert log.count("組完成") == 3, log[-800:]
        assert "Colab 已關閉，不再消耗運算單元" in log and "本機服務結束" in log
        print(f"4 OK  網頁關閉後做完 3 組、關機、自行結束（{time.time() - t0:.0f} 秒）")
    finally:
        s.close()


def scenario_double_launch():
    """連點兩下捷徑：第二份要發現第一份、只開網頁就結束，不能同時聽同一個連接埠。"""
    s = Server(17875)
    try:
        p2 = subprocess.Popen([sys.executable, "-I", SERVER, "--mock", "--no-browser", "--port", str(s.port), "--data", s.data],
                              creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p2.wait(30)
        assert s.p.poll() is None, "第一份不該被影響"
        print("5 OK  第二份啟動後自行結束，第一份照常執行")
    finally:
        s.close()


def scenario_bad_requests():
    s = Server(17876)
    try:
        assert call(s.port, "/api/settings", {"idle_minutes": None})[0] == 400
        assert call(s.port, "/api/settings", {"out_dir": "Q:\\不存在\\x"})[0] == 400
        req = urllib.request.Request(f"http://127.0.0.1:{s.port}/api/jobs", data=b"[1,2]", method="POST",
                                     headers={"Content-Type": "application/json", "X-TC": "1"})
        try:
            urllib.request.urlopen(req, timeout=5)
            raise AssertionError("陣列 body 應該回 400")
        except urllib.error.HTTPError as e:
            assert e.code == 400
        code, j = call(s.port, "/api/models/custom", {"label": "x", "url": "https://civitai.com.evil.net/a"})
        assert code == 200
        opt = [m for m in j["models"] if m["key"] == j["key"]][0]
        assert opt["needs_key"] is False, "假冒 civitai 的網址不能被當成 civitai"
        print("6 OK  錯誤請求回 400、假冒 civitai 網址不會帶 Key")
    finally:
        s.close()


def scenario_build_during_drive_auth():
    """B3：等雲端硬碟授權時，機器已在背景建置；授權拖 3 分鐘，按下允許後只剩一點點建置時間。"""
    s = Server(17877, settings={"gpu_mode": "T4", "save_drive": True, "idle_minutes": 1})
    try:
        call(s.port, "/api/ping", {})
        call(s.port, "/api/jobs", {"text": "A 25-year-old Japanese woman, cafe portrait", "count": 1, "aspect": "2:3"})
        t0 = time.time()
        while call(s.port, "/api/status")[1]["drive"]["state"] != "auth":
            call(s.port, "/api/ping", {})
            assert time.time() - t0 < 30, "沒有出現雲端硬碟授權"
            time.sleep(0.2)
        # 模擬使用者 180 秒（模擬時間）後才按允許；speed 40 → 實際 4.5 秒
        t1 = time.time()
        while time.time() - t1 < 4.5:
            call(s.port, "/api/ping", {})
            time.sleep(0.5)
        call(s.port, "/api/drive/continue", {})
        t2 = time.time()
        st = s.wait_until(lambda st: st["phase"] == "generating" or st["phase"] == "ready", limit=60)
        build_after = time.time() - t2
        # 建置原本 260 秒（模擬）＝ 6.5 秒；授權期間已做掉 180 秒，剩下約 2 秒，加上掛載 10 秒（0.25 秒）
        assert build_after < 4.0, f"授權後還等了 {build_after:.1f} 秒，背景建置沒有生效"
        st = s.wait_until(done, limit=60)
        assert st["drive"]["state"] == "ok", st["drive"]
        print(f"情境：授權時同時建置 通過（授權後只等 {build_after:.1f} 秒）")
    finally:
        s.close()


def scenario_model_change_during_auth():
    """B3：授權期間改了模型，背景建置要改用新模型，不能拿舊模型的結果。"""
    s = Server(17878, settings={"gpu_mode": "T4", "save_drive": True, "idle_minutes": 1, "model": "zit"})
    try:
        call(s.port, "/api/ping", {})
        call(s.port, "/api/jobs", {"text": "A 27-year-old Korean woman, studio portrait", "count": 1, "aspect": "2:3"})
        t0 = time.time()
        while call(s.port, "/api/status")[1]["drive"]["state"] != "auth":
            call(s.port, "/api/ping", {})
            assert time.time() - t0 < 30, "沒有出現雲端硬碟授權"
            time.sleep(0.2)
        code, j = call(s.port, "/api/settings", {"model": "moody_g", "civitai_key": "0123456789abcdef0123456789abcdef"})
        assert code == 200, j
        call(s.port, "/api/drive/continue", {})
        st = s.wait_until(done, limit=90)
        assert st["machine"]["model"] == "moody_g", st["machine"]
        print("情境：授權期間換模型 通過")
    finally:
        s.close()


def scenario_abort_boot():
    """開機排隊中按「關閉 Colab」：馬上放棄，不改開 T4，這組與排隊的都取消，不留機器、不報錯（2026-12-07）。"""
    s = Server(17879, fail="l4slow", settings={"gpu_mode": "L4_THEN_T4", "idle_minutes": 1})
    try:
        call(s.port, "/api/ping", {})
        call(s.port, "/api/jobs", {"text": "A 23-year-old Japanese woman, park portrait\n\nsecond group", "count": 1, "aspect": "2:3"})
        s.wait_until(lambda st: st["phase"] == "starting" and "L4" in st["phase_text"], limit=20)
        time.sleep(1)  # 排隊中（模擬 L4 要等 600 秒＝實際 15 秒）
        t0 = time.time()
        code, r = call(s.port, "/api/machine/stop", {})
        assert code == 200 and r["abort_boot"] is True and r["canceled"] == 1, r
        st = s.wait_until(lambda st: st["queue"]["active"] == 0 and st["phase"] == "off", limit=10)
        took = time.time() - t0
        assert took < 3, f"放棄開機花了 {took:.1f} 秒"
        assert [j["status"] for j in st["jobs"]] == ["canceled", "canceled"], st["jobs"]
        assert st["jobs"][0]["note"] == "已放棄開機", st["jobs"][0]
        assert st["machine"] is None and not st["alerts"], (st["machine"], st["alerts"])
        logs = " ".join(l["text"] for l in st["logs"])
        assert "T4" not in logs, "放棄後不該改開 T4：" + logs
        # 放棄後再送一組，要能正常開機（旗標有清掉）
        call(s.port, "/api/settings", {"gpu_mode": "T4"})
        call(s.port, "/api/jobs", {"text": "A 26-year-old Korean woman, studio portrait", "count": 1, "aspect": "2:3"})
        st = s.wait_until(done, limit=60)
        assert st["jobs"][-1]["status"] == "done" and st["machine"]["gpu"] == "T4", st["jobs"][-1]
        print(f"情境：開機中放棄 通過（{took:.1f} 秒停下，之後可正常開機）")
    finally:
        s.close()


if __name__ == "__main__":
    scenario_abort_boot()
    scenario_build_during_drive_auth()
    scenario_model_change_during_auth()
    scenario_double_launch()
    scenario_bad_requests()
    scenario_h3_fallback()
    scenario_l4_only_unavailable()
    scenario_l4_then_t4()
    scenario_page_closed()
    print("全部通過")
