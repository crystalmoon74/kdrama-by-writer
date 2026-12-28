"""이름이 같은 사람을 나눌 근거를 data/people.json 에 모은다.

위키백과 드라마 문서는 출연자와 제작진에 문서 링크를 건다. 이름이 같아도 링크가
가리키는 문서가 다르면 다른 사람이다. 예: 주진모 (1974년), 주진모 (1958년).
extract.py 가 삼중항을 정리할 때 이 파일을 읽는다. LLM은 쓰지 않는다.
"""
import json
import re
import sys
from collections import defaultdict

from collect_docs import DATA, categories, drop_templates, plain, query, resolve, wikitext

ANCHOR = re.compile(r"\[\[([^\]|#]+)(?:\|([^\]]*))?\]\]")
ROLES = {
    "배우": re.compile(r"배우|희극인|가수|아이돌|모델|방송인"),
    "연출가": re.compile(r"감독|연출가|프로듀서"),
    "작가": re.compile(r"각본가|극작가|작가"),
}


# 같은 사람을 다른 제목으로 건 링크
ALIAS = {"김은희 (작가)": "김은희"}


def base_name(title):
    return re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    docs = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["docs"]
    dramas = [d["title"] for d in docs if d["type"] == "드라마"]
    pages, _ = query(dramas, {"prop": "revisions", "rvprop": "content", "rvslots": "main"})

    links = []                                    # (드라마, 이름, 링크 대상, 링크가 있는 줄)
    for drama in dramas:
        for line in wikitext(pages[drama]).splitlines():
            for target, label in ANCHOR.findall(line):
                target = target.strip()
                name = base_name(plain(label or target))
                if re.fullmatch(r"[가-힣]{2,5}", name) and base_name(target) == name:
                    links.append((drama, name, target, plain(drop_templates(line)).strip()))
    # 수집한 인물 문서도 후보다
    people_docs = {d["title"]: base_name(d["title"]) for d in docs if d["type"] != "드라마"}

    targets = defaultdict(set)
    for _, name, target, _ in links:
        targets[name].add(target)
    for title, name in people_docs.items():
        targets[name].add(title)
    maybe = {n for n, ts in targets.items() if len(ts) > 1}
    found, alias = query(sorted(t for n in maybe for t in targets[n]),
                         {"prop": "categories|pageprops", "cllimit": "max", "clshow": "!hidden",
                          "ppprop": "disambiguation"})

    def person(target):
        """링크 대상의 실제 문서 제목. 누구인지 알 수 없으면 None."""
        title = resolve(target, alias)
        title = ALIAS.get(title, title)
        if base_name(title) != base_name(target):  # 다른 이름의 문서로 넘어가면 근거로 쓰지 않는다
            return None
        if title not in found:                    # 아직 없는 문서라도 괄호가 있으면 구별은 된다
            return title if title != base_name(title) else None
        if "disambiguation" in found[title].get("pageprops", {}):
            return None
        cats = " ".join(categories(found[title]))
        return title if re.search(r"출생|사람|배우|감독|각본가", cats) else None

    candidates = {n: sorted({p for t in targets[n] if (p := person(t))}) for n in maybe}
    same = {n: ps for n, ps in candidates.items() if len(ps) > 1}
    roles = {p: [r for r, pattern in ROLES.items()
                 if pattern.search(" ".join(categories(found[p])) if p in found else p)]
             for ps in same.values() for p in ps}
    where = defaultdict(lambda: defaultdict(list))
    for drama, name, target, line in links:
        if name in same and person(target):
            where[drama][name].append([person(target), line])

    (DATA / "people.json").write_text(json.dumps(
        {"candidates": same, "roles": roles, "links": where}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"동명이인 {len(same)}개 이름, {len(roles)}명")
    for name, ps in sorted(same.items()):
        print("  ", name, [f"{p} {'/'.join(roles[p])}" for p in ps])


if __name__ == "__main__":
    main()
