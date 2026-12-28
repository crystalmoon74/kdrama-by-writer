"""작가 기준 한국드라마 추천 에이전트의 웹 화면.

    streamlit run app.py

API 키는 환경 변수나 플랫폼의 비밀 설정(ANTHROPIC_API_KEY)에서 읽는다.
"""
import datetime
import json
import os
import re
import sys
import threading
from html import escape
from pathlib import Path
from urllib.parse import quote

import streamlit as st

ROOT = Path(__file__).parent
MAX_PER_SESSION, MAX_PER_DAY, MAX_SAVED = 20, 300, 500

st.set_page_config(page_title="K-drama by writer", page_icon=":material/movie:", layout="wide", initial_sidebar_state="collapsed")
try:                                       # 배포한 곳에서는 플랫폼의 비밀 설정에 키가 있다
    os.environ.setdefault("ANTHROPIC_API_KEY", st.secrets["ANTHROPIC_API_KEY"])
except (FileNotFoundError, KeyError):
    pass

import fresh                                              # noqa: E402

VERSION = fresh.load_agent().loaded_from
from agent import MAX_QUESTION, build_agent, resources   # noqa: E402
from names import REL_LABEL                               # noqa: E402

explorer = st.components.v1.declare_component("triple_explorer", path=str(ROOT / "explorer"))

