"""한국어 위키백과에서 작가 기준 한국드라마 문서 80건을 모은다.

실행: python collect_docs.py
받은 응답은 data/cache 에 남으므로, 중간에 끊겨도 다시 실행하면 이어 받는다.
처음부터 새로 받으려면 data/cache 폴더를 지운다.
"""
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

# 동명이인 때문에 문서 제목을 고정한다. ('박해영' 은 가수, '김은희 (작가)' 는 다른 작가)
SEEDS = {
    "김은숙": "김은숙 (작가)",
    "박지은": "박지은 (작가)",
    "김은희": "김은희",
    "노희경": "노희경",
    "박해영": "박해영 (작가)",
}
TOTAL = 80
MAX_DRAMAS_PER_WRITER = 14
MIN_CHARS = 800          # 작가 문서에는 적용하지 않는다
MIN_SHARED_DRAMAS = 2    # 2홉 인물은 드라마 2편 이상에 함께 적혀 있어야 한다
MAX_DIRECTORS = 8        # 2홉 가운데 감독 몫. 나머지는 주연 배우로 채운다
DELAY = 1.5              # 0.3초, 0.5초 간격에서는 429 오류가 났다

KO_API = "https://ko.wikipedia.org/w/api.php"
EN_API = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "graphrag-kdrama-study/1.0"}   # 영문만 쓴다

DATA = Path(__file__).parent / "data"
CACHE, DOCS = DATA / "cache", DATA / "docs"

WRITER_FIELD = re.compile(
    r"\|\s*(?:작가|각본|극본|대본|원작|크리에이터|기획)\s*=[ \t]*([^\n]*(?:\n(?!\s*\|)[^\n]*){0,3})")
DRAMA_CAT = re.compile(r"드라마|시트콤|텔레비전 프로그램")
NOT_WORK_CAT = re.compile(r"각본가|배우|감독|연출가|출생|영화 작품|시상식")
PERSON_CAT = re.compile(r"출생$|살아있는 사람|생년 미상|배우$|연출가$")
LINK = re.compile(r"\[\[([^\]|#]+)")
FIELD_BODY = r")\s*=[ \t]*([^\n]*(?:\n(?!\s*\|\s*[^=\n\[\]|]+=)[^\n]*)*)"
INFOBOX_KEYS = re.compile(r"\|\s*(장르|방송 채널|방송 국가|방송 기간|방송 횟수|기획|제작사|제작자|프로듀서|연출|감독"
                          r"|각본|극본|작가|원작|출연자|출연" + FIELD_BODY)
CREDIT_FIELD = {"감독": re.compile(r"\|\s*(?:연출|감독|연출자" + FIELD_BODY),
                "배우": re.compile(r"\|\s*(?:출연자|출연|주연|배우" + FIELD_BODY)}
SKIP_TITLE = re.compile(r"^\d+년|^\d+월|목록$|^(?:파일|분류|틀|위키백과|File|Category|Template):")


# ---------------------------------------------------------------- API
def api(params, url=KO_API):
    """API 를 한 번 부른다. 응답은 파일로 남겨 다시 부르지 않는다."""
    params = {**params, "action": "query", "format": "json", "formatversion": "2", "redirects": "1"}
    key = hashlib.sha1((url + json.dumps(params, sort_keys=True)).encode()).hexdigest()
    path = CACHE / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    req = urllib.request.Request(url, data=urllib.parse.urlencode(params).encode(), headers=HEADERS)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=40) as res:
                data = json.load(res)
            if "error" in data:
                raise RuntimeError(data["error"])
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
            wait = int(e.headers.get("Retry-After") or 5 * (attempt + 1))
            print(f"  HTTP {e.code}, {wait}초 기다림", flush=True)
            time.sleep(wait + 1)
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  연결 오류 {e}, 다시 시도", flush=True)
            time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError("API 호출이 계속 실패했다")
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    time.sleep(DELAY)
    return data


def query(titles, params, url=KO_API):
    """제목을 50개씩 묶어 조회하고 continue 를 끝까지 이어 받는다.

    돌려주는 값: {문서 제목: 합친 페이지 정보}, {요청한 제목: 실제 문서 제목}
    """
    pages, alias = {}, {}
    titles = list(dict.fromkeys(titles))
    for i in range(0, len(titles), 50):
        cont = {}
        while True:
            data = api({**params, **cont, "titles": "|".join(titles[i:i + 50])}, url)
            q = data.get("query", {})
            for r in q.get("normalized", []) + q.get("redirects", []):
                alias[r["from"]] = r["to"]
            for p in q.get("pages", []):
                if p.get("missing") or p.get("invalid"):
                    continue
                page = pages.setdefault(p["title"], {})
                for k, v in p.items():
                    if isinstance(v, list) and isinstance(page.get(k), list):
                        page[k] += v
                    else:
                        page[k] = v
            if "continue" not in data:
                break
            cont = data["continue"]
    return pages, alias


