"""server.py 里给 AI 的固定的话的英文版（2026-12-13，AI 那一边的话加英文版）。只放数据。

- EN：键是 server.py 里那句中文常量的名字，占位符和中文一样（tests/test_en_server.py 守着）；server.say(name, lang) 按名字取，
  英文缺了退回中文。照中文直译；消息里用户自称 I（和 prompt 的英文单页消息一样）。
- NAMES、PUSH_PREFIX：自带的本子名给英文的 AI 怎么说，和平板英文界面（static/i18n.js）一样。
- PHRASES：报错里截出来的那几段中文说法（「这一页所在的那本」这类调用处传的话、能导入哪几种）的英文。
- ERRORS：经 /bridge/* 回给 AI 的报错（大多是 App 深处 raise 的，平板的 /api/* 也走那些函数）：中文句式（整句对上）→ 英文。
  截出来的段落经 server._en_piece 换；名字以 list 开头的那段按「、」拆开逐个换。表里没有的照中文。
"""

EN = {
    # 快照、整本消息里图里看不到的红字
    "SCAN_DOT_UNSENT": (" (when this small blue dot popped open, I wrote on it in red and have not sent that yet: "
                        "the image shows only the dot, not the red writing; when I tap AI on the tablet, it will fold into "
                        "a numbered badge and be sent to you together with the red writing)"),
    "SNAP_CARDS": "{n} card(s)",
    "SNAP_DOTS": "{n} small blue dot(s)",
    "SNAP_JOIN": " and ",
    "SNAP_SHOWN_CARDS": "numbered badges",
    "SNAP_SHOWN_DOTS": "small blue dots",
    "SNAP_SHOWN_JOIN": " and ",
    "SNAPSHOT_UNSENT": ("On this page, {what} have red writing I have not sent yet: the snapshot image shows only the {shown}, "
                        "not this red writing; when I tap AI on the tablet, they will be sent to you together with the red writing."),
    # 「页面：」那句
    "LABEL_ORIG": ", page {n} of the original file",
    "LABEL_HIDDEN": ", a hidden slide in the PPT",
    "LABEL_CITE": "; Zotero item: {who} \"{title}\", item {item}",
    "LABEL_DOC": "\"{title}\" page {no} (a document page{orig}{hid}{cite}; I write and draw on it)",
    "LABEL_AFTER": "inserted after page {n} of the original file",
    "LABEL_FRONT": "inserted at the front",
    "LABEL_INSERTED": "\"{title}\" page {no} (blank paper {where})",
    "LABEL_OTHER_IN": "another session (the one in the \"{label}\" folder)",
    "LABEL_OTHER": "another session",
    "LABEL_PUSHED_BY": "\"{title}\", which {who} pushed to the tablet (I write and draw on it)",
    "LABEL_PUSHED_YOU": "\"{title}\", which you pushed to the tablet (I write and draw on it)",
    "LABEL_BOARD_BLANK": "\"{title}\" page {no} (inserted blank paper)",
    "LABEL_BLANK": "{title} page {no} (blank scratch paper)",
    # 别的对话怎么称呼
    "WHO_TAG": " {ai}",
    "WHO_NO_LABEL": "another{tag} session",
    "WHO_LABEL": "{another}{tag} session in \"{label}\"",
    "WHO_ANOTHER": "another",
    "WHO_THE": "the",
    "CARD_MORE": "the follow-up written under numbered badge {n}",
    # 写回的一条不收时为什么
    "PROBLEM_NOT_ITEM": "not an item (write it as {type, …})",
    "PROBLEM_TYPE": "type \"{t}\" is not recognized",
    "PROBLEM_TEXT": "text is missing",
    "PROBLEM_LINK": "from or to is missing (the two ends of the link)",
    "PROBLEM_GROUP": "anchors is missing (the groups to put into one category)",
    "PROBLEM_RESULT": "anchor (the s number) or ok (true / false) is missing",
    "PROBLEM_FORMULA": "tex (LaTeX) is missing",
    "PROBLEM_SKETCH": "nothing in nodes (or shapes, the old way) can be drawn",
    "PROBLEM_FIGURE": "path (the image file path) is missing",
    "PROBLEM_OTHER": "a required field is missing",
    "WHERE_ANCHOR": "{a}",
    "WHERE_BOX": "the area that box points to",
    "WHERE_LAST": "the last unanswered red-pen question of this round",
    "LIST_SEP": ", ",
    "CONFIRM_ASK": "What is written here?",
    # 确认卡片的框出了纸（bridge_confirm 的 note、一处都发不了时的 400）
    "CONFIRM_BOX_OUT": "item {k}'s box is entirely outside the paper",
    "CONFIRM_BOX_BAD": "item {k}'s box is not 4 finite numbers",
    "CONFIRM_BOX_FLAT": "item {k}'s box has zero width or height",
    "CONFIRM_WHY_SEP": "; ",
    "CONFIRM_FRAME_IMAGE": ("box is counted in pixels of the image in the message of submission {sub} ({name}): "
                            "{w} wide and {h} high, with 0,0 at the top left"),
    "CONFIRM_FRAME_PICTURE": "box is counted in pixels of the image in the message of submission {sub}, with 0,0 at the top left",
    "CONFIRM_FRAME_PAGE": ("box is in page coordinates (without submission, that is the page open on the tablet): "
                           "this paper runs from x {x0} to {x1} and from y {y0} to {y1}"),
    "CONFIRM_NONE": "{why}. {frame}; to give box again, keep it within this range.",
    "CONFIRM_SKIPPED": ("These items were not put on the card: {why}. {frame}. If you still want to ask about them, use a group "
                        "number as anchor instead, or give box again within this range, and ask again."),
    "CONFIRM_RENUMBER": "The numbers in the answer follow the items left on the card: {pairs}.",
    "CONFIRM_PAIR": "answer {n} is your item {k}",
    "CONFIRM_PAIR_SEP": ", ",
    "CONFIRM_CLIPPED": "Part of item {k}'s box is outside the paper; the card shows only the part on the paper.",
    "CONFIRM_BOX_UNUSED": "Item {k} gave both anchor and box: anchor ({a}) was used, box was not.",
    "CONFIRM_NOTE_SEP": " ",
    # 确认卡片挂着时文档换了版、新版里没有那一页（2026-12-20 C19）
    "CONFIRM_GONE": ("The document with the handwriting you asked about ({where}) was later updated to a new version, and that page "
                     "is not in the new version: the confirmation card was withdrawn, the user did not answer, and annotations can "
                     "no longer be written on that page. Go by your own reading for these items and say in your reply that they "
                     "are guesses."),
    "CONFIRM_GONE_LATE": ("[ThinkPaper: confirmed] Earlier you asked me on ThinkPaper about handwriting you were unsure of ({where}): "
                          "the document was later updated to a new version that no longer has that page, so the confirmation card "
                          "was withdrawn and I did not answer; annotations can no longer be written on that page."),
    # 导入时原地更新：这次改了什么
    "HEAD_CHANGED": "pages {pages} have changes",
    "HEAD_ADDED": "pages {pages} were added",
    "HEAD_REMOVED": "old pages {pages} were removed",
    "HEAD_REMOVED_INK": " (the handwriting on them was saved separately)",
    "HEAD_JOIN": "; ",
    "HEAD_SAME": "the content did not change",
    "HEAD_RENAMED": "changed from \"{old}\" to \"{new}\": {what}",
}