TEXT = {
    "en": {
        "ask": "Ask", "explore": "Explore the graph", "title": "Find your next <span class='keep'>K-drama</span> <mark>by its writer</mark>",
        "sub": "Ask about a drama, an actor or a writer. Every answer comes with the facts behind it.",
        "place": "Who wrote Goblin, and what else did they write?", "go": "Ask", "try": "Try one of these",
        "graph": "Graph version", "before": "Before", "after": "After",
        "graph_help": "“After” adds who wrote each drama and who works together often. “Before” has places instead.",
        "steps": {"route": "Reading your question", "find_seeds": "Finding the names", "expand": "Following relations",
                  "recommend": "Ranking what fits", "synthesize": "Writing the answer", "no_evidence": "Checking the evidence"},
        "path": "How it connects", "sources": "Sources", "by": "Written by", "view": "View in graph", "awards": "awards",
        "evidence": "Evidence graph", "evidence_sub": "Only the relations used for this answer. Hover or tap a line for details.",
        "everyone": "See the full list ({n})", "all_cols": ["Name", "Why", "Main cast"], "drama_cols": ["Drama", "Year", "Genres"], "triples": "Triples used", "cols": ["From", "Relation", "To", "Details", "Source"],
        "on_before": "Answered with the “Before” graph.",
        "explore_title": "Explore every relation", "explore_sub": "Pick a centre, then follow the lines to dramas, people, genres and awards.",
        "long": f"Please keep your question under {MAX_QUESTION} characters.",
        "session": f"You have reached the limit of {MAX_PER_SESSION} questions for this visit. You can still explore the graph.",
        "day": "This app has reached its question limit for today. Please come back tomorrow. You can still explore the graph.",
        "error": "Something went wrong. Please try again in a moment.",
        "foot": "Data: Korean Wikipedia, {n} articles, <a href='https://creativecommons.org/licenses/by-sa/4.0/'>CC BY-SA 4.0</a>. "
                "Covers dramas by Kim Eun-sook, Park Ji-eun, Kim Eun-hee, Noh Hee-kyung and Park Hae-young. "
                "Your question is sent to Anthropic (Claude API) to write the answer, so please leave out personal information.",
        "props": {"year": "year", "category": "category", "work": "for", "character": "role", "role": "credit", "count": "dramas together",
                  "works": "dramas", "as": "job"},
        "examples": ["Recommend other dramas by the writer of Goblin.", "Which actors have worked with Kim Eun-sook more than once?",
                     "Which drama did Kim Eun-hee make with a director of Park Hae-young’s dramas?",
                     "What else has Kim Ji-won from My Liberation Notes been in?", "Which dramas share a genre with My Love from the Star?"],
    },
    "ko": {
        "ask": "질문하기", "explore": "관계 탐색", "title": "<mark>작가로 찾는</mark> 다음 한국드라마",
        "sub": "드라마나 배우, 작가를 물어보세요. 모든 답에 근거를 함께 보여 드립니다.",
        "place": "도깨비를 쓴 작가의 다른 드라마는?", "go": "질문", "try": "이렇게 물어보세요",
        "graph": "그래프 버전", "before": "변경 전", "after": "변경 후",
        "graph_help": "변경 후 그래프에는 집필 관계와 협업 관계가 있습니다. 변경 전 그래프에는 그 대신 배경 장소가 있습니다.",
        "steps": {"route": "질문 읽는 중", "find_seeds": "이름 찾는 중", "expand": "관계 조회 중",
                  "recommend": "순위 정하는 중", "synthesize": "추천 작성 중", "no_evidence": "근거 확인 중"},
        "path": "이어진 경로", "sources": "출처", "by": "작가", "view": "그래프에서 보기", "awards": "회 수상",
        "evidence": "근거 그래프", "evidence_sub": "이 답에 쓴 관계만 보여 줍니다. 선에 마우스를 올리거나 누르면 자세한 내용이 나옵니다.",
        "everyone": "전체 목록 보기 ({n})", "all_cols": ["이름", "이유", "주요 출연"], "drama_cols": ["작품", "연도", "장르"], "triples": "조회한 삼중항", "cols": ["시작", "관계", "끝", "속성", "출처"],
        "on_before": "변경 전 그래프로 답했습니다.",
        "explore_title": "모든 관계 둘러보기", "explore_sub": "가운데 놓을 이름을 고르고 드라마, 사람, 장르, 수상으로 이어진 선을 따라가 보세요.",
        "long": f"질문은 {MAX_QUESTION}자까지 쓸 수 있습니다.",
        "session": f"한 번 방문에 {MAX_PER_SESSION}개까지 질문할 수 있습니다. 관계 탐색은 계속 쓸 수 있습니다.",
        "day": "오늘 받을 수 있는 질문 수를 모두 채웠습니다. 내일 다시 찾아 주세요. 관계 탐색은 계속 쓸 수 있습니다.",
        "error": "문제가 생겼습니다. 잠시 뒤에 다시 시도해 주세요.",
        "foot": "자료: 한국어 위키백과 문서 {n}건, <a href='https://creativecommons.org/licenses/by-sa/4.0/deed.ko'>CC BY-SA 4.0</a>. "
                "김은숙, 박지은, 김은희, 노희경, 박해영 작가의 드라마를 다룹니다. "
                "답을 쓰기 위해 질문을 Anthropic(Claude API)으로 보내므로 개인정보는 적지 말아 주세요.",
        "props": {"year": "연도", "category": "부문", "work": "작품", "character": "배역", "role": "역할", "count": "함께한 작품 수",
                  "works": "함께한 작품", "as": "맡은 일"},
        "examples": ["도깨비를 쓴 작가의 다른 드라마는?", "김은숙 작가와 두 번 이상 작업한 배우는?",
                     "박해영 작가 드라마를 연출한 감독이 김은희 작가와 만든 드라마는?",
                     "나의 해방일지에 나온 김지원이 출연한 다른 드라마는?", "별에서 온 그대와 장르가 같은 드라마는?"],
    },
}

# 포인트 색은 두 가지다. 체리(--pt)는 첫 화면과 고른 버튼에, 버터(--pop)는 질문 버튼과 관계 이름에 쓴다
VALUES_EN = {"배우": "actor", "연출": "director", "극본": "writer", "공동 극본": "co-writer", "원작": "original story", "크리에이터": "creator", "공동연출": "co-director"}