def resolve(title, alias):
    for _ in range(3):
        title = alias.get(title, title)
    return title


def extract(title):
    pages, _ = query([title], {"prop": "extracts", "explaintext": "1"})
    return next(iter(pages.values()), {}).get("extract", "").strip()


# ---------------------------------------------------------------- 위키텍스트
def wikitext(page):
    revs = page.get("revisions") or [{}]
    return revs[0].get("slots", {}).get("main", {}).get("content", "")


def categories(page):
    return [c["title"].split(":", 1)[-1] for c in page.get("categories", [])]


def drop_templates(text):
    for _ in range(8):
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    return text


def plain(text):
    text = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+ ?([^\]]*)\]", r"\1", text)
    return re.sub(r"'{2,}|<[^>]+>", "", text)


def tables_as_text(text):
    """explaintext 가 버리는 표를 '칸 | 칸' 줄로 옮긴다. 바로 위 제목을 함께 남긴다.

    여러 줄에 걸친 칸(rowspan)은 줄마다 되풀이해 적는다. 줄 하나만 읽어도
    방송사나 수상작을 알 수 있어야 하기 때문이다. 빈 칸은 '-' 로 적는다.
    """
    text = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\{\{\s*(?:won|수상)\s*(?:\|[^{}]*)?\}\}", "수상", text, flags=re.I)
    text = re.sub(r"\{\{\s*(?:nom|nominated|후보)\s*(?:\|[^{}]*)?\}\}", "후보", text, flags=re.I)
    out, heading = [], ""
    for part in re.split(r"(^=+[^=\n]+=+\s*$|^\{\|.*?^\|\})", text, flags=re.M | re.S):
        if re.match(r"^=+[^=]", part):
            heading = part.strip(" =\n")
        elif part.startswith("{|"):
            rows, spans = [], {}                  # spans: {열 번호: (남은 줄 수, 값)}
            for row in re.split(r"^\|-.*$", part, flags=re.M):
                cells = []
                for line in row.splitlines():
                    if re.match(r"^\s*[|!](?![}+])", line):
                        cells += re.split(r"\|\||!!", line.strip()[1:])
                if not cells:
                    continue
                values, column = [], 0
                while cells or column in spans:
                    if column in spans:
                        left, value = spans.pop(column)
                        if left > 1:
                            spans[column] = (left - 1, value)
                    else:
                        cell = cells.pop(0)
                        rowspan = re.match(r'^[^|\[{]*rowspan\s*=\s*"?(\d+)', cell)
                        # 'rowspan="2" | 값' 에서 속성을 뗀다. 링크와 틀 안의 | 는 건드리지 않는다
                        value = re.sub(r'^[^|\[{]*=[^|\[{]*\|(?!\|)', "", cell)
                        value = re.sub(r"\{\{[^{}|]*\|([^{}|]*)[^{}]*\}\}", r"\1", value)
                        value = plain(drop_templates(value)).strip()
                        if rowspan and int(rowspan[1]) > 1:
                            spans[column] = (int(rowspan[1]) - 1, value)
                    values.append(value or "-")
                    column += 1
                if any(v != "-" for v in values):
                    rows.append(" | ".join(values))
            if rows:
                out.append(f"== {heading} (표) ==\n" + "\n".join(rows))
    return "\n\n".join(out)


def infobox_as_text(text):
    """explaintext 가 버리는 정보 상자에서 관계 추출에 쓸 칸만 '이름: 값' 줄로 옮긴다."""
    lines, seen = [], set()
    for key, value in re.findall(INFOBOX_KEYS, text):
        value = re.sub(r"<br\s*/?>|\n", ", ", re.sub(r"<!--.*?-->", "", value, flags=re.S))
        value = plain(drop_templates(re.sub(r"\{\{[^{}|]*\|([^{}]*)\}\}", r"\1", value)))
        value = re.sub(r"[{}]+", "", value)
        value = re.sub(r"\s*,[\s,]*", ", ", value).strip(" ,|*")
        if value and key not in seen:
            seen.add(key)
            lines.append(f"{key}: {value}")
    return "== 정보 상자 ==\n" + "\n".join(lines) if lines else ""


