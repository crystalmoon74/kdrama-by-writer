"""문서 80건에서 삼중항을 뽑아 data/triples.json 에 저장한다 (PRD 2단계).

    python extract.py --estimate        API를 부르지 않고 비용만 추정한다
    python extract.py --sample          표본 문서 5건만 뽑는다
    python extract.py                   전체를 뽑는다 (이미 뽑은 조각은 건너뛴다)

변경 전 스키마와 변경 후 스키마를 합친 관계를 한 번에 뽑는다. 전후 그래프는
같은 추출 결과에서 관계만 골라 만들므로, 두 그래프의 차이는 스키마에서만 생긴다.
API 키는 환경 변수 ANTHROPIC_API_KEY 로만 읽는다.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal, Optional

import anthropic
from pydantic import BaseModel, ValidationError

from drama_titles import clean_name, load_drama_titles, title_key

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CACHE = DATA / "cache" / "extract"

MODEL = os.environ.get("EXTRACT_MODEL", "claude-opus-5-6")
EFFORT = "low"
MAX_TOKENS = 32000        # 생각 토큰도 이 한도에 들어간다
CHUNK_CHARS = 5000
WORKERS = 8
# 100만 토큰당 달러 (입력, 출력). 2026-12-10 기준이며 요금표가 바뀌면 고친다
PRICES = {
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
# 작가, 배역 이름이 작가와 같은 드라마, 수상이 많은 드라마, 감독, 배우를 하나씩
SAMPLE = ["박해영 (작가)", "시그널 (드라마)", "우리들의 블루스", "김원석 (연출가)", "김지원 (배우)"]

# 관계마다 허용하는 (출발 타입들, 도착 타입). WORKED_WITH 는 뽑지 않고 build_graph.py 에서 계산한다
SCHEMA = {
    "WROTE": ({"Person"}, "Drama"),
    "DIRECTED": ({"Person"}, "Drama"),
    "ACTED_IN": ({"Person"}, "Drama"),
    "HAS_GENRE": ({"Drama"}, "Genre"),
    "HAS_THEME": ({"Drama"}, "Theme"),
    "SET_IN": ({"Drama"}, "Location"),
    "WON_AWARD": ({"Drama", "Person"}, "Award"),
    "PRODUCED_OR_DISTRIBUTED_BY": ({"Drama"}, "Organization"),
}
NodeType = Literal["Drama", "Person", "Genre", "Theme", "Award", "Organization", "Location"]
Relation = Literal["WROTE", "DIRECTED", "ACTED_IN", "HAS_GENRE", "HAS_THEME", "SET_IN",
                   "WON_AWARD", "PRODUCED_OR_DISTRIBUTED_BY"]
# 문서마다 다르게 적는 이름을 하나로 모은다. 띄어쓰기, 기호, 대소문자만 다른 이름은
# unify_spelling 이 알아서 모으므로 여기에는 적지 않는다
SAME_NAME = {
    "Drama": {
        "킹덤2": "킹덤", "킹덤 Part Ⅱ": "킹덤",      # 수집한 문서가 시즌 1과 2를 함께 다룬다
        "왕관을 쓰려는 자, 그 무게를 견뎌라 - 상속자들": "상속자들",
        "부부클리닉 - 사랑과 전쟁 Part Ⅰ": "부부클리닉 사랑과 전쟁",
        "KBS 드라마 스페셜 - 빨강사탕": "빨강 사탕",
        "드라마 스페셜 - 아직은 사랑할 시간": "아직은 사랑할 시간",
        "풀하우스 시즌1": "풀하우스",
        "내 친구는 아직 살아있다": "내 친구는 아직도 살아있다",
    },
    "Location": {"제주": "제주도"},
    "Organization": {
        "KBS2": "KBS", "KBS 2TV": "KBS", "KBS 1TV": "KBS", "KBS1": "KBS", "한국방송공사": "KBS",
        "KBS 드라마본부": "KBS", "KBS 예능본부": "KBS", "문화방송": "MBC",
        "SBS TV": "SBS", "SBS 드라마본부": "SBS",
        "Netflix": "넷플릭스", "NEXFILX": "넷플릭스", "SSL": "SLL",
        "골든썸홀딩스": "골든썸", "비에이엔터테인먼트": "BA엔터테인먼트", "넥스트엔터테인먼트월드": "NEW",
    },
    "Award": {
        "에이판 스타 어워즈": "APAN 스타 어워즈", "tvN10 Awards": "tvN 10 어워즈",
        "케이 드라마 스타 어워즈": "K-드라마 스타 어워즈", "드라마피버 어워드": "드라마 피버 어워즈",
        "SBS 사내 상반기 작품상 및 특별상 시상식": "SBS 상반기 작품상 및 특별상 시상식",
    },
    "Genre": {
        "로코": "로맨틱 코미디", "코믹": "코미디", "가족 드라마": "가족", "로맨틱 드라마": "로맨스",
        "휴먼 드라마": "휴먼", "휴머니즘": "휴먼", "의학": "메디컬", "공상과학": "SF", "범죄극": "범죄",
        "경찰 드라마": "경찰", "예능 드라마": "예능", "청춘시트콤": "시트콤", "퓨전사극": "퓨전 사극",
        "하이틴 드라마": "하이틴", "하이틴 로맨스": "하이틴",
    },
}
# 원문에 있지만 그래프에 넣지 않는 이름
NOT_ENTITY = {
    "SBS 프라하의 연인 종방연", "주한 체코대사관저",        # 시상식이 아니라 감사패를 받은 자리
    "앰블린 엔터테인먼트", "TailsaTheLeTTerTCaT 텔레비전",  # 《눈물의 여왕》 제작사 칸에 끼어든 잘못된 내용
}
# 위키백과 링크가 없어 people.json 으로는 나누지 못하는 동명이인. (이름, 관계, 드라마)
PERSON_FIX = {
    ("이민호", "DIRECTED", "멋진 친구들"): "이민호 (연출가)",
    ("최수영", "WROTE", "멋진 친구들"): "최수영 (작가)",
    ("김수현", "WROTE", "엄마가 뿔났다"): "김수현 (작가)",
    ("김영민", "DIRECTED", "싸인"): "김영민 (연출가)",
    ("이동훈", "DIRECTED", "프로듀사"): "이동훈 (연출가)",
    ("김혜정", "WROTE", "우리를 행복하게 하는 몇 가지 질문"): "김혜정 (작가)",
    ("이선희", "WROTE", "우리를 행복하게 하는 몇 가지 질문"): "이선희 (작가)",
}
PROPS = ("year", "category", "work", "character", "role")


class Triple(BaseModel):
    head: str
    head_type: NodeType
    relation: Relation
    tail: str
    tail_type: NodeType
    year: Optional[str] = None
    category: Optional[str] = None
    work: Optional[str] = None
    character: Optional[str] = None
    role: Optional[str] = None


class Extraction(BaseModel):
    triples: list[Triple]


SYSTEM = """한국 드라마 위키백과 문서의 일부를 읽고 지식 그래프에 넣을 삼중항을 뽑는다.

