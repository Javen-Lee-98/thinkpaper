"""换版时另存的旧版 PDF、移走的笔迹和待落下的回答不互相覆盖，同一秒内连着换版也一样（App._archive_pdf）。只用临时本和合成页。"""
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bookrev import body, make_app, make_slides, server, SLIDES  # noqa: E402


class SameTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 30, 8, 5, 6, tzinfo=tz)


class OldEditionsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = make_app(temp.name)
        self.src = Path(temp.name) / "另一版.pdf"
        make_slides(self.src, [SLIDES[k] for k in "ABC"])
        self.nb = self.app.import_document(self.src)
        self.d = self.app._nb_dir(self.nb)
        self.old = self.app.books / "_旧版"

    def test_eight_updates_in_the_same_second_keep_everything(self):
        originals = []
        with patch.object(server, "datetime", SameTime):
            for i in range(4):
                originals.append(self.src.read_bytes())
                self.app.put_page(self.nb, 1, body("note%d" % i, rev=0), client="local",
                                  key="p0001", gen=2 * i)
                # 另有一份同页的待落下文件。只核保存的原字节，不把它写回纸。
                (self.d / "page-0001.pending.json").write_text("[]\n" + " " * i, encoding="utf-8")
                make_slides(self.src, [SLIDES[k] for k in "AC"])
                self.app.update_document(self.nb)
                originals.append(self.src.read_bytes())
                make_slides(self.src, [SLIDES[k] for k in "ABC"])
                self.app.update_document(self.nb)
        hist = json.loads((self.d / "history.json").read_bytes())
        paths = [Path(item["old_pdf"]) for item in hist]
        self.assertEqual(len(set(paths)), 8)
        self.assertEqual([p.read_bytes() for p in paths], originals)
        for i, p in enumerate(paths[::2]):
            stamp = p.stem[len(self.src.stem) + 1:]
            prefix = "removed-" + stamp + "-page-0001"
            ink = json.loads((self.d / (prefix + ".json")).read_bytes())
            self.assertEqual([s["id"] for s in ink["strokes"]], ["note%d" % i])
            self.assertEqual((self.d / (prefix + ".pending.json")).read_text("utf-8"), "[]\n" + " " * i)

    def test_existing_removed_ink_is_not_overwritten(self):
        orphan = self.d / "removed-20261230-080506-page-0001.json"
        orphan.parent.mkdir(exist_ok=True, parents=True)
        orphan.write_bytes(body("older").encode())
        before = orphan.read_bytes()
        self.app.put_page(self.nb, 1, body("later", rev=0), client="local", key="p0001", gen=0)
        with patch.object(server, "datetime", SameTime):
            make_slides(self.src, [SLIDES[k] for k in "AC"])
            self.app.update_document(self.nb)
        self.assertEqual(orphan.read_bytes(), before)
        self.assertEqual(len(list(self.d.glob("removed-*-page-0001.json"))), 2)

    def test_existing_old_pdf_is_not_overwritten(self):
        self.old.mkdir(exist_ok=True, parents=True)
        old = self.old / "另一版.20261230-080506.pdf"
        old.write_bytes(self.src.read_bytes())
        before = old.read_bytes()
        with patch.object(server, "datetime", SameTime):
            make_slides(self.src, [SLIDES[k] for k in "XABC"])
            self.app.update_document(self.nb)
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(len(list(self.old.glob("另一版.*.pdf"))), 2)

    def test_half_written_old_pdf_is_cleaned_up(self):
        """旧版 PDF 写到一半出错（比如盘满）：半截的那份删掉，书和笔迹一样没动，出错照样报。"""
        self.app.put_page(self.nb, 1, body("b", rev=0), client="local", key="p0001", gen=0)
        before = (self.app.books / self.nb[5:]).read_bytes()
        make_slides(self.src, [SLIDES[k] for k in "AC"])
        real = Path.open

        def full(p, mode="r", *a, **k):
            f = real(p, mode, *a, **k)
            if mode == "xb":
                f.write(b"%PDF")
                f.close()  # 之后再写就出错
            return f
        with patch.object(Path, "open", full), self.assertRaises(ValueError):
            self.app.update_document(self.nb)
        self.assertEqual(list(self.old.iterdir()), [])
        self.assertEqual((self.app.books / self.nb[5:]).read_bytes(), before)
        self.assertEqual([s["id"] for s in json.loads(self.app.load_page(self.nb, 1))["strokes"]], ["b"])

    def test_tools_read_both_file_name_forms(self):
        import importlib.util
        folder = Path(__file__).resolve().parents[1] / "tools"
        with patch.object(sys, "path", [str(folder)] + sys.path):
            for tool in ("signals", "revision_audit", "realpage"):
                spec = importlib.util.spec_from_file_location(tool, folder / (tool + ".py"))
                mod = importlib.util.module_from_spec(spec)
                with patch.dict(sys.modules, {tool: mod}):
                    spec.loader.exec_module(mod)
                regex = mod.FILE_RE if tool == "revision_audit" else mod.PAGE_FILE
                for suffix, ok in (("", True), ("-r0001", True), ("-r10000", True),
                                   ("-r", False), ("-x0001", False), ("-r0", False)):
                    f = "removed-20261230-080506" + suffix + "-page-0000.json"
                    self.assertEqual(bool(regex.fullmatch(f)), ok, (tool, f))
                    if ok and tool == "revision_audit":
                        m = regex.fullmatch(f.replace(".json", ".pending.json"))
                        self.assertEqual(m.groups(), ("20261230-080506" + suffix, "page-0000",
                                                       "0000", None, ".pending"))


if __name__ == "__main__":
    unittest.main()
