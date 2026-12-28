"""변경 전 그래프와 변경 후 그래프를 같은 조건으로 그려 비교한다 (PRD 3단계).

    python build_graph.py     먼저 그래프를 만든다
    python visualize.py       output/compare.html 과 그래프 HTML 을 만든다

두 그래프에 똑같이 적용하는 조건: 시작 노드, 반경, 노드 상한, 노드를 고르는 규칙, 노드의 위치.
바뀐 관계(WROTE, WORKED_WITH, SET_IN)만 색으로 칠하고 나머지는 회색으로 둔다.
"""
import html
import json
import math
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx
import pyvis
from pyvis.network import Network

from build_graph import OUTPUT, RELATIONS, count_changes, load_graph, node_id

MAX_NODES = 40
VIEWS = [
    {"key": "writer", "center": node_id("Person", "김은숙"), "radius": 1, "label": "작가: 김은숙",
     "note": "변경 전에는 작가에게 상만 이어져 있어 작품으로 갈 길이 없다. "
             "변경 후에는 집필한 드라마와 두 편 이상 함께한 배우, 연출가가 바로 이어진다."},
    {"key": "drama", "center": node_id("Drama", "쓸쓸하고 찬란하神 - 도깨비"), "radius": 2, "label": "작품: 도깨비",
     "note": "변경 전에는 배우, 연출가, 장르, 방송사로만 다른 작품에 닿는다. "
             "변경 후에는 작가 김은숙을 거쳐 같은 작가의 다른 작품으로 이어진다."},
    {"key": "place", "center": node_id("Location", "제주도"), "radius": 1, "label": "뺀 것의 대가: 제주도",
     "note": "변경 전에는 제주도가 배경인 드라마를 찾을 수 있다. "
             "변경 후에는 배경 장소 관계를 뺐으므로 시작 노드부터 없다."},
]

INK, MUTED, LINE = "#191919", "#666666", "#c9c9c9"
CHANGED = {"WROTE": "#257de0", "WORKED_WITH": "#f47230", "SET_IN": "#00b894"}
REL_KO = {"WROTE": "집필", "WORKED_WITH": "함께 작업", "SET_IN": "배경 장소", "DIRECTED": "연출", "ACTED_IN": "출연",
          "HAS_GENRE": "장르", "HAS_THEME": "소재", "WON_AWARD": "수상", "PRODUCED_OR_DISTRIBUTED_BY": "제작·방송"}
# 타입: (한국어 이름, 모양, 채움색, 범례 기호)
TYPES = {
    "Drama": ("드라마", "square", INK, "■"), "Person": ("인물", "dot", "#ffffff", "○"),
    "Award": ("시상식", "star", "#8a8a8a", "★"), "Genre": ("장르", "triangle", "#8a8a8a", "▲"),
    "Theme": ("소재", "triangleDown", "#8a8a8a", "▼"), "Organization": ("회사", "diamond", "#8a8a8a", "◆"),
    "Location": ("장소", "hexagon", "#8a8a8a", "⬢"),
}
PROP_KO = {"year": "연도", "category": "부문", "work": "작품", "character": "배역", "role": "역할",
           "count": "함께한 작품 수", "works": "함께한 작품", "as": "맡은 일"}


# ── 그릴 노드 고르기 ───────────────────────────────────────────────

def pick_nodes(g, center, radius, max_nodes):
    """가까운 노드부터 고른다. 관계마다 한 개씩 번갈아 골라 한 관계가 화면을 차지하지 않게 한다.

    같은 관계 안에서는 이미 고른 노드와 많이 이어진 것, 함께한 작품이 많은 것, 연결이 많은 것 순서다.
    관계 이름을 보고 우대하지 않으므로 두 그래프에 공평하다. 돌려주는 값: (고른 노드, 반경 안의 전체 노드 수)
    """
    if center not in g:
        return [], 0
    reach = nx.single_source_shortest_path_length(g.to_undirected(as_view=True), center, cutoff=radius)
    chosen = [center]
    for depth in range(1, radius + 1):
        quota = 1 + math.ceil((max_nodes - 1) * depth / radius)
        near, found = set(chosen), defaultdict(lambda: defaultdict(lambda: [set(), 0]))
        for h, t, d in g.edges(chosen, data=True):
            if t not in near:
                found[d["rel"]][t][0].add(h)
                found[d["rel"]][t][1] = max(found[d["rel"]][t][1], d["props"].get("count", 0))
        for h, t, d in g.in_edges(chosen, data=True):
            if h not in near:
                found[d["rel"]][h][0].add(t)
                found[d["rel"]][h][1] = max(found[d["rel"]][h][1], d["props"].get("count", 0))
        queues = [sorted(found[r], key=lambda n, r=r: (-len(found[r][n][0]), -found[r][n][1], -g.degree(n), n))
                  for r in sorted(found)]
        while any(queues) and len(chosen) < quota:
            for q in queues:
                while q and q[0] in near:
                    q.pop(0)
                if q and len(chosen) < quota:
                    near.add(q[0])
                    chosen.append(q.pop(0))
    return chosen, len(reach)


