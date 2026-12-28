# K-drama by writer

Ask about a Korean drama, an actor or a writer, in English or Korean. The app follows relations in a knowledge graph and shows the path and sources behind every answer.

작가를 중심으로 한국드라마를 추천하는 GraphRAG 에이전트이다. 만든 과정과 결과는 [REPORT.md](REPORT.md)에 있다.

![First screen](output/screenshots/home.jpg)

**Try it / 써 보기:** https://kdrama-by-writer-biplc4paa4vjefegrtmpkv.streamlit.app/

## Run it / 실행하기

Python 3.14에서 만들고 확인했다.

```
pip install -r requirements.txt
streamlit run app.py
```

답을 만들려면 환경 변수 `ANTHROPIC_API_KEY`에 Claude API 키가 있어야 한다. 키는 저장소에 올리지 않는다. 삼중항 탐색기는 키 없이도 볼 수 있다.

## Files / 파일

| 파일 | 하는 일 |
|---|---|
| `collect_docs.py`, `drama_titles.py` | 위키백과 문서 80건 수집, 영어 제목 찾기 |
| `extract.py`, `link_people.py` | 관계 추출, 이름이 같은 사람 나누기 |
| `build_graph.py`, `visualize.py` | 변경 전후 그래프 만들기, 비교 화면(`output/compare.html`) |
| `names.py`, `query.py`, `agent.py` | 이름 찾기, 그래프 조회, LangGraph 에이전트 |
| `fresh.py` | 배포한 앱에서 바뀐 코드를 다시 불러오기 |
| `app.py`, `explorer/`, `build_explorer.py` | 웹 화면, 삼중항 탐색기와 그 자료 |
| `run_checks.py`, `data/checks.csv` | 확인 문항 8개의 변경 전후 판정 |
| `run_tests.py`, `tests/`, `TEST_LOG.md` | 테스트와 결과 |
| `PROGRAMS.md` | 모든 프로그램의 목록과 사용 목적 |
| `PRD.md` | 기획 문서 |
| `DECISIONS.md` | 의사결정 로그 |

## Data / 자료

`data/docs`의 문서와 여기에서 뽑은 그래프는 한국어 위키백과에서 왔으며 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)을 따른다. 문서 목록은 `data/manifest.json`에 있다.
