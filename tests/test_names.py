"""이름 찾기: 영어, 한국어, 로마자, 별명, 띄어쓰기 차이, 없는 이름."""
import unittest

from agent import resources
from names import josa


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.names = resources("after")[1]

    def test_find(self):
        cases = [("Goblin", "Drama", "쓸쓸하고 찬란하神 - 도깨비"), ("도깨비", "Drama", "쓸쓸하고 찬란하神 - 도깨비"), ("My Mister", "Drama", "나의 아저씨"),
                 ("나의아저씨", "Drama", "나의 아저씨"), ("CLOY", "Drama", "사랑의 불시착"), ("Mr. Sunshine", "Drama", "미스터 션샤인"),
                 ("Kim Eun-sook", "Person", "김은숙"), ("kim eunsook", "Person", "김은숙"), ("Kim Eun Sook", "Person", "김은숙"),
                 ("IU", "Person", "이지은"), ("아이유", "Person", "이지은"), ("Gong Yoo", "Person", "공유")]
        for text, kind, want in cases:
            with self.subTest(text=text):
                self.assertIn(f"{kind}:{want}", self.names.find(text, [kind]))

    def test_unknown_name_is_not_guessed(self):
        for text, kind in [("Squid Game", "Drama"), ("Bong Joon-ho", "Person"), ("asdfqwer", "Drama"), ("", "Drama")]:
            with self.subTest(text=text):
                self.assertFalse(self.names.find(text, [kind]))

    def test_labels_exist_in_both_languages(self):
        for which in ("before", "after"):
            q, names = resources(which)
            for n in q.g.nodes:
                self.assertTrue(names.label(n, "ko").strip() and names.label(n, "en").strip(), n)

    def test_josa(self):
        self.assertEqual((josa("시그널", "은는"), josa("도깨비", "은는")), ("시그널은", "도깨비는"))
