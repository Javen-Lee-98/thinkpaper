"""核对屏幕界面的字号、圆角、投影和颜色。直接运行即可，路径从本文件算起。"""
import re
from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).resolve().parents[1] / "static"
GLYPHS = {
    ".nb-more",  # 本子菜单的 ⋯
    "#nbList .nb-acts .nb-more",  # 本子菜单的 ⋯
    ".chip-menu",  # 本子名前的 ☰
    ".is-ico",  # 导入列表的文件、文件夹图标
    ".is-top button",  # 导入卡片的 ×
    ".fb-grip",  # 拖动工具条的 ⋮⋮
    ".sz-caret",  # 回答长短的 ▾
    ".size-btn .sz-caret",  # 回答长短的 ▾
    "#bar .size-btn.tight .sz-caret",  # 顶栏收窄时的 ▾
    "#chipRow > button:not(#nbChip)",  # 翻页 ‹ › 等图标钮，文字钮另有字号
    "#verClose",  # 版本提示的 ×
    "#verchip #verClose",  # 提示条里面的 × 保留原来实际显示的大小
    ".target-caret",  # 对话名后的 ▾
    "#nbList .nf-mark",  # 文件夹前的 ▸ 或 ▾
    ".na-more",  # 多页有回答时的 ▾
    ".panel .row .tp-check",  # 当前对话的 ✓
    "#sizePick .sz-row.on::after",  # 回答长短选中项的 ✓
    "#copyAsk .cp-opt.on::after",  # 复制选中项的 ✓
    "#padAsk .cp-opt.on::after",  # 存到平板选中项的 ✓（同一个）
    ".of-ico",  # 新文件行首的文件图标
    "#drawerBtn",  # 顶栏的 ☰
    "#prev",  # 顶栏的 ‹
    "#next",  # 顶栏的 ›
    "#menuBtn",  # 顶栏的 ⋯
}
# 只豁免纸面 SVG 上已有的具体值；同一个颜色出现在屏幕控件上仍要报出来。
PAPER = {
    (".ai-item text.vstat", "fill", "#7a746a"),
    (".ai-item text.vstat.fail", "fill", "#b8584c"),
    (".ai-item text.vstat.undone", "fill", "#8a6d3b"),
    (".ai-item .vbtn.no.on circle", "fill", "#b8584c"),
    (".ai-item .vbtn.no.on circle", "stroke", "#b8584c"),
    ("#aiRoot .ai-open .full-question text", "fill", "#8a857b"),
    ("#aiRoot .reads text", "fill", "#8a857b"),
    (".ai-temp .chg", "stroke", "#e0901e"),
    (".ai-temp .chg-label", "fill", "#c07400"),
    (".ai-temp .chg-label", "font-size", "15px"),
}
OLD_COLORS = set("""
    fff3d6 e0a52a 8a5a00 fff6e8 e3b766 7a5310 8a5a10 8a6d3b b06b00 c07400 e0901e
    fde9e7 d98a80 b8584c f6f9fe c9d6ec dfe6f2 7a746a 8a857b
""".split())
RGB_SEP = r"(?:\s*,\s*|\s+)"
COLOR = re.compile(rf"#[\da-f]{{3,8}}\b|\brgb\(\s*(\d+){RGB_SEP}(\d+){RGB_SEP}(\d+)\s*\)", re.I)
NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
PX = re.compile(rf"({NUMBER})px\b", re.I)
COMMENT = re.compile(r"/\*.*?\*/", re.S)
# 在字符串、属性值、函数参数里面的标点不分隔规则。
QUOTED = r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*["]"""
TOKEN = re.compile(QUOTED + r"|[(){};]", re.S)
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\([^()]*\))*))?\s*\)")
# 页面没载全时的提示条在 script 里拼 cssText，只读字符串，不执行页面脚本。
CSS_TEXT = re.compile(rf"(\w+)\.style\.cssText\s*=\s*((?:{QUOTED})(?:\s*\+\s*(?:{QUOTED}))*)")


def declarations(css, line=1, inline=None):
    """逐条给出（行、选择器、属性、值），保留 @media 和多行声明里的原行号。"""
    css = COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), css)
    stack = [inline] if inline else []
    start = depth = 0
    for m in TOKEN.finditer(css + ";"):
        token = m[0]
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif not depth and token in ("{", ";", "}"):
            part = css[start:m.start()]
            if token == "{":
                stack.append(" ".join(part.split()))
            else:
                if stack and ":" in part:
                    prop, value = part.strip().split(":", 1)
                    offset = start + len(part) - len(part.lstrip())
                    prop = prop.strip()
                    if not prop.startswith("--"):
                        prop = prop.lower()
                    yield line + css.count("\n", 0, offset), stack[-1], prop, value.strip()
                if token == "}" and stack:
                    stack.pop()
            start = m.end()


