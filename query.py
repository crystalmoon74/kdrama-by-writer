"""그래프 조회와 추천 순위. LLM을 쓰지 않으므로 같은 조건이면 언제나 같은 결과가 나온다.

질문은 '조건' 목록으로 바뀌어 들어온다. 조건 하나는 관계 하나를 따라간다.
    direct            이름이 관계의 상대다.          김은숙이 쓴 드라마
    same_as_drama     그 드라마와 상대가 같다.       《도깨비》와 작가가 같은 드라마
    works_of_writer   그 작가의 작품들과 상대가 같다. 박해영 드라마를 연출한 사람이 만든 드라마
"""
import datetime
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).parent / "data"
WRITERS = ["김은숙", "박지은", "김은희", "노희경", "박해영"]
WRITER_NODES = [f"Person:{w}" for w in WRITERS]
MAX_PICKS = 3           # 추천은 3편까지
MAX_LISTED = 8          # 사람이나 상을 나열할 때는 8개까지
MAX_RADIUS = 4
PERSON_RELS = {"WROTE", "DIRECTED", "ACTED_IN"}
SIMILAR_RELS = ["WROTE", "DIRECTED", "HAS_GENRE", "HAS_THEME"]
END_TYPE = {"HAS_GENRE": "Genre", "HAS_THEME": "Theme", "SET_IN": "Location", "WON_AWARD": "Award",
            "PRODUCED_OR_DISTRIBUTED_BY": "Organization"}
# '로맨스'를 찾는 사람에게는 로맨틱 코미디와 멜로도 맞는 답이다
THEME_GROUPS = [{"시간 여행", "타임 슬립"}, {"영혼 바뀜", "몸이 바뀌는 남녀", "인격의 교체"}, {"평행 우주", "평행세계"},
                {"귀신", "유령"}, {"재벌", "재벌 상속녀", "상속자"}]
GENRE_GROUPS = {"로맨스": ["로맨틱 코미디", "멜로", "휴먼 멜로"], "코미디": ["로맨틱 코미디", "시트콤"],
                "범죄": ["수사물", "느와르", "경찰"], "사극": ["시대극", "퓨전 사극"], "스릴러": ["서스펜스"]}


class Edge(tuple):
    """(출발, 관계, 도착, 속성, 출처, 문서에 적힌 순서)"""
    h, rel, t, props, sources, order = (property(lambda self, i=i: self[i]) for i in range(6))


def load_candidates(g):
    """추천 후보: 기준 작가 5인의 작품 가운데 문서를 수집했고 이미 방영을 시작한 드라마.

    작가 정보는 수집 목록에서 읽는다. 변경 전 그래프에는 집필 관계가 없으므로, 후보 범위를
    그래프에서 구하면 두 그래프의 조건이 달라진다.
    """
    docs = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]
    mine = {d["title"] for d in docs if d["type"] == "드라마" and set(d["writers"]) & set(WRITERS)}
    today = datetime.date.today().isoformat()
    return {n for n, d in g.nodes(data=True) if d.get("doc") in mine and (d.get("start") or "9999") <= today}


def load_leads(g):
    """주요 출연자: {드라마: {배우: 적힌 순서}}. 위키백과 정보 상자의 '출연자' 칸에 오른 사람이다."""
    docs = {d["title"]: d["file"] for d in json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]}
    leads = {}
    for drama, d in g.nodes(data=True):
        if d["type"] != "Drama" or d.get("doc") not in docs:
            continue
        line = re.search(r"^출연자: *(.+)$", (DATA / docs[d["doc"]]).read_text(encoding="utf-8"), re.M)
        listed = [x.strip() for x in re.split(r"\s+(?:외|등|外)(?:,|$)", line[1])[0].split(",")] if line else []
        cast = {h for h, _, e in g.in_edges(drama, data=True) if e["rel"] == "ACTED_IN"}
        leads[drama] = {n: listed.index(name) for n in cast
                        if (name := re.sub(r" \(.+\)$", "", n.removeprefix("Person:"))) in listed}
    return leads


