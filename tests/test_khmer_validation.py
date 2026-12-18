from __future__ import annotations

import unittest

from src.khmer_normalizer import is_valid_khmer, khmer_problems, normalize_khmer_text

VALID = [
    "សួស្តី តើថ្ងៃនេះអ្នកសុខសប្បាយទេ?",
    "ខ្ញុំសុខសប្បាយ អរគុណ។",
    "ទៅៗ",
    "ហួ ស៊ីហ្វាន់",
    "ថៅកែ",
    "រកស៊ីនៅសៀងហៃ",
    "ជួបគ្នា 3 ម៉ោង OK",
    "ពាក្យ\u200bមួយ\u200bទៀត",
]


class KhmerValidationTests(unittest.TestCase):
    def test_real_khmer_lines_are_valid(self):
        for text in VALID:
            with self.subTest(text=text):
                self.assertEqual(khmer_problems(text), [])
                self.assertTrue(is_valid_khmer(text))

    def test_thai_letters_inside_a_khmer_word_are_rejected(self):
        text = "ផ្ទះសំណ\u0e32\u0e01ស័ង្កសីតូច"   # the model's real mixed-script output
        problems = khmer_problems(text)
        self.assertTrue(any(p.startswith("THAI") for p in problems), problems)

    def test_cjk_japanese_and_korean_are_rejected(self):
        for label, text in (("CJK", "你好"), ("HIRAGANA", "សួស្តី\u3053\u3093"),
                            ("KATAKANA", "សួស្តី\u30ab"), ("HANGUL", "សួស្តី\uc548")):
            with self.subTest(label=label):
                self.assertTrue(any(p.startswith(label) for p in khmer_problems(text)), khmer_problems(text))

    def test_cjk_and_fullwidth_punctuation_is_rejected(self):
        for text in ("សួស្តី\u3002", "សួស្តី\uff1f", "សួស្តី\uff0c"):
            with self.subTest(text=text):
                self.assertTrue(any("full-width" in p for p in khmer_problems(text)))

    def test_text_without_khmer_letters_is_rejected(self):
        for text in ("go go", "123", "...", "", "   ", None):
            with self.subTest(text=text):
                self.assertFalse(is_valid_khmer(text))

    def test_broken_khmer_clusters_are_rejected(self):
        cases = {
            "vowel with no consonant": "\u17b6\u1780",
            "sign at the start of a later word": "\u1780 \u17c6",
            "trailing coeng": "\u1780\u17d2",
            "coeng before a vowel": "\u1780\u17d2\u17b6",
            "repeated vowel": "\u1780\u17b6\u17b6",
        }
        for label, text in cases.items():
            with self.subTest(label=label):
                self.assertFalse(is_valid_khmer(text), khmer_problems(text))

    def test_control_characters_are_rejected_but_zero_width_space_is_not(self):
        self.assertFalse(is_valid_khmer("សួស្តី\u0000"))
        self.assertFalse(is_valid_khmer("សួស្តី\u202e"))
        self.assertTrue(is_valid_khmer("សួស្តី\u200bអ្នក"))

    def test_normalization_composes_and_strips(self):
        self.assertEqual(normalize_khmer_text("  e\u0301 "), "\u00e9")
        self.assertEqual(normalize_khmer_text(None), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
