"""relations.py 里给 AI 的位置说法的英文版：只放数据（2026-12-14，F2：英文消息里漏的中文位置说法）。

键是 relations.py 里常量的名字（R_ 开头），值和那个常量同样的样子：字符串带同样的占位符，dict 同样的键。
取字一律经 relations._t(name, lang)：lang 是 "en" 时取这里的，这里没有的退回中文。tests/test_relations_en.py 守着键、占位符和没有汉字。
用词照 CONVENTIONS.md 的表、和 prompt_en.py 一致：块 piece、行 line、段 block、组 group、蓝字批注 blue-ink note、回头补写 added later。
"""

EN = {
    # -- 拼法
    "R_LIST_SEP": ", ",
    "R_SEMI": "; ",
    "R_ETC": " and others",
    # -- 方位：键是 relations 里认方位用的原值（_direction、_facing、_side_lines 给的），值是句子里怎么说
    "R_SIDES": {"右侧": "to the right of", "左侧": "to the left of", "上方": "above", "下方": "below",
                "正上方": "directly above", "正下方": "directly below"},
    "R_LR": {"左": "left", "右": "right"},
    "R_SHAPE": {"括号": "bracket", "竖线": "vertical line"},
    # -- 圈
    "R_CIRCLE": "circles {items}",
    "R_CIRCLE_EDGE": " (its edge touches {items})",
    # -- 横线
    "R_BLOCK": "; with the lines above and below it, {count} lines are left-aligned and adjacent, and this is line {no}: {text}",
    "R_STRUCK": "drawn through {items}",
    "R_UNDER": "drawn under {items}",
    "R_REST_COUNT": " (this line also has {n} more pieces)",
    "R_REST": " (this line also has {items})",
    "R_WHOLE_LINE": " (the whole line)",
    "R_ABOVE_ONE": "not attached to any line; the nearest handwriting above it is {last}",
    "R_ABOVE_AREA": ("not attached to any line; the nearest handwriting above it, within its left-right span, is the area "
                     "x {x0:.0f}–{x1:.0f}, y {top:.0f}–{y1:.0f} ({count} groups, bottom line {last})"),
    # -- 竖线、括号
    "R_SIDE": "drawn vertically {side} {n} lines: {listed}",
    "R_WHOLE_BLOCK": " (the whole block)",
    "R_FACING": "; on its {other} side it faces {ref}",
    "R_BR_ENCLOSE": "encloses {n} lines on its {open} side: {listed}{tail}",
    "R_BR_BESIDE": "is next to {n} lines on its {open} side: {listed}{tail}",
    "R_BR_CHAIN": "the {k} strokes in {groups} join into one {shape}, which {what}",
    "R_BR_HOST": "{host} has a {shape} in it, which {what}",
    "R_BR_PART": " ({side} part)",
    # -- 红笔、黑字挨着谁
    "R_BETWEEN": "between {a} and {b}",
    "R_TWO": "near two places (check the image)",
    "R_AT": "{side} {name}",
    "R_LATE": "added later",
    "R_LATE_AT": "added later, written {side} {gid}",
    "R_NEXT_RIGHT": "continues to the right of {name}, on the same line",
    "R_NEXT_BELOW": "continues below {name}",
    # -- 纸上的蓝字（blue_targets）怎么称呼
    "R_BLUE": {"figure": "figure", "sketch": "sketch", "formula": "formula", "note": "blue-ink note"},
    "R_BLUE_LABEL": "{name} ({label})",
    "R_BLUE_BY": "{ai}'s {name}",
}
