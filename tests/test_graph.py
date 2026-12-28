"""자료와 그래프: 문서 수, 관계의 양 끝, 출처, 변경 전후의 차이, 원문에서 확인한 사실."""
import json
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from build_graph import load_graph
from query import WRITER_NODES

ROOT = Path(__file__).parent.parent
ENDS = {"WROTE": ("Person", "Drama"), "DIRECTED": ("Person", "Drama"), "ACTED_IN": ("Person", "Drama"), "HAS_GENRE": ("Drama", "Genre"),
        "HAS_THEME": ("Drama", "Theme"), "SET_IN": ("Drama", "Location"), "PRODUCED_OR_DISTRIBUTED_BY": ("Drama", "Organization")}


class GraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = {w: load_graph(w) for w in ("before", "after")}
        cls.manifest = json.loads((ROOT / "data/manifest.json").read_text(encoding="utf-8"))
        cls.titles = {d["title"] for d in cls.manifest["docs"]}

    def works(self, person, rel, which="after"):
        return {t[6:] for _, t, d in self.g[which].out_edges(f"Person:{person}", data=True) if d["rel"] == rel}

    def test_80_documents_on_disk(self):
        self.assertEqual(len(self.titles), 80)
        for d in self.manifest["docs"]:
            self.assertGreater((ROOT / "data" / d["file"]).stat().st_size, 200, d["title"])

    def test_every_edge_has_valid_ends_and_source(self):
        for which, g in self.g.items():
            for h, t, d in g.edges(data=True):
                with self.subTest(which=which, edge=(h, d["rel"], t)):
                    if d["rel"] in ENDS:
                        self.assertEqual((h.split(":")[0], t.split(":")[0]), ENDS[d["rel"]])
                    self.assertTrue(d["sources"])
                    self.assertLessEqual(set(d["sources"]), self.titles)

    def test_schema_change(self):
        rels = {w: {d["rel"] for *_, d in g.edges(data=True)} for w, g in self.g.items()}
        self.assertEqual(rels["after"] - rels["before"], {"WROTE", "WORKED_WITH"})
        self.assertEqual(rels["before"] - rels["after"], {"SET_IN"})

    def test_shared_relations_are_the_same(self):
        count = {w: Counter(d["rel"] for *_, d in g.edges(data=True)) for w, g in self.g.items()}
        for rel in set(count["before"]) & set(count["after"]):
            self.assertEqual(count["before"][rel], count["after"][rel], rel)

    def test_worked_with_matches_the_dramas_it_counts(self):
        crew = defaultdict(set)
        for h, t, d in self.g["after"].edges(data=True):
            if d["rel"] in ("ACTED_IN", "DIRECTED"):
                crew[h].add(t[6:])
        for h, t, d in self.g["after"].edges(data=True):
            if d["rel"] == "WORKED_WITH":
                with self.subTest(pair=(h, t)):
                    self.assertGreaterEqual(d["props"]["count"], 2)
                    self.assertEqual(d["props"]["count"], len(set(d["props"]["works"])))
                    self.assertLessEqual(set(d["props"]["works"]), crew[t] & self.works(h[7:], "WROTE"))

    def test_facts_checked_against_the_documents(self):
        self.assertLessEqual({"시크릿 가든", "상속자들", "태양의 후예", "미스터 션샤인", "더 글로리"}, self.works("김은숙", "WROTE"))
        self.assertLessEqual({"시그널", "나의 아저씨"}, self.works("김원석 (연출가)", "DIRECTED"))
        self.assertIn("시그널", self.works("김은희", "WROTE"))
        self.assertIn("나의 아저씨", self.works("박해영", "WROTE"))
        self.assertIn("쓸쓸하고 찬란하神 - 도깨비", self.works("공유", "ACTED_IN"))

    def test_five_writers(self):
        self.assertEqual({n[7:] for n in WRITER_NODES}, {"김은숙", "박지은", "김은희", "노희경", "박해영"})
