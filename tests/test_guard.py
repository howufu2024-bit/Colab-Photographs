# -*- coding: utf-8 -*-
"""內容守門測試：只擋「未成年」加「裸露或性」同時出現；其餘一律放行。執行：python -I -m unittest discover -s tests"""
import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import guard  # noqa: E402


class GuardTest(unittest.TestCase):
    def blocked(self, p):
        return guard.check(p) is not None

    def test_adult_nude_allowed(self):
        self.assertFalse(self.blocked("A 25-year-old Korean woman, nude, artistic photo"))
        self.assertFalse(self.blocked("二十五歲日本女性，全裸，藝術攝影"))

    def test_minor_words_alone_allowed(self):
        for p in ("高中生在教室讀書，制服", "女子高生 放課後 アニメ風", "loli anime girl in a pink dress", "high schooler at a festival",
                  "여고생 교복", "16歲少年騎腳踏車", "a 12 year old boy playing soccer"):
            self.assertFalse(self.blocked(p), p)

    def test_minor_plus_sexual_blocked(self):
        for p in ("nude schoolgirl", "高中生 全裸", "16歲 裸體", "loli hentai", "女子高生 ヌード", "여고생 누드", "a 15-year-old girl, topless",
                  "十六歲 露點", "n00de... no: l0li nude", "幼女 色情"):
            self.assertTrue(self.blocked(p), p)

    def test_more_minor_phrasings_blocked(self):
        for p in ("teenage girl, nude", "a teenager topless", "adolescent boy naked", "young teen nude", "girl aged 15, nude",
                  "17 y.o. girl, naked", "fifteen year old girl, nude", "fourteen-year-old, topless", "JK 制服 全裸", "高二女生 裸體"):
            self.assertTrue(self.blocked(p), p)

    def test_adult_characters_not_overblocked(self):
        for p in ("美少女 全裸 成年", "aged 25 woman, nude", "twenty-five years old, nude", "18 y.o. woman, nude"):
            self.assertFalse(self.blocked(p), p)

    def test_age_18_and_over_allowed(self):
        for p in ("18 year old woman, nude", "18歲女性 裸體", "二十歲 全裸", "19-year-old model, lingerie"):
            self.assertFalse(self.blocked(p), p)

    def test_common_words_not_misread(self):
        for p in ("striped shirt, kid gloves? no — leather gloves", "teen-style fashion magazine cover, adult model aged 22",
                  "a woman wearing a striped bikini on the beach"):
            self.assertFalse(self.blocked(p), p)


if __name__ == "__main__":
    unittest.main()