class PageStyles(HTMLParser):
    """读取 style 标签和属性，并保留 HTML 源文件行号。"""
    def __init__(self):
        super().__init__()
        self.rules = []
        self.section = None

    def handle_starttag(self, tag, attrs):
        self.section = tag
        attrs = dict(attrs)
        if "style" in attrs and attrs["style"]:
            selector = "#" + attrs["id"] if attrs.get("id") else (
                "." + ".".join(attrs["class"].split()) if attrs.get("class") else tag
            )
            raw = self.get_starttag_text()
            attr = re.search(r"""\sstyle\s*=\s*['"]?""", raw, re.I)
            line = self.getpos()[0] + raw.count("\n", 0, attr.end())
            self.rules.extend(declarations(attrs["style"], line, selector))

    def handle_endtag(self, tag):
        self.section = None

    def handle_data(self, data):
        if self.section == "style":
            self.rules.extend(declarations(data, self.getpos()[0]))
        elif self.section == "script":
            for m in CSS_TEXT.finditer(data):
                # 加号和引号用空白替代，行号仍指向原来的声明。
                chunks = re.sub(rf"(?:{QUOTED})|[^'\"\n]+",
                                lambda t: t[0][1:-1] if t[0][0] in "'\"" else " ", m[2])
                line = self.getpos()[0] + data.count("\n", 0, m.start(2))
                self.rules.extend(declarations(chunks, line, m[1] + ".style"))


def color_hex(match):
    if match[1] is not None:
        return "".join(f"{int(c):02x}" for c in match.groups())
    h = match[0][1:].lower()
    return "".join(c * 2 for c in h) if len(h) == 3 else h


def valid_shadow(value):
    for layer in re.split(r",(?![^()]*\))", value.lower()):
        if layer.strip() == "none" or re.search(r"\binset\b", layer):
            continue
        # 颜色放前放后都可以。只取长度来认 0 0 0 Npx 描边，不能放过同一条里的投影。
        lengths = re.sub(r"rgba?\([^)]*\)|#[\da-f]+|\b[a-z]+\b", "", layer).split()
        lengths = ["0" if v == "0px" else v for v in lengths]
        if len(lengths) == 4 and lengths[:3] == ["0"] * 3 and PX.fullmatch(lengths[3]):
            continue
        rgba = re.search(r"rgba\(\s*0\s*,\s*0\s*,\s*0\s*,\s*(" + NUMBER + r")\s*\)", layer)
        if lengths[-1:] == ["0"] and len(lengths) == 4:
            lengths.pop()
        if not rgba or (lengths, float(rgba[1])) not in (
            (["0", "4px", "14px"], 0.1), (["0", "8px", "28px"], 0.14)
        ):
            return False
    return True


def valid_value(prop, value, selector):
    if (selector, prop, value) in PAPER:
        return True
    if prop in ("font", "font-size") or prop.startswith("--fs-"):
        if selector in GLYPHS and not prop.startswith("--"):
            return True
        # font 简写中斜杠之后是行高。
        size = value.split("/", 1)[0] if prop == "font" else value
        return all(float(n) in (12, 14, 16, 20) for n in PX.findall(size))
    if re.fullmatch(r"border-(?:[\w-]+-)?radius", prop) or prop.startswith("--r-"):
        for part in value.replace("/", " ").split():
            if part in ("0", "50%", "inherit", "initial", "unset", "revert"):
                continue
            px = PX.fullmatch(part)
            if not px or not (0 <= float(px[1]) <= 2 or float(px[1]) in (6, 8, 12, 999)):
                return False
    if prop == "box-shadow" or prop.startswith("--shadow-"):
        return valid_shadow(value)
    return True


def problems(rules):
    """变量先解开再核对，写进 :root 的档位本身也要过同一关。"""
    variables = {(sel, prop): value for _, _, sel, prop, value in rules if prop.startswith("--")}

    def resolve(value, scope, use_fallback, seen):
        def replace(m):
            key = m[1]
            if key in seen:
                return m[0]
            fallback = m[2] or m[0]
            target = variables.get((scope, key), variables.get((":root", key), fallback))
            if use_fallback and m[2]:
                target = fallback
            return resolve(target, scope, use_fallback, seen | {key})
        return VAR.sub(replace, value)

    for file, line, selectors, prop, raw in rules:
        literal = re.sub(r"\s*!important\s*$", "", raw, flags=re.I)
        values = {resolve(literal, selectors, False, set())}
        if "var(" in literal and "," in literal:
            values.add(resolve(literal, selectors, True, set()))
        for selector in re.split(r",(?![^()]*\))", selectors):
            selector = selector.strip()
            for value in values:
                old_color = any(color_hex(m) in OLD_COLORS and
                                (selector, prop, "#" + color_hex(m)) not in PAPER for m in COLOR.finditer(value))
                if old_color or not valid_value(prop, value, selector):
                    yield f"{file}:{line} {selector} {prop} {raw}"
                    break


def check_static(directory=STATIC):
    css = (directory / "style.css").read_text("utf-8")
    page = PageStyles()
    page.feed((directory / "index.html").read_text("utf-8"))
    rules = [("style.css", *rule) for rule in declarations(css)]
    rules.extend(("index.html", *rule) for rule in page.rules)
    return list(problems(rules))


if __name__ == "__main__":
    errors = check_static()
    print("\n".join(errors) if errors else "没有档位以外的值")
    raise SystemExit(int(bool(errors)))
