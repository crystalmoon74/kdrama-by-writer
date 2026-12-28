"""배포할 파일: 탐색기 자료가 그래프와 같은지, 비밀 키가 없는지, 필요한 패키지를 모두 적었는지."""
import ast
import json
import re
import sys
import unittest
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from build_graph import load_graph

ROOT = Path(__file__).parent.parent


class ReleaseTest(unittest.TestCase):
    def test_explorer_data_matches_the_graphs(self):
        text = (ROOT / "explorer/data.js").read_text(encoding="utf-8")
        data = json.loads(text[len("window.GRAPH="):].rstrip().rstrip(";"))
        for bit, which in ((1, "before"), (2, "after")):
            want = {(h, d["rel"], t, json.dumps(d["props"], sort_keys=True)) for h, t, d in load_graph(which).edges(data=True)}
            got = {(data["nodes"][e[0]][0], e[1], data["nodes"][e[2]][0], json.dumps(e[3], sort_keys=True)) for e in data["edges"] if e[5] & bit}
            self.assertEqual(got, want, which)
        page = (ROOT / "explorer/index.html").read_text(encoding="utf-8")
        for rel in Counter(e[1] for e in data["edges"]):
            self.assertRegex(page, rf"\b{rel}:\[", f"{rel}의 색이 없다")

    def test_no_api_key_in_files(self):
        for p in ROOT.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                self.assertNotRegex(p.read_bytes().decode("utf-8", "ignore"), r"sk-ant-[A-Za-z0-9]{6}", str(p))

    def test_secrets_are_ignored_by_git(self):
        self.assertIn(".streamlit/secrets.toml", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_requirements_cover_the_app(self):
        pinned = dict(line.split("==") for line in (ROOT / "requirements.txt").read_text().split())
        todo, seen, outside = ["app"], set(), set()
        while todo:
            name = todo.pop()
            seen.add(name)
            for node in ast.walk(ast.parse((ROOT / f"{name}.py").read_text(encoding="utf-8"))):
                mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) else []
                for m in (m.split(".")[0] for m in mods):
                    if (ROOT / f"{m}.py").exists():
                        todo += [m] if m not in seen else []
                    elif m not in sys.stdlib_module_names:
                        outside.add(m)
        self.assertLessEqual(outside, set(pinned))
        for name, want in pinned.items():
            self.assertEqual(version(name), want, name)

    def test_files_are_small_enough_to_deploy(self):
        for p in ROOT.rglob("*"):
            if p.is_file():
                self.assertLess(p.stat().st_size, 25e6, str(p))