관계와 방향:
- WROTE: Person -> Drama. 극본을 썼다. role 에 극본, 공동 극본, 원작, 크리에이터 가운데 하나를 적는다.
- DIRECTED: Person -> Drama. 연출했다.
- ACTED_IN: Person -> Drama. 출연했다. character 에 배역 이름을 적는다.
- HAS_GENRE: Drama -> Genre. 스릴러, 로맨스처럼 짧게 쓴다.
- HAS_THEME: Drama -> Theme. 이야기의 소재다. 복수, 시간여행처럼 짧게 쓰고 작품마다 5개 이하로 고른다.
- SET_IN: Drama -> Location. 이야기의 배경 장소다. 촬영지나 방송 지역은 아니다.
- WON_AWARD: Drama 또는 Person -> Award. 실제로 받은 상만 뽑고 후보는 뺀다. year 에 연도, category 에 부문, work 에 수상작을 적는다.
- PRODUCED_OR_DISTRIBUTED_BY: Drama -> Organization. 제작사, 방송사, 배급사다.

규칙:
1. 글에 적힌 사실만 뽑는다. 알고 있는 지식으로 채우지 않는다. 해당하는 값이 글에 없는 속성은 null 로 둔다.
2. 맨 앞의 [문서 제목] 이 이 글이 다루는 대상이다. 배역 목록처럼 작품 이름이 따로 없는 부분은 그 작품에 속한다.
3. 이름은 글의 표기 그대로 쓰고 《》 같은 기호, 조사, 괄호 설명은 뗀다. 문서 제목의 드라마도 괄호를 뗀 이름으로 쓴다.
4. "배우 이름 : 배역 이름 역" 형식에서 앞이 배우, 뒤가 배역이다. 배역은 Person 노드로 만들지 않는다. 배역 이름이 실제 작가나 배우와 같아도 배역일 뿐이다.
5. 출연자는 배역 이름이 있는 사람만 뽑는다. "형사 역", "앵커 역"처럼 이름 없는 단역은 뺀다. 아역과 특별출연은 배역 이름이 있으면 넣는다.
6. Award 는 시상식 이름만 쓴다. "제52회 백상예술대상 TV부문 작품상"은 tail 이 백상예술대상, category 가 TV부문 작품상이다.
7. 드라마만 Drama 로 뽑는다. 영화, 예능, 연극, 음반에 대한 출연과 연출은 뺀다. 드라마가 아닌 작품으로 받은 상도 뺀다.
8. 드라마, 배우, 작품 같은 일반명사는 노드로 만들지 않는다.
9. 뽑을 것이 없으면 빈 목록을 낸다."""


# ── 문서를 조각으로 나누기 ─────────────────────────────────────────

def split_text(text, limit=CHUNK_CHARS):
    """줄 경계에서 나눈다. 배역 한 줄이 두 조각으로 갈라지지 않게 하려는 것이다."""
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        if current and len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current.strip():
        chunks.append(current)
    return chunks


def load_tasks(titles=None):
    docs = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]
    if titles:
        missing = set(titles) - {d["title"] for d in docs}
        if missing:
            sys.exit(f"manifest.json 에 없는 문서: {', '.join(sorted(missing))}")
        docs = [d for d in docs if d["title"] in titles]
    tasks = []
    for d in docs:
        # 첫 줄은 '# 제목' 이라 뺀다. 제목은 조각마다 앞에 다시 붙인다
        body = (DATA / d["file"]).read_text(encoding="utf-8").split("\n", 1)[1]
        for i, piece in enumerate(split_text(body)):
            tasks.append({"doc": d["title"], "part": i,
                          "text": f"[문서 제목] {d['title']}\n[문서 유형] {d['type']}\n\n{piece}"})
    return tasks


# ── Claude 호출 ────────────────────────────────────────────────────

def cache_path(task):
    """모델, 지침, 글 가운데 하나라도 바뀌면 다른 파일이 되어 다시 뽑는다."""
    key = "\0".join([MODEL, EFFORT, SYSTEM, json.dumps(Extraction.model_json_schema(), sort_keys=True), task["text"]])
    return CACHE / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"


def request_params(task):
    params = {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": task["text"]}],
        "output_config": {"effort": EFFORT, "format": {
            "type": "json_schema", "schema": anthropic.transform_schema(Extraction)}},
    }
    if not MODEL.startswith("claude-haiku"):
        # 안전 분류기가 요청을 거절하면 같은 호출 안에서 다른 모델이 이어받는다
        params |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    return params


def extract_one(client, task):
    path = cache_path(task)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")) | {"cached": True}
    error = None
    usage = [0, 0]
    for _ in range(2):    # 스키마에 맞지 않는 출력은 한 번 더 부르면 성공할 수 있다
        try:
            with client.beta.messages.stream(**request_params(task)) as stream:
                msg = stream.get_final_message()
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.BadRequestError):
            raise         # 모든 조각이 똑같이 실패하므로 바로 멈춘다
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
            error = f"{type(e).__name__}"
            break         # SDK가 이미 다시 시도한 뒤다
        usage[0] += msg.usage.input_tokens
        usage[1] += msg.usage.output_tokens
        if msg.stop_reason != "end_turn":
            error = f"stop_reason={msg.stop_reason}"
            continue
        text = [b.text for b in msg.content if b.type == "text"][-1]
        try:
            triples = Extraction.model_validate_json(text).model_dump(exclude_none=True)["triples"]
        except ValidationError as e:
            error = f"형식 오류 {e.error_count()}건"
            continue
        result = {"doc": task["doc"], "part": task["part"], "model": msg.model,
                  "usage": usage, "triples": triples}
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return result
    return {"doc": task["doc"], "part": task["part"], "usage": usage, "triples": [], "error": error}


# ── 정리: 이름 다듬기, 스키마 검사, 원문 대조 ─────────────────────

def squash(text):
    return re.sub(r"\s+", "", text)


def spelling_key(name):
    return title_key(name).lower() or name


def unify_spelling(found):
    """띄어쓰기, 기호, 대소문자만 다른 이름을 가장 많이 쓴 표기로 모은다. 사람 이름은 건드리지 않는다."""
    counts = {}
    for t in found:
        for name, kind in ((t["h"], t["h_type"]), (t["t"], t["t_type"])):
            counts.setdefault((kind, spelling_key(name)), Counter())[name] += 1
    best = {k: max(c, key=lambda n: (c[n], n)) for k, c in counts.items()}
    # 수집한 드라마는 문서 제목을 쓰고, 사람이 정한 이름은 그대로 따른다
    best |= {("Drama", spelling_key(t)): t for t in load_drama_titles().values()}
    for kind, names in SAME_NAME.items():
        for old, new in names.items():
            best[kind, spelling_key(new)] = best[kind, spelling_key(old)] = new
    return lambda name, kind: name if kind == "Person" else best.get((kind, spelling_key(name)), name)


def person_finder():
    """이름이 같은 사람을 나누는 함수를 돌려준다. 근거는 link_people.py 가 모은 위키백과 링크다."""
    people = json.loads((DATA / "people.json").read_text(encoding="utf-8"))
    job = {"WROTE": "작가", "DIRECTED": "연출가", "ACTED_IN": "배우"}

    def find(name, relation, drama, character, doc):
        """(누구인지, 확실한지). 근거가 모자라면 이름을 그대로 둔다."""
        if (name, relation, drama) in PERSON_FIX:
            return PERSON_FIX[name, relation, drama], True
        same = people["candidates"].get(name)
        if not same:
            return name, True
        if doc in same:                                  # 그 사람을 다루는 문서
            return doc, True
        links = people["links"].get(doc, {}).get(name, [])
        if character:                                    # 배역이 적힌 줄의 링크가 가장 정확하다
            exact = {p for p, line in links if squash(character) in squash(line)}
            if len(exact) == 1:
                return exact.pop(), True
        fits = lambda p: relation not in job or job[relation] in people["roles"].get(p, [])
        linked = {p for p, _ in links}
        if len(linked) > 1:
            linked = {p for p in linked if fits(p)}
        if len(linked) == 1:
            return linked.pop(), True
        left = [p for p in same if fits(p)]
        return (left[0], False) if relation in ("WROTE", "DIRECTED") and len(left) == 1 else (name, False)
    return find


def tidy(results, tasks):
    """삼중항을 정리한다. 버린 것은 이유별로 세어 돌려준다."""
    sources = {(t["doc"], t["part"]): squash(t["text"]) for t in tasks}
    found, dropped = [], Counter()
    for r in results:
        source = sources[(r["doc"], r["part"])]
        for t in r["triples"]:
            head, tail = clean_name(t["head"]), clean_name(t["tail"])
            heads, tail_type = SCHEMA[t["relation"]]
            if not head or not tail or head == tail:
                dropped["빈 이름이거나 자기 자신"] += 1
                continue
            if t["head_type"] not in heads or t["tail_type"] != tail_type:
                dropped["스키마에 없는 방향이나 타입"] += 1
                continue
            # 소재와 장르는 요약한 말일 수 있어 원문 대조에서 뺀다
            names = [head] if t["relation"] in ("HAS_THEME", "HAS_GENRE") else [head, tail]
            if any(squash(n) not in source for n in names):
                dropped["원문에 없는 이름"] += 1
                continue
            if head in NOT_ENTITY or tail in NOT_ENTITY:
                dropped["넣지 않기로 한 이름"] += 1
                continue
            props = {k: t[k].strip() for k in PROPS if t.get(k) and t[k].strip()}
            if "work" in props:
                props["work"] = clean_name(props["work"])
            found.append({"h": head, "h_type": t["head_type"], "r": t["relation"],
                          "t": tail, "t_type": t["tail_type"], "props": props, "doc": r["doc"]})

    same_name, who = unify_spelling(found), person_finder()
    for t in found:
        t["h"], t["t"] = same_name(t["h"], t["h_type"]), same_name(t["t"], t["t_type"])
        if "work" in t["props"]:
            t["props"]["work"] = same_name(t["props"]["work"], "Drama")
        t["name"], t["sure"] = t["h"], True
        if t["h_type"] == "Person":
            drama = t["props"].get("work") if t["r"] == "WON_AWARD" else t["t"]
            t["h"], t["sure"] = who(t["name"], t["r"], drama, t["props"].get("character"), t["doc"])
    # 한 문서에서 누구인지 밝혀졌으면, 같은 내용을 적은 다른 문서에도 적용한다
    known = {}
    for t in found:
        if t["sure"]:
            known.setdefault((t["name"], t["r"], t["t"]), set()).add(t["h"])
    merged = {}
    for t in found:
        same = known.get((t["name"], t["r"], t["t"]), ())
        if not t["sure"] and len(same) == 1:
            t["h"] = next(iter(same))
        # 같은 상을 여러 번 받을 수 있으므로 수상은 속성까지 같아야 같은 것으로 본다
        key = (t["h"], t["r"], t["t"])
        if t["r"] == "WON_AWARD":
            key += tuple(t["props"].get(k) for k in ("year", "category", "work"))
        if key in merged:
            merged[key]["props"] = t["props"] | merged[key]["props"]
            if t["doc"] not in merged[key]["sources"]:
                merged[key]["sources"].append(t["doc"])
        else:
            merged[key] = {k: t[k] for k in ("h", "h_type", "r", "t", "t_type", "props")} | {"sources": [t["doc"]]}
    return list(merged.values()), dropped


# ── 비용 ───────────────────────────────────────────────────────────

def cost(model, tokens_in, tokens_out):
    price_in, price_out = PRICES[model]
    return tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out


def print_estimate(tasks):
    """어림값이다. 한국어 1글자를 1토큰, 조각마다 지침과 스키마 2,200토큰으로 잡는다.
    출력은 입력 글자 수의 0.8~1.2배로 본다. Opus 5.6 표본 5건에서는 0.93배였다."""
    chars = sum(len(t["text"]) for t in tasks)
    tokens_in = chars + len(tasks) * 2200
    print(f"문서 {len({t['doc'] for t in tasks})}건, 조각 {len(tasks)}개, 입력 약 {tokens_in:,}토큰")
    for model in PRICES:
        print(f"  {model:18s} 약 ${cost(model, tokens_in, chars * 0.8):.2f} ~ ${cost(model, tokens_in, chars * 1.2):.2f}")


def main():
    ap = argparse.ArgumentParser(description="문서에서 삼중항을 뽑는다")
    ap.add_argument("--estimate", action="store_true", help="API를 부르지 않고 비용만 추정")
    ap.add_argument("--sample", action="store_true", help="표본 문서 5건만 실행")
    args = ap.parse_args()

    tasks = load_tasks(SAMPLE if args.sample else None)
    if args.estimate:
        return print_estimate(tasks)
    if MODEL not in PRICES:
        sys.exit(f"PRICES 에 {MODEL} 요금을 먼저 적어 주세요")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("환경 변수 ANTHROPIC_API_KEY 가 없습니다")

    CACHE.mkdir(parents=True, exist_ok=True)
    client = anthropic.Anthropic()
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = [pool.submit(extract_one, client, t) for t in tasks]
        try:
            results = [f.result() for f in futures]
        except anthropic.APIStatusError as e:
            pool.shutdown(cancel_futures=True)
            sys.exit(f"API가 요청을 거부했습니다 ({e.status_code}): {e.message}")

    triples, dropped = tidy(results, tasks)
    out = DATA / ("triples_sample.json" if args.sample else "triples.json")
    out.write_text(json.dumps(triples, ensure_ascii=False, indent=1), encoding="utf-8")

    failed = [r for r in results if r.get("error")]
    fresh = [r for r in results if not r.get("cached")]
    tokens_in, tokens_out = (sum(r["usage"][i] for r in fresh) for i in (0, 1))
    print(f"조각 {len(tasks)}개 (저장된 결과 {len(tasks) - len(fresh)}개), 실패 {len(failed)}개")
    print(f"이번 사용량: 입력 {tokens_in:,} / 출력 {tokens_out:,}토큰, 약 ${cost(MODEL, tokens_in, tokens_out):.2f}")
    print(f"삼중항 {len(triples)}개 → {out.relative_to(ROOT)}")
    print("관계별:", dict(Counter(t["r"] for t in triples).most_common()))
    print("버린 것:", dict(dropped))
    for r in failed:
        print(f"  실패: {r['doc']} {r['part'] + 1}번째 조각 ({r['error']})")
    if failed:
        sys.exit(1)       # 다시 실행하면 실패한 조각만 부른다


if __name__ == "__main__":
    main()
