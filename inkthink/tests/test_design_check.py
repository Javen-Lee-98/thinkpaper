"""界面档位的反例、图标和纸面的边界，以及仓库文件的守门测试。"""
import tempfile
import unittest
from pathlib import Path

from tools import design_check


def violations(css):
    rules = [("样式.css", *rule) for rule in design_check.declarations(css)]
    return list(design_check.problems(rules))


class TestDesignCheck(unittest.TestCase):
    def test_four_categories(self):
        css = """@media (max-width: 500px) {
  .bad {
    font: 17px/24px sans-serif;
    border-radius: 8px 10px;
    box-shadow: inset 0 0 0 1px black, 0 0 0 2px white, 0 4px 13px #000;
    background: rgb(255, 243, 214);
  }
}"""
        self.assertEqual(violations(css), [
            "样式.css:3 .bad font 17px/24px sans-serif",
            "样式.css:4 .bad border-radius 8px 10px",
            "样式.css:5 .bad box-shadow inset 0 0 0 1px black, 0 0 0 2px white, 0 4px 13px #000",
            "样式.css:6 .bad background rgb(255, 243, 214)",
        ])

    def test_exceptions_apply_only_to_their_selector_and_property(self):
        self.assertEqual(violations(".is-ico { font-size: 18px }"), [])
        bad = violations(".is-ico, .is-ico-label {font-size: 18px} .is-ico {color: #FFF3D6}")
        self.assertEqual(len(bad), 2)
        self.assertIn(".is-ico-label font-size", bad[0])
        css = "#aiRoot .reads text {fill: #8a857b} .label {color: #8a857b}"
        self.assertEqual(violations(css), ["样式.css:1 .label color #8a857b"])

    def test_reference_and_outline(self):
        css = """:root { --size: 11px; --shadow-float: 0 4px 14px rgba(0,0,0,.1); }
button { font-size: var(--size); box-shadow: 0 0 0 2px white, var(--shadow-float); }"""
        self.assertEqual(violations(css), ["样式.css:2 button font-size var(--size)"])

    def test_html_reports_original_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "style.css").write_text("", encoding="utf-8")
            html = """<style>
.label { border-top-left-radius: 3px; }
</style>
<button id="next"
 style="font-size: 15px;
 color: #FdE9E7">›</button>
<script>bar.style.cssText = 'font-size: 16px;'
  + 'border-radius: var(--r-panel,10px)';</script>"""
            (directory / "index.html").write_text(html, encoding="utf-8")
            self.assertEqual(design_check.check_static(directory), [
                "index.html:2 .label border-top-left-radius 3px",
                "index.html:6 #next color #FdE9E7",
                "index.html:8 bar.style border-radius var(--r-panel,10px)",
            ])

    def test_repository_styles(self):
        self.assertEqual(design_check.check_static(), [])


if __name__ == "__main__":
    unittest.main()
