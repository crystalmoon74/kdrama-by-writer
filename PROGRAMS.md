# 프로그램 목록과 사용 목적

이 프로젝트에서 만든 프로그램을 모두 정리했다. 프로그램은 Python 파일 22개(빈 파일 1개 포함)와 웹 화면 파일 1개이다. 프로젝트 소개와 설치 방법은 [README.md](README.md), 만든 과정은 [REPORT.md](REPORT.md)에 있다.

## 한눈에 보기

```mermaid
flowchart LR
    A[collect_docs.py<br/>문서 수집] --> B[link_people.py<br/>동명이인 구분]
    B --> C[extract.py<br/>관계 추출]
    C --> D[build_graph.py<br/>그래프 만들기]
    D --> E[visualize.py<br/>전후 비교]
    D --> F[build_explorer.py<br/>탐색기 자료]
    D --> G[agent.py<br/>질문에 답하기]
    F --> H[app.py<br/>웹 화면]
    G --> H
    G --> I[run_checks.py<br/>확인 문항]
```

앱만 쓰려면 `app.py`를 실행하면 된다. 필요한 자료가 저장소에 들어 있어 앞 단계를 다시 실행하지 않아도 된다.

## 1. 자료를 모으고 그래프를 만드는 프로그램

아래 순서대로 실행한다. 자료를 새로 만들 때만 필요하다. 다시 실행하면 기존 결과를 덮어쓰고, 그사이 위키백과가 바뀌었으면 결과도 달라질 수 있다.

| 순서 | 프로그램 | 사용 목적 | 만드는 파일 | Claude API |
|---|---|---|---|---|
| 1 | `collect_docs.py` | 한국어 위키백과에서 작가 5인과 관련된 문서 80건을 모으고, 작품과 사람의 영어 이름을 찾는다 | `data/docs/`, `data/manifest.json`, `data/aliases.json` | 쓰지 않음 |
| 2 | `link_people.py` | 이름이 같은 다른 사람을 위키백과 링크로 구분한다 | `data/people.json` | 쓰지 않음 |
| 3 | `extract.py` | 문서에서 "누가 무엇을 썼다" 같은 관계(삼중항)를 뽑는다 | `data/triples.json` | **사용** (전체 약 8달러) |
| 4 | `build_graph.py` | 뽑은 관계로 변경 전 그래프와 변경 후 그래프를 만들고 개수를 비교한다 | `data/graph_before.json`, `data/graph_after.json`, `output/counts.csv` | 쓰지 않음 |
| 5 | `visualize.py` | 두 그래프를 같은 조건으로 그려 나란히 비교한다 | `output/compare.html` 등 | 쓰지 않음 |
| 6 | `build_explorer.py` | 삼중항 탐색기가 읽을 자료를 만든다 | `explorer/data.js` | 쓰지 않음 |

`extract.py`는 `--estimate`를 붙이면 API를 부르지 않고 비용만 추정하고, `--sample`을 붙이면 문서 5건만 뽑는다.

## 2. 질문에 답하는 프로그램

| 프로그램 | 사용 목적 | 직접 실행 | Claude API |
|---|---|---|---|
| `app.py` | 배포한 웹 화면. 질문 입력, 답과 근거 표시, 영어와 한국어 전환, 질문 수 제한을 맡는다 | `streamlit run app.py` | `agent.py`를 통해 사용 |
| `agent.py` | LangGraph 에이전트. 질문을 검색 조건으로 바꾸고, 찾은 근거로 답을 쓴다 | `python agent.py "질문"` | **사용** (질문 1개에 약 0.0005달러) |
| `query.py` | 그래프에서 조건에 맞는 작품과 사람을 찾고 순위를 매긴다. 무엇을 보여 줄지는 여기서 정한다 | 하지 않음 | 쓰지 않음 |
| `names.py` | 영어, 한국어, 별명으로 적은 이름을 그래프의 이름에 맞춘다 | 하지 않음 | 쓰지 않음 |
| `explorer/index.html` | 삼중항 탐색기. 관계를 그림으로 보여 주고 필터와 검색으로 둘러보게 한다 | 브라우저로 열기 | 쓰지 않음 |

## 3. 다른 프로그램이 함께 쓰는 도구

| 프로그램 | 사용 목적 | 쓰는 곳 |
|---|---|---|
| `drama_titles.py` | 표기가 조금씩 다른 드라마 제목을 다듬고 맞춘다 | `extract.py`, `build_graph.py` |
| `fresh.py` | 코드를 새로 올렸을 때 배포한 앱이 옛 코드와 옛 답을 쓰지 않게 한다 | `app.py` |

## 4. 결과를 확인하는 프로그램

| 프로그램 | 사용 목적 | 만드는 파일 | Claude API |
|---|---|---|---|
| `run_checks.py` | 확인 문항 8개를 변경 전후 그래프에 똑같이 물어 결과를 비교한다. `--table`을 붙이면 저장한 답으로 표만 다시 만든다 | `data/checks_runs.json`, `data/checks.csv` | **사용** (약 0.04달러) |
| `run_tests.py` | 테스트를 모두 실행하고 결과를 기록한다. `--live`를 붙이면 실제 모델 테스트도 한다 | `TEST_LOG.md`에 덧붙임 | `--live`일 때만 **사용** (약 0.02달러) |

`run_tests.py`가 실행하는 테스트는 다음과 같다.

| 테스트 | 확인하는 것 |
|---|---|
| `tests/test_graph.py` | 문서 수, 관계의 양 끝과 출처, 변경 전후 그래프의 차이 |
| `tests/test_names.py` | 영어, 한국어, 별명, 띄어쓰기가 다른 이름 찾기 |
| `tests/test_agent.py` | 추천 규칙, 주연 우선 순서, 근거 밖의 답 거르기, API 오류 처리 |
| `tests/test_app.py` | 웹 화면의 예시, 언어 전환, 방문당 질문 한도, 저장한 답, 오류 안내 |
| `tests/test_app_limit.py` | 하루 질문 한도 |
| `tests/test_release.py` | 탐색기 자료가 그래프와 같은지, API 키가 파일에 없는지, 필요한 패키지를 적었는지 |
| `tests/live.py` | 실제 Claude 모델로 묻는 질문 38개 (`--live`일 때만) |

`tests/__init__.py`는 테스트 폴더를 묶는 빈 파일이다.

## 실행하기 전에

- **설치:** `pip install -r requirements.txt`
- **API 키:** Claude API를 쓰는 프로그램에는 환경 변수 `ANTHROPIC_API_KEY`가 필요하다. 키는 코드나 저장소에 적지 않는다.
- **비용:** 표의 금액은 2026년 12월에 실제로 실행한 값이다. `extract.py` 금액에는 표본 추출이 들어 있다.

## 직접 만들지 않은 것

`explorer/vis-network.min.js`와 `output/lib/`의 파일은 그래프를 그리는 공개 라이브러리 vis-network이다. 그 밖에 쓴 패키지는 `requirements.txt`에 있다.