CSS = """<style>
:root{--pt:#cc2446;--pop:#ffd84d;--ink:#1a1416}
.stApp{--hot:light-dark(#c2203f,#ff8a9c);--tint:light-dark(#fdf1f3,#241b1e)}
.st-key-hero{background:var(--pt);border-radius:36px;padding:clamp(1.1rem,3vw,1.6rem) clamp(1rem,4vw,3rem)}
.st-key-hero:has(h1){padding-block:clamp(2.2rem,6vw,4.6rem) clamp(1.4rem,4vw,3.2rem)}
.st-key-hero h1,.st-key-hero p.lead{color:#fff;opacity:1}
.st-key-hero mark{background:var(--pop);color:var(--ink);border-radius:.22em;padding:0 .16em;-webkit-box-decoration-break:clone;box-decoration-break:clone}
.st-key-hero [data-testid=stForm]{background:#fff;border-color:#fff}
.st-key-hero input{color:var(--ink)!important;-webkit-text-fill-color:var(--ink);caret-color:var(--pt)}
.st-key-hero input::placeholder{color:#6b5f62!important;-webkit-text-fill-color:#6b5f62}
.st-key-hero [data-testid=stBaseButton-primaryFormSubmit]{background:var(--pop);border-color:var(--pop);color:var(--ink)}
.st-key-hero [data-testid=stBaseButton-primaryFormSubmit]:hover{background:#ffe27a;border-color:#ffe27a}
.st-key-hero [data-testid=stBaseButton-primaryFormSubmit] p{color:var(--ink);font-weight:700}
[data-testid=stButtonGroup] [role=radio][aria-checked=true]{background:var(--pt)!important;border-color:var(--pt)!important}
[data-testid=stButtonGroup] [role=radio][aria-checked=true] p{color:#fff!important;font-weight:650}
.st-key-examples button:hover,[class*=st-key-view] button:hover{border-color:var(--hot);color:var(--hot)}
.brand b{color:var(--hot);font-weight:700}
.rel{background:var(--pop);color:var(--ink);border-radius:999px;padding:.05em .55em;font-size:.76rem;font-weight:650;white-space:nowrap}
[data-testid=stHeader]{background:transparent}
.block-container{max-width:1160px;padding:1.2rem 1.5rem 3rem}
h1.hero,h1.sub{font-weight:750;letter-spacing:-.035em;line-height:1.08;text-wrap:balance;padding:0;margin:0}
h1.hero{font-size:clamp(2.1rem,5.4vw,3.9rem);text-align:center}
h1.sub{font-size:clamp(1.7rem,3.4vw,2.5rem)}
p.lead{font-size:1.1rem;opacity:.72;margin:.7rem 0 0;text-wrap:pretty}
h1.hero,h1.sub,p.lead,.answer{word-break:keep-all}
p.lead.mid{text-align:center;margin-bottom:1rem}
.brand{font-weight:700;letter-spacing:-.02em;font-size:1.05rem;white-space:nowrap}
.keep{white-space:nowrap}
.st-key-top{align-items:center}
.st-key-asker,.st-key-below{max-width:760px;margin:0 auto}
.st-key-asker [data-testid=stForm]{border-radius:32px;padding:.5rem .5rem .5rem .9rem}
.st-key-asker input{font-size:1.05rem}
.st-key-asker [data-testid=stForm] [data-testid=stTextInput] *{background:transparent;border-color:transparent;box-shadow:none}
.st-key-asker [data-testid=stForm]:focus-within{box-shadow:0 0 0 3px var(--pop)}
[data-testid=InputInstructions]{display:none}
.st-key-examples{gap:.5rem;justify-content:center}
.st-key-examples button{text-align:left}
.st-key-examples button p{white-space:normal}
.asked{color:var(--hot);font-weight:650;margin:2.2rem 0 .3rem}
.answer{font-size:1.22rem;line-height:1.6;letter-spacing:-.01em;max-width:46em;margin:0 0 1.2rem;overflow-wrap:anywhere}
[class*=st-key-card]{background:var(--tint);border-radius:24px;padding:1.3rem 1.3rem 1.1rem;justify-content:space-between}
.card h3{font-size:1.3rem;letter-spacing:-.02em;margin:0;padding:0;line-height:1.25}
.card .meta{opacity:.72;font-size:.92rem;margin:.25rem 0 .7rem}
.card .why{margin:0 0 .8rem;line-height:1.5}
.card .k{font-size:.82rem;opacity:.72}
.card .v{margin:0 0 .6rem;font-size:.88rem;line-height:1.5;overflow-wrap:anywhere}
.card a{color:var(--hot)}
h2.part{font-size:1.35rem;letter-spacing:-.02em;margin:1.6rem 0 0;padding:0}
.foot{margin-top:3rem;padding-top:1rem;border-top:1px solid color-mix(in srgb,currentColor 18%,transparent);font-size:.85rem;opacity:.75;line-height:1.55}
.foot a{color:inherit}
@media(max-width:640px){.st-key-top>:nth-child(2){order:3}.block-container{padding:.8rem 1rem 2rem}.answer{font-size:1.08rem}}
/* Streamlit Cloud가 붙이는 메뉴(위)와 배지(아래)가 버튼과 글을 가리지 않게 한다 */
[data-testid=stHeader],[data-testid=stToolbar]{pointer-events:none}
[data-testid=stToolbarActions],[data-testid=stMainMenu]{pointer-events:auto;background:light-dark(#fff,#111113);border-radius:8px}
.stApp:has([data-testid=stToolbarActionButton]) .block-container{padding-top:3.6rem;padding-bottom:5.5rem}
</style>"""