def label_of(node):
    name = node.split(":", 1)[1]
    return name if len(name) <= 14 else name[:13] + "…"


def font_size(main):
    return 22 if main else 16


def place(nodes, links, center):
    """두 그래프에 나오는 노드를 모두 모아 위치를 한 번만 정한다. 같은 노드는 양쪽에서 같은 자리에 있다."""
    u = nx.Graph()
    u.add_nodes_from(sorted(nodes))
    u.add_edges_from(sorted(links))
    raw = nx.spring_layout(u, k=2.6 / math.sqrt(max(len(u), 2)), iterations=300, seed=7)
    pos = {n: [(x - raw[center][0]) * 380, (y - raw[center][1]) * 330] for n, (x, y) in raw.items()}
    half = {n: (len(label_of(n)) * font_size(n == center) / 2 + 5, 46 if n == center else 27) for n in pos}   # 이름표를 포함한 크기의 절반
    order = sorted(pos)
    for _ in range(400):                                                     # 겹친 이름표를 밀어낸다
        moved = False
        for i, a in enumerate(order):
            for b in order[i + 1:]:
                dx, dy = pos[b][0] - pos[a][0], pos[b][1] - pos[a][1]
                ox, oy = half[a][0] + half[b][0] - abs(dx), half[a][1] + half[b][1] - abs(dy)
                if ox <= 0 or oy <= 0:
                    continue
                moved = True
                axis, push = (0, ox) if ox < oy else (1, oy)
                sign = 1 if (dx, dy)[axis] >= 0 else -1
                pos[a][axis] -= sign * push / 2
                pos[b][axis] += sign * push / 2
        if not moved:
            break
    return pos, [min(pos[n][0] - half[n][0] for n in pos), min(pos[n][1] - 30 for n in pos),
                 max(pos[n][0] + half[n][0] for n in pos), max(pos[n][1] + 46 for n in pos)]


# ── 그래프 한 장 그리기 ────────────────────────────────────────────

def edge_text(h, t, rel, items):
    lines = [f"{h.split(':', 1)[1]} → {REL_KO[rel]} ({rel}) → {t.split(':', 1)[1]}"]
    for d in items[:6]:
        props = [f"{PROP_KO[k]}: {', '.join(v) if isinstance(v, list) else v}" for k, v in d["props"].items()]
        if props:
            lines.append(" · ".join(props))
    if len(items) > 6:
        lines.append(f"외 {len(items) - 6}건")
    sources = sorted({s for d in items for s in d["sources"]})
    lines.append("출처 문서: " + ", ".join(sources[:4]) + (f" 외 {len(sources) - 4}건" if len(sources) > 4 else ""))
    return "\n".join(lines)


def grouped_edges(g, nodes):
    """같은 두 노드를 잇는 같은 관계(여러 번 받은 상)는 한 줄로 그린다."""
    found = defaultdict(list)
    for h, t, d in g.subgraph(nodes).edges(data=True):
        found[h, t, d["rel"]].append(d)
    return found


LIBRARY = ('<link rel="stylesheet" href="lib/vis-network.css">'
           '<script src="lib/vis-network.min.js"></script>')