# ---------------------------------------------------------------- 고르기
def pick_dramas(seed_pages):
    """1홉: 작가 문서가 가리키는 드라마 중 그 작가가 정보 상자에 적힌 것을 고른다."""
    links = {w: [l["title"] for l in seed_pages[t].get("links", []) if not SKIP_TITLE.search(l["title"])]
             for w, t in SEEDS.items()}
    pages, alias = query([t for v in links.values() for t in v],
                         {"prop": "categories", "cllimit": "max", "clshow": "!hidden"})
    works = [t for t, p in pages.items()
             if any(DRAMA_CAT.search(c) and not NOT_WORK_CAT.search(c) for c in categories(p))
             and not re.search(r"영화\)$", t)]
    texts, _ = query(works, {"prop": "revisions", "rvprop": "content", "rvslots": "main"})

    chosen, bodies, found = {}, {}, {}
    for writer in SEEDS:
        cand = {resolve(t, alias) for t in links[writer]}
        cand = [t for t in cand if t in texts
                and writer in " ".join(WRITER_FIELD.findall(wikitext(texts[t])))]
        cand.sort(key=lambda t: (-len(plain(drop_templates(wikitext(texts[t])))), t))
        found[writer] = len(cand)
        picked = 0
        for t in cand:
            if picked == MAX_DRAMAS_PER_WRITER:
                break
            if t in chosen:                       # 다른 작가가 이미 고른 공동 집필작
                chosen[t].append(writer)
                picked += 1
                continue
            body = extract(t)
            if len(body) >= MIN_CHARS:
                chosen[t], bodies[t] = [writer], body
                picked += 1
        print(f"  {writer}: 집필작 {len(cand)}건 중 {picked}건", flush=True)
    return chosen, bodies, texts, found


def pick_people(dramas, texts, need):
    """2홉: 드라마 여러 편의 정보 상자에 함께 적힌 감독과 주연 배우를 고른다.

    본문 링크 전체를 세면 단역 배우가 위로 올라오므로, 고르기는 정보 상자로만 한다.
    본문이 함께 가리키는 나머지 인물은 영어 이름만 모아 둔다.
    """
    linked, credits = defaultdict(set), {"감독": defaultdict(set), "배우": defaultdict(set)}
    for d in dramas:
        text = wikitext(texts[d])
        for n in LINK.findall(text):
            linked[n.strip()].add(d)
        for role, field in CREDIT_FIELD.items():
            for n in LINK.findall(" ".join(field.findall(text))):
                credits[role][n.strip()].add(d)
    credited = {n for by in credits.values() for n in by}
    names = sorted(n for n in linked if n and not SKIP_TITLE.search(n)
                   and (len(linked[n]) >= MIN_SHARED_DRAMAS or n in credited))
    pages, alias = query(names, {"prop": "categories|langlinks", "cllimit": "max", "clshow": "!hidden",
                                 "lllang": "en", "lllimit": "max"})

    english = {}                                  # 사람 문서의 영어 이름
    for t, page in pages.items():
        if any(PERSON_CAT.search(c) for c in categories(page)) and page.get("langlinks"):
            english[t] = page["langlinks"][0]["title"]

    chosen, bodies, people = [], {}, {}
    for role, limit in (("감독", MAX_DIRECTORS), ("배우", need)):
        merged = defaultdict(set)                 # 넘겨주기로 갈라진 이름을 합친다
        for n, ds in credits[role].items():
            merged[resolve(n, alias)] |= ds
        cand = {t: ds for t, ds in merged.items()
                if len(ds) >= MIN_SHARED_DRAMAS and t in pages and t not in chosen
                and any(PERSON_CAT.search(c) for c in categories(pages[t]))}
        writers = {t: {w for d in ds for w in dramas[d]} for t, ds in cand.items()}
        picked = 0
        for t in sorted(cand, key=lambda t: (-len(cand[t]), -len(writers[t]), t)):
            if picked == limit or len(chosen) == need:
                break
            body = extract(t)
            if len(body) >= MIN_CHARS:
                chosen.append(t)
                bodies[t] = body
                people[t] = {"role": role, "dramas": cand[t], "writers": writers[t]}
                picked += 1
        print(f"  {role}: 후보 {len(cand)}명 중 {picked}명", flush=True)
    return chosen, bodies, people, english


