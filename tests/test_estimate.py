# -*- coding: utf-8 -*-
"""預估時間依模型分別計算（2026-12-06 B2）。"""
import os, sys, tempfile, types, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import local_server as ls  # noqa: E402

KEY = "0123456789abcdef0123456789abcdef"  # 測試用假 Key


def studio(**cfg):
    s = ls.Studio.__new__(ls.Studio)
    s.cfg = ls.Config(tempfile.mkdtemp(prefix="tc_est_"))
    s.cfg.update(cfg)
    s.machine = None
    s.usage = {}
    return s


class EstimateTest(unittest.TestCase):
    def test_moody_global_is_fast(self):
        b = studio(gpu_mode="T4", model="moody_g", civitai_key=KEY).est_base()
        self.assertEqual(b["dl_secs"], 90)
        # 開機 30＋安裝與啟動 90＋下載 90＋第一張多 60
        self.assertEqual(b["setup_secs"], 270)

    def test_slow_civitai_models(self):
        self.assertEqual(studio(gpu_mode="T4", model="moody", civitai_key=KEY).est_base()["dl_secs"], 750)
        self.assertEqual(studio(gpu_mode="T4", model="moody_xhs", civitai_key=KEY).est_base()["dl_secs"], 1080)

    def test_auto_resolves_model(self):
        self.assertEqual(studio(gpu_mode="T4", model="auto", civitai_key=KEY).est_base()["model"], "moody_g")
        self.assertEqual(studio(gpu_mode="T4", model="auto").est_base()["model"], "zit")
        b = studio(gpu_mode="L4", model="auto").est_base()
        self.assertEqual((b["model"], b["per_image"]), ("h3", 15))

    def test_measured_value_wins(self):
        b = studio(gpu_mode="T4", model="moody", civitai_key=KEY, dl_measured={"moody": 420}).est_base()
        self.assertEqual(b["dl_secs"], 420)

    def test_custom_model_guess(self):
        civ = {"key": "c1", "label": "x", "url": "https://civitai.com/api/download/models/1"}
        hf = {"key": "c2", "label": "y", "url": "https://huggingface.co/a/b/resolve/main/m.safetensors"}
        s = studio(gpu_mode="T4", custom_models=[civ, hf], civitai_key=KEY)
        self.assertEqual(s.dl_secs("c1"), 600)
        self.assertEqual(s.dl_secs("c2"), 180)

    def test_remove_custom_clears_measured(self):
        civ = {"key": "c1", "label": "x", "url": "https://civitai.com/api/download/models/1"}
        s = studio(gpu_mode="T4", model="c1", custom_models=[civ], dl_measured={"c1": 920, "moody_g": 97})
        ls.remove_custom_model(s, "c1")
        self.assertEqual(s.cfg.get("dl_measured"), {"moody_g": 97})
        self.assertEqual(s.cfg.get("model"), "auto")

    def test_same_model_on_running_machine_no_setup(self):
        s = studio(gpu_mode="T4", model="moody_g", civitai_key=KEY)
        s.machine = {"gpu": "T4", "model": "moody_g", "choice": "moody_g", "family": "zit"}
        b = s.est_base()
        self.assertEqual((b["setup_secs"], b["includes_setup"]), (0, False))

    def test_switch_model_on_running_machine(self):
        s = studio(gpu_mode="T4", model="moody", civitai_key=KEY)
        s.machine = {"gpu": "T4", "model": "moody_g", "choice": "moody_g", "family": "zit"}
        # 不用開機與安裝：重新啟動 30＋下載 750＋第一張多 60
        self.assertEqual(s.est_base()["setup_secs"], 840)


if __name__ == "__main__":
    unittest.main()