STYLE = """<style>
html,body{margin:0;height:100%;background:#fff;overflow:hidden}
center,h1{display:none}
.card{border:0!important;margin:0!important;padding:0!important}
#mynetwork{border:0!important;height:100vh!important;width:100%!important;float:none!important}
div.vis-tooltip{white-space:pre-line!important;max-width:340px;font:13px/1.55 Pretendard,"Noto Sans KR","Malgun Gothic",sans-serif!important;
 color:#191919!important;background:#fff!important;border:1px solid #dcdcdc!important;border-radius:12px!important;padding:10px 12px!important;box-shadow:0 6px 24px rgba(0,0,0,.12)!important}
</style></head>"""


def draw(g, nodes, edges, center, pos, box, path):
    net = Network(height="560px", width="100%", directed=True, bgcolor="#ffffff", cdn_resources="remote")
    for n in nodes:
        kind, shape, fill, _ = TYPES[g.nodes[n]["type"]]
        main = n == center
        net.add_node(n, label=label_of(n), title=f"{g.nodes[n]['name']}\n{kind} · 그래프 전체에서 엣지 {g.degree(n)}개",
                     shape=shape, size=22 if main else 11, x=pos[n][0], y=pos[n][1], borderWidth=5 if main else 2,
                     color={"background": fill, "border": INK if main or fill != "#8a8a8a" else "#8a8a8a",
                            "highlight": {"background": fill, "border": INK}},
                     font={"size": font_size(main), "color": INK, "strokeWidth": 4, "strokeColor": "#ffffff",
                           "face": "Pretendard, Noto Sans KR, Malgun Gothic, sans-serif"})
    # 회색 관계를 먼저 그려 바뀐 관계가 위에 오게 한다
    for (h, t, rel), items in sorted(edges.items(), key=lambda e: (e[0][2] in CHANGED, e[0])):
        count = items[0]["props"].get("count", 0)
        width = min(1.5 + count, 8) if rel == "WORKED_WITH" else 3 if rel in CHANGED else 1
        net.add_edge(h, t, title=edge_text(h, t, rel, items), width=width, color=CHANGED.get(rel, LINE),
                     arrows={"to": {"enabled": True, "scaleFactor": 0.5}})
    net.set_options('{"physics":{"enabled":false},"edges":{"smooth":{"enabled":true,"type":"continuous"}},'
                    '"interaction":{"hover":true,"tooltipDelay":80,"keyboard":false}}')
    page = net.generate_html(notebook=False)
    # pyvis 가 넣는 외부 주소를 지우고 output/lib 의 파일을 쓴다. 인터넷이 없어도 열린다
    page = re.sub(r"<link[^>]*>", "", page)
    page = re.sub(r"<script[^>]*src=[^>]*>\s*</script>", "", page)
    page = page.replace("</head>", LIBRARY + STYLE, 1).replace("<html>", '<html lang="ko">', 1)
    page = page.replace("</body>", SAME_VIEW.replace("__BOX__", json.dumps(box)), 1)
    path.write_text(page, encoding="utf-8")       # pyvis 의 저장 함수는 Windows 에서 한글을 깨뜨린다


# 양쪽 그래프를 같은 범위와 배율로 보여 준다. 자동 맞춤은 노드 수에 따라 배율이 달라진다
SAME_VIEW = """<script>
(function(){const b=__BOX__,box=document.getElementById('mynetwork');
function fit(){const s=Math.min(box.clientWidth/(b[2]-b[0]),box.clientHeight/(b[3]-b[1]),1.6)*0.97;
 network.moveTo({position:{x:(b[0]+b[2])/2,y:(b[1]+b[3])/2},scale:s})}
fit();addEventListener('resize',()=>setTimeout(fit,60))})();
</script></body>"""


# ── 비교 화면 ──────────────────────────────────────────────────────

PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>스키마 변경 전후 그래프 비교</title><style>
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#191919;font:16px/1.65 Pretendard,"Noto Sans KR","Malgun Gothic",system-ui,sans-serif;word-break:keep-all}
main{max-width:1600px;margin:0 auto;padding:48px 24px 72px}
h1{font-size:clamp(28px,4vw,44px);line-height:1.2;letter-spacing:-.03em;margin:0 0 12px}
h2{font-size:24px;letter-spacing:-.02em;margin:56px 0 12px}
h3{font-size:18px;margin:0}
p{margin:0;max-width:920px}
.muted{color:#5c5c5c}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin:28px 0 14px}
.tabs button{font:inherit;font-size:15px;padding:8px 18px;border:1px solid #d4d4d4;border-radius:999px;background:#fff;color:#191919;cursor:pointer}
.tabs button[aria-selected=true]{background:#191919;border-color:#191919;color:#fff}
.tabs button:focus-visible{outline:3px solid #257de0;outline-offset:2px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:18px}
.side{border:1px solid #e2e2e2;border-radius:20px;overflow:hidden;min-width:0}
.side header{padding:14px 20px;border-bottom:1px solid #ececec}
.side header p{font-size:14px}
iframe,.empty{display:block;width:100%;height:620px;border:0}
.empty{display:grid;place-content:center;text-align:center;padding:24px;background:#f6f6f6}
.legend{display:flex;flex-wrap:wrap;gap:6px 20px;margin-top:14px;font-size:14px}
.legend i{display:inline-block;width:24px;height:4px;border-radius:2px;margin-right:7px;vertical-align:middle}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;max-width:760px;font-size:15px;font-variant-numeric:tabular-nums}
th,td{padding:9px 12px;border-bottom:1px solid #ececec;text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
thead th{font-size:14px;color:#5c5c5c;font-weight:500}
tr.group th{padding-top:22px;border-bottom-color:#191919}
tr.changed td{font-weight:700}
td i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:8px}
[hidden]{display:none!important}
@media(max-width:820px){main{padding:32px 16px 48px}.pair{grid-template-columns:1fr}iframe,.empty{height:440px}}
</style></head><body><main>
<h1>스키마를 바꾸면 작가에서 작품으로 갈 수 있다</h1>
<p class="muted">같은 문서 80건에서 뽑은 같은 삼중항으로 그렸다. 집필(WROTE)과 함께 작업(WORKED_WITH)을 더하고 배경 장소(SET_IN)를 뺀 것만 다르다.</p>
<div class="tabs" role="tablist" aria-label="시작 노드">__TABS__</div>
__PANELS__
<div class="legend" aria-label="범례">__LEGEND__</div>
<p class="muted" style="font-size:14px;margin-top:8px">선이나 노드에 마우스를 올리면 속성과 출처 문서가 보인다. 노드를 끌어 옮기고, 휠로 확대할 수 있다. 함께 작업 선은 함께한 작품이 많을수록 굵다.</p>
<h2>개수 변화</h2>
<div class="scroll"><table><thead><tr><th scope="col">항목</th><th scope="col">변경 전</th><th scope="col">변경 후</th><th scope="col">차이</th></tr></thead><tbody>__ROWS__</tbody></table></div>
<h2>같게 맞춘 조건</h2>
<p>시작 노드와 반경, 노드 상한 __MAX__개, 노드를 고르는 순서가 같다. 양쪽에 모두 나오는 노드는 같은 자리에 그린다. 상한 때문에 그리지 않은 노드 수는 그래프 위에 적었다.</p>
<h2>함께 작업 관계를 만든 방법</h2>
<p>작가가 대본을 쓴 드라마와 배우, 연출가가 참여한 드라마를 세어 두 편 이상 겹칠 때만 이었다. 한 편만 함께한 사이는 집필과 출연 관계를 이어도 찾을 수 있어 넣지 않았다. 원작자와 크리에이터로만 참여한 작품은 세지 않았다.</p>
</main><script>
const tabs=[...document.querySelectorAll('[role=tab]')];
function show(tab){tabs.forEach(t=>{const on=t===tab;t.setAttribute('aria-selected',on);t.tabIndex=on?0:-1;
 const p=document.getElementById(t.getAttribute('aria-controls'));p.hidden=!on;
 if(on)p.querySelectorAll('iframe[data-src]').forEach(f=>{f.src=f.dataset.src;f.removeAttribute('data-src')})})}
tabs.forEach((t,i)=>{t.onclick=()=>show(t);t.onkeydown=e=>{const d={ArrowRight:1,ArrowLeft:-1}[e.key];
 if(d){const n=tabs[(i+d+tabs.length)%tabs.length];show(n);n.focus()}}});
show(tabs.find(t=>t.id==='tab-'+location.hash.slice(1))||tabs[0]);
</script></body></html>
"""


def side_html(title, view, which, info):
    if not info["nodes"]:
        return (f'<section class="side"><header><h3>{title}</h3><p class="muted">노드 0개, 엣지 0개</p></header>'
                f'<div class="empty"><p><strong>시작 노드가 없다</strong><br>배경 장소 관계를 빼면서 장소 노드도 사라졌다.</p></div></section>')
    left_out = info["total"] - len(info["nodes"])
    extra = f", 상한 때문에 {left_out:,}개 생략" if left_out else ""
    return (f'<section class="side"><header><h3>{title}</h3><p class="muted">노드 {len(info["nodes"])}개, '
            f'엣지 {info["edges"]}개{extra}</p></header>'
            f'<iframe data-src="{which}_{view["key"]}.html" title="{html.escape(view["label"])} {title} 그래프"></iframe></section>')


def count_rows(graphs):
    out, last = [], None
    for group, item, before, after, diff in count_changes(graphs):
        if group != last:
            out.append(f'<tr class="group"><th scope="rowgroup" colspan="4">{group}</th></tr>')
            last = group
        mark = f'<i style="background:{CHANGED[item]}"></i>' if item in CHANGED else ""
        name = f"{REL_KO[item]} <span class='muted'>{item}</span>" if item in REL_KO else TYPES[item][0] if item in TYPES else item
        out.append(f'<tr{" class=changed" if diff else ""}><td>{mark}{name}</td><td>{before:,}</td><td>{after:,}</td>'
                   f'<td>{f"{diff:+,}".replace("-", "−") if diff else "0"}</td></tr>')
    return "".join(out)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "lib").mkdir(exist_ok=True)
    for name in ("vis-network.min.js", "vis-network.css"):
        shutil.copy(Path(pyvis.__file__).parent / "templates" / "lib" / "vis-9.1.2" / name, OUTPUT / "lib" / name)
    graphs = {k: load_graph(k) for k in ("before", "after")}
    tabs, panels = [], []
    for view in VIEWS:
        info, nodes, links = {}, set(), set()
        for which, g in graphs.items():
            chosen, total = pick_nodes(g, view["center"], view["radius"], MAX_NODES)
            edges = grouped_edges(g, chosen)
            info[which] = {"nodes": chosen, "total": total, "grouped": edges, "edges": sum(map(len, edges.values()))}
            nodes |= set(chosen)
            links |= {tuple(sorted((h, t))) for h, t, _ in edges}
        pos, box = place(nodes, links, view["center"])
        for which, g in graphs.items():
            i = info[which]
            if i["nodes"]:
                draw(g, i["nodes"], i["grouped"], view["center"], pos, box, OUTPUT / f"{which}_{view['key']}.html")
            rels = Counter(d["rel"] for ds in i["grouped"].values() for d in ds)
            print(f"{view['label']} {which:6s} 반경 {view['radius']}: 노드 {len(i['nodes'])}/{i['total']}, 엣지 {i['edges']} {dict(rels)}")
        tabs.append(f'<button role="tab" id="tab-{view["key"]}" aria-controls="panel-{view["key"]}" aria-selected="false">{view["label"]}</button>')
        panels.append(f'<div role="tabpanel" id="panel-{view["key"]}" aria-labelledby="tab-{view["key"]}" hidden>'
                      f'<p>{view["note"]} <span class="muted">(반경 {view["radius"]})</span></p><div class="pair">'
                      + side_html("변경 전", view, "before", info["before"]) + side_html("변경 후", view, "after", info["after"]) + "</div></div>")
    legend = [f'<span><i style="background:{CHANGED.get(r, LINE)}"></i>{REL_KO[r]}{" (뺌)" if r == "SET_IN" else " (더함)"}</span>'
              for r in RELATIONS if r in CHANGED]
    legend += [f'<span><i style="background:{LINE}"></i>바뀌지 않은 관계</span>']
    legend += [f"<span>{mark} {name}</span>" for name, _, _, mark in TYPES.values()]
    page = PAGE
    for key, value in {"TABS": "".join(tabs), "PANELS": "".join(panels), "LEGEND": "".join(legend),
                       "ROWS": count_rows(graphs), "MAX": str(MAX_NODES)}.items():
        page = page.replace(f"__{key}__", value)
    (OUTPUT / "compare.html").write_text(page, encoding="utf-8")
    print("→ output/compare.html")


if __name__ == "__main__":
    main()