class Shared:
    """모든 방문자가 함께 쓰는 것: 하루 질문 수와 저장한 답."""

    def __init__(self):
        self.lock, self.day, self.count, self.saved = threading.Lock(), None, 0, {}

    def take(self):
        today = datetime.datetime.now(datetime.timezone.utc).date()
        with self.lock:
            if self.day != today:
                self.day, self.count = today, 0
            if self.count >= MAX_PER_DAY:
                return False
            self.count += 1
            return True

    def save(self, key, state):
        with self.lock:
            if len(self.saved) >= MAX_SAVED:
                self.saved.pop(next(iter(self.saved)))
            self.saved[key] = state


@st.cache_resource
def shared():
    return Shared()


@st.cache_data
def documents(version=VERSION):
    docs = json.loads((ROOT / "data" / "manifest.json").read_text(encoding="utf-8"))["docs"]
    return {d["title"]: "https://ko.wikipedia.org/wiki/" + quote(d["title"].replace(" ", "_")) for d in docs}


def answer(question, graph, t):
    """(결과, 안내 문구). 같은 질문은 저장한 답을 쓰고, 한도를 넘으면 부르지 않는다."""
    question = " ".join(question.split())
    if len(question) > MAX_QUESTION:
        return None, t["long"]
    key = (question.casefold(), graph, VERSION)
    if key in shared().saved:
        return shared().saved[key], ""
    if st.session_state.asked >= MAX_PER_SESSION:
        return None, t["session"]
    if not shared().take():
        return None, t["day"]
    st.session_state.asked += 1
    state = {"question": question, "graph": graph}
    try:
        with st.status(t["steps"]["route"], expanded=False) as status:
            following = {"route": "find_seeds", "find_seeds": "expand", "expand": "recommend", "recommend": "synthesize"}
            for chunk in build_agent().stream(state, stream_mode="updates"):
                for node, update in chunk.items():
                    state |= update or {}
                    status.update(label=t["steps"].get("no_evidence" if state.get("problem") else following.get(node, "synthesize")))
        # 끝나면 진행 표시를 남기지 않는다. 답은 rerun 뒤에 그린다
    except Exception as e:                  # 방문자에게 내부 오류를 보이지 않는다
        print(f"answer: {type(e).__name__}: {e}", file=sys.stderr)
        return None, t["error"]
    if state.get("written_by") == "model" or (state.get("problem") or ("",))[0] in ("name", "relation", "empty", "ambiguous", "scope") \
            or state.get("plan", {}).get("check"):
        shared().save(key, state)           # 일시적인 오류로 나온 답은 저장하지 않는다
    return state, ""