# 自带的本子名（static/i18n.js 的 BUILT_IN 和「推送」两条）
NAMES = {"草稿本": "Scratchpad", "Claude 推送": "Pushed by Claude", "推送": "Pushed"}
PUSH_PREFIX_ZH = "推送 · "
PUSH_PREFIX = "Pushed · "

# 报错里截出来的那几段：调用 ensure_writable / ensure_shareable 时传的说法、能导入哪几种、列表为空时
PHRASES = {
    "这一页所在的那本": "The notebook this page is in",
    "这个文件夹的推送本子": "This folder's push notebook",
    "replace 指的那本": "The notebook that replace points to",
    "这个文件导入成的那本": "The notebook this file was imported as",
    "原文件导入成的那本": "The notebook the original file was imported as",
    "平板上开着的这一本": "The notebook open on the tablet",
    "往上写批注": "write notes on it",
    "往里推页面，这次什么都没推": "push pages into it; nothing was pushed this time",
    "往里导入、不换掉它，这次什么都没导入": "import into it or replace it; nothing was imported this time",
    "写": "write on it",
    "推": "push pages into it",
    "导入": "import into it",
    "不要另建一本绕过去。": " Do not create another notebook to get around it.",
    "PDF、PPT、Word、EPUB、图片、Markdown 和纯文本": "PDF, PPT, Word, EPUB, images, Markdown and plain text",
    "本机没有 Office 或 LibreOffice": "this computer has no Office or LibreOffice",
    "LibreOffice 没有转出 PDF": "LibreOffice did not produce a PDF",
    "Office 没有转出 PDF": "Office did not produce a PDF",
    "没能启动 PowerShell 去调 Office": "PowerShell could not be started to drive Office",
    "Office 两分钟内没有完成转换（可能弹出了对话框）": "Office did not finish converting within two minutes (a dialog may have popped up)",
    "（没有）": "(none)",
    "（无）": "(none)",
}

