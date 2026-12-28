"""웹 화면: 예시, 언어, 한도, 저장한 답, 오류 안내, 입력값 처리. 에이전트는 가짜로 바꾼다."""
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import streamlit as st
from streamlit.testing.v1 import AppTest

import agent
import fresh

APP = str(Path(__file__).parent.parent / "app.py")
EMPTY = {"written_by": "fixed", "picks": [], "total": 0, "triples": []}


class Fake:
    def __init__(self):
        self.calls = []

    def stream(self, state, stream_mode):
        self.calls.append(state["question"])
        if "boom" in state["question"]:
            raise RuntimeError("secret detail")
        if "crowd" in state["question"]:
            yield {"route": {"lang": "en", "plan": {"check": "", "target": "connected"}}}
            yield {"recommend": EMPTY | {"answer": "crowd", "everyone": [["Kim Woo-bin", "2 dramas", "main cast of The Heirs"], ["Someone", "2 dramas", ""]]}}
            return
        if "works" in state["question"]:
            yield {"route": {"lang": "en", "plan": {"check": "", "target": "drama"}}}
            yield {"recommend": EMPTY | {"answer": "works", "everyone": [["Goblin", "2016", "Fantasy"], ["The Glory", "2022", ""]]}}
            return
        problem = "error" if "flaky" in state["question"] else "empty"
        yield {"route": {"lang": "en", "plan": {"check": False}}}
        yield {"find_seeds": {"problem": (problem, "")}}
        yield {"no_evidence": EMPTY | {"answer": "reply to " + state["question"]}}


class AppCase(unittest.TestCase):
    def setUp(self):
        st.cache_resource.clear()
        agent.loaded_from = fresh.stamp()       # 가짜로 바꾼 모듈을 다시 불러오지 않게 한다
        self.fake = Fake()
        for patch in (mock.patch.object(agent, "build_agent", lambda: self.fake), mock.patch("sys.stderr")):
            patch.start()
            self.addCleanup(patch.stop)
        self.at = self.visitor()

    def visitor(self):
        at = AppTest.from_file(APP, default_timeout=30).run()
        self.assertFalse(at.exception)
        return at

    def ask(self, question, at=None):
        at = at or self.at
        at.text_input(key="question").set_value(question)
        next(b for b in at.button if b.label in ("Ask", "질문")).click()
        at.run()
        self.assertFalse(at.exception)
        return " ".join(w.value for w in at.warning)

    def page(self, at=None):
        return " ".join(str(getattr(e, "body", "") or getattr(e.proto, "body", "")) for e in (at or self.at).get("html"))


class AppFlow(AppCase):
    def test_first_screen_is_english_with_examples(self):
        labels = [b.label for b in self.at.button]
        self.assertIn("Recommend other dramas by the writer of Goblin.", labels)
        self.assertFalse(any(re.search("[가-힣]", x) for x in labels))

    def test_example_button_asks(self):
        next(b for b in self.at.button if b.label.startswith("Recommend")).click()
        self.at.run()
        self.assertEqual(self.fake.calls, ["Recommend other dramas by the writer of Goblin."])

    def test_korean_screen(self):
        self.at.segmented_control(key="lang").set_value("ko").run()
        self.assertIn("도깨비를 쓴 작가의 다른 드라마는?", [b.label for b in self.at.button])

    def test_explorer_opens(self):
        self.at.segmented_control(key="view").set_value("explore").run()
        self.assertFalse(self.at.exception)

    def test_error_hides_details(self):
        self.assertEqual(self.ask("boom"), "Something went wrong. Please try again in a moment.")
        self.assertNotIn("secret detail", self.page())

    def test_same_question_is_saved_even_with_other_spacing_and_case(self):
        self.ask("Who wrote Signal?")
        self.ask("  who  WROTE signal? ")
        self.assertEqual(len(self.fake.calls), 1)

    def test_before_and_after_answers_are_saved_apart(self):
        self.ask("same")
        self.at.segmented_control(key="graph").set_value("before").run()
        self.ask("same")
        self.assertEqual(len(self.fake.calls), 2)

    def test_temporary_error_is_not_saved(self):
        self.ask("flaky")
        self.ask("flaky")
        self.assertEqual(len(self.fake.calls), 2)

    def test_session_limit(self):
        for i in range(20):
            self.assertEqual(self.ask(f"q{i}"), "")
        self.assertIn("limit of 20", self.ask("one more"))
        self.assertEqual(len(self.fake.calls), 20)
        self.assertEqual(self.ask("q3"), "")        # 저장한 답은 한도와 상관없이 본다

    def test_changed_files_are_loaded_again(self):
        kept = dict(sys.modules)
        self.addCleanup(lambda: sys.modules.update(kept))
        self.assertIs(fresh.load_agent(), agent)
        with mock.patch.object(fresh, "stamp", lambda: "new files"):
            newer = fresh.load_agent()
            self.assertIsNot(newer, agent)
            self.assertIsNot(sys.modules["query"], kept["query"])
            self.assertIs(fresh.load_agent(), newer)

    def test_answers_from_older_code_are_not_reused(self):
        self.ask("same")
        with mock.patch.object(fresh, "stamp", lambda: "new files"), mock.patch.object(agent, "loaded_from", "new files"):
            self.ask("same")
        self.assertEqual(len(self.fake.calls), 2)

    def test_full_list_is_shown(self):
        self.ask("crowd")
        self.assertIn("See the full list (2)", [e.label for e in self.at.expander])
        self.assertEqual(list(self.at.dataframe[0].value["Name"]), ["Kim Woo-bin", "Someone"])
        self.assertFalse(self.at.expander[0].proto.expanded)

    def test_all_dramas_are_open_below_the_picks(self):
        self.ask("works")
        self.assertEqual((self.at.expander[0].label, self.at.expander[0].proto.expanded), ("See the full list (2)", True))
        self.assertEqual(list(self.at.dataframe[0].value.columns), ["Drama", "Year", "Genres"])

    def test_markup_in_a_question_is_escaped(self):
        self.ask("<img src=x onerror=alert(1)>")
        self.assertIn("&lt;img", self.page())
        self.assertNotIn("<img", self.page())

    def test_blank_question_is_ignored(self):
        self.ask("   ")
        self.assertEqual(self.fake.calls, [])

    def test_notice_about_data_and_privacy(self):
        self.assertIn("CC BY-SA", self.page())
        self.assertIn("sent to Anthropic", self.page())
