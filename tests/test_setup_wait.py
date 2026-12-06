# -*- coding: utf-8 -*-
"""worker.setup_wait()：跟著背景建置的輸出檔逐行轉印（2026-12-06 B3）。在 Windows 上用假的程序狀態測。"""
import io, os, sys, tempfile, threading, time, unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "vm"))
import worker  # noqa: E402


class SetupWaitTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tc_sw_")
        self.out = os.path.join(self.dir, "setup.out")
        self.alive = True
        self.orig = (worker.SETUP_OUT, worker._bg_pid, worker._pid_alive)
        worker.SETUP_OUT = self.out
        worker._bg_pid = lambda: 12345
        worker._pid_alive = lambda pid: self.alive

    def tearDown(self):
        worker.SETUP_OUT, worker._bg_pid, worker._pid_alive = self.orig

    def run_wait(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            worker.setup_wait()
        return buf.getvalue().splitlines()

    def test_forwards_lines_and_stops_at_result(self):
        def writer():
            with open(self.out, "wb") as f:
                f.write("STAGE=install|安裝\nLOG=下載中：模".encode("utf-8"))
                f.flush()
                time.sleep(1.5)  # 半行先寫一半，setup_wait 不可以把它拆成兩行
                f.write("型\nRESULT_JSON={\"model\": \"zit\"}\nLOG=之後的不要\n".encode("utf-8"))
        open(self.out, "wb").close()
        t = threading.Thread(target=writer)
        t.start()
        lines = self.run_wait()
        t.join()
        self.assertEqual(lines, ["STAGE=install|安裝", "LOG=下載中：模型", 'RESULT_JSON={"model": "zit"}'])

    def test_process_died_without_result(self):
        with open(self.out, "wb") as f:
            f.write("LOG=開始\n".encode("utf-8"))
        self.alive = False
        lines = self.run_wait()
        self.assertEqual(lines[0], "LOG=開始")
        self.assertTrue(lines[-1].startswith("STEP_FAILED="), lines)

    def test_last_line_without_newline_after_exit(self):
        with open(self.out, "wb") as f:
            f.write("STEP_FAILED=下載失敗".encode("utf-8"))
        self.alive = False
        self.assertEqual(self.run_wait(), ["STEP_FAILED=下載失敗"])


if __name__ == "__main__":
    unittest.main()
