// 语言切换（中文 / English）。
// 页面上的中文是原文，代码别处不用改：选了英文时，这里在文字显示出来之前按对照表把它换掉
//（页面一开始的文字、之后脚本写进去的文字、提示条、确认对话框都经过这里）。表里没有的照原样显示。
// 选语言：抽屉最下面的「中文 / English」；或地址带 ?lang=en、?lang=zh（会记住）；没选过就跟浏览器的语言。
// 你写的字、本子名、Claude 的回答不翻译。
(function () {
  'use strict';
  const KEY = 'ink.lang';
  const asked = new URLSearchParams(location.search).get('lang');
  let lang = asked === 'en' || asked === 'zh' ? asked : null; // 地址里写了就以它为准
  try {
    if (lang) localStorage.setItem(KEY, lang);
    else lang = localStorage.getItem(KEY);
  } catch (e) { /* 存不了、读不了就只看地址和浏览器 */ }
  if (lang !== 'en' && lang !== 'zh') lang = /^zh\b/i.test(navigator.language || 'zh') ? 'zh' : 'en';

  // 整句对照：键是页面上出现的中文（去掉首尾空白）
  const EXACT = {
    '更正读法': 'Correct reading', '保存更正': 'Save correction', '已更正': 'Corrected', '不改': 'Keep as is',
    '读对了': 'Read correctly', '已确认': 'Confirmed',
    '这里写的是？': 'What is written here?', // 确认卡片上 AI 没写问题时的缺省问话（app.js 的 fillConfirm 单独换）
    '连不上电脑，暂时改不了读法': 'Can’t reach the computer, so readings can’t be corrected right now.',
    '发往': 'Send to', '发往：': 'Send to: ', '选对话': 'Choose…', '这一次': 'Once', '只这一次': 'Just once', '取消这一次': 'Cancel just once',
    '临时选的对话已断开，已取消本次指定': 'That one-time conversation disconnected, so the override was cleared.',
    '放到推送本子': 'Save to Pushed',
    '去看全文': 'Read full answer',
    '全文已放到推送本子': 'Full answer saved to Pushed',
    '回答全文': 'Full answer',
    '找不到全文页，全文已在原卡片显示': 'Full page not found. The original card now shows the entire answer.',
    '找不到原来那一页': 'Original page not found',
    '原页还没存好，请稍后再试': 'The original page is still saving. Try again shortly.',
    'AI 还没有推送过页面': 'AI hasn’t pushed a page yet',
    '无法放到推送本子，请稍后再试': 'Couldn’t save to Pushed. Try again in a moment.',
    '暂时打不开，请稍后再试': 'Couldn’t open the page. Try again in a moment.',
    '原页在别的设备上改过了，请重新打开后再试': 'The original page changed on another device. Reopen it and try again.',
    '缺少原页或回答': 'Missing original page or answer',
    '原页上找不到这条回答': 'Answer not found on the original page',
    '这本只在本地，不能把回答放到推送本子': 'This notebook is local only. Its answers stay here.',
    '这个推送本子只在本地，不能放入回答': 'This Pushed notebook is local only, so the answer stays here.',
    '找不到写这条回答的对话': 'Couldn’t find the conversation that wrote this answer',
    '找不到写这条回答的对话所在的文件夹': 'Couldn’t find the folder for that conversation',
    // 右下角一条、左上角、出问题时的一句话（「AI」按钮平时的字没有中文，两种界面都是 AI）
    '退出全屏：显示顶栏和左侧工具栏': 'Exit full screen: show the top bar and the left toolbar',
    '按住拖动工具条': 'Hold and drag to move the toolbar',
    '连续': 'Continuous',
    '单页': 'Single page',
    '适配宽度': 'Fit width',
    '整页': 'Fit page',
    // 黑笔、红笔、橡皮的长按说明：左侧工具栏和右下角那一条上一字不差（index.html）
    '黑笔：你自己的推导和草稿': 'Black pen: your notes and scratch work',
    '红笔：写给 AI 的问题或要求': 'Red pen: questions or requests for AI',
    '橡皮：也能擦 AI 的蓝字': "Eraser: also erases blue AI ink",
    '套索：圈住你的几笔，按住框里拖到别处': 'Lasso: circle strokes to select, then drag to move',
    '撤销': 'Undo',
    '恢复': 'Redo', // 撤销旁边那个（2026-11-16 夜以前叫「重做」）；「显示已删的页」里把页放回来的按钮叫「还原」（Restore）
    '本子和页面': 'Notebooks and pages',
    '这一页还没写字': 'Nothing written on this page yet',
    '没有选中笔迹': 'No strokes selected',
    '连不上电脑': 'Can’t reach the computer',
    '连不上电脑：新写的字先留在这台平板上，连上后自动补存': 'Can’t reach the computer. New ink stays on this tablet until it reconnects.',
    '新写的字还没存上，正在重试；已先留在这台平板上': 'Still trying to save. A copy of your ink is on this tablet.',
    '丢掉': 'Discard', '留着': 'Keep',
    '连不上电脑：新写的字还没存上，先别刷新这一页': "Can’t reach the computer — new ink isn’t saved yet. Don’t refresh.",
    '新写的字还没存上，正在重试；先别刷新这一页': 'New ink isn’t saved yet — retrying. Don’t refresh this page.',
    '没有可以撤销的': 'Nothing to undo',
    '没有可以恢复的': 'Nothing to redo',
    '＋ 加长': '+ Longer',
    '＋ 向上加长': '+ Up',
    '这个方向不能再扩了': 'Can’t expand further in this direction',
    // 用笔回应蓝字
    '采纳': 'Adopted',
    '不采纳': 'Declined',
    '已采纳': 'Adopted',
    '取消采纳': 'No longer adopted',
    '已采纳（可撤销）': 'Adopted (tap Undo to revert)',
    '已取消': 'Cleared',
    '已采纳，下次点「AI」时一并发出': 'Adopted — will send next time you tap AI',
    '不采纳，下次点「AI」时一并发出': 'Declined — will send next time you tap AI',
    '蓝字用笔回应：旁边画个星号采纳；不要的用橡皮擦': 'Respond with the pen: star to keep, erase to dismiss',
    // 空白本子里被字压到的短批注收成小蓝点（阶段 D1）
    '被字压到的批注收成了小蓝点，点一下能看': 'Note collapsed into a blue dot. Tap to view.',
    // 长回答的卡片（点圈号浮出）；卡片顶上换到这一页上一条、下一条回答的两个按钮
    '之前的版本': 'Earlier versions',
    '‹ 上一条': '‹ Previous',
    '下一条 ›': 'Next ›',
    '已修改': 'Applied',
    '无法修改': 'Couldn’t modify',
    '这一页上没有这条回答了（可能已擦掉），无法重写': 'This answer is no longer on the page, so it can’t be rewritten.',
    '正在应用…': 'Applying…',
    // 长回答摊在纸上、卡片底下一排（2026-11-17）：摊在纸上 / 收起（「收起」在别处已经是 Collapse）、再短点、展开讲
    '摊在纸上': 'Place on page',
    'want 要是 brief、clear 或 full': 'Choose brief, clear, or full',
    '纸上保留你批过的原文': 'Your annotated version stays on the paper',
    '再短点': 'Shorter',
    '展开讲': 'Detailed', // 也是「AI」旁边那个开关的第三档
    '被字压到的回答收成了圈号，点圈号能看': 'Answer collapsed into a numbered badge. Tap to view.',
    '挡住字的回答已收成圈号，点圈号查看': 'Overlapping answer collapsed into a numbered badge. Tap to view.',
    '旁边空位不够摊开，先用套索把字移开再试': 'Not enough room to expand here — move some ink aside with the lasso and try again.',
    // 短批注浮出的小卡片底下的钮（2026-11-18）：自己收成小蓝点、放回纸上
    '收成蓝点': 'Collapse to dot',
    '放回纸上': 'Show on page',
    '旁边空位不够放回纸上，先用套索把字移开再试': 'Not enough room to put it back on the page — move some ink aside with the lasso and try again.',
    '已改短：': 'Shortened: ', // 卡片下面接着的一段是点了钮请 AI 重写的（不是回应红字）
    '已展开：': 'Expanded: ',
    // 「AI」旁边那个开关：回答要多长（2026-11-17）
    '简短': 'Brief',
    '讲清楚': 'Standard',
    '只给记号和一两句短批注，不展开': 'Just marks and a short note or two',
    '短批注加必要的几步推导或一段话（默认）': 'Short notes plus the key steps (default)',
    '完整的长回答': 'Full explanation',
    '回答长短': 'Answer length',
    // 这一轮到哪一步：「AI」按钮上的字（AI → 已发送 → Claude 在看 → 处理中；排队中；这本只在本地）。进度只写在按钮上
    '已发送': 'Sent',
    '排队中': 'Queued',
    '未送达': 'Not delivered',
    '那个对话': 'That conversation',
    '上一页还在排队。换个对话，或再点「AI」重发': 'The previous page is still waiting. Choose another conversation or tap AI again to resend.',
    '上次发的还没处理，已替换为本次内容': 'Replaced the earlier waiting send of this page.',
    '只在本地': 'Local only', // 也写在抽屉里只在本地的本子名字后面
    '只发选中的': 'Send selected', // 写在「AI」按钮上，表示只发送选中的笔迹
    'Claude 在看': 'Reading', // 写在「AI」按钮上：英文写全了按钮要宽出一截
    '处理中': 'Working…',
    'AI 看了一眼这一页': 'AI looked at this page',
    '去看看': 'View',
    '打开': 'Open',
    // 抽屉
    '本子': 'Notebooks',
    '这个对话推送的页发往哪里': 'Send pages from this conversation to',
    '草稿本': 'Scratchpad',
    'Claude 推送': 'Pushed by Claude', // 以前那本公用的（2026-11-17 起新的推送按项目文件夹各一本，叫「推送 · 文件夹名」）
    '推送': 'Pushed', // 推页面的对话没有文件夹时，那本推送本子的名字
    '＋ 新建本子…': '+ New notebook…',
    '＋ 新建文件夹…': '+ New folder…',
    '导入文档…': 'Import document…',
    '这本发往哪个对话': 'Send this notebook to',
    '这本发往：': 'Send to:',
    '页面': 'Pages',
    // 缩略图上页码后面的小字：书里插进去的空白页、PPT 的隐藏页
    '空白': 'Blank',
    '隐藏页': 'Hidden slide',
    '向左旋转 90°': 'Rotate 90° left',
    '向右旋转 90°': 'Rotate 90° right',
    '在这一页后面加一张竖版空白页': 'Add a blank portrait page after this one',
    '在这一页后面加一张横版空白页': 'Add a blank landscape page after this one',
    '删除这一页': 'Delete this page',
    '显示已删的页': 'Show deleted pages',
    '这本没有已删除的页。': 'This notebook has no deleted pages.',
    '（写过字）': '(has ink)',
    '还原': 'Restore', // 「显示已删的页」里把页放回来（2026-11-16 夜以前叫「恢复」）
    '无法删除最后一页': 'Can’t delete the last page',
    // 拖缩略图换页序（2026-11-16）：还有字没存上时不挪；服务说页序在别处改过了；点「撤销」时已经换了本子
    '新写的字还没存好，存完再移动页面': 'Some ink isn’t saved yet. Wait a moment before moving pages.',
    '页面顺序已在别处改动，重新打开后再移动': 'Page order changed on another device. Reopen this notebook and try again.',
    '已经换了本子': 'You have switched to another notebook',
    // 存页按页的键（2026-11-17）：别的设备上插了页、删了页、挪了页，这台存页时才知道；服务说那一页删除了、页的键不对
    '页面顺序已在其他设备更新，当前仍留在这一页': 'Page order updated from another device. You’re still on the same page.',
    '这一页已删除，可在侧边栏的「显示已删的页」里还原': 'This page was deleted. Restore it under “Show deleted pages” in the sidebar.',
    '页面信息已过期，请刷新重试': 'Page info is out of date. Refresh and try again.',
    // 书在写的时候原地更新成了新版、这台存页时才知道（2026-11-17）
    '这本在别处更新成了新版：已重新打开': 'This document was updated to a new version elsewhere, so it has been reopened',
    // 文档换版以后交稿、跟着原来那一页（2026-12-20 C19）；后两句是服务回的（server.py 的 SEND_PAGE_GONE、SEND_BOOK_CHANGED）
    '这本已更新，这次没发出去': 'This document was updated, so this wasn’t sent',
    '这本刚更新，这次没发出去。已切到新版这一页，请再发一次': 'This document was just updated, so this wasn’t sent. Switched to this page in the new version—please send again.',
    '这本刚更新，页面顺序已不同': 'This document was just updated, and its page order has changed',
    '这本已更新': 'This document was updated',
    '这本已更新，这页已不在新版里': 'This document was updated, and this page isn’t in the new version',
    '这本已更新，你手上的这页已不在新版里，这次没发出去。请重新打开这本查看新版': 'This document was updated, and the page you have open isn’t in the new version, so this wasn’t sent. Reopen the document to see the new version.',
    '发送时这本刚更新，这次没发出去。请重新打开这页再发': 'This document was updated while sending, so this wasn’t sent. Reopen this page and send again.',
    '页面版本已过期，请刷新重试': 'Page version is out of date. Refresh and try again.',
    '改名': 'Rename',
    '名字': 'Name',
    '删除文件夹': 'Delete folder',
    '删除这本': 'Delete notebook',
    '写进原文件': 'Write to original file',
    '本子改名': 'Rename notebook',
    // 一本右边的「⋯」点开的小菜单（2026-11-16 起代替原来那排图标）
    '更多操作': 'More actions',
    '移入文件夹…': 'Move to folder…',
    '改名…': 'Rename…',
    '存回 PDF': 'Save to PDF',
    '删除这本…': 'Delete notebook…',
    '昨天': 'Yesterday',
    '刚刚': 'just now',
    // 抽屉里的文件夹
    '改这个文件夹的名字': 'Rename this folder',
    '移入哪个文件夹': 'Move to folder',
    '还没有文件夹': 'No folders yet',
    '移出文件夹': 'Remove from folder',
    '新建文件夹…': 'New folder…',
    '新建文件夹': 'New folder',
    '文件夹改名': 'Rename folder',
    '已移出文件夹': 'Removed from folder',
    '已移回文件夹外': 'Moved back out of folder', // 拖进文件夹后点「撤销」
    // 抽屉里改上下顺序（2026-11-18）：「⋯」里的上移、下移，拖动放下后的提示和「撤销」后的提示；文件夹那一行上的「＋」；服务拒绝时说的
    '上移': 'Move up',
    '下移': 'Move down',
    '已调整顺序': 'Order changed',
    '已移回原处': 'Moved back',
    '在这个文件夹里新建本子': 'New notebook in this folder',
    '草稿本无法移动': 'Can’t move Scratchpad',
    '文件夹里不能再放文件夹': 'A folder cannot go inside another folder',
    // 复制这本…、复制这一页…（2026-11-18）：「⋯」里那一项、抽屉里那个图标、带什么的卡片、复制完和撤销后的提示、不能复制时说的、服务拒绝时说的
    '复制这本…': 'Copy notebook…',
    '存到平板…': 'Save to tablet…',
    '存到平板': 'Save to tablet',
    '存哪些页': 'Pages to save',
    '整本': 'Whole notebook',
    '带什么': 'What to include',
    '存成一份 PDF。整本只含写过东西的页。': 'Save as a PDF. Whole notebooks include only pages with writing.',
    '连不上电脑：只能由平板把眼前这一页存成 PDF，只有纸和你写的字，不含 AI 的蓝字。': 'Computer offline. Save just this page from the tablet, with the paper and your handwriting. AI notes are left out.',
    '连不上电脑，现在存不了这一本': 'Computer offline. This notebook can’t be saved right now.',
    '正在生成 PDF…': 'Creating PDF…',
    'PDF 已交给平板': 'PDF sent to the tablet',
    '再存一次': 'Save again',
    '把这一页存到平板': 'Save this page to tablet',
    '这一页还没有写东西': 'Nothing written on this page yet',
    '这本还没有写过东西的页': 'No pages with writing in this notebook yet',
    '新写的字还没存好': 'New ink hasn’t been saved yet',
    '无法生成页面图片': 'Couldn’t make the page image',
    '请选择本子和要存的页': 'Choose a notebook and pages to save',
    '页码无效': 'Invalid page number',
    '复制这一页': 'Copy this page',
    '复制内容': 'What to include',
    '保留全部': 'Keep everything',
    '黑笔、红笔和 AI 写的都带上': 'Black ink, red ink, and AI’s blue ink',
    '不带 AI 的蓝字': "Without AI’s blue ink",
    '留下你写的黑笔和红笔': 'Keeps your black and red ink',
    '只留黑笔': 'Black ink only',
    '不含红笔和蓝字': 'Excludes red ink and AI’s blue ink',
    '副本排在原来那本后面，原来那本不动。': 'The copy goes right after the original, and the original stays as it is.',
    '复制出的页接在这一页后面，复制完翻过去。': 'Inserted right after this page and opened automatically.',
    '复制': 'Copy',
    '已复制这一页': 'Page copied',
    '已撤销复制': 'Copy undone',
    '导入的文档页无法单独复制（可在「⋯」里复制整本）': 'Document pages can’t be copied individually. Copy the whole notebook from its “⋯” menu.',
    '推送的页不能复制': 'Pushed pages cannot be copied',
    '仅空白页可单独复制；文档页和推送页请复制整本': 'Only blank pages can be copied individually. Copy the whole notebook for documents or pushed pages.',
    '推送的本子还不能复制': 'Pushed notebooks can’t be copied yet',
    '复制选项无效，请重新选择': "Invalid copy option. Try again.",
    '起不出不重名的名字': 'Couldn’t find a name that is not already taken',
    // 这本发往哪个对话（按项目文件夹分组；每个对话写最近打的一句话、什么时候开的、多久前活跃）；最下面一项是只在本地
    '还没发过消息': 'No messages yet',
    '无法预览对话内容': 'Message preview unavailable', // 别的 AI 的对话（经 MCP 接进来的）报不了打过什么（2026-11-17）
    '执行过 /ink': 'Ran /ink',
    '不发给 AI（只在本地）': 'Don’t send to AI (local only)',
    '只在本地（不发给 AI）': 'Local only (not sent to AI)',
    '还没有连着的对话': 'No conversation connected yet',
    // 没选过对话的本子、连着不止一个对话：第一次点「AI」先选（2026-11-17）
    '还没选（点「AI」时选）': 'Not chosen yet (you pick when you tap AI)',
    '这本还没选发往哪个对话。发往：': 'No conversation has been chosen for this notebook yet. Send it to:',
    '文件在这个文件夹里': 'The file is in this folder',
    '还没选发往的对话：在侧边栏点「这本发往」选一个再发': 'No conversation selected. Tap “Send to:” in the sidebar to choose one.',
    '还没有连上的对话：在电脑上的 Claude Code 对话里输入 /ink': 'No conversation connected yet. Type /ink in a Claude Code conversation on your computer.',
    '取消': 'Cancel',
    // 新建本子
    '新建本子': 'New notebook',
    '新本子': 'New notebook',
    '名字，比如：随笔、想法、读书笔记': 'Name, e.g. Notes, Ideas, Reading notes',
    '纸张方向': 'Paper orientation',
    '竖版纸': 'Portrait',
    '横版纸': 'Landscape',
    '新建': 'Create',
    // 访问码
    '需要访问码': 'Access code needed',
    '在电脑的浏览器里打开': 'On your computer, open',
    '，用平板扫那里的二维码；或者输入那一页链接中 k= 后面的访问码。': ' in a browser. Scan the QR code with your tablet, or enter the access code after k= in the link on that page.',
    '先输入访问码': 'Enter the access code first.',
    '也可以从平板上传。': 'You can also upload from your tablet.',
    '回答通常要一两分钟，这期间可以接着写': 'Replies usually take a minute or two. You can keep writing.',
    '还有字没存上，等存好了再换语言。': 'Some ink is not saved yet. Switch the language once it is saved.',
    '进入': 'Unlock',
    '访问码不对': 'Incorrect access code',
    // 确认字迹
    '稍后': 'Later',
    '回答': 'Answer',
    '看不清，跳过': 'Can’t tell, skip',
    '翻到那页': 'Go to that page',
    '都不对就在这里写（可以用笔直接写）': 'None of these? Write it here (pen supported)',
    '在这里写（可以用笔直接写）': 'Write it here (pen supported)',
    '已告诉 AI': 'Sent to AI',
    // 顶上的卡片（问话卡片、字迹确认卡片）和缩成的那一小条
    '收成顶上一小条，点它再打开': 'Fold it into the strip at the top; tap the strip to open it again',
    '点一下展开卡片': 'Tap to open the card',
    '知道了': 'Got it',
    '重写': 'Clear',
    '发送回答': 'Send answer',
    '或者用笔写在下面': 'Or write your answer below with the pen',
    '用笔写在下面': 'Write your answer below with the pen',
    '这张卡片已经回答过或过期了': 'This card was already answered or has expired',
    '回答不能为空：请点一个选项，或手写后再发': 'Answer is empty — tap an option or write with your pen before sending.',
    '卡片上没有这个选项': 'That option is not on the card',
    '这张卡片不收手写回答': 'This card does not take a handwritten answer',
    '手写回答的图不是 PNG': 'The handwritten answer is not a PNG image',
    '手写回答的图太大': 'The handwritten answer image is too large',
    // 卡片上的「忽略」（不答了，这张消失、不算回答）；服务自己问的「覆盖还是另存」的两个选项
    '忽略': 'Ignore',
    '覆盖': 'Overwrite',
    '另存': 'Save a copy',
    // 撤回 Claude 对原文件的修改、存回 PDF（右上角提示条、抽屉、顶上问的一句、之后的提示；纸上建议的状态）
    '撤回这次修改': 'Revert this edit',
    '再往回撤一次': 'Revert one more step',
    '撤回上次修改': 'Revert the last edit',
    '撤回修改': 'Revert edit',
    '撤回': 'Revert',
    '已撤回': 'Reverted',
    '正在撤回…': 'Reverting…',
    '没有可撤回的修改了': 'There is no edit left to revert',
    '这个文件在那次修改之后又改过，撤回会连后来的改动一起回退；会先备份当前版本，要用可以让 AI 找回。':
      'This file was changed again after that edit. Reverting also rolls back the later changes; a backup of the current version is kept, and AI can find it for you if you need it.',
    '那一版的备份已失效（可能被手动删了），这条记录已去掉；文件没动，再点撤回会接着撤更早的一次':
      'Backup unavailable (it may have been manually deleted). The file is unchanged. Tap Revert again to undo the previous edit.',
    '无法撤回：文件可能正被 Word、PowerPoint 等程序开着，或者没有权限写；关掉后再撤。电脑上的文件没动':
      'Couldn’t revert: the file may be open in Word, PowerPoint or another program, or it cannot be written. Close it and try again. The file on the computer was not touched',
    '只有从电脑上的文件导入的本子能撤回修改': 'Only notebooks imported from a file on the computer can have edits reverted',
    '这本不是从电脑上的文件导入的，没有可撤回的修改': 'This notebook was not imported from a file on the computer, so there is no edit to revert',
    '撤回记录已变化（可能已在其他设备撤回），未执行操作，请重试': 'The edit history changed (it may have been reverted on another device). Nothing was changed — try again.',
    '这个文件在你确认之后又改过了：没撤回。再点一次撤回，确认时会说明。': 'The file changed again after you confirmed, so nothing was reverted. Tap Revert again; the confirmation will explain.',
    // 导入
    '导入文档': 'Import document',
    '电脑文件夹': 'Computer folder',
    '对话的文件夹': 'Conversation folder',
    '哪个对话的文件夹': "Which conversation’s folder",
    '搜标题、作者、年份': 'Search title, author, year',
    '从平板上传…': 'Upload from this tablet…',
    '最近改过的': 'Recently changed',
    '文件夹里': 'In this folder',
    // 能导入哪几种：三处说法一样（server.py 的 IMPORT_KINDS）
    '这里没有能导入的文件（PDF、PPT、Word、EPUB、图片、Markdown 和纯文本）。': 'Nothing to import here (PDF, PowerPoint, Word, EPUB, images, Markdown and plain text).',
    '有更新 ›': 'Update available ›',
    '已导入 ›': 'Imported ›',
    '替换旧版': 'Replace existing',
    '导入为新本子': 'Import as new',
    '正在加载 Zotero…': 'Loading Zotero…',
    '没有找到': 'No results',
    '最近添加': 'Recently added',
    '这个分类里没有文献': 'No items in this collection',
    '分类': 'Collections',
    '这篇在 Zotero 里没有 PDF': 'This item has no PDF in Zotero',
    // Zotero 的出错提示（电脑上的服务 zotero.py 回的话，2026-11-15 补）和列表里每篇下面那行小字里的文献类型
    'Zotero 条目编号不对': 'That is not a valid Zotero item key',
    'Zotero 没开本机接口：设置 → 高级 → 勾选「允许此计算机上的其他应用程序与 Zotero 通信」':
      'Zotero’s local API is off. In Zotero, go to Settings → Advanced and check “Allow other applications on this computer to communicate with Zotero.”',
    'Zotero 里没有这一项': 'That item is not in Zotero',
    '连不上 Zotero：先在电脑上打开 Zotero': 'Can’t connect to Zotero. Open Zotero on your computer first.',
    'Zotero 里这篇的 PDF 文件找不到了': 'Couldn’t find the PDF for this item in Zotero.',
    '没有 PDF': 'No PDF',
    '期刊文章': 'Journal article', '会议论文': 'Conference paper', '学位论文': 'Thesis', '图书': 'Book', '图书章节': 'Book section',
    '专利': 'Patent', '报告': 'Report', '预印本': 'Preprint', '手稿': 'Manuscript', '文档': 'Document', '标准': 'Standard',
    '网页': 'Web page', '演示文稿': 'Presentation', '杂志文章': 'Magazine article', '报纸文章': 'Newspaper article', '附件': 'Attachment',
    // 导入的文档更新了（右上角那一条和提示）：改了哪几页，用「；」连着的几段（RULES 里一段段换）
    '内容没有变化': 'No changes in the content',
    '空白草稿纸': 'blank paper',
    // 保存和连接
    '（已换成那边的版本）': '(switched to the other version)',
    '问：': 'Q: ',
    '在全文页上': 'On the full page',
    '全文页上的红字：': 'Your red note on the full page: ',
    '红字：': 'Your red note: ', // 长回答卡片上 AI 接着回的一段前面：它回应的那句红字
    '撤销的是卡片上的红字': 'Undid red ink on an answer card',
    '恢复的是卡片上的红字': 'Redid red ink on an answer card',
    '电脑浏览器': 'Computer browser',
    '（主屏幕）': '(home screen)',
    // 顶栏、左侧工具栏、⋯ 菜单、提示条上的固定文字
    '上一页': 'Previous page',
    '下一页': 'Next page',
    // 点页码出的输入页码的小框（2026-11-16 夜）：翻到第 [ ] 页（共 N 页）[去]；超出范围时那一句、「回到第 N 页」在 RULES 里
    '输入页码翻页': 'Go to a page by number',
    '翻到第': 'Go to page',
    '页码': 'Page number',
    '前往': 'Go',
    '有新回答的页': 'Pages with new answers', // 点「几页有新回答」出的小单子
    '连续阅读：上下页接在一起，滚到哪页写哪页': 'Continuous: scroll smoothly across pages and write anywhere',
    '单页：一页一页翻': 'Single page: one page at a time',
    // 左上角和顶栏上的「单页 / 连续」一对图标、加页图标的说明（长按看）；「单页」那个和上面切到单页时的提示是同一句
    '连续：上下页接在一起': 'Continuous: scroll vertically between pages',
    '在这一页后面加一张空白页': 'Add a blank page after this one',
    '更多': 'More',
    '橡皮': 'Eraser',
    '套索': 'Lasso', // 新手引导里套索旁的小标签
    '全屏：收起顶栏和工具栏，只留纸面': 'Full screen: hide toolbars to focus on the paper',
    '全屏': 'Full screen',
    '收起': 'Collapse',
    '退出全屏': 'Exit full screen',
    '显示 AI 的批注': "Show AI annotations",
    '手指也能书写': 'Draw with finger',
    '画线停住变直': 'Pause to straighten a line', // 「⋯」菜单和抽屉最下面的开关
    '回放本页书写过程': 'Replay writing',
    // 「AI 读到了什么」（阶段 D2）：「⋯」菜单和抽屉最下面的开关
    'AI 读到了什么': 'What AI read',
    '这一页还没有 AI 读过的字': 'AI hasn’t read this page yet',
    // 新手引导（阶段 D2）：按钮旁的小标签、中间的说明、再看一遍的入口
    '新手引导': 'Getting started',
    '翻页': 'Turn pages',
    '单页 / 连续': 'Single / continuous',
    '加一页': 'Add a page',
    '按住拖动': 'Hold to drag',
    '显示工具栏': 'Show the toolbars',
    '只留纸': 'Paper only',
    '黑笔': 'Black pen',
    '红笔': 'Red pen',
    '发给 AI': 'Send to AI',
    '写你自己的草稿和推导': 'Your notes and scratch work',
    '写给 AI 的话：问题或要求': 'Write a question or request for AI',
    '写完点它，发给 AI': 'Tap to send your page to AI',
    '蓝字': 'Blue ink',
    'AI 回在纸上；长的收在圈号里，点圈号看': 'AI replies on the page. Tap a numbered badge to read a long answer.',
    // 新文件提示（阶段 D2）：屏幕上方那一条、抽屉最上面那一组
    '新文件': 'New files',
    '全部忽略': 'Ignore all',
    '导入': 'Import',
    '来自': 'From',
    'AI 生成了': 'AI created',
    '在侧边栏查看': 'View in sidebar',
    '这个文件提示已经过期': 'This file notice has expired',
    '整页 / 适配宽度': 'Fit page / fit width',
    '清除本页 AI 批注': "Clear AI annotations on this page",
    '已清除本页 AI 批注': "Cleared AI annotations on this page",
    '关闭': 'Close',
    '正在回放（2 倍速），点一下停止': 'Replaying at 2× speed — tap to stop',
    '重新转换': 'Convert again',
    '更新这本': 'Update notebook',
    '回到新版': 'Back to new version',
    '这一页是更新后新加的': 'This page was added by the update',
    '这一页是撤回后回来的': 'This page came back when the edit was reverted',
    '这本刚在别处更新过，请再试一次': 'This notebook was just updated elsewhere. Please try again.',
    '对比旧版': 'Compare old',
    // 电脑上的服务回给页面的话
    '仅支持 PDF、PPT、Word、EPUB、图片、Markdown 和纯文本': 'Supported formats: PDF, PowerPoint, Word, EPUB, images, Markdown, and plain text',
    '请输入名称': 'Name can’t be empty',
    '没有连上的 Claude Code 对话。在电脑上打开一个装了 inkpad 插件的对话再试。': 'No Claude Code conversation connected. Open a conversation with the inkpad plugin on the computer and try again.',
    '这个对话已经断开了': 'That conversation has disconnected',
    '这个对话没连着，或不知道它在哪个文件夹': 'That conversation is not connected, or its folder is unknown',
    '只能浏览对话所在的文件夹': "You can only browse this conversation’s folder",
    '没有这个文件夹': 'Folder not found',
    '不是文档页': 'Not a document page',
    '没有这一页': 'Page not found',
    '这本里没有新写的页': 'No pages with new ink in this notebook',
    // 2026-11-17 起推送本子能改名、删除、放进文件夹，只剩草稿本不能
    '无法删除草稿本': 'Can’t delete Scratchpad',
    '草稿本无法改名': 'Can’t rename Scratchpad',
    '草稿本无法移入文件夹': 'Can’t move Scratchpad into a folder',
    '没有安装 PyMuPDF，不能导入文档': 'PyMuPDF is not installed, so documents cannot be imported',
    '这个文件不能导入': 'This file cannot be imported',
    '图太大（超过 20 MB）': 'Image too large (over 20 MB)',
    '这张确认卡片已经回答过或过期了': 'This card was already answered or has expired',
    '那一页已删除，可在侧边栏的「显示已删的页」里还原': 'That page was deleted. Restore it under “Show deleted pages” in the sidebar.',
    '原文件在导入后改过：先更新这本，再存回': 'The source file changed after it was imported: update this notebook first, then save',
    '只有导入的 PDF 能存回': 'Only imported PDFs can be saved to the original file',
    '只有导入的文档能更新': 'Only imported documents can be updated',
    '找不到这本的原文件（只有从电脑上的文件导入的才能更新）': 'Source file not found (only notebooks imported from your computer can be updated)',
    '这本不是从电脑上的 PDF 导入的，没有可以存回的原文件': 'This notebook was not imported from a PDF on the computer, so there is no source file to write to',
    // 电脑上的二维码页
    'ThinkPaper 连接平板': 'ThinkPaper: connect a tablet',
    'ThinkPaper 草稿纸': 'ThinkPaper',
    '用平板扫码打开草稿纸': 'Scan with your tablet to open ThinkPaper',
    '先试这个（这次的 IP 地址）': 'Try this one first (the current IP address)',
    '上一个打不开再试': 'If the first one doesn’t open, try this',
    '固定地址：换了网络、IP 变了也能用': 'Stable address: still works after the network or IP changes',
    '有的网络屏蔽这种地址，打不开就用左边的': 'Some networks block this kind of address. If it does not open, use the one on the left',
    '没找到局域网地址，检查电脑是否连着 Wi-Fi。': 'No local network address found. Check that the computer is on Wi-Fi.',
    // 手册只有中文：英文这句不写那一节的中文标题，说清是哪一份、哪一节
    '扫了打不开时：确认 Windows 防火墙已允许（见 inkthink\\README.md 的「出了问题」一节）；有些公共/校园 Wi-Fi 禁止设备互访，可改用电脑开的移动热点。':
      'If it does not open: make sure the Windows firewall allows it (see the troubleshooting section of inkthink\\README.md; the manual is in Chinese). Some public or campus Wi-Fi networks stop devices from reaching each other; a hotspot from the computer works around that.',
    '设备与安全': 'Devices and security',
    '每台扫码设备都会获得独立授权。断开某台设备时会同时更换访问码；其他已连设备不受影响，新设备需重新扫码。': 'Each paired device gets its own access token. Disconnecting a device also resets the access code; your other devices stay connected, and new devices scan the new QR code.',
    '加载中…': 'Loading…',
    '更换访问码': 'Change access code',
    '停止服务': 'Stop server',
    '换了访问码之后，新设备要扫新的二维码。确定换？': 'After the change, new devices have to scan the new QR code. Change it?',
    '停止草稿纸服务？平板会连不上，插件也不会自动重新启动；要再用就在对话里输入 /ink。': 'Stop server? The tablet will lose its connection and the plugin will not restart it. To use it again, run /ink in a conversation.',
    '服务已停止': 'Server stopped',
    '要再用，在 AI 对话里输入 /ink。': 'To use it again, run /ink in an AI conversation.',
    '无法完成操作': 'Couldn’t complete the action',
    // 二维码页上「出门也能用」开着时才有的几句（2026-12-13 第四步第一批阶段 1，暂定）
    '固定地址（HTTPS）：在家和出门都用这个': 'Main address (HTTPS): use it at home and away',
    '局域网地址（HTTP，平板和这台电脑要连同一个 Wi-Fi）：换用上面的地址后就不需要了': 'Local network addresses (HTTP, same Wi-Fi only): not needed once you switch to the address above',
    '清掉平板上离线存的页': 'Clear offline pages on the tablet',
    '清掉平板上离线存的页？平板下次连上电脑时会清掉，再从电脑上重新下载；还没存上的字不受影响。': 'Clear offline pages on the tablet? Next time it connects, the tablet clears them and downloads them again. Unsaved ink isn’t affected.',
    '还没有设备配对过。': 'No device has been paired yet.',
    '这次启动后还没连过': 'Not connected since restart',
    '断开': 'Disconnect',
    '（还没有。在 AI 对话里装好草稿纸插件或接上 MCP 后，打开的对话会出现在这里）': '(none yet: once the inkpad plugin or MCP is set up in an AI conversation, open conversations appear here)',
    // 平板顶上「出门也能用」的两句提示（2026-12-13 第四步第一批阶段 2a，暂定；带页数的那句在下面 RULES 里）
    '「出门也能用」已开启，草稿纸有了新地址。请先等没存上的字存完再换过去，新地址要重新扫码配对一次：': 'Away access is on, so ThinkPaper has a new address. Wait for unsaved ink to finish saving before switching, then scan the QR code once to pair with the new address:',
    '添加到主屏幕，出门没网也能打开：点 Safari 的分享按钮，再点「添加到主屏幕」': 'Add to Home Screen to open it offline: tap Share in Safari, then “Add to Home Screen”',
    '不再提示': 'Don’t show again',
    // 带着走的本子、离线打开和新建（2026-12-13 第四步第一批阶段 2b，暂定；带本子名的在下面 RULES 里）
    '带着走': 'Keep offline',
    '不再带着走': 'Don’t keep offline',
    '连上电脑才能用': 'Connect to the computer to use this',
    '这一本没带着走，连上电脑才能打开': 'This notebook isn’t kept offline. Connect to the computer to open it.',
    '平板存储用不了，离线时不能加页': 'Can’t add pages offline: tablet storage isn’t available',
    '平板存储用不了，离线时不能新建本子': 'Can’t create notebooks offline: tablet storage isn’t available',
    // 离线时点「AI」先排着、两边各加东西合在一起（2026-12-13 第四步第一批阶段 3，暂定；带页数、本子名的在下面 RULES 里）
    '已排队，连上电脑后自动发给 AI': 'Queued. Will send to AI once reconnected.',
    '这一页已在排队，连上电脑后自动发给 AI': 'This page is already queued. It’ll be sent to AI once reconnected.',
    '平板存储用不了，离线时不能排队发给 AI': 'Can’t queue for AI offline: tablet storage isn’t available',
    '看排队的页': 'Show queued pages',
    '不发了': 'Don’t send',
    '再发一次': 'Send again',
    '没发出去': 'Not sent',
    '这一页已经删了': 'This page has been deleted',
    '这一本已经删了': 'This notebook has been deleted',
    '上次发给 AI 以后没写新的：打开这一页再点「AI」': 'Nothing new on this page since it was last sent. Open it and tap AI.',
    '原对话不在了：打开这一页再点「AI」另选一个': 'That conversation is gone. Open the page and tap AI to choose another.',
    '这本还没选对话：打开这一页再点「AI」选一个': 'No conversation chosen for this notebook yet. Open the page and tap AI to choose one.',
    // 排着只发圈中的、连回时没法照套索交；「只这一次」选的对话断开了（2026-12-16，暂定）
    '回原页核对后再发': 'Open that page, check it, then tap Send again.',
    '这一页已换成别的设备上的版本，看过后再发': 'This page was replaced by the version from another device. Check it, then tap Send again.',
    '「只这一次」选的对话已断开：打开这一页再点「AI」另选一个': 'The “Just once” conversation disconnected. Open the page and tap AI to choose another.',
    '这一页在别处有了新的蓝字，已和你新写的合在一起': 'New blue ink from another device was combined with what you just wrote on this page.',
  };

  const FAIL = {
    '无法切换': 'Couldn’t switch', '无法设置': 'Couldn’t set', '无法修改': 'Couldn’t modify', '无法删除': 'Couldn’t delete',
    '无法保存': 'Couldn’t save', '无法更新': 'Couldn’t update', '无法添加': 'Couldn’t add', '无法还原': 'Couldn’t restore',
    '无法新建': 'Couldn’t create', '无法导入': 'Couldn’t import', '无法移动': 'Couldn’t move',
    '无法移回': 'Couldn’t move the page back',
    '无法加载页面背景': 'Couldn’t load page background', '无法打开这本': 'Couldn’t open this notebook',
    '无法打开这个文件夹': 'Couldn’t open this folder', '无法连接电脑': 'Couldn’t reach the computer',
    '无法发送': 'Couldn’t send', '无法撤回': 'Couldn’t revert', '无法忽略': 'Couldn’t ignore',
    '无法复制': 'Couldn’t copy', '无法撤销': 'Couldn’t undo',
    '无法存到平板': 'Couldn’t save to tablet',
  };
  // 「2、3」这样的页码 → 「pages 2, 3」（一页是「page 2」）
  const pagesEn = (s) => `${s.includes('、') ? 'pages' : 'page'} ${s.replace(/、/g, ', ')}`;
  // 带变化内容的句子：[匹配整句的正则, 换成什么]；{1}、{2} 是括号里抓到的内容（会再过一遍对照表）
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const RULES = [
    [/^「出门也能用」已开启，草稿纸有了新地址。请先等这台平板上没存上的 (\d+) 页存完再换过去，新地址要重新扫码配对一次：$/, (m) => `Away access is on, so ThinkPaper has a new address. Wait for the ${m[1]} unsaved ${m[1] === '1' ? 'page' : 'pages'} on this tablet to finish saving before switching, then scan the QR code once to pair with the new address:`],
    [/^《([\s\S]+)》带着走了：连不上电脑也能打开$/, 'Keeping “{1}” offline: opens even when not connected to the computer'],
    [/^《([\s\S]+)》不再带着走$/, '“{1}” is no longer kept offline'],
    [/^(\d+) 页在排队，连上电脑后自动发给 AI$/, (m) => `${m[1]} ${m[1] === '1' ? 'page' : 'pages'} queued for AI; will send once reconnected`],
    [/^正在把排队的 (\d+) 页发给 AI$/, (m) => `Sending ${m[1]} queued ${m[1] === '1' ? 'page' : 'pages'} to AI`],
    [/^《([\s\S]+)》第 (\d+) 页没发出去：([\s\S]+)$/, 'Page {2} of “{1}” wasn’t sent: {3}'],
    [/^《([\s\S]+)》第 (\d+) 页$/, '“{1}”, page {2}'],
    [/^原对话「(.+)」已断开：打开这一页再点「AI」换个对话$/, 'Conversation “{1}” disconnected. Open the page and tap AI to choose another.'],
    [/^《(.+)》当前只在本地，不发给 AI$/, '“{1}” is local only, so it isn’t sent to AI'],
    [/^平板空间不够，《([\s\S]+)》没存全，离线时可能打不开其中几页$/, 'Not enough tablet storage: “{1}” wasn’t fully saved, so some pages may not open offline'],
    [/^离线加的页没能存到电脑上：([\s\S]+)（字还留在这台平板上）$/, 'A page added offline couldn’t be saved to the computer: {1} (your ink is still on this tablet)'],
    [/^把《([\s\S]+)》存到平板$/, (m) => `Save “${m[1]}” to tablet`],
    [/^这一页（第 (\d+) 页）$/, 'This page (page {1})'],
    [/^第(\d+)页$/, 'p{1}'],
    [/^没有第 (\d+) 页$/, 'Page {1} does not exist'],
    [/^上次有 (\d+) 页的字没存上，已经补存了$/, (m) => `Saved ${m[1]} ${m[1] === '1' ? 'page' : 'pages'} of ink from last time.`],
    [/^这台平板上留着 (\d+) 页在另一份草稿纸数据上写的字$/, (m) => `This tablet has ${m[1]} unsaved ${m[1] === '1' ? 'page' : 'pages'} from another ThinkPaper data folder.`],
    [/^丢掉这 (\d+) 页没存上的字？丢掉后找不回来。$/, (m) => `Discard ${m[1]} unsaved ${m[1] === '1' ? 'page' : 'pages'}? This can’t be undone.`],
    [/^回到《(.+)》第 (\d+) 页$/, 'Back to “{1}”, page {2}'],
    [/^第 (\d+) 页$/, 'Page {1}'],
    // 长回答卡片顶上的上一条、下一条要跨页时（2026-11-16 夜）：写出去哪一页
    [/^‹ 上一条（第 (\d+) 页）$/, '‹ Previous (page {1})'],
    [/^下一条（第 (\d+) 页）›$/, 'Next (page {1}) ›'],
    [/^被字压到的 (\d+) 条批注收成了小蓝点，点一下能看$/, '{1} notes collapsed into blue dots. Tap to view.'],
    // 长回答摊在纸上、卡片上的「再短点」「展开讲」（2026-11-17）
    [/^被字压到的 (\d+) 条回答收成了圈号，点圈号能看$/, '{1} answers collapsed into numbered badges. Tap to view.'],
    [/^挡住字的 (\d+) 条回答已收成圈号，点圈号查看$/, '{1} overlapping answers collapsed into numbered badges. Tap to view.'],
    [/^这条太长（超过 (\d+) 行），摊开会占太多纸，留在卡片里看$/, 'This answer is too long to show on paper (over {1} lines); read it in the card'],
    [/^旁边放不下，收成了圈号 (\d+)，点圈号能看$/, 'Not enough room here. Tap numbered badge {1} to read the answer.'],
    [/^「(.+)」写好了$/, (m, t) => `The “${t(m[1])}” version is ready`],
    [/^连不上电脑，暂时写不了「(.+)」；已有的档仍可切换$/, (m, t) => `Computer offline. “${t(m[1])}” is unavailable. You can still switch between saved versions.`],
    [/^已请「(.+)」把圈号 (\d+) 讲清楚$/, 'Asked “{1}” to explain the answer at numbered badge {2}'],
    [/^已请「(.+)」把圈号 (\d+) 写短一点$/, 'Asked “{1}” to shorten the answer at numbered badge {2}'],
    [/^已请「(.+)」把圈号 (\d+) 展开讲$/, 'Asked “{1}” to expand the answer at numbered badge {2}'],
    [/^（(\d+) 页(?:，已删 (\d+) 页)?）$/, (m) => `(${m[1]} ${m[1] === '1' ? 'page' : 'pages'}${m[2] ? `, ${m[2]} deleted` : ''})`],
    [/^已发给「(.+)」$/, 'Sent to “{1}”'],
    [/^已把选中的发给「(.+)」$/, 'Sent selection to “{1}”'],
    [/^(.+) 还没来取这一页。到那个对话里说一句「看草稿纸」$/, '{1} hasn’t picked this page up yet. In that conversation, say “check ThinkPaper”'],
    [/^(.+) 收不到这一页。点「AI」左边的发往按钮切换对话，或在那个对话里发条消息$/, '{1} can’t receive this page. Tap the button left of AI to switch conversations, or send a message there.'],
    [/^还没人接的 (\d+) 页改发到「(.+)」了$/, (m) => `${m[1]} waiting ${m[1] === '1' ? 'page was' : 'pages were'} redirected to “${m[2]}”.`],
    // 一次最多 40 页，没带上的下次再发（2026-12-16）：放在下面那条前面
    [/^已把 (\d+) 页发给「(.+)」，还有 (\d+) 页下次再发$/, (m) => `Sent ${m[1]} pages to “${m[2]}”; ${m[3]} more ${m[3] === '1' ? 'page' : 'pages'} will be sent next time`],
    [/^已把 (\d+) 页发给「(.+)」$/, 'Sent {1} pages to “{2}”'],
    [/^这本发往：(.*?)( ▾)?$/, (m, t) => `Send to: ${t(m[1])}${m[2] || ''}`],
    [/^「(.+)」（已断开）$/, '“{1}” (disconnected)'],
    [/^原对话「(.+)」已断开，请改发往：$/, '“{1}” disconnected. Send this notebook to:'],
    // 推送本子（2026-11-17 起按项目文件夹各一本）：各页发回推它的对话；抽屉里那一行写眼前这一页发往谁
    [/^这一页发往：(.*?)( ▾)?$/, (m, t) => `Send this page to: ${t(m[1])}${m[2] || ''}`],
    [/^推送此页的对话「(.+)」已断开，它推送的页改发往：$/, (m) => `“${m[1]}” disconnected. Send its pushed pages to:`],
    [/^原对话「(.+)」已断开，原本发给它的页改发往：$/, (m) => `“${m[1]}” disconnected. Send its redirected pages to:`],
    [/^原对话「(.+)」已断开，请另选对话再发$/, (m) => `“${m[1]}” disconnected. Choose another conversation and try again.`],
    [/^「(.+)」里的对话推送了一页：(.*)$/, (m) => `A conversation in “${m[1]}” pushed a page: ${m[2]}`],
    [/^一个对话推送了一页：(.*)$/, (m) => `A conversation pushed a page: ${m[1]}`],
    [/^推送 · (.+)$/, (m) => `Pushed · ${m[1]}`], // 推送本子没改过名时的名字（文件夹名不翻译）
    [/^(\d+) 分钟前$/, '{1}min ago'],
    [/^(\d+) 小时前$/, '{1}h ago'],
    [/^(\d+) 天前$/, '{1}d ago'],
    // 「这本发往」的列表里每个对话下面那行小字：每段独立翻译，按原顺序排在一起
    [/^(今天|昨天) (\d\d:\d\d) 开的$/, (m) => `Opened ${m[1] === '今天' ? 'today' : 'yesterday'} at ${m[2]}`],
    [/^((?:\d+年)?\d+月\d+日) (\d\d:\d\d) 开的$/, (m, t) => `Opened ${t(m[1])}, ${m[2]}`],
    [/^(刚刚|\d+ 分钟前|\d+ 小时前|\d+ 天前)活跃$/, (m, t) => `Active ${t(m[1])}`],
    // 同一个文件夹开着几个对话、那个对话还没打过字：名字后面写什么时候开的
    [/^(.+)（((?:今天|昨天) \d\d:\d\d|(?:\d+年)?\d+月\d+日 \d\d:\d\d) 开的）$/, (m, t) => `${m[1]} (${t(m[2] + ' 开的')})`],
    // 抽屉里的文件夹
    [/^(\d+) 本$/, (m) => `${m[1]} ${m[1] === '1' ? 'notebook' : 'notebooks'}`],
    [/^已移入「(.+)」$/, 'Moved to “{1}”'],
    [/^已移回「(.+)」$/, 'Moved back to “{1}”'],
    [/^已新建文件夹「(.+)」$/, 'Created folder “{1}”'],
    [/^已删除文件夹「(.+)」$/, 'Deleted folder “{1}”'],
    [/^删除文件夹「(.+)」？\n里面的 (\d+) 本回到外面，本子本身不动。$/, (m) => `Delete the folder “${m[1]}”?\nIts ${m[2]} ${m[2] === '1' ? 'notebook moves' : 'notebooks move'} back out; the notebooks themselves are untouched.`],
    [/^已经有一个叫「(.+)」的文件夹了$/, 'A folder named “{1}” already exists.'],
    // 文件夹那一行上的「＋」新建本子（2026-11-18）：卡片上那一行、建好后的提示、那个文件夹在别处被删了
    [/^建好放进文件夹「(.+)」$/, 'It goes into the folder “{1}”'],
    [/^已在「(.+)」里新建「(.+)」$/, 'Created “{2}” in “{1}”'],
    [/^已新建「(.+)」（那个文件夹已经不在了，放在了外面）$/, 'Created “{1}” (that folder is gone, so it is not in any folder)'],
    // 复制这本…、复制这一页…（2026-11-18）：卡片的标题（本子名是你起的，不换；只有草稿本换成英文叫法）、复制完的提示（副本的名字照服务起的）
    [/^复制《(.+)》$/, (m, t) => `Copy “${BUILT_IN.has(m[1]) ? t(m[1]) : m[1]}”`],
    [/^复制第 (\d+) 页$/, 'Copy page {1}'],
    [/^已复制成《(.+)》$/, (m) => `Copied as “${m[1]}”`],
    [/^今天 (\d\d:\d\d)$/, 'Today {1}'],
    [/^(?:(\d+)年)?(\d+)月(\d+)日$/, (m) => `${months[Number(m[2]) - 1]} ${m[3]}${m[1] ? ', ' + m[1] : ''}`],
    [/^已新建「(.+)」$/, 'Created “{1}”'],
    [/^已改名为「(.+)」$/, 'Renamed to “{1}”'],
    [/^已删除「(.+)」$/, 'Deleted “{1}”'],
    [/^删除「(.+)」？\n手写内容仍保留在电脑上，需要时可让 AI 找回。$/, 'Delete “{1}”?\nYour handwriting stays on your computer — ask AI if you need it back.'],
    [/^删除《(.+)》？\n原文件和手写仍保留在电脑上，需要时可让 AI 找回。$/, 'Delete “{1}”?\nYour file and handwriting stay on your computer — ask AI if you need them back.'],
    [/^已在第 (\d+) 页后加了一张空白页$/, 'Added a blank page after page {1}'],
    [/^第 (\d+) 页已移到第 (\d+) 页$/, 'Moved page {1} to page {2}'],
    [/^已移回第 (\d+) 页$/, 'Moved back to page {1}'],
    // 输入页码的小框（2026-11-16 夜）：总页数、超出范围时说的一句、回到跳之前的那一页
    [/^第 (\d+) 页，共 (\d+) 页$/, 'Page {1} of {2}'],
    [/^已删除第 (\d+) 页$/, 'Page {1} deleted'],
    [/^页（共 (\d+) 页）$/, 'of {1}'],
    [/^输入 1 到 (\d+) 之间的页码$/, 'Enter a page number from 1 to {1}'],
    [/^回到第 (\d+) 页$/, 'Back to page {1}'],
    [/^(.+) 想确认字迹$/, '{1} wants to check your handwriting'],
    // 问话卡片的头一行、缩成的小条：谁在问、谁的结果、还排着几张
    [/^(.+) 问你$/, 'Question from {1}'],
    [/^(.+) 问：$/, '{1} asks: '],
    [/^(.+) 的结果$/, 'Result from {1}'],
    [/^(.+) 的结果：$/, 'Result from {1}: '],
    [/^还有 (\d+) 张$/, (m) => `${m[1]} more`],
    [/^全部忽略（(\d+) 张）$/, 'Ignore all ({1})'],
    [/^已忽略 (\d+) 张卡片$/, (m) => `Ignored ${m[1]} ${m[1] === '1' ? 'card' : 'cards'}`],
    // 改文件前服务问的一句（问话卡片）；撤回前问的一句、撤回后的提示；存回 PDF 前问的一句
    [/^改《(.+)》：覆盖原文件，还是另存一份？$/, 'Edit “{1}”: overwrite the original file, or save a copy?'],
    [/^撤回对《(.+)》的另存？平板上这本换回原文件《(.+)》，另存出来的《(.+)》留在电脑上，不删。$/,
      'Revert saving “{1}” as a copy? This notebook switches back to the original file “{2}”; the copy “{3}” stays on the computer and is not deleted.'],
    [/^撤回对《(.+)》的上一次修改？电脑上的文件会回到修改之前。$/, 'Revert the last edit to “{1}”? The file on your computer will be restored to its previous version.'],
    [/^撤回对《(.+)》的上一次存回？电脑上的文件会回到存回之前。$/, 'Revert the last PDF save for “{1}”? The file on your computer will return to its previous version.'],
    [/^已撤回：《(.+)》回到了(修改|存回)之前(；后来改过的版本已备份)?(?:（还能再往回撤 (\d+) 次）|（已无更早备份）)$/, (m) =>
      `Reverted: “${m[1]}” is back to how it was before the ${m[2] === '存回' ? 'PDF save' : 'edit'}`
      + (m[3] ? '; a backup of the later version was kept' : '')
      + (m[4] ? ` (${m[4]} more ${m[4] === '1' ? 'step' : 'steps'} can be reverted)` : ' (no older backups)')],
    [/^已撤回另存，但这本没能换回《(.*)》；《(.+)》留在电脑上$/, 'Reverted the copy, but this notebook couldn’t be switched back to “{1}”; “{2}” stays on the computer'],
    [/^已撤回另存：这本换回了《(.*)》，《(.+)》留在电脑上$/, 'Reverted the copy: this notebook is back on “{1}”; “{2}” stays on the computer'],
    [/^把这本上的手写和 AI 的批注写进原文件「(.+)」？\n写入前会先备份原文件，存完能撤回；以后再存会替换上次写进去的。$/,
      "Write this notebook’s ink and AI annotations into the original file “{1}”?\nA backup of the original is saved first, so you can revert after saving; saving again replaces what was written last time."],
    [/^无法创建备份文件夹（(.+)）：([\s\S]+)$/, 'Couldn’t create the backup folder ({1}): {2}'],
    [/^备份文件夹 (.+) 记的是另一个文件（(.+)），没动它$/, 'Backup folder {1} belongs to another file ({2}). It was left unchanged.'],
    [/^无法写入备份清单（(.+)）：([\s\S]+)$/, 'Couldn’t write the backup list ({1}): {2}'],
    [/^无法读取要备份的文件（(.+)）：([\s\S]+)$/, 'Couldn’t read the file to back up ({1}): {2}'],
    [/^找不到要备份的文件：(.+)$/, 'File to back up not found: {1}'],
    [/^无法写入备份（(.+)）：([\s\S]+)$/, 'Couldn’t write the backup ({1}): {2}'],
    [/^(.+) 不是文件，无法备份$/, 'Can’t back up {1} because it isn’t a file.'],
    [/^无法备份当前版本（([\s\S]*)），已取消撤回，文件未改动$/, 'Couldn’t back up the current version ({1}). Nothing was reverted.'],
    [/^无法备份原文件（([\s\S]*)），未写入，原文件未改动$/, 'Couldn’t back up the original ({1}). Nothing was written.'],
    [/^AI 的 (\d+) 条批注指着的字擦掉了，已收起（点撤销能找回）$/, "Hid {1} AI annotations after their ink was erased. Tap Undo to restore."],
    [/^AI 在别的页写了批注：(.*)$/, 'AI wrote on another page: {1}'],
    // 页码旁「别的页有新回答」那个记号（2026-11-16 夜改样子）：几页时写几页，和它的说明（一页时翻过去，几页时点了列出来）
    [/^(\d+) 页有新回答$/, 'New on {1} pages'], // 写短一点：顶栏在 744 宽、英文时放得下
    [/^AI 在第 (\d+) 页有新回答，点一下翻过去$/, 'New answers from AI on page {1}; tap to go there'],
    [/^AI 在第 ([\d、]+) 页有新回答，点一下列出来$/, (m) => `New answers from AI on ${pagesEn(m[1])}; tap to list them`],
    // 谁回的、谁在看：按那个对话是哪个 AI 写（Claude、Gemini、Codex……；2026-11-21）。按钮上英文仍只写 Reading，不带名字（按钮窄）
    [/^([A-Za-z][\w .-]{0,12}…?) 回了 (\d+) 条$/, (m) => `${m[2]} new ${m[2] === '1' ? 'answer' : 'answers'} from ${m[1]}`],
    [/^[A-Za-z][\w .-]{0,12}…? 在看$/, 'Reading'],
    [/^AI 导入了《(.+)》$/, 'AI imported “{1}”'],
    [/^正在导入 (.+?)…（要先转换，稍等）$/, 'Importing {1}… (converting it first; this takes a moment)'],
    [/^正在导入 (.+?)…$/, 'Importing {1}…'],
    [/^正在更新《(.+)》…（PPT\/Word 要先转换，稍等）$/, 'Updating “{1}”… (PowerPoint and Word files are converted first; this takes a moment)'],
    [/^正在更新《(.+)》…$/, 'Updating “{1}”…'],
    // 新文件提示（阶段 D2）
    [/^新文件（(\d+)）$/, 'New files ({1})'],
    [/^等 (\d+) 个文件$/, (m) => `and ${Number(m[1]) - 1} more`],
    [/^忽略这 (\d+) 个$/, 'Ignore these {1}'],
    [/^更新《(.+)》$/, 'Update “{1}”'],
    [/^替换《(.+)》$/, 'Replace “{1}”'],
    [/^「(.+)」已经不在电脑上了（可能被删了或挪走了），这条提示收掉了$/, '“{1}” is no longer on the computer (it may have been deleted or moved), so the notice was removed'],
    [/^正在打开 (.+?)…$/, 'Opening {1}…'],
    [/^正在(打开|导入)《(.+)》…$/, (m) => `${m[1] === '打开' ? 'Opening' : 'Importing'} “${m[2]}”…`],
    [/^已(打开|导入)《(.+)》$/, (m) => `${m[1] === '打开' ? 'Opened' : 'Imported'} “${m[2]}”`],
    [/^找到 (\d+) 篇$/, '{1} found'],
    // Zotero 的出错提示、导入面板里的小字（2026-11-15 补）
    [/^Zotero 返回了错误（(\d+)）$/, 'Zotero returned an error ({1})'],
    [/^像是《(.+)》的新版$/, (m) => `looks like a new version of “${m[1]}”`],
    [/^› 搜索“(.*)”$/, (m) => `› Search “${m[1]}”`],
    // 存回 PDF（2026-11-15 补）：正在存、存好了写进去了什么、哪些没法写进去、哪几页还有没落下的回复
    [/^正在存回 (.+?)…$/, (m) => `Saving to ${m[1]}…`],
    [/^已存回 (.+?)：(.+?)(?:（(.+)无法写入 PDF）)?(?:。第 (.+) 页还有 AI 的 (\d+) 条回复尚未显示在纸上，未写入：翻到对应页面后再存一次)?$/, (m) => {
      const part = (s) => s.split('、').map((x) => {
        let g;
        if ((g = /^手写 (\d+) 处$/.exec(x))) return `${g[1]} handwritten ${g[1] === '1' ? 'note' : 'notes'}`;
        if ((g = /^AI 批注 (\d+) 条$/.exec(x))) return `${g[1]} AI ${g[1] === '1' ? 'annotation' : 'annotations'}`;
        if ((g = /^页边和加长纸上的 (\d+) 处$/.exec(x))) return `${g[1]} handwritten ${g[1] === '1' ? 'note' : 'notes'} in the margin or on added paper`;
        if ((g = /^插入空白页上的 (\d+) 处$/.exec(x))) return `${g[1]} handwritten ${g[1] === '1' ? 'note' : 'notes'} on inserted blank pages`;
        if ((g = /^AI 指着页面外的 (\d+) 条$/.exec(x))) return `${g[1]} AI ${g[1] === '1' ? 'annotation' : 'annotations'} pointing outside the page`;
        return null;
      });
      const done = part(m[2]), skip = m[3] ? part(m[3]) : [];
      if (done.includes(null) || skip.includes(null)) return null; // 有一段认不出：不换
      return `Saved to ${m[1]}: ${done.join(', ')}` + (skip.length ? ` (${skip.join(', ')} couldn’t be written to the PDF)` : '')
        + (m[4] ? `. ${pagesEn(m[4]).replace(/^p/, 'P')} still ${m[4].includes('、') ? 'have' : 'has'} ${m[5]} AI ${m[5] === '1' ? 'reply' : 'replies'}`
          + ` not yet on the page — open ${m[4].includes('、') ? 'those pages' : 'that page'} and save again.` : '');
    }],
    // 文档换版以后跟着原来那一页，那一页在新版里没了（2026-12-20 C19）：单说，或接在别的话后面（「……。刚才那一页……」）
    [/^刚才那页已不在新版里，已切到第 (\d+) 页$/, 'The page you were on isn’t in the new version; switched to page {1}'],
    [/^([\s\S]+)。刚才那页已不在新版里，已切到第 (\d+) 页$/, (m, t) => { const a = t(m[1]); return CJK.test(a) ? null : `${a.replace(/[.。]$/, '')}. The page you were on isn’t in the new version; switched to page ${m[2]}`; }],
    // 撤回之后接着说：那次修改去掉的页和上面的手写回来了没有（服务端 change_summary 的 ink，用「；」连着；2026-12-30）
    [/^(已撤回.+?(?:次）|（已无更早备份）|留在电脑上))。([\s\S]+)$/, (m, t) => { const a = t(m[1]), b = t(m[2]); return CJK.test(b) ? null : `${a}. ${b}`; }],
    [/^第 ([\d、]+) 页和上面的手写都回来了$/, (m) => `${pagesEn(m[1]).replace(/^p/, 'P')} and the handwriting on ${m[1].includes('、') ? 'them' : 'it'} are back`],
    [/^第 ([\d、]+) 页回来了$/, (m) => `${pagesEn(m[1]).replace(/^p/, 'P')} ${m[1].includes('、') ? 'are' : 'is'} back`],
    [/^第 ([\d、]+) 页以前另存的手写没有放回，还留在电脑上$/, (m) => `Handwriting saved earlier from ${pagesEn(m[1])} was not put back and is still on the computer`],
    [/^旧版第 ([\d、]+) 页另存的手写没有放回，还留在电脑上$/, (m) => `Handwriting saved from ${pagesEn(m[1])} of an older version was not put back and is still on the computer`],
    [/^撤掉的那一版里第 ([\d、]+) 页上的手写另存在电脑上$/, (m) => `Handwriting on ${pagesEn(m[1])} of the reverted version was saved separately on the computer`],
    // 导入的文档换了新版：「已换成新版（a → b）：……」「《某本》已更新：……」，后面是改了哪几页（服务端 change_summary，用「；」连着）
    [/^电脑上的文件已经撤回了，但平板上的这本无法更新（(.+)）：点右上角的「更新这本」再试$/, (m, t) => `The file on the computer was reverted. Couldn’t update the notebook on the tablet (${t(m[1])}). Tap “Update notebook” in the upper right to try again.`],
    [/^已换成新版（(.+) → (.+)）：([\s\S]+)$/, (m, t) => { const s = t(m[3]); return CJK.test(s) ? null : `Switched to the new version (${m[1]} → ${m[2]}): ${s}`; }],
    [/^《(.+)》已更新：([\s\S]+)$/, (m, t) => { const s = t(m[2]); return CJK.test(s) ? null : `“${m[1]}” updated: ${s}`; }],
    [/^第 ([\d、]+) 页有改动$/, (m) => `Changes on ${pagesEn(m[1])}`],
    [/^新增第 ([\d、]+) 页$/, (m) => `New ${pagesEn(m[1])}`],
    [/^删除了旧版第 ([\d、]+) 页(（上面的手写另存了）)?$/, (m) => `Deleted ${pagesEn(m[1])} from the old version${m[2] ? ' (handwriting saved separately)' : ''}`],
    [/^([^；]+)；([\s\S]+)$/, (m, t) => { const a = t(m[1]), b = t(m[2]); return CJK.test(a) || CJK.test(b) ? null : `${a}; ${b}`; }],
    [/^再显示 30 篇（共 (\d+) 篇）$/, 'Show 30 more ({1} in total)'],
    [/^原文件「(.+)」改过了$/, 'Source file “{1}” changed'],
    [/^原 PPT 有 (\d+) 张隐藏页未导入$/, (m) => `${m[1]} hidden PowerPoint ${m[1] === '1' ? 'slide wasn’t' : 'slides weren’t'} imported`],
    // 右上角提示条：这一页更新时改过（带新旧两个文件名时照原样写）、正在看旧版（2026-11-14 补：以前英文界面这一句没换）
    [/^这一页更新时改过（(?:(.+) → (.+)，)?见橙框）$/, (m) => `This page changed in the update${m[1] ? ` (${m[1]} → ${m[2]})` : ''}: see the orange boxes`],
    [/^正在看更新前的旧版(?:（(.+)）)?$/, (m) => `Viewing previous version${m[1] ? ` (${m[1]})` : ''}`],
    [/^《(.+)》只在本地：不会发给 AI$/, '“{1}” is local only: it will not be sent to AI'],
    [/^《(.+)》可以发给 AI 了$/, '“{1}” can be sent to AI again'],
    [/^《(.+)》当前只在本地；要发给 AI，请在侧边栏点「这本发往」选择对话$/, '“{1}” is local only. To send to AI, tap “Send to:” in the sidebar and choose a conversation.'],
    [/^找不到文件夹：(.*)$/, 'Folder not found: {1}'],
    [/^找不到文件：(.*)$/, 'File not found: {1}'],
    [/^不支持的文件类型：(.*?)（仅支持 PDF、PPT、Word、EPUB、图片、Markdown 和纯文本）$/, 'Unsupported file type: {1} (supported formats: PDF, PowerPoint, Word, EPUB, images, Markdown, and plain text)'],
    [/^已经有一本叫《(.+)》的了$/, 'A notebook named “{1}” already exists.'],
    [/^没有这个本子：(.*)$/, 'Notebook not found: {1}'],
    [/^页码超出范围（这本共 (\d+) 页）$/, 'Page number out of range (this notebook has {1} pages)'],
    [/^请求太大（(\d+) MB）$/, 'Request too large ({1} MB)'],
    [/^服务器出错：([\s\S]*)$/, 'Server error: {1}'],
    [/^无法转为 PDF：([\s\S]*)$/, 'Couldn’t convert to PDF: {1}'],
    [/^这一页在别的设备上改过了。你这边没存上的改动另存在电脑上：(.*)$/, 'This page was changed on another device. Your unsaved changes were kept on the computer: {1}'],
    // 存页按页的键（2026-11-17）：那一页在别处删除了（字存进了删除的那一页）、眼前这一页在别处删除了、那一页哪里都没有了（服务说的）
    [/^第 (\d+) 页已在其他设备删除，刚写的字仍保留，可在侧边栏「显示已删的页」里还原$/, 'Page {1} was deleted on another device. Your ink was saved on it — restore under “Show deleted pages” in the sidebar.'],
    [/^当前页已在其他设备删除，已切到第 (\d+) 页（可在侧边栏「显示已删的页」里还原）$/, 'This page was deleted on another device; switched to page {1} (restore under “Show deleted pages” in the sidebar).'],
    [/^这一页已不存在，刚写的字已另存在电脑上：(.*)$/, 'This page is no longer in the notebook. Your unsaved ink was saved on your computer: {1}'],
    // 书在写的时候原地更新成了新版、这一页在新版里没有了（服务说的，2026-11-17）
    [/^写作期间这本已更新且新版不含这一页，刚写的字已另存在电脑上：(.*)$/, 'This document was updated and this page was removed. Your unsaved ink was saved on your computer: {1}'],
    [/^配对于 (.+)$/, 'Paired {1}'],
    [/^最近 (.+)，(.+)$/, 'Last seen {1} ({2})'],
    [/^断开「(.+)」？它需要重新扫码才能再用，访问码也会一起换。$/, 'Disconnect “{1}”? It’ll need to scan the QR code again, and the access code will change.'],
    [/^平板和这台电脑要连同一个 Wi-Fi。已连上的对话：(.*)$/, (m, t) => `The tablet and this computer must be on the same Wi-Fi. Connected conversations: ${t(m[1]).replace(/、/g, ', ')}`],
    [/^已连上的对话：(.*)$/, (m, t) => `Connected conversations: ${t(m[1]).replace(/、/g, ', ')}`],
    [new RegExp(`^(${Object.keys(FAIL).join('|')})：([\\s\\S]*)$`), (m, t) => `${FAIL[m[1]]}: ${t(m[2])}`],
    // 兼容以「 · 」分隔的旧文字：每一段都认识才换，免得把别人写的话换掉一半
    [/^(.+?) · ([\s\S]+)$/, (m, t) => { const a = t(m[1]), b = t(m[2]); return CJK.test(a) || CJK.test(b) ? null : `${a} · ${b}`; }],
  ];

  const CJK = /[\u3400-\u9fff]/;
  function t(s) {
    if (lang !== 'en' || typeof s !== 'string' || !CJK.test(s)) return s;
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
    const core = m[2];
    if (Object.prototype.hasOwnProperty.call(EXACT, core)) return m[1] + EXACT[core] + m[3];
    for (const [re, out] of RULES) {
      const g = re.exec(core);
      if (!g) continue;
      const text = typeof out === 'function' ? out(g, t) : out.replace(/\{(\d)\}/g, (_, i) => t(g[Number(i)] || ''));
      if (text == null) continue; // 这条规则认不出里面的内容，换下一条
      return m[1] + text + m[3];
    }
    return s;
  }

  function setLang(next) {
    // 换语言要重新打开页面：还有字没存上（或连不上电脑）时不换，免得丢字
    const S = window.__ink && window.__ink.S, trouble = document.getElementById('trouble');
    if ((S && (S.dirty || S.saveTryAt || S.online === false)) || (trouble && !trouble.hidden)) {
      window.__ink.toast('还有字没存上，等存好了再换语言。', 5000);
      return;
    }
    try { localStorage.setItem(KEY, next); } catch (e) { /* */ }
    const u = new URL(location.href);
    u.searchParams.set('lang', next);
    location.replace(u.toString());
  }

  // 不是界面的话不换：Claude 写在纸上的、长回答卡片里的，确认卡片上的问题和候选读法，文件名和文献标题；
  // 标着 data-lang-keep 的（你在对话里打的话、电脑上的文件夹名、你起的文件夹名、问话卡片上 Claude 写的问题、选项和结果……）
  const CONTENT = '#aiRoot, #tex, #qcBody .opts, .is-name, [data-lang-keep]';
  const CONTENT_OWN = '#qcBody .q'; // 只跳过直接写在里面的字，里面的按钮照常换
  // 本子名、文件夹名是你起的，不换；只有自带的两本、推送本子没改过名时的默认名（「推送」「推送 · 文件夹名」，文件夹名照旧）换
  const NAMES = '#chipName, #nbTitle, .nb-name, .nf-name';
  const BUILT_IN = new Set(['草稿本', 'Claude 推送']);
  const AUTO_NAME = /^推送(?: · .+)?$/;
  function isContent(textNode) {
    const p = textNode.parentElement;
    if (!p) return true;
    if (p.closest(CONTENT) || p.matches(CONTENT_OWN)) return true;
    if (p.closest(NAMES)) { const v = (textNode.nodeValue || '').trim(); return !(BUILT_IN.has(v) || AUTO_NAME.test(v)); }
    return false;
  }

  const ATTRS = ['title', 'aria-label', 'placeholder'];
  function fixNode(n) {
    if (n.nodeType === 3) {
      const v = n.nodeValue;
      if (v && CJK.test(v) && !isContent(n)) { const w = t(v); if (w !== v) n.nodeValue = w; }
    } else if (n.nodeType === 1) {
      for (const a of ATTRS) {
        const v = n.getAttribute && n.getAttribute(a);
        if (v && CJK.test(v)) { const w = t(v); if (w !== v) n.setAttribute(a, w); }
      }
    }
  }
  function fixTree(root) {
    if (!root) return;
    fixNode(root);
    if (root.nodeType !== 1 || root.tagName === 'SCRIPT' || root.tagName === 'STYLE') return;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let n = w.nextNode(); n; n = w.nextNode()) fixNode(n);
  }

  // 抽屉最下面的语言切换（两种语言下都有）
  function addSwitch() {
    const drawer = document.getElementById('drawer');
    if (!drawer || document.getElementById('langRow')) return;
    const row = document.createElement('div');
    row.id = 'langRow';
    row.className = 'dr-row';
    for (const [code, label] of [['zh', '中文'], ['en', 'English']]) {
      const b = document.createElement('button');
      b.textContent = label;
      b.dataset.lang = code;
      if (code === lang) b.classList.add('on');
      b.addEventListener('click', () => { if (code !== lang) setLang(code); });
      row.appendChild(b);
    }
    drawer.appendChild(row);
  }

  function start() {
    addSwitch();
    if (lang !== 'en') return;
    document.documentElement.lang = 'en';
    document.title = t(document.title);
    // 竖着写的两个纸边按钮：英文改成竖排的一行
    const css = document.createElement('style');
    css.textContent = '#extRight, #extLeft { writing-mode: vertical-rl; }';
    document.head.appendChild(css);
    const right = document.getElementById('extRight'), left = document.getElementById('extLeft');
    if (right) right.textContent = '+ Wider';
    if (left) left.textContent = '+ Left';
    fixTree(document.body);
    new MutationObserver((list) => {
      for (const m of list) {
        if (m.type === 'characterData') fixNode(m.target);
        else if (m.type === 'attributes') fixNode(m.target);
        else for (const n of m.addedNodes) fixTree(n);
      }
    }).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  if (lang === 'en') { // 浏览器自带的对话框也过一遍
    for (const name of ['confirm', 'alert', 'prompt']) {
      const native = window[name];
      if (typeof native === 'function') window[name] = function (msg, ...rest) { return native.call(window, t(msg), ...rest); };
    }
  }
  window.InkLang = { lang, t, set: setLang };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
