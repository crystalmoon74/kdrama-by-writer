"""배포한 앱에서 코드나 자료가 바뀌면 다시 불러온다.

Streamlit은 저장소가 바뀌면 app.py 를 새로 실행하지만, 이미 불러온 agent.py 와 query.py 는 메모리에 남아
옛 코드로 답할 수 있다. 그래서 파일이 바뀌었는지 보고, 바뀌었으면 모듈과 저장한 답을 비운다.
"""
import importlib
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parent
KEEP = {"app", "fresh"}
lock = threading.Lock()


def stamp():
    files = [*ROOT.glob("*.py"), *(ROOT / "data").glob("*.json")]
    return tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size) for p in sorted(files))


def load_agent(clear):
    """최신 agent 모듈. 다시 불러왔으면 clear() 로 저장한 답을 비운다."""
    with lock:
        now, old = stamp(), sys.modules.get("agent")
        if old and getattr(old, "loaded_from", None) != now:
            for p in ROOT.glob("*.py"):
                if p.stem not in KEEP:
                    sys.modules.pop(p.stem, None)
            clear()
        agent = importlib.import_module("agent")
        agent.loaded_from = now
        return agent
