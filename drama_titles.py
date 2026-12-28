"""드라마 제목을 다듬고 맞추는 함수. 추출, 그래프, 이름 찾기가 함께 쓴다."""
import json
import re
from pathlib import Path

DATA = Path(__file__).parent / "data"


def clean_name(name):
    name = re.sub(r"[《》〈〉「」『』\"“”]", "", name)
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)      # 끝에 붙은 괄호 설명
    return re.sub(r"\s+", " ", name).strip()


def title_key(title):
    return re.sub(r"[\W_]", "", title)


def load_drama_titles():
    """수집한 드라마의 {기호와 띄어쓰기를 뺀 제목: 대표 제목}. '또 오해영' 을 '또! 오해영' 에 맞춘다."""
    docs = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]
    titles = [clean_name(d["title"]) for d in docs if d["type"] == "드라마"]
    return {title_key(t): t for t in titles}