# ── 버튼이 하는 일 ─────────────────────────────────────────────────

def use_example(text):
    st.session_state.question, st.session_state.pending = text, text


def submit():
    st.session_state.pending = st.session_state.question


def open_in_graph(node, path, graph):
    nodes = [n for n in path if isinstance(n, str)]
    st.session_state.focus = {"focus": node, "path": nodes, "graph": graph, "seq": st.session_state.get("focus", {}).get("seq", 0) + 1}
    st.session_state.view = "explore"


# ── 화면 ───────────────────────────────────────────────────────────

def chips(path):
    """경로에서 관계 이름만 색 조각으로 바꾼다."""
    return re.sub("|".join(sorted(REL_LABEL, key=len, reverse=True)), lambda m: f"<span class='rel'>{m[0]}</span>", escape(path))


def card(i, pick, state, t, lang):
    docs, g = documents(), resources(state["graph"])[0].g
    own = [g.nodes[n].get("doc") for n in [pick["node"], *sum(pick["path_nodes"][:2], [])] if isinstance(n, str)]    # 경로에 나온 문서를 먼저 보여 준다
    sources = sorted(pick["sources"], key=lambda s: own.index(s) if s in own else len(own))
    with st.container(key=f"card{i}", height="stretch"):
        meta = " · ".join(x for x in [pick["year"], f"{t['by']} {', '.join(pick['writers'])}" if pick["writers"] else "",
                                      ", ".join(pick["genres"][:3]),
                                      (f"{pick['awards']} {t['awards']}" if lang == "en" else f"{pick['awards']}{t['awards']}") if pick["awards"] else ""] if x)
        links = ", ".join(f"<a href='{escape(docs[s], quote=True)}' target='_blank' rel='noopener'>{escape(s)}</a>" if s in docs else escape(s)
                          for s in sources[:3])
        routes = "".join(f"<div class='v'>{chips(p)}</div>" for p in pick["paths"][:2])      # 조건이 둘이면 경로도 둘이다
        st.html(f"<div class='card'><h3>{escape(pick['title'])}</h3><div class='meta'>{escape(meta)}</div>"
                f"<p class='why'>{'<br>'.join(escape(w) for w in pick['why'][:2])}</p><div class='k'>{t['path']}</div>{routes}"
                f"<div class='k'>{t['sources']}</div><div class='v'>{links}</div></div>")
        st.button(t["view"], key=f"view{i}", icon=":material/hub:", on_click=open_in_graph, args=(pick["node"], max(pick["path_nodes"][:2], key=len), state["graph"]))


