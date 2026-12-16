"""Checks on the static front end (static/*.js, templates/*.html).

Every view stays in the page when hidden, and the scripts find their elements with
document.getElementById: an id used by two views makes the later one in the page
lose its buttons (e.g. Save does nothing) once the other one was opened.
"""
import os
import re
import unittest
from collections import defaultdict

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ID = re.compile(r"""\bid=["']([A-Za-z][\w-]*)["']""")


def ids_by_file():
    out = defaultdict(set)
    for folder, ext in (("static", ".js"), ("templates", ".html")):
        d = os.path.join(HERE, folder)
        for f in sorted(os.listdir(d)):
            if f.endswith(ext):
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    for m in ID.finditer(fh.read()):
                        out[m.group(1)].add(f"{folder}/{f}")
    return out


class StaticIds(unittest.TestCase):
    def test_no_id_in_two_files(self):
        ids = ids_by_file()
        self.assertGreater(len(ids), 100)                     # the scan finds the ids at all
        shared = {k: sorted(v) for k, v in ids.items() if len(v) > 1}
        self.assertEqual(shared, {}, "element ids used by more than one view")


if __name__ == "__main__":
    unittest.main()
