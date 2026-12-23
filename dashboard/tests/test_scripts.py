"""The scripts of the pages: index.html loads each once, and the files of the
batch pages (static/brewing_*.js) take from the shared window.brewingKit only
what a file loaded before them has given."""

import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "..", "static")


def read(*p) -> str:
    with open(os.path.join(HERE, "..", *p), encoding="utf-8") as f:
        return f.read()


def names(text: str) -> set:
    """The keys of an object literal or pattern: {a, b: {c: d}} -> {a, b}."""
    while re.search(r"\{[^{}]*\}", text):
        text = re.sub(r"\{[^{}]*\}", "", text)
    return {x.split(":")[0].strip() for x in text.split(",") if x.strip()}


class Scripts(unittest.TestCase):
    def setUp(self):
        self.order = re.findall(r'<script src="/static/([\w.]+)\?v=', read("templates", "index.html"))

    def test_every_script_is_loaded_once(self):
        self.assertEqual(sorted(self.order), sorted(f for f in os.listdir(STATIC) if f.endswith(".js")))

    def test_the_kit_has_what_a_file_takes(self):
        given, taken = set(), 0
        for f in self.order:
            js = read("static", f)
            for m in re.finditer(r"const \{((?:[^{}]|\{[^{}]*\})*)\} = (?:window\.brewingKit|kit);", js):
                want = names(m[1])
                taken += len(want)
                self.assertEqual(want - given, set(), f"{f} takes what no file before it gives")
            given |= set(re.findall(r"^  kit\.(\w+) = ", js, re.M))
            if "window.brewingKit = {" in js:
                given |= names(re.search(r"window\.brewingKit = \{(.*?)\};", js)[1])
            for m in re.finditer(r"Object\.assign\(kit, \{((?:[^{}]|\{[^{}]*\})*)\}\);", js):
                new = names(m[1])
                self.assertEqual(new & given, set(), f"{f} replaces what another file gave")
                given |= new
            for k in set(re.findall(r"\bkit\.(\w+)", js)):
                self.assertIn(k, given, f"{f}: kit.{k}")
        self.assertGreater(taken, 200)                       # the patterns still find something


if __name__ == "__main__":
    unittest.main()
