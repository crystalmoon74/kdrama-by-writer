"""삼중항 탐색기가 읽을 explorer/data.js 를 만든다. 변경 전후 그래프를 한 파일에 담는다.

    python build_explorer.py

LLM을 쓰지 않는다. explorer/index.html 을 바로 열어도 되고, app.py 가 화면 안에 넣어 쓰기도 한다.
"""
import json
from pathlib import Path

from build_graph import load_graph
from names import EXTRA_ALIASES, PERSON_ALIASES, REL_LABEL, Names, bare
from query import WRITER_NODES

OUT = Path(__file__).parent / "explorer" / "data.js"


def main():
    nodes, index, edges, docs = [], {}, {}, {}
    for bit, which in ((1, "before"), (2, "after")):
        g = load_graph(which)
        names = Names(g)
        for n, d in g.nodes(data=True):
            if n not in index:
                index[n] = len(nodes)
                en = names.label(n, "en") if d["type"] == "Person" else names.en[n]
                nodes.append([n, names.label(n, "ko"), en, {"Drama": EXTRA_ALIASES, "Person": PERSON_ALIASES}.get(d["type"], {}).get(bare(d["name"]), [])])
        for h, t, d in g.edges(data=True):
            key = (h, d["rel"], t, json.dumps(d["props"], sort_keys=True, ensure_ascii=False))
            sources = [docs.setdefault(s, len(docs)) for s in d["sources"]]
            edges.setdefault(key, [index[h], d["rel"], index[t], d["props"], sources, 0])[5] |= bit
    # 한 편만 함께한 사이에는 선이 없다. 함께한 적이 없다고 오해하지 않게 기준을 이름에 적는다
    rels = REL_LABEL | {"WORKED_WITH": ("worked with (2+ dramas)", "함께 작업(2편 이상)")}
    data = {"nodes": nodes, "edges": list(edges.values()), "docs": list(docs), "rels": rels, "writers": WRITER_NODES}
    OUT.write_text("window.GRAPH=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";\n",
                   encoding="utf-8")
    print(f"노드 {len(nodes):,}개, 엣지 {len(edges):,}개 → {OUT.name} ({OUT.stat().st_size / 1024:.0f}KB)")


if __name__ == "__main__":
    main()
