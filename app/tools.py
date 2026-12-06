# -*- coding: utf-8 -*-
"""安裝程式用的小工具。

    python -I app/tools.py save-key      從環境變數 TC_KEY 讀 Civitai Key 存進設定（不從命令列參數傳，避免留在程序清單）
    python -I app/tools.py has-key       印出 yes 或 no
    python -I app/tools.py make-icon     產生 app/icon.ico（需要 Pillow）
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "TianCaiColab")
CONFIG = os.path.join(DATA, "config.json")


def load():
    try:
        return json.load(open(CONFIG, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_key():
    key = os.environ.get("TC_KEY", "").strip()
    if not key:
        print("沒有收到 Key，未變更")
        return
    os.makedirs(DATA, exist_ok=True)
    cfg = load()
    cfg["civitai_key"] = key
    tmp = CONFIG + ".tmp"
    json.dump(cfg, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG)
    print(f"已儲存 Civitai Key（結尾 {key[-4:]}）")


def make_icon():
    from PIL import Image, ImageDraw, ImageFont
    out = os.path.join(HERE, "icon.ico")
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    logo = os.path.join(HERE, "logo.png")
    if os.path.exists(logo):
        # 有正式 Logo 就用它（2026-12-06 換成新版「寫真產圖機」Logo）
        Image.open(logo).convert("RGBA").resize((256, 256), Image.LANCZOS).save(out, sizes=sizes)
        print(out)
        return
    size = 256
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, size - 8, size - 8), radius=48, fill=(74, 144, 226, 255))
    font = None
    for f in ("msjhbd.ttc", "msjh.ttc", "msyh.ttc"):
        try:
            font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", f), 168)
            break
        except OSError:
            continue
    text = "天"
    if font is None:
        font, text = ImageFont.load_default(), "TC"
    box = d.textbbox((0, 0), text, font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((size - w) / 2 - box[0], (size - h) / 2 - box[1]), text, font=font, fill=(255, 255, 255, 255))
    out = os.path.join(HERE, "icon.ico")
    im.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(out)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "save-key":
        save_key()
    elif cmd == "has-key":
        print("yes" if load().get("civitai_key") else "no")
    elif cmd == "make-icon":
        make_icon()
    else:
        print(__doc__)
