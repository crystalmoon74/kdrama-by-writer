"""에이전트 흐름. 모델 호출만 가짜로 바꾸므로 비용이 들지 않는다."""
import json
import unittest
from unittest import mock

import anthropic
import httpx

import agent
from query import WRITER_NODES


def cond(relation, name, link="direct", korean=""):
    return {"relation": relation, "link": link, "name": name, "korean": korean}


def plan(*conditions, target="drama", **more):
    return {"in_scope": True, "target": target, "job": "any", "conditions": list(conditions), "without": [], "context_dramas": [], "year_from": 0, "year_to": 0,
            "check": "", "check_korean": "", "not_covered": ""} | more


def failure():
    return anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.test"))


def run(question, made, answer=None, graph="after"):
    """made: 모델이 뽑은 조건. answer: 모델이 쓴 답(함수나 예외도 된다). 없으면 고른 제목을 나열한다."""
    def fake(system, content, max_tokens, schema=None, effort="low"):
        if schema:
            if isinstance(made, Exception):
                raise made
            return (made if isinstance(made, str) else json.dumps(made, ensure_ascii=False)), [10, 5]
        if isinstance(answer, Exception):
            raise answer
        facts = json.loads(content[content.index("{"):content.rindex("}") + 1])
        return answer or ", ".join(f"《{i['title']}》" if "year" in i else i["title"] for i in facts["items"]), [10, 5]
    with mock.patch.object(agent, "call_model", fake), mock.patch("sys.stderr"):
        return agent.ask(question, graph)


GOBLIN = plan(cond("WROTE", "Goblin", "same_as_drama"))
Q1 = "Recommend other dramas by the writer of Goblin."


