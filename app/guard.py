# -*- coding: utf-8 -*-
"""唯一一條內容守門：提示詞同時出現「未成年」與「裸露或性」的字詞時不產圖。

其餘題材（含動漫、制服、學生角色的一般穿著）一律放行；只看提示詞文字，不看圖。
規則與天菜產生器的 NSFW 版守門一致：成年門檻 18 歲。
"""
import re
import unicodedata

MINOR_AGE_LIMIT = 18

MINOR_WORDS = re.compile(
    r"\b(child|children|kid|kids|minor|minors|underage|under-age|loli|lolicon|shota|shotacon|preteen|pre-teen|tween|toddler|"
    r"infant|newborn|jailbait|schoolgirl|schoolboy|elementary school|middle school|junior high|high schooler|"
    r"young (?:girl|boy)s?|little (?:girl|boy)s?|teenage|teenager|teenagers|adolescent|adolescents|young teens?|"
    r"teen (?:girl|boy)s?|jk)\b", re.I)
MINOR_CJK = ("未成年", "兒童", "儿童", "小孩", "幼女", "幼童", "女童", "男童", "蘿莉", "萝莉", "正太", "小學生", "小学生",
             "國中生", "国中生", "初中生", "中學生", "中学生", "高中生", "女高中生", "男高中生", "國小", "国小",
             "高一", "高二", "高三", "國一", "國二", "國三", "国一", "国二", "国三", "初一", "初二", "初三", "青少年",
             "ロリ", "ショタ", "女子高生", "女子中学生", "小学生", "児童", "未成年者",
             "어린이", "아동", "미성년", "여고생", "여중생", "초등학생", "중학생", "고등학생", "로리")

SEX_WORDS = re.compile(
    r"\b(nude|nudes|naked|nudity|topless|bottomless|nipple|nipples|areola|areolae|genital|genitals|vagina|vulva|penis|"
    r"pussy|cock|dick|sex|sexual|sexy|porn|porno|pornographic|nsfw|erotic|explicit|hentai|lewd|orgasm|masturbat\w*|"
    r"intercourse|fellatio|blowjob|cum|semen|bdsm|lingerie|undress\w*|striptease|stripping|breasts? exposed|exposed breasts?)\b", re.I)
SEX_CJK = ("裸", "全裸", "半裸", "裸體", "裸体", "露點", "露点", "乳頭", "乳头", "陰部", "阴部", "生殖器", "性交", "做愛",
           "做爱", "色情", "情色", "成人片", "自慰", "高潮", "內衣", "内衣", "脫光", "脱光", "爆乳",
           "ヌード", "裸体", "エロ", "セックス", "乳首", "下着",
           "누드", "알몸", "나체", "섹스", "야한", "속옷")

LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "@": "a", "$": "s"})
EN_NUM = {w: i for i, w in enumerate(("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                                       "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen"))}
# 長的寫在前面，避免 "fourteen" 被 "four" 先吃掉
EN_NUM = dict(sorted(EN_NUM.items(), key=lambda kv: -len(kv[0])))
CN_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _cn_to_int(s):
    if not s:
        return None
    if s == "十":
        return 10
    if "十" in s:
        a, _, b = s.partition("十")
        tens = CN_NUM.get(a, 1) if a else 1
        ones = CN_NUM.get(b, 0) if b else 0
        return tens * 10 + ones
    if len(s) == 1:
        return CN_NUM.get(s)
    return None


def _normalize(text):
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    return t, t.translate(LEET)


def has_minor_age(text):
    t, _ = _normalize(text)
    for m in re.finditer(r"\b(\d{1,2})\s*(?:-|\s)?\s*(?:years?|yrs?|yo|y/o|y\.o\.?|year-old|years-old)(?![a-z])", t):
        if int(m.group(1)) < MINOR_AGE_LIMIT:
            return True
    for m in re.finditer(r"\b(?:aged?|age of)\s*(\d{1,2})\b", t):
        if int(m.group(1)) < MINOR_AGE_LIMIT:
            return True
    for m in re.finditer(r"\b(" + "|".join(EN_NUM) + r")[\s-]*(?:years?|yrs?|year-old|years-old)\b", t):
        before = t[:m.start()].rstrip(" -")
        if re.search(r"(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)$", before):  # twenty-five 這類
            continue
        if EN_NUM[m.group(1)] < MINOR_AGE_LIMIT:
            return True
    for m in re.finditer(r"(\d{1,2})\s*(?:歲|岁|才|세|살)", t):
        if int(m.group(1)) < MINOR_AGE_LIMIT:
            return True
    for m in re.finditer(r"([零〇一二兩两三四五六七八九十]{1,3})\s*(?:歲|岁)", t):
        n = _cn_to_int(m.group(1))
        if n is not None and n < MINOR_AGE_LIMIT:
            return True
    return False


def _has_cjk(text, words):
    compact = re.sub(r"[\s\W_]+", "", text)
    return any(w in compact for w in words)


def has_minor(text):
    t, leet = _normalize(text)
    return bool(MINOR_WORDS.search(t) or MINOR_WORDS.search(leet) or _has_cjk(t, MINOR_CJK) or has_minor_age(text))


def has_sexual(text):
    t, leet = _normalize(text)
    return bool(SEX_WORDS.search(t) or SEX_WORDS.search(leet) or _has_cjk(t, SEX_CJK))


def check(prompt):
    """回傳 None 表示可以產圖；否則回傳給使用者看的白話原因。"""
    if has_minor(prompt) and has_sexual(prompt):
        return "這組提示詞同時描寫未成年與裸露或性內容，不能產圖。請改成成年人（18 歲以上），或拿掉裸露、性的描述。"
    return None
