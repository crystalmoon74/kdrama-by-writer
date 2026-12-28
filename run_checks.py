"""확인 문항 8개를 변경 전후 그래프에 넣고 답을 data/checks_runs.json 에 남긴다 (PRD 5단계).

    python run_checks.py            에이전트를 실행하고 답을 저장한 뒤 checks.csv 를 만든다
    python run_checks.py --table    저장된 답으로 checks.csv 만 다시 만든다

판정은 답을 직접 읽고 원문과 맞춰 본 뒤 data/checks_verdicts.json 에 적는다. 판정에는 그때 고른 결과를
함께 적어 두므로, 다시 실행해 결과가 달라지면 checks.csv 에 '다시 판정'이라고 나온다.
"""
import csv
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DATA = Path(__file__).parent / "data"
RUNS, VERDICTS, TABLE = DATA / "checks_runs.json", DATA / "checks_verdicts.json", DATA / "checks.csv"
REPEAT = 3              # 같은 질문을 세 번 넣어 고른 결과가 흔들리는지도 본다
SETUPS = [("before", "en"), ("after", "en"), ("after", "ko")]

QUESTIONS = [
    ("Recommend other dramas by the writer of Goblin.", "도깨비 작가가 쓴 다른 드라마를 추천해 줘", "WROTE → WROTE"),
    ("Which actors have worked with Kim Eun-sook more than once?", "김은숙 작가와 두 번 이상 함께한 배우는 누구야?", "WORKED_WITH"),
    ("Which drama did Kim Eun-hee make with a director of Park Hae-young’s dramas?",
     "박해영 작가 드라마를 연출한 감독이 김은희 작가와 만든 드라마는?", "WROTE → DIRECTED → WROTE"),
    ("Which Kim Eun-sook drama stars Gong Yoo?", "공유가 나온 김은숙 작가의 드라마는?", "ACTED_IN + WROTE"),
    ("What other dramas did the director of Signal make?", "시그널 감독이 연출한 다른 드라마는?", "DIRECTED → DIRECTED"),
    ("What else has Kim Ji-won from My Liberation Notes been in?", "나의 해방일지에 나온 김지원이 출연한 다른 드라마는?", "ACTED_IN"),
    ("Which dramas share a genre with My Love from the Star?", "별에서 온 그대와 장르가 같은 드라마는?", "HAS_GENRE → HAS_GENRE"),
    ("Which dramas are set on Jeju Island?", "제주도를 배경으로 한 드라마는?", "SET_IN"),
]


def run():
    from agent import ask, build_agent, cost, resources, route_system      # 표만 만들 때는 API 키가 필요 없다
    resources("before"), resources("after"), route_system(), build_agent()

    def one(job):
        number, graph, lang = job
        state = ask(QUESTIONS[number][lang == "ko"], graph)
        return {"picks": [p["node"] for p in state["picks"]], "total": state["total"], "answer": state["answer"],
                "paths": [p["paths"][0] for p in state["picks"]], "written_by": state["written_by"],
                "problem": state.get("problem", ("",))[0], "conditions": [
                    [c["relation"], c["link"], c["name"]] for c in state.get("plan", {}).get("conditions", [])],
                "cost": cost(state["usage"])}

    jobs = [(n, g, lang) for n in range(len(QUESTIONS)) for g, lang in SETUPS for _ in range(REPEAT)]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, jobs))
    runs = {}
    for (n, g, lang), r in zip(jobs, results):
        runs.setdefault(f"{n + 1}-{g}-{lang}", []).append(r)
    RUNS.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(jobs)}번 실행, 약 ${sum(r['cost'] for r in results):.4f}")


def table():
    runs = json.loads(RUNS.read_text(encoding="utf-8"))
    verdicts = json.loads(VERDICTS.read_text(encoding="utf-8")) if VERDICTS.exists() else {}
    rows, tally = [], {s: Counter() for s in SETUPS}
    for n, (en, ko, relations) in enumerate(QUESTIONS, 1):
        note = verdicts.get(str(n), {})
        row = {"번호": n, "질문(영어)": en, "질문(한국어)": ko, "기대 결과": note.get("expected", ""), "따라갈 관계": relations}
        for g, lang in SETUPS:
            name = {"before": "변경 전", "after": "변경 후"}[g] + (" 한국어" if lang == "ko" else "")
            got, mine = runs[f"{n}-{g}-{lang}"], note.get(f"{g}-{lang}", {})
            same = all(r["picks"] == got[0]["picks"] for r in got)
            verdict = mine.get("verdict", "") if mine.get("picks") == got[0]["picks"] and same else "다시 판정"
            tally[g, lang][verdict] += 1
            row |= {f"{name} 답": got[0]["answer"], f"{name} 판정": verdict}
        en_picks, ko_picks = (runs[f"{n}-after-{x}"][0]["picks"] for x in ("en", "ko"))
        row |= {"두 언어 결과": "같음" if en_picks == ko_picks else "다름", "틀린 단계": note.get("stage", ""), "원인": note.get("cause", "")}
        rows.append(row)
    with TABLE.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    for (g, lang), count in tally.items():
        print(g, lang, dict(count))
    print(f"→ {TABLE.relative_to(DATA.parent)}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--table" not in sys.argv:
        run()
    table()
