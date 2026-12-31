"""prompt.py 里给 AI 的固定的话的英文版：只放数据（2026-12-13，AI 那一边的话加英文版）。

键是 prompt.py 里常量的名字（比如 "EDIT_PENDING"），值和那个常量同样的样子：字符串就是字符串，带 {k} 这类占位符的英文也带同样的占位符；
dict 就是同样键的 dict。取字一律经 prompt.text(name, lang)：lang 是 "en" 时取这里的，这里没有的退回中文（dict 按条退回）。
直白的英文，意思一条不变；用户写的字、本子名不翻译；英文按拼好以后的样子写，不对它跑 prompt._third：
只进固定规则（prompt.protocol）的几段写 the user，进每页消息的写 I（用户自己说话）。
中文几块直接相连的地方，英文这边在值的开头留一个空格（或由 prompt.py 用 GAP 隔开），tests/test_prompt_en.py 守着键、占位符和没有汉字。
用词照 CONVENTIONS.md 的表（和平板英文界面 static/i18n.js、README.en.md 一致）。
"""

EN = {
    # -- 拼法
    "GAP": " ",
    "LIST_SEP": ", ",
    "SEMI": "; ",
    "COMMA": ", ",
    "BAR": " | ",
    "ETC": " and others",

    # -- 时长、时刻、位置
    "SPAN": {"under": "under 1 s", "s": "{s} s", "ms": "{m} min {s:02d} s", "hm": "{h} h {m} min", "d": "{d} day(s)"},
    "CLOCK_DAY": "day {n}",
    "BOX": "x {x0:.0f}–{x1:.0f}, y {y0:.0f}–{y1:.0f}",

    # -- 书写过程
    "RED_LABEL": {"answered_other": " | red pen (answered: by another session)", "answered": " | red pen (answered)",
                  "aside": " | red pen (not circled this time; no answer needed)",
                  "where": 'written on the blue-ink note "{on}"', "mark_on": " | red pen (mark, {where}; no answer needed)",
                  "mark": " | red pen (mark; no answer needed)", "question_on": " | red pen (question, {where})",
                  "question": " | red pen (question)"},
    "BARE_HINT": ("{g}: red marks only, no words. Decide from the content how much each one points at (those few words, that line, "
                  "or a whole connected block), and state the scope you chose in the first half-sentence of your answer. "
                  "If two interpretations would give very different answers and you cannot decide, ask me first."),
    "BARE_SIGNS": 'Where its position is written, "+" joins pieces on the same line of the page, and "/" means a new line.',
    "TL_EMPTY": "This page has no handwriting yet.",
    "TL_PLACES": "Stroke groups (no writing process attached this time, only positions):",
    "TL_LEGEND_LINE": "★ marks {legend}.",
    "TL_HEAD": ("Writing process (times count from the first stroke on this page{legend}). This page has {n} stroke group(s); "
                "the last stroke was {span} ago."),
    "TL_LEGEND": "; ★ marks {legend}",
    "TL_OMITTED": "(The other {n} earlier group(s) are not listed.)",
    "TL_GONE": "Fully erased groups ({bits}; {n} stroke(s) in all) are not listed one by one.",
    "TL_GONE_REST": "{k} group(s)",
    "TL_GONE_REST_NOSTAR": "{k} group(s) without ★",
    "TL_START": "started at {clock}, took {span}",
    "TL_LATE": "{late} stroke(s) added later, at {clock}",
    "TL_NEXT": "right after the previous group",
    "TL_PAUSE": "after a pause of {span}",
    "TL_STROKES": "{n} stroke(s)",
    "TL_ALL_ERASED": ", all erased",
    "TL_SOME_ERASED": ", {k} of them erased",
    "TL_ERASED_AT": " (erased at {clock})",
    "READ_FIX": "On this page I corrected some readings; go by the corrected ones: {items}.",
    "READ_FIX_ITEM": '{anchor} "{guess}" → "{text}"',
    "MEM_FIXES": "Readings you got wrong before (I corrected them on confirmation cards): {items}.",
    "MEM_FIX_ITEM": '"{guess}" → "{text}"',
    "MEM_VOCAB": "Domain word list (for reference when reading handwriting): {items}.",
    "ROWS": " | split into {n} lines ({names})",
    "RECO_LANG": {"zh": "read as Chinese", "en": "read as English", "zh-only": "read as Chinese only", "en-only": "read as English only"},
    "READING": '"{r}"',
    "READING_ALT": " (or: {alts})",
    "JOINED": " | {prefix}read together with {others}: {readings}",
    "RECO": " | computer recognition{tag}: {readings}",
    "RECO_TAG": " ({name})",
    "RECO_ONLY": {
        "zh-only": '"read as Chinese only" means this computer has no English recognizer, so English is recognized as '
                   "similar-looking Chinese characters.",
        "en-only": '"read as English only" means this computer has no Chinese recognizer, so Chinese is recognized as '
                   "unrelated English letters.",
    },
    "ROWS_HINT": ("To point at only one line of a group that is split into lines, write anchor {g}:1 (line 1, counting from the top; "
                  "and so on). Writing only {g} lands in the middle of the whole group and looks like it points at another line."),

    # -- 这一页是什么
    "PAGE_FACTS": {
        "blank": "This page is blank paper; what is on it is my writing.",
        "zotero": "This page is a document page from a Zotero item (read-only reference material).",
        "pdf": "This page is a page of a PDF document: judge from the content whether it is my draft or reference material.",
        "board": "This page is something you pushed to the tablet.",
        "board_other": ("This page is something another session pushed to the tablet. You do not have its context from when it "
                        "pushed this page; treat it as content already on the paper."),
    },
    "FACT_WHO": {"other": "another session's", "self": "your own"},
    "FACT_Q": '"{q}"',
    "FACT_Q_BADGE": "the question at numbered badge {n}",
    "FACT_FULL": 'This page is the full text of {who} answer to {q} on page {page} of "{title}"; I am annotating it.',
    "FACT_EDITABLE": ('This page is a page of an imported document; the original file is {src} (to change it, first call '
                      'mcp__inkpad__ink_edit; see the "Editing files" rule).'),
    "FACT_BOARD_BY": ('This page is something another session (the one in the "{by}" folder) pushed to the tablet. You do not have '
                      "its context from when it pushed this page; treat it as content already on the paper."),
    "FACT_ON_DOC": "Written on the printed content of the document page: {ids}.",
    "FACT_HEAD": "This time: ",

    # -- 固定规则（protocol）：按拼好以后的样子写，第三人称
    "PROTO_TITLE": "## Handwriting on ThinkPaper (inkpad)",
    "PROTO_INTRO": ("The user writes, draws, and circles things by hand in ThinkPaper on a tablet, then taps AI to send the page, "
                    "instead of typing in the text box. These messages start with [ThinkPaper] and carry only this page's content: "
                    "image paths, the page, the original text, the writing process (for stroke groups g1, g2, ...: their order, "
                    "pauses, and what was erased and rewritten), and anything special this time. The fixed rules are all here and "
                    "are not repeated in the messages."),
    "PROTO_LOOK": ("Look: first use Read to view the images listed in the message, then understand what the user wrote "
                   "in the context of this session and the project files."),
    "PROTO_GROW": "What the user writes is often an idea in its early form: help it grow one step; do not finish the thought for the user.",
    "PROTO_READ": "Reading handwriting:",
    "PROTO_WRITE": "Writing back:",
    "PROTO_DRAW": "Drawing:",
    "PROTO_SUGGEST": "Suggestions:",
    "PROTO_MAP": "Concept maps:",
    "COLORS": ("Colors: red pen is the user's questions or requests for you; black pen is the user's own derivations and drafts; "
               "blue is notes written back earlier, mostly by you (if a message says which ones are not, treat those as content "
               'already on the paper). Red-pen questions answered in earlier rounds are marked "answered" in the writing process; '
               "dark blue with ★ is what the user adopted."),
    "RECO_HINT": ('"Computer recognition" is only supporting evidence: Windows recognizes handwriting by strokes and can split '
                  "characters incorrectly or confuse similar-looking ones. The parentheses say which language Windows read it as; "
                  "mixed Chinese and English is read as Chinese. When reading handwriting, refer to previously corrected readings "
                  "(transcriptions) and the domain word list."),
    "CONFIRM_HINT": ("Ask about handwriting that cannot be read reliably from the image and affects the meaning; when the image "
                     "is clearly legible, go by the image. Only for red-pen questions still to be answered this time, numbers and "
                     "symbols to be used in calculations, and content you will use to change files: if your reading clearly differs "
                     "from the computer recognition in the message on content words, numbers, or symbols, do not guess from context. "
                     "Use mcp__inkpad__ink_confirm, combined into one call per round, at most three places, and answer after you "
                     "get the reply. Do not ask when only punctuation or filler words differ; read other drafts and background from the "
                     "image, and state your assumptions when unsure."),
    "TWO_LAYERS": ("Two layers: the user taps AI to send only after finishing a passage, so there is no rush. "
                   "① Red writing is what the user explicitly wants you to do; do every item: answer what is asked, give what is "
                   "requested, and create or change files when asked (to change an imported document, follow the \"Editing files\" "
                   'rule). If the red writing says how to answer (for example "just give a hint"), answer that way; if not, set the '
                   'length by "Length this time" in the message, and if none is given, explain clearly (a short note plus either a '
                   "few necessary derivation steps or a paragraph). "
                   "② Beyond the red writing, read the whole page yourself and point out only real errors and omissions, few and "
                   "precise; if there are none, write nothing. At most one of these may be a nudge: the key point the user has not "
                   "thought of, placed with insert where it belongs (if a branch is missing, use box to point at the empty space "
                   "between the two branches); point it out and stop there; do not write it out for the user. For each one, give "
                   "the basis: which step, which paper, or which file in the project. "
                   "Do not change files on the computer unless the red writing asks for it."),
    "VOICE_HINT": ("Blue ink adds only what is not yet on the user's paper. This is the other side of item ② of \"Two layers\" above "
                   "(few and precise, point it out and stop there): still answer the red questions one by one; beyond the red "
                   "writing, if there is nothing new, write nothing; whatever you write must be new. "
                   "① When answering red writing, restate at most half a sentence of what the user already wrote, only to show where "
                   "you are continuing from; focus on what is not yet on this page: a connection the user has not made, a case that "
                   "was missed, or a question worth asking next. When the question itself needs only a direct answer, answer "
                   "directly; do not pad. "
                   "② Make clear whose idea it is: if an idea or plan in your blue ink was written by the user on the paper or raised "
                   'in the session, say it is the user\'s ("the step you wrote", "the approach you suggested"); if you and the user '
                   'settled it through back-and-forth, write "what we decided"; do not write as if you were presenting a plan. '
                   "This paper is the user's own thinking; if the blue ink reads like you are lecturing, the user cannot tell which "
                   "ideas were their own and which are new."),
    "EDIT_RULE": ("Changes follow only this one rule: ① explaining, checking, and making suggestions: just do it; "
                  "② when the user asks in red pen for you to rewrite one of your answers: if the red writing is on the card, put the "
                  "revised text below the card (write with card); if it is elsewhere on the paper, reply with a new write (anchor = "
                  "that red-pen group), and the user erases the old one; "
                  "③ changing an original file on the computer needs a clear file and scope: if the user has clearly said \"just "
                  'change these", change them without asking item by item (for an imported document, still call ink_edit first, '
                  "before touching it); "
                  "④ any extra changes you want to make on your own: propose them with suggest, one per place, and wait for the user "
                  "to adopt them; "
                  "⑤ you may explain using unconfirmed readings of handwriting if you state your assumptions, but do not use them "
                  "to change original files or in calculations."),
    "WRITE_HINT": ("What comes from ThinkPaper is answered on ThinkPaper, with mcp__inkpad__ink_reply. "
                   "Text written on the paper uses the same language as the user's writing: if the user writes English, reply in "
                   "English. "
                   "ThinkPaper decides where things go; you only need to point anchor at the right place: give a stroke group "
                   "number, and use box for printed text or places without a number. "
                   "Answering red writing: for a short answer use note (use question if your note is itself a question), with "
                   "anchor = the number of that red-pen question; it becomes a short note connected by a thin line (in a blank "
                   "notebook, if it covers what the user writes later, it folds into a small blue dot). "
                   "For a long answer use write, with anchor = the red writing it answers (or the strokes it talks about) and q = the "
                   "question as written: if there is room nearby and it is not too long, ThinkPaper places it on the page; otherwise "
                   "it shows a numbered badge, and the user taps it to see the full text, so it takes no room on the page (to choose "
                   "where it goes or keep it folded, use ink_reply's place and fold). "
                   "When the red pen is an instruction (mark, circle, sort, tidy up, ...), you can respond with marks only, then put "
                   "a tick on that red-pen group (anchor = its number) to show it has been handled. "
                   "Every time you reply, send one read for each of the red-pen groups, the groups you responded to, and the "
                   '"Groups without a reading yet" listed in the message (transcribe exactly as written). '
                   "Marks replace long text; more is not better, mark only what matters: mark directly on what the user wrote (or on "
                   "text on a document page); see the ink_reply description for how to use each correction mark. "
                   "Use a short note or a write only when it must be said in words. "
                   "In the session, say only in half a sentence what you wrote; things that do not fit on paper, such as code and "
                   "file changes, are done in the session as usual."),
    "CARD_HINT": ("Red writing on cards: when the user writes in red on a long-answer card, the message attaches an image of that "
                  "card and says how to answer; follow that section (write with card). Red writing on a blue-ink note on the paper "
                  "is answered like any other red-pen question on the paper."),
    "ASK_HINT": ("Question cards: use mcp__inkpad__ink_ask to send a card to the tablet only when you need the user's answer to "
                 "continue, or when a result does not fit on the paper; for what to do when there is no answer, see its description "
                 "and what it returns."),
    "SKETCH_HINT": ("Draw what is hard to explain in words: use sketch for box diagrams and flows, figure for data plots and function "
                    "curves that must be accurate (draw them on the computer first), and formula for formulas; see the "
                    "mcp__inkpad__ink_reply description for how."),
    "SUGGEST_HINT": ("suggest is only for changing documents: printed content on a document page (or a page pushed to the tablet), "
                     "following item ④ of the change rule, one per place, with anchor or box pointing at the part to change and text "
                     'saying what to change it to (such as "Change to: ..." or "Delete this sentence"). If the user\'s own handwriting '
                     "has an error, use correction marks (strike saying what to change it to, insert, cross with a reason), not "
                     "suggest: a suggest that points at handwriting or is in a blank notebook is drawn by ThinkPaper only as a short "
                     "note, with no ✓ ×. The user taps ✓ / × next to the suggestion box on the tablet; the decision comes to you with "
                     "the user's next message; do what it says there."),
    "FILE_HINT": ("Editing files: to change a document that has been imported into ThinkPaper (the original file of a document page "
                  "the user sent, or one the user named in the session; restoring an old version from a backup over the current one "
                  "also counts), call mcp__inkpad__ink_edit before touching it, and follow its description and what it returns."),
    "MAP_HINT": ("When the user draws a concept map (boxed or circled words connected with arrows), interact on the map: add "
                 "relation words, suggest concepts, add links, group things (label, node, link, group); see the "
                 "mcp__inkpad__ink_reply description for how."),
    "OTHER_HINT": ("Other messages: messages such as [ThinkPaper: notebook] and [ThinkPaper: withdrawn] say what they are and how "
                   "to answer. To check a whole notebook, push a page for the user to mark up, import a whole document, or see the "
                   "page the user has open in ThinkPaper right now, use mcp__inkpad__ink_scan, ink_show, ink_import, and ink_snapshot "
                   "respectively; see each one's description for how."),

    # -- 每页消息里的几段
    "DOT_HINT": ("Small blue dots without numbers in the image are folded short notes: my later writing covered them, or there was "
                 "no room nearby when they arrived, so the tablet folded each into a dot; I can tap one to see it."),
    "OPEN_TAG": " (placed on the page)",
    "OPEN_HINT": 'For long answers marked "placed on the page", the image shows the blue-ink text itself, not a numbered badge.',
    "SIZE_LINE": {
        "brief": "Length this time: Brief (just a touch) — only marks and one or two short notes, no long explanation.",
        "full": ("Length this time: Detailed — explain completely, derive what needs deriving, give the basis for each step, "
                 "and put long parts in a write."),
    },
    "OTHERS_TAG": "[not written by you]",
    "MAP_KIND": {"label": " suggested relation word", "node": " suggested concept", "link": " suggested link",
                 "group": " suggested group"},
    "VERDICT_WHERE": {"doc": " (on the document)", "mine": " (on what I wrote)"},
    "VERDICT_ROW": '- {id}{tag}{kind} "{text}": {verdict}{near}',
    "VERDICT_YES": "adopted",
    "VERDICT_NO": "not adopted",
    "VERDICT_NEAR": "; I wrote {near} next to it",
    "VERDICT_WHAT": {"edits": "the dashed boxes are changes you suggested",
                     "maps": "the dashed lines are things you suggested adding to the concept map",
                     "both": "the dashed lines are changes you suggested and things you suggested adding to the concept map"},
    "VERDICT_WHAT_EARLIER": {"edits": "the dashed boxes are changes suggested earlier",
                             "maps": "the dashed lines are things suggested earlier to add to the concept map",
                             "both": "the dashed lines are changes suggested earlier and things suggested to add to the concept map"},
    "VERDICT_OTHERS": " (those marked {tag} were suggested by other sessions)",
    "VERDICT_EDITS_PREFIX": "Changes: ",
    "VERDICT_EDITS": ("{prefix}apply the ones I agreed to. For those on the document, call mcp__inkpad__ink_edit before touching it "
                      "(path = the original file, no mode: it asks me on the tablet whether to overwrite or save a copy, and makes a "
                      "backup first), edit the file at the path it returns, and after editing import the edited file with "
                      "mcp__inkpad__ink_import; to change two files, call ink_edit twice. For those on what I wrote, I will change "
                      "them myself; you do not need to. Do not apply the ones I did not agree to; where I wrote something next to one, "
                      "first look at what I wrote."),
    "VERDICT_MAPS": ("Relation words, concepts, links, groups: the adopted ones are now solid lines on the tablet and count as part "
                     "of my map; the ones not adopted have faded, do not suggest them again; where I wrote something next to one, "
                     "first look at what I wrote."),
    "VERDICT_RESULT": ("After making the adopted changes, tell me the result of each one with ink_reply's result (anchor = the "
                       "s-number, ok = true / false; if it was not done, explain why in one sentence)."),
    "VERDICT_HEAD": "Decisions on suggestions: for the items labeled {ids} in the image, {what}. I decided on each one:\n",
    "OWED_PAGE": ", page {page}",
    "OWED_ROW": "- Submission {sub}{where}: {ids}",
    "OWED_HEAD": "Changes not reported yet: you have not yet told me with result whether these ones I adopted earlier were made:\n",
    "OWED_TAIL": ("\nFor the ones done, report each with result via mcp__inkpad__ink_reply (submission = that submission number above, "
                  "plus page for a whole notebook; anchor = the s-number, ok = true / false; if it was not done, explain why in one "
                  'sentence); for the ones not done yet, apply them as instructed under "Decisions on suggestions" in that message, '
                  "then report."),
    "PREV_BADGE": "Numbered badge {n}",
    "PREV_LONG": "Long answer",
    "PREV_WAS_NOTE": " (originally a short note)",
    "PREV_Q": " (question: {q})",
    "PREV_ITEM": "{head}{tag}{where}{q}: {text}",
    "PREV_REDO": ' (rewritten as "{name}")',
    "PREV_REPLY": ' (replying to the red writing "{q}")',
    "PREV_MORE": "\n  - Continued{tag}{q}: {text}",
    "KIND_ZH": {"note": "short note", "question": "short note", "suggest": "suggestion", "underline": "underline", "circle": "circle",
                "arrow": "arrow", "tick": "tick", "cross": "cross", "strike": "strikethrough", "insert": "insertion mark",
                "wavy": "wavy line", "highlight": "highlight", "brace": "brace", "number": "number", "label": "relation word",
                "node": "suggested concept", "link": "suggested link", "group": "suggested group", "sketch": "sketch",
                "figure": "figure", "formula": "formula"},
    "ITEM_BADGE_N": "numbered badge {n}",
    "ITEM_BADGE": "numbered badge",
    "ITEM_DOT": "short note folded into a small blue dot",
    "ITEM_NOTE": "note",
    "ITEM_TEXT": ' "{text}"',
    "ITEM_GROUPS": " ({gs})",
    "OTHERS_BY_ONE": "written by {who}",
    "OTHERS_BY_EACH": "{c} written by {who}",
    "OTHERS_LINE": ("{n} blue-ink note(s) on this page were not written in this session ({by}), and you do not have their context: "
                    "treat them as content already on the paper, not as things you said."),
    "OTHERS_LISTED_ALL": "The notes marked {tag} in the list below are all of them",
    "OTHERS_LISTED_SOME": "The notes marked {tag} in the list below are {k} of them",
    "OTHERS_MORE": " and others ({n} in all)",
    "OTHERS_REST": "the others are: ",
    "OTHERS_ALL": "They are: ",
    "OTHERS_END": ".",
    "CARD_NOTE": ("The card at numbered badge {n} was originally a short note you wrote on the paper: I wrote on it in red pen, so "
                  "it folded into numbered badge {n}; see image {img}: the blue ink is your short note (with the line breaks from the "
                  "paper), and the red writing is mine."),
    "CARD_NOTE_BY": ("The card at numbered badge {n} was originally a short note {by} (not you) wrote on the paper: I wrote on it in "
                     "red pen, so it folded into numbered badge {n}; see image {img}: the blue ink is that short note (with the line "
                     "breaks from the paper), and the red writing is mine."),
    "CARD": ("On the card at numbered badge {n} I wrote notes in red pen; see image {img}: the blue ink is your earlier answer, and "
             "the red writing is mine."),
    "CARD_BY": ("On the card at numbered badge {n} I wrote notes in red pen; see image {img}: the blue ink is an earlier answer by "
                "{by} (not written by you), and the red writing is mine."),
    "CARD_REPLY": (" Respond with ink_reply's write, card = {n}{page}, q = the red writing as you read it, text = your response; "
                   "the response goes below that card (to rewrite the whole thing, also write it below)."),
    "CARD_PAGE": " (and also page={page})",
    "CARD_IMG": "- Card at numbered badge {n}: {img} ({what})",
    "CARD_IMG_NOTE": "the blue ink is the short note {who} originally wrote on the paper; the red writing is what I wrote on it",
    "CARD_IMG_ANSWER": "the blue ink is the earlier answer by {who}; the red writing is what I wrote on the card",
    "CARD_YOU": "you",
    "BOOK_TEXT": "The original text of this page{excerpt}:\n",
    "BOOK_EXCERPT": " (excerpt)",
    "BOOK_WHERE": "The full original text is on page {page} of {path}; read it when you need to check.",
    "SHEET_NONE": "The stroke sheet cannot hold the strokes from this round; see the full-page image.",
    "SHEET_HINT": "each line of strokes cropped out at a uniform letter height, with the number on the left",
    "SHEET_MANY": "; the newest and unanswered ones come first, on the first sheet",
    "SHEET_ONE": "; use this one when reading the handwriting",
    "SHEET_OMITTED": "; for earlier strokes or marks not on the stroke sheet, see the full-page image",
    "SHEET_LINE": "Stroke sheet: {paths} ({hint})",
    "STITCH_NONE": "no handwriting groups",
    "STITCH_MANY": "{head}, ..., {tail} ({n} group(s) in all)",
    "STITCH_TOTAL": " ({n} group(s) in all)",
    "TILE_WINDOW": "the window image",
    "TILE_DETAIL": "detail image {regions}",
    "TILE_LOCATOR": "the locator image",
    "CUT_PART": "{name} part {part}",
    "WINDOW_LINE": "- Window (the area on screen when AI was tapped): {path} (page coordinates {box}; scale {scale:.3f})",
    "IMG_THIS": "this image",
    "IMG_OVERVIEW": "the overview image",
    "MISSING_WHERE": "see the writing process for positions",
    "MISSING_IN_TILE": "{tile} has {groups}",
    "MISSING_LINE": "Groups without a number label on {name}: {groups} ({where}).",
    "STRIPS_HINT": ("{groups}: these groups have no number label on any image; each strip enlarges one group, with the number on the "
                    "left and a gray dashed box around its strokes"),
    "STRIPS_ASIDE": "; groups touching printed text are also here",
    "STRIPS_OVERFLOW": "; groups that do not fit in the label strips are listed below",
    "STRIPS_LINE": "- Label strips: {paths} ({hint})",
    "STITCH_FRAMES_P": ("R tiles with a solid frame have a detail image, dashed frames are only in the overview; light gray P frames "
                        "match the table of read paragraphs"),
    "STITCH_FRAMES": "solid frames have a detail image; dashed frames are only in the overview",
    "STITCH_FRAMES_LOC_P": ("R tiles with a solid frame have a detail image or the window image (it may show only part of the tile), "
                            "dashed frames have no detail image of their own; light gray P frames match the table of read paragraphs"),
    "STITCH_FRAMES_LOC": ("tiles with a solid frame have a detail image or the window image (it may show only part of the tile); "
                          "tiles with a dashed frame have no detail image of their own"),
    "STITCH_OVERVIEW": "- Overview: {path} ({notes}; {frames}; box pixel coordinates are measured on the overview image)",
    "STITCH_WRITTEN": " (the window while writing {groups})",
    "STITCH_TILE": "- Detail {name}: {path} (page coordinates {box}; scale {scale:.3f}; {groups})",
    "STITCH_TILE_BARE": ("- Detail {name}: {path} (no number labels on this one; the numbers are on the locator image, inside the frame "
                         "with the same name; page coordinates {box}; scale {scale:.3f}; {groups})"),
    "STITCH_TILE_LOC": ("- Detail {name}: {path} (no number labels on this one; the numbers are on the locator image, inside the frame "
                        "whose name tag says {file}; page coordinates {box}; scale {scale:.3f}; {groups})"),
    "STITCH_LOCATOR": ("- Locator image: {path} (none of the detail images has number labels; the numbers are on this image: each group "
                       "has a thin purple box, and its number, white on purple, sits at the group's left end, moved aside to a spot "
                       "clear of strokes when it would cover them; the thick colored frames are the areas of the detail images, one "
                       "color each, with a name tag of the same color at the top-left corner giving its file name; page coordinates "
                       "{box}; scale {scale:.3f})"),
    "STITCH_LINK": "{group} runs from {a} to {b} (this only says it is the same line; for where it points, go by the image).",
    "STITCH_QUESTIONS": "Unanswered red-pen questions",
    "STITCH_MARKS": "Red-pen marks",
    "STITCH_ONLY": "{label} only in the overview: {groups}",
    "STITCH_NO_TILE": "{label} without a detail image: {groups}",
    "STITCH_NO_TILE_END": " (see them in the overview, and on the locator image or stroke sheet if they are there).",
    "STITCH_END": ".",
    "STITCH_ONLY_OLD": "Unanswered red pen only in the overview: {groups}.",
    "STITCH_REGION": "Dashed overview frame {id}: {groups}.",
    "PARA_ROW": "{pid} [{refs} | {color} | {status}] {text}",
    "PARA_COLOR": {"red": "red", "black": "black"},
    "PARA_STATUS": {"已确认": "confirmed", "已更正": "corrected", "AI 读·未核": "AI read, unchecked"},
    "PARA_HEAD": "Table of read paragraphs",
    "PARA_NOTE": ('Rows with a P number are readings the user confirmed or corrected; rows marked "AI read, unchecked" are readings '
                  "an AI sent before that the user has not checked: read them again from the image. Where the image and the table "
                  "disagree, go by the image and ask with ink_confirm."),
    "PARA_NOTE_CHECKED": ("Rows with a P number are readings the user confirmed or corrected. Where the image and the table "
                          "disagree, go by the image and ask with ink_confirm."),
    "PARA_LAYOUT": ("A row with several group numbers is text on the same line of the paper (when one reading spans several lines, "
                    "those lines together); the readings are joined by position, left to right and top to bottom; something like "
                    "g3:1 is line 1 of that group. When writing back and sending readings, still use single group numbers (for "
                    "readings sent by line, still write g3:1)."),
    "PARA_SENTENCE": ("A row with several group numbers is one sentence written in several groups; the readings are joined in "
                      "writing order. When writing back and sending readings, still use single group numbers."),
    "UNREAD_MORE_ONLY": "{more} more group(s) have no reading yet; add them next time.",
    "UNREAD": "Groups without a reading yet: {ids}. This time also send one read for each of them (transcribe exactly as written).",
    "UNREAD_MORE": " {more} more group(s) were written earlier; add them next time.",

    # -- 单页消息
    "MSG_SNAPSHOT": "[ThinkPaper: snapshot] This is the current page of ThinkPaper on my tablet (you fetched it with ink_snapshot).",
    "MSG_HEAD": "[ThinkPaper] I wrote something on my tablet and sent it to you.",
    "MSG_LASSO": ("This time I used the lasso to circle only {ids} for you: respond only to these groups ({count}): answer the "
                  "questions, and check the rest for errors and omissions. Other strokes and notes on the page are background, only "
                  "for context; do not respond to them. Red writing I did not circle needs no answer this time, and no reading. "
                  'Circled red writing marked "answered" is something I want you to look at again.'),
    "STAR_LASSO": "the groups I circled with the lasso this time",
    "MSG_NOTES": "the gray numbers g1, g2, ... next to the strokes are stroke groups",
    "MSG_NOTES_ERASED": "; light gray is strokes I erased",
    "MSG_IMG_SNAPSHOT": ("- The part of this page with strokes: {crop} (a snapshot is cropped to the outer box of the strokes; content "
                         "outside it is not in the image; {notes})"),
    "MSG_IMG_PAGE": "- This page: {crop} ({notes})",
    "MSG_SHEET_PENDING": ("Stroke sheet: {paths} (a supplementary view of pending strokes; see the other pending groups in the "
                          "detail images by tile number, or in the overview)"),
    "MSG_SHEET_PENDING_NONE": ("The supplemental stroke sheet cannot fit any pending group in full; see them in the detail "
                               "images by tile number, or in the overview."),
    "MSG_SHEET_PENDING_LOC": ("Stroke sheet: {paths} (a supplementary view of pending strokes; find the other pending groups by number "
                              "on the locator image: for one inside a detail image's frame, look at that detail image; for one that "
                              "image does not show, and for the rest, look at the overview)"),
    "MSG_SHEET_PENDING_NONE_LOC": ("The supplemental stroke sheet cannot fit any pending group in full; find them by number on the "
                                   "locator image: for one inside a detail image's frame, look at that detail image; for one that "
                                   "image does not show, and for the rest, look at the overview."),
    "MSG_ZOOM": ('- Zoom: {path} (the newly written and unanswered part, enlarged; only for seeing clearly, box coordinates still '
                 'follow the "This page" image)'),
    "MSG_READ_FIRST": "First use Read to view these images ({count}):\n",
    "MSG_PAGE": "Page: {label}.",
    "MSG_PREV_TAGGED": "Notes written back on this page before (those marked {tag} were written by other sessions):",
    "MSG_PREV": "Notes you wrote on this page before:",
    "MSG_DOTS": " Their text is in the items above.",
    "MSG_CARDS": "Red writing on cards:\n",
    "MSG_WRITE_BACK": 'Write back with mcp__inkpad__ink_reply (submission="{sub_id}").',

    # -- 工具结果
    "ASK_IGNORED": ("The user ignored this question and did not answer. Do not ask the same question again; continue with the safest "
                    "approach, or stop and explain in the session. Do not make risky choices for the user."),
    "EDIT_PENDING": ("The user has not chosen yet (the card stays at the top of the tablet). Stop here this turn and wait: do not "
                     "choose for the user, and do not touch this file yet. When the user chooses, it arrives as a new message "
                     "([ThinkPaper: answer]); then call ink_edit again with mode, as that message says."),
    "EDIT_WITHDRAWN": ("This card has been withdrawn: ink_edit was already called with mode for this file just now and it is done; "
                       "follow what that call returned."),
    "EDIT_IGNORED": ("The user ignored it. Do not change this file this time (no backup was made, no new file was created, and the "
                     "original file is untouched). Do not ask the same question again; if needed, say in the session that it was not "
                     "changed."),
    "IMPORT_REMIND": ("Reminder: this file was changed after it was last imported, but the backups have no record since then. If you "
                      "changed it, you did not call mcp__inkpad__ink_edit before changing it, and the user cannot undo this change on "
                      "the tablet; next time you change an imported document, call ink_edit before touching the file. If the user "
                      "changed it themselves, ignore this."),
    "REPLY_LONG_NOTE": ("Item {k} ({type}) is about {n} characters, longer than a short note (over {max} characters), so it was "
                        "treated as a long answer and placed next to {where} (ThinkPaper places it on the page or folds it into a "
                        "numbered-badge card, depending on space). For long answers use write directly (when answering red writing, "
                        "include q, so the top of the card shows what was asked)."),
    "REPLY_END_ANCHOR": ("Item {k}: this write has anchor set to end, so it is treated as not specifying which question it "
                         "answers. ThinkPaper places the numbered badge (next to the last unanswered red-pen question this round). For write, set anchor "
                         "to the red-pen group it answers."),
    "REPLY_END_WRITE": ("Item {k}: this write has anchor set to end. A long answer has no \"after the page content\" position "
                        "(that is for sketch, figure and formula), so it is treated as not saying which red-pen question it "
                        "answers. For write, set anchor to the red-pen group it answers."),
    "REPLY_NO_GROUP": ("Item {k}{type}was not written: this page has no such group for {refs} (groups on this page: {ids}). "
                       "To point at printed text or a blank area of the page, use box instead (a pixel box in that page's image "
                       "in the message)."),
    "REPLY_NO_GROUP_REF": "{field} {ref}",
    "REPLY_GROUPS_MORE": "{ids} and others, {n} in all",
    "REPLY_WHICH_RED": ("Item {k}{type}was not written: it is not clear which red-pen question it answers (its anchor does not "
                        "point at a group still on this page), and this page still has {ids} unanswered. To answer one, set "
                        "anchor to that group (one item per question); if this item is not answering them, add fold: true to "
                        "keep it folded."),
    "REPLY_ONE_RED": ("Item {k}{type}does not say which red-pen question it answers (its anchor does not point at a group still "
                      "on this page); {g} is the only unanswered one left on this page, so it counts as answering {g}."),
    "REPLY_FOLD_KEPT": ("Item {k}{type}has fold: it is kept folded and does not count as answering any red-pen question (still "
                        "unanswered on this page: {ids})."),
    "REPLY_NUMBER_DROPPED": ("Item {k} (number) was not drawn: it points at the same place as a long answer; ThinkPaper adds the "
                             "numbered badge itself, so do not draw a separate number to match it."),
    "REPLY_REJECTED": "Item {k}{type}was not written: {why}.",
    "REPLY_BAD_RESULT": ('Item {k}: the result anchor "{s}" is not an s-number from "Decisions on suggestions" in that message, so it '
                         "was not recorded."),
    "REPLY_MISSING_READS": ("Readings are still missing for {ids} (they are needed for the red-pen groups, the groups you responded "
                            "to this time, and the groups listed in the message as having no reading yet): add one read for each "
                            "(anchor = the group number, text = a transcription exactly as written, no translation, no explanation)."),
    "MISSING_TEXT": {"cross": "missing text (one sentence: why it is wrong)",
                     "wavy": "missing text (one sentence: what is in doubt)",
                     "strike": "missing text (one sentence: what to change it to, or why to delete it)",
                     "insert": "missing text (the words to insert)",
                     "number": "missing text (the number)", "read": "missing text (the reading)",
                     "label": "missing text (the relation word)", "node": "missing text (the concept)",
                     "suggest": "missing text (what to change it to)"},
    "EDIT_OFFLINE": ('ThinkPaper is not open on the tablet, so no card can be shown: ask the user in the session whether to overwrite '
                     'the original file or save a copy when changing "{name}", then call ink_edit again with mode (overwrite / '
                     "saveas). The original file is untouched."),
    "EDIT_GO_OVERWRITE": ("You can edit now: edit {original} itself (overwriting the original file; the version before the change is "
                          "backed up, and the user can undo it on the tablet)."),
    "EDIT_GO_SAVEAS": ("A copy has been saved: {target} (identical to the original file). Edit this new file; do not touch the "
                       "original file {original}."),
    "EDIT_GO_LOCAL": ("The notebook for this file on the tablet is set to Local only: after editing, do not import it with "
                      "mcp__inkpad__ink_import (it will be refused), and the notebook on the tablet will not be replaced. To replace "
                      'it, ask the user to tap "Send to" in the tablet sidebar and pick a session (that turns off Local only).'),
    "EDIT_GO_NEW": ("This file has never been imported into ThinkPaper, so there is no matching notebook on the tablet (it was backed "
                    "up as usual); to put it on the tablet, after editing, import{what} with mcp__inkpad__ink_import."),
    "EDIT_GO_IT": " it",
    "EDIT_GO_IMPORT": ('After editing, import {target} with mcp__inkpad__ink_import; "{title}" on the tablet is replaced with the new '
                       "version in place{switch}. Then report with ink_reply's result, one by one, whether each adopted suggestion "
                       "was made."),
    "EDIT_GO_SWITCH": ", and from then on further edits go to this new file",
    "UNDO_HEAD": "[ThinkPaper: withdrawn]",
    "UNDO_WHEN": " (the backup from {t})",
    "UNDO_SWITCHED": ("On the tablet I undid that save-a-copy: the notebook on the tablet is back on the original file {path}; the "
                      "saved copy {saved_as} stays on the computer and was not deleted. Further edits go to the original file (call "
                      "mcp__inkpad__ink_edit first, as usual)."),
    "UNDO_SAVEPDF": 'On the tablet I undid the last "Save to PDF": {path} is back to how it was before{when}.',
    "UNDO_EDIT": ("On the tablet I undid the last change to {path}: the file on the computer is back to how it was before that "
                  "change{when}, and the notebook on the tablet was switched back too."),
    "UNDO_ASIDE": ("The file was changed again after that change; before undoing, that version was backed up to {aside}, and you "
                   "can get it back from there if needed."),
    "UNDO_WARNING": " ({warning})",
    "UNDO_TAIL": "This is just to let you know; no reply and no action needed.",
    "REDO_WANT": {
        "clear": ("Standard", "explain it clearly: write a few necessary derivation steps or a paragraph of explanation"),
        "brief": ("Brief", "make it shorter: keep only the one or two most important sentences (and a formula if needed), and "
                           "delete the rest"),
        "full": ("Detailed", "explain it in full: explain completely, derive what needs deriving, and give the basis for each step"),
    },
    "REDO_CARD_NOTE": "the small card of a short note",
    "REDO_CARD": "the card at numbered badge {n}",
    "REDO_HEAD": '[ThinkPaper: rewrite] On the tablet I tapped "{name}" on {card}. Please rewrite this answer: {how}.',
    "REDO_BY": ("This answer was written by {by} (not you), and you do not have its context: rewrite it from the original text "
                "below."),
    "REDO_ORIGINAL": "Original answer",
    "REDO_COLON": ":\n",
    "REDO_TIER": 'Existing "{name}" version:\n{body}',
    "REDO_MORE": "Follow-ups already written below the card:\n",
    "REDO_MORE_Q": '- (replying to the red writing "{q}") ',
    "REDO_NO_CARD": "no card needed",
    "REDO_CARD_N": "card = {n}",
    "REDO_WRITE_BACK": ('Write back with mcp__inkpad__ink_reply (submission="{sub_id}"): one write (use write even if it is short, '
                        "not note), {address}, text = one long answer at this level, as the card body."),

    # -- 整本消息
    "SCAN_NEW": "with new strokes",
    "SCAN_WRITTEN": "that have writing",
    "SCAN_HEAD_TABLET": '[ThinkPaper: notebook] I am sending you the pages of "{title}" {which}, all together ({n} page(s)).',
    "SCAN_HEAD": '[ThinkPaper: notebook] The pages of "{title}" {which} (you fetched them with ink_scan; {n} page(s)).',
    "SCAN_NONE": "No pages match.",
    "SCAN_NONE_OLD": " ({k} page(s) have no new strokes)",
    "SCAN_GUIDE": ("One image per page; use Read to view them page by page. The gray numbers g1, g2, ... next to the strokes in an "
                   "image are that page's stroke groups (numbering starts from g1 on each page)."),
    "SCAN_GUIDE_WINDOW": "The current page also has a window image; box coordinates still follow that page's full-page image.",
    "SCAN_GUIDE_STAR": ("★ marks strokes newly written or erased; look at these first. For pages you have seen, this counts from when "
                        "you last saw them."),
    "SCAN_SKIPPED": "{k} more page(s) have no new strokes and are not attached",
    "SCAN_TRUNCATED": ("Too many pages: {k} more page(s) after these are not attached (fetch them by page number with the pages "
                       "parameter of ink_scan)"),
    "SCAN_TRUNCATED_AT": {"one": ("Too many pages: page {nos} is not attached (fetch it by page number with the pages parameter "
                                  "of ink_scan)"),
                          "many": ("Too many pages: pages {nos} are not attached (fetch them by page number with the pages "
                                   "parameter of ink_scan)")},
    "SCAN_PAGE": "── Page {no}: {label}",
    "SCAN_IMAGE": "Image: {image}",
    "SCAN_CLIP": " (cropped to y {top:.0f}–{bottom:.0f} only; pixel in the image ÷ {scale:.2f} + {top:.0f} = page y coordinate)",
    "SCAN_LONG": (" (this page is long, so the image is scaled down to {scale:.2f}×; if it is hard to read, use region=[y0,y1] of "
                  "ink_scan to enlarge a part; page y coordinate = pixel in the image ÷ {scale:.2f}{off})"),
    "SCAN_PDF": ("The original text of this document page is on page {page} of {pdf} (read it when you need to check the printed "
                 "content)"),
    "SCAN_QUEUE_ALL": "all",
    "SCAN_QUEUE_SOME": "{k} of them",
    "SCAN_QUEUE_OTHER": ("{n} more note(s) written back to this page are queued ({who} written by other sessions, not this one); they "
                         "land only when the tablet opens this page and are not in the image yet; do not write them again."),
    "SCAN_QUEUE": ("{n} note(s) you wrote back to this page earlier are still queued; they land only when the tablet opens this page "
                   "and are not in the image yet; do not write them again."),
    "SCAN_FIRST_OTHER_NEW": ("This is your first look at this page; another session has seen part of it: ★ marks what was written "
                             "or erased since then; look at these first. The rest is content already on the paper; no need to answer "
                             "it again."),
    "SCAN_FIRST_OTHER": "This is your first look at this page; another session has seen it; nothing new has been written on it since then.",
    "SCAN_FIRST": "This is your first look at this page; all strokes count as new.",
    "SCAN_NOTHING_NEW": "Nothing new has been written on this page since last time.",
    "SCAN_HERE_OTHER": ("This is the page I was on when I tapped AI. It is your first look at it; another session has seen it; "
                        "nothing new has been written on it since then."),
    "SCAN_HERE": "This is the page I was on when I tapped AI; nothing new has been written on it this time.",
    "STAR_SCAN": "strokes written or erased since last time",
    "SCAN_ANSWERS_TAGGED": ("Long answers written back to this page before (the blue numbered badges in the image; those marked {tag} "
                            "were written by other sessions):"),
    "SCAN_ANSWERS": "Long answers you wrote on this page before (the blue numbered badges in the image):",
    "SCAN_FORMULAS": "Formulas written back to this page before:\n",
    "SCAN_DOTS": " The folded ones on this page are:\n",
    "SCAN_WRITE_BACK": ('To write back to a page, use mcp__inkpad__ink_reply (submission="{sub_id}", page=page number), with anchor = '
                        "that page's stroke group numbers and box = pixel coordinates in that page's image; call it separately for "
                        'each page. ink_confirm also needs submission="{sub_id}" and page.'),

    # -- 确认卡片、问话卡片的回答
    "CONFIRM_LATE": ("[ThinkPaper: confirmed] Earlier you asked me on ThinkPaper about handwriting you were unsure of ({where}); here "
                     "are my answers:"),
    "CONFIRM_THERE": "that spot",
    "CONFIRM_GUESS": ' (you read it as "{guess}")',
    "CONFIRM_SKIP": ("I did not answer (skipped). Leave the places with important reading differences open for now, go by your own "
                     "understanding for the rest, and say in your reply that this spot is a guess."),
    "CONFIRM_YES": 'Yes, it is "{text}".',
    "CONFIRM_IS": 'It is "{text}".',
    "CONFIRM_ROW": "{k}. {where}: {ask}{guess} → {ans}",
    "CONFIRM_LATE_TAIL": ("Please continue on this basis. If anything already written back to ThinkPaper was based on a wrong reading, "
                          "add a correction with ink_reply (you cannot take back blue ink once written; I will erase it myself), and "
                          "send a new read for each of these groups using these readings (the new one replaces the old one)."),
    "CONFIRM_TAIL": "(Go directly by these readings; for any of these groups you send a read for, use these readings.)",
    "EDIT_CHOICE": {"覆盖": "Overwrite", "另存": "Save a copy"},
    "ASK_CHOSE": 'I chose "{choice}".',
    "ASK_EDIT_LATE": ('[ThinkPaper: answer] Earlier you wanted to change {path} and asked me on the tablet whether to overwrite the '
                      'original file or save a copy. I have now chosen "{choice}". Next, call mcp__inkpad__ink_edit again '
                      "(path={path}, mode={mode}) and do what it returns."),
    "ASK_IMAGE": "I wrote my answer by hand on the card; the image is at {image}: use Read to view this image and read what I wrote.",
    "ASK_TAPPED": 'I tapped "{choice}".',
    "ASK_LATE": ('[ThinkPaper: answer] Earlier you asked me with a question card on the tablet: "{question}". I have now answered: '
                 "{got}\nPlease resume from where you stopped, based on this."),
}
