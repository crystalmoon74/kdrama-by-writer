"""같은 삼중항에서 변경 전 그래프와 변경 후 그래프를 만든다 (PRD 3단계).

    python build_graph.py

두 그래프는 data/triples.json 하나에서 관계만 골라 만든다. LLM을 다시 부르지 않으므로
두 그래프의 차이는 스키마에서만 생긴다.

    변경 전: DIRECTED, ACTED_IN, HAS_GENRE, HAS_THEME, SET_IN, WON_AWARD, PRODUCED_OR_DISTRIBUTED_BY
    변경 후: 변경 전 - SET_IN + WROTE(문서에서 추출) + WORKED_WITH(코드로 계산)
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

from drama_titles import clean_name, load_drama_titles, title_key

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUTPUT = ROOT / "output"

COMMON = ["DIRECTED", "ACTED_IN", "HAS_GENRE", "HAS_THEME", "WON_AWARD", "PRODUCED_OR_DISTRIBUTED_BY"]
REMOVED = ["SET_IN"]
ADDED = ["WROTE", "WORKED_WITH"]
SCHEMAS = {"before": COMMON + REMOVED, "after": COMMON + ADDED}
RELATIONS = ADDED + REMOVED + COMMON
NODE_TYPES = ["Drama", "Person", "Genre", "Theme", "Award", "Organization", "Location"]

# 한 편만 함께한 사이는 WROTE 와 ACTED_IN 을 이어도 나온다. 두 편부터 협업 관계로 본다
MIN_WORKS = 2
# 대본을 직접 쓴 경우만 함께 일했다고 본다. 원작자와 크리에이터는 뺀다
SCRIPT_ROLES = {"극본", "공동 극본"}


def node_id(kind, name):
    """《유령》과 소재 '유령'처럼 타입이 다르면 이름이 같아도 다른 노드다."""
    return f"{kind}:{name}"


def load_triples():
    return json.loads((DATA / "triples.json").read_text(encoding="utf-8"))


def worked_with(triples):
    """(작가)-[WORKED_WITH {count, works, as}]->(배우 또는 연출가) 를 계산한다."""
    wrote, joined = defaultdict(dict), defaultdict(lambda: defaultdict(dict))
    for t in triples:
        if t["r"] == "WROTE" and t["props"].get("role") in SCRIPT_ROLES:
            wrote[t["h"]][t["t"]] = t["sources"]
        elif t["r"] in ("ACTED_IN", "DIRECTED"):
            joined[t["h"]][t["t"]][t["r"]] = t["sources"]
    found = []
    for writer, dramas in wrote.items():
        for person, credits in joined.items():
            works = sorted(dramas.keys() & credits.keys())
            if person == writer or len(works) < MIN_WORKS:
                continue
            jobs = {r for w in works for r in credits[w]}
            sources = {s for w in works for s in dramas[w]} | {s for w in works for ss in credits[w].values() for s in ss}
            found.append({"h": writer, "h_type": "Person", "r": "WORKED_WITH", "t": person, "t_type": "Person",
                          "props": {"count": len(works), "works": works,
                                    "as": [name for r, name in (("ACTED_IN", "배우"), ("DIRECTED", "연출")) if r in jobs]},
                          "sources": sorted(sources)})
    return sorted(found, key=lambda t: (-t["props"]["count"], t["h"], t["t"]))


def build(triples, relations):
    """같은 두 노드 사이에 관계가 여럿일 수 있어 MultiDiGraph 를 쓴다. 같은 상을 여러 번 받은 것도 각각 엣지다."""
    g = nx.MultiDiGraph()
    for order, t in enumerate(triples):           # 순서는 문서에 적힌 차례다. 출연진은 주연이 앞에 온다
        if t["r"] not in relations:
            continue
        head, tail = node_id(t["h_type"], t["h"]), node_id(t["t_type"], t["t"])
        g.add_node(head, type=t["h_type"], name=t["h"])
        g.add_node(tail, type=t["t_type"], name=t["t"])
        g.add_edge(head, tail, rel=t["r"], props=t["props"], sources=t["sources"], order=order)
    return g


def drama_facts():
    """수집한 드라마의 {이름: 문서 제목과 첫 방송일}. 관계가 아니라 노드 속성이라 두 그래프에 똑같이 넣는다."""
    facts, titles = {}, load_drama_titles()
    for d in json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]:
        if d["type"] != "드라마":
            continue
        infobox = (DATA / d["file"]).read_text(encoding="utf-8").split("== 정보 상자 ==")[-1]
        line = re.search(r"^(?:방송 기간|방영 기간|공개일?|기간): (.*)$", infobox, re.M)
        day = line and re.search(r"(\d{4})년\s*(\d+)월\s*(\d+)일", line[1])
        facts[titles[title_key(clean_name(d["title"]))]] = {
            "doc": d["title"], "start": "{}-{:0>2}-{:0>2}".format(*day.groups()) if day else None}
    return facts


def build_both():
    triples = load_triples()
    triples += worked_with(triples)
    graphs = {name: build(triples, relations) for name, relations in SCHEMAS.items()}
    for g in graphs.values():
        nx.set_node_attributes(g, {node_id("Drama", n): f for n, f in drama_facts().items() if node_id("Drama", n) in g})
    return graphs


def save_graph(g, path):
    path.write_text(json.dumps(nx.node_link_data(g, edges="edges"), ensure_ascii=False), encoding="utf-8")


def load_graph(which):
    """'before' 나 'after' 그래프를 읽는다. 에이전트와 화면이 함께 쓴다."""
    data = json.loads((DATA / f"graph_{which}.json").read_text(encoding="utf-8"))
    return nx.node_link_graph(data, edges="edges")


def count_changes(graphs):
    """(구분, 항목, 변경 전, 변경 후, 차이) 목록."""
    rels = {k: Counter(d["rel"] for *_, d in g.edges(data=True)) for k, g in graphs.items()}
    kinds = {k: Counter(d["type"] for _, d in g.nodes(data=True)) for k, g in graphs.items()}
    rows = [("전체", "노드", *(g.number_of_nodes() for g in graphs.values())),
            ("전체", "엣지", *(g.number_of_edges() for g in graphs.values()))]
    rows += [("관계", r, rels["before"][r], rels["after"][r]) for r in RELATIONS]
    rows += [("노드 타입", k, kinds["before"][k], kinds["after"][k]) for k in NODE_TYPES]
    return [(*row, row[3] - row[2]) for row in rows]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUTPUT.mkdir(exist_ok=True)
    graphs = build_both()
    for name, g in graphs.items():
        save_graph(g, DATA / f"graph_{name}.json")
    rows = count_changes(graphs)
    with open(OUTPUT / "counts.csv", "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([("구분", "항목", "변경 전", "변경 후", "차이"), *rows])
    for group, item, before, after, diff in rows:
        print(f"{group:6s} {item:28s} {before:6,} → {after:6,}  ({diff:+,})")


if __name__ == "__main__":
    main()