class GraphQuery:
    def __init__(self, g):
        self.g = g
        self.relations = {d["rel"] for *_, d in g.edges(data=True)}
        self.candidates = load_candidates(g)
        self.leads = load_leads(g)
        self.degree = Counter()
        self.awards = Counter()
        for h, t, d in g.edges(data=True):
            self.degree[h, d["rel"]] += 1
            self.degree[t, d["rel"]] += 1
            if d["rel"] == "WON_AWARD":
                work = h if g.nodes[h]["type"] == "Drama" else f"Drama:{d['props'].get('work')}"
                self.awards[work] += 1

    def allowed(self, plan):
        """질문이 방영 연도를 정했으면 그 안의 후보만 남긴다."""
        lo, hi = plan.get("year_from") or 0, plan.get("year_to") or 9999
        return {d for d in self.candidates if lo <= int(self.g.nodes[d]["start"][:4]) <= hi}

    # ── 삼중항 모으기 ──────────────────────────────────────────────
    def needed(self, plan):
        rels = set()
        for c in plan["conditions"]:
            rels |= set(SIMILAR_RELS) if c["relation"] == "SIMILAR" else {c["relation"]}
            if c["link"] == "works_of_writer":
                rels.add("WROTE")
        return rels | ({"WROTE"} if plan["target"] == "writer" else set())

    def missing(self, plan):
        """질문에 꼭 필요하지만 이 그래프에 없는 관계."""
        hard = {c["relation"] for c in plan["conditions"]} - {"SIMILAR"}
        if plan["target"] == "writer" or any(c["link"] == "works_of_writer" for c in plan["conditions"]):
            hard.add("WROTE")
        return sorted(hard - self.relations)

    def collect(self, seeds, radius, rels):
        """시작 노드에서 radius 단계 안의 삼중항을 모은다. 질문에 필요한 관계만 따라간다."""
        near, frontier, edges = set(seeds), set(seeds), {}
        for _ in range(radius):
            reached = set()
            for kind in (self.g.out_edges, self.g.in_edges):
                for h, t, key, d in kind(sorted(frontier), keys=True, data=True):
                    if d["rel"] in rels:
                        edges[h, t, key] = Edge((h, d["rel"], t, d["props"], d["sources"], d["order"]))
                        reached |= {h, t}
            frontier = reached - near
            near |= reached
        return list(edges.values())

    # ── 조건에 맞는 것 찾기 ────────────────────────────────────────
    def index(self, edges):
        """관계마다 {드라마: {상대: 삼중항}}. 사람이 받은 상은 수상작에도 잇는다."""
        idx = defaultdict(lambda: defaultdict(dict))
        for e in edges:
            if e.rel == "WORKED_WITH":
                idx[e.rel][e.h].setdefault(e.t, e)
                idx[e.rel][e.t].setdefault(e.h, e)
            elif e.rel in PERSON_RELS:
                idx[e.rel][e.t].setdefault(e.h, e)
            elif e.h.startswith("Drama:"):
                idx[e.rel][e.h].setdefault(e.t, e)
            elif e.rel == "WON_AWARD":
                idx["PERSON_AWARD"][e.h].setdefault(e.t, e)
                if e.props.get("work"):
                    idx[e.rel][f"Drama:{e.props['work']}"].setdefault(e.t, e)
        return idx

    def anchors(self, cond, rel, idx):
        """조건이 가리키는 상대들: {상대 노드: 그 상대에 이르는 삼중항들}"""
        if cond["link"] == "direct":
            return {n: [] for n in cond["nodes"]}
        if cond["link"] == "same_as_drama":
            return {who: [e] for d in cond["nodes"] for who, e in idx[rel][d].items()}
        found = {}
        for d, writers in idx["WROTE"].items():
            for w in cond["nodes"]:
                if w in writers:
                    for who, e in idx[rel][d].items():
                        found.setdefault(who, [writers[w], e])
        return found

    def match_dramas(self, plan, idx):
        """모든 조건에 맞는 드라마: {드라마: [(점수, 근거 경로)]}"""
        asked = {n for c in plan["conditions"] for n in c["nodes"] if n.startswith("Drama:")} | set(plan.get("exclude", []))
        result, allowed = None, self.allowed(plan)
        for cond in plan["conditions"]:
            rels = SIMILAR_RELS if cond["relation"] == "SIMILAR" else [cond["relation"]]
            hits = defaultdict(list)
            for rel in rels:
                anchors = self.anchors(cond, rel, idx)
                for drama, others in idx[rel].items():
                    if drama in asked or drama not in allowed:
                        continue
                    for who in anchors.keys() & others.keys():
                        lead = anchors[who]
                        if drama in {e.h for e in lead} | {e.t for e in lead} and cond["link"] == "works_of_writer":
                            other = self.other_work(cond["nodes"], rel, who, drama, idx)
                            if not other:
                                continue
                            lead = other
                        # 겹치는 것이 많을수록 높고, 개수가 같으면 드문 것이 겹칠 때 조금 더 높다
                        weight = 0.5 + 0.5 / math.log2(1 + max(self.degree[who, rel], 1))
                        if cond.get("anyone"):
                            weight = 1           # 뺄 조건만 있는 질문은 작가를 가리지 않는다
                        elif cond["link"] == "direct" and who != cond["nodes"][0]:
                            weight /= 2          # 로맨스를 찾을 때 로맨틱 코미디는 절반만 친다
                        hits[drama].append((weight, [*lead, others[who]]))
            result = hits if result is None else {d: result[d] + hits[d] for d in result if d in hits}
        return result or {}

    def ruled_out(self, without):
        """'공유가 안 나온'처럼 빼 달라고 한 드라마. 그 관계가 자료에 아예 없는 드라마도 확인할 수 없으므로 뺀다."""
        out = set()
        for cond in without:
            plan = {"target": "drama", "conditions": [cond]}
            idx = self.index(self.collect(sorted(self.candidates), 1, self.needed(plan)) + self.collect(cond["nodes"], 2, self.needed(plan)))
            out |= set(self.match_dramas(plan, idx)) | {n for n in cond["nodes"] if n.startswith("Drama:")}
            out |= {d for d in self.candidates if not idx[cond["relation"]][d]}
        return out

    @staticmethod
    def other_work(writers, rel, who, drama, idx):
        """이 드라마 자신이 아닌, 같은 작가의 다른 작품을 거치는 길."""
        for d, credited in sorted(idx["WROTE"].items()):
            for w in writers:
                if d != drama and w in credited and who in idx[rel][d]:
                    return [credited[w], idx[rel][d][who]]
        return None

    def match_connected(self, plan, idx):
        """조건의 이름에 바로 이어진 사람, 상, 장르 등: {노드: [(횟수, 삼중항들)]}"""
        result = None
        for cond in plan["conditions"]:
            hits, rel = defaultdict(list), cond["relation"]
            if cond["link"] == "works_of_writer":
                for d, credited in sorted(idx["WROTE"].items()):
                    for w in cond["nodes"]:
                        for who, e in idx[rel][d].items() if w in credited else ():
                            hits[who].append((1, [credited[w], e]))
            else:
                for n in cond["nodes"]:
                    table = idx["PERSON_AWARD"] if rel == "WON_AWARD" and n.startswith("Person:") else idx[rel]
                    for who, e in table[n].items():
                        hits[who].append((e.props.get("count", 1), [e]))
            asked = set(cond["nodes"])
            hits = {n: v for n, v in hits.items() if n not in asked and self.has_job(n, v, plan["job"], rel)}
            result = hits if result is None else {n: result[n] + hits[n] for n in result if n in hits}
        return result or {}

    @staticmethod
    def has_job(node, found, job, rel):
        if job == "any" or rel != "WORKED_WITH":
            return True
        return any({"actor": "배우", "director": "연출"}[job] in e.props.get("as", []) for _, es in found for e in es)

    # ── 순위 ───────────────────────────────────────────────────────
    def rank_dramas(self, matches):
        """근거 점수에 수상 수를 조금 더한다. 동점이면 최근 작품이 먼저다."""
        def score(d):
            return sum(w for w, _ in matches[d]) + 0.12 * math.log1p(self.awards[d])
        return sorted(matches, key=lambda d: (-round(score(d), 6), -int((self.g.nodes[d].get("start") or "0").replace("-", "")), d))

    def led(self, node, found):
        """찾은 근거에 나온 드라마 가운데 이 배우가 주요 출연자인 작품: {드라마: 적힌 순서}"""
        dramas = {d for _, es in found for e in es for d in
                  ([f"Drama:{w}" for w in e.props["works"]] if e.rel == "WORKED_WITH" else [e.t] if e.rel == "ACTED_IN" else [])}
        return {d: self.leads[d][node] for d in sorted(dramas) if node in self.leads.get(d, {})}

    def rank_connected(self, matches, leads_first=False):
        """많이 함께한 순서. leads_first 이면 횟수가 적어도 주요 출연자가 먼저다.

        횟수까지 같으면 정보 상자에 먼저 적힌 배우, 출연작이 많은 배우, 문서에 적힌 순서로 정한다.
        """
        def key(n):
            found, led = matches[n], self.led(n, matches[n])
            count, main = -sum(c for c, _ in found), -len(led)
            return (*((main, count) if leads_first else (count, main)), min(led.values(), default=99),
                    -self.degree[n, "ACTED_IN"], min(e.order for _, es in found for e in es))
        return sorted(matches, key=key)

    # ── 결이 비슷한 작가 ───────────────────────────────────────────
    def similar_writer(self, plan, idx):
        """장르와 소재가 가장 비슷한 다른 기준 작가와 그 작가의 작품. 없으면 (None, {})."""
        works = defaultdict(dict)
        for d, credited in idx["WROTE"].items():
            for w in credited:
                if w in WRITER_NODES:
                    works[w][d] = credited[w]
        asked = [n for c in plan["conditions"] for n in c["nodes"]]
        liked = {d for n in asked if n in works for d in works[n]} | {d for d in asked if d.startswith("Drama:")}
        skip = {w for w in works if w in asked or w in plan.get("leave_out", []) or set(works[w]) & {d for d in asked if d.startswith("Drama:")}}

        def features(dramas):
            return Counter(f for d in dramas for rel in ("HAS_GENRE", "HAS_THEME") for f in idx[rel][d])
        base = features(liked)
        spread = Counter(f for w in works for f in features(works[w]).keys())
        value = {f: n * (0.1 + math.log(len(WRITERS) / spread[f])) for f, n in base.items() if spread[f]}
        scores = {}
        for w in works.keys() - skip:
            mine = features(works[w])
            size = math.sqrt(sum(n * n for n in mine.values())) or 1
            scores[w] = sum(value[f] * mine[f] for f in value) / size
        scores = {w: s for w, s in scores.items() if s > 0}
        if not scores:
            return None, {}
        best = min(scores, key=lambda w: (-scores[w], w))
        matches = {}
        for d in works[best].keys() & self.allowed(plan):
            for rel in ("HAS_GENRE", "HAS_THEME"):
                for f, e in idx[rel][d].items():
                    if f not in value:
                        continue
                    via = max((x for x in liked if f in idx[rel][x]), key=lambda x: (self.awards[x], x))
                    lead = next(([works[w][via]] for w in sorted(skip) if w in asked and via in works[w]), [])
                    matches.setdefault(d, []).append((value[f] / 10, [*lead, idx[rel][via][f], e, works[best][d]]))
        return best, matches


def path_nodes(edges, start=None):
    """삼중항들을 이어진 순서의 길로 바꾼다: [노드, (방향, 관계), 노드, ...]"""
    if start is None:
        start = edges[0].h
        if len(edges) > 1 and edges[0].h in (edges[1].h, edges[1].t):
            start = edges[0].t
    path, here = [start], start
    for e in edges:
        forward = e.h == here
        here = e.t if forward else e.h
        path += [("→" if forward else "←", e.rel), here]
    return path