# 经 /bridge/* 回给 AI 的报错：（中文句式，整句对上；英文）。按先后对，先对上的算。
ERRORS = [
    # 进门就拦下的（Handler.route）
    (r"只能从这台电脑上的草稿纸页面或插件访问", "Only ThinkPaper pages and plugins on this computer can access this"),
    (r"只能从本机访问", "Only this computer can access this"),
    # 统一出错口（Handler.fail）：没料到的错只给编号，原文和 traceback 在服务的日志里（2026-12-15）
    (r"草稿纸服务处理这次请求时出了没料到的错，原因记在服务的日志里（编号 (?P<ref>[0-9a-f]+)）。",
     "The ThinkPaper service hit an unexpected error while handling this request; the cause is in the service log (ref {ref})."),
    (r"请求太大（(?P<n>\d+) MB）", "Request too large ({n} MB)"),
    (r"请求的内容不是合法的 JSON", "The request body is not valid JSON"),
    (r"缺少 sid", "sid is missing"),
    # 参数先验再用（wait_arg、add_board_page、bridge_scan）
    (r"wait 要是一个数（等多少秒）", "wait must be a number (how many seconds to wait)"),
    (r"page 要是一个整数（PDF、Word、PPT 的第几页，或者文本文件的第几段 70 行，从 1 数）",
     "page must be a whole number (the page of a PDF, Word or PPT file, or which 70-line part of a text file, counting from 1)"),
    (r"pages 要是页码（从 1 起的整数）或页码的列表", "pages must be a page number (a whole number from 1) or a list of page numbers"),
    (r"region 要是两个数 \[y0, y1\]（页面坐标）", "region must be two numbers [y0, y1] (page coordinates)"),
    # 只在本地的本子（App.ensure_writable、App.ensure_shareable）
    (r"(?P<which>.+?)只在本地：用户设了不发给 Claude，Claude 也不(?P<doing>.+?)。要(?P<again>.+?)的话，"
     r"请用户在平板侧边栏里点「这本发往」选一个对话（就取消了只在本地）。(?P<tail>.*)",
     "{which} is Local only: the user set it not to be sent to Claude, so Claude also does not {doing}. "
     "To {again}, ask the user to tap Send to in the tablet sidebar and choose a session (that turns off Local only).{tail}"),
    (r"(?P<who>.+?)当前只在本地；要发给 AI，请在侧边栏点「这本发往」选择对话",
     "{who} is Local only right now; to send it to AI, tap Send to in the sidebar and choose a session"),
    # 找本子、找页（App.resolve_nb、App.locate、load_submission）
    (r"没有叫「(?P<want>.*)」的本子；现有：(?P<list>.*)", "There is no notebook called \"{want}\"; the existing ones: {list}"),
    (r"没有这本书：(?P<name>.*)", "No such book: {name}"),
    (r"没有这个本子：(?P<nb>.*)", "No such notebook: {nb}"),
    (r"这本刚在别处更新过，请再试一次", "This notebook was just updated elsewhere; try again"),
    (r"没有这次投递：(?P<id>.*)", "No such submission: {id}"),
    (r"平板没有打开草稿纸，也还没收到过这个对话的投递，没法确定是哪一页。",
     "ThinkPaper is not open on the tablet, and this session has not received any submission yet, so the page cannot be determined."),
    (r"整本检测 (?P<id>\S+) 里没有第 (?P<no>\S+) 页；有：(?P<list>.*)（用 page 指定页码）",
     "Whole-notebook check {id} has no page {no}; it has: {list} (give the page number with page)"),
    # 文档换了版、记录里的那一页在新版里没了（App.record_key、api_snapshot、scan；2026-12-20 C19）
    (r"那一页所在的文档后来更新成了新版，新版里没有那一页了：这次什么都没写上（不会写到别的页上）。",
     "The document with that page was later updated to a new version, and that page is not in the new version: nothing was "
     "written this time (nothing was written to another page either)."),
    (r"平板上开着的那一页是这本更新成新版以前的（新版里没有它了，或者交回的那几秒里正好在更新）：这次没取到。等平板换成新版后再取一次快照",
     "The page open on the tablet is from before this notebook was updated to a new version (it is not in the new version, or "
     "the update happened while it was being sent back): no snapshot this time. Take the snapshot again after the tablet has "
     "switched to the new version"),
    (r"检测的那几秒里这本正好更新成了新版：这次没检测完，什么都没交。再调一次 ink_scan 就行",
     "This notebook was updated to a new version during the check: the check did not finish and nothing was sent. Just call "
     "ink_scan again"),
    (r"那一页已删除，可在侧边栏的「显示已删的页」里还原",
     "That page was deleted; it can be restored from Show deleted pages in the sidebar"),
    (r"这一页已删除，可在侧边栏的「显示已删的页」里还原",
     "This page was deleted; it can be restored from Show deleted pages in the sidebar"),
    # 推页、导入（App.add_board_page、import_document、update_document、to_pdf）
    (r"找不到文件：(?P<path>.*)。path 要写这台电脑上那个文件的完整路径；确认文件还在、路径写对了再试。",
     "File not found: {path}. path must be the full path of the file on this computer; check that the file still exists "
     "and the path is right, then try again."),
    (r"找不到文件：(?P<path>.*)", "File not found: {path}"),
    (r"本机令牌文件不能当作文档", "The local token file cannot be used as a document"),
    (r"没有安装 PyMuPDF，不能推送页面", "PyMuPDF is not installed, so pages cannot be pushed"),
    (r"没有安装 PyMuPDF，不能整本检测", "PyMuPDF is not installed, so the whole notebook cannot be checked"),
    (r"没有安装 PyMuPDF，不能放图", "PyMuPDF is not installed, so the figure cannot be placed"),
    (r"没有安装 PyMuPDF，不能导入文档", "PyMuPDF is not installed, so documents cannot be imported"),
    (r"没有安装 PyMuPDF", "PyMuPDF is not installed"),
    (r"不支持的文件类型：(?P<ext>.*)（仅支持 (?P<kinds>.*)）", "Unsupported file type: {ext} (only {kinds} are supported)"),
    (r"仅支持 (?P<kinds>.*)", "Only {kinds} are supported"),
    (r"无法转为 PDF：(?P<list>.+?)。详细原因记在草稿纸服务的日志里；可以先在 Office 里把它另存为 PDF，改用那份 PDF。",
     "Could not convert to PDF: {list}. The details are in the ThinkPaper service log; you can first save it as a PDF in "
     "Office and use that PDF instead."),
    (r"无法转为 PDF：(?P<list>.*)", "Could not convert to PDF: {list}"),
    (r"推送本子的登记一时读不出来，这次没动它；稍后再试",
     "The push notebook records could not be read just now, so nothing was changed; try again later"),
    (r"只有导入的文档能更新", "Only imported documents can be updated"),
    (r"找不到这本的原文件（只有从电脑上的文件导入的才能更新）",
     "The original file of this notebook cannot be found (only notebooks imported from a file on the computer can be updated)"),
    (r"起不出不重名的名字", "Could not find a name that is not taken"),
    # 整本检测（App.scan）
    (r"页码超出范围（这本共 (?P<n>\d+) 页）", "Page number out of range (this notebook has {n} pages)"),
    (r"region 只能配合单独一页使用", "region can only be used with a single page"),
    # 写回（bridge_reply、attach_cards、App.store_figure）
    (r"items 里没有能写的批注：(?P<notes>.*)", "Nothing in items could be written: {notes}"),
    (r"items 里没有能写的批注（items 是空的）", "Nothing in items could be written (items is empty)"),
    (r"result 的 anchor 要填消息里「修改建议的决定」列出的 s 编号",
     "The anchor of a result must be one of the s numbers listed under \"Decisions on suggestions\" in the message"),
    (r"这一页上没有这条回答了（可能已擦掉），无法重写",
     "This answer is no longer on this page (it may have been erased), so it cannot be rewritten"),
    (r"圈号 (?P<n>\S+) 原来那条回答已经不在这一页上了（用户擦掉或换过），这次重写不用写回了",
     "The original answer with numbered badge {n} is no longer on this page (the user erased or replaced it); "
     "no need to write back this rewrite"),
    (r"write 的 card 要填长回答卡片的圈号（消息里「圈号 n 的卡片」的 n，正整数）",
     "card in a write must be the numbered badge of the long-answer card (the n in \"card at numbered badge n\" in the "
     "message, a positive integer)"),
    (r"这一页上没有圈号 (?P<n>\S+) 的长回答，接不上；card 填消息里「圈号 n 的卡片」的 n（整本消息另带 page）",
     "There is no long answer with numbered badge {n} on this page, so this cannot be attached to it; card is the n "
     "in \"card at numbered badge n\" in the message (whole-notebook messages also need page)"),
    (r"圈号 (?P<n>\S+) 的长回答已经被用户擦掉了，不能接在它下面；要回应的话去掉 card，写成一条新的 write",
     "The user has erased the long answer with numbered badge {n}, so nothing can be added under it; to respond, "
     "remove card and write a new write"),
    (r"figure 的 path 找不到文件：(?P<path>.*)", "File not found for the figure path: {path}"),
    (r"figure 只收 PNG、JPG、SVG", "figure only takes PNG, JPG and SVG"),
    (r"图太大（超过 20 MB）", "The image is too large (over 20 MB)"),
    (r"打不开这张图：(?P<path>.*)（文件可能坏了，或者不是扩展名说的那种格式，原因记在草稿纸服务的日志里）。"
     r"换一张能打开的图，或者去掉这条 figure，再写一次。",
     "Cannot open this image: {path} (the file may be damaged, or not in the format its extension says; the cause is in "
     "the ThinkPaper service log). Use an image that opens, or remove this figure, and write again."),
    # 快照（bridge_snapshot）
    (r"平板上没有打开草稿纸页面。请用户在平板上打开草稿纸再试；不用平板也想看纸上写了什么，可以改用 ink_scan 整本检测。",
     "ThinkPaper is not open on the tablet. Ask the user to open ThinkPaper on the tablet and try again; to see what is "
     "on the paper without the tablet, use ink_scan (whole-notebook check) instead."),
    (r"平板没有及时回应（页面可能在后台或已锁屏）。可以请用户把草稿纸页面切到前台、解锁后再试；"
     r"也可以改用 ink_scan 整本检测（不用平板开着）。",
     "The tablet did not respond in time (the page may be in the background or the screen may be locked). You can ask "
     "the user to bring the ThinkPaper page to the front and unlock the screen, then try again; or use ink_scan "
     "(whole-notebook check) instead, which does not need the tablet."),
    (r"平板交回了这一页，但服务处理它时出了没料到的错，原因记在服务的日志里（编号 (?P<ref>[0-9a-f]+)）。",
     "The tablet sent this page back, but the ThinkPaper service hit an unexpected error while handling it; the cause is "
     "in the service log (ref {ref})."),
    (r"这个快照请求已经过期", "This snapshot request has expired"),
    # 卡片（bridge_confirm、bridge_ask、App.post_card、App.wait_card）
    (r"questions 不能为空", "questions must not be empty"),
    (r"没有这张确认卡片（编号不对，或者已经过期、被清掉了）。不用再等它的回答；还要问的话重新发一张。",
     "No such confirmation card (the id is wrong, or it has expired or been cleared). No need to wait for its answer; "
     "to ask again, send a new one."),
    (r"question 和 result 要给一个、只给一个：问问题和给结果分两张卡片",
     "Give exactly one of question and result: a question and a result go on two separate cards"),
    (r"options 是几个短选项的列表", "options is a list of a few short options"),
    (r"kind 只能是 question 或 result", "kind can only be question or result"),
    (r"问题卡片要有 question（问用户的一句话）", "A question card needs question (one sentence that asks the user)"),
    (r"options 最多 4 个", "options can have at most 4 items"),
    (r"没有选项、又不让手写：用户没法回答", "No options and no handwriting allowed: the user cannot answer"),
    (r"结果卡片要有 result（纸上放不下的那段结果）", "A result card needs result (the result that does not fit on the page)"),
    (r"没有这张问话卡片（编号不对，或者已经过期）。不用再等它的回答；还要问的话重新发一张。",
     "No such question card (the id is wrong, or it has expired). No need to wait for its answer; to ask again, send a new one."),
    # 改文件（App.edit_target、App.save_copy、App.begin_edit、App.edit_wait）
    (r"缺少 path（要改的那个文件的完整路径）", "path is missing (the full path of the file to change)"),
    (r"path 要写完整路径：(?P<raw>.*)", "path must be a full path: {raw}"),
    (r"找不到要改的文件：(?P<p>.*)", "The file to change was not found: {p}"),
    (r"(?P<p>.+) 是草稿纸自己的数据，不能改；要改的是导入它的那个原文件",
     "{p} is ThinkPaper's own data and cannot be changed; change the original file it was imported from"),
    (r"(?P<p>.+) 不是文件", "{p} is not a file"),
    (r"另存的新文件建不起来（(?P<new>.*)），原因记在草稿纸服务的日志里。原文件没动；先别改这个文件，告诉用户。",
     "The new file for save-as could not be created ({new}); the cause is in the ThinkPaper service log. The original file "
     "was not touched; do not change this file for now, and tell the user."),
    (r"另存没做成（复制原文件时出错，原因记在草稿纸服务的日志里）：原文件没动。先别改这个文件，告诉用户。",
     "Save-as did not work (copying the original file failed; the cause is in the ThinkPaper service log): the original "
     "file was not touched. Do not change this file for now; tell the user."),
    (r"给 (?P<name>.+) 另存时找不到空着的新名字", "No free new name was found to save a copy of {name}"),
    (r"mode 只能是 overwrite（覆盖原文件）或 saveas（另存一份）",
     "mode can only be overwrite (overwrite the original file) or saveas (save a copy)"),
    (r"覆盖前无法备份原文件（原因记在草稿纸服务的日志里）：原文件不要动，先告诉用户。",
     "Could not back up the original file before overwriting (the cause is in the ThinkPaper service log): do not touch "
     "the original file; tell the user first."),
    (r"另存的新文件 (?P<t>.+) 已经建好（和原文件一模一样），但备份记录没写成（原因记在草稿纸服务的日志里），"
     r"平板上撤不回这次另存：这次先别改任何文件，告诉用户。",
     "The new save-as file {t} has been created (identical to the original file), but the backup record was not written "
     "(the cause is in the ThinkPaper service log), so this save-as cannot be undone on the tablet: do not change any "
     "file this time; tell the user."),
    (r"没有这张问覆盖还是另存的卡片（编号不对，或者已经过期）。这个文件先别动；要改的话重新调一次 ink_edit。",
     "No such overwrite-or-save-as card (the id is wrong, or it has expired). Leave this file alone for now; to change it, "
     "call ink_edit again."),
]

