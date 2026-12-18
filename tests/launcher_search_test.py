"""Ranking, usage memory, calculator and web addresses."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "apps", "launcher"))

from heaplauncher import calculator, ranking, usage, web  # noqa: E402


class Ranking(unittest.TestCase):
    def test_order_of_match_kinds(self):
        exact = ranking.title_score("files", "Files")
        prefix = ranking.title_score("fil", "Files")
        word = ranking.title_score("writer", "LibreOffice Writer")
        inside = ranking.title_score("ffic", "LibreOffice Writer")
        self.assertGreater(exact, prefix)
        self.assertGreater(prefix, word)
        self.assertGreater(word, inside)
        self.assertIsNone(ranking.title_score("zzz", "Files"))

    def test_word_initials_and_camel_case(self):
        self.assertIsNotNone(ranking.title_score("vsc", "Visual Studio Code"))
        self.assertGreaterEqual(ranking.title_score("office", "LibreOffice"), 70)
        self.assertGreaterEqual(ranking.title_score("vis cod", "Visual Studio Code"), 70)
        self.assertGreaterEqual(ranking.title_score("whatsapp", "WhatsApp"), 98)

    def test_punctuation_and_accents(self):
        self.assertGreaterEqual(ranking.title_score("wifi", "Wi-Fi"), 98)
        self.assertEqual(ranking.title_score("stiri", "Știri"), 100)

    def test_one_letter_only_matches_starts(self):
        self.assertIsNone(ranking.title_score("i", "Files"))
        self.assertIsNotNone(ranking.title_score("f", "Files"))

    def test_keywords_count_for_less(self):
        by_name = ranking.score("term", "Terminal", [])
        by_keyword = ranking.score("term", "Ptyxis", ["terminal"])
        self.assertGreater(by_name, by_keyword)
        self.assertGreaterEqual(by_keyword, 40)


class UsageMemory(unittest.TestCase):
    def test_boost_grows_fades_and_persists(self):
        now = [1_000_000.0]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "state", "usage.json")
            memory = usage.Usage(path, clock=lambda: now[0])
            self.assertEqual(memory.boost("app:a"), 0)
            memory.record("app:a")
            once = memory.boost("app:a")
            memory.record("app:a")
            self.assertGreater(memory.boost("app:a"), once)
            memory.record("app:b")
            self.assertEqual(memory.top(5), ["app:a", "app:b"])
            again = usage.Usage(path, clock=lambda: now[0])
            self.assertEqual(again.top(5), ["app:a", "app:b"])
            now[0] += 200 * 24 * 3600
            self.assertEqual(again.boost("app:a"), 0)

    def test_broken_file_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "usage.json")
            for text in ("not json", "[1, 2]", '{"a": 5}'):
                with open(path, "w") as f:
                    f.write(text)
                self.assertEqual(usage.Usage(path).items, {})


class Calculator(unittest.TestCase):
    def answer(self, text):
        return calculator.calculate(text)[0]

    def test_sums(self):
        for text, expected in {
            "2+2": "4", "2 + 3 * 4": "14", "(2+3)*4": "20", "10/4": "2.5", "2^10": "1024",
            "2**3": "8", "-2^2": "-4", "0.1+0.2": "0.3", "3x4": "12", "3 × 4": "12",
            "10 % 3": "1", "10 mod 3": "1", "15% of 200": "30", "200 + 10%": "220",
            "200 - 25%": "150", "sqrt(16)": "4", "sqrt(16": "4", "5!": "120",
            "2(3+1)": "8", "pi*2": "6.28318530718", "sin(180)+1": "1", "max(1, 9)+1": "10",
            "round(10/3, 2)": "3.33", "=42": "42", "log2(8)": "3", "7*6=": "42",
            "123456789*987654321": "121932631112635269",
        }.items():
            with self.subTest(text):
                got = self.answer(text)
                if text == "123456789*987654321":
                    self.assertTrue(got.startswith("1.2193263111"), got)
                else:
                    self.assertEqual(got, expected)

    def test_things_that_are_not_sums(self):
        for text in ("2024", "firefox", "report-2", "2024-12-01", "192.168.1.1", "e-mail 2",
                     "3d printer", "photo (2)", "", "=", "+", "2+"):
            with self.subTest(text):
                self.assertEqual(calculator.calculate(text), (None, None))

    def test_problems_are_explained_and_bounded(self):
        self.assertEqual(calculator.calculate("1/0"), (None, "cannot divide by zero"))
        for text in ("9^9^9", "2^100000", "170!*170!*170!*170!*170!", "999.0^999",
                     "sqrt(-1)", "(-8)^(1/3)", "200!"):
            with self.subTest(text):
                answer, problem = calculator.calculate(text)
                self.assertIsNone(answer)
                self.assertTrue(problem)
        self.assertEqual(calculator.calculate("(" * 500 + "1+1"), (None, None))

    def test_code_is_never_run(self):
        for text in ("__import__('os')+1", "open(1)+1", "1;2+3", "().__class__+1"):
            with self.subTest(text):
                self.assertIsNone(calculator.calculate(text)[0])


class Web(unittest.TestCase):
    def test_search_address_is_encoded(self):
        self.assertEqual(web.search_url("a & b=c #d/e ț"),
                         "https://www.google.com/search?q=a+%26+b%3Dc+%23d%2Fe+%C8%9B")

    def test_addresses(self):
        self.assertEqual(web.detect_url("https://x.org/a?b=1"), ("https://x.org/a?b=1", True))
        self.assertEqual(web.detect_url("www.example.com"), ("https://www.example.com", True))
        self.assertEqual(web.detect_url("example.org"), ("https://example.org", False))
        self.assertEqual(web.detect_url("example.org/x"), ("https://example.org/x", False))
        self.assertEqual(web.detect_url("localhost:3000"), ("http://localhost:3000", True))
        self.assertEqual(web.detect_url("192.168.1.10"), ("http://192.168.1.10", True))

    def test_not_addresses(self):
        for text in ("main.py", "notes.md", "report.pdf", "photo.zip", "3.14", "hello",
                     "two words.com", "me@example.com", "999.1.1.1", "a..com"):
            with self.subTest(text):
                self.assertIsNone(web.detect_url(text))


if __name__ == "__main__":
    unittest.main()
