"""노드 이름을 두 언어로 바꾸고, 질문에 나온 이름을 노드에 맞춘다.

- 작품과 사람: data/aliases.json (위키백과 언어 링크). 없으면 로마자로 적는다.
- 장르, 소재, 시상식, 회사, 장소: data/labels_en.json (Claude가 번역한 표기)
"""
import difflib
import json
import re
from collections import Counter
from pathlib import Path

DATA = Path(__file__).parent / "data"

REL_LABEL = {
    "WROTE": ("wrote", "집필"), "DIRECTED": ("directed", "연출"), "ACTED_IN": ("acted in", "출연"),
    "HAS_GENRE": ("genre", "장르"), "HAS_THEME": ("theme", "소재"), "SET_IN": ("set in", "배경 장소"),
    "WON_AWARD": ("won", "수상"), "PRODUCED_OR_DISTRIBUTED_BY": ("produced or aired by", "제작·방송"),
    "WORKED_WITH": ("worked with", "함께 작업"),
}
# 사용자가 흔히 쓰지만 위키백과 언어 링크에 없는 이름
EXTRA_ALIASES = {
    "쓸쓸하고 찬란하神 - 도깨비": ["도깨비"], "별에서 온 그대": ["별그대", "My Love from the Star", "You Who Came from the Stars"],
    "우리들의 블루스": ["우블"], "사랑의 불시착": ["사불", "CLOY"], "나의 해방일지": ["해방일지"],
    "상속자들": ["The Heirs", "Heirs", "The Inheritors"], "괜찮아, 사랑이야": ["It's Okay, That's Love"],
    "그 겨울, 바람이 분다": ["그 겨울 바람이 분다", "That Winter, the Wind Blows"], "더 킹 : 영원의 군주": ["더 킹"],
    "모두가 자신의 무가치함과 싸우고 있다": ["모자무싸"], "또! 오해영": ["Another Miss Oh"],
    "빠담빠담… 그와 그녀의 심장박동소리": ["빠담빠담", "Padam Padam"], "미스터 션샤인": ["Mr. Sunshine"],
}
PERSON_ALIASES = {"이지은": ["IU", "아이유"]}
SURNAMES = {"김": "Kim", "이": "Lee", "박": "Park", "최": "Choi", "정": "Jung", "강": "Kang", "조": "Jo", "윤": "Yoon",
            "임": "Lim", "한": "Han", "오": "Oh", "서": "Seo", "신": "Shin", "권": "Kwon", "황": "Hwang", "안": "Ahn",
            "송": "Song", "류": "Ryu", "유": "Yoo", "홍": "Hong", "전": "Jeon", "문": "Moon", "손": "Son", "양": "Yang",
            "배": "Bae", "백": "Baek", "허": "Heo", "남": "Nam", "심": "Shim", "노": "Noh", "우": "Woo", "주": "Joo",
            "구": "Koo", "나": "Na", "진": "Jin", "지": "Ji", "엄": "Eom", "차": "Cha", "공": "Gong", "원": "Won"}
ONSET = "g kk n d tt r m b pp s ss _ j jj ch k t p h".replace("_", "").split(" ")
VOWEL = "a ae ya yae eo e yeo ye o wa wae oe yo u wo we wi yu eu ui i".split()
CODA = " k k k n n n t l k m l l l p l m p p t t ng t t k t p t".split(" ")