# 撤回时的说明（App.undo_book、keep.Keeper 给的 warning，用「；」连着几句）：拼进给 AI 的撤回消息（prompt.build_undo_message）时
# 由 server.undo_warning 按「；」拆开、逐句照这张表换（写法和 ERRORS 一样）；对不上的那一句照中文。平板上显示的照旧由 i18n.js 换。
UNDO_WARNINGS = [
    (r"这个文件的备份清单格式不对，按文件夹里留着的副本重建了（原来写的说明和另存的记录找不回来）",
     "The backup list of this file was malformed, so it was rebuilt from the copies left in the folder (the notes written "
     "earlier and the save-as records could not be recovered)"),
    (r"这个文件的备份清单不见了，按文件夹里留着的副本重建了（原来写的说明和另存的记录找不回来）",
     "The backup list of this file was missing, so it was rebuilt from the copies left in the folder (the notes written "
     "earlier and the save-as records could not be recovered)"),
    (r"这个文件的备份清单读不出来（(?P<e>[^（）]*)），按文件夹里留着的副本重建了（原来写的说明和另存的记录找不回来）",
     "The backup list of this file could not be read ({e}), so it was rebuilt from the copies left in the folder (the notes "
     "written earlier and the save-as records could not be recovered)"),
    (r"备份清单里有 (?P<n>\d+) 条记录不对，去掉了", "{n} record(s) in the backup list were invalid and were removed"),
    (r"坏的清单改名为 (?P<name>.+) 留着", "The broken list was kept under the name {name}"),
    (r"有 (?P<n>\d+) 版的副本不见了（可能被手动删了），这几条记录去掉了",
     "The copies of {n} version(s) are missing (they may have been deleted by hand); those records were removed"),
    (r"另留的有 (?P<n>\d+) 份不见了（可能被手动删了），这几条记录去掉了",
     "{n} of the copies kept aside are missing (they may have been deleted by hand); those records were removed"),
    (r"文件已写回，但备份清单没更新（(?P<e>.*)）：下次撤回会再写一遍同一版",
     "The file was written back, but the backup list was not updated ({e}): the next undo will write the same version again"),
    (r"电脑上的文件已经撤回了，但平板上的这本无法更新（(?P<e>.*)）：点右上角的「更新这本」再试",
     "The file on the computer was undone, but the notebook on the tablet could not be updated ({e}): tap \"Update notebook\" "
     "at the top right to try again"),
    (r"平板上这本没换回原文件（(?P<e>.*)）", "The notebook on the tablet was not switched back to the original file ({e})"),
    (r"原文件 (?P<p>.+) 不在了，平板上这本没换回去",
     "The original file {p} is no longer there, so the notebook on the tablet was not switched back"),
]
