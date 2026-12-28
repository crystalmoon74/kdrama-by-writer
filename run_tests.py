"""테스트를 모두 실행하고 결과를 TEST_LOG.md 에 덧붙인다.

    python run_tests.py            비용이 들지 않는 자동 테스트
    python run_tests.py --live     실제 Claude API 테스트까지 (약 $0.03)
"""
import datetime
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent
LOG = ROOT / "TEST_LOG.md"
GROUPS = {"test_graph": "자료와 그래프", "test_names": "이름 찾기", "test_agent": "에이전트 흐름(가짜 모델)", "test_app": "웹 화면", "test_app_limit": "웹 화면(하루 한도)", "test_release": "배포 파일"}
MARK = "<!-- 자동 기록: run_tests.py 가 이 줄 아래에 최신 결과부터 덧붙인다 -->\n"


def group(name):
    start = time.perf_counter()
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", f"tests.{name}"], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=os.environ | {"PYTHONIOENCODING": "utf-8"})
    total = int((re.search(r"Ran (\d+) test", done.stderr) or [0, 0])[1])
    failed = sorted(set(re.findall(r"^(?:FAIL|ERROR): (\w+)", done.stderr, re.M)))
    if done.returncode and not failed:
        failed = ["실행하지 못함"]
    return name, total, failed, time.perf_counter() - start


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    with ThreadPoolExecutor(len(GROUPS) + 1) as pool:
        if "--live" in sys.argv:            # 서로 기다릴 필요가 없으므로 함께 돌린다
            from tests import live
            asked = pool.submit(live.run)
        results = list(pool.map(group, GROUPS))
    bad = sum(len(f) for _, _, f, _ in results)
    out = [f"### {datetime.datetime.now():%Y-%m-%d %H:%M}\n", "| 묶음 | 테스트 | 실패 | 시간 |", "|---|---|---|---|"]
    out += [f"| {GROUPS[n]} (`tests/{n}.py`) | {t}개 | {', '.join(f) or '없음'} | {s:.0f}초 |" for n, t, f, s in results]
    if "--live" in sys.argv:
        rows, note = asked.result()
        failed = [r for r in rows if not r[1]]
        bad += len(failed)
        out += [f"| 실제 모델 (`tests/live.py`) | {len(rows)}개 | {len(failed) or '없음'}{'개' if failed else ''} | |", "", note]
        out += [f"\n- 실패: {name}\n  - 질문: {q}\n  - 답: {a}" for name, _, q, a in failed]
    text = "\n".join(out) + "\n"
    print(text)
    old = LOG.read_text(encoding="utf-8") if LOG.exists() else "# 테스트 로그\n\n" + MARK
    LOG.write_text(old.replace(MARK, MARK + "\n" + text, 1), encoding="utf-8", newline="\n")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