def romanize(text):
    out = []
    for ch in text:
        code = ord(ch) - 0xAC00
        out.append(ONSET[code // 588] + VOWEL[code % 588 // 28] + CODA[code % 28] if 0 <= code < 11172 else ch)
    return "".join(out)


def romanize_person(name):
    if not re.fullmatch(r"[가-힣]{2,4}", name):
        return romanize(name)
    return f"{SURNAMES.get(name[0], romanize(name[0]).capitalize())} {'-'.join(map(romanize, name[1:])).capitalize()}"


def norm(text):
    """대소문자, 띄어쓰기, 붙임표, 기호를 무시한다."""
    return re.sub(r"[\W_]", "", text or "").lower()


def sound(text):
    """로마자 표기 차이를 줄인 발음. Song Joong-ki 와 Song Jung-gi 가 같아진다."""
    text = norm(text)
    for a, b in (("eo", "u"), ("oo", "u"), ("ou", "u"), ("ee", "i"), ("wu", "u"), ("ch", "j"), ("k", "g"), ("p", "b"),
                 ("t", "d"), ("l", "r")):
        text = text.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", text)


def bare(name):
    return re.sub(r"\s*\([^)]*\)\s*$", "", name).strip()


QUALIFIER = {"연출가": "director", "작가": "writer", "배우": "actor", "프로듀서": "producer", "가수": "singer"}


def qualifier(name, lang):
    """이름이 같은 사람을 가르는 괄호 설명. 예: 김원석 (1977년) → b. 1977"""
    inner = re.search(r"\(([^)]*)\)\s*$", name)
    if not inner:
        return ""
    if lang == "ko":
        return f" ({inner[1]})"
    year = re.search(r"\d{4}", inner[1])
    job = next((en for ko, en in QUALIFIER.items() if ko in inner[1]), "")
    return f" ({'b. ' + year[0] if year else job})" if year or job else ""


def josa(word, pair):
    """받침에 맞는 조사를 붙인다. josa("도깨비", "은는") → 도깨비는"""
    last = next((c for c in reversed(re.sub(r"\s*\([^)]*\)$", "", word)) if c.isalnum()), "")
    code = ord(last) - 0xAC00 if last else -1
    closed = code % 28 > 0 if 0 <= code < 11172 else last in "0136780lmnrLMNR" and last != ""
    return word + pair[0 if closed else 1]


class Names:
    def __init__(self, g):
        self.g = g
        self.en = {}                                  # 노드 → 영어 이름
        self.spoken = {}                              # 발음 → 사람 노드
        self.strong, self.weak = {}, {}               # 비교용 이름 → 노드들
        labels = json.loads((DATA / "labels_en.json").read_text(encoding="utf-8"))
        aliases = json.loads((DATA / "aliases.json").read_text(encoding="utf-8"))
        people = [bare(d["name"]) for _, d in g.nodes(data=True) if d["type"] == "Person"]
        self.namesakes = {name for name, n in Counter(people).items() if n > 1}
        by_key = {norm(n.split(":", 1)[1]) + "|" + g.nodes[n]["type"]: n for n in g}
        for title, info in aliases.items():
            for kind in ("Drama", "Person"):          # 괄호까지 같은 노드가 먼저다
                node = by_key.get(norm(title) + "|" + kind) or by_key.get(norm(bare(title)) + "|" + kind)
                if not node or (kind == "Person" and by_key.get(norm(bare(title)) + "|Drama") and "드라마" in title):
                    continue
                self.en.setdefault(node, info["en"])
                for name in [info["en"], *info.get("aliases", [])]:
                    self._add(self.strong, name, node)
                break
        for n, d in g.nodes(data=True):
            self._add(self.strong, bare(d["name"]), n)
            label = labels.get(d["type"], {}).get(d["name"])
            if label:
                self.en[n] = label                    # 직접 적은 이름이 먼저다. 예: Goblin
                self._add(self.strong, label, n)
            if n not in self.en:
                if d["type"] == "Person":
                    self.spoken.setdefault(sound(romanize_person(bare(d["name"]))), set()).add(n)
                    self.en[n] = romanize_person(bare(d["name"]))
                elif re.search("[가-힣]", d["name"]):
                    self.en[n] = romanize(d["name"]).capitalize()
                else:
                    self.en[n] = d["name"]
                self._add(self.weak, self.en[n], n)
            for alias in {"Drama": EXTRA_ALIASES, "Person": PERSON_ALIASES}.get(d["type"], {}).get(d["name"], []):
                self._add(self.strong, alias, n)

    @staticmethod
    def _add(index, name, node):
        if norm(name):
            index.setdefault(norm(name), set()).add(node)

    def drama_in(self, text, but=""):
        """문장에 그대로 적힌 드라마 제목 가운데 가장 긴 것. 없으면 빈 문자열."""
        text = norm(text).replace(norm(but), " ") if norm(but) else norm(text)
        return max((k for k, nodes in self.strong.items() if len(k) > 1 and k in text and any(n.startswith("Drama:") for n in nodes)),
                   key=len, default="")

    def label(self, node, lang):
        """영어에서는 작품 이름 뒤에 한국어 제목을 붙인다. 예: My Mister (나의 아저씨)"""
        full = self.g.nodes[node]["name"]
        name = bare(full)
        if name in self.namesakes and self.g.nodes[node]["type"] == "Person":
            return (name if lang == "ko" else self.en[node]) + qualifier(full, lang)
        if lang == "ko":
            return name
        return f"{self.en[node]} ({name})" if self.g.nodes[node]["type"] == "Drama" and self.en[node] != name else self.en[node]

    def find(self, text, kinds, korean=""):
        """이름에 맞는 노드들. 정확한 이름, 로마자 표기, 모델이 적은 한국어 이름, 비슷한 철자 순서로 찾는다."""
        def pick(found):
            return sorted(n for n in found if self.g.nodes[n]["type"] in kinds)
        for index, name in ((self.strong, text), (self.weak, text), (self.strong, korean)):
            if hit := pick(index.get(norm(name), ())):
                own = [n for n in hit if n.startswith("Drama:") and norm(name) in (norm(self.en[n]), norm(n[6:]))]
                return own or hit               # 제목이 바로 그 이름인 드라마가 별칭보다 먼저다
        if re.search("[A-Za-z]", text) and len(hit := pick(self.spoken.get(sound(text), ()))) == 1:
            return hit
        if len(norm(text)) >= 6:
            pool = [k for k in {**self.strong, **self.weak} if len(k) >= 5 and pick(self.strong.get(k, set()) | self.weak.get(k, set()))]
            for k in difflib.get_close_matches(norm(text), pool, n=1, cutoff=0.9):
                return pick(self.strong.get(k, set()) | self.weak.get(k, set()))
        return []