def file_name(title):
    return re.sub(r'[\\/:*?"<>|]', "_", title).strip(" .") + ".md"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for d in (CACHE, DOCS):
        d.mkdir(parents=True, exist_ok=True)

    print("[1] 작가 문서", flush=True)
    seed_pages, _ = query(SEEDS.values(), {
        "prop": "links|categories|revisions", "pllimit": "max", "plnamespace": "0",
        "cllimit": "max", "clshow": "!hidden", "rvprop": "content", "rvslots": "main"})
    missing = set(SEEDS.values()) - set(seed_pages)
    if missing:
        raise SystemExit(f"작가 문서를 찾지 못했다: {missing}")

    print("[2] 드라마 문서", flush=True)
    dramas, bodies, texts, found = pick_dramas(seed_pages)

    need = TOTAL - len(SEEDS) - len(dramas)
    print(f"[3] 배우와 감독 문서 {need}건", flush=True)
    names, people_bodies, people, english = pick_people(dramas, texts, need)

    print("[4] 저장", flush=True)
    records = []
    for writer, title in SEEDS.items():
        body = extract(title)
        tables = tables_as_text(wikitext(seed_pages[title]))
        records.append({"title": title, "type": "작가", "hop": 0, "writers": [writer],
                        "cats": categories(seed_pages[title]), "body": body + ("\n\n" + tables if tables else "")})
    cats, _ = query(list(dramas) + names, {"prop": "categories", "cllimit": "max", "clshow": "!hidden"})
    for t, ws in dramas.items():
        records.append({"title": t, "type": "드라마", "hop": 1, "writers": ws,
                        "cats": categories(cats[t]),
                        "body": bodies[t] + "\n\n" + infobox_as_text(wikitext(texts[t]))})
    for t in names:
        records.append({"title": t, "type": people[t]["role"], "hop": 2, "writers": sorted(people[t]["writers"]),
                        "dramas": sorted(people[t]["dramas"]), "cats": categories(cats[t]), "body": people_bodies[t]})

    docs = []
    for r in records:
        name = file_name(r["title"])
        (DOCS / name).write_text(
            f"# {r['title']}\n분류: {', '.join(r['cats'])}\n\n{r['body']}\n", encoding="utf-8")
        docs.append({k: r[k] for k in ("title", "type", "hop", "writers", "dramas") if k in r}
                    | {"file": f"docs/{name}", "chars": len(r["body"])})
    old = DATA / "manifest.json"                  # 이전 실행이 만든 파일 중 이번에 빠진 것만 지운다
    if old.exists():
        keep = {d["file"] for d in docs}
        for d in json.loads(old.read_text(encoding="utf-8"))["docs"]:
            if d["file"] not in keep:
                (DATA / d["file"]).unlink(missing_ok=True)

    manifest = {
        "source": "한국어 위키백과 (CC BY-SA)", "seeds": SEEDS, "count": len(docs),
        "count_by_type": dict(Counter(d["type"] for d in docs)),
        "dramas_by_writer": {w: sum(w in ws for ws in dramas.values()) for w in SEEDS},
        "works_found_by_writer": found, "docs": docs}
    (DATA / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("[5] 영어 이름", flush=True)
    build_aliases([d["title"] for d in docs], english)
    print("완료:", len(docs), "건", manifest["count_by_type"], manifest["dramas_by_writer"])


def build_aliases(titles, english):
    """한국어 문서 제목마다 영어 이름과 별칭을 붙인다. 없는 이름은 data/aliases_manual.json 에서 채운다."""
    pages, _ = query(titles, {"prop": "langlinks", "lllang": "en", "lllimit": "max"})
    en = {t: p["langlinks"][0]["title"] for t, p in pages.items() if p.get("langlinks")}
    en = {**english, **en}
    redirects, _ = query([en[t] for t in titles if t in en],
                         {"prop": "redirects", "rdprop": "title|fragment", "rdlimit": "max", "rdnamespace": "0"}, EN_API)
    path = DATA / "aliases_manual.json"
    manual = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def strip(s):
        return re.sub(r"\s*\([^)]*\)$", "", s)

    out = {}
    for t in list(dict.fromkeys(list(titles) + sorted(en))):
        m = manual.get(t, {})
        name = strip(en[t]) if t in en else m.get("en")
        alts = [r["title"] for r in redirects.get(en.get(t), {}).get("redirects", [])
                if not r.get("fragment")]         # 문서 일부(수록곡, 시상 목록)로 가는 넘겨주기는 별칭이 아니다
        alts = {strip(a) for a in alts if re.search(r"[A-Za-z]", a)} | set(m.get("aliases", []))
        alts -= set(m.get("drop", []))
        out[t] = {"ko": strip(t), "en": name, "aliases": sorted(alts - {name}),
                  "source": "wikipedia" if t in en else m.get("source", "missing"), "collected": t in titles}
    (DATA / "aliases.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("  영어 이름이 없는 수집 문서:", [t for t in titles if not out[t]["en"]])


if __name__ == "__main__":
    main()