class AgentTest(unittest.TestCase):
    def nodes(self, state):
        return [p["node"] for p in state["picks"]]

    def test_same_writer(self):
        s = run(Q1, GOBLIN)
        self.assertEqual((len(s["picks"]), s["total"], s["written_by"]), (3, 12, "model"))
        self.assertNotIn("Drama:쓸쓸하고 찬란하神 - 도깨비", self.nodes(s))
        self.assertIn("(Showing 3 of 12 matching dramas. The full list is below.)", s["answer"])

    def test_every_pick_has_evidence(self):
        for p in run(Q1, GOBLIN)["picks"]:
            self.assertTrue(p["paths"] and p["sources"] and p["why"])

    def test_picks_are_aired_dramas_by_the_five_writers(self):
        q = agent.resources("after")[0]
        for made in (GOBLIN, plan(cond("HAS_GENRE", "Romance")), plan(cond("ACTED_IN", "Kim Ji-won"))):
            for n in self.nodes(run("Which dramas?", made)):
                self.assertTrue({h for h, _, d in q.g.in_edges(n, data=True) if d["rel"] == "WROTE"} & set(WRITER_NODES), n)
                self.assertTrue(q.g.nodes[n]["start"], n)

    def test_three_hop_question(self):
        s = run("Which drama did Kim Eun-hee make with a director of Park Hae-young's dramas?",
                plan(cond("DIRECTED", "Park Hae-young", "works_of_writer"), cond("WROTE", "Kim Eun-hee")))
        self.assertEqual(self.nodes(s), ["Drama:시그널"])

    def test_before_graph_lacks_writers_and_after_graph_lacks_places(self):
        s = run(Q1, GOBLIN, graph="before")
        self.assertEqual((s["problem"][0], s["picks"], s["written_by"]), ("relation", [], "fixed"))
        jeju = plan(cond("SET_IN", "Jeju Island", korean="제주도"))
        self.assertEqual(run("Which dramas are set on Jeju Island?", jeju)["problem"][0], "relation")
        self.assertIn("Drama:우리들의 블루스", self.nodes(run("Which dramas are set on Jeju Island?", jeju, graph="before")))

    def test_leading_actors_come_first(self):
        made = plan(cond("WORKED_WITH", "Kim Eun-sook"), target="connected", job="actor")
        s = run("Which actors have worked with Kim Eun-sook more than once?", made)
        got = self.nodes(s)
        for who in ("송혜교", "이민호", "김우빈"):
            self.assertIn(f"Person:{who}", got)
        self.assertNotIn("Person:김동균", got)          # 5편이지만 모두 조연이다
        self.assertTrue(all("main cast of" in p["why"][-1] for p in s["picks"]))
        self.assertEqual((len(s["everyone"]), len({r[0] for r in s["everyone"]})), (s["total"], s["total"]))
        self.assertEqual([bool(r[2]) for r in s["everyone"]], sorted((bool(r[2]) for r in s["everyone"]), reverse=True))

    def test_most_often_puts_the_count_first(self):
        made = plan(cond("WORKED_WITH", "Kim Eun-sook"), target="connected", job="actor")
        for question in ("Which actors work with Kim Eun-sook most often?", "김은숙 작가와 가장 많이 함께한 배우는?"):
            self.assertEqual(self.nodes(run(question, made))[0], "Person:김동균")

    def test_cast_of_one_drama_follows_the_billing(self):
        s = run("Who starred in The Heirs?", plan(cond("ACTED_IN", "The Heirs"), target="connected"))
        self.assertEqual(self.nodes(s)[:3], ["Person:이민호", "Person:박신혜", "Person:김우빈"])

    def test_yes_no_question_when_the_model_drops_the_title(self):
        made = plan(cond("WROTE", "박지은", korean="박지은"), target="connected", check="박지은", check_korean="박지은")
        self.assertTrue(run("박지은 작가가 도깨비를 썼어?", made)["answer"].startswith("아니요"))
        self.assertTrue(run("박지은 작가가 별에서 온 그대를 썼어?", made)["answer"].startswith("네"))

    def test_every_drama_of_a_writer_is_listed(self):
        s = run("김은숙 작가의 드라마 추천해 줘", plan(cond("WROTE", "김은숙")))
        rows = s["everyone"]
        self.assertEqual((len(s["picks"]), s["total"], len(rows), len({r[0] for r in rows})), (3, 13, 13, 13))
        self.assertEqual([r[0] for r in rows[:3]], ["더 글로리", "더 킹 : 영원의 군주", "미스터 션샤인"])        # 최신 작품부터
        self.assertTrue({"더 글로리", "태양의 후예", "미스터 션샤인"} <= {r[0] for r in rows})
        self.assertTrue(all(r[1] for r in rows))
        self.assertIn("(조건에 맞는 13편 중 3편입니다. 전체 목록은 아래에 있습니다.)", s["answer"])

    def test_short_results_have_no_full_list(self):
        s = run("Which drama did Kim Eun-hee make with a director of Park Hae-young's dramas?",
                plan(cond("DIRECTED", "Park Hae-young", "works_of_writer"), cond("WROTE", "Kim Eun-hee")))
        self.assertEqual((s["everyone"], "full list" in s["answer"]), ([], False))

    def test_unknown_name_gets_no_recommendation(self):
        s = run("Dramas by the writer of Squid Game?", plan(cond("WROTE", "Squid Game", "same_as_drama")))
        self.assertEqual((s["problem"][0], s["picks"]), ("name", []))
        self.assertIn("Kim Eun-sook", s["answer"])

    def test_out_of_scope(self):
        self.assertEqual(run("What is the weather?", plan(in_scope=False))["problem"][0], "scope")
        self.assertEqual(run("   ", GOBLIN)["problem"][0], "scope")

    def test_language_follows_the_question(self):
        self.assertEqual(run(Q1, GOBLIN)["lang"], "en")
        self.assertEqual(run("도깨비 작가의 다른 드라마는?", GOBLIN)["lang"], "ko")
        self.assertEqual(run("도깨비 Goblin 작가의 다른 드라마는 뭐야?", GOBLIN)["lang"], "ko")

    def test_api_failure_while_reading(self):
        s = run(Q1, failure())
        self.assertEqual((s["problem"][0], s["picks"]), ("error", []))

    def test_broken_plan_from_the_model(self):
        self.assertEqual(run(Q1, "{not json")["problem"][0], "error")

    def test_api_failure_while_writing_keeps_the_result(self):
        s = run(Q1, GOBLIN, failure())
        self.assertEqual((s["written_by"], len(s["picks"])), ("template", 3))

    def test_answer_with_an_outside_drama_is_rejected(self):
        s = run(Q1, GOBLIN, "Try Secret Garden, The Heirs, Lovers in Paris and also Queen of Tears.")
        self.assertEqual(s["written_by"], "template")
        self.assertNotIn("Queen of Tears", s["answer"])

    def test_short_titles_are_checked_too(self):
        made = plan(cond("WROTE", "나의 아저씨", "same_as_drama"), cond("ACTED_IN", "손석구"))
        good = "《나의 해방일지》를 추천합니다. 《나의 아저씨》와 작가가 같습니다."
        self.assertEqual(run("나의 아저씨 작가 드라마 중 손석구가 나온 것은?", made, good)["written_by"], "model")
        for extra in ("《시그널》도 좋습니다.", "시그널도 좋습니다.", "《유령》도 좋습니다.", "《미스터 션샤인》도 좋습니다.", "《없는 드라마》도 좋습니다."):
            s = run("나의 아저씨 작가 드라마 중 손석구가 나온 것은?", made, good + " " + extra)
            self.assertEqual(s["written_by"], "template", extra)
        self.assertEqual(run("나의 아저씨 작가 드라마 중 손석구가 나온 것은?", made, "나의 해방일지를 추천합니다.")["written_by"], "template")

    def test_short_english_titles_are_whole_words(self):
        good = "Try Secret Garden, The Heirs and Lovers in Paris."
        self.assertEqual(run(Q1, GOBLIN, good + " Signals and Designs aside.")["written_by"], "model")
        self.assertEqual(run(Q1, GOBLIN, good + " Also try Sign.")["written_by"], "template")

    def test_dramas_without_an_actor(self):
        s = run("김은숙이 쓴 드라마 중에 공유가 안 나온 드라마는?", plan(cond("WROTE", "김은숙"), without=[cond("ACTED_IN", "공유")]))
        self.assertEqual(s["total"], 12)
        self.assertNotIn("쓸쓸하고 찬란하神 - 도깨비", [r[0] for r in s["everyone"]])
        self.assertTrue(all("자료에 적힌 출연자에 공유 없음" in p["why"] for p in s["picks"]))

    def test_dramas_without_a_genre(self):
        s = run("김은숙 작가의 드라마 중 로맨스가 아닌 것은?", plan(cond("WROTE", "김은숙"), without=[cond("HAS_GENRE", "로맨스")]))
        self.assertEqual(self.nodes(s), ["Drama:더 글로리"])            # 로맨틱 코미디와 멜로도 로맨스다
        s = run("박해영 드라마 중 로맨스가 아닌 것은?", plan(cond("WROTE", "박해영"), without=[cond("HAS_GENRE", "로맨스")]))
        self.assertNotIn("Drama:나의 아저씨", self.nodes(s))             # 장르가 적히지 않아 확인할 수 없다

    def test_full_list_starts_with_the_newest_drama(self):
        for made in (plan(cond("WROTE", "김은숙")), plan(without=[cond("ACTED_IN", "공유")])):
            years = [r[1] for r in run("드라마 추천해 줘", made)["everyone"]]
            self.assertGreater(len(set(years)), 3)
            self.assertEqual(years, sorted(years, reverse=True))        # 연도가 빈 작품은 맨 뒤로 간다

    def test_only_something_to_rule_out(self):
        s = run("공유가 안 나온 드라마는?", plan(without=[cond("ACTED_IN", "공유")]))
        titles = {r[0] for r in s["everyone"]}
        self.assertTrue({"시그널", "더 글로리"} <= titles and "쓸쓸하고 찬란하神 - 도깨비" not in titles)

    def test_leaving_out_one_drama_or_person(self):
        s = run("Kim Eun-sook dramas except Goblin", plan(cond("WROTE", "Kim Eun-sook"), without=[cond("WROTE", "Goblin", "same_as_drama")]))
        self.assertEqual(s["total"], 12)
        made = plan(cond("WORKED_WITH", "김은숙"), target="connected", job="actor", without=[cond("WORKED_WITH", "송혜교")])
        s = run("송혜교 빼고 김은숙 작가와 두 번 이상 함께한 배우는?", made)
        self.assertEqual((s["total"], "송혜교" in [r[0] for r in s["everyone"]]), (50, False))
        made = plan(cond("SIMILAR", "김은숙", "works_of_writer"), target="writer", without=[cond("SIMILAR", "박지은")])
        self.assertNotIn(run("김은숙 좋아해. 박지은 말고 다른 작가는?", made)["writer"], (None, "Person:박지은", "Person:김은숙"))

    def test_unchecked_condition_is_not_called_a_match(self):
        s = run("평점이 9점 이상인 김은숙 드라마는?", plan(cond("WROTE", "김은숙"), not_covered="평점 9점 이상"))
        self.assertIn("(확인하지 못한 조건을 빼고 찾은 13편 중 3편입니다.", s["answer"])
        self.assertNotIn("조건에 맞는", s["answer"])

    def test_long_question_is_cut(self):
        self.assertEqual(len(run("a" * 5000, GOBLIN)["question"]), agent.MAX_QUESTION)