def result(state, t, lang):
    st.html(f"<p class='asked'>{escape(state['question'])}</p><p class='answer'>{escape(state['answer'])}</p>")
    if state["graph"] == "before":
        st.caption(t["on_before"])
    picks = state["picks"]
    for row in range(0, len(picks), 3):
        for i, (col, pick) in enumerate(zip(st.columns(3 if len(picks) > 1 else [2, 1, 1]), picks[row:row + 3]), row):
            with col:
                card(i, pick, state, t, lang)
    if state.get("everyone"):
        dramas = state["plan"]["target"] != "connected"      # 드라마를 추천했으면 나머지 작품도 바로 보이게 펼쳐 둔다
        with st.expander(t["everyone"].format(n=len(state["everyone"])), expanded=dramas):
            cols = t["drama_cols"] if dramas else t["all_cols"] if any(row[2] for row in state["everyone"]) else t["all_cols"][:2]
            st.dataframe([dict(zip(cols, row)) for row in state["everyone"]], hide_index=True, width="stretch",
                         height=35 * (min(len(state["everyone"]), 30) + 1) + 3)      # 표 안에서 스크롤하지 않고 30줄까지 보인다
    if not state["triples"]:
        return
    st.html(f"<h2 class='part'>{t['evidence']}</h2><p class='lead' style='font-size:.95rem;margin-top:.2rem'>{t['evidence_sub']}</p>")
    explorer(lang=lang, graph=state["graph"], evidence=[[x["h"], x["r"], x["t"]] for x in state["triples"]], key="evidence")
    names = resources(state["graph"])[1]

    def detail(props):
        def show(k, v):
            items = v if isinstance(v, list) else [v]
            return ", ".join(names.label(f"Drama:{x}", lang) if k in ("work", "works") and names.en.get(f"Drama:{x}") else VALUES_EN.get(x, str(x)) if lang == "en" else str(x) for x in items)
        return " · ".join(f"{t['props'].get(k, k)}: {show(k, v)}" for k, v in props.items())
    rows = [[names.label(x["h"], lang), REL_LABEL[x["r"]][lang == "ko"], names.label(x["t"], lang), detail(x["props"]), ", ".join(x["sources"][:3])]
            for x in state["triples"]]
    with st.expander(f"{t['triples']} ({len(rows)})"):
        st.dataframe([dict(zip(t["cols"], r)) for r in rows], hide_index=True, width="stretch")


def ask_view(t, lang):
    shown = st.session_state.get("result")
    with st.container(key="hero"):
        if not shown:
            st.html(f"<h1 class='hero'>{t['title']}</h1><p class='lead mid'>{t['sub']}</p>")
        with st.container(key="asker"), st.form("ask", enter_to_submit=True):
            box, button = st.columns([5, 1], vertical_alignment="center")
            box.text_input(t["ask"], key="question", placeholder=t["place"], max_chars=MAX_QUESTION, label_visibility="collapsed")
            button.form_submit_button(t["go"], type="primary", width="stretch", on_click=submit)
    with st.container(key="below"):
        with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="center"):
            st.segmented_control(t["graph"], ["before", "after"], key="graph", required=True, format_func=t.get, help=t["graph_help"])
        slot = st.empty()
        if not shown:
            st.caption(t["try"], text_alignment="center")
            with st.container(key="examples", horizontal=True):
                for i, text in enumerate(t["examples"]):
                    st.button(text, key=f"ex{i}", on_click=use_example, args=(text,))
    pending = (st.session_state.pop("pending", "") or "").strip()
    if pending:
        with slot.container():
            state, notice = answer(pending, st.session_state.graph, t)
        st.session_state.notice = notice
        if state:
            st.session_state.result = state
        st.rerun()
    if st.session_state.get("notice"):
        slot.warning(st.session_state.pop("notice"))
    if shown:
        result(shown, t, lang)


def main():
    st.html(CSS)
    state = st.session_state
    state.setdefault("asked", 0)
    state.setdefault("lang", "en")
    state.setdefault("view", "ask")
    state.setdefault("graph", "after")
    for k in ("question", "graph", "view", "lang"):     # 탐색 화면에 다녀와도 고른 값을 지킨다
        if k in state:
            state[k] = state[k]
    t = TEXT[state.lang]
    with st.container(key="top", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.html("<span class='brand'>K-drama <b>by writer</b></span>", width="content")
        st.segmented_control("View", ["ask", "explore"], key="view", required=True, format_func=t.get, label_visibility="collapsed")
        st.segmented_control("Language", ["en", "ko"], key="lang", required=True, format_func={"en": "English", "ko": "한국어"}.get, label_visibility="collapsed")
    if state.view == "ask":
        ask_view(t, state.lang)
    else:
        st.html(f"<h1 class='sub'>{t['explore_title']}</h1><p class='lead'>{t['explore_sub']}</p>")
        explorer(lang=state.lang, **state.get("focus", {}), key="explorer")
    st.html(f"<div class='foot'>{t['foot'].format(n=len(documents()))}</div>")


main()
