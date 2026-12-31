/* InkThink 草稿纸前端：书写、记录书写过程、「AI」按钮（把这一页发给 AI）、把 Claude 的回应用手写风格写回页面。
 * 页面坐标：正文区 x 0–1000，页边 x 1000–1380，y 从 0 到页高（草稿纸 1414，书页按 PDF 比例）。 */
'use strict';
(function () {
  const W = 1000, M = 380, TW = W + M, SCRATCH_H = 1414;
  const PAPER_LIMIT = 30000;
  const INK = '#1b1b1b', RED = '#d23c2e', AI = '#2f5fae', ERASED = '#c3c3c3'; // 擦掉的笔迹用浅灰（红色留给「问 Claude」的红笔）
  const ADOPTED = '#1f3d7a'; // 采纳的蓝字：深蓝（纸上的样式、服务器画的图 pages.py 的 ADOPTED 都是这个颜色）
  const inkOf = (st) => (st.c === 'r' ? RED : INK); // 回答过的红笔问题不变淡（2026-11-02：回答收进弹窗，不再挡着，变淡没必要）
  const { readVersion, numberReviewed } = ReadParagraphs;
  const PEN_W = 2.1;
  const TOP_SAFE = 44; // 全屏时屏幕顶端这一条碰了会让 Safari 退出全屏：标签、右下角那一条都不放在这里
  const NOTE_W = M - 44, NOTE_FS = 21, NOTE_LH = 29;
  const noteX = () => S.W + 22; // 书页、推送页的页边批注的位置：页面拉宽后页边跟着往右挪
  // 空白本子里 Claude 的东西自己找空白（阶段 D1，《产品定义》第 3 节；具体的数是用户不在时暂定的）：
  // 短批注最宽 NOTE_MAXW（约 14 个字，按字折行后再按实际字宽收窄），离所指的笔迹 NOTE_GAP，和别的笔迹、蓝字至少隔 NOTE_CLEAR；
  // 往右、下、左、上各最多找出 NOTE_REACH 远，再远就算「周围满了」。几个方向按 SIDE_COST 加价：右边（往右挪不到 40）优先，
  // 再是下面；左边、上面只在右边和下面找出 NOTE_REACH 都放不下时才用。压到「接着往下写的地方」（最后写的那一行、
  // 最底下那一行的下面一行）再加 ZONE_COST：软的——下面那一行被占着时往下再让一行，近处都没有地方才放到那里
  const NOTE_MAXW = 300, NOTE_GAP = 16, NOTE_CLEAR = 8, NOTE_REACH = 260, ZONE_COST = 120;
  const SIDE_COST = { right: 0, below: 40, left: 320, above: 360 };
  const BLOCK_GAP = 30, BLOCK_REACH = 200; // 图、公式、示意图：离所指内容 BLOCK_GAP，往右、往下各最多找出 BLOCK_REACH 远
  // 长回答摊在纸上（2026-11-17 用户定方向，《产品定义》第 2 节「蓝字摊在纸上」；下面的数是用户不在时暂定的）：
  // 按 OPEN_W 宽折行（约 20 个汉字一行，按字收窄），字和短批注一样（NOTE_FS、NOTE_LH）；单独一行的 $$…$$ 按 OPEN_TEX_FS 排成公式。
  // 到的时候自己摊开的：排出来不超过 OPEN_LINES 行高（公式按它的高折算）、最宽的公式不超过 OPEN_W_MAX；用户在卡片上点「摊在纸上」
  // 的放宽到 OPEN_USER_LINES 行。找空的地方和短批注同一个办法（findRoom：先右、再下、再左、再上，不压字和别的蓝字，尽量不占接着
  // 往下写的那一行），每个方向最多找出 OPEN_REACH 远（用户点的放宽到 OPEN_USER_REACH），不出纸、纸也不为它加长加宽
  const OPEN_W = 420, OPEN_W_MAX = 560, OPEN_LINES = 10, OPEN_USER_LINES = 24, OPEN_REACH = 240, OPEN_USER_REACH = 520, OPEN_TEX_FS = 22;
  const OPEN_SIDES = ['right', 'below', 'left', 'above'];
  const ROOM_TYPES = new Set(['note', 'question', 'suggest', 'sketch', 'figure', 'formula']); // 空白本子里自己找空白落下的几种
  // 收成的小蓝点（短批注被后来写的黑笔压到，或到的时候旁边放不下）：半径、外面一圈淡的光晕、离字多远
  const DOT_R = 7, DOT_HALO = 3, DOT_GAP = 8;
  const FONT = '"Xiaolai", "Kaiti SC", STKaiti, KaiTi, "PingFang SC", sans-serif';
  const PALM_MS = 1000; // 笔落下、抬起后这么久里手指轻点不算（多半是手掌）
  // 按钮上的线条图标（24×24，描边用 currentColor）；按钮写 data-icon="名字"，说明写在 aria-label 里（长按看）
  const ICONS = {
    pen: '<path d="M4 20l1.2-4.6L15.6 5a2 2 0 0 1 2.8 0l.6.6a2 2 0 0 1 0 2.8L8.6 18.8z"/><path d="M14 6.6l3.4 3.4"/>',
    eraser: '<path d="M9 20h11"/><path d="M5.2 14.8l8.6-8.6a2 2 0 0 1 2.8 0l2.2 2.2a2 2 0 0 1 0 2.8L11.1 19a2 2 0 0 1-1.4.6H8.4a2 2 0 0 1-1.4-.6l-1.8-1.8a1.6 1.6 0 0 1 0-2.4z"/><path d="M9.4 10.6l4 4"/>',
    lasso: '<ellipse cx="12.5" cy="9.5" rx="8.5" ry="5.8" stroke-dasharray="3 2.6"/><path d="M6.6 14.2c-1 1.5-.6 3.1 1 3.5 1.5.4 1.6 1.9-.2 2.8"/>', // 套索：一个虚线圈拖着一截绳子
    undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    redo: '<path d="M15 14l5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>', // 重做：撤销那个图左右翻过来
    edit: '<path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M13.5 8.5l3 3"/>',
    lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    trash: '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7l1 12.5h9l1-12.5"/><path d="M10 11v5M14 11v5"/>',
    save: '<path d="M12 4v11"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M5 19.5h14"/>',
    rotl: '<path d="M9 4H4v5"/><path d="M4.6 9A8 8 0 1 1 7 18"/>',
    rotr: '<path d="M15 4h5v5"/><path d="M19.4 9A8 8 0 1 0 17 18"/>',
    addv: '<path d="M6 2.5h8.5l4 4v15H6z"/><path d="M14.5 2.5v4h4"/><path d="M12.2 10v7.5M8.5 13.8H16"/>', // 带折角的竖页，加号在中间
    addh: '<path d="M2.5 5.5h15l4 4v9h-19z"/><path d="M17.5 5.5v4h4"/><path d="M12 10.5v6M9 13.5h6"/>',     // 带折角的横页
    single: '<path d="M6 2.5h8.5l4 4v15H6z"/><path d="M14.5 2.5v4h4"/>', // 单页：一张带折角的纸
    cont: '<path d="M3.5 2.5h8l2.5 2.5v6H3.5z"/><path d="M11.5 2.5V5H14"/><path d="M3.5 13h10.5v8.5H3.5z"/><path d="M19 3.5v15.5M16.5 16.5L19 19l2.5-2.5"/>', // 连续：上下两张纸，旁边一个向下的箭头
    folder: '<path d="M3.5 7A1.5 1.5 0 0 1 5 5.5h4.2l2 2.2H19a1.5 1.5 0 0 1 1.5 1.5v8.3A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/>', // 文件夹：带一个小耳朵
    plus: '<path d="M12 5v14M5 12h14"/>', // 文件夹那一行上的「＋」：在这个文件夹里新建本子（2026-11-18）
    copy: '<rect x="8.5" y="8" width="11.5" height="13" rx="1.6"/><path d="M15.5 8V4.6A1.6 1.6 0 0 0 13.9 3H5.6A1.6 1.6 0 0 0 4 4.6v10.3a1.6 1.6 0 0 0 1.6 1.6h2.9"/>', // 复制这一页（2026-11-18）：叠着的两张纸
  };
  const FLOW_GAP = 40, FLOW_MAX = 3, FLOW_KEEP = 4; // 连续阅读：页缝、上下各画几页、缓存留前后几页
  const GROUP_GAP_MS = 1800, GROUP_DIST = 60;
  // 笔迹分组的后两步（2026-11-14）：和服务端 pages.py 同一套判据、同一组常数（名字也一样），改一边要两边一起改；
  // tests/browser/grouping.mjs 拿同一份夹具（tests/fixtures/grouping.json）让两边各分一次、逐组比
  const LINE_PAUSE_MS = 15000; // 同一行接着写：前后两组之间停顿不到这么久
  const LINE_GAP = 0.6;        // 同一行接着写：横向间距不到这么多个字高
  const LINE_RATIO = 2.2;      // 两组的字高相差不到这么多倍（大字旁边的小字不并）
  const TALL = 1.5, LONG = 2.5; // 一组里有高过 TALL 个字高的一笔（括号、竖线）或长过 LONG 个字高的直线（横线、箭头杆）：不当一行字
  const LATE_SMALL = 0.6;      // 回头补的小笔画：一两笔、不超过这么多个字高
  const LATE_NEAR = 0.25;      // 回头补的小笔画：离那组里某一笔不到这么多个字高
  // 分行时紧接着上一笔写的一笔（joinFollowers，2026-12-15）：和服务端 inksheet.py 同名同值（tests/test_coupling.py 两边对）
  const LINE_JOIN_MS = 100;    // 抬笔到落笔不超过这么多毫秒
  const LINE_JOIN_DIST = 0.15; // 起点离上一笔的终点不超过这么多个字高
  const TAP_MS = 450, SLOP = 8; // 手指轻点：不到这么久、挪了不到这么多像素
  // 长回答的圈号（2026-11-13：长回答不上纸，纸上只留圈号，点开是浮出的卡片）：半径、数字字号（页面单位）、离字多远、到达时跳两下用多久
  const BADGE_R = 13, BADGE_FS = 17, BADGE_GAP = 16, HOP_MS = 900;
  // 卡片里的字按这个固定宽度排版（2026-11-14），外面按屏幕整体缩放：换屏幕大小、横竖屏，换行一样，卡片上的红字不错位。
  // 服务端按平板量下的排版画图给 Claude（pages.py 的 CARD_W 是同一个数）
  const CARD_W = 440;
  const CARD_PAN = 24; // 卡片开着时，纸上的一根手指挪过这么多像素才算挪纸、收起卡片（搭着的手掌晃一点不算）
  // 卡片开着时纸上同时有几个触点：两点的间距变了、或中点挪了这么多像素，才算缩放、挪纸，收起卡片。比 CARD_PAN 大：
  // 手掌、手环落下时常被认成两三个点，手放稳的时候这几个点各自滚动；真的两指缩放、挪纸一下子就超过它
  const CARD_PINCH = 40;
  // 试过又去掉的做法（2026-11-16）：手指在卡片里滑过后 1.5 秒内，卡片外的手指一律当手掌、不收卡片。用户在平板上试了说不好：
  // 「如果是希望收起时用手指点卡片外面无法收起可能会怀疑卡顿或者延迟问题」。所以干净的一下轻点任何时候都立刻收起；
  // 挡手掌只靠：几个触点要明确地挪、缩放才算（CARD_PINCH），系统取消的触摸不算轻点，接触面大的不算（PALM_SIZE）
  // 触点的接触面（PointerEvent 的 width、height，CSS 像素）有这么大：像手掌、不像指尖，卡片开着时不算轻点、不算挪纸。只是旁证：
  // 有的浏览器不给（是 1），那时只靠别的几条。2026-11-16 在用户的 iPad 上量过一次（90 个触点）：报的数是约 20.9 的整数倍；
  // 指尖轻点是 41.7，偶尔 62.6，拖动、缩放时最大到 83.5；手掌是 104.3 到 250.4，而且大多被系统取消（pointercancel）。
  // 所以门槛落在 83.5 和 104.3 之间都行，100 不用改。量不出来的：握笔时手掌边偶尔报成一个 62.6、按 65 毫秒就抬起的触点，和指尖轻点一模一样
  const PALM_SIZE = 100;
  // 交上去以后一直没有下一步（插件没取、对话关了、连不上……）：过这么久，「AI」按钮上的进度收回，变回「AI」
  const ROUND_WAIT_MS = 10 * 60 * 1000;
  // 这一页排在不是 Claude 的对话上（Codex、Gemini 这些要 AI 自己调工具来取）这么久还没进对话：提示一次该做什么（见 armQueueHint）
  const QUEUE_HINT_MS = 15 * 1000;
  const OFFER_MS = 8000; // 屏幕上方「AI 生成了某某文件」那一条约 8 秒后自己收起（《产品定义》第 7 节第 5 条）
  // 「画线停住变直」先藏起来（2026-11-16 夜用户试过后定：「可能不够好用，判别不一定准，有误判风险」）：false 时「⋯」菜单和抽屉最下面的
  // 两个开关不在页面上（不占位置），功能关着——不管这台设备以前记没记过开着（store 的 straight）。代码（static/straight.js、hold*）留着，
  // 以后要放出来只把这里改成 true。测试通过 window.__ink.showStraight(true) 在页面里打开来测
  const STRAIGHT_SHOWN = false;
  const NS = 'http://www.w3.org/2000/svg';

  const $ = (s) => document.querySelector(s);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const r1 = (v) => Math.round(v * 10) / 10;
  const f1 = (v) => (Math.round(v * 10) / 10).toString();
  const n1 = (v) => Math.round(v * 10) / 10; // 存进数据的坐标：保留一位小数的数
  const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  // 记在这台设备上的小设置（全屏与否、右下角那一条的位置、上次看到哪一页……）
  const store = {
    get(k, d) { try { const v = localStorage.getItem('inkthink.' + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem('inkthink.' + k, JSON.stringify(v)); } catch (e) { /* 隐私模式 */ } },
  };

  // ------------------------------------------------------------ 访问码与接口

  const params = new URLSearchParams(location.search);
  let CODE = params.get('k') || store.get('k', '');
  const CID = Math.random().toString(36).slice(2, 10); // 这一个页面的编号：服务端据此分辨「同一台设备连着存」和「别处改过」
  let TOKEN = store.get('device', ''); // 配对后只属于这台设备的令牌；有了它就不再用访问码
  if (params.get('k')) store.set('k', CODE);

  // 接口地址的前缀（「出门也能用」，2026-12-13 第四步第一批阶段 2a）：空的是和页面同一个地址（和以前一样）；
  // 页面地址连不上、出门地址连得上时换成出门地址（见 reroute），回到家再换回来。没有 away 时一直是空的，什么都不变
  let API_BASE = '';
  const PROBE_MS = 4000;      // 试一个地址通不通（取 /api/config）最多等这么久（暂定）：页面地址在外面的网络上可能一直挂着不回
  const HOME_TRY_MS = 60000;  // 换到出门地址以后，隔这么久试一次页面地址（回到家）（暂定）
  const inflight = new Set(); // 「出门也能用」开着时在路上的接口请求：换地址时，还挂在旧地址上的掐掉（调用的地方当成连不上，照旧重试）
  const awayCfg = () => (S.cfg ? S.cfg.away : store.get('away', null)) || null;
  // 能换地址：开着「出门也能用」、有出门地址、页面就是从页面地址或出门地址打开的
  const awayOrigins = () => { const a = awayCfg(); return a && a.alt && [a.page, a.alt].includes(location.origin) ? [a.page, a.alt] : null; };
  const baseOf = (origin) => (origin === location.origin ? '' : origin);
  const unreachable = (e) => { const err = new TypeError('连不上电脑'); err.cause = e; return err; };

  // 这台平板选的语言（2026-12-14）：每次请求都带上。服务拼给 AI 的话（交页、重写、卡片的回答、撤回……）按发请求的这台定，
  // 几台平板时不看哪台最后来等事件（server.py App.tablet_said）
  const langHeader = () => {
    const L = window.InkLang && window.InkLang.lang;
    return L === 'en' || L === 'zh' ? { 'X-Lang': L } : {};
  };

  const CONFIRM_ASK = '这里写的是？'; // 确认卡片上 AI 没写问题时服务给的问话（server.py 的 CONFIRM_ASK，两边一字不差）

  async function api(path, opts) {
    const o = Object.assign({}, opts || {});
    o.headers = Object.assign(TOKEN ? { 'X-Device': TOKEN } : { 'X-Access': CODE }, { 'X-Client': CID }, langHeader(), o.headers || {});
    const base = API_BASE, ms = o.timeout;
    delete o.timeout;
    const method = String(o.method || 'GET').toUpperCase();
    // 离线副本开着、已经知道连不上电脑（阶段 2b）：带着的本子从平板上取，别的请求不去碰网络（页面地址在外面的网络上可能一直挂着不回，
    // 每次都要等好几秒）。取事件、取设置、配对照旧上网：靠它们发现连上了
    // 离线新建、还没建到电脑上的本子和页（临时 id、临时键）：不管连没连上都从平板上取（电脑上没有它，按页码取会取到别的页）
    if (method === 'GET' && S.cfg && tempPath(path)) {
      const lr = await localGet(path);
      if (lr) return lr;
      throw unreachable(new Error('offline'));
    }
    if (!S.online && S.cfg && !/^\/api\/(events|config|pair)\b/.test(path) && carryOn()) {
      const lr = method === 'GET' ? await localGet(path) : null;
      if (lr) return lr;
      throw unreachable(new Error('offline'));
    }
    let r;
    if (!awayCfg() && !base) r = await fetch(path, o); // 没开「出门也能用」：和以前一字不差
    else {
      if (base) delete o.keepalive; // 跨源时不用 keepalive：带预检的 keepalive 各家浏览器支持得不一样（没存上的字照旧留在平板上）
      const ctrl = new AbortController(), job = { base, ctrl };
      const timer = ms ? setTimeout(() => ctrl.abort(), ms) : null;
      o.signal = ctrl.signal;
      inflight.add(job);
      try { r = await fetch(base + path, o); } catch (e) {
        // 连不上（网络错、超时、换地址时被掐掉）：先看另一个地址通不通，通了就换过去；这一次照旧算连不上，由调用的地方重试
        await reroute(base);
        // 带着的本子：这一次连不上就用平板上的那份（阶段 2b）
        if (method === 'GET' && S.cfg && carryOn()) { const lr = await localGet(path); if (lr) return lr; }
        throw unreachable(e);
      } finally { clearTimeout(timer); inflight.delete(job); }
    }
    if (r.status === 401) { // 令牌被断开了，或访问码换了：回到输入访问码
      if (TOKEN) { TOKEN = ''; store.set('device', ''); }
      showLocked();
      throw new Error('访问码不对');
    }
    if (!r.ok) {
      let msg = r.statusText, data = null;
      try { data = await r.json(); msg = data.error || msg; } catch (e) { /* 不是 JSON */ }
      const err = new Error(msg);
      err.status = r.status;
      err.data = data; // 服务回的整个 JSON（比如存页时那一页已经不在了：pageGone）
      throw err;
    }
    return r;
  }

  // 试一个地址：取它的 /api/config，PROBE_MS 内回了、而且是同一份数据（dataId 一样）才算通。通了返回那份设置，不通返回 null
  async function probe(origin) {
    const ctrl = new AbortController(), timer = setTimeout(() => ctrl.abort(), PROBE_MS);
    try {
      const r = await fetch(baseOf(origin) + '/api/config', {
        headers: Object.assign(TOKEN ? { 'X-Device': TOKEN } : { 'X-Access': CODE }, { 'X-Client': CID }), signal: ctrl.signal, cache: 'no-store',
      });
      if (!r.ok) return null;
      const d = await r.json();
      return S.cfg && S.cfg.dataId && d.dataId !== S.cfg.dataId ? null : d;
    } catch (e) { return null; } finally { clearTimeout(timer); }
  }

  function setBase(base) {
    if (base === API_BASE) return;
    API_BASE = base;
    FIGS.clear(); // 图按地址取：换了地址重新取
    for (const job of inflight) if (job.base !== base) job.ctrl.abort(); // 挂在旧地址上的请求掐掉
    clearInterval(S.homeTimer);
    S.homeTimer = null;
    const a = awayOrigins();
    // 不在页面地址上：隔一阵（S.homeTry，测试里调短）试一次页面地址，通了就回去
    if (a && base !== baseOf(a[0])) {
      let last = Date.now(), busy = false;
      S.homeTimer = setInterval(async () => {
        const o = awayOrigins();
        if (busy || !o || API_BASE === baseOf(o[0]) || Date.now() - last < S.homeTry) return;
        busy = true;
        try { if (await probe(o[0])) setBase(baseOf(o[0])); } finally { busy = false; last = Date.now(); }
      }, 5000);
    }
  }

  // 现在的地址连不上：两个地址一起试（各等 PROBE_MS），页面地址通就用页面地址（一通就定，不等出门地址：在家时出门地址多半挂着不回），
  // 不通再看出门地址。返回有没有通的。
  // 几处同时连不上时只试一回；别处已经换过地址了就不再试
  let rerouting = null;
  function reroute(failedBase) {
    const a = awayOrigins();
    if (!a) return Promise.resolve(false);
    if (failedBase !== undefined && API_BASE !== failedBase) return Promise.resolve(true);
    if (!rerouting) {
      rerouting = (async () => {
        const tryAway = probe(a[1]), home = await probe(a[0]), away = home ? null : await tryAway;
        const got = home ? [a[0], home] : away ? [a[1], away] : null;
        if (!got) return false;
        setBase(baseOf(got[0]));
        if (S.cfg && got[1].away) S.cfg.away = got[1].away;
        return true;
      })().finally(() => { rerouting = null; });
    }
    return rerouting;
  }

  // ------------------------------------------------------------ 状态

  const S = {
    cfg: null,
    flow: false, flowCache: new Map(), flowGen: 0, // 连续阅读：开关、相邻页的缓存（页号 → {page, img, url, undo}）
    nb: null, idx: 0, pageH: SCRATCH_H, baseH: SCRATCH_H, baseH0: SCRATCH_H, page: null, bgImg: null, bgUrl: null, // baseH0：没转时的底图高度
    W: W, TW: TW, M: M, // 这一页正文区宽度、连页边的总宽度、页边宽度（书页默认不留页边）
    storedH: SCRATCH_H, // 这一页存下来的高度；显示时可能更高（纸填满屏幕），多出来的不写字就不存
    X0: 0, Y0: 0, // 纸的左边、上边（向左、向上扩过就是负数；原来的内容坐标不变）
    // 默认全屏（只有纸）；退出过全屏（要顶栏和左侧工具栏）就记在 bars 里
    collapsed: !store.get('bars', false),
    tool: 'pen',
    fingerDraw: store.get('finger', false),
    straightOn: store.get('straight', true), // 「画线停住变直」开着没有（记在这台设备上，默认开）
    aiVisible: store.get('aiv', true),
    view: { s: 1, tx: 0, ty: 0 }, drawn: null, fitMode: 'width', fitS: 1,
    cur: null, erasing: null,
    lasso: null, sel: null, // 套索：正在画的圈（{pid, kind, pts}）、选中的那几笔（见 lassoClose；拖动中另有 drag）
    undo: [],
    undos: new Map(), // 连续阅读：每页的撤销记录（本子#页 → 记录），离开再远回来也还在；换本子、加删页时清掉
    aiQueue: Promise.resolve(), renderGen: 0,
    dirty: false, saveTimer: null, saving: false,
    replay: null,
    // 与 Claude Code 对话的连接
    sessions: [], defaultTarget: null, // 连着的对话（最近打字的在前）；没绑过对话的本子发往 defaultTarget
    evSeq: 0, online: false,
    folders: [], // 抽屉里的文件夹（只是归类，记在电脑上）：[{id, name, items: [本子 id，按抽屉里的先后], folded?, ordered?}]
    top: null, // 抽屉最外层从上到下的顺序（文件夹的 id 和不在文件夹里的本子的 id 混排，不含草稿本；服务排好，2026-11-18）
    // 「AI」按钮上的进度：mine 是这个页面交出去的投递（编号 → 哪本）；rounds 是每本最近交的那一轮（本子 → {id, stage, t, end}）；
    // roundWait 是一直没有下一步时等多久（测试里调短）；checking 是点了「AI」、还没交出去（防连点交两次）
    // queueHint 是排队多久提示「到那个对话里说一句」（测试里调短）
    mine: new Map(), rounds: new Map(), roundWait: ROUND_WAIT_MS, queueHint: QUEUE_HINT_MS, checking: false,
    // 卡片上「再短点」「展开讲」：redoGot 是重写的回应已经到了的那些投递编号（回应比交出去的回话先到时，「已发送」照样恢复）；askTimer 到点刷新开着的卡片
    redoGot: new Set(), askTimer: null,
    // 顶上的卡片（问话卡片、字迹确认卡片，一个队）：cards 按先后排，队首那张显示；qShown 是填好的那张、qMin 是缩成了小条；
    // qPad 是手写回答那块纸上的笔迹（qInk 是正写着的一笔）；qBusy 是正在交；qGen 防先发的晚回来；confirmInputs 是确认卡片的更正框
    cards: [], qShown: null, qMin: false, qPad: [], qInk: null, qBusy: false, qGen: 0, qDone: new Set(), confirmInputs: [],
    // 书更新后：对比旧版
    compare: false, verHidden: {},
    // 长回答的卡片：开着的是哪一条（card）、刚收起的是哪一条（cardShut，再点同一个圈号是收起）；刚到的圈号（fresh：id → 到达时刻，跳两下）
    card: null, cardShut: null, fresh: new Map(),
    // 卡片上正在写的一笔红字（cardInk）、正在擦（cardErase）、手指正在滑卡片（cardDrag）
    cardInk: null, cardErase: null, cardDrag: null,
    // 连续阅读：正把 Claude 的回复落到屏幕上的相邻页（landing）；Claude 回在别的页、还没落下的页（本子#页）
    landing: false, pendingPages: new Set(),
    // 输入页码的小框里「回到第 N 页」：从别处跳过来之前的那一页（{nb, key}，按页的键记；见 noteJumpBack）
    jumpBack: null,
    // 回答要多长（2026-11-17）：「AI」旁边那个开关选的档（brief 简短 / clear 讲清楚 / full 展开讲），记在这台设备上，默认讲清楚；
    // sizeFrom：小单子是从哪个钮点开的
    size: ['brief', 'clear', 'full'].includes(store.get('size', 'clear')) ? store.get('size', 'clear') : 'clear', sizeFrom: null,
    // 「AI 读到了什么」开着没有（记在这台设备上）；新手引导开着时是 { sig, timer }
    readsOn: store.get('reads', false), guide: null,
    // 新文件提示：待处理的（offers）、见过的（offerKeys：编号@文件时间）、屏幕上方那一条（offerBar：{items, timer}）、那一条几毫秒后收起（offerMs，测试里调短）
    offers: [], offerKeys: new Set(), offerBar: null, offerMs: OFFER_MS, offerBusy: false,
    // 「出门也能用」：换到出门地址后隔多久试一次页面地址（homeTry，测试里调短）、那个定时器（homeTimer）；在等电脑（bootWait，见 init）
    homeTry: HOME_TRY_MS, homeTimer: null, bootWait: false, shellReg: null,
  };

  const stage = $('#stage'), cvBg = $('#bg'), cvInk = $('#ink'), cvLive = $('#live');
  const svg = $('#ai'), aiRoot = $('#aiRoot'), texLayer = $('#tex');
  const aiUnder = $('#aiUnder'), aiUnderRoot = $('#aiUnderRoot');
  const aiRoots = [aiUnderRoot, aiRoot];
  let DPR = 1, VW = 1, VH = 1, stageRect = { left: 0, top: 0, width: 1, height: 1 };
  const measure = document.createElement('canvas').getContext('2d');

  // ------------------------------------------------------------ 视图

  // 舞台在屏幕上的位置：按视口算（和触摸事件的坐标一致），退出全屏后页面被系统滚动过也不错位
  function measureStage() {
    const r = stage.getBoundingClientRect();
    stageRect = { left: r.left, top: r.top, width: stage.clientWidth, height: stage.clientHeight };
  }

  function resize() {
    measureStage();
    VW = Math.max(1, stageRect.width);
    VH = Math.max(1, stageRect.height);
    DPR = window.devicePixelRatio || 1;
    for (const c of [cvBg, cvInk, cvLive]) {
      c.width = Math.round(VW * DPR);
      c.height = Math.round(VH * DPR);
      c.style.width = VW + 'px';
      c.style.height = VH + 'px';
    }
    for (const layer of [aiUnder, svg]) {
      layer.setAttribute('width', VW);
      layer.setAttribute('height', VH);
    }
    if (S.fitMode) fit(S.fitMode); else redrawAll();
    placeVer(); // 右上角的提示条：全屏时和左上角那一排同一行，退出全屏时在顶栏下面
    placeQ(); // 顶上的卡片跟着重新量（转动 iPad、全屏与否）
  }

  const paperW = () => S.TW - S.X0, paperH = () => S.pageH - S.Y0;

  function fit(mode) {
    closeCard(); // 纸面挪了、缩放了：卡片收起
    S.fitMode = mode;
    const pad = S.collapsed ? 0 : 10; // 全屏时纸铺满
    S.pageH = S.storedH;
    const sw = (VW - 2 * pad) / paperW();
    // 纸至少铺到屏幕底（多出来的不写字就不存）。连续阅读时下面接着下一页，只有最后一页这样做（只有一页的空白本子就是最后一页）
    if (mode === 'width' && S.page && (!S.flow || lastPage(S.idx))) S.pageH = Math.max(S.storedH, Math.floor(S.Y0 + (VH - 2 * pad) / sw));
    const sp = Math.min(sw, (VH - 2 * pad) / paperH());
    const s = mode === 'page' ? sp : sw;
    S.fitS = sw;
    const top = S.flow && mode === 'width' ? 0 : Math.max(0, (VH - 2 * pad - paperH() * s) / 2); // 连续阅读：从顶上排起，下一页接在下面
    S.view = { s, tx: (VW - paperW() * s) / 2 - S.X0 * s, ty: pad + top - S.Y0 * s };
    redrawAll();
  }

  const BLANK_KEEP = 0.25; // 空白本子挪纸：屏幕上至少还留这么大一部分（宽、高的几分之几）是已有的纸，别的可以是纸外面的空白
  // 缩放范围：适配宽度的 0.4–8 倍；纸面至少留 60 像素在屏幕里
  function clampView(v) {
    const s = clamp(v.s, S.fitS * 0.4, S.fitS * 8), w = paperW() * s, m = 60;
    const [y0, y1] = S.flow ? flowSpan() : [S.Y0, S.pageH], h = (y1 - y0) * s; // 连续阅读：连同上下已画出的页
    const lim = (t, size, view) => (size + 2 * m <= view ? clamp(t, m, view - size - m) : clamp(t, view - size - m, m));
    // 夹的是纸的左上角在屏幕上的位置
    let px = lim(v.tx + S.X0 * s, w, VW), py = lim(v.ty + y0 * s, h, VH);
    if (blankNb()) {
      // 空白本子：整屏都画成纸（drawBlankBg），纸边看不见，纸跟着字往四边长（growSides、maybeExtend）。所以四边都不按那条看不见的边卡住：
      // 可以一直挪到屏幕上只剩 BLANK_KEEP 那么宽（高）还是原来的纸，露出来的空白上落笔，纸就长过去，又能接着挪。
      // （2026-11-18 用户放大很多倍写字时：「无法向右拖动…即使看起来右侧完全有空间」——原来和书页一样，纸边最多离屏幕边 60 像素。）
      // 往下（2026-11-19 用户：「现在又出现的下滑受限的问题」）：原来往下照旧按纸底卡（纸底不高过离屏幕底 60 像素）。纸往上长过以后，
      // 适配宽度时「纸至少铺到屏幕底」多不出白纸，放大了写最后一行，那一行最多只能挪到屏幕最下面一条，还被底栏挡着。
      // 改成和另外三边一样；连续阅读时下面还接着别的页就照旧（挪下去看到的是下一页）
      const kx = VW * BLANK_KEEP, ky = VH * BLANK_KEEP, raw = v.ty + y0 * s;
      const up = !S.flow || S.idx === 0, down = !S.flow || lastPage(S.idx); // 上面、下面没有接着别的页
      px = clamp(v.tx + S.X0 * s, Math.min(px, kx - w), Math.max(px, VW - kx));
      py = clamp(raw, down ? Math.min(py, ky - h) : py, up ? Math.max(py, VH - ky) : py);
    }
    return { s, tx: px - S.X0 * s, ty: py - y0 * s };
  }

  // 事件的屏幕坐标（横竖屏交给 iPad 自己转：界面内旋转跟不上系统的滚动、键盘和随手写，已去掉）
  function ptOf(e) {
    return [e.clientX, e.clientY];
  }

  function toWorld(cx, cy) {
    const v = S.view;
    return [(cx - stageRect.left - v.tx) / v.s, (cy - stageRect.top - v.ty) / v.s];
  }

  function setT(ctx) {
    const v = S.view;
    ctx.setTransform(DPR * v.s, 0, 0, DPR * v.s, DPR * v.tx, DPR * v.ty);
  }

  function visiblePageWindow(x, y) {
    const [left, top] = toWorld(stageRect.left, stageRect.top);
    const [right, bottom] = toWorld(stageRect.left + VW, stageRect.top + VH);
    // 空白纸允许在纸边外落笔；那一侧会随这一笔长出去。连续阅读时先切换到笔落下的那一页。
    const blank = blankNb();
    const clip = [blank && x < S.X0 ? left : Math.max(left, S.X0),
      blank && y < S.Y0 ? top : Math.max(top, S.Y0),
      blank && x > S.TW ? right : Math.min(right, S.TW),
      blank && y > S.pageH ? bottom : Math.min(bottom, S.pageH)];
    return { clip, s: S.view.s };
  }

  function redrawAll() {
    for (const c of [cvBg, cvInk, cvLive]) c.style.transform = '';
    drawBg();
    drawInk();
    drawLive();
    setAiTransform();
    drawNeighborBadges();
    drawNeighborReads();
    S.drawn = Object.assign({}, S.view);
  }

  // 手势进行中只挪动画布（CSS 变换），松手后再重画
  function previewView() {
    const d = S.drawn || S.view, v = S.view, k = v.s / d.s;
    const t = `translate(${v.tx - d.tx * k}px, ${v.ty - d.ty * k}px) scale(${k})`;
    for (const c of [cvBg, cvInk, cvLive]) c.style.transform = t;
    setAiTransform();
  }

  function setAiTransform() {
    const v = S.view;
    for (const root of aiRoots) root.setAttribute('transform', `matrix(${v.s} 0 0 ${v.s} ${v.tx} ${v.ty})`);
    texLayer.style.transform = `matrix(${v.s}, 0, 0, ${v.s}, ${v.tx}, ${v.ty})`; // 公式那层跟着一起缩放
    placeEdgeTabs();
  }

  // 纸的四边各一个小标签：点一下加长 / 加宽 / 向上 / 向左；放在看得见的那段边的中间。
  // 只有书页、推送页有：空白本子的纸跟着字自己长，不要这四个按钮（《产品定义》第 2 节，阶段 D1 去掉）
  function placeEdgeTabs() {
    const d = $('#extDown'), r = $('#extRight'), u = $('#extUp'), l = $('#extLeft'), v = S.view;
    if (!S.page || S.replay || blankNb()) { d.hidden = r.hidden = u.hidden = l.hidden = true; return; }
    const left = v.tx + S.X0 * v.s, right = v.tx + S.TW * v.s, top = v.ty + S.Y0 * v.s, bottom = v.ty + S.pageH * v.s;
    const midX = (clamp(left, 0, VW) + clamp(right, 0, VW)) / 2, midY = (clamp(top, 0, VH) + clamp(bottom, 0, VH)) / 2;
    d.hidden = bottom < 0 || bottom > VH || right < 0 || left > VW;
    r.hidden = right < 0 || right > VW || bottom < 0 || top > VH;
    // 纸边外面放不下（比如适配宽度时纸贴着屏幕边）：放到纸边里面
    if (!d.hidden) {
      const y = bottom + 6 + d.offsetHeight > VH - 2 ? bottom - d.offsetHeight - 4 : bottom + 6;
      d.style.left = `${midX - d.offsetWidth / 2}px`;
      d.style.top = `${y}px`;
    }
    if (!r.hidden) {
      const x = right + 6 + r.offsetWidth > VW - 2 ? right - r.offsetWidth - 4 : right + 6;
      r.style.left = `${x}px`;
      r.style.top = `${midY - r.offsetHeight / 2}px`;
    }
    u.hidden = top < 0 || top > VH || right < 0 || left > VW;
    l.hidden = left < 0 || left > VW || bottom < 0 || top > VH;
    if (!u.hidden) {
      const safe = S.collapsed ? TOP_SAFE : 2; // 全屏时屏幕最顶端归 Safari，标签别放在那儿
      const y = top - 6 - u.offsetHeight < safe ? Math.max(top + 4, safe) : top - 6 - u.offsetHeight;
      u.style.left = `${midX - u.offsetWidth / 2}px`;
      u.style.top = `${y}px`;
    }
    if (!l.hidden) {
      const x = left - 6 - l.offsetWidth < 2 ? left + 4 : left - 6 - l.offsetWidth;
      l.style.left = `${x}px`;
      l.style.top = `${midY - l.offsetHeight / 2}px`;
    }
    for (const t of [d, r, u, l]) dodgeTools(t);
  }

  // 纸边的按钮碰上了全屏时右下角那一条（2026-11-15 修的：书页的「＋ 加长」原来被它压住一半）：挪到那一条的左边，左边放不下就挪到它上面
  function dodgeTools(t) {
    const bar = $('#tools');
    if (t.hidden || !S.collapsed || !bar.offsetWidth) return;
    const r = bar.getBoundingClientRect(), x = parseFloat(t.style.left) + stageRect.left, y = parseFloat(t.style.top) + stageRect.top, w = t.offsetWidth, h = t.offsetHeight;
    if (x > r.right + 6 || x + w < r.left - 6 || y > r.bottom + 6 || y + h < r.top - 6) return;
    if (r.left - 10 - w >= stageRect.left + 4) t.style.left = `${r.left - 10 - w - stageRect.left}px`;
    else t.style.top = `${r.top - 10 - h - stageRect.top}px`;
  }

  // ------------------------------------------------------------ 绘制

  function paintPaper(ctx, opts, img = S.bgImg) {
    paintSheet(ctx, { X0: S.X0, Y0: S.Y0, W: S.W, M: S.M, TW: S.TW, pageH: S.pageH, baseH: S.baseH, baseH0: S.baseH0,
      rot: (S.page && S.page.rot) || 0, blank: blankNb() }, img, opts);
  }

  // 一张纸：白底、页边、底图（转过的照转）、点阵；G 见 geomOf。
  // 空白本子（G.blank，阶段 D1）：到处都是纸，没有页边那一栏的底色和分隔线，点阵铺满整张纸（右边原来那一栏也有）
  function paintSheet(ctx, G, img, opts) {
    const pw = G.TW - G.X0, ph = G.pageH - G.Y0;
    ctx.fillStyle = '#fff';
    ctx.fillRect(G.X0, G.Y0, pw, ph);
    if (G.blank) {
      if (opts && opts.grid) paintGrid(ctx, G.X0, G.TW, G.Y0, G.pageH, 0);
      return;
    }
    ctx.fillStyle = '#faf8f3';
    if (G.M) ctx.fillRect(G.W, G.Y0, G.M, ph);
    if (img) {
      ctx.save();
      ctx.transform(...Turn.between(0, G.rot || 0, G.baseH0)); // 没转的底图画进转后的位置
      ctx.drawImage(img, 0, 0, W, G.baseH0 || G.pageH);
      ctx.restore();
    }
    if (opts && opts.grid) {
      // 点阵：书页、推送页的底图以外（向左、向上扩出来和加长出来的白纸）也有
      ctx.fillStyle = '#d8d3c8';
      const bh = img ? G.baseH : -Infinity;
      for (let y = Math.ceil(G.Y0 / 40) * 40 || 40; y < G.pageH; y += 40) {
        for (let x = Math.ceil(G.X0 / 40) * 40 || 40; x < G.W; x += 40) {
          if (y > 0 && y < bh && x > 0 && x < W) continue;
          ctx.fillRect(x - 0.9, y - 0.9, 1.8, 1.8);
        }
      }
    }
    if (!G.M) return;
    ctx.strokeStyle = '#e3dccd';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(G.W, G.Y0);
    ctx.lineTo(G.W, G.pageH);
    ctx.stroke();
  }

  // 页缝里的页码是画在画布上的，i18n.js 换不到，这里自己过一遍对照表
  const pageLabel = (i) => (window.InkLang ? window.InkLang.t(`第 ${i + 1} 页`) : `第 ${i + 1} 页`);

  // 点阵：x 是 40 的倍数，y 是 D 加 40 的倍数（D：连续阅读时那一页挪下来多少，点阵跟着那一页走，换当前页时不跳）
  function paintGrid(ctx, x0, x1, y0, y1, D) {
    ctx.fillStyle = '#d8d3c8';
    for (let y = Math.ceil((y0 - D) / 40) * 40 + D; y < y1; y += 40) {
      for (let x = Math.ceil(x0 / 40) * 40; x < x1; x += 40) ctx.fillRect(x - 0.9, y - 0.9, 1.8, 1.8);
    }
  }

  // 屏幕在页面坐标里的范围 [x0, y0, x1, y1]
  function viewRect() {
    const v = S.view;
    return [-v.tx / v.s, -v.ty / v.s, (VW - v.tx) / v.s, (VH - v.ty) / v.s];
  }

  // 空白本子（阶段 D1，《产品定义》第 2 节）：到处看起来都是纸——整个屏幕同一种白底和点阵，没有纸边、页边那一栏和外面的灰底。
  // 纸的大小（跟着字长、往写的方向长）和数据照旧，只是看不出边。连续阅读时页和页之间只画一条淡虚线，线的左端写小号的页码；
  // 点阵在每一页里按那一页的坐标排（第一页的上面、最后画出来那页的下面接着它排），翻到下一页当前页换了，点阵不跳
  function drawBlankBg(ctx, strip) {
    const [vx0, vy0, vx1, vy1] = viewRect(), s = S.view.s;
    const bands = [{ D: 0, i: S.idx, top: S.Y0, bottom: S.pageH }].concat(strip.map((n) => ({ D: n.D, i: n.i, top: n.D + n.G.Y0, bottom: n.D + n.G.pageH })))
      .sort((a, b) => a.top - b.top);
    bands.forEach((b, k) => {
      const y0 = k === 0 ? vy0 : b.top, y1 = k === bands.length - 1 ? vy1 : b.bottom;
      if (y1 > vy0 && y0 < vy1) paintGrid(ctx, vx0, vx1, Math.max(y0, vy0), Math.min(y1, vy1), b.D);
    });
    for (const n of strip) paintNeighbor(ctx, n);
    if (!S.flow) return;
    ctx.save();
    const fs = 12 / s;
    ctx.font = `${fs}px -apple-system, "PingFang SC", sans-serif`;
    ctx.textBaseline = 'middle';
    for (const b of bands) {
      if (b.i <= 0) continue;
      const y = b.top - FLOW_GAP / 2, label = pageLabel(b.i), x = vx0 + 12 / s, lw = ctx.measureText(label).width;
      if (y < vy0 - 20 / s || y > vy1 + 20 / s) continue;
      ctx.fillStyle = '#a59f93';
      ctx.fillText(label, x, y);
      ctx.strokeStyle = '#cfc8ba';
      ctx.lineWidth = 1 / s;
      ctx.setLineDash([6 / s, 6 / s]);
      ctx.beginPath();
      ctx.moveTo(x + lw + 8 / s, y);
      ctx.lineTo(vx1, y);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.restore();
  }

  function drawBg() {
    const ctx = cvBg.getContext('2d'), blank = blankNb();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = blank ? '#fff' : '#e8e5df';
    ctx.fillRect(0, 0, cvBg.width, cvBg.height);
    if (!S.page) return;
    setT(ctx);
    const strip = flowStrip();
    if (blank) { drawBlankBg(ctx, strip); return; }
    for (const n of strip) paintNeighbor(ctx, n);
    ctx.save();
    ctx.shadowColor = 'rgba(0,0,0,.16)';
    ctx.shadowBlur = 10 * DPR;
    ctx.fillStyle = '#fff';
    ctx.fillRect(S.X0, S.Y0, paperW(), paperH());
    ctx.restore();
    paintPaper(ctx, { grid: true });
    if (S.flow) { // 页缝里的页码（写在每页的上面，靠左：中间是「＋ 向上加长」「＋ 加长」）
      ctx.fillStyle = '#9a9488';
      ctx.font = '20px -apple-system, "PingFang SC", sans-serif';
      const tops = [[S.idx, S.Y0]].concat(strip.map((n) => [n.i, n.D + n.G.Y0]));
      for (const [i, top] of tops) if (i > 0) ctx.fillText(pageLabel(i), 16, top - FLOW_GAP / 2 + 7);
    }
  }

  // 连续阅读：相邻的一页画在底图画布上（纸、底图、笔迹、AI 的批注），整体下移 D。
  // 长回答的圈号不画在这里：和当前页的一样画在批注层上（drawNeighborBadges），点得到、到达时会跳
  function paintNeighbor(ctx, n) {
    const G = n.G, pg = n.ent.page;
    ctx.save();
    ctx.translate(0, n.D);
    if (!G.blank) { // 空白本子：纸和点阵已经铺满了（drawBlankBg），这里只画字和批注
      ctx.save();
      ctx.shadowColor = 'rgba(0,0,0,.16)';
      ctx.shadowBlur = 10 * DPR;
      ctx.fillStyle = '#fff';
      ctx.fillRect(G.X0, G.Y0, G.TW - G.X0, G.pageH - G.Y0);
      ctx.restore();
      paintSheet(ctx, G, n.ent.img, { grid: true });
    }
    const items = S.aiVisible ? canvasAiItems(pg) : [];
    paintFigures(ctx, items);
    for (const st of inkStrokes(pg)) if (!st.erasedAt) drawStroke(ctx, st, inkOf(st));
    paintAiForModel(ctx, items, false);
    ctx.restore();
  }

  // 连续阅读：已经取来的相邻页，由近到远；D 加到那一页的坐标上就是当前页的坐标。往上、往下各铺够一屏半就停
  function flowStrip() {
    const out = [];
    if (!S.flow || !S.page || !S.nb) return out;
    const reach = 1.5 * VH / S.view.s;
    let top = S.pageH + FLOW_GAP;
    for (let i = S.idx + 1; i < S.nb.pages && i <= S.idx + FLOW_MAX && top - S.pageH < reach; i++) {
      const ent = S.flowCache.get(i);
      if (!ent) break;
      const G = geomOf(ent.page, i), D = top - G.Y0;
      out.push({ i, D, G, ent });
      top = D + G.pageH + FLOW_GAP;
    }
    let bottom = S.Y0 - FLOW_GAP;
    for (let i = S.idx - 1; i >= 0 && i >= S.idx - FLOW_MAX && S.Y0 - bottom < reach; i--) {
      const ent = S.flowCache.get(i);
      if (!ent) break;
      const G = geomOf(ent.page, i), D = bottom - G.pageH;
      out.push({ i, D, G, ent });
      bottom = D + G.Y0 - FLOW_GAP;
    }
    return out;
  }

  // 连续阅读时能拖到的上下范围（当前页的坐标）：连同已经画出来的相邻页
  function flowSpan() {
    let y0 = S.Y0, y1 = S.pageH;
    for (const n of flowStrip()) { y0 = Math.min(y0, n.D + n.G.Y0); y1 = Math.max(y1, n.D + n.G.pageH); }
    return [y0, y1];
  }

  // 连续阅读：把前后几页的页面数据和底图取来（铺够一屏半、最多各 FLOW_MAX 页），远的放掉
  async function ensureNeighbors() {
    if (!S.flow || !S.nb || !S.page) return;
    const nb = S.nb, idx = S.idx, gen = S.flowGen, reach = 1.5 * VH / S.view.s, want = [];
    const height = (i) => {
      const e = S.flowCache.get(i);
      if (!e) return nb.sizes?.[i]?.h || SCRATCH_H;
      const G = geomOf(e.page, i);
      return G.blank ? G.pageH - G.Y0 : G.pageH;
    };
    for (let i = idx + 1, acc = 0; i < nb.pages && i <= idx + FLOW_MAX && acc < reach; i++) { want.push(i); acc += height(i) + FLOW_GAP; }
    for (let i = idx - 1, acc = 0; i >= 0 && i >= idx - FLOW_MAX && acc < reach; i--) { want.push(i); acc += height(i) + FLOW_GAP; }
    for (const [i, e] of S.flowCache) if (Math.abs(i - idx) > FLOW_KEEP) { rememberAnswers(i, e.page); if (e.url) URL.revokeObjectURL(e.url); S.flowCache.delete(i); }
    const missing = want.filter((i) => !S.flowCache.has(i));
    if (!missing.length) return;
    await Promise.all(missing.map(async (i) => {
      let page, bg = null;
      try {
        const k = jobKey(nb.id, keyAt(nb, i), i, nbGen(nb)), job = pendingSaves.get(k);
        [page, bg] = await Promise.all([job ? pageFromQueue(job) : fetchPage(nb, i), fetchBg(nb, i).catch(() => null)]);
        // 等底图时补存可能遇上冲突，那时这页还没进缓存：取电脑上最后留下的版本。
        if (job?.recovered && !pendingSaves.has(k)) page = await fetchPage(nb, i);
      } catch (e) { if (bg) URL.revokeObjectURL(bg.url); return; }
      if (S.flowGen !== gen || S.nb !== nb || S.flowCache.has(i) || i === S.idx) { if (bg) URL.revokeObjectURL(bg.url); return; }
      S.flowCache.set(i, { page, img: bg && bg.img, url: bg && bg.url, undo: [] });
      if (blankNb()) repairMarkCaptions(page, geomOf(page, i));
    }));
    if (S.flowGen === gen && S.nb === nb) { redrawAll(); landSoon(); } // 新画出来的相邻页上有 Claude 还没落下的回复：落下
  }

  // 清空相邻页的缓存：换本子、加删页、开关连续阅读时
  function flowReset() {
    for (const e of S.flowCache.values()) if (e.url) URL.revokeObjectURL(e.url);
    S.flowCache.clear();
    S.undos.clear(); // 页号可能变了：各页另存的撤销记录也作废（当前页的还在 S.undo 里）
    S.flowGen++;
  }

  // 连续阅读：把相邻的第 i 页换成当前页。用缓存的数据，马上能写；视图跟着平移 D，屏幕上一点不动
  function activate(i, ent, D) {
    if (S.replay || S.compare) return false;
    queueSave();
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(saveTick, 300);
    rememberAnswers(S.idx, S.page); // 卡片的上一条、下一条跨页：这一页上有几条回答记下（answersAt）
    S.flowCache.set(S.idx, { page: S.page, img: S.bgImg, url: S.bgUrl, undo: S.undo });
    S.undos.set(pageKey(), S.undo);
    S.flowCache.delete(i);
    S.idx = i;
    S.page = ent.page;
    S.bgImg = ent.img;
    S.bgUrl = ent.url;
    S.undo = S.undos.get(pageKey()) || ent.undo || [];
    if (!S.landing) closeCard(); // 把 Claude 的回复落到相邻页时换过去又换回来，屏幕不动，开着的卡片留着
    S.baseH0 = S.nb.sizes && S.nb.sizes[i] ? S.nb.sizes[i].h : SCRATCH_H;
    layoutPage();
    S.view = Object.assign({}, S.view, { ty: S.view.ty + D * S.view.s });
    showPage();
    redrawAll();
    return true;
  }

  // 连续阅读：拖动、滚动停下时，屏幕中线落在哪一页（页缝算上一页），就把哪一页换成当前页
  function flowCheck() {
    if (!S.flow || !S.page || S.replay || S.compare) return false;
    const cy = (VH / 2 - S.view.ty) / S.view.s;
    if (cy >= S.Y0 && cy <= S.pageH + FLOW_GAP) return false;
    const n = flowStrip().find((m) => cy >= m.D + m.G.Y0 && cy <= m.D + m.G.pageH + FLOW_GAP);
    return n ? activate(n.i, n.ent, n.D) : false;
  }

  // 抽屉最上面两组开关各自选着哪个；全屏时左上角本子名旁边的翻页：这本不止一页就有（连续时也有）；
  // 「单页 / 连续」一对图标（左上角和顶栏上各一对）和抽屉里那组开关同一个状态，当前的那个加框；只有一页的本子没有这一对，
  // 加页加到两页就出来、删回一页就收起；加页图标（左上角和顶栏上各一个）每本都有（抽屉里的加页哪本都能用）
  function updateSegs() {
    const mark = (id, v) => document.querySelectorAll(id + ' button').forEach((b) => b.classList.toggle('on', b.dataset.v === v));
    for (const id of ['#segFlow', '#chipPair', '#barPair']) mark(id, S.flow ? 'flow' : 'single');
    mark('#segFit', S.fitMode || ''); // 自己缩放、挪动过以后两个都不选
    const nav = Boolean(S.nb) && S.nb.pages > 1;
    $('#chipPrev').hidden = $('#chipNext').hidden = !nav;
    if (nav) { $('#chipPrev').disabled = S.idx <= 0; $('#chipNext').disabled = S.idx >= S.nb.pages - 1; }
    $('#chipPair').hidden = $('#barPair').hidden = !nav;
    $('#chipAdd').hidden = $('#barAdd').hidden = !S.nb;
  }

  async function toggleFlow() {
    if (!S.nb || !S.page) return;
    S.flow = !S.flow;
    S.nb.flow = S.flow;
    updateSegs();
    flowReset();
    api('/api/notebook/setting', { method: 'POST', body: JSON.stringify({ nb: S.nb.id, key: 'flow', value: S.flow }),
      headers: { 'Content-Type': 'application/json' } }).catch(() => {});
    layoutPage();
    fit(S.fitMode || 'width');
    toast(S.flow ? '连续阅读：上下页接在一起，滚到哪页写哪页' : '单页：一页一页翻', 2200);
    await ensureNeighbors();
  }

  // 平板上显示的笔迹（2026-11-14，阶段 D1）：用户在试写页上选定的笔触（static/brush.js：线条顺、够黑、收笔略尖），
  // 新旧笔迹、相邻页、书写回放都用它；笔迹数据不动。done 为 false 是还没写完的一笔（笔尖处先不收尖，抬笔那一刻才收）；
  // n 只画前 n 个点（书写回放写到一半）
  function drawStroke(ctx, st, color, done = true, n) {
    Brush.draw(ctx, n === undefined ? st.pts : st.pts.slice(0, n), st.w, color, done);
  }

  // 发给 Claude 的图（renderForAI）照旧用原来的画法（《产品定义》：发给 Claude 的图画法不变）：一小段一小段直线，粗细只随轻重变
  const penWidth = (st, p) => st.w * (0.45 + 0.9 * (p || 0.5));
  function drawStrokeForAI(ctx, st, color) {
    const p = st.pts;
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    if (p.length === 1) {
      ctx.beginPath();
      ctx.arc(p[0][0], p[0][1], penWidth(st, p[0][2]) / 2, 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    for (let i = 1; i < p.length; i++) {
      const a = p[i - 1], b = p[i];
      ctx.lineWidth = penWidth(st, (a[2] + b[2]) / 2);
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.stroke();
    }
  }

  function drawInk() {
    const ctx = cvInk.getContext('2d');
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, cvInk.width, cvInk.height);
    if (!S.page) return;
    setT(ctx);
    if (S.replay) { // 回放中：已经写完的那几笔（正写着的在上面那层，drawLive）
      for (const a of S.replay.shown) if (a.done >= a.s.pts.length) drawStroke(ctx, a.s, inkOf(a.s));
      return;
    }
    const held = lassoHeld(); // 套索正拖着的那几笔：画在上面那层（drawLasso），这层先不画
    for (const st of inkStrokes()) if (!st.erasedAt && !(held && held.has(st.id))) drawStroke(ctx, st, inkOf(st));
  }

  function drawLive() {
    const ctx = cvLive.getContext('2d');
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, cvLive.width, cvLive.height);
    setT(ctx);
    if (S.cur) drawStroke(ctx, S.cur._sl && S.cur._sl.on ? { w: S.cur.w, pts: Straight.straighten(S.cur.pts, S.cur._sl.tip) } : S.cur, inkOf(S.cur), false); // 停住变直了的：画那条直线
    if (S.replay) for (const a of S.replay.active) drawStroke(ctx, a.s, inkOf(a.s), false, a.done);
    if (S.erasing && S.erasing.at) {
      ctx.strokeStyle = 'rgba(0,0,0,.35)';
      ctx.lineWidth = 1 / S.view.s;
      ctx.beginPath();
      ctx.arc(S.erasing.at[0], S.erasing.at[1], S.erasing.r, 0, Math.PI * 2);
      ctx.stroke();
    }
    if (!S.replay) drawLasso(ctx);
  }

  // ------------------------------------------------------------ 笔迹数据

  function strokeT1(st) { return st.t0 + (st.pts.length ? st.pts[st.pts.length - 1][3] : 0); }

  function strokeBox(st) {
    if (st._box) return st._box;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const p of st.pts) {
      if (p[0] < x0) x0 = p[0];
      if (p[1] < y0) y0 = p[1];
      if (p[0] > x1) x1 = p[0];
      if (p[1] > y1) y1 = p[1];
    }
    const h = st.w ?? PEN_W;
    st._box = [x0 - h, y0 - h, x1 + h, y1 + h];
    return st._box;
  }

  function boxDist(a, b) {
    const dx = Math.max(0, a[0] - b[2], b[0] - a[2]);
    const dy = Math.max(0, a[1] - b[3], b[1] - a[3]);
    return Math.hypot(dx, dy);
  }

  const unionBox = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];

  // 分组第一步（原来的规则，pages._by_time）：按落笔先后，同色、和上一组相隔不到 GROUP_GAP_MS、相距不到 GROUP_DIST 的笔接进上一组
  function groupsByTime(strokes) {
    const ss = strokes.filter((s) => s.pts.length).slice().sort((a, b) => a.t0 - b.t0);
    const groups = [];
    let g = null;
    for (const s of ss) {
      const bb = strokeBox(s), t1 = strokeT1(s);
      if (g && (s.c || '') === g.c && s.t0 - g.t1 < GROUP_GAP_MS && boxDist(bb, g.bbox) < GROUP_DIST) {
        g.bbox = unionBox(g.bbox, bb);
        g.t1 = Math.max(g.t1, t1);
        g.strokes.push(s);
      } else {
        g = { t0: s.t0, t1, bbox: bb.slice(), strokes: [s], c: s.c || '' };
        groups.push(g);
      }
    }
    for (const gr of groups) gr.tw = gr.t1; // 这组「写」完的时刻；回头补的笔画不算（书写过程按它说停顿和写了多久）
    return groups;
  }

  // 一组笔迹的字高（pages.char_h）：较高那几笔（第 75 百分位）的高度 ×1.3。不到 3 笔说不准，返回 null
  function charH(strokes) {
    if (strokes.length < 3) return null;
    const hs = strokes.map((s) => strokeBox(s)[3] - strokeBox(s)[1]).sort((a, b) => a - b);
    return Math.max(8, hs[Math.floor(hs.length * 0.75)]) * 1.3;
  }

  // 这一笔差不多是直的（pages._straight）：走过的路不到外框对角线的 1.25 倍
  function straightStroke(s) {
    const p = s.pts, b = strokeBox(s);
    let len = 0;
    for (let i = 1; i < p.length; i++) len += Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]);
    return len <= 1.25 * Math.hypot(b[2] - b[0], b[3] - b[1]);
  }

  function isLongBar(b, ch) {
    const width = b[2] - b[0];
    return width >= 4 * ch && width >= 6 * (b[3] - b[1]);
  }

  function outsideMark(i, strokes, boxes, ch) {
    const s = strokes[i], b = boxes[i], p = s.pts[0], q = s.pts[s.pts.length - 1];
    const dx = q[0] - p[0], dy = q[1] - p[1], w = b[2] - b[0], h = b[3] - b[1];
    const bar = w >= 1.7 * ch && w >= 6 * h && Math.abs(dx) >= .8 * w;
    const leader = h >= 2.5 * ch && Math.abs(dy) >= .85 * h;
    // 一笔连写的长单词也又宽又扁，但它上上下下走的路远比宽度长；横线、波浪线走的路和宽度差不多（和 pages.py 同一条）
    let travel = 0;
    for (let k = 1; k < s.pts.length; k++) travel += Math.hypot(s.pts[k][0] - s.pts[k - 1][0], s.pts[k][1] - s.pts[k - 1][1]);
    const longBar = isLongBar(b, ch) && travel <= 1.5 * w;
    if (!(longBar || bar || leader)) return false;
    const others = boxes.filter((a, k) => k !== i && !(longBar && isLongBar(a, ch)));
    if (longBar || bar) {
      // Other bars provide neither a text-height sample nor a denominator.
      if (longBar && others.length < 3) return false;
      const over = others.filter((a) => a[2] >= b[0] && a[0] <= b[2]);
      if (longBar) {
        if (!over.some((a) => a[1] >= b[3])) return true;
        if (over.some((a) => a[3] <= b[1])) return false;
        // Ignore a radical hook centered outside the span. Count text straddling the line at its tip.
        return over.some((a) => {
          const cx = (a[0] + a[2]) / 2;
          return a[1] < b[3] && b[0] <= cx && cx <= b[2];
        });
      }
      // A shorter underline must sit close to, and span, the text above it.
      const above = over.filter((a) => a[3] <= b[1]);
      if (!above.some((a) => a[3] - a[1] >= .45 * ch)) return false;
      const A = above.reduce(unionBox);
      if (Math.min(b[2], A[2]) - Math.max(b[0], A[0]) < ch || b[1] - A[3] > .65 * ch) return false;
      let travelX = 0;
      for (let j = 1; j < s.pts.length; j++) travelX += Math.abs(s.pts[j][0] - s.pts[j - 1][0]);
      if (travelX > 1.15 * w) return false;
      if (above.length === over.length) return true;
      // 上下都有笔先保护分式，看是不是先写完上行、画线、再另起一整行。
      const before = boxes.slice(0, i), after = boxes.slice(i + 1);
      if (!before.length || !after.length || !before.every((a) => a[3] <= b[1]) || !after.every((a) => a[1] > b[3])) return false;
      const B = after.reduce(unionBox);
      if (B[1] - b[3] > ch || B[2] > b[2] + ch || B[0] < b[0] - ch) return true;
      // 两行都在线内时，长线要贴紧上行、下面留出行距，两行还要齐头且都铺满线。
      return w >= LONG * ch && b[1] - A[3] <= .2 * ch && B[1] - b[3] >= .5 * ch
        && Math.abs(A[0] - B[0]) <= .35 * ch && Math.min(A[2] - A[0], B[2] - B[0]) >= .8 * w;
    }
    // 引线贴着字框侧边，向外伸出至少一个字高；弯括号和折钩会偏离首尾连线。
    const A = others.reduce(unionBox);
    if (A[3] - A[1] > 1.6 * ch || Math.min(A[3], b[3]) < Math.max(A[1], b[1])
        || Math.max(A[1] - b[1], b[3] - A[3]) < ch || (b[0] < A[2] - .15 * ch && b[2] > A[0] + .15 * ch)
        || boxDist(b, A) > ch) return false;
    const tolerance = .08 * ch * Math.hypot(dx, dy);
    return straightStroke(s) && s.pts.every((v) => Math.abs(dx * (v[1] - p[1]) - dy * (v[0] - p[0])) <= tolerance);
  }

  function markIndices(ss, boxes) {
    const heights = boxes.map((b) => b[3] - b[1]).sort((a, b) => a - b);
    // 字高按 charH 的分位数，扣掉正在判断的那一笔，免得高引线把自己算成字。
    const k = Math.floor((ss.length - 1) * .75), marks = new Set();
    for (let i = 0; i < boxes.length; i++) {
      const b = boxes[i], ch = 1.3 * Math.max(8, heights[k + Number(b[3] - b[1] <= heights[k])]);
      if (outsideMark(i, ss, boxes, ch)) marks.add(i);
    }
    return marks;
  }

  function splitMarks(g) {
    const ss = g.strokes;
    if (ss.length < 4) return [g];
    const boxes = ss.map(strokeBox), marks = markIndices(ss, boxes);
    if (!marks.size) return [g];
    // 先认出的记号别再撑大字框，例如比字行更宽的下划线会遮住侧边的引线。
    let remaining = ss.map((_, i) => i).filter((i) => !marks.has(i));
    while (remaining.length >= 4) {
      const found = markIndices(remaining.map((i) => ss[i]), remaining.map((i) => boxes[i]));
      if (!found.size) break;
      for (const j of found) marks.add(remaining[j]);
      remaining = remaining.filter((_, j) => !found.has(j));
    }
    // 去掉记号再按原规则接字；只有从线换到它下面的新行才主动断开。
    const parts = [], order = new Map(ss.map((s, i) => [s, i]));
    let run = [];
    for (let i = 0; i < ss.length; i++) {
      if (marks.has(i)) {
        const [mark] = groupsByTime([ss[i]]);
        mark.mark = true;
        parts.push(mark);
        if (i + 1 < ss.length && boxes[i + 1][1] > boxes[i][3]) {
          parts.push(...groupsByTime(run));
          run = [];
        }
      } else run.push(ss[i]);
    }
    parts.push(...groupsByTime(run));
    return parts.sort((a, b) => order.get(a.strokes[0]) - order.get(b.strokes[0]));
  }

  // 按字高 ch 看，这组像一行字（pages._one_line_of_text）：没有竖得很长的一笔、没有很长的直线，整组不比一行高
  function oneLineOfText(g, ch) {
    for (const s of g.strokes) {
      const b = strokeBox(s);
      if (b[3] - b[1] > TALL * ch || (b[2] - b[0] > LONG * ch && straightStroke(s))) return false;
    }
    return g.bbox[3] - g.bbox[1] <= 1.6 * ch;
  }

  // 第二步的判据（pages._join_line）：b 是不是 a 在同一行上接着写的（b 紧接在 a 后面写）。都要满足：同色、停顿不到 LINE_PAUSE_MS；
  // 两组都像一行字、字高相差不到 LINE_RATIO 倍；竖直方向对齐（重叠过半、中线差不到半个字高）；b 在 a 的右边（起点过了 a 的一半）、
  // 横向间距不到 LINE_GAP 个字高
  function joinsLine(a, b) {
    if (a.c !== b.c || b.t0 - a.t1 >= LINE_PAUSE_MS) return false;
    const ha = charH(a.strokes), hb = charH(b.strokes);
    if (ha === null && hb === null) return false;
    if (ha && hb && Math.max(ha, hb) > LINE_RATIO * Math.min(ha, hb)) return false;
    const ch = Math.max(...[ha, hb].filter((h) => h));
    if (!(oneLineOfText(a, ch) && oneLineOfText(b, ch))) return false;
    const A = a.bbox, B = b.bbox;
    if (Math.min(A[3], B[3]) - Math.max(A[1], B[1]) < 0.5 * Math.min(A[3] - A[1], B[3] - B[1])) return false;
    if (Math.abs((A[1] + A[3]) / 2 - (B[1] + B[3]) / 2) > 0.5 * ch) return false;
    return B[0] - A[2] <= LINE_GAP * ch && B[0] >= A[0] + 0.5 * (A[2] - A[0]);
  }

  // 第三步的判据（pages._late_target）：g 是不是回头补在之前某一组上的小笔画（i 的点、t 的横、漏写的一点一横），返回那一组，不是就 null。
  // 要求：g 只有一两笔、不超过 LATE_SMALL 个字高；那一组同色、像一行字；g 的中心落在那组的框里（上方可以高出半个字高，给 i 的点）；
  // 离那组里最近的一笔不到 LATE_NEAR 个字高。几组都合适时取最近的。不看隔了多久
  function lateTarget(g, earlier) {
    if (g.strokes.length > 2) return null;
    const b = g.bbox, cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    let best = null;
    for (const t of earlier) {
      const ch = charH(t.strokes);
      if (t.c !== g.c || ch === null || Math.max(b[2] - b[0], b[3] - b[1]) > LATE_SMALL * ch || !oneLineOfText(t, ch)) continue;
      const T = t.bbox;
      if (!(T[0] <= cx && cx <= T[2] && T[1] - 0.5 * ch <= cy && cy <= T[3])) continue;
      const d = Math.min(...t.strokes.map((s) => boxDist(b, strokeBox(s))));
      if (d <= LATE_NEAR * ch && (best === null || d < best.d)) best = { d, t };
    }
    return best ? best.t : null;
  }

  // 把 h 并进 g（pages._absorb）：回头补的记下 late（补了几笔）、lateAt（最后一次补的时刻），不动 tw；同一行接着写的，tw 跟着往后挪
  function absorbGroup(g, h, late) {
    g.bbox = unionBox(g.bbox, h.bbox);
    g.t1 = Math.max(g.t1, h.t1);
    g.strokes.push(...h.strokes);
    if (late) {
      g.late = (g.late || 0) + h.strokes.length;
      g.lateAt = Math.max(g.lateAt || 0, h.t0);
    } else g.tw = Math.max(g.tw, h.tw);
  }

  /* 把笔迹分组：一组大致是一个词、一句话、一个式子或一个图形。和服务端 pages._cluster 一样分三步：
   * 1. 按时间：同色、相隔不到 1.8 秒、相距不到 60 的笔归一组；
   *    接着取出混在字行外侧的记号（splitMarks），免得它的外框隔断一句话；
   * 2. 同一行接着写：写到一半停了一会儿的词、一句话，并成一组（joinsLine）；
   * 3. 回头补的小笔画并回它压着的那一组（lateTarget），这组记下 late、lateAt。
   * 组按第一笔的时刻排，编号 g1、g2…… 照这个顺序；擦掉的笔迹也参加分组（编号不因擦除而变）。
   * 每组记录开始时刻 t0、连补的笔画在内最后一笔的时刻 t1（「这组有没有新东西」按它算）、不算补的写完时刻 tw（停顿、写了多久、
   * 是不是回头补写按它算）、笔数、擦掉了几笔，这就是发给 AI 的「书写过程」。 */
  function computeGroups(strokes) {
    const out = [];
    let prev = null;
    for (const original of groupsByTime(strokes)) {
      for (const g of splitMarks(original)) {
        if (g.mark) out.push(g);
        else if (prev && joinsLine(prev, g)) absorbGroup(prev, g, false);
        else { out.push(g); prev = g; }
      }
    }
    const groups = [];
    for (const g of out) {
      const t = g.mark ? null : lateTarget(g, groups);
      if (t) absorbGroup(t, g, true);
      else groups.push(g);
    }
    groups.forEach((gr, i) => {
      gr.id = 'g' + (i + 1);
      gr.n = gr.strokes.length;
      gr.erased = gr.strokes.filter((s) => s.erasedAt).length;
      gr.erasedAt = gr.erased ? Math.max.apply(null, gr.strokes.map((s) => s.erasedAt || 0)) : null;
      gr.revisit = groups.slice(0, i).some((o) => o.tw < gr.t0 - 30000 && boxDist(o.bbox, gr.bbox) < 24);
    });
    return groups;
  }

  // 整组擦光：组里的笔全擦掉了。交给 AI 的图上不标它的号，也不算没标上；书写过程里照旧写它（和服务端 pages.fully_erased 一样）
  function fullyErased(g) { return g.n > 0 && g.erased >= g.n; }

  // 整页：页面上所有内容（书页/推送页连同印刷内容），页边写了东西就带上页边
  function wholePageSel(tight = false) {
    const blank = blankNb();
    let right = tight ? -Infinity : S.W, bottom = tight ? -Infinity : S.bgImg ? S.baseH : 0;
    let left = tight ? Infinity : 0, top = left;
    const include = (b, above) => {
      if (tight) right = Math.max(right, b[2]);
      else if (b[2] > S.W) right = blank ? Math.max(right, S.TW, b[2]) : S.TW;
      bottom = Math.max(bottom, b[3]);
      left = Math.min(left, b[0] - (tight ? 0 : 20));
      if (blank || above) top = Math.min(top, b[1] - (tight ? 0 : 20));
    };
    for (const st of inkStrokes()) {
      if (!st.erasedAt && st.pts.length) include(strokeBox(st), true);
    }
    const live = liveIds();
    for (const a of S.page.ai) {
      if (a.dismissed || (blank && a.erasedAt) || gone(a, live)) continue;
      let b = isOpen(a) ? openBox(a, 4) : isBadge(a) ? badgeBox(a, 4) : isDot(a) ? dotBox(a, 4) : a.lay ? [a.lay.x, a.lay.y, a.lay.x + a.lay.w, a.lay.y + a.lay.h] : null; // 圈号、小蓝点、摊开的长回答也要在图里
      if (blank && !isOpen(a) && !isBadge(a) && !isDot(a) && a.hit) b = b ? unionBox(b, a.hit) : a.hit.slice();
      if (!b) continue;
      if (a.keepNote) b = unionBox(b, noteTextBox(a.from));
      const ink = isOpen(a) && openNoteInk(a);
      if (ink) { // 红字可能写出那几行的边，裁图时也要带上。
        for (const m of ink.marks) {
          const pad = (m.w || PEN_W) * ink.k;
          for (const p of m.pts) {
            const x = ink.x + p[0] * ink.k, y = ink.y + p[1] * ink.k;
            b[0] = Math.min(b[0], x - pad); b[2] = Math.max(b[2], x + pad);
            b[1] = Math.min(b[1], y - pad); b[3] = Math.max(b[3], y + pad);
          }
        }
      }
      include(b, isOpen(a) || a.keepNote);
    }
    if (tight) return Number.isFinite(right) ? { x0: left, y0: top, x1: right, y1: bottom } : { x0: S.X0, y0: S.Y0, x1: S.W, y1: S.pageH };
    if (blank) return { x0: left, y0: top, x1: right, y1: Math.max(bottom, clamp(bottom + 30, 200, S.pageH)) };
    return { x0: Math.max(S.X0, left), y0: Math.max(S.Y0, top), x1: right, y1: clamp(bottom + 30, 200, S.pageH) };
  }

  function inSel(b, sel) {
    const ix = Math.max(0, Math.min(b[2], sel.x1) - Math.max(b[0], sel.x0));
    const iy = Math.max(0, Math.min(b[3], sel.y1) - Math.max(b[1], sel.y0));
    const area = Math.max(1, (b[2] - b[0]) * (b[3] - b[1]));
    const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2;
    return (ix * iy) / area >= 0.4 || (cx >= sel.x0 && cx <= sel.x1 && cy >= sel.y0 && cy <= sel.y1);
  }

  // ------------------------------------------------------------ 输入：笔、橡皮、手势

  const touches = new Map();
  let gesture = null;

  function pressureOf(e) {
    if (e.pointerType === 'mouse') return 0.5;
    return clamp(e.pressure || 0.5, 0.08, 1);
  }

  function isEraserButton(e) { return (e.buttons & 32) === 32 || e.button === 5; }

  // 笔刚落下或抬起（PALM_MS 以内）：这时碰到屏幕的手指多半是手掌、手环。还没用过笔就不算——打开页面后的头一秒手指照样能挪纸
  function penJustUsed() { return S.penAt !== undefined && performance.now() - S.penAt <= PALM_MS; }
  // 触点的接触面大得像手掌（只是旁证，见 PALM_SIZE；浏览器不给时 width、height 是 1）
  function bigTouch(e) { return Math.max(e.width || 0, e.height || 0) >= PALM_SIZE; }

  // 系统接管了一次触摸（比如全屏时碰到顶端、Safari 退出全屏），收不到抬笔、抬手：把半截的状态清掉，不然之后写不了字
  function resetInput() {
    if (S.cur) { if (S.cur.pts.length >= 3) commitStroke(); else { S.cur = null; drawLive(); } }
    if (S.erasing) endErase();
    lassoFinish(); // 套索画到一半的圈：照常圈；拖到一半：定在拖到的地方
    if (S.cardInk) finishCardInk(); // 卡片上写到一半的红字：收好
    if (S.cardErase) finishCardErase();
    S.cardDrag = null;
    touches.clear();
    gesture = null;
    redrawAll();
  }

  stage.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    S.inkAt = Date.now(); // 笔、手指最近一次在纸上动的时刻：抬笔事件丢了时，存盘不一直往后挪（见 inkBusy）
    S.downAt = performance.now(); // 这一下落下的时刻：这一下收起的卡片，点的又是它的圈号，就是收起（tapBadge）
    const covered = !$('#drawer').hidden || !$('#menu').hidden; // 抽屉或「⋯」菜单开着：这一下只是收起它们，不写字、不擦（见下面）
    hideMenu();
    if (S.replay) { stopReplay(); return; }
    if (!S.page) return;
    if (S.collapsed && isFullscreen() && e.clientY < 12) return; // 全屏时屏幕最顶端归 Safari（退出全屏），不落笔
    measureStage();
    if (e.pointerType === 'touch') {
      if (e.isPrimary && touches.size) { touches.clear(); gesture = null; } // 新的第一根手指：之前没抬起的是系统吞掉的

      if (S.cur && S.cur._kind === 'touch') { S.cur = null; drawLive(); return; } // 手指书写时落下第二根手指：作废这一笔
      if (lassoBusy() === 'touch') { lassoAbort(); return; } // 手指画套索、拖选中的笔迹时落下第二根手指：作废这一圈、这一拖
      if (S.cur || S.erasing || S.cardInk || S.cardErase || lassoBusy()) return; // 笔正在写（纸上或卡片上）、正在画套索或拖：忽略手掌
      // 笔刚落下或抬起（一秒内）时碰到屏幕的，多半是手掌、手腕上的手环：不当成挪纸的手指，直到它抬起都不管它。
      if (!S.fingerDraw && penJustUsed()) return;
      if (!S.fingerDraw || (S.readsOn && readHit(e.clientX, e.clientY))) {
        if (penJustUsed()) return;
        touchDown(e);
        return;
      }
    }
    // 上一笔的抬笔事件没到（iPad 上偶尔晚到，或被系统吞掉）：先把它收尾，再开始这一笔，而不是丢掉这一笔、也不接到上一笔上。
    // 只有一两个点的半截多半是误触，直接丢掉
    if (e.pointerType === 'pen') S.penAt = performance.now();
    // 笔落下时还按在屏幕上的手指，多半是先搭上来的手掌或手环：从这一刻起不再跟着它挪纸（用户：「佩戴手环时，书写时可能画面移动」）。
    // 画面停在此刻的位置，不退回去：笔是照着现在看到的地方落的
    if (e.pointerType === 'pen' && touches.size) { touches.clear(); gesture = null; if (!flowCheck()) redrawAll(); }
    if (S.cur) { if (S.cur.pts.length >= 3) commitStroke(); else S.cur = null; }
    if (S.erasing) endErase();
    lassoFinish(); // 上一圈套索、上一次拖动的抬笔没到：也先收尾
    if (S.cur || S.erasing) return;
    // 抽屉、菜单开着时用笔（电脑上是鼠标）点纸面：只收起（菜单上面已经收了），纸上不留点。
    // 手指照旧：挪纸的手指上面已经交给 touchDown；「手指也能书写」时在菜单里刚勾上就能直接写（收起由 document 上的 pointerdown 做）
    if (covered && e.pointerType !== 'touch') { toggleDrawer(false); return; }
    try { stage.setPointerCapture(e.pointerId); } catch (err) { /* 有些浏览器不支持 */ }
    if (S.flow && !S.replay && !S.compare) { // 连续阅读：笔落在相邻的页上，先把那一页换成当前页
      const wy = toWorld(...ptOf(e))[1];
      if (wy < S.Y0 || wy > S.pageH) {
        const n = flowStrip().find((m) => wy >= m.D + m.G.Y0 && wy <= m.D + m.G.pageH);
        // 落在页缝里不写。空白本子第一页的上面、最后一页的下面不是页缝：写在那儿，纸跟着长过去（见 growSides）
        if (!n && !(blankNb() && (wy > S.pageH ? lastPage(S.idx) : S.idx === 0))) return;
        if (n) activate(n.i, n.ent, n.D);
      }
    }
    const [x, y] = toWorld(...ptOf(e));
    const tool = isEraserButton(e) ? 'eraser' : S.tool;
    // 落笔：开着的卡片已经收起（document 上的 pointerdown），这一笔照常写上；落在圈号上的轻点在抬笔时打开卡片（penTapBadge）
    if (tool === 'pen' || tool === 'red') {
      S.cur = { id: uid(), t0: Date.now(), w: PEN_W, pts: [[r1(x), r1(y), Math.round(pressureOf(e) * 100) / 100, 0]],
        _pid: e.pointerId, _ts0: e.timeStamp, _kind: e.pointerType };
      const vw = visiblePageWindow(x, y);
      S.cur.vw = { clip: vw.clip.map(Math.round), s: vw.s };
      if (tool === 'red') S.cur.c = 'r';
      if (straightActive() && e.pointerType !== 'touch') holdStart(x, y); // 画线停住变直：只看用笔写在纸上的（手指写的不看）
      drawLive();
    } else if (tool === 'eraser') {
      const live = liveIds();
      S.erasing = { pid: e.pointerId, ids: [], ai: [], r: 14 / S.view.s, at: [x, y], gone0: new Set(S.page.ai.filter((a) => gone(a, live)).map((a) => a.id)) };
      eraseAt(x, y);
    } else if (tool === 'lasso') lassoDown(e, x, y); // 套索：画一圈选笔迹，或按住选中的框里拖（不看「停住变直」）
  });

  stage.addEventListener('pointermove', (e) => {
    S.inkAt = Date.now();
    if (touches.has(e.pointerId)) { touchMove(e); return; } // 手指
    if (S.cur && e.pointerId === S.cur._pid) {
      const evs = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
      const list = evs.length ? evs : [e];
      const n0 = S.cur.pts.length, edges = !blankNb(); // 纸边的加纸按钮：书页、推送页才有（空白本子的纸跟着字自己长）
      for (const ev of list) {
        const [x, y] = toWorld(...ptOf(ev));
        const p = S.cur.pts, last = p[p.length - 1];
        if (Math.hypot(x - last[0], y - last[1]) < 0.35) continue;
        const pr = Math.round(((pressureOf(ev) + last[2]) / 2) * 100) / 100;
        p.push([r1(x), r1(y), pr, Math.max(last[3], Math.round(ev.timeStamp - S.cur._ts0))]);
        if (!edges) continue;
        if (x > S.TW - 170) heatTab('#extRight');
        if (y > S.pageH - 240) heatTab('#extDown');
        if (y < S.Y0 + 120) heatTab('#extUp');
        if (x < S.X0 + 100) heatTab('#extLeft');
      }
      if (S.cur._sl && holdMove(...toWorld(...ptOf(e)))) return; // 已经停住变直：终点跟着笔尖走（holdMove 里重画）
      if (S.cur.pts.length > n0) drawLive(); // 线是按整笔算顺的：这一笔整笔重画（只画在上面那层）
      return;
    }
    if (lassoTrack(e)) return; // 套索：画圈、拖动
    if (S.erasing && e.pointerId === S.erasing.pid) {
      const [x, y] = toWorld(...ptOf(e));
      S.erasing.at = [x, y];
      eraseAt(x, y);
      return;
    }
  });

  // 画线停住变直（2026-11-16 用户定，《产品定义》第 2 节；直不直、吸不吸、存成哪些点在 static/straight.js，门槛都是暂定）。
  // 停住＝笔不抬，Straight.HOLD_MS 里笔尖离停下的那一点不超过 Straight.STILL_PX 个屏幕像素。笔停着时浏览器可能不再发移动事件，
  // 所以靠定时器：笔尖每挪出那么远就重新计时，到点了还没挪出去就是停住了。停住时这一笔到此为止又长又差不多直，就变直；
  // 之后终点跟着笔尖走，抬笔时（commitStroke）把这一笔的点换成那条直线。记在正在写的这一笔的 _sl 上（不存）：
  // at 停下的那一点、tip 笔尖（页面坐标）、timer、on 变直了没有。
  // 2026-11-16 夜起先藏着（STRAIGHT_SHOWN）：开关不在页面上时功能关着，开关记着开也不算
  let straightShown = STRAIGHT_SHOWN;
  const straightActive = () => straightShown && S.straightOn;
  // 两个开关（「⋯」菜单里一行、抽屉最下面一行）在不在页面上：不在时连那一行一起拿掉（hidden，不占位置）
  function showStraight(on) {
    straightShown = Boolean(on);
    $('#optStraight').closest('.row').hidden = !straightShown;
    $('#drStraight').closest('.dr-row').hidden = !straightShown;
    for (const id of ['#optStraight', '#drStraight']) $(id).checked = S.straightOn;
  }
  function holdStart(x, y) {
    S.cur._sl = { at: [x, y], tip: [x, y], timer: 0, on: false };
    holdArm(S.cur._sl);
  }
  function holdArm(sl) {
    clearTimeout(sl.timer);
    sl.timer = setTimeout(() => holdDone(sl), Straight.HOLD_MS);
  }
  // 笔挪了：记下笔尖；挪出停下的那一点够远就重新计时。已经变直的：这条线跟着笔尖重画，返回 true
  function holdMove(x, y) {
    const sl = S.cur._sl;
    sl.tip = [x, y];
    if (sl.on) { drawLive(); return true; }
    if (Math.hypot(x - sl.at[0], y - sl.at[1]) > Straight.STILL_PX / S.view.s) { sl.at = [x, y]; holdArm(sl); }
    return false;
  }
  // 停住了：这一笔到此为止够格（Straight.lineLike；停住时手抖的那点来回不算路）就变直。不够格的照旧，挪了再停再看
  function holdDone(sl) {
    if (!S.cur || S.cur._sl !== sl || sl.on || !straightActive()) return;
    if (!Straight.lineLike(S.cur.pts, sl.tip, Straight.STILL_PX / S.view.s)) return;
    sl.on = true;
    drawLive();
  }

  // 套索（2026-11-16 用户定，《产品定义》第 2 节「交互上补的八样」第二批；细节暂定，用户之后在平板上试）：选了「套索」，用笔（鼠标也算；
  // 「手指也能书写」开着时手指也算）在纸上画一圈，画的时候是一条细虚线，抬笔自动闭合；圈里没擦掉的黑笔、红笔笔迹（一笔的点有一半以上
  // 在圈里，static/lasso.js 的 pick）被选中，虚线消失，选中的笔迹外面画一个虚线框，笔迹本身一点不变。用笔按住框里拖：这几笔跟着走
  // （拖的时候画在上面那层），抬笔定下，可以接着再拖。点框外面、再画一圈、换工具、翻页、换本子、点「AI」、撤销、重做：取消选中。
  // 圈本身不是笔迹：不存、不进撤销。只能挪：一次挪动是撤销里的一步（t: 'move'），只改这几笔的点坐标（同一个平移量），id、时刻、
  // 别的字段都不动。跟着走的：Claude 的东西里只指着这几笔的（Lasso.followMode），读法能跟就跟（见 splitReads）；
  // 箭头、连线只有一头指着这几笔的，那一头跟着走（Lasso.bendItem）；书页、推送页页边那一栏里的短批注留在栏里，只跟着上下走（colShift）。
  // 选中的状态（S.sel）认它选在哪一本、哪一页、转到多少度：换了就作废（把 Claude 的回复落到相邻页时临时换过去不算）
  const LASSO_PAD = 8;   // 虚线框离笔迹多远（屏幕像素）；按在框里（连这一圈）才是拖
  const LASSO_SLOP = 4;  // 拖不到这么多屏幕像素算没挪（暂定）
  const LINK_NEAR = 16;  // 概念图上建议的新概念连到别的组：连线那一头离选中的那块、离没选中的笔迹多近（页面单位），见 lassoFollowers

  function lassoSel() {
    const L = S.sel;
    if (!L) return null;
    if (L.page === S.page && L.nb === S.nb && L.rot === ((S.page && S.page.rot) || 0) && lassoInk(L).length) return L;
    if (!S.landing) {
      S.sel = null;
      updateCheck();
    }
    return null;
  }
  // 正在拖的那几笔（墨迹层上先不画）
  function lassoHeld() { const L = S.sel; return L && L.drag && L.page === S.page ? L.set : null; }
  // 正在画圈或拖：是哪种指针（pen、mouse、touch）；都没有是空串
  function lassoBusy() { return S.lasso ? S.lasso.kind : S.sel && S.sel.drag ? S.sel.drag.kind : ''; }
  function lassoInk(L) { return inkStrokes().filter((s) => L.set.has(s.id) && !s.erasedAt && s.pts.length); }
  function lassoBoxOf(L) { const ss = lassoInk(L); return ss.length ? boxOf(ss) : null; }
  function lassoFrame(L) { const b = lassoBoxOf(L), p = LASSO_PAD / S.view.s; return b && [b[0] - p, b[1] - p, b[2] + p, b[3] + p]; }

  // 拖到哪里为止（页面坐标 [x0, y0, x1, y1]）：书页、推送页挪不出纸边；空白本子挪到纸外面时纸跟着长（lassoDrop 里的 growSides、
  // maybeExtend），所以只夹在纸能长到或已有笔迹到达的地方；连续模式下不跨到上下页
  function lassoBounds() {
    if (!blankNb()) return [S.X0, S.Y0, S.TW, S.pageH];
    const b = [Math.min(-PAPER_LIMIT, S.X0), Math.min(-PAPER_LIMIT, S.Y0), Math.max(TW + PAPER_LIMIT, S.TW), Math.max(PAPER_LIMIT, S.storedH)];
    if (S.flow) { b[1] = S.Y0; b[3] = S.pageH; }
    return b;
  }

  // 跟着这几笔走的 Claude 的东西，各怎么走：Map(id → 'go' 整条平移 | 'to'、'from' 箭头连线只挪那一头 | 'col' 页边一栏里的短批注)。
  // 概念图上建议的新概念连到别的组的线：那一头落在选中的笔迹那一块旁边、附近又没有没选中的笔迹，才算那一头也选中了
  // （连线只记在路径里，没记连的是哪几笔）
  function lassoFollowers(L) {
    const live = liveIds(), b = lassoBoxOf(L), r = LINK_NEAR, out = new Map();
    const linkOk = (p) => Boolean(b) && p[0] >= b[0] - r && p[0] <= b[2] + r && p[1] >= b[1] - r && p[1] <= b[3] + r
      && !inkStrokes().some((s) => !s.erasedAt && s.pts.length && !L.set.has(s.id) && ptBoxDist(strokeBox(s), p[0], p[1]) <= r);
    for (const a of S.page.ai) {
      let m = Lasso.followMode(a, L.set, live, linkOk);
      if (m === 'go' && inColumn(a)) m = 'col';
      if (m) out.set(a.id, m);
    }
    return out;
  }
  // 拖着走的这一块：选中的笔迹，连同整条跟着走、看得见的蓝字（圈号、小蓝点、别的按点擦的范围 hit），箭头连线跟着走的那一头的端点
  // ——夹在纸内时整块一起夹。页边一栏里的短批注不算（它不左右走，上下自己夹在纸内，见 colY），免得它顶到纸边、笔迹拖不动
  function lassoReach(L, how) {
    let b = lassoBoxOf(L);
    for (const a of S.page.ai) {
      const m = how.get(a.id);
      if (!m || m === 'col' || a.erasedAt) continue;
      if (m === 'to' || m === 'from') {
        const g = Lasso.shaftOf(a), p = g && (m === 'to' ? g.p2 : g.p1);
        if (p) b = unionBox(b, [p[0], p[1], p[0], p[1]]);
        continue;
      }
      const h = isBadge(a) ? badgeBox(a) : isDot(a) ? dotBox(a, DOT_HALO) : Array.isArray(a.hit) && a.hit.length === 4 ? a.hit : null;
      if (h) b = unionBox(b, h);
      if (a.keepNote) b = unionBox(b, noteTextBox(a.from));
      if (isOpen(a)) b = unionBox(b, openBox(a)); // 摊在纸上的一段长回答：整块跟着走，夹在纸内时也算它
    }
    return b;
  }

  // 书页、推送页上排在页边那一栏里的短批注（note、question，见 buildItem；空白本子没有这一栏，短批注在笔迹旁找空白放，照旧整条平移）
  function inColumn(a) {
    return !blankNb() && Boolean(a) && FOLLOW_TYPES.has(a.type) && !isDot(a) && Boolean(a.lay) && Array.isArray(a.lay.lines) && typeof a.lay.y === 'number';
  }
  // 页边一栏里的短批注跟着所指的笔迹挪 (dx, dy) 后排在哪一高度（2026-11-17 用户说可以处理的毛病：原来整条平移，往左拖压到印刷的字上，
  // 往右拖先顶到纸边、笔迹拖不动）。它留在栏里（x 不变），只跟着上下走：从原来的高度加 dy 处（夹在纸内，上下各留 6）起，
  // 用它到的时候排页边的办法（findFreeY）找一段空，只是只让开这一栏里的东西（别的批注、写进栏里的字（连同拖进栏里的这几笔）和圈号；
  // opt 见 findFreeY）：那里空着就放那里，不空就放到离那里最近的空处；栏里找不到空处就照样放在那里（会叠住）
  function colY(c, dy, opt) {
    const L = c.lay, h = L.h || 0;
    const y = clamp(Lasso.shiftNum(L.y, dy), S.Y0 + 6, Math.max(S.Y0 + 6, S.pageH - h - 6));
    return findFreeY(y, h, L.x - 6, L.x + (L.w || NOTE_W), Object.assign({ colOnly: true }, opt));
  }
  // 页边一栏里的短批注：所指的那块（box）挪 (dx, dy)，字和点擦的范围往下挪 ny（不左右挪），连到所指笔迹的细线按新的两头重画
  // （和 buildItem 同一个画法、同一个随机种子：两头没变的话一笔不差）。换成新的对象，不在原处改
  function colShift(c, dx, dy, ny) {
    const isBox = (b) => Array.isArray(b) && b.length === 4 && b.every((v) => typeof v === 'number');
    if (ny) {
      c.lay = Object.assign({}, c.lay, { y: c.lay.y + ny });
      if (isBox(c.hit)) c.hit = [c.hit[0], c.hit[1] + ny, c.hit[2], c.hit[3] + ny];
    }
    if (isBox(c.box)) c.box = [Lasso.shiftNum(c.box[0], dx), Lasso.shiftNum(c.box[1], dy), Lasso.shiftNum(c.box[2], dx), Lasso.shiftNum(c.box[3], dy)];
    const keep = (c.paths || []).filter((p) => !p || p.cls !== 'leader'), b = c.box, L = c.lay;
    let lead = null;
    if (isBox(b) && b[0] < L.x - 26) { // buildItem：所指的那块左边在页边以左（S.W − 4，即 noteX() − 26）才连线
      const sx = L.x - 8, sy = L.y + NOTE_LH * 0.55, px = clamp(sx, b[0], b[2]), py = clamp(sy, b[1], b[3]);
      lead = { d: sketchLine(px + 6, py, sx, sy, rng(c.id), 10), cls: 'leader', w: 1.3 };
    }
    c.paths = lead ? [lead].concat(keep) : keep;
    return c;
  }

  // 这一拖（挪 dx、dy）定下后，跟着走的 Claude 的东西各在哪：Map(id → 挪过的一份拷贝)，不改原来的。拖的时候画（lassoDecor）、
  // 抬笔定下（lassoDrop）都用它，所以拖的时候看到的就是定下的样子。线身认不出来的箭头连线不在里面（留在原处）。
  // 页边一栏里的几条短批注按原来从上到下的先后一条条排，每条让开这一栏里已经在新位置上的东西（选中的笔迹按挪过的位置算）
  function lassoPlan(d, dx, dy) {
    const out = new Map(), cols = [], set = S.sel.set;
    for (const a of S.page.ai) {
      const m = d.how.get(a.id);
      if (!m) continue;
      const c = JSON.parse(JSON.stringify(a));
      if (m === 'col') { cols.push(c); continue; }
      if (m === 'go') Lasso.shiftItem(c, dx, dy);
      else if (!Lasso.bendItem(c, m, dx, dy)) continue;
      out.set(a.id, c);
    }
    if (!cols.length) return out;
    const boxes = [];
    for (const st of inkStrokes()) {
      if (st.erasedAt || !st.pts.length) continue;
      const b = strokeBox(st);
      boxes.push(set.has(st.id) ? [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy] : b);
    }
    const view = S.page.ai.map((a) => out.get(a.id) || a), skip = new Set(cols.map((c) => c.id));
    cols.sort((p, q) => p.lay.y - q.lay.y);
    for (const c of cols) {
      colShift(c, dx, dy, colY(c, dy, { ai: view, boxes, skip }) - c.lay.y);
      view[view.findIndex((a) => a.id === c.id)] = c;
      skip.delete(c.id);
      out.set(c.id, c);
    }
    return out;
  }

  function lassoDown(e, x, y) {
    const L = lassoSel(), F = L && lassoFrame(L);
    if (F && x >= F[0] && x <= F[2] && y >= F[1] && y <= F[3]) { // 按在选中的框里：拖
      const how = lassoFollowers(L), live = liveIds(), reads = new Map();
      (S.page.reads || []).forEach((r, k) => { // 读法的小灰字：整组都选中的跟着挪；只选中了一部分的拖的时候先藏起来（定下后见 splitReads）
        const ids = r && Array.isArray(r.ids) ? r.ids.filter((id) => live.has(id)) : [], n = ids.filter((id) => L.set.has(id)).length;
        if (n) reads.set(k, n === ids.length ? 'go' : 'hide');
      });
      L.drag = { pid: e.pointerId, kind: e.pointerType, x0: x, y0: y, dx: 0, dy: 0, items: [...how.keys()], ids: new Set(how.keys()), how,
        bent: [...how.values()].some((m) => m !== 'go'), reads, box: lassoReach(L, how), lim: lassoBounds() };
      drawInk();
      drawLive();
      return;
    }
    lassoOff(); // 按在框外：原来选中的取消，从这里画新的一圈（只点了一下就什么都没圈到）
    S.lasso = { pid: e.pointerId, kind: e.pointerType, pts: [[r1(x), r1(y)]] };
    drawLive();
  }

  function lassoTrack(e) {
    const P = S.lasso;
    if (P && e.pointerId === P.pid) {
      const evs = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
      for (const ev of evs.length ? evs : [e]) {
        const [x, y] = toWorld(...ptOf(ev)), last = P.pts[P.pts.length - 1];
        if (Math.hypot(x - last[0], y - last[1]) * S.view.s >= 1.5) P.pts.push([r1(x), r1(y)]);
      }
      drawLive();
      return true;
    }
    const d = S.sel && S.sel.drag;
    if (!d || e.pointerId !== d.pid) return false;
    const [x, y] = toWorld(...ptOf(e));
    [d.dx, d.dy] = Lasso.clampDelta(d.box, d.lim, x - d.x0, y - d.y0);
    drawLive();
    lassoDecor(d);
    return true;
  }

  function lassoEnd(e) {
    if (S.lasso && e.pointerId === S.lasso.pid) { lassoClose(); return true; }
    if (S.sel && S.sel.drag && e.pointerId === S.sel.drag.pid) { lassoDrop(); return true; }
    return false;
  }

  // 抬笔：这一圈闭合，圈中的笔迹选中；什么都没圈到就什么都不发生
  function lassoClose() {
    const P = S.lasso;
    S.lasso = null;
    const ids = P && S.page ? Lasso.pick(inkStrokes(), P.pts) : [];
    if (ids.length) S.sel = { page: S.page, nb: S.nb, rot: S.page.rot || 0, ids, set: new Set(ids), drag: null };
    updateCheck();
    drawLive();
  }

  // 拖完抬笔：挪了就定下（撤销里的一步），没挪（不到 LASSO_SLOP）就当没拖过。空白本子挪到纸边外面：纸跟着长，和写在纸外面一样
  function lassoDrop() {
    const L = S.sel, d = L.drag;
    L.drag = null;
    const dx = r1(d.dx), dy = r1(d.dy);
    if (Math.hypot(dx, dy) * S.view.s < LASSO_SLOP || L !== lassoSel()) { drawInk(); renderAI(); drawLive(); return; }
    const rec = { t: 'move', ids: lassoInk(L).map((s) => s.id), ai: d.items, how: Object.fromEntries(d.how), dx, dy }, apart = splitReads(L.set); // 选中后又被橡皮键擦掉的不挪
    if (apart.length) rec.apart = apart;
    const items = S.page.ai.filter((a) => d.ids.has(a.id)), snap = () => Object.fromEntries(items.map((a) => [a.id, Lasso.fieldsOf(a)]));
    const plan = lassoPlan(d, dx, dy); // 先排好（选中的笔迹按挪过的位置算），再动数据
    rec.pre = snap();
    rec.ny = {}; // 页边一栏里的短批注往下挪了多少（撤销、恢复时它的样子变了，按这个量挪，见 shiftSel）
    for (const a of items) if (d.how.get(a.id) === 'col' && plan.has(a.id)) rec.ny[a.id] = plan.get(a.id).lay.y - a.lay.y;
    shiftInk(rec.ids, dx, dy);
    for (const a of items) if (plan.has(a.id)) Lasso.putFields(a, Lasso.fieldsOf(plan.get(a.id)));
    // 跟着走的摊开的长回答落到了没选中的字上：收成圈号（和别处「放不下就收」一个道理；不挪用户的字）。挪前的样子在 rec.pre 里，
    // 撤销时连同 spread 照原样放回去，恢复时又收起（2026-11-18 外部审查）
    const still = inkStrokes().filter((s) => !s.erasedAt && s.pts.length && !L.set.has(s.id));
    let shut = 0;
    for (const a of items) if (!a.full && isOpen(a) && openRowBoxes(a).some((b) => still.some((s) => inkInBox(s, b)))) { delete a.spread; shut++; }
    if (shut) toast(shut > 1 ? `挡住字的 ${shut} 条回答已收成圈号，点圈号查看` : '挡住字的回答已收成圈号，点圈号查看', 2200);
    for (const r of apart) r.apart = true;
    rec.post = snap();
    pushUndo(rec);
    drawInk();
    renderAI();
    drawLive();
    markDirty();
    const b = [d.box[0] + dx, d.box[1] + dy, d.box[2] + dx, d.box[3] + dy];
    keepHeight(b[3]);
    if (!S.flow || blankNb()) maybeExtend(b[3]);
    if (blankNb()) growSides(b);
  }

  // 画到一半、拖到一半没等到抬笔（系统接管了触摸、下一笔已经落下）：照常收尾
  function lassoFinish() {
    if (S.lasso) lassoClose();
    if (S.sel && S.sel.drag) lassoDrop();
  }
  // 作废正在画的圈、正在拖的这一下（拖的时候数据没动过，重画就回到原处）；选中的留着
  function lassoAbort() {
    S.lasso = null;
    if (S.sel && S.sel.drag) { S.sel.drag = null; drawInk(); renderAI(); }
    drawLive();
  }
  // 取消选中（连同正在画的圈、正在拖的这一下）
  function lassoOff() {
    if (!S.lasso && !S.sel) return;
    const dragging = Boolean(S.sel && S.sel.drag);
    S.lasso = null;
    S.sel = null;
    updateCheck();
    if (dragging) { drawInk(); renderAI(); }
    drawLive();
  }

  // 选中的这几笔的点都挪 (dx, dy)（找不到的跳过）
  function shiftInk(ids, dx, dy) {
    const set = new Set(ids);
    for (const st of S.page.strokes) if (set.has(st.id)) {
      st.pts = Lasso.shiftPts(st.pts, dx, dy);
      if (st.vw) st.vw.clip = st.vw.clip.map((v, i) => r1(v + (i % 2 ? dy : dx)));
      delete st._box;
    }
  }

  // 撤销（k = -1）、恢复（k = 1）一次挪动（撤销里的 t: 'move'，lassoDrop 记的）：这几笔的点挪回去 / 再挪过去，只选中了一部分的那几条
  // 读法记上 apart（不显示，见 readLabels）或去掉。找不到的（撤销写字拿掉了、收进了卡片）跳过。
  // Claude 的东西：定下时记了挪前（pre）、挪后（post）带坐标的字段（Lasso.fieldsOf），它还是那个样子就照原样放回去（笔迹的点都是一位小数，
  // 加减本来就分毫不差）；样子变了（比如短批注收成了卡片）就按这一步的量重算：整条走的平移，只挪一头的箭头连线挪那一头，
  // 页边一栏里的短批注上下挪记下的量（rec.ny，不重新找空）
  function shiftSel(rec, k) {
    const dx = rec.dx * k, dy = rec.dy * k, ai = new Set(rec.ai || []), how = rec.how || {};
    const from = k > 0 ? rec.pre : rec.post, to = k > 0 ? rec.post : rec.pre;
    shiftInk(rec.ids, dx, dy);
    for (const a of S.page.ai) {
      if (!ai.has(a.id)) continue;
      if (from && to && from[a.id] && to[a.id] && JSON.stringify(Lasso.fieldsOf(a)) === JSON.stringify(from[a.id])) { Lasso.putFields(a, to[a.id]); continue; }
      const m = how[a.id] || 'go';
      if ((m === 'to' || m === 'from') && (a.type === 'arrow' || a.type === 'link')) Lasso.bendItem(a, m, dx, dy);
      else if (m === 'col' && inColumn(a)) colShift(a, dx, dy, ((rec.ny || {})[a.id] || 0) * k);
      else Lasso.shiftItem(a, dx, dy);
    }
    for (const r of rec.apart || []) { if (k > 0) r.apart = true; else delete r.apart; }
  }

  // 读法（「AI 读到了什么」的小灰字）按它读的那几笔现在在哪写，整组挪了就跟着走；只挪了一部分的，那一组的字已经分在两处，
  // 读法写在哪都不对：记上 apart，先不显示（readLabels 跳过它，也不让更早的读法顶上来），等 Claude 下次交来新的读法。返回这次新记上的
  function splitReads(set) {
    const live = liveIds(), out = [];
    for (const r of S.page.reads || []) {
      if (!r || r.apart || !Array.isArray(r.ids)) continue;
      const ids = r.ids.filter((id) => live.has(id)), n = ids.filter((id) => set.has(id)).length;
      if (n && n < ids.length) out.push(r);
    }
    return out;
  }

  // 拖动中：跟着走的蓝字、读法的小灰字在批注层上一起挪（只是挪画出来的，抬笔后按数据重画）。整条走的整组平移；只挪一头的箭头连线、
  // 页边一栏里的短批注照 lassoPlan 排好的样子：线（这一组直接带的几条路径）换成新的，字、✓ × 钮、★ 挪关系词（短批注的字）挪的量
  function lassoDecor(d) {
    const t = `translate(${f1(d.dx)} ${f1(d.dy)})`, plan = d.bent ? lassoPlan(d, d.dx, d.dy) : null;
    for (const g of stage.querySelectorAll('#aiRoot > [data-id], #aiUnderRoot > [data-id]')) {
      const id = g.dataset.id, m = d.how.get(id);
      if (m === 'go') g.setAttribute('transform', t);
      else if (m && plan && plan.has(id)) reshapeDrawn(g, S.page.ai.find((a) => a.id === id), plan.get(id));
    }
    // 摊在纸上的长回答里的公式（排在公式那一层，记着是哪一条）：和那一段字一起挪
    for (const x of texLayer.querySelectorAll('.tx[data-id]')) if (d.how.get(x.dataset.id) === 'go') x.style.transform = `translate(${f1(d.dx)}px, ${f1(d.dy)}px)`;
    for (const g of aiRoot.querySelectorAll(':scope > g.reads > g.read')) {
      const m = d.reads.get(Number(g.dataset.k));
      if (m === 'go') g.setAttribute('transform', t);
      else if (m === 'hide') g.setAttribute('display', 'none');
    }
  }
  // 拖动中改画一条 Claude 的东西（a0 是数据里的，a1 是排好的拷贝）：drawItem 画的这一组里，直接带的路径按 a1.paths 的先后换成新的
  // （a1 少了的那条先藏起来，多出来的抬笔后才画）；别的（字、✓ × 钮和它的细线、状态字、★）挪关系词或短批注的字挪的量
  function reshapeDrawn(g, a0, a1) {
    if (!a0 || !a1) return;
    g.querySelectorAll(':scope > path').forEach((p, i) => {
      const q = (a1.paths || [])[i];
      if (q && typeof q.d === 'string') { p.setAttribute('d', q.d); p.removeAttribute('display'); } else p.setAttribute('display', 'none');
    });
    const pair = (k, i, j) => (a0[k] && a1[k] ? [a1[k][i] - a0[k][i], a1[k][j] - a0[k][j]] : null);
    const o = (a0.lay && a1.lay ? [a1.lay.x - a0.lay.x, a1.lay.y - a0.lay.y] : null) || pair('vbox', 0, 1) || pair('hit', 0, 1) || [0, 0];
    const t = `translate(${f1(o[0])} ${f1(o[1])})`;
    for (const c of g.children) if (c.tagName.toLowerCase() !== 'path') c.setAttribute('transform', t);
  }

  // 画在上面那层：正在画的圈（细虚线，不画回起点的那一段）；选中的笔迹外面的虚线框；拖动中的那几笔（跟着笔挪）
  function drawLasso(ctx) {
    const s = S.view.s, P = S.lasso;
    ctx.save();
    ctx.lineWidth = 1.5 / s;
    ctx.strokeStyle = 'rgba(30,30,30,.7)';
    if (P && P.pts.length > 1) {
      ctx.setLineDash([6 / s, 5 / s]);
      ctx.beginPath();
      P.pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
      ctx.stroke();
    }
    const L = lassoSel(), F = L && lassoFrame(L);
    if (F) {
      const d = L.drag, dx = d ? d.dx : 0, dy = d ? d.dy : 0;
      if (d) {
        ctx.save();
        ctx.translate(dx, dy);
        for (const st of lassoInk(L)) drawStroke(ctx, st, inkOf(st));
        ctx.restore();
      }
      ctx.setLineDash([5 / s, 4 / s]);
      ctx.strokeRect(F[0] + dx, F[1] + dy, F[2] - F[0], F[3] - F[1]);
    }
    ctx.restore();
  }

  function pointerEnd(e) {
    if (touches.has(e.pointerId)) { touchUp(e); return; } // 手指
    if (e.pointerType === 'pen') S.penAt = performance.now();
    if (S.cur && e.pointerId === S.cur._pid) { commitStroke(); return; }
    if (lassoEnd(e)) return; // 套索：抬笔闭合这一圈、定下这一拖
    if (S.erasing && e.pointerId === S.erasing.pid) endErase();
  }
  function commitStroke() {
    const st = S.cur;
    S.cur = null;
    if (!st) return;
    const sl = st._sl;
    delete st._pid; delete st._ts0; delete st._kind; delete st._sl;
    // 停住变直了的：存那条直线（起点、起止时刻不变，还是普通的一笔）；没变直的点一个不动
    if (sl) { clearTimeout(sl.timer); if (sl.on) { st.pts = Straight.straighten(st.pts, sl.tip); delete st._box; } }
    // 笔点 ✓ × 钮、笔点圈号（打开卡片）、在建议框里打勾横划、蓝字旁画星号：不留作笔迹
    if (penTapVote(st) || penTapBadge(st) || gestureOnVote(st) || gestureOnBlue(st)) { drawLive(); return; }
    S.page.strokes.push(st);
    const rec = { t: 'add', id: st.id };
    pushUndo(rec);
    const ctx = cvInk.getContext('2d');
    setT(ctx);
    drawStroke(ctx, st, inkOf(st));
    drawLive();
    markDirty();
    // 空白本子：黑笔压到了一条展开着的短批注，它收成小蓝点（红笔写在上面是批注、追问，不收）。撤销这一笔时它展开回来
    // 压到了摊在纸上的一段长回答：它收回圈号（2026-11-17）；撤销这一笔时照原样摊回去
    if (blankNb() && st.c !== 'r') { const f = foldUnder(st); if (f.length) rec.fold = f; const w = foldOpenUnder(st); if (w) rec.wfold = w; }
    if (S.readsOn) drawReads(); // 「AI 读到了什么」开着：小灰字让开新写的这一笔
    keepHeight(strokeBox(st)[3]);
    // 书页连续阅读时下一页接在下面，要更多纸点「＋ 加长」。空白本子的纸跟着字长：快写到底就往下长，写出左、右、上边就往那边长
    if (!S.flow || blankNb()) maybeExtend(strokeBox(st)[3]);
    if (blankNb()) growSides(strokeBox(st));
  }

  // 写到离页底不到 180 时，这一页往下加长（草稿本、书页、推送页都行；书页和图的下面是白纸）
  function maybeExtend(bottom) {
    if (!S.page || bottom < S.pageH - 180) return false;
    const h = Math.min(PAPER_LIMIT, Math.ceil((bottom + 700) / 100) * 100);
    if (h <= S.pageH) return false;
    S.pageH = h;
    S.page.h = h;
    S.storedH = h;
    // 视图一点不动：不重新适配、不重新夹取位置，否则整页会跳，下一笔就落偏了。下面只是多出白纸。
    if (S.fitMode === 'page') S.fitMode = null;
    redrawAll();
    markDirty();
    return true;
  }

  // 空白本子（草稿本、自己新建的本子）：纸没有固定的大小，跟着字长（用户：「可以改为无限画布」）。书页、推送页有自己的版面，不这样
  function blankNb() { return Boolean(S.nb) && (S.nb.kind === 'scratch' || S.nb.kind === 'pad'); }

  // 空白本子：这一笔写出了纸的左、右、上边（把纸挪开或缩小以后，纸外面那片灰底上也能落笔），那一边就往外长，长到把这一笔包进来还留一点余地。
  // 视图一点不动，否则下一笔就落偏了。贴着纸边写不算：平时纸边就是屏幕边，随手一笔就把页边挪走不合适
  function coverBlankInk(G, page, b) {
    if (!b || (b[0] >= G.X0 && b[1] >= G.Y0 && b[2] <= G.TW && b[3] <= G.pageH)) return false;
    // 和落笔时一样按步长扩纸、留 60。上限约束存下来的纸张尺寸，画图和找空位仍须盖住真正的笔迹。
    const side = (key, need, step) => {
      const old = page[key] || 0, padded = Math.ceil(need + 60);
      page[key] = Math.max(old, Math.min(PAPER_LIMIT, old + step * Math.ceil((padded - old) / step)));
      return Math.max(page[key], padded);
    };
    if (b[0] < G.X0) G.X0 = -side('ox', -b[0], 400);
    if (b[1] < G.Y0) G.Y0 = -side('oy', -b[1], 500);
    if (b[2] > G.TW) { G.W = W + side('xw', b[2] - TW, 400); G.TW = G.W + G.M; }
    if (b[3] > G.pageH) {
      G.storedH = G.pageH = Math.ceil(b[3] + 80);
      page.h = Math.max(page.h || 0, Math.min(PAPER_LIMIT, G.storedH));
    }
    return true;
  }

  function growSides(b) {
    if (!coverBlankInk(S, S.page, b)) return;
    S.fitMode = null;
    redrawAll();
    markDirty();
  }

  // 要不要页边：空白本子的纸一直这么宽（数据不变，阶段 D1 起只是不再画成一栏、也不预留给批注，到处都是纸）；
  // 书页、推送页只在页边有东西（AI 的批注、写过的字）或开过页边时才有
  function needsMargin(page = S.page, Wp = S.W) {
    if (!S.nb || S.nb.kind === 'scratch' || S.nb.kind === 'pad' || page.mg) return true;
    if (inkStrokes(page).some((st) => !st.erasedAt && strokeBox(st)[2] > Wp)) return true;
    return page.ai.some((a) => (a.lay && a.lay.x >= Wp - 1) || (isBadge(a) && !a.erasedAt && a.at[0] + BADGE_R * paperScale(a) > Wp));
  }

  // Claude 往页边写批注时，没有页边就开出来（之后这一页一直留着）
  function ensureMargin() {
    if (S.M) return;
    S.M = M;
    S.page.mg = true;
    S.TW = S.W + S.M;
    markDirty();
    if (S.fitMode && !S.landing) fit(S.fitMode); else redrawAll(); // 落到相邻页上时不重新适配：屏幕不能动
  }

  // 存下来的高度至少到 bottom（写在「填满屏幕」多出来的那段纸上的东西要存住）
  function keepHeight(bottom) {
    if (bottom <= (S.page.h || S.baseH)) return;
    S.page.h = Math.max(S.page.h || 0, Math.min(PAPER_LIMIT, Math.ceil(bottom + 80)));
    S.storedH = Math.max(S.storedH, S.page.h);
    markDirty();
  }

  function heatTab(sel) {
    const t = $(sel);
    t.classList.add('hot');
    clearTimeout(t._cool);
    t._cool = setTimeout(() => t.classList.remove('hot'), 2500);
  }

  // 手动加长、加宽（书页、推送页纸边的按钮）：视图不动，多出来的纸在下面 / 右边
  function extendPage(dir) {
    if (!S.page || blankNb()) return;
    if (dir === 'down') {
      S.pageH = Math.max(S.pageH, Math.min(PAPER_LIMIT, S.pageH + 700));
      S.page.h = S.pageH;
      S.storedH = S.pageH;
    } else if (dir === 'right') {
      S.page.xw = Math.min(PAPER_LIMIT, (S.page.xw || 0) + 400);
      S.W = W + S.page.xw;
      S.TW = S.W + S.M;
    } else {
      // 向上、向左：纸往外长，原来的内容坐标不动；把视图跟着挪，让新加的那块露出来
      const add = dir === 'up' ? 500 : 400, key = dir === 'up' ? 'oy' : 'ox';
      if ((S.page[key] || 0) + add > PAPER_LIMIT) { toast('这个方向不能再扩了'); return; }
      S.page[key] = (S.page[key] || 0) + add;
      S.X0 = -(S.page.ox || 0);
      S.Y0 = -(S.page.oy || 0);
      const v = S.view;
      S.view = clampView(dir === 'up' ? { s: v.s, tx: v.tx, ty: v.ty + add * v.s } : { s: v.s, tx: v.tx + add * v.s, ty: v.ty });
    }
    S.fitMode = null;
    redrawAll();
    markDirty();
  }

  function isFullscreen() { return Boolean(document.fullscreenElement || document.webkitFullscreenElement); }

  // 浏览器的全屏变了（比如用户用系统手势退出）：页面本来就只有纸，保持原样，要顶栏和工具栏就点右下角的「退出全屏」；
  // 被系统吞掉的触摸清掉，页面滚回原位
  function syncFullscreen() {
    resetInput();
    window.scrollTo(0, 0);
    setTimeout(() => { window.scrollTo(0, 0); resize(); }, 400); // Safari 退出全屏后地址栏还在动画，等它停了再量一次
  }

  function setCollapsed(on) {
    closeCard(); // 全屏、退出全屏：纸面挪了位置
    S.collapsed = on;
    store.set('bars', !on);
    document.body.classList.toggle('collapsed', on);
    if (on) { toggleDrawer(false); hideMenu(); }
    if (S.fitMode || on) S.fitMode = S.fitMode || 'width';
    resize();
    if (!on) setNbTitle(); // 顶栏上的本子名是全屏时排的（那时顶栏藏着、量不出宽度）：出来后重排，渐隐、滑到不一样的那段才对
    updateSegs();
    placeTools(); // 右下角那一条重新出来时，摆回拖到过的位置
    placeQ(); // 顶上的卡片让开左上角那一排（全屏）或顶栏（退出全屏）
  }

  // 全屏：能隐藏 Safari 界面就隐藏，同时收起上栏和工具栏，只留纸、左上角的本子名和右下角那一条
  function enterFullscreen() {
    const el = document.documentElement, req = el.requestFullscreen || el.webkitRequestFullscreen;
    if (req && !isFullscreen() && !isStandalone()) {
      try { const p = req.call(el); if (p && p.catch) p.catch(() => {}); } catch (e) { /* 不支持就只收起工具栏 */ }
    }
    setCollapsed(true);
  }

  function exitFullscreen() {
    if (isFullscreen()) {
      try { const p = (document.exitFullscreen || document.webkitExitFullscreen).call(document); if (p && p.catch) p.catch(() => {}); } catch (e) { /* ignore */ }
    }
    setCollapsed(false);
  }

  function isStandalone() {
    return Boolean(navigator.standalone) || (window.matchMedia && matchMedia('(display-mode: standalone)').matches);
  }

  // 右下角那一条：按住左端的把手拖到顺手的地方（用户：「黑笔和红笔的切换必须在画面右下角不太方便」），位置记在这台设备上。
  // 没拖过就留在右下角；屏幕转了、变小了放不下时拉回屏幕里，记着的位置不变，转回来还在原处
  function placeTools(l, t) {
    const bar = $('#tools');
    if (l === undefined) {
      const pos = store.get('toolsPos', null);
      if (!pos) return;
      [l, t] = pos;
    }
    if (!bar.offsetWidth) return; // 这一条没显示（退出了全屏）：等它出来再摆
    const bw = document.documentElement.clientWidth, bh = document.documentElement.clientHeight;
    Object.assign(bar.style, { left: clamp(l, 4, Math.max(4, bw - bar.offsetWidth - 4)) + 'px',
      top: clamp(t, TOP_SAFE, Math.max(TOP_SAFE, bh - bar.offsetHeight - 4)) + 'px', right: 'auto', bottom: 'auto' });
  }

  function initToolsBar() {
    const bar = $('#tools'), grip = $('#toolsGrip');
    let drag = null;
    grip.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      const [x, y] = ptOf(e), r = bar.getBoundingClientRect();
      drag = { x, y, l: r.left, t: r.top };
      try { grip.setPointerCapture(e.pointerId); } catch (err) { /* 有些浏览器不支持 */ }
    });
    grip.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const [x, y] = ptOf(e);
      placeTools(drag.l + x - drag.x, drag.t + y - drag.y);
    });
    const end = () => {
      if (drag) { const r = bar.getBoundingClientRect(); store.set('toolsPos', [Math.round(r.left), Math.round(r.top)]); placeVer(); placeQ(); } // 提示条、顶上的卡片让开挪过来的这一条
      drag = null;
    };
    grip.addEventListener('pointerup', end);
    grip.addEventListener('pointercancel', end);
    window.addEventListener('resize', () => placeTools());
    // 这一条变宽了（英文界面在摆好之后才换成英文、「AI」上的字变了……）：按记着的位置重新夹回屏幕里，右边不出屏幕
    if (window.ResizeObserver) new ResizeObserver(() => placeTools()).observe(bar);
    placeTools();
  }

  // 擦完一笔：指着的字全擦掉了的标注跟着收起（现算，见 gone）；红字问题擦掉了，回答它的圈号照样留在原处
  function endErase() {
    const er = S.erasing;
    S.erasing = null;
    const blue = er.ai || [];
    if (er.ids.length || blue.length) {
      const live = liveIds();
      const hid = er.ids.length ? S.page.ai.filter((a) => !(er.gone0 && er.gone0.has(a.id)) && gone(a, live)).length : 0;
      const rec = { t: 'erase', ids: er.ids };
      if (blue.length) rec.ai = blue; // 擦掉的蓝字：撤销时回到擦之前（原来划掉的仍是划掉）
      pushUndo(rec);
      if (hid) {
        renderAI();
        toast(`AI 的 ${hid} 条批注指着的字擦掉了，已收起（点撤销能找回）`, 3000);
      } else if (S.readsOn) drawReads(); // 那组笔迹擦掉了：它下面的小灰字跟着没了
      markDirty();
    }
    drawLive();
  }

  stage.addEventListener('pointerup', pointerEnd);
  stage.addEventListener('pointercancel', pointerEnd);
  stage.addEventListener('lostpointercapture', pointerEnd); // 系统接管触摸时，有时只有这个事件
  for (const type of ['touchstart', 'touchmove', 'touchend']) {
    stage.addEventListener(type, (e) => { if (e.cancelable) e.preventDefault(); }, { passive: false });
  }
  for (const type of ['gesturestart', 'gesturechange', 'gestureend', 'dblclick', 'contextmenu']) {
    document.addEventListener(type, (e) => e.preventDefault(), { passive: false });
  }

  function distToSeg(px, py, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
    const t = l2 ? clamp(((px - a[0]) * dx + (py - a[1]) * dy) / l2, 0, 1) : 0;
    return Math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy));
  }

  // 橡皮：一笔只擦一种。先碰到哪一种就擦哪一种——先碰到我的字，这一笔只擦我的字，旁边 Claude 的标记不动；
  // 先碰到 AI 的蓝字，这一笔只擦蓝字（整条擦掉），不碰我的字。还没碰到任何东西时不定
  function eraseAt(x, y) {
    const r = S.erasing.r, now = Date.now();
    if (!S.erasing.mode) {
      const db = blueNearest(x, y), di = inkNearest(x, y);
      if (Math.min(db, di) <= r) S.erasing.mode = db < di ? 'blue' : 'ink';
      // 荧光笔是铺在底下的一块黄底：够得着我的字、别的蓝字时先擦那些；只碰到荧光笔（空白处、印刷文字上的）才擦它
      else if (hlNearest(x, y) <= r) S.erasing.mode = 'blue';
    }
    if (S.erasing.mode === 'ink') {
      let hit = false;
      for (const st of inkStrokes()) {
        if (st.erasedAt) continue;
        const b = strokeBox(st);
        if (x < b[0] - r || x > b[2] + r || y < b[1] - r || y > b[3] + r) continue;
        if (strokeDist(st, x, y) <= r) { st.erasedAt = now; S.erasing.ids.push(st.id); hit = true; }
      }
      if (hit) drawInk();
    } else if (S.erasing.mode === 'blue' && eraseBlue(x, y, r)) renderAI();
    drawLive();
  }

  function strokeDist(st, x, y) { // 点到这一笔的距离
    const p = st.pts;
    if (p.length === 1) return Math.hypot(x - p[0][0], y - p[0][1]);
    let d = Infinity;
    for (let i = 1; i < p.length; i++) d = Math.min(d, distToSeg(x, y, p[i - 1], p[i]));
    return d;
  }
  function inkNearest(x, y) { // 离这一点最近的、看得见的我的字
    let d = Infinity;
    for (const st of inkStrokes()) {
      if (st.erasedAt) continue;
      const b = strokeBox(st);
      if (Math.max(b[0] - x, 0, x - b[2]) > d || Math.max(b[1] - y, 0, y - b[3]) > d) continue;
      d = Math.min(d, strokeDist(st, x, y));
    }
    return d;
  }

  // 橡皮擦到 AI 的蓝字：整条擦掉（长回答的圈号、页边批注、批改符号、圈、箭头……），撤销可以恢复。
  // 只认它自己画出来的地方（文字、符号、线、圈号），不认它指着的我的字。
  // 擦掉 = 记下 erasedAt 并当作划掉（各处本来就不算划掉的：发给 Claude 的旧批注、表决、排版、服务端出图），纸上不画
  function blueLive() {
    if (!S.aiVisible) return [];
    const live = liveIds();
    return S.page.ai.filter((a) => !a.erasedAt && !gone(a, live));
  }
  function blueNearest(x, y) { // 荧光笔不算在这里（见 hlNearest）
    let d = Infinity;
    for (const a of blueLive()) if (a.type !== 'highlight') d = Math.min(d, blueDist(a, x, y));
    return d;
  }
  function hlNearest(x, y) {
    let d = Infinity;
    for (const a of blueLive()) if (a.type === 'highlight') d = Math.min(d, blueDist(a, x, y));
    return d;
  }
  function eraseBlue(x, y, r) {
    let hit = false;
    for (const a of blueLive()) {
      if (a.erasedAt || blueDist(a, x, y) > r / 2) continue; // 一条蓝字是一个整体：要擦到它身上才算，挨得近的另一条不跟着没
      // 批改符号和另成一条短批注的它那句话（buildMarkNote，of 记着是哪个符号的）是一个整体：擦到哪个都一起擦，撤销一起回来
      for (const b of [a].concat(S.page.ai.filter((o) => o !== a && !o.erasedAt && ((a.of && o.id === a.of) || (o.of && o.of === a.id))))) {
        S.erasing.ai.push({ id: b.id, dismissed: Boolean(b.dismissed) });
        b.erasedAt = Date.now();
        b.dismissed = true;
      }
      hit = true;
    }
    return hit;
  }
  function ptBoxDist(b, x, y) { return Math.hypot(Math.max(b[0] - x, 0, x - b[2]), Math.max(b[1] - y, 0, y - b[3])); }
  function blueDist(a, x, y) { // 点到这条蓝字自己画出来的地方的距离（线类留 4 的余量）
    const lay = a.lay && [a.lay.x, a.lay.y, a.lay.x + a.lay.w, a.lay.y + a.lay.h];
    if (a.type === 'write' && isOpen(a)) return Math.min(...openRowBoxes(a).map((b) => ptBoxDist(b, x, y))); // 摊在纸上的一段：认它的字
    if (a.type === 'write') return Math.min(a.keepNote ? blueDist(a.from, x, y) : Infinity,
      isBadge(a) ? Math.max(0, Math.hypot(x - a.at[0], y - a.at[1]) - BADGE_R * paperScale(a)) : Infinity);
    if (isDot(a)) return Math.max(0, Math.hypot(x - a.dot.at[0], y - a.dot.at[1]) - DOT_R * paperScale(a)); // 收成小蓝点的短批注：只认那个点
    if (a.type === 'circle' && a.box) { // 只认圈线：圈里是我的字。沿着从圈心出发的方向量到圈线
      const b = a.box, cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, rx = (b[2] - b[0]) / 2 + 14, ry = (b[3] - b[1]) / 2 + 11;
      const d = Math.hypot((x - cx) / rx, (y - cy) / ry), p = Math.hypot(x - cx, y - cy);
      return Math.max(0, (d ? p * Math.abs(1 - 1 / d) : Math.min(rx, ry)) - 4);
    }
    let best = lay ? ptBoxDist(lay, x, y) : Infinity;
    if (a.type === 'arrow' && a.paths && a.paths[0]) { // 箭杆（两端连线）
      const n = (String(a.paths[0].d).match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
      if (n.length >= 4) best = Math.min(best, Math.max(0, distToSeg(x, y, [n[0], n[1]], [n[n.length - 2], n[n.length - 1]]) - 4));
      return best;
    }
    if (a.type === 'underline' && a.box) return ptBoxDist([a.box[0] - 4, a.box[3] + 2, a.box[2] + 4, a.box[3] + 14], x, y);
    if (a.type === 'highlight' && a.box) { // 荧光笔：画出来的那块黄底（和 buildMark 里一样大），没有字、没有符号
      const b = a.box, ey = Math.max(0, 22 - (b[3] - b[1])) / 2;
      return ptBoxDist([b[0] - 3, b[1] - 2 - ey, b[2] + 3, b[3] + 2 + ey], x, y);
    }
    if (BLOCK_TYPES.has(a.type) && a.hit) return ptBoxDist(a.hit, x, y); // 示意图、公式、图：占的那一整块
    if (a.sym && a.type !== 'strike') best = Math.min(best, ptBoxDist(a.sym, x, y)); // 符号本身（删除线压在我的字上，不算）
    return best;
  }

  // 重做（界面上叫「恢复」，英文 Redo；2026-11-16 用户定，细节暂定）：每页的重做记录挂在那一页的撤销记录（S.undo 那个数组）上，跟着它走——
  // 翻页、换本子、连续阅读时各页另存、转动这一页、别处改过重新载入，撤销记录怎么换、怎么清，重做记录就怎么换、怎么清。
  // 撤销一步时把重做要用的东西记进那一步（拿掉的那一笔、擦掉的时刻、改之前的值……），这一步挪进重做记录；重做时照着做回去、挪回撤销记录。
  // 撤销之后又有了新的动作（写、擦、采纳、✓ ×、清除本页批注、卡片上的红字……，凡是记进撤销的），重做记录清掉
  const redoOf = new WeakMap();
  function redoList(u = S.undo) {
    let r = redoOf.get(u);
    if (!r) { r = []; redoOf.set(u, r); }
    return r;
  }
  function pushUndo(rec) {
    S.undo.push(rec);
    redoList().length = 0;
    updateRedo();
  }
  // 「恢复」按钮（重做；右下角那一条、左侧工具栏各一个）：撤销过才能点，否则是灰的
  function updateRedo() {
    const r = redoOf.get(S.undo), off = !r || !r.length;
    for (const id of ['#redo', '#toolsRedo']) { const b = $(id); if (b) b.disabled = off; }
  }

  function undo() {
    lassoOff(); // 套索选中的取消（撤销、重做可能把选中的那几笔挪走、拿掉）
    let a = S.undo.pop();
    if (!a && S.readsOn) {
      // 刷新后普通撤销栈已清空，最近一次灰字更正仍可从这一页恢复。
      // 只在灰字显示着时：不然按一下撤销会改掉一条看不见的读法，用户不知道发生了什么。
      const r = (S.page?.reads || []).filter((entry) => entry?.fix).sort((x, y) => y.fix.at - x.fix.at)[0];
      if (r) a = readFixUndo(r);
    }
    if (!a) { toast('没有可以撤销的'); return; }
    undoRecord(a);
  }

  // 普通撤销用最后一步；清除批注的提示钮能指定那次清除，保留后来写的笔迹。
  function undoRecord(a) {
    if (a.t === 'readFix') restoreReadFix(a, false);
    else if (a.t === 'move') shiftSel(a, -1); // 套索挪动：这几笔和跟着走的蓝字挪回去
    else if (a.t === 'add') {
      a.st = S.page.strokes.find((s) => s.id === a.id) || a.st; // 重做时放回去的就是这一笔
      S.page.strokes = S.page.strokes.filter((s) => s.id !== a.id);
      // 这一笔压到、收成小蓝点的短批注：展开回来（浮出来时在上面写过红字的不展开：红字在小蓝点那张小卡片上）
      a.dots = {};
      for (const id of a.fold || []) {
        const it = S.page.ai.find((o) => o.id === id);
        if (it && it.dot && it.dot.by === a.id && !marksOf(it).length) { a.dots[id] = it.dot; delete it.dot; }
      }
      if (S.card && (a.fold || []).includes(S.card.id)) closeCard();
      // 这一笔压到、收回圈号的摊开的长回答：照原样摊回去（之后用户自己又摊开过的不动；之后又到了重写的一段、
      // 摊的那几行已经不是现在的样子了的也不动——见 sameOpenSrc）
      for (const id of Object.keys(a.wfold || {})) {
        const it = S.page.ai.find((o) => o.id === id);
        const folded = a.wfold[id];
        if (it && !isOpen(it) && !it.moved && !it.erasedAt && answerTiers(it).current === folded.tier) {
          it.spread = JSON.parse(JSON.stringify(folded.spread));
        }
      }
    } else if (a.t === 'tier') {
      restoreTier(S.page.ai.find((o) => o.id === a.id), a.before);
    } else if (a.t === 'spread') { // 卡片上点的「摊在纸上」「收起」：回到原样（连同用户收起过的记号 shut）
      const it = S.page.ai.find((o) => o.id === a.id);
      if (it) {
        if (!a.from) delete it.spread; else if (sameOpenSrc(it, a.from) || (!it.moved && a.cardTier === answerTiers(it).current)) it.spread = JSON.parse(JSON.stringify(a.from));
        if (a.shut0) it.shut = true; else delete it.shut;
      }
      if (S.card && S.card.id === a.id) { const c = cardItem(); if (c) { updateCardActs(); placeCard(c); } }
    } else if (a.t === 'nfold') { // 短批注上点的「收成蓝点」「放回纸上」：回到原样（连同位置、细线）；它的小卡片开着就收起
      putNoteSnap(S.page.ai.find((o) => o.id === a.id), a.pre);
      if (S.card && S.card.id === a.id) closeCard();
    } else if (a.t === 'erase') {
      a.at = {}; // 擦掉的时刻：重做时照原样记回去（发给 AI 的书写过程里写着什么时候擦的）
      for (const st of S.page.strokes) if (a.ids.indexOf(st.id) >= 0) { a.at[st.id] = st.erasedAt; delete st.erasedAt; }
      for (const x of a.ai || []) { // 擦掉的蓝字（连同圈号）回来；原来划掉的仍是划掉
        const it = S.page.ai.find((o) => o.id === x.id);
        if (!it) continue;
        x.at = it.erasedAt;
        delete it.erasedAt;
        if (x.dismissed) it.dismissed = true; else delete it.dismissed;
      }
    } else if (a.t === 'flag') { // 采纳：回到原样
      const it = S.page.ai.find((o) => o.id === a.id);
      if (it) {
        a.next = Boolean(it[a.key]);
        if (a.prev) it[a.key] = true; else delete it[a.key];
      }
    } else if (a.t === 'verdict') { // ✓ / × 点错了
      const it = S.page.ai.find((o) => o.id === a.id);
      if (it) { a.next = it.verdict; if (a.prev) it.verdict = a.prev; else delete it.verdict; }
    } else if (a.t === 'cmark' || a.t === 'cerase') { // 长回答卡片上的红字：撤掉刚写的一笔，或找回擦掉的
      const it = S.page.ai.find((o) => o.id === a.a);
      if (it && Array.isArray(it.marks)) {
        if (a.t === 'cmark') {
          const k = it.marks.findIndex((m) => m && m.id === a.id);
          if (k >= 0) { a.mark = it.marks[k]; a.mi = k; }
          it.marks = it.marks.filter((m) => !m || m.id !== a.id);
        } else {
          a.at = {};
          for (const m of it.marks) if (m && a.ids.indexOf(m.id) >= 0) { a.at[m.id] = m.erasedAt; delete m.erasedAt; }
        }
        if (S.card && S.card.id === it.id) { drawCardInk(); updateCardActs(); }
        else toast('撤销的是卡片上的红字', 1800); // 卡片收着：纸上看不出来，说一句
      }
    }
    redoList().push(a);
    updateRedo();
    drawInk();
    renderAI(); // 落空的标注跟着回来
    markDirty();
  }

  // 重做：把最近撤销的那一步照原样做回去，挪回撤销记录（不清重做记录里更早撤销的几步）
  function redo() {
    lassoOff();
    const a = redoList().pop();
    if (!a) { toast('没有可以恢复的'); return; }
    const find = (id) => S.page.ai.find((o) => o.id === id);
    if (a.t === 'readFix') restoreReadFix(a, true);
    else if (a.t === 'move') shiftSel(a, 1); // 套索挪动：再挪过去
    else if (a.t === 'add') {
      if (a.st && !S.page.strokes.some((s) => s.id === a.id)) {
        S.page.strokes.push(a.st);
        for (const id of Object.keys(a.dots || {})) { const it = find(id); if (it && !it.dot && !it.erasedAt) it.dot = a.dots[id]; } // 压到的批注照旧收成小蓝点
        // 撤销以后才到的短批注落在这一笔底下：和写这一笔时一样收成小蓝点（撤销这一笔时它展开回来）
        const f = blankNb() && a.st.c !== 'r' ? foldUnder(a.st) : [];
        if (f.length) a.fold = Array.from(new Set((a.fold || []).concat(f)));
        // 压到的摊开的长回答：照旧收回圈号（撤销以后才摊开的、落在这一笔底下的，也收）
        const w = blankNb() && a.st.c !== 'r' ? foldOpenUnder(a.st) : null;
        if (w) a.wfold = Object.assign({}, a.wfold || {}, w);
      }
    } else if (a.t === 'tier') {
      restoreTier(find(a.id), a.after);
    } else if (a.t === 'spread') {
      const it = find(a.id);
      if (it) {
        if (!a.to) delete it.spread; else if (sameOpenSrc(it, a.to)) it.spread = JSON.parse(JSON.stringify(a.to));
        if (a.shut1) it.shut = true; else delete it.shut;
      }
      if (S.card && S.card.id === a.id) { const c = cardItem(); if (c) { updateCardActs(); placeCard(c); } }
    } else if (a.t === 'nfold') {
      putNoteSnap(find(a.id), a.post);
      if (S.card && S.card.id === a.id) closeCard();
    } else if (a.t === 'erase') {
      const now = Date.now();
      for (const st of S.page.strokes) if (a.ids.indexOf(st.id) >= 0) st.erasedAt = (a.at && a.at[st.id]) || now;
      for (const x of a.ai || []) {
        const it = find(x.id);
        if (!it) continue;
        it.erasedAt = x.at || now;
        it.dismissed = true;
      }
      if (S.card && (a.ai || []).some((x) => x.id === S.card.id)) closeCard(); // 开着的那张卡片的回答又擦掉了
    } else if (a.t === 'flag') {
      const it = find(a.id);
      if (it) { if (a.next) it[a.key] = true; else delete it[a.key]; }
    } else if (a.t === 'verdict') {
      const it = find(a.id);
      if (it) { if (a.next) it.verdict = a.next; else delete it.verdict; }
    } else if (a.t === 'cmark' || a.t === 'cerase') {
      const it = find(a.a);
      if (it) {
        if (a.t === 'cmark') {
          if (a.mark && !marksOf(it).some((m) => m.id === a.id)) {
            const ms = Array.isArray(it.marks) ? it.marks.slice() : [];
            ms.splice(Math.min(typeof a.mi === 'number' ? a.mi : ms.length, ms.length), 0, a.mark);
            it.marks = ms;
          }
        } else for (const m of marksOf(it)) if (a.ids.indexOf(m.id) >= 0) m.erasedAt = (a.at && a.at[m.id]) || Date.now();
        if (S.card && S.card.id === it.id) { drawCardInk(); updateCardActs(); }
        else toast('恢复的是卡片上的红字', 1800);
      }
    }
    S.undo.push(a);
    updateRedo();
    drawInk();
    renderAI();
    markDirty();
  }

  // -- 手指：单指平移，双指缩放，轻点圈号打开长回答的卡片
  function touchDown(e) {
    const [px, py] = ptOf(e);
    touches.set(e.pointerId, { x: px, y: py });
    try { stage.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    gestureStart();
    if (bigTouch(e)) gesture.big = true;
  }
  // 卡片开着时，这一下算不算明确地挪纸、缩放：一根手指挪过 CARD_PAN；几个触点（取头两个，和下面缩放用的一样）的间距或中点变过 CARD_PINCH
  function firmMove(pts, p0) {
    if (pts.length === 1) return Math.hypot(pts[0].x - p0[0].x, pts[0].y - p0[0].y) > CARD_PAN;
    const [a, b] = pts, [a0, b0] = p0;
    const dd = Math.hypot(a.x - b.x, a.y - b.y) - Math.hypot(a0.x - b0.x, a0.y - b0.y);
    const dm = Math.hypot((a.x + b.x - a0.x - b0.x) / 2, (a.y + b.y - a0.y - b0.y) / 2);
    return Math.abs(dd) > CARD_PINCH || dm > CARD_PINCH;
  }
  function touchMove(e) {
    const [px, py] = ptOf(e);
    touches.set(e.pointerId, { x: px, y: py });
    if (!gesture) return;
    const pts = Array.from(touches.values()), g = gesture, v0 = g.v0;
    if (bigTouch(e)) g.big = true;
    if (pts.length > 1 || Math.hypot(pts[0].x - g.p0[0].x, pts[0].y - g.p0[0].y) > SLOP) g.moved = true;
    // 卡片开着：明确地挪纸、缩放（firmMove）才收起，纸从这时起跟着手指走。搭在纸上的手掌、手环（常被认成两三个点）晃一点、
    // 接触面大得像手掌的：卡片不收，纸也不动（用户写字的手上戴手环）
    if (S.card) {
      if (g.big || !firmMove(pts, g.p0)) return;
      closeCard();
    }
    let v;
    if (pts.length === 1) {
      const dx = pts[0].x - g.p0[0].x, dy = pts[0].y - g.p0[0].y;
      v = { s: v0.s, tx: v0.tx + dx, ty: v0.ty + dy };
    } else {
      const a = pts[0], b = pts[1], a0 = g.p0[0], b0 = g.p0[1];
      const d0 = Math.hypot(a0.x - b0.x, a0.y - b0.y) || 1, d = Math.hypot(a.x - b.x, a.y - b.y);
      const s = clamp(v0.s * d / d0, S.fitS * 0.4, S.fitS * 8), k = s / v0.s;
      const m0x = (a0.x + b0.x) / 2 - stageRect.left, m0y = (a0.y + b0.y) / 2 - stageRect.top;
      const mx = (a.x + b.x) / 2 - stageRect.left, my = (a.y + b.y) / 2 - stageRect.top;
      v = { s, tx: mx - (m0x - v0.tx) * k, ty: my - (m0y - v0.ty) * k };
    }
    S.view = clampView(v);
    S.fitMode = null;
    previewView();
  }
  function touchUp(e) {
    const g = gesture;
    touches.delete(e.pointerId);
    if (touches.size) { gestureStart(); return; }
    gesture = null;
    // 轻点：手指抬起（系统取消的触摸不算：pointercancel、lostpointercapture），一根手指，不到 0.45 秒，距离由 moved 管。
    // 卡片开着时接触面大得像手掌的也不算（旁证，见 PALM_SIZE）
    if (g && e.type === 'pointerup' && !g.moved && g.single && performance.now() - g.t < TAP_MS && !penJustUsed()
      && !(S.card && (g.big || bigTouch(e)))) {
      // 手指连点两下不再切换「整页 / 适配宽度」（2026-11-16 用户定去掉）：这是个看不见的手势，用户是碰巧撞上的，画面突然跳变；
      // 轻点还要用来收卡片、点圈号、点小蓝点，连点的机会多。切换在「⋯」菜单里
      if (!tapAiItem(...ptOf(e), !g.big && !bigTouch(e))) {
        closeCard(); // 手指点纸上别处：卡片收起（手指落下时不收：可能是搭上来的手掌，见 document 上的 pointerdown）
      } else if (S.card || S.qLocal?.kind === 'readFix') { redrawAll(); return; } // 点开了卡片（相邻页上的圈号：那一页已换成当前页）：不按屏幕中线再换页，换了卡片就收起了
    }
    if (!flowCheck()) redrawAll();
    landSoon(); // 连续阅读：挪到屏幕上的相邻页如果有 Claude 还没落下的回复，落下
  }
  function gestureStart() {
    const pts = Array.from(touches.values());
    gesture = { v0: Object.assign({}, S.view), p0: pts.map((p) => ({ x: p.x, y: p.y })), moved: gesture ? gesture.moved : false,
      single: (gesture ? gesture.single : true) && pts.length === 1, t: gesture ? gesture.t : performance.now(), big: gesture ? gesture.big : false };
  }

  stage.addEventListener('wheel', (e) => {
    e.preventDefault();
    closeCard(); // 挪动、缩放纸面：卡片收起
    const v = S.view;
    if (e.ctrlKey) {
      const k = Math.exp(-e.deltaY * 0.01), s = clamp(v.s * k, S.fitS * 0.4, S.fitS * 8), kk = s / v.s;
      const [ex, ey] = ptOf(e), mx = ex - stageRect.left, my = ey - stageRect.top;
      S.view = clampView({ s, tx: mx - (mx - v.tx) * kk, ty: my - (my - v.ty) * kk });
    } else {
      S.view = clampView({ s: v.s, tx: v.tx - e.deltaX, ty: v.ty - e.deltaY });
    }
    S.fitMode = null;
    if (!flowCheck()) redrawAll();
    ensureNeighbors();
    landSoon();
  }, { passive: false });

  // ------------------------------------------------------------ 发给 AI 的图

  // 只画一张：交的这一块（消息里列的就是它，Claude 给的 box 也按它的像素算）。以前另画的整页概览已去掉。
  // extra：再标上的编号（发送时列出的旧批注 a1、a2……）
  function renderForAI(sel, groups, extra, mark, whole = false, baseForReads = false) {
    const labelled = groups.filter((g) => (whole || g.inSel) && !fullyErased(g)).concat(extra || []);
    // 长边最多 1200 像素（认字看字帖，这张看版面和上下文），最多放大 3 倍
    const cw = sel.x1 - sel.x0, ch = sel.y1 - sel.y0;
    const sc0 = Math.min(3, 1200 / Math.max(cw, ch));
    const k = document.createElement('canvas');
    // 空白本子的快照可能又窄又高。按同一比例画，再向上取整容纳最后一个像素；反过来拿取整后的宽度定比例会裁掉页底。
    const blank = blankNb(), pixels = blank ? Math.ceil : Math.round;
    k.width = clamp(pixels(cw * sc0), 1, 1200);
    k.height = clamp(pixels(ch * sc0), 1, 1200);
    const sc = blank ? sc0 : k.width / cw;
    const kc = k.getContext('2d');
    kc.fillStyle = '#fff';
    kc.fillRect(0, 0, k.width, k.height);
    kc.setTransform(sc, 0, 0, sc, -sel.x0 * sc, -sel.y0 * sc);
    paintPaper(kc, {});
    const items = canvasAiItems(S.page);
    paintFigures(kc, items);
    // 笔迹用原来的画法（平板上显示的笔触改过，这张图不跟着改）
    for (const st of inkStrokes()) if (st.erasedAt) drawStrokeForAI(kc, st, ERASED); // 书写过程每次都附：擦掉的笔迹画成浅灰
    for (const st of inkStrokes()) if (!st.erasedAt) drawStrokeForAI(kc, st, inkOf(st));
    paintAiForModel(kc, items);
    const cropInfo = { ...sel, scale: sc, w: k.width, h: k.height };
    // 文档页、推送页、书里插的空白纸（不是空白本子）：号一律由服务画（让开印刷字，2026-12-10 乙，暂定），这里交不带号的图。
    // 空白本子照旧在这里画号；服务在交稿时才决定哪些组改标段号，底图沿用平板原画的笔触、书页和批注。
    const unlabeled = !blank;
    const base = !unlabeled && baseForReads && S.page.reads.some(r => r?.fix) ? k.toDataURL('image/png') : undefined;
    const missing = unlabeled ? undefined : paintLabels(kc, labelled, cropInfo, items);
    if (mark) { // 更正卡片与确认截图一样，用虚线指出有疑问的字；只画在截图上。
      kc.strokeStyle = AI;
      kc.lineWidth = 2.5;
      kc.setLineDash([8, 5]);
      kc.strokeRect(mark[0] - 8, mark[1] - 8, mark[2] - mark[0] + 16, mark[3] - mark[1] + 16);
    }

    // 认字用的「字帖」（每组笔迹统一字高排成一张）由电脑上的服务按存好的笔迹画
    return {
      crop: k.toDataURL('image/jpeg', 0.92),
      base,
      cropInfo: { ...cropInfo, x0: r1(sel.x0), y0: r1(sel.y0), x1: r1(sel.x1), y1: r1(sel.y1) },
      missing,
      unlabeled,
    };
  }

  function labelObstacles(items) {
    const boxes = [];
    for (const a of items) {
      if (a.erasedAt) continue;
      if (isOpen(a)) boxes.push(openBox(a));
      else if (isBadge(a)) boxes.push(badgeBox(a));
      else if (isDot(a)) boxes.push(dotBox(a));
      else {
        if (a.hit) boxes.push(a.hit);
        if (a.fig) boxes.push([a.fig.x, a.fig.y, a.fig.x+a.fig.w, a.fig.y+a.fig.h]);
        const L = a.lay;
        if (L) boxes.push([L.x, L.y, L.x+(L.w || 0), L.y+(L.h || (L.lines || []).length*(L.lh || 0)+(L.fs || 0)*.3)]);
        for (const lb of a.labels || []) boxes.push([lb.x, lb.y, lb.x+(lb.w || 0), lb.y+(lb.fs || 0)]);
        // 只有线条的批改符号也占位置，每条线单独留出外框。
        for (const path of a.paths || []) {
          const nums = String(path.d || '').match(/-?\d*\.?\d+(?:[eE][-+]?\d+)?/g) || [];
          const xs = [], ys = [];
          for (let i=1; i<nums.length; i+=2) { xs.push(+nums[i-1]); ys.push(+nums[i]); }
          if (xs.length) boxes.push([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]);
        }
      }
    }
    return boxes;
  }

  function paintLabels(ctx, groups, crop, items) {
    // 投递只保留取整的组框；两端都用这份坐标，避免半个像素改变取舍。
    const labels = groups.map(g => ({id: g.id, bbox: g.bbox.map(Math.round)}));
    const placed = LabelRoom.layout(labels, inkStrokes(), labelObstacles(items), crop);
    ctx.save();
    ctx.resetTransform();
    ctx.font = '600 13px -apple-system, "PingFang SC", sans-serif';
    ctx.textBaseline = 'alphabetic';
    ctx.lineWidth = 1;
    ctx.strokeStyle = '#c8c8c8';
    for (const {line} of placed) {
      if (!line) continue;
      ctx.beginPath();
      ctx.moveTo(line[0], line[1]);
      ctx.lineTo(line[2], line[3]);
      ctx.stroke();
    }
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    ctx.fillStyle = '#8a8a8a';
    for (const {id, box: [x,y,r]} of placed) {
      ctx.strokeText(id, x+2, y+12, r-x-2);
      ctx.fillText(id, x+2, y+12, r-x-2);
    }
    ctx.restore();
    const shown = new Set(placed.map(p => p.id));
    return groups.filter(g => g.id.startsWith('g') && !shown.has(g.id)).map(g => g.id);
  }

  function canvasAiItems(page) {
    const live = liveIds(page);
    return page.ai.filter((it) => !it.dismissed && !gone(it, live)).flatMap((it) => it.keepNote && !it.erasedAt ? [it.from, it] : [it]);
  }

  // 图和图注属于同一条，但只有图垫在笔迹下，图注和线要等笔迹画完再画。
  function paintFigures(ctx, items) {
    ctx.save();
    for (const it of items) {
      if (!it.fig || !it.img || it.erasedAt || it.type === 'write' || isDot(it)) continue;
      const im = figImage(it.img);
      if (!im.complete || !im.naturalWidth) continue;
      ctx.globalAlpha = it.verdict === 'no' ? 0.35 : 1;
      ctx.drawImage(im, it.fig.x, it.fig.y, it.fig.w, it.fig.h);
    }
    ctx.restore();
  }

  // 把图以外的批注画进画布：发给 Claude 的图、连续阅读时的相邻页（badges 为 false：圈号另画在批注层上）。
  // 收着的长回答画圈号，摊开的画那一段字；和服务器画的图（pages.py _draw_page）一样。
  // 模型读源码。按这次绘制用的字体找断点，整个过程只读数学式的落纸排版。
  function formulaLines(source, width, measureWidth) {
    const chars = Array.from(source), lines = [];
    for (let start = 0; start < chars.length;) {
      let end = start, cut = start, line = '';
      while (end < chars.length && chars[end] !== '\n') {
        const ch = chars[end];
        if (end > start && /[\s=+,\-\\]/u.test(ch)) cut = end;
        if (end > start && measureWidth(line + ch) > width) break;
        line += ch;
        end++;
      }
      if (end < chars.length && chars[end] !== '\n' && cut > start) end = cut;
      lines.push(chars.slice(start, end).join(''));
      start = end + (chars[end] === '\n' ? 1 : 0);
    }
    return lines;
  }

  function paintFormulaSource(ctx, tex, box) {
    if (!(box.w > 0 && box.h > 0)) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(box.x, box.y, box.w, box.h);
    ctx.clip();
    const width = (s) => ctx.measureText(s).width;
    for (let fs = 14; fs >= 9; fs--) {
      ctx.font = `${fs}px ${FONT}`;
      const lh = fs * 1.25, count = Math.max(0, Math.floor(box.h / lh));
      const lines = formulaLines('公式：' + tex, box.w, width);
      if (fs > 9 && (lines.length > count || lines.some((s) => width(s) > box.w))) continue;
      if (count && lines.length > count) {
        const last = Array.from(lines[count - 1]);
        while (last.length && width(last.join('') + '…') > box.w) last.pop();
        lines[count - 1] = last.join('') + '…';
      }
      lines.slice(0, count).forEach((s, i) => ctx.fillText(s, box.x, box.y + fs + i * lh));
      break;
    }
    ctx.restore();
  }

  function paintAiForModel(ctx, items, badges = true) {
    ctx.save();
    ctx.fillStyle = AI;
    ctx.strokeStyle = AI;
    ctx.lineCap = 'round';
    for (const it of items) {
      ctx.globalAlpha = it.verdict === 'no' ? 0.35 : 1; // 不采纳的建议：画淡
      ctx.fillStyle = ctx.strokeStyle = it.adopted ? ADOPTED : AI; // 采纳的画成深蓝：和几页一起交时服务器画的图一样（服务器那边也不画 ★）
      if (it.type === 'write') { // 长回答：摊开的画那一段字（和纸上一样）；收着的是圈号，没看过的实心（蓝底白字），看过的空心（白底蓝圈蓝字）
        if (isOpen(it)) { paintOpen(ctx, it); continue; }
        if (!badges || !isBadge(it)) continue;
        paintBadge(ctx, it, it.at);
        continue;
      }
      if (isDot(it)) { // 收成小蓝点的短批注：只画那个点（字照旧列在消息的「之前写过的批注」里）
        ctx.beginPath();
        ctx.arc(it.dot.at[0], it.dot.at[1], DOT_R * paperScale(it), 0, Math.PI * 2);
        ctx.fill();
        continue;
      }
      for (const p of it.paths || []) {
        try {
          if (p.cls === 'hl') { // 荧光笔：黄色半透明底
            ctx.save();
            ctx.fillStyle = 'rgba(255,229,106,.45)';
            ctx.fill(new Path2D(p.d));
            ctx.restore();
          } else {
            ctx.lineWidth = p.w || 2.2;
            ctx.setLineDash((p.cls === 'sbox' || p.cls === 'dash') && it.verdict !== 'yes' ? [7, 5] : []); // 还没同意的建议：虚线
            ctx.stroke(new Path2D(p.d));
            ctx.setLineDash([]);
          }
        } catch (e) { /* 旧浏览器 */ }
      }
      if (it.type === 'formula' && it.lay) {
        paintFormulaSource(ctx, it.tex || it.text || '', it.lay);
      } else if (it.lay) {
        ctx.font = `${it.lay.fs}px ${FONT}`;
        it.lay.lines.forEach((line, i) => ctx.fillText(line, it.lay.x, it.lay.y + it.lay.fs + i * it.lay.lh));
      }
      for (const lb of it.labels || []) { // 示意图里的字
        ctx.font = `${lb.fs}px ${FONT}`;
        ctx.fillText(lb.text, lb.x, lb.y + lb.fs);
      }
    }
    ctx.restore();
  }

  function padSel(sel, pad) {
    // 空白本子的批注也可能已经落在纸外；快照、整页和套索共用的裁框不能把刚算进去的内容夹掉。
    const blank = blankNb();
    return {
      x0: blank && sel.x0 < S.X0 ? sel.x0 - pad : clamp(sel.x0 - pad, S.X0, S.TW),
      y0: blank && sel.y0 < S.Y0 ? sel.y0 - pad : clamp(sel.y0 - pad, S.Y0, S.pageH),
      x1: blank && sel.x1 > S.TW ? sel.x1 + pad : clamp(sel.x1 + pad, S.X0, S.TW),
      y1: blank && sel.y1 > S.pageH ? sel.y1 + pad : clamp(sel.y1 + pad, S.Y0, S.pageH),
    };
  }

  // ------------------------------------------------------------ 点「AI」交上去，与回来的东西

  function payloadFor(groups, sel, imgs) {
    // 回答过的红笔问题，不再当新问题（faded 是以前发送时记下的「回答过」）
    const ans = answeredIds(), done = (g) => g.c === 'r' && redAnswered(g.strokes, ans);
    const prev = S.page.ai.filter((a) => !a.full && (a.text || (a.type === 'formula' && a.tex)) && !a.dismissed && a.type !== 'arrow' && !gone(a, liveIds()));
    return {
      nb: S.nb.id, page: S.idx, include_process: true, now: Date.now(),
      key: curKey() || undefined, // 这一页的键（2026-11-17）：服务按它找这一页现在是第几页，页序在别处改过也交对那一页
      // 文档页再带这一页是这本第几版时取的（和键配对，2026-12-20 C19）：这本在那之后换过版，服务按新旧页对照把键换成新版的再交，
      // 不交成新版里排在同一位置的别的页；那一页在新版里没了回 410 bookChanged。空白本子没有 gen，不带
      gen: curKey() ? curGen() : undefined,
      sel: { x0: sel.x0, y0: sel.y0, x1: sel.x1, y1: sel.y1 },
      crop: imgs.cropInfo, label_missing: imgs.missing, unlabeled: imgs.unlabeled || undefined, // 文档页：图上没号，服务来画
      page_size: { w: S.W, tw: S.TW, margin: M, h: S.pageH, x0: S.X0, y0: S.Y0 },
      rot: S.page.rot || 0, // Claude 看到的图是这一页转到多少度时画的
      // 有回头补的笔画的组另带 late（补了几笔）、lateAt（最后一次补的时刻）、tw（不算补的、写完的时刻），和服务端 pages.compute_groups 一样：
      // 书写过程里写成「其中 N 笔是 mm:ss 回头补的」，停顿、写了多久按 tw 算（prompt.build_timeline）
      groups: groups.map((g) => Object.assign({
        id: g.id, t0: g.t0, t1: g.t1, n: g.n, erased: g.erased, erasedAt: g.erasedAt,
        bbox: g.bbox.map(Math.round), inSel: g.inSel, revisit: g.revisit, red: g.c === 'r', answered: done(g) || undefined,
        ids: g.strokes.map((s) => s.id), version: readVersion(g.strokes), on: groupOn(g),
      }, g.late ? { late: g.late, lateAt: g.lateAt, tw: g.tw } : {})),
      // 之前写过的批注：短的是原话；长回答（圈号）带上圈号、问题和全文，消息里写成「圈号 n（问：q）：前 200 个字…」（prompt.fmt_prev）；
      // 卡片下面接着回过的各段（回应卡片上的红字）也带上；纸上的短批注收成的卡片标上 note（消息里写「原来是短批注」）
      // 摊在纸上的长回答标上 open（2026-11-17）：消息里写「摊在纸上」，图里是那一段字、不是圈号
      prev_notes: prev.map((a) => (a.type === 'write' ? Object.assign({ n: a.n, q: a.q, text: answerTiers(a).text }, fromNote(a) ? { note: true } : {},
        isOpen(a) ? { open: true } : {}, cardReplies(a).length ? { more: cardReplies(a).map((m) => Object.assign({ q: m.q, text: m.text }, m.redo ? { redo: m.redo } : {})) } : {}) : a.type === 'formula' ? a.tex || a.text : a.text)),
      // 和 prev_notes 一一对应的条目 id（2026-11-17）：服务按存好的这一页找到那一条，看是不是别的对话写的，消息里标出来
      prev_ids: prev.map((a) => a.id),
      // 收成小蓝点的短批注有几条（图里是没有数字的小蓝点）：消息里说一句那些点是什么（字照旧在上面的 prev_notes 里）
      dots: S.page.ai.filter((a) => isDot(a) && !a.erasedAt && !a.dismissed && !gone(a, liveIds())).length || undefined,
      images: { crop: imgs.crop, base: imgs.base },
    };
  }

  // 整页交才带修改建议的决定；套索按笔迹编号选组，图仍用整页。
  function prepare(sel, groups, ask, only) {
    sel = padSel(sel, 16);
    if (sel.x1 - sel.x0 < 24 || sel.y1 - sel.y0 < 24) sel = padSel(sel, 24);
    for (const g of groups) {
      if (only) g.inSel = g.strokes.some((s) => !s.erasedAt && only.has(s.id));
      else if (blankNb() && g.erased && g.n > g.erased) g.inSel = inSel(boxOf(g.strokes.filter((s) => !s.erasedAt)), sel);
      else g.inSel = inSel(g.bbox, sel);
    }
    const vs = ask ? verdictsOf(groups) : [];
    const imgs = renderForAI(sel, groups, vs, null, ask && !only, ask || only);
    return { sel, vs, imgs };
  }

  // 这组笔迹写在什么上面（给 Claude 判断角色）：书页的印刷内容上，还是纸上
  function groupOn(g) {
    if (S.bgImg && centerIn(g.bbox, [0, 0, W, S.baseH])) return 'doc';
    return 'paper';
  }

  // 要我点 ✓/× 的：修改建议，以及概念图上建议加的概念、连线、分组
  const VOTE_TYPES = new Set(['suggest', 'label', 'node', 'link', 'group']);

  // 这一页已经点了 ✓/×、还无法发送的修改建议，编号 s1、s2……（图里标在框的左上角）；near：之后在框旁边新写的组
  function verdictsOf(groups) {
    const gid = new Map();
    for (const g of groups) for (const s of g.strokes) gid.set(s.id, g.id);
    const meets = (p, q) => p[0] < q[2] && p[2] > q[0] && p[1] < q[3] && p[3] > q[1];
    return S.page.ai.filter((a) => VOTE_TYPES.has(a.type) && a.verdict && !a.sent && !a.dismissed && a.box).map((a, k) => {
      const z = [a.box[0] - 40, a.box[1] - 40, a.box[2] + 40, a.box[3] + 40], on = new Set(a.on || []);
      const ids = inkStrokes().filter((s) => !s.erasedAt && s.t0 > (a.t || 0) && !on.has(s.id) && meets(strokeBox(s), z)).map((s) => gid.get(s.id));
      return { a, id: 's' + (k + 1), bbox: a.box, near: Array.from(new Set(ids.filter(Boolean))).join('、') };
    });
  }

  // 用笔回应建议：起笔落在建议框里的一笔，打勾＝采纳，横划或叉（两笔交叉）＝不采纳。这一笔不留作笔迹，可以撤销
  function voteTarget(pt) { // 好几个框都包住这一点时（分组框里有概念、连线），取最小的那个
    const live = liveIds();
    let best = null, bestArea = Infinity;
    for (const a of S.page.ai) {
      if (!VOTE_TYPES.has(a.type) || a.sent || a.dismissed || !a.box || gone(a, live)) continue;
      const b = a.vbox || a.box, area = (b[2] - b[0]) * (b[3] - b[1]);
      if (pt[0] >= b[0] - 12 && pt[0] <= b[2] + 12 && pt[1] >= b[1] - 12 && pt[1] <= b[3] + 12 && area < bestArea) { best = a; bestArea = area; }
    }
    return best;
  }

  function gestureOnVote(st) {
    const a = st.pts.length ? voteTarget(st.pts[0]) : null;
    if (!a) return false;
    const g = Gesture.classify(st.pts);
    if (g === 'tick' || g === 'strike') { decide(a, g === 'tick' ? 'yes' : 'no'); return true; }
    if (g === 'diag') { // 叉：两笔斜线交叉；第一笔先当笔迹留着，第二笔来了再一起拿掉
      const d = S.lastDiag;
      if (d && d.item === a.id && performance.now() - d.t < 2500 && Gesture.crosses(d.pts, st.pts)) {
        S.page.strokes = S.page.strokes.filter((s) => s.id !== d.id);
        const k = S.undo.findIndex((u) => u.t === 'add' && u.id === d.id); // 第一笔留作笔迹时记的撤销也拿掉：打叉只算一步，撤销一次就回到没定
        if (k >= 0) S.undo.splice(k, 1);
        S.lastDiag = null;
        drawInk();
        decide(a, 'no');
        return true;
      }
      S.lastDiag = { item: a.id, id: st.id, pts: st.pts, t: performance.now() };
    }
    return false;
  }

  // 蓝字（不是建议）：在旁边画星号＝采纳（深蓝实线，再画一次取消），长回答在圈号旁画星号也是采纳。
  // 不要的蓝字用橡皮擦（撤销能找回）；以前横划过的（dismissed）照旧画成淡的
  function blueTarget(pt, pad) {
    const live = liveIds();
    let best = null, bestArea = Infinity;
    for (const a of S.page.ai) {
      if (a.erasedAt || VOTE_TYPES.has(a.type) || gone(a, live)) continue;
      const h = a.type === 'write' ? (isOpen(a) ? openBox(a) : isBadge(a) ? badgeBox(a) : null) : isDot(a) ? dotBox(a) : a.hit;
      if (!h) continue;
      const area = (h[2] - h[0]) * (h[3] - h[1]);
      if (pt[0] >= h[0] - pad && pt[0] <= h[2] + pad && pt[1] >= h[1] - pad && pt[1] <= h[3] + pad && area < bestArea) { best = a; bestArea = area; }
    }
    return best;
  }

  function gestureOnBlue(st) {
    if (st.pts.length < 2 || Gesture.classify(st.pts) !== 'star') return false;
    const b = Gesture.box(st.pts), a = blueTarget([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], 40);
    if (!a) return false;
    flag(a, 'adopted', !a.adopted, a.adopted ? '取消采纳' : '已采纳（可撤销）');
    return true;
  }

  function flag(a, key, on, msg) {
    pushUndo({ t: 'flag', id: a.id, key, prev: Boolean(a[key]) });
    if (on) a[key] = true; else delete a[key];
    renderAI();
    markDirty();
    toast(msg, 1800);
  }

  // 有回应指着的笔迹：红笔问题算回答过了（page：哪一页，默认当前页；req：这一轮的回应不算，给 lastQuestion 用）
  function answeredIds(page = S.page, req) {
    const s = new Set();
    for (const a of page.ai) if (!a.dismissed && !(req && a.req === req)) for (const x of [].concat(a.on || [], a.on2 || [])) s.add(x);
    return s;
  }
  // 一组红笔问题回答过了：那组的笔迹都有回应指着（ans 是 answeredIds 的结果；faded 是以前发送时记下的「回答过」）
  function redAnswered(strokes, ans) {
    return strokes.every((s) => s.faded || ans.has(s.id));
  }

  function decide(a, v) {
    const prev = a.verdict;
    if (v) a.verdict = v; else delete a.verdict;
    pushUndo({ t: 'verdict', id: a.id, prev });
    renderAI();
    markDirty();
    // 决定跟着下一次点「AI」带给 Claude（那一页没写新字也会带上）
    toast(!v ? '已取消' : v === 'yes' ? '已采纳，下次点「AI」时一并发出' : '不采纳，下次点「AI」时一并发出', 2600);
  }

  function setVerdict(it, v) { // ✓ × 钮：点一下定，同一个再点一下取消
    decide(it, it.verdict === v ? undefined : v);
  }

  // ✓ × 两个圆钮（2026-11-04 用户要回来的：框里画勾难画）：框右边放得下就放在右边、和框齐平，否则放在框上方右端。
  // 一页上几条建议的钮不叠（阶段 D1 修的：分组框和框里那条连线的钮原来各算各的，常叠在一处，点到的只会是排在前面的那条）：
  // 按 S.page.ai 的先后排，先来的在原处；后来的那组要是碰着前面的钮，挪到紧挨着自己那条建议的、离原处最近的空处
  const VB_R = 15, VB_GAP = 8;
  const vbPair = (x1, y) => [{ v: 'yes', x: x1, y, r: VB_R }, { v: 'no', x: x1 + 2 * VB_R + VB_GAP, y, r: VB_R }];
  function vbHome(b) { // 原来的位置：✓ 的圆心
    const r = VB_R, gap = VB_GAP;
    if (b[2] + gap + 4 * r + gap <= S.TW - 6) return [b[2] + gap + r, (b[1] + b[3]) / 2];
    return [b[2] - 3 * r - gap, b[1] - r - 10 >= S.Y0 + r ? b[1] - r - 10 : b[3] + r + 6];
  }
  // 紧挨着框 b 的几处（一对钮的 ✓ 圆心）：右边一列、上边一行、下边一行、左边一列，都和框隔一个小空
  function vbSpots(b) {
    const r = VB_R, gap = VB_GAP, step = r + gap / 2, out = [];
    for (let y = b[1] - r; y <= b[3] + r + 1e-6; y += step) out.push([b[2] + gap + r, y], [b[0] - gap - 3 * r - gap, y]);
    for (let x = b[2] - 3 * r - gap + 2 * step; x >= b[0] - 3 * r - gap - 2 * step; x -= step) out.push([x, b[1] - r - 10], [x, b[3] + r + 6]);
    return out;
  }
  // 让开的那组（第二部分加的，看得出归属）：挑紧挨自己框的空处时，离别的钮 VB_APART 以内的加价，尽量不和别的钮上下挨着排；
  // 让开了的那组画一条细虚线连到自己的框上（drawItem 里的 vlink），线的那头一个小点落在框边上
  const VB_APART = 70;
  function voteLayout() {
    const live = liveIds(), placed = [], out = new Map(), r = VB_R, room = 2 * r + 4;
    const clear = (x1, y) => vbPair(x1, y).every((c) => placed.every((q) => Math.hypot(c.x - q.x, c.y - q.y) >= room));
    const crowd = (x1, y) => vbPair(x1, y).some((c) => placed.some((q) => Math.hypot(c.x - q.x, c.y - q.y) < VB_APART));
    const onPaper = (x1, y) => x1 - r >= S.X0 + 2 && x1 + 3 * r + VB_GAP <= S.TW - 2 && y - r >= S.Y0 + 2 && y + r <= S.pageH - 2;
    for (const a of S.page.ai) {
      if (!VOTE_TYPES.has(a.type) || !a.box || a.sent || a.erasedAt || gone(a, live)) continue; // 画出钮来的那些（和 drawItem 一样）
      const b = a.vbox || a.box, home = vbHome(b);
      let at = home;
      if (!clear(...home)) {
        const d = (p) => Math.hypot(p[0] - home[0], p[1] - home[1]) + (crowd(...p) ? 200 : 0);
        const free = vbSpots(b).filter((p) => onPaper(...p) && clear(...p)).sort((p, q) => d(p) - d(q));
        if (free.length) at = free[0];
      }
      const pair = vbPair(...at);
      if (at !== home) pair.moved = true;
      placed.push(...pair);
      out.set(a.id, pair);
    }
    return out;
  }
  // 让开了的那组钮连到自己那条建议的框（b）的细线：从这对钮靠框的那一边到框边上最近的一点
  function vbLink(pair, b) {
    const P = [pair[0].x - pair[0].r, pair[0].y - pair[0].r, pair[1].x + pair[1].r, pair[1].y + pair[1].r];
    const pick = (a0, a1, b0, b1) => (a0 > b1 ? [a0, b1] : a1 < b0 ? [a1, b0] : [(Math.max(a0, b0) + Math.min(a1, b1)) / 2, (Math.max(a0, b0) + Math.min(a1, b1)) / 2]);
    const [px, bx] = pick(P[0], P[2], b[0], b[2]), [py, by] = pick(P[1], P[3], b[1], b[3]);
    return { from: [px, py], to: [bx, by] };
  }
  function verdictButtons(a) {
    return voteLayout().get(a.id) || vbPair(...vbHome(a.vbox || a.box));
  }
  // 点在哪个 ✓ / × 钮上（页面坐标）：钮挨得近时取最近的那个
  function voteButtonAt(x, y, finger = false) {
    const live = liveIds(), lay = voteLayout();
    let best = null, bestD = Infinity;
    for (const a of S.page.ai) {
      if (!VOTE_TYPES.has(a.type) || a.sent || a.dismissed || !a.box || gone(a, live)) continue;
      for (const vb of lay.get(a.id) || []) {
        const d = Math.hypot(x - vb.x, y - vb.y);
        if (d <= Math.max((vb.r + 12) * paperScale(a), finger ? 22 / S.view.s : 0) && d < bestD) { best = { a, v: vb.v }; bestD = d; }
      }
    }
    return best;
  }
  // 点了 ✓ × 钮：手指走 tapAiItem，笔走 commitStroke（这一点不留作笔迹）
  function tapVote(x, y, finger = false) {
    const hb = voteButtonAt(x, y, finger);
    if (!hb) return false;
    setVerdict(hb.a, hb.v);
    return true;
  }
  function penTapVote(st) {
    const b = strokeBox(st);
    return b[2] - b[0] <= 16 && b[3] - b[1] <= 16 && tapVote(st.pts[0][0], st.pts[0][1]);
  }
  // 用笔（电脑上是鼠标）点一下圈号：打开那条长回答的卡片；点一下小蓝点：那条短批注在旁边浮出来。这一点不留作笔迹。
  // 摊在纸上的一段长回答：黑笔点在它的字上，和点圈号一样打开卡片；红笔落在它的字上一律照常写字（2026-11-18 外部审查：小数点、
  // 短负号、小下标这种很小的红笔原来被当成「点开卡片」吞掉）——那是一段字，红笔是用来批它的，和短批注的字上写红字同一个道理。
  // 圈号、小蓝点上没有字可批，红笔点一下照旧是打开。
  // 空白本子里纸上的短批注（2026-11-18）：和摊开的一段一样——黑笔点在它的字上浮出它的小卡片（底下「收成蓝点」），这一点不留、
  // 也不算黑笔写到它上面（不自动收）；红笔落在它的字上照常写字
  function penTapBadge(st) {
    const b = strokeBox(st);
    if (b[2] - b[0] > 16 || b[3] - b[1] > 16) return false;
    const x = st.pts[0][0], y = st.pts[0][1];
    const a = badgeAtWorld(x, y) || dotAtWorld(x, y, S.page, DOT_R + DOT_HALO + 3)
      || (st.c !== 'r' ? openAtWorld(x, y, S.page, 0) : null) || (st.c !== 'r' && blankNb() ? noteAtWorld(x, y, S.page, 0) : null);
    if (!a) return false;
    tapBadge(a);
    return true;
  }

  // 建议框上的一行状态：发出后写采纳 / 正在应用，Claude 回报后写已改 / 无法修改；那次修改在平板上撤回了写已撤回；还没发的不写（看 ✓ × 钮）
  function voteStatus(a) {
    if (a.result && a.result.ok && a.result.edit && ((S.nb && S.nb.undone) || []).includes(a.result.edit)) return ['已撤回', 'undone'];
    if (a.result) return a.result.ok ? ['已修改', 'ok'] : ['无法修改' + (a.result.text ? '：' + a.result.text : ''), 'fail'];
    if (a.sent) return a.verdict === 'yes' ? [a.type === 'suggest' ? '正在应用…' : '已采纳', 'yes'] : ['不采纳', 'no'];
    return ['', '']; // 还没发：✓ × 钮的颜色就说明了定没定
  }

  // 这本里有新笔迹（Claude 上次看过之后新写或擦改）的页：others 是这一页以外的（这台手上的页码，从 0 起），
  // more 是这一页以外有几页（这台手上的页序过时了、不知道是第几页的也算），n 是一共几页。
  // 服务给了各页的键（2026-11-17）就按键认：页序在别处改过、这台还没刷新时，不把眼前这一页当成「别的页」，也不弄错是哪几页
  // 「先不带的页」和还排着只发圈中的页（2026-12-16，见 skipKeysFor）不算别的页：只有它们新写过时照只交这一页走。
  // queued：重放排着的那一项时给（{ once }）：按点「AI」那一刻选的「只这一次」算，不看现在的
  async function newPages(queued) {
    try {
      await flushSave();
      // key：眼前这一页（推送本子里按它发往的对话算「新写的」，2026-11-17）
      const ck = curKey(), choice = currentOnce(), nbId = S.nb.id, sid = queued ? queued.once : choice?.session.sid;
      const once = sid ? '&once=' + encodeURIComponent(sid) : '';
      const d = await (await api(`/api/new-pages?nb=${encodeURIComponent(nbId)}${once}${ck ? '&key=' + encodeURIComponent(ck) : ''}`)).json(), all = d.pages || [];
      if (Array.isArray(d.keys) && d.keys.length === all.length) {
        const skip = new Set(await skipKeysFor(nbId, ck, curGen()));
        const cur = curKey(), keys = d.keys.map(String).filter((k) => k !== cur && !skip.has(k));
        return { others: keys.map(indexOfKey).filter((i) => i >= 0 && i !== S.idx), more: keys.length, n: all.length };
      }
      const others = all.filter((i) => i !== S.idx);
      return { others, more: others.length, n: all.length };
    } catch (e) {
      return { others: [], more: 0, n: 0 };
    }
  }

  // ---- 分段计时（2026-12-15，只为事后看交页慢在哪，不改任何行为）：平板量两段——点「AI」到拿到服务的回话（resp_ms）、
  // 到这一轮第一笔蓝字落下（blue_ms），或回答到的时候那一页没开着（blue: 'not_open'），悄悄发给电脑，
  // 写进 data/metrics/prep.jsonl（server.py 的 api_prep_time）。tap 是点「AI」那一刻：{ at, hid, queued? }，由 check()、sendHere() 传给 send / sendAll；
  // 别处调用（比如选了对话以后的重试，那一段里有用户在选对话的时间）不带，就不计。
  // rounds：交出去了、还在等第一笔蓝字的几轮（编号 → { at 点的时刻, kind, queued, hid }），最多 PREP_KEEP 项，多了丢最早的；
  // hid：页面进过几次后台（iPad 上页面在后台时 performance.now() 可能停走），从点「AI」到量完之间进过的，那一行带 hidden: true
  const PREP = { rounds: new Map(), hid: 0 };
  const PREP_KEEP = 20;
  S.prepMs = 5000; // 悄悄发的那次请求最多等多久（毫秒，测试里调短）：挂着不回的请求占着同一个地址的连接名额，存页会排在它后面
  document.addEventListener('visibilitychange', () => { if (document.hidden) PREP.hid++; });
  const prepTap = (queued) => Object.assign({ at: performance.now(), hid: PREP.hid }, queued ? { queued: true } : {});

  // 悄悄发一行：连着电脑才发；不用 api()（它连不上时会去试别的地址、401 时会退回输访问码），
  // 不等它、不重发、不排队、不提示，连不上、超时、出错都算了
  function prepPost(row) {
    if (!S.online) return;
    const ctrl = new AbortController(), timer = setTimeout(() => ctrl.abort(), S.prepMs);
    try {
      fetch(API_BASE + '/api/prep-time', {
        method: 'POST', body: JSON.stringify(row), signal: ctrl.signal, cache: 'no-store',
        headers: Object.assign(TOKEN ? { 'X-Device': TOKEN } : { 'X-Access': CODE }, { 'X-Client': CID, 'Content-Type': 'application/json' }),
      }).catch(() => {}).finally(() => clearTimeout(timer));
    } catch (e) { clearTimeout(timer); }
  }

  // send / sendAll 拿到服务的回话（这一轮的编号）：发 resp_ms，记下这一轮、等它的第一笔蓝字。计时出错不碍交页
  function prepSent(tap, id, kind) {
    if (!tap || !id) return;
    try {
      id = String(id);
      const row = { id, resp_ms: performance.now() - tap.at, kind };
      if (tap.queued) row.queued = true;
      if (PREP.hid > tap.hid) row.hidden = true;
      prepPost(row);
      PREP.rounds.delete(id);
      PREP.rounds.set(id, { at: tap.at, kind, queued: Boolean(tap.queued), hid: tap.hid });
      while (PREP.rounds.size > PREP_KEEP) PREP.rounds.delete(PREP.rounds.keys().next().value);
    } catch (e) { /* 只是计时 */ }
  }

  // 这一轮第一次有看得见的蓝字落下了（landHere）：从表里拿掉，下一帧（画出来了）发 blue_ms
  function prepLanded(id) {
    try {
      const r = PREP.rounds.get(id);
      if (!r) return;
      PREP.rounds.delete(id);
      requestAnimationFrame(() => {
        try {
          const row = { id, blue_ms: performance.now() - r.at };
          if (PREP.hid > r.hid) row.hidden = true;
          prepPost(row);
        } catch (e) { /* 只是计时 */ }
      });
    } catch (e) { /* 只是计时 */ }
  }

  // 这一轮的回答到了，那一页却没开着（不是眼前这一页、也不在连续阅读的屏幕上）：记一句「没开着」，不再等它的蓝字
  function prepNotOpen(id) {
    try {
      if (!PREP.rounds.has(id)) return;
      PREP.rounds.delete(id);
      prepPost({ id, blue: 'not_open' });
    } catch (e) { /* 只是计时 */ }
  }

  // 发送这一页。套索只发选中的组，卡片红字和采纳决定随整页发送。
  // tap：点「AI」那一刻（分段计时，见 prepSent）；不带就不计
  // queued：重放排着的那一项时给（{ once: 点「AI」那一刻选的「只这一次」，没选是 '' }，2026-12-16）
  async function send(only, viewport, tap, queued) {
    const sentPage = S.page, retry = () => S.page === sentPage && send(only, viewport);
    if (!S.page || S.sending || localBlocked() || (!queued && targetGone(retry))) return;
    const nbId = S.nb.id, choice = queued ? null : currentOnce(), onceSid = queued ? queued.once || undefined : choice?.session.sid;
    if (!only && !viewport) viewport = { ...visiblePageWindow(), w: VW, h: VH };
    // 以前在小蓝点浮出的小卡片上写下、还没交的红字（旧数据）：先收成卡片，存好后随这次交上去（服务端按存好的页挑要交的卡片）。
    // 纸上的短批注被红笔批过不再收成卡片（2026-11-18，见 followupsToCards）
    if (!only) followupsToCards();
    if (numberReviewed(S.page)) markDirty();
    await flushSave(); // 服务器按存好的这一页做本机手写识别
    if (S.page !== sentPage || (!queued && currentOnce() !== choice)) return;
    // 等待存盘时仍可擦除或撤销；按此刻还在纸上的笔迹重新认出圈中的组。
    const groups = computeGroups(inkStrokes());
    const { sel, imgs, vs } = prepare(wholePageSel(), groups, !only, only);
    if (only && !groups.some((g) => g.inSel)) { toast('没有选中笔迹'); return; }
    // size：「AI」旁边那个开关选的档（2026-11-17），服务在消息里带一句这次要多长
    const body = Object.assign(payloadFor(groups, sel, imgs), { target: sendTargetArg(), once: onceSid, size: S.size,
      verdicts: vs.length ? vs.map((v) => ({ id: v.id, bbox: v.bbox.map(Math.round), ref: v.a.id, kind: v.a.type, text: v.a.text, verdict: v.a.verdict,
        on: v.a.onDoc ? 'doc' : 'mine', near: v.near || undefined })) : undefined });
    if (only) body.only = true;
    else body.viewport = viewport;
    S.sending = true;
    updateCheck();
    try {
      const r = await api('/api/send', { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });
      const res = await r.json();
      prepSent(tap, res.id, 'send'); // 分段计时：点「AI」到拿到回话（悄悄发，不等）
      finishOnce(choice);
      sentPage.lastSent = Date.now();
      startRound(res.id, nbId, res.target); // 「AI」按钮变成「已发送」；进度只写在按钮上（纸上不再有「已发给……」那一块）
      for (const v of vs) v.a.sent = true; // 决定带出去了：这几条画淡，钮不能再点
      // 卡片上的红字跟着交上去了（服务端按存好的这一页挑的、画成了图）：记下这一轮，圈号上的红点没了
      if (markCardsSent(sentPage, res.cards, res.id) && sentPage === S.page) renderAI();
      if (vs.length) renderAI();
      markDirty();
      const receipt = only ? `已把选中的发给「${sentName(res)}」` : `已发给「${sentName(res)}」`;
      const replaced = !only && res.replaced > 0;
      sentNotice(receipt, replaced ? 4000 : 2200, S.nb?.id === nbId, replaced);
      catchUpSend(res.id);
      return true; // 交出去了（排着的那几页据此从队里拿掉，阶段 3）
    } catch (e) {
      if (e.data?.onceGone) finishOnce(choice);
      if (e.data?.bookChanged) { bookChanged(); return e; } // 这本换了版（2026-12-20 C19）：不是原对话断开，先认它
      if (!choice && !queued && e.status === 410 && (await refreshSessions(), targetGone(retry))) return e; // 刚断开：先问发往哪个对话
      sendFailed(e);
      return e;
    } finally {
      earlyRoundEvents.length = 0;
      S.sending = false;
      updateCheck(); // 没交出去：按钮还是原来的字（「AI」，或这本上一轮还没走完的那一步）
    }
  }

  // Claude 调用 ink_snapshot 时，把当前页（全部笔迹）传回去
  async function doSnapshot(rid) {
    if (!S.page) return;
    await flushSave();
    const groups = computeGroups(inkStrokes());
    let raw;
    if (blankNb()) raw = wholePageSel(true);
    else {
      let box = null;
      for (const g of groups) if (g.n > g.erased) box = box ? unionBox(box, g.bbox) : g.bbox;
      raw = box ? { x0: box[0], y0: box[1], x1: box[2], y1: box[3] } : { x0: S.X0, y0: S.Y0, x1: S.W, y1: S.pageH };
    }
    const { sel, imgs } = prepare(raw, groups);
    const body = Object.assign(payloadFor(groups, sel, imgs), { rid });
    try {
      await api('/api/snapshot', { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });
      toast('AI 看了一眼这一页', 1600);
    } catch (e) { /* 请求过期就算了 */ }
  }

  // Claude 用 ink_reply 写回的批注先存在服务器的待处理队列，打开这一页时取来落下。
  // 取的时候翻走了（服务器那边已经取走）：留在 held 里，那一页成为当前页、或在连续阅读时显示在屏幕上时再落
  const held = new Map(); // 本子#页 → 取来了、还没落下的待处理条目
  // 取来了、眼下没有页码可记的（那一页删掉了、那一本没开着；电脑那边已经取走）：按页的键和第几版收着，不落到顶上来的那一页上。
  // 开那一本、页序变了时 bringStowed 看一遍：那一页在，就放回 held。old：第几版对不上的也问一次电脑它现在是哪一页
  let stowed = [];
  const stowInk = (nb, key, gen, list) => { if (list.length) stowed.push({ nb, key: String(key), gen, list }); };
  function bringStowed(old) {
    const nb = S.nb, gen = nbGen(nb), at = new Map((nb.pageInfo || []).map((p, j) => [String(p.key), j])), rows = stowed;
    stowed = [];
    for (const r of rows) {
      if (r.nb !== nb.id) stowed.push(r);
      else if (r.gen !== gen) { if (old) reHold(r.nb, r.key, r.gen, r.list); else stowed.push(r); }
      else if (at.has(r.key)) { const k = nb.id + '#' + at.get(r.key); held.set(k, (held.get(k) || []).concat(r.list)); } else stowed.push(r);
    }
  }
  async function fetchPending(nbId, i) {
    let list = [];
    // 按手上那一页的键取（2026-11-17）：页序在别处改过、这台还没刷新时，不把别的页的回答取来落到这一页上
    // 书页再带 gen（取那一页时这本书更新过几次）：书在那之后更新过，服务按新旧页对照换成新版里的键再取
    const pk = S.nb && S.nb.id === nbId ? keyOfIndex(i) : '', pg = pk ? genOfIndex(i) : undefined;
    if (isTempKey(pk) || isTempNb(nbId)) return false; // 离线新建、还没建到电脑上的页：电脑上没有它的回答（阶段 2b）
    const q = pk ? '&key=' + encodeURIComponent(pk) + (typeof pg === 'number' ? '&gen=' + pg : '') : '';
    const opened = S.opens;
    try { list = await (await api(`/api/pending?nb=${encodeURIComponent(nbId)}&i=${i}${q}`)).json(); } catch (e) { return false; }
    // 里面有公式：先等 KaTeX 用到的字体载入，落下时量的宽度才对（landHere 是同步的，等不了）
    // 长回答里单独一行的 $$…$$ 也算（摊在纸上时要量公式多大，2026-11-17）
    const texes = (Array.isArray(list) ? list : []).flatMap((p) => (p && Array.isArray(p.items) ? p.items : [])).flatMap((it) => (!it ? []
      : it.type === 'formula' ? [String(it.tex || it.text || '')]
        : it.type === 'write' ? String(it.text || '').split(/\r?\n/).map((ln) => /^\s*\$\$(.+)\$\$\s*$/.exec(ln)).filter(Boolean).map((m) => m[1].trim()) : []));
    if (texes.length) await texFontsReady(texes);
    if (Array.isArray(list) && list.some((p) => p?.fullId) && document.fonts) {
      await document.fonts.load(`${NOTE_FS}px Xiaolai`, '回答').catch(() => {});
    }
    // 取的时候这本重新打开过（换了版、页序变了；2026-12-20 C19）：服务已经按键取走了，按取时那一页的键和 gen 换到它现在的页码再放，
    // 不按原来的页码放（那里现在可能是别的页）
    if (S.opens !== opened && pk && Array.isArray(list) && list.length) { await reHold(nbId, pk, pg, list, i); return true; }
    const key = nbId + '#' + i;
    S.pendingPages.delete(key);
    if (Array.isArray(list) && list.length) held.set(key, (held.get(key) || []).concat(list));
    return true;
  }

  // 换版以后某一页（取它时的键、gen）在这本现在的版本里是第几页（2026-12-20 C19）：问电脑（/api/notebook 带 key、gen，
  // 服务按新旧页对照换键、跟着改名，回 at）。回 { info（这本现在的样子）, at（那一页在新版里没了是 -1）, gone（电脑说找不到）}；
  // 连不上、出错时 info 是 null
  async function placeOf(nbId, key, gen) {
    if (!key) return { info: null, at: -1, gone: false };
    try {
      const info = await (await api(`/api/notebook?nb=${encodeURIComponent(nbId)}&key=${encodeURIComponent(key)}${typeof gen === 'number' ? '&gen=' + gen : ''}`)).json();
      const at = typeof info.at === 'number' ? info.at : -1;
      delete info.at;
      return { info, at, gone: at < 0 };
    } catch (e) { return { info: null, at: -1, gone: e.status === 404 }; }
  }

  // 取来了、还没落下的批注换到那一页现在的页码（取的时候正好重开了、换了页序，或重开前按旧页码记着的）：按取它时那一页的键和 gen 找。
  // 那一页没了、那一本没开着：按键收着（stowInk），不落到别的页上。文档页问不到（连不上）：过一会儿再问。
  // 问的时候页序又变了也不要紧：记下的是键，放回哪一页由 bringStowed 照这一刻手上的页序定。没有键的照旧按原来的页码 i 记着
  async function reHold(nbId, key, gen, list, i) {
    if (!list.length) return;
    if (!key) { const k = nbId + '#' + i; held.set(k, (held.get(k) || []).concat(list)); } else {
      let to = [nbId, key, gen];
      if (typeof gen === 'number') {
        const r = await placeOf(nbId, key, gen), p = r.info && r.at >= 0 ? (r.info.pageInfo || [])[r.at] : null;
        // 文档页问不到它现在在第几页（连不上），或问的时候平板又打开了更新的一版：过一会儿再问（2026-12-20 C19 独立审查第 1 条）
        if ((!r.info && !r.gone) || (p && S.nb && S.nb.id === r.info.id && nbGen(S.nb) > nbGen(r.info))) {
          setTimeout(() => reHold(nbId, key, gen, list, i), 5000);
          return;
        }
        if (p) to = [r.info.id, p.key, nbGen(r.info)];
      }
      stowInk(...to, list);
      if (S.nb) bringStowed();
    }
    if (S.page && held.has(pageKey())) landHere(); else landSoon();
  }

  // 换版以后整本重新打开，跟着原来那一页（2026-12-20 C19 第 ① 处；《产品定义》177「刚存过的那一页重新打开后还停在它上面」）：
  // 收到「已更新」「已撤回」、存字或翻页时发现换了版（syncOrder）、自己点「更新这本」、交稿时服务说换了版（bookChanged）都走这里。
  // 先存还没存上的（按旧键旧 gen，服务换键），再拿眼前这一页的键和 gen 问电脑它在新版里是第几页，打开到那里；
  // 它在新版里没了，停在原来位置附近的那一页（回 gone，由调的地方在屏幕上方说明）。同一时刻只办一次，后来的排在后面
  let reopenQ = Promise.resolve();
  function reopenFollow(id) {
    const p = reopenQ.then(() => followOpen(id));
    reopenQ = p.catch(() => {});
    return p;
  }
  async function followOpen(id) {
    const nb = S.nb;
    if (!nb) return null;
    await flushSave();
    if (S.nb !== nb) return null;
    const key = curKey(), gen = curGen(), idx = S.idx;
    let { info, at } = await placeOf(id, key, gen);
    if (!info) { try { info = await (await api('/api/notebook?nb=' + encodeURIComponent(id))).json(); } catch (e) { info = null; } }
    if (S.nb !== nb) return null;
    if (info) await rehomeSaves(nb.id, info, key, gen, at);
    if (S.nb !== nb) return null;
    // 取来了、还没落下的批注按「本子#页码」记着：记下各自那一页的键和 gen，重开以后换到新版的页码。
    // 先记一次「重开过」：这时还在路上的取批注请求，回来以后也按它那一页的键和 gen 放（fetchPending）
    S.opens = (S.opens || 0) + 1;
    const hold = [];
    for (const [k, v] of Array.from(held)) {
      const j = k.lastIndexOf('#');
      if (k.slice(0, j) !== nb.id) continue;
      const i = Number(k.slice(j + 1));
      hold.push({ v, i, key: keyOfIndex(i), gen: genOfIndex(i) });
      held.delete(k);
    }
    await openNotebook(info ? info.id : id, at >= 0 ? at : idx, info || undefined);
    for (const h of hold) await reHold(info ? info.id : id, h.key, h.gen, h.v, h.i);
    return { gone: Boolean(key) && at < 0 };
  }
  const goneText = () => `刚才那页已不在新版里，已切到第 ${S.idx + 1} 页`;

  // 换版重开前，存盘队列里还没存上的旧版的页（存不上在重试、断网；2026-12-20 C19 第 ③ 处）：换到新版的键、页码下排，
  // 翻到那一页时显示的就是它（openPage、连续阅读按本子信息的键和 gen 找存盘队列），不从电脑上取没有这几笔的那份。
  // 存的时候照旧带它原来的键和 gen（job.key、job.gen），服务按新旧页对照换键；显示、接着写按新版的（job.view）。
  // 在新版里找不到的（那一页没了）不动：存的时候服务另存、说明。正在路上的那一份不动
  async function rehomeSaves(oldId, info, key, gen, at) {
    const g1 = nbGen(info);
    if (typeof g1 !== 'number') return;
    for (const [k, job] of Array.from(pendingSaves)) {
      if ((job.nb !== oldId && job.nb !== info.id) || !job.key || typeof job.gen !== 'number' || job.gen === g1 || saveFlight.has(k) || replaying.has(k)) continue;
      const j = job.key === key && job.gen === gen ? at : (await placeOf(info.id, job.key, job.gen)).at;
      const p = j >= 0 ? (info.pageInfo || [])[j] : null;
      if (!p || pendingSaves.get(k) !== job || saveFlight.has(k)) continue;
      const view = { key: String(p.key), gen: g1 }, k2 = jobKey(info.id, view.key, j, g1);
      if (pendingSaves.has(k2)) continue;
      pendingSaves.delete(k);
      pendingSaves.set(k2, Object.assign(job, { i: j, view }));
      const row = keptHere.get(k);
      if (row) { keptHere.delete(k); keptHere.set(k2, row); }
      if (job.page) { pageKeys.set(job.page, view.key); pageGens.set(job.page, g1); }
    }
  }

  // 交稿时服务说这本已经换了版（410 bookChanged，2026-12-20 C19）：不是原对话断开，也不重试。整本重新打开、跟着原来那一页，
  // 屏幕上方说明这次没交出去（暂定：不显示服务那句「请重新打开……」，平板已经重新打开了）
  async function bookChanged() {
    if (!S.nb) return;
    const r = await reopenFollow(S.nb.id);
    if (!r) return;
    toast(r.gone ? `这本已更新，这次没发出去。${goneText()}` : '这本刚更新，这次没发出去。已切到新版这一页，请再发一次', 9000);
  }
  async function processPending() {
    if (!S.page || !S.nb) return;
    const nb = S.nb, i = S.idx;
    if (!(await fetchPending(nb.id, i))) return;
    if (S.page && S.nb === nb && S.idx === i) landHere();
    else landSoon();
  }

  // 落下当前页取来了的待处理条目（同步做完，中途不会换页）。长回答到了：圈号跳两下，屏幕上方说一句「Claude 回了 N 条」
  function landHere() {
    const key = pageKey(), list = held.get(key);
    if (!list || !list.length) return 0;
    held.delete(key);
    let answers = 0, who = 'Claude'; // 谁回的：服务带的作者里报了是哪个 AI 就用它（Gemini、Codex……），没带、没报的是 Claude
    const first = S.page.ai.length;
    for (const p of list) {
      if (!p || typeof p !== 'object') continue; // 不认识的条目：跳过
      if (p.fullKey && p.fullKey !== curKey()) continue; // 取队列时页序变了，全文还排在它自己那页
      if (Array.isArray(p.vsent)) { // 整本发送时带上了这一页的 ✓/× 决定：记成发过了
        for (const a of S.page.ai) if (p.vsent.includes(a.id)) a.sent = true;
        renderAI();
        markDirty();
        continue;
      }
      if (p.msent && typeof p.msent === 'object') { // 几页一起交时带上了这一页卡片上的红字：记下这一轮，红点没了
        if (markCardsSent(S.page, p.msent, p.req)) { renderAI(); markDirty(); }
        continue;
      }
      if (typeof p.lsent === 'number') { // 几页一起交带上了这一页：记下交到了哪一笔为止（以前给 noteFollowups 用，2026-11-18 起只是记着）
        markPageSent(S.page, p.lsent);
        markDirty(); // 手上这份可能早由事件改过、还没存：待处理队列取过就没了，这里一定存一次
        continue;
      }
      if (p.relocate) continue; // 对旧批注的判断（收起、挪动）：这个功能删了，这种条目直接跳过
      if (!Array.isArray(p.items)) continue; // 别的不认识的条目（比如以前的「回答上的批注发过了」）：跳过
      // 发出去之后这一页又转过：回复里的框、圈选框、笔迹分组的位置换算到现在的方向
      const conv = typeof p.rot === 'number' && p.rot !== (S.page.rot || 0) ? Turn.between(p.rot, S.page.rot || 0, S.baseH0) : null;
      const fix = (b) => (conv ? Turn.box(conv, b) : b);
      const s = p.sel || { x0: S.X0, y0: S.Y0, x1: S.W, y1: S.pageH };
      const T = {
        req: p.req, t: p.t, level: p.level, selBox: p.sel ? fix([s.x0, s.y0, s.x1, s.y1]) : [s.x0, s.y0, s.x1, s.y1], conv,
        author: authorOf(p), // 这一次是哪个对话写回的（2026-11-17）：抄到落下的每一条上，存进页面数据
        crop: p.crop || { x0: 0, y0: 0, x1: S.TW, y1: S.pageH, scale: 1 },
        groups: new Map(Object.keys(p.groups || {}).map((id) => [id, Object.assign({ bbox: fix(p.groups[id]) }, (p.gx || {})[id])])),
      };
      const all = p.items.filter((it) => it && typeof it === 'object');
      // 空白本子（阶段 D1）：自己找空白的那几种（短批注、图、公式、示意图）等这一轮里紧贴着字的符号（勾、叉、编号、下划线……）都落下了再找，
      // 免得先占了「行尾右边」那一格、把勾叉挤到批注后面去；同一种里照 Claude 写回的先后
      const late = blankNb() ? all.filter((it) => ROOM_TYPES.has(it.type)) : [];
      for (const it of all.filter((x) => !late.includes(x)).concat(late)) {
        if (onItem(it, T) === 'write') { answers++; who = clip((T.author && T.author.ai) || '', 12) || 'Claude'; }
      }
      if (all.some((it) => it.type !== 'read')) prepLanded(p.req); // 分段计时：这一轮第一笔看得见的蓝字（只落了读法的不算）
    }
    drawReads(); // 「AI 读到了什么」开着：新到的读法写上（只重画那几行小灰字，不打断正一个字一个字写出来的蓝字）
    if (answers) toast(`${who} 回了 ${answers} 条`, 3000);
    const saved = flushSave();
    if (!S.nb.local) {
      for (const a of S.page.ai.slice(first)) {
        if (isBadge(a) && cardNeedsFullPage(a.text)) placeFullAnswer(a, false, saved);
      }
    }
    return answers;
  }

  // 蓝字是谁写的（2026-11-17 用户定，《产品定义》第 2 节「纸是跨对话、跨 AI 的共同记忆」）：服务在待处理条目里带的 author
  // （对话的 sid、文件夹名 label、文件夹 cwd、哪个 AI）。每条各抄一份；平板上不显示，交给对话时服务据此说明哪几条不是它写的。
  // 没带的（这次改动以前的服务、没说是哪个对话写回的）返回 null，什么都不记
  function authorOf(p) {
    const a = p && p.author;
    if (!a || typeof a !== 'object' || typeof a.sid !== 'string' || !a.sid) return null;
    const out = { sid: a.sid };
    for (const k of ['label', 'cwd', 'ai']) if (typeof a[k] === 'string' && a[k]) out[k] = a[k];
    return out;
  }
  function withAuthor(o, T) {
    return T && T.author ? Object.assign(o, { author: Object.assign({}, T.author) }) : o;
  }

  // 连续阅读：这一页（第 i 页）有没有正显示在屏幕上（在画出来的相邻页里、和屏幕有重叠）；是的话返回它在 flowStrip 里的那一项
  function neighborOnScreen(i) {
    if (!S.flow || !S.page || !S.nb || i === S.idx) return null;
    const n = flowStrip().find((m) => m.i === i);
    if (!n) return null;
    const v = S.view, top = v.ty + (n.D + n.G.Y0) * v.s, bottom = v.ty + (n.D + n.G.pageH) * v.s;
    return bottom > 20 && top < VH - 20 ? n : null;
  }

  // 连续阅读：Claude 回在屏幕上看得见、但不是当前页的那一页上——取来，把那一页临时换成当前页落下，再换回来。
  // 换页用的是滑动换页的同一个办法（activate），屏幕上一点不动；正在写字、擦除、挪纸时等一会儿再落
  async function landNeighbor(i) {
    const nb = S.nb;
    if (!nb || !(await fetchPending(nb.id, i))) return;
    landSoon(0);
  }
  function landSoon(ms = 400) {
    clearTimeout(landSoon.timer);
    landSoon.timer = setTimeout(landVisible, ms);
  }
  function landVisible() {
    if (!S.flow || !S.nb || !S.page || S.replay || S.compare) return;
    for (const key of Array.from(S.pendingPages)) { // Claude 回过、还没取来的页：现在显示在屏幕上了就去取
      const [nbId, i] = [key.slice(0, key.lastIndexOf('#')), Number(key.slice(key.lastIndexOf('#') + 1))];
      if (nbId === S.nb.id && neighborOnScreen(i)) { S.pendingPages.delete(key); landNeighbor(i); return; }
    }
    if (held.has(pageKey())) landHere();
    const busy = S.cur || S.erasing || lassoBusy() || touches.size || gesture;
    for (const key of Array.from(held.keys())) {
      const [nbId, i] = [key.slice(0, key.lastIndexOf('#')), Number(key.slice(key.lastIndexOf('#') + 1))];
      if (nbId !== S.nb.id) continue;
      const n = neighborOnScreen(i);
      if (!n) continue;
      if (busy) { landSoon(600); return; } // 正在写字、擦除、画套索或拖、挪纸：等一会儿
      const back = S.idx;
      S.landing = true;
      try {
        if (!activate(n.i, n.ent, n.D)) return;
        landHere();
        const m = flowStrip().find((x) => x.i === back);
        if (m) activate(m.i, m.ent, m.D); // 换回原来那一页，屏幕不动
      } finally {
        S.landing = false;
        updateTargetRow();
      }
      redrawAll();
    }
  }

  // 等服务的事件（长轮询，一次最多等 20 秒），顺带知道连不连得上电脑。
  // 2026-11-25 改的两处（用户报的：「存到平板」存过一次之后，再存就只剩「这一页」、没有带什么可选，存下来的没有 AI 的蓝字——
  // 页面以为连不上电脑了）：
  // ① 一次没通不算断，隔一下马上再问一次，还不通才算连不上。把文件交给系统（下载、预览）、页面被切到后台那一下，
  //    浏览器会掐掉正等着的这个请求，电脑其实连得好好的。
  // ② 没通之后的请求不等待（wait=0），一通就恢复。原来还是等满 20 秒才知道通了：误判一次，「连不上电脑」要挂二十多秒，
  //    这当中再点「存到平板」走的就是连不上时的那条路。
  async function eventsLoop() {
    let misses = 0;
    for (;;) {
      try {
        // 「出门也能用」开着时给这一次请求定个时限（等事件的 20 秒再加 10 秒）：页面地址在外面的网络上可能一直挂着不回，
        // 挂住了就当连不上，试出门地址（见 api、reroute）。没开时和以前一样不设
        // lang：平板上选的界面语言，每次都带着报给服务（2026-12-13）：对话没明说、config.json 也没指定时，AI 读的话跟它走；服务只记在内存里，
        // 重启后靠下一次请求再知道（换语言时页面会重新加载，新的请求就带新的）
        const lang = window.InkLang && (window.InkLang.lang === 'en' || window.InkLang.lang === 'zh') ? `&lang=${window.InkLang.lang}` : '';
        const d = await (await api(`/api/events?since=${S.evSeq}&wait=${misses ? 0 : 20}${lang}`, awayCfg() ? { timeout: misses ? PROBE_MS : 30000 } : undefined)).json();
        misses = 0;
        const isFirst = S.evSeq === 0;
        S.evSeq = d.seq;
        if (!S.online) { // 连上了：顶上「连不上电脑」那句收起
          S.online = true; updateStatus(); refreshSessions(); loadCards(); loadOffers(false); refreshAway();
          if (carryOn() || store.get('offOps', false)) { renderNbList(); carryBack(); } // 带着走的本子（阶段 2b）：重放离线时排下的、补存、换回电脑上的
        }
        if (!isFirst) for (const ev of d.events) handleEvent(ev);
        // 刚打开（刷新）页面：以前的事件不再处理，只拿服务记着的最近几步，补上刷新前交的那一轮在刷新那会儿走到了哪（见 restoreRounds）
        else {
          restoreRoundEvents(d.events);
          // 对话列表是打开页面时取的（init），到这第一次取事件之间隔着载本子、载页的一两秒；这当中连上来的对话（服务刚重启时各个对话
          // 正陆续连回来）发的「对话变了」的事件就在这第一批里，而第一批不处理——列表里就一直缺着它，重新加载才好
          //（2026-11-19 用户报的：「原先的未打开的对话无法显示…在 reload 后恢复了正常」）。第一批里有这种事件就再取一次列表
          if (d.events.some((ev) => ev.type === 'sessions')) refreshSessions();
        }
      } catch (e) {
        if (e.message === '访问码不对') return;
        misses++;
        if (misses === 1 && S.online) { await new Promise((r) => setTimeout(r, 300)); continue; }
        if (S.online) { S.online = false; updateStatus(); keepNow(); if (carryOn()) renderNbList(); } // 离线时侧边栏把没带着的灰掉；手上没存的留到平板上
        await new Promise((r) => setTimeout(r, 3000));
      }
    }
  }

  // 这本发往哪个对话：绑了的那个（不在了是 gone）。没绑过的：只连着一个对话就是它（auto，第一次发送时记下）；
  // 连着不止一个：不替用户定（pick），第一次点「AI」时先弹出选对话的单子（2026-11-17 用户定：同一个文件夹下可能开着几个对话，
  // 最近活跃的那个不一定是该收的那个）
  // 推送本子里记了是谁推的页（2026-11-17 用户定）：在哪一页上点「AI」就发回推这一页的对话，那个对话不在了先问。
  // 不按整本的「这本发往」，按眼前这一页（S.idx）算：{ t（这一页发往的：改发过的是改发到的那个）, push（推它的）, moved（改发过） }。
  // 插入的空白纸、以前那本「Claude 推送」里没记是谁推的页：null（照整本的算）
  function pageTarget() {
    if (!S.nb || S.nb.kind !== 'board') return null;
    const pi = (S.nb.pageInfo || [])[S.idx];
    if (!pi || !pi.push || !pi.push.sid) return null;
    return { t: pi.to || pi.push, push: pi.push, moved: Boolean(pi.to) };
  }
  // 服务改了推送本子里各页发往谁（{页的键: 改发到的对话，没改发过是 null}）：手上的各页跟着改
  function applyPageTo(map) {
    for (const pi of (S.nb && S.nb.pageInfo) || []) {
      if (!pi || !pi.push || !Object.prototype.hasOwnProperty.call(map, pi.key)) continue;
      if (map[pi.key]) pi.to = map[pi.key];
      else delete pi.to;
    }
  }
  function nbTarget() {
    const pt = pageTarget(), ss = S.sessions || [];
    if (pt) { const s = ss.find((x) => x.sid === pt.t.sid); return s ? { s, page: pt } : { gone: pt.t, page: pt }; }
    const t = S.nb && S.nb.target;
    if (t) { const s = ss.find((x) => x.sid === t.sid); return s ? { s } : { gone: t }; }
    if (ss.length > 1) return { pick: true };
    const s = ss.find((x) => x.sid === S.defaultTarget);
    return s ? { s, auto: true } : {};
  }
  // 只记在这台设备打开的页面里。换本、翻页或设为只在本地就取消。
  let onceTarget = null;
  const targetPageKey = () => keyAt(S.nb, S.idx) || S.idx;
  function currentOnce() {
    if (onceTarget && (!S.nb || S.nb.local || S.nb.id !== onceTarget.nb || targetPageKey() !== onceTarget.key)) onceTarget = null;
    return onceTarget;
  }
  function finishOnce(choice) {
    if (choice && onceTarget === choice) {
      onceTarget = null;
      updateTargetRow();
    }
  }
  function effectiveTarget() { const t = nbTarget(); return t.s ? t.s.sid : null; }
  // 发送时带给服务的「发往」：只有这本已经选过对话（推送本子里记了是谁推的页也算）才带（就是那个）；没选过的不带，由服务定——
  // 只连着一个对话就发给它，连着不止一个（这台手上的对话列表可能旧了）服务不收、回话让这台先问
  const sendTargetArg = () => (S.nb && (S.nb.target || pageTarget()) && effectiveTarget()) || '';

  // 对话的叫法（抽屉里「这本发往」那一行、选对话的列表、「已发给……」的提示、导入面板的下拉框都用这一套）：
  // 项目文件夹的名字；名字相同、完整路径不同的文件夹，带上上一级文件夹的名字；同一个文件夹开着几个对话时，
  // 后面再加上最近在那个对话里打的一句话的开头（还没打过字的写什么时候开的）
  const pathKey = (s) => String(s.cwd || '').replace(/[\\/]+/g, '/').replace(/\/$/, '').toLowerCase() + '\n' + s.label;
  function parentName(cwd) {
    const parts = String(cwd || '').split(/[\\/]+/).filter(Boolean);
    return parts.length >= 2 ? parts[parts.length - 2] : '';
  }
  function folderTitle(s) {
    const clash = (S.sessions || []).some((x) => x.label === s.label && pathKey(x) !== pathKey(s));
    const up = clash ? parentName(s.cwd) : '';
    return up ? `${s.label}（${up}）` : s.label;
  }
  function targetName(s) {
    if ((S.sessions || []).filter((x) => pathKey(x) === pathKey(s)).length < 2) return folderTitle(s);
    const started = s.started && startText(s.started);
    const tag = s.hint ? `『${clip(s.hint, 10)}』` : started ? `（${started} 开的）` : `（${s.sid.slice(0, 4)}）`;
    return folderTitle(s) + tag;
  }
  // 对话是哪个 AI（2026-11-17，接别的 AI 的第一步：经 inkthink\mcp_server.py 接进来的 Codex、Gemini 等报自己是哪家；插件的对话服务记 Claude）。
  // aiOf：不是 Claude 的 AI 的名字，是 Claude（或没报）返回空。拿来判断「是不是别家的对话」（预览不了打过的话、排队久了提示去那边说一句），不拿来显示
  const aiOf = (s) => { const a = String((s && s.ai) || '').trim(); return a && !/^claude\b/i.test(a) ? a : ''; };
  // aiLabel：显示用的 AI 名字，每个对话都标（2026-12-15，用户把别的项目的页误交给了草稿纸的开发对话后要的「Claude 也标上」）。
  // 报了什么写什么（和别家一样：Codex、Gemini 报的就是这几个字，不带型号）；没报的是 Claude Code 插件的对话，写 Claude
  const aiLabel = (s) => String((s && s.ai) || '').trim() || 'Claude';
  // 抽屉里「这本发往」那一行、「已发给……」这类提示、导入面板的下拉框里对话的叫法：前面加上 AI 的名字（「Claude idea」「Codex paper」）
  function sessName(s) { return `${aiLabel(s)} ${targetName(s)}`; }
  // 「AI」左边那个发往小钮上的叫法：照旧只给别家的加 AI 名字（暂定，2026-12-15）。小钮是定宽的（132，竖屏 112），
  // 前面加「Claude 」竖屏就只剩「Claude …」，看不到是哪个文件夹；Claude 的名字标在单子里、抽屉那一行和提示里
  function btnName(s) { const ai = aiOf(s); return ai ? `${ai} ${targetName(s)}` : targetName(s); }
  // 头三次成功交页时多留两秒；整本或选区各算一次。
  function sentNotice(receipt, ms, visible = true, replaced = false) {
    const count = store.get('sentHints', 0);
    const hint = count < 3;
    if (hint) store.set('sentHints', count + 1);
    if (!visible) return;
    const replacement = '上次发的还没处理，已替换为本次内容';
    let msg = replaced ? replacement : receipt;
    if (hint) {
      const { lang, t } = window.InkLang;
      msg = t(receipt) + (lang === 'en' ? '. ' : '。') + t('回答通常要一两分钟，这期间可以接着写');
      if (replaced) msg += (lang === 'en' ? ' ' : '。') + t(replacement);
    }
    toast(msg, hint ? ms + 2000 : ms);
  }

  // 几页一起交的回话（/api/send-all）：发了几页、发给谁；一次最多 40 页，没带上的写「还有 N 页下次再发」（more，2026-12-16）
  const sentAllText = (res) => `已把 ${res.pages} 页发给「${sentName(res)}」` + (res.more > 0 ? `，还有 ${res.more} 页下次再发` : '');
  // 这一次实际交掉了哪几页的键：按服务回话里的 keys 认（2026-12-16）；旧的服务没给就是 null，由调用的人照旧猜
  const sentKeys = (res) => (Array.isArray(res && res.keys) ? res.keys.map(String) : null);

  function sendFailed(e) {
    // 旧版服务用插件名描述未连接；两种回话都显示同一句引导。
    const noSession = e.message === NO_SESSION || e.message === '没有连上的 Claude Code 对话。在电脑上打开一个装了 inkpad 插件的对话再试。';
    toast(noSession ? NO_SESSION : '无法发送：' + e.message, 6000);
  }

  function sentName(res) {
    const s = (S.sessions || []).find((x) => x.sid === res.target);
    return s ? sessName(s) : res.label;
  }
  function clip(t, n) { return t.length > n ? t.slice(0, n) + '…' : t; }
  const NO_SESSION = '还没有连上的对话：在电脑上的 Claude Code 对话里输入 /ink';
  const LOCAL_TARGET = '只在本地（不发给 AI）';
  function targetText() {
    if (S.nb && S.nb.local) return LOCAL_TARGET;
    const t = nbTarget();
    return t.s ? sessName(t.s) : t.gone ? `「${t.gone.label}」（已断开）` : t.pick ? '还没选（点「AI」时选）' : '还没有连着的对话';
  }
  // 推送本子里记了是谁推的页，那一行写「这一页发往」（眼前这一页发往谁，翻页跟着变）；只在本地是整本的设置，照旧写「这本发往」
  function targetRowHead() { return S.nb && !S.nb.local && pageTarget() ? '这一页发往：' : '这本发往：'; }
  function ago(sec) {
    if (!Number.isFinite(sec) || sec < 0) return '';
    return sec < 90 ? '刚刚' : sec < 3600 ? `${Math.floor(sec / 60)} 分钟前` : sec < 2 * 86400 ? `${Math.floor(sec / 3600)} 小时前` : `${Math.floor(sec / 86400)} 天前`;
  }

  // 用本地日历比较日期，夏令时切换的那天也能认出昨天。跨年的日期带年份。
  function dateText(ms, now, withTime) {
    if (!Number.isFinite(ms) || ms < 0) return '';
    const d = new Date(ms);
    if (!Number.isFinite(d.getTime())) return '';
    const hm = [d.getHours(), d.getMinutes()].map((n) => String(n).padStart(2, '0')).join(':');
    const day = (x) => Date.UTC(x.getFullYear(), x.getMonth(), x.getDate());
    const diff = (day(now) - day(d)) / 86400000;
    const year = d.getFullYear() === now.getFullYear() ? '' : `${d.getFullYear()}年`;
    if (diff === 0) return `今天 ${hm}`;
    const label = diff === 1 && !year ? '昨天' : `${year}${d.getMonth() + 1}月${d.getDate()}日`;
    return withTime ? `${label} ${hm}` : label;
  }
  function startText(ms, now = new Date()) { return dateText(ms, now, true); }
  function whenText(ms, now = new Date()) { return dateText(ms, now, false); }

  // 连着的对话按项目文件夹分组：最近有人打字的文件夹在前，组里最近打字的在前（服务给的列表本来就是最近打字的在前）
  // 这本是从电脑上的文件导入的：那份文件所在的文件夹（或它的上级）开着对话的，排在最前、标出来（near；离文件最近的文件夹在前）
  const normDir = (p) => String(p || '').replace(/[\\/]+/g, '/').replace(/\/$/, '').toLowerCase();
  function sessionGroups(ss) {
    const groups = new Map(), src = normDir(S.nb && S.nb.sourceDir);
    for (const s of ss) {
      const k = pathKey(s), cwd = normDir(s.dir || s.cwd);
      if (!groups.has(k)) groups.set(k, { title: folderTitle(s), items: [], near: src && cwd && (src + '/').startsWith(cwd + '/') ? cwd.length : 0 });
      groups.get(k).items.push(s);
    }
    return Array.from(groups.values()).sort((a, b) => b.near - a.near); // 排序是稳定的：其余的照旧（最近有人打字的在前）
  }

  // 选这本发往哪个对话。按文件夹分组，文件夹名做小标题；每个对话一行两行字：
  // 最近在那个对话里打的一句话（还没打过字的照写），下面小字写什么时候开的、多久前活跃、执行过 /ink 没有；现在发往的打 ✓。
  // 最下面隔开一项「不发给 AI（只在本地）」：选了这本就只在本地；只在本地时再选一个对话，就取消只在本地、发往那个对话。
  // why 写在顶上（原对话不在了时）；then 选好对话后接着做（比如接着发送），选了只在本地就不接着做
  function openTargetPick(why, then, allowOnce = true) {
    hideMenu();
    closeFolderPick();
    const ss = S.sessions || [], local = Boolean(S.nb && S.nb.local), cur = local ? null : effectiveTarget(), list = $('#targetPickList');
    // 推送本子里记了是谁推的页：选的是这一页和同一个对话推的那些页发往哪（2026-11-17）
    $('#targetPickHead').textContent = why || (!local && pageTarget() ? '这个对话推送的页发往哪里' : '这本发往哪个对话');
    list.innerHTML = '';
    const choice = currentOnce(), nb = S.nb?.id, key = targetPageKey();
    const samePage = () => nb && nb === S.nb?.id && key === targetPageKey();
    if (choice && allowOnce) {
      const cancel = document.createElement('button');
      cancel.className = 'row';
      cancel.id = 'cancelOnce';
      cancel.textContent = '取消这一次';
      cancel.onclick = () => { finishOnce(choice); $('#targetPick').hidden = true; };
      list.appendChild(cancel);
    }
    if (!ss.length) {
      const d = document.createElement('div');
      d.className = 'row small';
      d.textContent = NO_SESSION;
      list.appendChild(d);
    }
    for (const g of sessionGroups(ss)) {
      const h = document.createElement('div'), name = document.createElement('span');
      h.className = 'tp-folder' + (g.near ? ' near' : '');
      name.setAttribute('data-lang-keep', ''); // 文件夹名是电脑上的名字，不翻译
      name.textContent = g.title;
      h.appendChild(name);
      if (g.near) { // 这本的原文件在这个文件夹里
        const tag = document.createElement('span');
        tag.className = 'tp-near';
        tag.textContent = '文件在这个文件夹里';
        h.appendChild(tag);
      }
      list.appendChild(h);
      for (const s of g.items) {
        const on = s.sid === cur, row = sessionRow(s, on, then, allowOnce, samePage);
        if (local || !allowOnce) { list.appendChild(row); continue; }
        const pair = document.createElement('div'), once = document.createElement('button');
        pair.className = 'tp-pair' + (on ? ' on' : '');
        pair.dataset.sid = s.sid;
        once.className = 'tp-once';
        const selected = choice?.session.sid === s.sid;
        once.textContent = selected ? '取消这一次' : '只这一次';
        once.setAttribute('aria-pressed', String(selected));
        once.onclick = () => {
          $('#targetPick').hidden = true;
          if (!samePage() || S.nb.local) return;
          if (selected) { finishOnce(choice); return; }
          onceTarget = { nb, key, session: s };
          updateTargetRow();
          if (then) check();
        };
        pair.append(once, row);
        list.appendChild(pair);
      }
    }
    const sep = document.createElement('div');
    sep.className = 'tp-sep';
    const lb = pickRow('tp-local', local);
    lb.id = 'tpLocal';
    lb.querySelector('.tp-l1').textContent = '不发给 AI（只在本地）';
    lb.addEventListener('click', () => { $('#targetPick').hidden = true; if (!local && samePage()) setLocal(S.nb, true); });
    list.append(sep, lb);
    $('#targetPick').hidden = false;
  }

  // 列表里的一行：上面一行字（.tp-l1）、下面一行小字（.tp-l2，可以没有），选中的白底加粗边框、右边打 ✓
  function pickRow(cls, on) {
    const b = document.createElement('button');
    b.className = `row ${cls}` + (on ? ' on' : '');
    const main = document.createElement('span'), l1 = document.createElement('span');
    main.className = 'tp-main';
    l1.className = 'tp-l1';
    main.appendChild(l1);
    b.appendChild(main);
    if (on) {
      const c = document.createElement('span');
      c.className = 'tp-check';
      c.textContent = '✓';
      b.appendChild(c);
    }
    return b;
  }

  function sessionRow(s, on, then, allowOnce, samePage) {
    const b = pickRow('tp-sess', on), l1 = b.querySelector('.tp-l1'), l2 = document.createElement('span'), ai = aiOf(s);
    b.dataset.sid = s.sid;
    if (s.hint) {
      l1.textContent = s.hint;
      l1.setAttribute('data-lang-keep', ''); // 你打的字，不翻译
    } else {
      // 别的 AI 的对话（经 MCP 接进来的）报不了在那里打过什么：不说「还没打过字」（2026-11-17）
      l1.textContent = ai ? '无法预览对话内容' : '还没发过消息';
      l1.classList.add('none');
    }
    l2.className = 'tp-l2';
    // 什么时候开的：插件报来的（拿不到就不写这一段，不编）
    const started = s.started && startText(s.started), idle = ago(s.idle);
    l2.appendChild(textSpan(aiLabel(s), 'tp-ai', true)); // 哪个 AI：每个对话都标，Claude 也标（2026-12-15）；名字不翻译
    for (const fact of [started && `${started} 开的`, idle && `${idle}活跃`, s.ink && '执行过 /ink']) {
      if (fact) l2.appendChild(textSpan(fact));
    }
    b.querySelector('.tp-main').appendChild(l2);
    b.addEventListener('click', async () => {
      $('#targetPick').hidden = true;
      const choice = currentOnce();
      if (samePage() && await chooseTarget(s.sid) && samePage()) {
        if (allowOnce) finishOnce(choice);
        if (then) then();
      }
    });
    return b;
  }

  // 在列表里选了一个对话：先记成发往它（那个对话刚断开就什么都不变），这本只在本地的再取消只在本地
  async function chooseTarget(sid) {
    const nb = S.nb;
    if (!nb || !sid || !(await bindTarget(sid)) || S.nb?.id !== nb.id) return false;
    return S.nb.local ? setLocal(S.nb, false) : true;
  }

  // 推送本子里记了是谁推的页：带上眼前这一页的键，服务改的是这一页所在的那一组（推它的对话还在：同一个对话推的那些页；
  // 不在了：原本也该发给它的那些页），回来的 pageTo 是改完各页发往谁；整本的「这本发往」不动
  async function bindTarget(sid) {
    if (!S.nb || !sid) return false;
    try {
      const nbId = S.nb.id, key = pageTarget() ? curKey() : '';
      const r = await (await api('/api/notebook/target', { method: 'POST', body: JSON.stringify(key ? { nb: S.nb.id, sid, key } : { nb: S.nb.id, sid }),
        headers: { 'Content-Type': 'application/json' } })).json();
      if (S.nb?.id !== nbId) return false;
      S.nb.target = r.target;
      if (r.pageTo) applyPageTo(r.pageTo);
    } catch (e) {
      toast('无法切换：' + e.message, 4000);
      return false;
    }
    updateTargetRow();
    return true;
  }

  // 这本绑定的对话不在了：先问发往哪个对话（列表最下面照样有「只在本地」），选好后接着做 then；
  // 没有连着的对话时不拦（发送时会提示）；只在本地的本子不问（发送前已经拦下）
  // 这本还没选过对话、又连着不止一个对话（pick）：也先问（2026-11-17 用户定），选的那个记成这本的对话
  // 推送本子里记了是谁推的页（2026-11-17）：话里说的是推这一页的那个对话（改发过的说改发到的那个），选了以后原本也该发给它的页都改发
  function targetGone(then, allowOnce = true) {
    if (allowOnce && currentOnce()) return false;
    const t = nbTarget();
    if ((S.nb && S.nb.local) || !(t.gone || t.pick) || !(S.sessions || []).length) return false;
    const why = !t.gone ? '这本还没选发往哪个对话。发往：'
      : !t.page ? `原对话「${t.gone.label}」已断开，请改发往：`
        : t.page.moved ? `原对话「${t.gone.label}」已断开，原本发给它的页改发往：`
          : `推送此页的对话「${t.gone.label}」已断开，它推送的页改发往：`;
    openTargetPick(why, then, allowOnce);
    return true;
  }

  // 服务说的「第 i 页」（key 是它的键）在不在这台手上：当前页、连续阅读取来的相邻页；在就返回那份页面数据，不在是 null。
  // 带了键就按键认（2026-11-17）：页序在别处改过、这台还没刷新时，不记到别的页上；没带键的（旧服务）照旧按页码
  function pageInHand(i, key) {
    if (!key) return (i === S.idx ? S.page : (S.flowCache.get(i) || {}).page) || null;
    if (S.page && curKey() === String(key)) return S.page;
    for (const [j, e] of S.flowCache) if (e.page && keyOfIndex(j) === String(key)) return e.page;
    return null;
  }

  const earlyRoundEvents = [];
  function handleEvent(ev) {
    carryEvent(ev); // 带着走的本子：这一页、这一本有更新，后台重取（阶段 2b）
    // 回话和事件走两个请求，桥可能先报了叫醒失败，平板还没拿到这次投递的编号。
    if (S.sending && (ev.type === 'progress' || (ev.type === 'target' && ev.moved))) earlyRoundEvents.push(ev);
    if (ev.type === 'sessions') {
      refreshSessions();
    } else if (ev.type === 'ai') {
      // 回在眼前这一页上没有：带了页的键按键认（2026-11-17；页序在别处改过、这台还没刷新时页码对不上）
      const here = Boolean(S.nb && ev.nb === S.nb.id && (ev.key ? String(ev.key) === curKey() : ev.page === S.idx));
      // 回在这一本别的页上（连续阅读时落在屏幕上相邻页上的也算）、纸上看得见的：页码旁出记号（只有读法的不出）
      if (S.nb && ev.nb === S.nb.id && !here && ev.what !== 'relocate' && ev.shown !== false) noteNewAns(ev.page, ev.key);
      // 那一页在这台手上是第几页（按键找；没带键、找不到的按服务说的页码）
      const mine = S.nb && ev.nb === S.nb.id && ev.key && indexOfKey(String(ev.key)) >= 0 ? indexOfKey(String(ev.key)) : ev.page;
      // 分段计时：纸上看得见的回答到了，那一页既不是眼前这一页、也不在连续阅读的屏幕上（换了本子也算）：记「没开着」
      if (ev.shown !== false && PREP.rounds.has(ev.req) && !here && !(S.nb && ev.nb === S.nb.id && neighborOnScreen(mine))) prepNotOpen(ev.req);
      if (here) processPending();
      else if (S.nb && ev.nb === S.nb.id && neighborOnScreen(mine)) landNeighbor(mine); // 连续阅读：那一页正显示在屏幕上，直接落下
      else if (ev.what !== 'relocate') { // 不在屏幕上：等翻到时落下（对旧批注的判断已删，不提示）
        if (S.nb && ev.nb === S.nb.id) S.pendingPages.add(ev.nb + '#' + mine); // 连续阅读时滑到屏幕上也落下（landVisible）
          if (ev.what === 'readConfirmed') return;
          toast(`AI 在别的页写了批注：${ev.label}`, 5000, '去看看', () => {
          if (S.nb && S.nb.id === ev.nb) noteJumpBack(); // 同一本里跳过去：输入页码的小框里能「回到」现在这一页
          openNotebook(ev.nb, ev.page);
        });
      }
    } else if (ev.type === 'folders') { // 抽屉里的文件夹改过了（这台或别的设备上）
      loadNotebooks().catch(() => {});
    } else if (ev.type === 'offers') { // 新文件提示：插件刚报上来新生成的文件（带文件名），或别处导入、忽略了一条
      loadOffers(Array.isArray(ev.names) && ev.names.length > 0);
    } else if (ev.type === 'fullEcho') {
      if (S.nb?.id === ev.nb && curKey() === ev.key) processPending();
    } else if (ev.type === 'fullPage') {
      loadNotebooks().catch(() => {});
      if (S.nb?.id === ev.nb) staleOrder(ev.nb);
    } else if (ev.type === 'show') {
      loadNotebooks(S.nb && S.nb.id);
      // 推来的页（2026-11-17 起进推它的对话所在项目文件夹自己的那本）：说是哪个文件夹的对话推的；新起的话不写 Claude
      const what = ev.nb && ev.nb.startsWith('book:') ? `AI 导入了《${ev.title}》`
        : ev.folder ? `「${ev.folder}」里的对话推送了一页：${ev.title}` : `一个对话推送了一页：${ev.title}`;
      toast(what, 8000, '打开', () => openNotebook(ev.nb || 'board', ev.page));
    } else if (ev.type === 'snapshot') {
      doSnapshot(ev.rid);
    } else if (ev.type === 'flush') {
      flushSave();
    } else if (ev.type === 'vsent') { // 整本发送带上了这几页的 ✓/× 决定：画淡，不再发
      if (!S.nb || ev.nb !== S.nb.id) return;
      for (const [k, ids] of Object.entries(ev.pages || {})) {
        const pg = pageInHand(Number(k), (ev.keys || {})[k]);
        if (!pg) continue;
        for (const a of pg.ai) if (ids.includes(a.id)) a.sent = true;
        if (pg === S.page) { renderAI(); markDirty(); }
      }
    } else if (ev.type === 'msent') { // 几页一起交带上了这几页卡片上的红字：红点没了（没开着的页，打开时由待处理队列合进去）
      if (!S.nb || ev.nb !== S.nb.id) return;
      for (const [k, cards] of Object.entries(ev.pages || {})) {
        const pg = pageInHand(Number(k), (ev.keys || {})[k]);
        if (markCardsSent(pg, cards, ev.req) && pg === S.page) { renderAI(); markDirty(); }
      }
      if (S.flow) drawNeighborBadges();
    } else if (ev.type === 'lsent') { // 几页一起交带上了这几页：手上有的页记下交到了哪一笔为止（没开着的页，打开时由待处理队列合进去）
      if (!S.nb || ev.nb !== S.nb.id) return;
      for (const [k, t] of Object.entries(ev.pages || {})) {
        const pg = pageInHand(Number(k), (ev.keys || {})[k]);
        if (markPageSent(pg, t) && pg === S.page) markDirty();
      }
    } else if (ev.type === 'progress') { // 这一轮到哪一步了（插件报来）
      onProgress(ev);
    } else if (ev.type === 'confirm' || ev.type === 'confirmed' || ev.type === 'ask' || ev.type === 'asked') {
      loadCards(); // 顶上的卡片：来了一张（问字迹、问话），或答过了一张（可能是在别的设备上答的）
    } else if (ev.type === 'target') { // 这本改发到别的对话了（第一次发送、/ink here、导入）；推送本子里改的是某一组页（pageTo）
      if (S.nb && S.nb.id === ev.nb) { S.nb.target = ev.target; if (ev.pageTo) applyPageTo(ev.pageTo); updateTargetRow(); }
      moveRound(ev);
    } else if (ev.type === 'updated') {
      // 文档原地更新了（AI 导入了新版，或接受了「替换旧版」）；平板上自己点的更新由 updateBook 处理
      if (S.selfUpdate && (S.selfUpdate === ev.nb || S.selfUpdate === ev.old)) { S.selfUpdate = null; return; }
      loadNotebooks(S.nb && S.nb.id === ev.old ? ev.nb : S.nb && S.nb.id);
      const msg = updateMessage(ev.title, ev.prev, ev.text);
      if (S.nb && (S.nb.id === ev.nb || S.nb.id === ev.old)) {  // 替换成新版本时本子可能改了名
        // 跟着原来那一页到它在新版里的位置（2026-12-20 C19 第 ① 处），不按原来的页码；它在新版里没了，说一句停在哪
        reopenFollow(ev.nb).then((r) => toast(r && r.gone ? `${msg}。${goneText()}` : msg, 8000));
      } else {
        toast(msg, 8000, '打开', () => openNotebook(ev.nb, 0));
      }
    } else if (ev.type === 'undone') { // 撤回了一次修改（这台上自己点的由 undoEdit 处理；别的设备上撤回的：这本重新打开）
      if (S.selfUpdate && (S.selfUpdate === ev.nb || S.selfUpdate === ev.old)) { S.selfUpdate = null; return; }
      if (S.nb && (S.nb.id === ev.nb || S.nb.id === ev.old)) reopenFollow(ev.nb).then((r) => { if (r && r.gone) toast(goneText(), 8000); }); // 跟着原来那一页（C19）
      else loadNotebooks().catch(() => {});
    } else if (ev.type === 'deleted') {
      if (S.nb && S.nb.id === ev.nb) openNotebook('scratch', 0);
      loadNotebooks(S.nb && S.nb.id !== ev.nb ? S.nb.id : 'scratch');
    }
  }

  // ------------------------------------------------------------ 「AI」按钮上的进度
  // 平时写「AI」（2026-11-14 从「检查」改名：用户说点它不一定是要检查，也可能是补充）。
  // AI →（排队中）→ 已发送 → Claude 在看 → 处理中 → 这一轮结束变回「AI」。进度只写在这个按钮上，纸上不另写。
  // 每本记自己最近交的那一轮：换到别的本子是那一本的样子。
  // 这本「只在本地」时按钮写「只在本地」、灰色带锁，点了只提示怎么取消，不发。
  // 几步谁先谁后：服务收下（sent）、对话正忙在排队（queued）、进了对话（delivered）、Claude 读了交上去的图（reading）、
  // 第一次写回草稿纸（replied）、改文件或跑命令（working）、这一轮结束（done）。按钮只往前走不往回退：
  // 改过文件后又读了一次图，还是「处理中」；写回了批注，至少是「Claude 在看」（写回之后可能还在接着改，不当作结束）
  const ROUND_RANK = { sent: 0, queued: 1, unreachable: 1, delivered: 2, reading: 3, replied: 3, working: 4, done: 5 };
  const IDLE_TEXT = 'AI';
  const SELECTION_TEXT = '只发选中的';
  const CHECK_TEXT = { sent: '已发送', queued: '排队中', unreachable: '未送达', delivered: '已发送', reading: 'Claude 在看', working: '处理中' };
  const LOCAL_TEXT = '只在本地';
  const LOCK_HTML = `<span class="ck-lock" aria-hidden="true">${iconSvg('lock')}</span>`; // 只在本地时字前面的那把锁
  const known = (o, k) => typeof k === 'string' && Object.prototype.hasOwnProperty.call(o, k); // 只认表里写了的那几步
  // 这一轮交给的是哪个 AI（2026-11-21 用户定：交给 Gemini 时按钮不该写「Claude 在看」）：对话在列表里就用它报的名字
  // （没报的是 Claude Code 插件的对话，写 Claude），记在这一轮上；列表里没有、也没记过的写「AI」
  function roundAi(r) {
    const s = (S.sessions || []).find((x) => x.sid === r.target);
    if (s) r.ai = clip(String(s.ai || '').trim(), 12) || 'Claude';
    return r.ai || 'AI';
  }
  const checkText = (k, r) => (k === 'reading' && r ? `${roundAi(r)} 在看` : CHECK_TEXT[k]);

  function catchUpSend(id) {
    for (const ev of earlyRoundEvents) {
      if (ev.type === 'progress' && ev.id === id) onProgress(ev);
      if (ev.type === 'target' && ev.moved.includes(id)) moveRound(ev);
    }
  }

  // 插件报来一步（服务转来的 progress 事件）。服务自己收下时也报一次 sent：那时按钮已经是「已发送」了，不用再管
  function onProgress(ev, replay = false) {
    // 也可能是另一台平板重交的。旧单已经撤掉，结束这一轮，不能在超时后说它还排着。
    const stage = ev.stage === 'dropped' ? 'done' : ev.stage;
    if (!S.mine.has(ev.id) || !known(ROUND_RANK, stage) || stage === 'sent') return;
    const r = S.rounds.get(S.mine.get(ev.id));
    if (!r || r.id !== ev.id || r.end === 'done') return;
    if (replay && r.lastProgress && (ev.t < r.lastProgress.t || (ev.t === r.lastProgress.t && ev.seq <= r.lastProgress.seq))) return;
    r.lastProgress = { t: ev.t, seq: ev.seq };
    advanceRound(r, stage, ev.t, replay);
  }

  // 交上去了（服务收下）：这本的新一轮从「已发送」开始，上一轮还没走完的不再显示
  // target：服务说交给了哪个对话（排队久了的提示按它是哪个 AI 定，见 armQueueHint）
  function startRound(id, nb, target, at = Date.now(), moveSeq = 0) {
    S.mine.set(id, nb);
    const old = S.rounds.get(nb);
    if (old) { clearTimeout(old.timer); clearTimeout(old.hintTimer); }
    const r = { id, nb, stage: 'sent', t: at, end: false, target: target || '', moveSeq };
    S.rounds.set(nb, r);
    armRound(r);
    saveRounds();
    updateCheck();
  }

  function moveRound(ev, at = Date.now(), replay = false) {
    const r = S.rounds.get(ev.nb);
    if (!r || !ev.moved?.includes(r.id)) return;
    if (replay && r.moveSeq === ev.seq && r.target === ev.target.sid) return;
    startRound(r.id, ev.nb, ev.target.sid, at, ev.seq);
    if (!replay && S.nb?.id === ev.nb) {
      const name = sentName({ target: ev.target.sid, label: ev.target.label });
      toast(`还没人接的 ${ev.moved.length} 页改发到「${name}」了`, 9000);
    }
  }

  // 刷新时只补最后一次改发之后的进展，原对话报过的「未送达」不能盖过新发往。
  function restoreRoundEvents(events) {
    const moves = new Map(), times = new Map();
    for (const ev of events) {
      if (ev.type === 'progress' && ev.stage === 'moved') times.set(ev.id, ev.t);
      if (ev.type === 'target' && ev.moved) {
        for (const id of ev.moved) moves.set(id, ev);
      }
    }
    for (const r of S.rounds.values()) {
      const move = moves.get(r.id);
      if (move) moveRound(move, times.get(r.id) || r.t, true);
    }
    for (const ev of events) {
      if (ev.type === 'progress' && ev.seq > (moves.get(ev.id)?.seq || 0)) onProgress(ev, true);
    }
  }

  // at：服务记下这一步的时刻（刷新后补上的几步是以前的事，等待时间不从补上的这一刻重新算）
  function advanceRound(r, stage, at, replay) {
    if (stage === 'done') r.end = 'done';
    else {
      r.end = false; // 等太久收回去以后又有了下一步（比如排队排得久）：接着显示
      if (ROUND_RANK[stage] >= ROUND_RANK[r.stage]) r.stage = stage === 'replied' ? 'reading' : stage;
      if (r.stage === 'unreachable' && !r.unreachableHinted) {
        r.unreachableHinted = true;
        if (S.nb?.id === r.nb) {
          const name = sentName({ target: r.target, label: S.nb.target?.label || '那个对话' });
          toast(`${name} 收不到这一页。点「AI」左边的发往按钮切换对话，或在那个对话里发条消息`, 9000);
        }
      }
      r.t = Math.max(r.t, typeof at === 'number' ? Math.min(Date.now(), at) : Date.now());
    }
    armRound(r);
    if (!replay) armQueueHint(r);
    saveRounds();
    updateCheck();
  }

  // 排队中有两种（2026-11-20）：Claude 的对话是正忙，这一轮完了插件自己送进去，不用管；Codex、Gemini 这些经小程序接进来的，
  // 页要等 AI 自己调 ink_wait 来取——它没在等、又没有（或没叫成）「叫醒」时，会一直排着，而按钮上只写「排队中」，看不出要做什么
  // （用户把草稿纸登记进 Antigravity 后交了三页，一直排着）。所以排在不是 Claude 的对话上满 S.queueHint 还没进对话：
  // 屏幕上方提示一次去那个对话里说一句话。一轮只提示一次；那时眼前不是这一本就不提示；刷新页面后不补
  function armQueueHint(r) {
    clearTimeout(r.hintTimer);
    if (r.end || r.stage !== 'queued' || r.hinted) return;
    r.hintTimer = setTimeout(() => {
      if (r.end || r.stage !== 'queued' || r.hinted || S.rounds.get(r.nb) !== r || !S.nb || S.nb.id !== r.nb) return;
      const ai = aiOf((S.sessions || []).find((x) => x.sid === r.target));
      if (!ai) return;
      r.hinted = true;
      toast(`${ai} 还没来取这一页。到那个对话里说一句「看草稿纸」`, 9000);
    }, Math.max(0, S.queueHint - (Date.now() - r.t)));
  }

  // 从最近一步算起，等 S.roundWait 还没有下一步：按钮变回「AI」（之后再来下一步还会接着显示）
  function armRound(r) {
    clearTimeout(r.timer);
    if (r.end) return;
    r.timer = setTimeout(() => {
      r.end = 'timeout';
      if (ROUND_RANK[r.stage] < ROUND_RANK.delivered && !r.timeoutHinted) {
        r.timeoutHinted = true;
        if (S.nb?.id === r.nb) toast('上一页还在排队。换个对话，或再点「AI」重发', 9000);
      }
      saveRounds();
      updateCheck();
    }, Math.max(0, S.roundWait - (Date.now() - r.t)));
  }

  // 没走完的几轮记在这台设备上：页面刷新（iPad 把放在后台的页面重新载入也算）后接着显示，见 restoreRounds
  function saveRounds() {
    // 等过头的单子仍可能改发，保留编号；刷新时按钮继续显示 AI。
    const keep = (r) => !r.end || (r.end === 'timeout' && ROUND_RANK[r.stage] < ROUND_RANK.delivered);
    store.set('rounds', Array.from(S.rounds.values()).filter(keep).map((r) => ({
      id: r.id, nb: r.nb, stage: r.stage, t: r.t, target: r.target, ai: r.ai, moveSeq: r.moveSeq,
      end: r.end, lastProgress: r.lastProgress, unreachableHinted: r.unreachableHinted, timeoutHinted: r.timeoutHinted,
    })));
  }

  // 刷新后恢复这本的进展。还排着但已超时的页只记编号，等改发或有新进展才重新显示。
  // 刷新那会儿错过的几步，由第一次取事件时补上（服务记着最近 300 条事件）。
  function restoreRounds() {
    const now = Date.now();
    for (const x of store.get('rounds', [])) {
      if (!x || typeof x.id !== 'string' || typeof x.nb !== 'string' || !known(CHECK_TEXT, x.stage) || !Number.isFinite(x.t)) continue;
      const expired = x.end === 'timeout' || now - x.t >= S.roundWait;
      if (expired && ROUND_RANK[x.stage] >= ROUND_RANK.delivered) continue;
      const r = { id: x.id, nb: x.nb, stage: x.stage, t: x.t, end: expired ? 'timeout' : false, target: x.target || '',
        ai: typeof x.ai === 'string' ? x.ai.slice(0, 12) : undefined,
        moveSeq: x.moveSeq, lastProgress: x.lastProgress, unreachableHinted: x.unreachableHinted, timeoutHinted: expired || x.timeoutHinted };
      S.mine.set(r.id, r.nb);
      S.rounds.set(r.nb, r);
      armRound(r);
    }
  }

  // 按钮现在该是哪个样子：'local'（只在本地）、一轮走到的那一步（sent、queued……）、''（平时的「AI」）
  function checkState() {
    if (!S.nb) return '';
    if (S.nb.local) return 'local';
    const r = S.rounds.get(S.nb.id);
    return r && !r.end ? r.stage : '';
  }

  // 右下角那一条和顶栏上的两个「AI」按钮一起改：字、进行中的浅蓝底、只在本地的灰底和锁。按钮一直能点（进行中再点就再交一次）
  function updateCheck() {
    const k = checkState(), busy = k !== 'local' && (Boolean(k) || Boolean(S.sending)); // 交着的那一小会儿也是进行中的样子
    const label = k === 'local' ? LOCAL_TEXT : lassoSel() ? SELECTION_TEXT : k ? checkText(k, S.rounds.get(S.nb.id)) : IDLE_TEXT;
    for (const b of [$('#check'), $('#barCheck')]) {
      if (b.dataset.stage !== (k || 'idle') || b.dataset.label !== label) { // 同一步里字也可能变：对话列表后到，才知道是哪个 AI
        b.dataset.stage = k || 'idle';
        b.dataset.label = label;
        if (k === 'local') { b.innerHTML = LOCK_HTML; b.appendChild(document.createTextNode(LOCAL_TEXT)); }
        else b.textContent = label;
      }
      b.classList.toggle('busy', busy);
      b.classList.toggle('locked', k === 'local');
      if (k === 'local') b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled');
    }
  }

  // 按钮上会出现的几种字里最长的那个（中文或英文，带锁的算上锁）定按钮的最小宽度：换字时按钮宽度不变，右下角那一条不跳
  function fitCheckWidth() {
    const tr = (s) => (window.InkLang ? window.InkLang.t(s) : s);
    const probe = document.createElement('span');
    probe.style.cssText = 'position:absolute;left:-9999px;top:-9999px;visibility:hidden;white-space:nowrap';
    document.body.appendChild(probe);
    for (const b of [$('#check'), $('#barCheck')]) {
      const cs = getComputedStyle(b), px = (v) => parseFloat(v) || 0;
      Object.assign(probe.style, { fontFamily: cs.fontFamily, fontSize: cs.fontSize, fontWeight: cs.fontWeight, letterSpacing: cs.letterSpacing });
      let w = 0;
      for (const s of [IDLE_TEXT, SELECTION_TEXT, ...Object.values(CHECK_TEXT), 'Gemini 在看', 'Codex 在看', LOCAL_TEXT]) {
        probe.innerHTML = s === LOCAL_TEXT ? LOCK_HTML : '';
        probe.appendChild(document.createTextNode(tr(s)));
        w = Math.max(w, probe.getBoundingClientRect().width);
      }
      const extra = cs.boxSizing === 'border-box' ? px(cs.paddingLeft) + px(cs.paddingRight) + px(cs.borderLeftWidth) + px(cs.borderRightWidth) : 0;
      b.style.minWidth = Math.ceil(w + extra + 2) + 'px';
    }
    probe.remove();
  }

  // ------------------------------------------------------------ 回答要多长（2026-11-17 用户定「事先一档」，样子是用户不在时暂定的）
  // 「AI」旁边一个写着现在这一档的钮（右下角那一条上一个、顶栏上一个，同一个开关），点开出一张小单子选三档：简短（只给记号和一两句
  // 短批注）、讲清楚（短批注加必要的几步推导或一段话，默认）、展开讲（完整的长回答）。选了一直留着（记在这台设备上），点「AI」交上去时
  // 带上（size），服务在消息里写一句这次要多长（讲清楚不写）。这一档只是告诉 AI，服务不按它拦回答；红字里写了怎么回的以红字为准
  const SIZES = { brief: '简短', clear: '讲清楚', full: '展开讲' };
  const sizeOk = (v) => Object.prototype.hasOwnProperty.call(SIZES, v);
  function updateSize() {
    for (const b of [$('#sizeBtn'), $('#barSize')]) {
      if (b.dataset.size !== S.size || !b.dataset.shown) { b.dataset.size = S.size; b.dataset.shown = '1'; b.querySelector('.sz-name').textContent = SIZES[S.size]; }
    }
    for (const r of $('#sizePick').querySelectorAll('.sz-row')) r.classList.toggle('on', r.dataset.size === S.size);
  }
  // 小单子挨着点的那个钮：右下角那一条上的在它上面（右沿对齐），顶栏上的在它下面；整个在屏幕里。再点同一个钮是收起
  function openSizePick(btn) {
    const p = $('#sizePick');
    if (!p.hidden && S.sizeFrom === btn) { closeSizePick(); return; }
    hideMenu();
    S.sizeFrom = btn;
    updateSize();
    p.hidden = false;
    placeSizePick();
  }
  function placeSizePick() {
    const p = $('#sizePick'), btn = S.sizeFrom;
    if (p.hidden || !btn) return;
    const r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight, m = 8;
    const w = p.offsetWidth, h = p.offsetHeight, top = btn.closest('#bar') ? r.bottom + 6 : r.top - 6 - h;
    Object.assign(p.style, { left: `${clamp(r.right - w, m, Math.max(m, vw - m - w))}px`, top: `${clamp(top, m, Math.max(m, vh - m - h))}px` });
  }
  function closeSizePick() { $('#sizePick').hidden = true; S.sizeFrom = null; }
  function pickSize(v) {
    if (!sizeOk(v)) return;
    S.size = v;
    store.set('size', v);
    updateSize();
    closeSizePick();
  }
  // 顶栏（退出全屏时）挤不下（窄屏、英文、「别的页有新回答」的记号长、「AI」按钮上的字长）：顶栏上那个开关的名字收起来，
  // 换成三格小格子（亮几格是第几档，见 style.css 的 .tight），别的按钮不挤小。先按不收量，放不下才收
  function fitBarSize() {
    const bar = $('#bar'), b = $('#barSize');
    if (!bar.clientWidth) return; // 全屏时顶栏不显示：显示出来时（ResizeObserver）再量
    const was = bar.className, over = () => bar.scrollWidth > bar.clientWidth + 1;
    b.classList.remove('tight');
    bar.classList.remove('tight', 'tighter');
    if (over()) { b.classList.add('tight'); bar.classList.add('tight'); } // 「发往谁」的小钮这时也只留箭头和 ▾（style.css 的 #bar.tight）
    // 都收了还是挤不下（英文、744 宽、「New on 2 pages」的记号）：顶栏上的「发往谁」先不显示——抽屉里「这本发往」那一行和全屏时
    // 右下角那一条上的小钮都还在（2026-11-19）
    if (over()) bar.classList.add('tighter');
    // 顶栏重新排过，「别的页有新回答」的记号可能挪了：开着的小单子跟过去（转屏时单子先按旧的排法摆好，这里才重排）
    if (bar.className !== was && !$('#newAnsList').hidden) placeNewAnsList();
  }
  // 顶栏里的字、显示的按钮变了，顶栏显示出来、宽度变了：下一帧重新量（只看 hidden 这个属性，自己改的 class 不会再触发）
  function watchBarFit() {
    let queued = false;
    const again = () => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; fitBarSize(); }); };
    new MutationObserver(again).observe($('#bar'), { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['hidden'] });
    if (window.ResizeObserver) new ResizeObserver(again).observe($('#bar'));
    window.addEventListener('resize', again);
    again();
  }
  // 钮上写的档名（中文或英文）里最长的那个定钮的最小宽度：换档时钮不变宽变窄，右下角那一条不跳（和 fitCheckWidth 一个办法）
  function fitSizeWidth() {
    const tr = (s) => (window.InkLang ? window.InkLang.t(s) : s);
    const probe = document.createElement('span');
    probe.style.cssText = 'position:absolute;left:-9999px;top:-9999px;visibility:hidden;white-space:nowrap';
    document.body.appendChild(probe);
    for (const b of [$('#sizeBtn'), $('#barSize')]) {
      const cs = getComputedStyle(b), px = (v) => parseFloat(v) || 0, caret = b.querySelector('.sz-caret'), ccs = getComputedStyle(caret);
      Object.assign(probe.style, { fontFamily: cs.fontFamily, fontSize: cs.fontSize, fontWeight: cs.fontWeight });
      let w = 0;
      for (const s of Object.values(SIZES)) { probe.textContent = tr(s); w = Math.max(w, probe.getBoundingClientRect().width); }
      Object.assign(probe.style, { fontSize: ccs.fontSize });
      probe.textContent = '▾';
      w += probe.getBoundingClientRect().width + px(ccs.marginLeft);
      const extra = px(cs.paddingLeft) + px(cs.paddingRight) + px(cs.borderLeftWidth) + px(cs.borderRightWidth);
      b.style.minWidth = Math.ceil(w + extra + 2) + 'px';
    }
    probe.remove();
  }

  async function refreshSessions() {
    try {
      const d = await (await api('/api/sessions')).json();
      S.sessions = d.sessions;
      S.defaultTarget = d.default;
    } catch (e) { return; }
    updateTargetRow();
    updateCheck(); // 按钮上「X 在看」的 X 要等对话列表到了才知道
    return true;
  }

  function onItem(it, T) {
    if (it.type === 'result') { // 回报：改成了标「已改」；无法修改写原因，清掉决定，可以重新采纳
      const a = S.page.ai.find((o) => o.id === it.ref);
      if (!a) return;
      a.result = withAuthor({ ok: Boolean(it.ok), text: it.text || '', t: Date.now() }, T); // 谁回报的（2026-11-17）
      if (it.edit) a.result.edit = it.edit; // 是哪一次改文件改的：平板上撤回那一次，「已改」写成「已撤回」
      if (!it.ok) { delete a.verdict; a.sent = false; }
      renderAI();
      markDirty();
      return;
    }
    if (it.type === 'read') { // Claude 读到的字（阶段 D2）：存进这一页；「AI 读到了什么」开着时写在那组笔迹下面（见 readLabels）
      const entry = readEntry(it, T);
      if (blankNb()) entry.blueScale = newPaperScale(it, T);
      if (it.confirmation && entry.version) {
        const sig = JSON.stringify(entry.version);
        // 卡片挂着时可能已改写；迟到的确认不能盖住新字的读法。
        const ids = new Set(entry.ids);
        const current = computeGroups(inkStrokes()).find(g => g.strokes.some(s => !s.erasedAt && ids.has(s.id)));
        if (!current || JSON.stringify(readVersion(current.strokes)) !== sig) return 'read';
        const prior = S.page.reads.slice().reverse().find(r => r && !r.apart
          && (r.text === entry.text || r.fix?.at > it.confirmation.at) && JSON.stringify(r.fix?.version || r.version) === sig);
        if (!prior) {
          // 单独问的猜读没有独立交过 read；撤销确认时不能把它列作以前回读的正文。
          entry.reviewOnly = true;
          S.page.reads = S.page.reads.concat(entry);
        }
        const r = prior || entry;
        if (r.cardId === it.confirmation.id) return 'read';
        r.cardId = it.confirmation.id;
        if (r.fix?.at > it.confirmation.at) { markDirty(); return 'read'; }
        if (it.pid) {
          const collision = S.page.reads.find(other => other !== r && other?.pid === it.pid);
          if (collision) collision.pid = 'P' + (1 + S.page.reads.reduce((max, other) => Math.max(max, Number(other?.pid?.slice(1)) || 0), 0));
          r.pid = it.pid;
        }
        recordReview(r, entry.text, entry.version, it.confirmation);
        markDirty();
        return 'read';
      }
      if (keepsReadFix(S.page, entry)) return 'read';
      S.page.reads = pruneReads((S.page.reads || []).concat([entry]));
      markDirty();
      return 'read';
    }
    if (it.full && S.page.ai.some((a) => a.id === it.id)) return; // 存好前重复取到全文，只落一次
    if (it.echo) { appendToCard(it, T); return; } // 原回答已经不在，抄件就丢掉；全文页上的原话还在
    if (it.type === 'write' && (it.card !== undefined || (it.cid && sizeOk(it.redo)))) {
      const card = appendToCard(it, T);
      if (sizeOk(it.redo)) return; // 重写有自己的提示，原回答被擦掉也不另造圈号。
      if (card) return 'write';
    }
    const item = buildItem(it, T);
    if (!item) return null;
    const say = item.say; // 空白本子里批改符号旁边那句话放不进紧挨着的老位置：符号先落下，那句话另成一条短批注找空白（见 buildMark）
    delete item.say;
    const items = [item];
    S.page.ai.push(item);
    if (say) {
      const n = buildMarkNote(item, say, T);
      if (!n.dot) { maybeExtend(n.lay.y + n.lay.h); keepHeight(n.lay.y + n.lay.h + 20); }
      S.page.ai.push(n);
      items.push(n);
    }
    markDirty();
    for (const x of items) {
      if (x.type === 'write' || isDot(x)) S.fresh.set(x.id, performance.now()); // 圈号（直接收成的小蓝点）到了：跳两下（重画时接着跳，不从头来）
      if (S.aiVisible) {
        const gen = S.renderGen;
        S.aiQueue = S.aiQueue.then(() => (gen === S.renderGen ? drawItem(x, true) : null));
      }
    }
    return item.full ? 'full' : item.type;
  }

  function resolveRef(it, key, T) {
    if (key === 'anchor' && Array.isArray(it.box)) {
      const c = T.crop, b = it.box;
      let bx = [c.x0 + Math.min(b[0], b[2]) / c.scale, c.y0 + Math.min(b[1], b[3]) / c.scale,
        c.x0 + Math.max(b[0], b[2]) / c.scale, c.y0 + Math.max(b[1], b[3]) / c.scale];
      if (T.conv) bx = Turn.box(T.conv, bx);
      return [clamp(bx[0], S.X0, S.TW), clamp(bx[1], S.Y0, S.pageH), clamp(bx[2], S.X0, S.TW), clamp(bx[3], S.Y0, S.pageH)];
    }
    let ref = String(it[key] || '').trim().toLowerCase();
    if (/^\d+$/.test(ref)) ref = 'g' + ref;
    const g = T.groups.get(ref);
    return g ? g.bbox.slice() : T.selBox.slice();
  }

  // 标注指着哪几笔（组编号 → 笔迹 id，只留这一页上有的）；指向印刷文字（box）、整块圈选（sel）、页面末尾（end）时不记
  function refIds(it, key, T) {
    if (key === 'anchor' && Array.isArray(it.box)) return null;
    let ref = String(it[key] || '').trim().toLowerCase();
    if (/^\d+$/.test(ref)) ref = 'g' + ref;
    const g = T.groups.get(ref);
    if (!g || !g.ids) return null;
    const have = new Set(S.page.strokes.map((s) => s.id)), ids = g.ids.filter((x) => have.has(x));
    return ids.length ? ids : null;
  }

  // 这一页的笔迹（擦掉的也在里面，分组要算）
  function inkStrokes(page = S.page) {
    return page.strokes;
  }

  function centerIn(q, b) {
    const cx = (q[0] + q[2]) / 2, cy = (q[1] + q[3]) / 2;
    return cx >= b[0] && cx <= b[2] && cy >= b[1] && cy <= b[3];
  }

  // 这一页没擦掉的笔迹
  function liveIds(page = S.page) {
    const s = new Set();
    if (page) for (const st of inkStrokes(page)) if (!st.erasedAt) s.add(st.id);
    return s;
  }

  // 标注「落空」：它指着的笔迹都擦掉了（或已不在页面上）——不画、点不到、不发给 AI；撤销擦除就回来。
  // 长回答不算：所答的红笔问题擦掉了，圈号照样留在原处、照样能点开
  function gone(a, live) {
    if (a.type === 'write') return false;
    if (a.type === 'proposal') return true; // 以前「挪动、收起我的笔迹」的提议（功能已删）：数据留着，不画、点不到、不发
    const dead = (ids) => Array.isArray(ids) && ids.length > 0 && !ids.some((x) => live.has(x));
    return dead(a.on) || dead(a.on2);
  }

  // ------------------------------------------------------------ 长回答：纸上一个圈号，点开浮出一张卡片（2026-11-13）
  // 数据：{ id, type: 'write', t, req, text, q, on, n（圈号）, at（圈号圆心，到达时定下）, seen（点开看过）, older?, adopted?, erasedAt? }

  // 带圈号位置的长回答（别的、不认识的样子不画、点不到）
  function isBadge(a) {
    return Boolean(a) && a.type === 'write' && Array.isArray(a.at) && a.at.length === 2 && a.at.every((v) => typeof v === 'number');
  }
  function badgeBox(a, pad = 0) {
    const r = BADGE_R * paperScale(a) + pad;
    return [a.at[0] - r, a.at[1] - r, a.at[0] + r, a.at[1] + r];
  }

  // 一组笔迹按行分开（和服务器 inksheet.lines 一样，只是没有分式那一步）：笔画中心的高度和某一行的平均高度差不到 0.6 个字高就归那一行；
  // 这样单成一行的一笔，要是紧接着上一笔写的，并回上一笔那一行（joinFollowers）。返回 [[笔迹]]，从上到下
  function strokeRows(strokes) {
    const ss = strokes.filter((s) => s.pts && s.pts.length);
    if (!ss.length) return [];
    const box = new Map(ss.map((s) => [s, strokeBox(s)]));
    const hs = ss.map((s) => box.get(s)[3] - box.get(s)[1]).sort((a, b) => a - b);
    const ch = Math.max(8, hs[Math.floor(hs.length * 0.75)]) * 1.3, cy = (s) => (box.get(s)[1] + box.get(s)[3]) / 2;
    const tall = ss.filter((s) => box.get(s)[3] - box.get(s)[1] > 1.6 * ch), rows = []; // 竖得很长的一笔（括号、竖线）：最后跟最近的一行
    for (const s of ss.filter((x) => !tall.includes(x)).sort((a, b) => cy(a) - cy(b))) {
      const row = rows.find((r) => Math.abs(r.sum / r.n - cy(s)) < 0.6 * ch);
      if (row) { row.sum += cy(s); row.n++; row.ss.push(s); } else rows.push({ sum: cy(s), n: 1, ss: [s] });
    }
    for (const s of tall) {
      if (rows.length) rows.reduce((p, q) => (Math.abs(q.sum / q.n - cy(s)) < Math.abs(p.sum / p.n - cy(s)) ? q : p)).ss.push(s);
      else rows.push({ sum: cy(s), n: 1, ss: [s] });
    }
    return joinFollowers(rows.sort((p, q) => p.sum / p.n - q.sum / q.n).map((r) => r.ss), ss, tall, ch);
  }

  // 单成一行的一笔，要是紧接着上一笔写的（抬笔到落笔 0 到 LINE_JOIN_MS 毫秒、起点离上一笔的终点不超过 LINE_JOIN_DIST 个字高），
  // 挪回上一笔所在的那一行（2026-12-15：一句红笔里「是」字的末笔按高度被单拆成第二行，AI 指着第一行回答，这句问题下次又冒出来）。
  // 和服务器 inksheet._join_followers 同一个算法：只挪单笔的行；「上一笔」按落笔先后排（没有时刻的笔不算），按这个先后走；
  // 上一笔是竖得很长的一笔（tall）不挪；只往挪之前就有两笔以上（不算 tall）的行里挪，一列一笔的字不连成一串（12-16）。改一边要两边一起改
  function joinFollowers(rows, ss, tall, ch) {
    const ms = (v) => typeof v === 'number' && Number.isFinite(v);
    const times = (s) => { const last = s.pts[s.pts.length - 1]; return ms(s.t0) && last.length > 3 && ms(last[3]) ? [s.t0, s.t0 + last[3]] : null; };
    const lim = LINE_JOIN_DIST * ch, timed = ss.filter((s) => times(s)).sort((a, b) => a.t0 - b.t0);
    rows = rows.map((r) => r.slice());
    const rowOf = new Map();
    for (const r of rows) for (const s of r) rowOf.set(s, r);
    const solid = new Set(rows.filter((r) => r.filter((x) => !tall.includes(x)).length >= 2));
    for (let k = 1; k < timed.length; k++) {
      const a = timed[k - 1], b = timed[k], here = rowOf.get(b), there = rowOf.get(a);
      if (here.length !== 1 || tall.includes(a) || !solid.has(there)) continue;
      const gap = b.t0 - times(a)[1], end = a.pts[a.pts.length - 1], dx = b.pts[0][0] - end[0], dy = b.pts[0][1] - end[1];
      if (gap >= 0 && gap <= LINE_JOIN_MS && dx * dx + dy * dy <= lim * lim) {
        there.push(b);
        rowOf.set(b, there);
        rows = rows.filter((r) => r !== here);
      }
    }
    return rows;
  }
  const boxOf = (ss) => ss.map(strokeBox).reduce(unionBox);

  // 纸上已经占着的地方：没擦掉的笔迹、别的圈号、Claude 别的东西（page：哪一页，默认当前页）。收成小蓝点的短批注只占那个点
  function occupied(except, page = S.page) {
    const out = [];
    for (const st of inkStrokes(page)) if (!st.erasedAt && st.pts.length) out.push(strokeBox(st));
    for (const a of page.ai) {
      if (a === except || a.erasedAt || a.dismissed) continue;
      if (a.keepNote) out.push(noteTextBox(a.from));
      if (isOpen(a)) out.push(openBox(a)); // 摊在纸上的一段长回答（它的圈号藏着，照样占着那个位置）
      if (isBadge(a)) out.push(badgeBox(a));
      else if (isDot(a)) out.push(dotBox(a, DOT_HALO));
      else if (a.type !== 'write' && a.hit) out.push(a.hit);
    }
    return out;
  }

  // 长回答的圈号放哪（到达时定下，之后不跟着笔迹动）：所答那组笔迹最后一行的右端外侧、那一行竖直的中间，离字约 16；
  // 没指明答的是哪句（anchor 是 end、没给或对不上）：这一轮交上去的红笔问题里最后一句的旁边（《产品定义》第 3 节，2026-11-13 定）；
  // 这一轮没有红笔问题：这一页最后写的那组笔迹的右边；页面是空的：左上方。那里有字或别的圈号就往右、再往下挪到不压东西的地方
  function answerSpot(it, T, k) {
    let row = null;
    if (Array.isArray(it.box)) row = resolveRef(it, 'anchor', T); // 指着印刷文字：那块的右边
    else if (it.anchor && String(it.anchor).trim().toLowerCase() !== 'end') row = groupRow(it.anchor, T);
    if (!row && it.answersRed) row = groupRow(it.answersRed, T); // 服务判它答了哪一组（2026-12-16）：圈号放在那一组旁边，不放到别的问题旁
    if (!row) { const q = lastQuestion(T); if (q) row = groupRow(q, T); }
    if (!row) { // 这一轮没有红笔问题：最后写的那一组（按第一笔排在最后的；回头补的一点一横并回了它所属的那组，不再自成「最后一组」）
      const live = computeGroups(inkStrokes()).filter((g) => g.n > g.erased);
      if (live.length) row = boxOf(strokeRows(live[live.length - 1].strokes.filter((s) => !s.erasedAt)).pop());
    }
    return badgeSpot(row ? row[2] + (BADGE_GAP + BADGE_R) * k : 60, row ? (row[1] + row[3]) / 2 : 60, S.page, S, BADGE_R * k);
  }

  // 交上来的一组笔迹（ref：组编号，g3 或 3）最后一行的框：那组没擦掉的几笔；都擦掉了，按交上来时的位置；这一轮没有这一组：null
  function groupRow(ref, T) {
    const it = { anchor: ref }, ids = new Set(refIds(it, 'anchor', T) || []), ss = inkStrokes().filter((s) => ids.has(s.id) && !s.erasedAt);
    if (ss.length) return boxOf(strokeRows(ss).pop());
    let r = String(ref).trim().toLowerCase();
    if (/^\d+$/.test(r)) r = 'g' + r;
    return T.groups.has(r) ? resolveRef(it, 'anchor', T) : null;
  }

  // 这一轮交上去的红笔问题里最后写的那一句（组号最大的，组号按第一笔的先后排）；没有就是 null。
  // 「交上去的红笔」认 red、sel；之前几轮已经回答过的不算问题，和交上去时 payloadFor 标 answered 同一个认法
  // （redAnswered），只是这一轮先落下的回应（同一个 req，比如先到的一条短批注）不算「之前回答过」
  function lastQuestion(T) {
    const ans = answeredIds(S.page, T.req), byId = new Map(inkStrokes().map((s) => [s.id, s]));
    let best = null, bn = 0;
    for (const [id, g] of T.groups) {
      const m = /^g(\d+)$/.exec(id); // 「g3:1」这类只指某一行的小组不另算（它是整组 g3 的一部分）
      if (!m || !g.red || !g.sel || !Array.isArray(g.ids)) continue;
      const ss = g.ids.map((x) => byId.get(x)).filter(Boolean);
      if (ss.length && redAnswered(ss, ans)) continue;
      if (Number(m[1]) > bn) { bn = Number(m[1]); best = id; }
    }
    return best;
  }

  // 圈号从 (x0, y0) 起找一个不压东西的地方。page、G：哪一页、那一页的纸（TW、Y0、pageH；默认当前页）。
  // R、except：小蓝点也用它找地方（半径小，不算正在收起的那条批注自己）
  function badgeSpot(x0, y0, page = S.page, G = S, R = BADGE_R, except = null) {
    const maxX = G.TW - R - 6, obs = occupied(except, page), pad = 4;
    const free = (x, y) => obs.every((o) => x + R + pad <= o[0] || x - R - pad >= o[2] || y + R + pad <= o[1] || y - R - pad >= o[3]);
    const top = G.Y0 + R + 4, bottom = Math.max(top, G.pageH - R - 4);
    for (let k = 0; k < 40; k++) { // 先往右，到了纸边再往下一行（约一行字高）从原来的横坐标找起
      const y = clamp(y0 + k * 32, top, bottom);
      for (let x = Math.min(x0, maxX); x <= maxX; x += 10) if (free(x, y)) return [n1(x), n1(y)];
      if (y >= bottom) break;
    }
    return [n1(Math.min(x0, maxX)), n1(clamp(y0, top, bottom))];
  }

  // 长回答到了：定下圈号的编号（这一页已有回答的最大圈号加一，擦掉的也占着号）和位置。
  // 空白本子（2026-11-17，见「长回答摊在纸上」一节）：这段话不太长、所答内容旁边又有空，就摊在纸上（spread），圈号的位置照样定下
  // （收回圈号时用）；AI 说了「这条收着」（fold）、书页和推送页、太长、旁边没空：只标圈号，和原来一样
  function buildAnswer(it, T, base) {
    const item = { id: base.id, req: base.req, type: 'write', t: base.t, text: String(it.text || ''), on: base.on || [] };
    if (base.blueScale !== undefined) item.blueScale = base.blueScale;
    if (base.author) item.author = base.author; // 是谁写的（2026-11-17）
    if (it.full && it.origin) {
      const inset = 24, questionH = fullQuestion(it) ? FULL_QUESTION_H + FULL_QUESTION_GAP : 0, top = FULL_TOP + questionH;
      const L = openLayout(item.text, S.W - 2 * inset);
      if (!L) return null;
      Object.assign(item, { id: it.id, full: true, origin: it.origin, seen: true,
        spread: { x: inset, y: top, w: L.w, h: L.h, rows: L.rows } });
      if (questionH) item.spread.questionH = questionH;
      S.page.h = Math.max(S.storedH, Math.ceil(top + L.h + inset));
      layoutPage();
      redrawAll();
      return item;
    }
    item.initialTier = initialTier(it);
    item.tier = item.initialTier;
    item.tiers = { [item.tier]: item.text };
    if (it.q) item.q = it.q;
    item.n = nextBadgeNo(S.page);
    item.at = answerSpot(it, T, paperScale(item));
    item.seen = false;
    if (blankNb() && it.fold !== true) {
      const how = spreadTry(item, item.text, { lines: OPEN_LINES, reach: OPEN_REACH, place: it.place, T, it, by: 'auto' });
      if (how.ok) item.seen = true; // 摊在纸上的字看得见：之后收回圈号时是空心的（看过）
    }
    return item;
  }
  const nextBadgeNo = (page) => 1 + page.ai.reduce((m, a) => ((a.type === 'write' || a.initialTier === 'brief') && typeof a.n === 'number' ? Math.max(m, a.n) : m), 0);

  // 底图和单页交稿图上的圈号，用当前回答的蓝色画。
  function paintBadge(ctx, it, [x, y]) {
    const k = paperScale(it);
    ctx.save();
    const col = ctx.fillStyle;
    ctx.beginPath();
    ctx.arc(x, y, BADGE_R * k, 0, Math.PI * 2);
    ctx.fillStyle = it.seen ? '#fff' : col;
    ctx.fill();
    ctx.lineWidth = 1.8;
    ctx.stroke();
    ctx.fillStyle = it.seen ? col : '#fff';
    ctx.font = `${BADGE_FS * k}px ${FONT}`;
    ctx.textAlign = 'center';
    ctx.fillText(String(it.n || ''), x, y + BADGE_FS * k * 0.36);
    ctx.restore();
  }

  // 在批注层画圈号。末行的圈号和收着的圈号共用圆圈、数字和颜色。
  function drawBadge(it, parent, cls, tail) {
    const k = paperScale(it);
    const g = el('g', { class: (cls ? cls + ' ' : '') + 'badge' + (it.seen ? ' seen' : '') + (it.adopted ? ' adopted' : '') + (it.dismissed ? ' dismissed' : ''),
      'data-id': it.id }, parent);
    const hop = el('g', { class: 'bdg' }, g), [x, y] = tail || it.at;
    el('circle', { cx: f1(x), cy: f1(y), r: BADGE_R * k }, hop);
    el('text', { x: f1(x), y: f1(y + BADGE_FS * k * 0.36), 'font-size': BADGE_FS * k, 'text-anchor': 'middle' }, hop).textContent = String(it.n || '');
    if (tail) return g; // 摊开时，星和红点画在整段右上方。
    // 卡片上有还没发给 AI 的红字：右上角一个红点（用 ellipse，不和圈号的 circle 混在一起）
    if (hasUnsentMarks(it)) el('ellipse', { class: 'bdot', cx: f1(x + BADGE_R * k * 0.78), cy: f1(y - BADGE_R * k * 0.78), rx: 4.6, ry: 4.6 }, hop);
    if (it.adopted) el('text', { x: f1(x + BADGE_R * k + 2), y: f1(y - BADGE_R * k + 6), 'font-size': 16, class: 'adopt-star' }, g).textContent = '★';
    const t0 = S.fresh.get(it.id);
    if (t0 !== undefined) {
      const age = performance.now() - t0;
      if (age < HOP_MS) { g.classList.add('fresh'); hop.style.animationDelay = `-${Math.round(age)}ms`; } else S.fresh.delete(it.id);
    }
    return g;
  }

  // 连续阅读：画出来的相邻页上的圈号，也画在批注层上（往下挪 D）；相邻页的别的蓝字画在底图画布上（paintNeighbor）
  function drawNeighborBadges() {
    const old = aiRoot.querySelector('.nbr-badges');
    if (old) old.remove();
    if (!S.flow || !S.page || !S.aiVisible || S.replay) return;
    const strip = flowStrip();
    if (!strip.length) return;
    const g = el('g', { class: 'nbr-badges' }, aiRoot);
    for (const n of strip) {
      const sub = el('g', { transform: `translate(0 ${f1(n.D)})`, 'data-page': n.i }, g);
      for (const a of n.ent.page.ai) if (isBadge(a) && !isOpen(a) && !a.erasedAt) drawBadge(a, sub, 'nbr-badge'); // 摊开的那一段画在底图上（paintNeighbor）
    }
  }

  // 页面坐标 (x, y) 处当前页上的圈号（点的范围比圈稍大，屏幕上至少 22 像素）
  function badgeAtWorld(x, y, page = S.page) {
    if (!page || !S.aiVisible) return null;
    let best = null, bestD = Infinity;
    for (const a of page.ai) {
      if (!isBadge(a) || isOpen(a) || a.erasedAt) continue; // 摊开着的：圈号不画，点它那一段字（openAtWorld）
      const d = Math.hypot(x - a.at[0], y - a.at[1]);
      if (d <= Math.max((BADGE_R + 6) * paperScale(a), 22 / S.view.s) && d < bestD) { best = a; bestD = d; }
    }
    return best;
  }

  // 手指点一下屏幕上的 (cx, cy)：当前页上的圈号，或连续阅读时画出来的相邻页上的（那一页先换成当前页，屏幕不动）
  function tapBadgeAt(cx, cy) {
    const [x, y] = toWorld(cx, cy);
    let a = badgeAtWorld(x, y);
    if (!a && S.flow && !S.replay && !S.compare) {
      for (const n of flowStrip()) {
        const b = badgeAtWorld(x, y - n.D, n.ent.page);
        if (b && activate(n.i, n.ent, n.D)) { a = b; break; }
      }
    }
    if (!a) return false;
    tapBadge(a);
    return true;
  }

  // 点了圈号：打开它的卡片；它的卡片正开着（手指点：落下时不收卡片），或刚因为这一下落下而收起的正是它（笔点）：就是收起，不再打开
  function tapBadge(a) {
    if (S.card && S.card.id === a.id) { closeCard(); S.cardShut = null; return; }
    const c = S.cardShut;
    if (c && c.id === a.id && c.t >= (S.downAt || 0)) { S.cardShut = null; return; }
    openCard(a);
  }

  // 卡片里的一段文字：单独一行的 $$…$$ 用 KaTeX 排成公式（TeX 源码记在 data-tex 里，存排版快照时用），空行隔段，别的照原样（自动换行）
  function fillText(box, text) {
    box.textContent = '';
    for (const ln of String(text || '').split(/\r?\n/)) {
      const m = /^\s*\$\$(.+)\$\$\s*$/.exec(ln), d = document.createElement('div');
      if (m) { d.className = 'ac-tex'; d.dataset.tex = m[1].trim(); d.innerHTML = texHTML(m[1].trim()); } else if (!ln.trim()) d.className = 'ac-gap';
      else { d.className = 'ac-line'; d.textContent = ln; }
      box.appendChild(d);
    }
  }

  // -- 长回答的卡片：内容、在卡片上用红笔批注、追问（2026-11-14）
  // 数据都在那条长回答里：more 是 Claude 接在下面的各段回应 [{id, t, req, q, text, on}]；marks 是卡片上的红字
  // [{id, blk, pts, t0, w, c, req?, erasedAt?}]，坐标相对它所在那一块（主回答 a、某一段回应的 id、之前的版本 o0、o1……）的左上角，
  // 单位是固定宽度 CARD_W 下的单位：下面再接新段、底下的旧版往下挪，红字都不错位；sheet 是最近一次改红字时卡片的排版快照
  // （每一块的位置和高度、每一行字的位置和文字、公式的位置和 TeX），服务端照它画卡片的图给 Claude。
  // 没 req 的红字是「还没交」（圈号上的红点）；有 req、但不在任何一段回应的 on 里的是「交了还没被回应」：下次点「AI」两种都交
  const moreOf = (a) => (a && Array.isArray(a.more) ? a.more.filter((m) => m && typeof m === 'object' && String(m.text || '').trim()) : []);
  const marksOf = (a) => (a && Array.isArray(a.marks) ? a.marks.filter((m) => m && Array.isArray(m.pts) && m.pts.length) : []);
  const { initialTier, answerTiers, storeTier } = AnswerTiers;
  const cardReplies = (a) => moreOf(a).filter((m) => !m.redo);
  const markTier = (a, m) => m.tier || initialTier(a);
  const shownMarks = (a) => {
    const current = answerTiers(a).current;
    return marksOf(a).filter((m) => markTier(a, m) === current);
  };
  function hasUnsentMarks(a) { return marksOf(a).some((m) => !m.erasedAt && !m.req); }
  function cardItem() { return S.card && S.page ? S.page.ai.find((o) => o.id === S.card.id) || null : null; }

  // 卡片里的内容：主回答（问：……、全文）、接着的各段回应（前面写着它回应的那句红字）、最底下之前的版本
  function renderCard(a, whole = false) {
    // 纸上的短批注收成的卡片：最上面一块照它在纸上的换行画（红字压着的字不错位），不写「问：」。
    // 短批注浮出来的那张小卡片（小蓝点，阶段 D1；2026-11-18 起纸上的短批注点一下也浮出它，底下有「收成蓝点」）：同一个画法，只有原来那几行
    const view = answerTiers(a);
    const dot = Boolean(S.card && S.card.note && S.card.id === a.id), note = !dot && fromNote(a) && view.current === initialTier(a);
    $('#acQ').hidden = dot || note || !a.q;
    $('#acQt').textContent = dot ? '' : a.q || '';
    const preview = !dot && !whole && a.moved && !S.nb.local;
    $('#acBody').classList.toggle('full-preview', Boolean(preview));
    if (preview && !note) fillText($('#acBody'), view.text.split(/\r?\n/).slice(0, 6).join('\n'));
    else if (dot) fillNote($('#acBody'), a.lay, popMap(a), a.id);
    else if (note) fillNote($('#acBody'), a.from.lay, a.fromMap, a.from.id, preview ? 6 : undefined);
    else fillText($('#acBody'), view.text);
    const box = $('#acMore');
    box.textContent = '';
    for (const m of cardReplies(a)) {
      const d = document.createElement('div');
      d.className = 'ac-blk ac-seg';
      d.dataset.blk = String(m.id);
      if (m.q || m.echo) {
        const h = document.createElement('div'), lab = document.createElement('span'), t = document.createElement('span');
        h.className = 'ac-mq';
        lab.className = 'ac-mqh';
        lab.textContent = m.echo ? (m.q ? '全文页上的红字：' : '在全文页上') : '红字：';
        t.className = 'ac-mqt';
        t.setAttribute('data-lang-keep', '');
        t.textContent = m.q || '';
        h.append(lab, t);
        d.appendChild(h);
      }
      const b = document.createElement('div');
      b.className = 'ac-mbody';
      b.setAttribute('data-lang-keep', '');
      fillText(b, m.text);
      d.appendChild(b);
      box.appendChild(d);
    }
    const older = (Array.isArray(a.older) ? a.older : []).map((o, k) => [o, k]).filter(([o]) => o && String(o.text || '').trim());
    const annotated = moreOf(a).filter((m) => m.redo && marksOf(a).some((ink) => ink.blk === m.id && !ink.erasedAt));
    $('#acOlder').hidden = !older.length && !annotated.length;
    const list = $('#acOlist');
    list.textContent = '';
    for (const m of annotated) {
      const d = document.createElement('div'), head = document.createElement('div'), body = document.createElement('div');
      d.className = 'ac-seg ac-blk';
      d.dataset.blk = m.id;
      head.className = 'ac-mq ac-redo';
      head.textContent = m.redo === 'brief' ? '已改短：' : '已展开：';
      body.setAttribute('data-lang-keep', '');
      fillText(body, m.text);
      d.append(head, body);
      list.appendChild(d);
    }
    for (const [o, k] of older) {
      const d = document.createElement('div');
      d.className = 'ac-old ac-blk';
      d.dataset.blk = 'o' + k;
      fillText(d, o.text);
      list.appendChild(d);
    }
  }

  // 卡片里的内容按固定宽度 CARD_W 排好，整体缩放到卡片的宽度（最多 460 像素）；返回缩放倍数
  function layoutCard() {
    // 小蓝点沿用短批注的倍数；长回答按卡片当前的实际宽度缩放。
    const c = $('#answerCard'), pg = $('#acPage'), k = S.card && S.card.note ? popScale() : (c.clientWidth || CARD_W) / CARD_W;
    pg.style.transform = `scale(${k})`;
    const preview = $('#acBody.full-preview');
    if (preview) limitPreview(preview);
    const h = pg.offsetHeight;
    $('#acSizer').style.height = `${Math.ceil(h * k)}px`;
    const ink = $('#acInk');
    ink.setAttribute('width', CARD_W);
    ink.setAttribute('height', h);
    ink.setAttribute('viewBox', `0 0 ${CARD_W} ${h}`);
    if (S.card) S.card.k = k;
    return k;
  }

  // 卡片显示后才能量到折行。每个公式占一个名额，整个公式都显示；空行也占一个名额。
  function limitPreview(body) {
    let left = 6;
    for (const block of body.children) {
      block.hidden = left === 0;
      if (!left) continue;
      if (block.classList.contains('ac-line')) {
        block.style.webkitLineClamp = '';
        const lines = Math.round(block.offsetHeight / parseFloat(getComputedStyle(block).lineHeight));
        if (lines > left) block.style.webkitLineClamp = String(left);
        left -= Math.min(left, lines);
      } else left--;
    }
  }

  // 卡片里的各块（主回答、各段回应、之前的版本）：块的编号 → {el, y, h}（固定宽度下的单位，从卡片内容的顶上量）
  function cardBlocks() {
    const pg = $('#acPage'), r0 = pg.getBoundingClientRect(), k = (S.card && S.card.k) || 1, out = new Map();
    for (const el of pg.querySelectorAll('.ac-blk')) {
      if (!el.getClientRects().length) continue; // 藏着的（没有之前的版本时那一栏）
      const r = el.getBoundingClientRect();
      out.set(el.dataset.blk, { el, y: (r.top - r0.top) / k, h: r.height / k });
    }
    return out;
  }

  // 屏幕上的一点 → 卡片内容里的坐标（固定宽度下的单位）
  function cardPoint(e) {
    const r = $('#acPage').getBoundingClientRect(), k = (S.card && S.card.k) || 1;
    return [(e.clientX - r.left) / k, (e.clientY - r.top) / k];
  }

  // 一笔红字画成 SVG，往下挪 dy（它那一块的顶）。和纸上的笔迹同一种笔触（brush.js，填实的轮廓）；正写着的（live）笔尖处先不收尖
  function drawMarkPath(parent, m, dy, cls) {
    const pts = dy ? m.pts.map((q) => [q[0], q[1] + dy].concat(q.slice(2))) : m.pts;
    return el('path', { d: Brush.svgPath(pts, m.w || PEN_W, cls !== 'live'), class: cls || '', 'data-id': m.id || '' }, parent);
  }

  // 卡片上的红字：叠在内容上面的一层 SVG，和内容一起缩放、一起滑
  function drawCardInk() {
    const layer = $('#acInk'), a = cardItem();
    layer.textContent = '';
    if (!a) return;
    const blocks = cardBlocks();
    for (const m of shownMarks(a)) {
      if (m.erasedAt) continue;
      const b = blocks.get(m.blk) || blocks.get('a');
      if (a.moved && !S.nb.local && m.blk === 'a' && b) {
        const clip = el('svg', { x: 0, y: b.y, width: CARD_W, height: b.h, overflow: 'hidden' }, layer);
        drawMarkPath(clip, m, 0);
        continue;
      }
      drawMarkPath(layer, m, b ? b.y : 0);
    }
    drawCardLive();
  }
  function drawCardLive() { // 正在写的那一笔（坐标已经是卡片内容里的）
    const layer = $('#acInk'), old = layer.querySelector('.live');
    if (old) old.remove();
    if (S.cardInk) drawMarkPath(layer, S.cardInk, 0, 'live');
  }

  // 排版快照：每一块的位置和高度，块里每一行字（相对这一块）的位置、文字、字号，公式的位置和 TeX 源码。
  // 服务端排不出和平板一样的换行，画卡片的图给 Claude 时照这个画（整本一起交时服务端自己取页面数据，也靠它）
  function captureSheet() {
    const pg = $('#acPage'), k = (S.card && S.card.k) || 1, r0 = pg.getBoundingClientRect(), blocks = [], a = cardItem(), note = fromNote(a) && answerTiers(a).current === initialTier(a);
    // 短批注收成的卡片：最上面那块的字是照纸上的样子画的（SVG），每行的位置按它在纸上的排版算（noteRows），不一个字一个字量
    for (const [id, b] of cardBlocks()) blocks.push({ id, y: r1(b.y), h: r1(b.h), rows: (note && id === 'a' ? noteRows(a) : []).concat(sheetRows(b.el, r0, k, b.y)) });
    return { w: CARD_W, h: r1(pg.offsetHeight), t: Date.now(), blocks };
  }
  function sheetRows(blockEl, r0, k, by) {
    const rows = [], X = (v) => r1((v - r0.left) / k), Y = (v) => r1((v - r0.top) / k - by);
    for (const t of blockEl.querySelectorAll('.ac-tex')) {
      const r = t.getBoundingClientRect();
      rows.push({ x: X(r.left), y: Y(r.top), w: r1(r.width / k), h: r1(r.height / k), tex: t.dataset.tex || '' });
    }
    // 文字：一个字一个字量，换了一行（顶边差出半个字高）就另起一行；「问：」「红字：」和后面的字在同一行
    const walk = document.createTreeWalker(blockEl, NodeFilter.SHOW_TEXT), rg = document.createRange();
    let row = null;
    const push = () => {
      if (row && row.t.trim()) rows.push({ x: X(row.l), y: Y(row.top), w: r1((row.r - row.l) / k), h: r1((row.b - row.top) / k), fs: row.fs, t: row.t.trim(), k: row.kind });
      row = null;
    };
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const host = n.parentElement;
      if (!host || host.closest('.ac-tex') || host.closest('.ac-note')) continue;
      const fs = r1(parseFloat(getComputedStyle(host).fontSize) || 20);
      const kind = host.closest('.ac-q') ? 'q' : host.closest('.ac-mq') ? 'mq' : host.closest('.ac-older') ? 'old' : '';
      const s = n.nodeValue;
      for (let i = 0; i < s.length;) {
        const len = s.codePointAt(i) > 0xffff ? 2 : 1, ch = s.slice(i, i + len);
        rg.setStart(n, i);
        rg.setEnd(n, i + len);
        i += len;
        const r = rg.getBoundingClientRect();
        if (!r.width) { if (row) row.t += ch; continue; } // 行尾折行处的空格之类：只记字
        if (!row || row.kind !== kind || Math.abs(r.top - row.top) > (r.bottom - r.top) * 0.5) {
          push();
          row = { l: r.left, r: r.right, top: r.top, b: r.bottom, t: '', fs, kind };
        }
        row.t += ch;
        row.l = Math.min(row.l, r.left);
        row.r = Math.max(row.r, r.right);
        row.b = Math.max(row.b, r.bottom);
      }
    }
    push();
    return rows;
  }

  // 红字改过了：记下这时的排版快照。手写体、公式的字还在载入时等载入好再量（不然换行不一样）
  function saveSheet(a) {
    const tier = answerTiers(a).current;
    const take = () => {
      if (tier !== answerTiers(a).current || !S.card || S.card.id !== a.id || $('#answerCard').hidden) return false;
      // 摘要也能批。交给对话的卡片图仍按完整正文排，原来批在第六行以后的红字不会压到续答上。
      const preview = $('#acBody').classList.contains('full-preview'), top = $('#answerCard').scrollTop;
      if (preview) renderCard(a, true);
      layoutCard();
      const sheet = captureSheet();
      if (tier === initialTier(a)) a.sheet = sheet;
      else (a.tierSheets ||= {})[tier] = sheet;
      if (preview) {
        renderCard(a);
        layoutCard();
        $('#answerCard').scrollTop = top;
      }
      return true;
    };
    take();
    if (document.fonts && document.fonts.status !== 'loaded') {
      document.fonts.ready.then(() => { if (take()) { drawCardInk(); markDirty(); } });
    }
  }

  // 卡片上写完一笔红字：归到它中间那一高度所在的那一块（落在块和块之间就归最近的那块），坐标换成相对那一块的
  function finishCardInk() {
    const st = S.cardInk;
    S.cardInk = null;
    const a = cardItem();
    if (!st || !a) { drawCardLive(); return; }
    const ys = st.pts.map((p) => p[1]), cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    let blk = 'a', top = 0, best = Infinity;
    for (const [id, b] of cardBlocks()) {
      const d = cy < b.y ? b.y - cy : cy > b.y + b.h ? cy - b.y - b.h : 0;
      if (d < best) { best = d; blk = id; top = b.y; }
    }
    const mark = { id: st.id, blk, pts: st.pts.map((p) => [p[0], r1(p[1] - top), p[2], p[3]]), t0: st.t0, w: st.w, c: 'r' };
    // 小蓝点浮出的小卡片上第一次写红字：记下这时纸上那几行怎么换算进卡片（popMap），之后变成卡片时照它排，红字不错位
    if (a.type === 'write') mark.tier = answerTiers(a).current;
    if (isDot(a) && !a.popMap) a.popMap = popMap(a);
    a.marks = (Array.isArray(a.marks) ? a.marks : []).concat([mark]);
    pushUndo({ t: 'cmark', a: a.id, id: mark.id });
    cardInkChanged(a);
  }

  // 橡皮在卡片上：擦掉碰到的红字（一笔整笔擦），撤销能找回
  function eraseCardAt(x, y) {
    const a = cardItem(), er = S.cardErase;
    if (!a || !er) return;
    const r = 14 / ((S.card && S.card.k) || 1), blocks = cardBlocks(), now = Date.now();
    let hit = false;
    for (const m of shownMarks(a)) {
      if (m.erasedAt) continue;
      const b = blocks.get(m.blk) || blocks.get('a'), dy = b ? b.y : 0;
      if (a.moved && !S.nb.local && m.blk === 'a' && b && (y < dy || y > dy + b.h)) continue;
      if (strokeDist({ pts: m.pts.map((p) => [p[0], p[1] + dy]) }, x, y) <= r) { m.erasedAt = now; er.ids.push(m.id); hit = true; }
    }
    if (hit) drawCardInk();
  }
  function finishCardErase() {
    const er = S.cardErase;
    S.cardErase = null;
    const a = cardItem();
    if (!er || !a) return;
    if (!er.ids.length) { finishTierAfterInk(a); return; }
    pushUndo({ t: 'cerase', a: a.id, ids: er.ids });
    cardInkChanged(a);
  }

  function cardInkChanged(a) {
    if (!isDot(a)) saveSheet(a); // 小蓝点的小卡片：变成卡片时再排（noteSheet）
    markDirty();
    drawCardInk();
    redrawBadge(a); // 圈号（小蓝点）上的红点
    finishTierAfterInk(a);
  }

  // 只重画这一个圈号（红点、实心空心、跳两下）或小蓝点：不动别的蓝字（它们可能正在一个字一个字写出来）
  function redrawBadge(a) {
    for (const root of aiRoots) for (const g of root.querySelectorAll(`:scope > g.ai-item[data-id="${CSS.escape(String(a.id))}"]`)) g.remove();
    for (const d of texLayer.querySelectorAll(`.tx[data-id="${CSS.escape(String(a.id))}"]`)) d.remove(); // 摊开的那一段里的公式
    if (!S.aiVisible || a.erasedAt) return;
    if (!gone(a, liveIds())) drawItem(a, false);
  }

  // 卡片挨着的那一点和它的半径（页面坐标）：长回答是圈号，收成小蓝点的短批注是那个点
  const markAt = (a) => (isDot(a) ? a.dot.at : a.at);
  const markR = (a) => (isDot(a) ? DOT_R + DOT_HALO : BADGE_R) * paperScale(a);

  // 卡片的位置：紧挨圈号（小蓝点），默认在右下方；放不下就翻到左边、上边，始终整个在屏幕里。
  // 摊在纸上的一段长回答、纸上的短批注浮出的小卡片：挨着那一块字放（placeCardBy）
  function placeCard(a) {
    if (isOpen(a)) { placeCardBy(openBox(a)); return; }
    if (isPop(a) && !isDot(a) && blankNb()) { placeCardBy(noteTextBox(a)); return; }
    const card = $('#answerCard'), at = markAt(a);
    measureStage();
    const v = S.view, s = v.s, cx = stageRect.left + v.tx + at[0] * s, cy = stageRect.top + v.ty + at[1] * s, r = markR(a) * s;
    const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight, m = 8;
    const w = card.offsetWidth, h = card.offsetHeight;
    let left = cx + r + 6, top = cy - r * 0.4;
    if (left + w > vw - m) { // 右边放不下：翻到左边（右沿对着圈号），放在圈号那一行的下面，下面放不下就放上面——不盖住所答的那一行
      left = cx + r - w;
      top = cy + r + 6;
      if (top + h > vh - m) top = cy - r - 6 - h;
    } else if (top + h > vh - m) top = cy + r * 0.4 - h; // 下面放不下：翻到上边（还在圈号右边）
    Object.assign(card.style, { left: `${clamp(left, m, Math.max(m, vw - m - w))}px`, top: `${clamp(top, m, Math.max(m, vh - m - h))}px` });
  }

  // 摊在纸上的一段长回答的卡片：放在那一段的右边、和它顶上齐平；右边放不下放左边，左右都放不下放在它下面（右沿对齐），
  // 下面也放不下放在上面；始终整个在屏幕里。卡片可以盖住那一段（卡片里就是同一段话），尽量不盖
  function placeCardBy(b) {
    const card = $('#answerCard');
    measureStage();
    const v = S.view, s = v.s, L = stageRect.left + v.tx + b[0] * s, R = stageRect.left + v.tx + b[2] * s;
    const T = stageRect.top + v.ty + b[1] * s, B = stageRect.top + v.ty + b[3] * s;
    const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight, m = 8, w = card.offsetWidth, h = card.offsetHeight;
    let left = R + 8, top = T;
    if (left + w > vw - m) {
      if (L - 8 - w >= m) left = L - 8 - w;
      else { left = R - w; top = B + 8; if (top + h > vh - m) top = T - 8 - h; }
    }
    Object.assign(card.style, { left: `${clamp(left, m, Math.max(m, vw - m - w))}px`, top: `${clamp(top, m, Math.max(m, vh - m - h))}px` });
  }

  // 卡片底下一排（2026-11-17，暂定）：摊开着的写「收起」，收着的写「摊在纸上」（只在空白本子里有）；
  // 等待期间保留其他已有档的入口；十分钟没回才开放下一次补写。
  function askOf(a) {
    const k = a && a.ask;
    return k && typeof k === 'object' && typeof k.t === 'number' && Date.now() - k.t < S.roundWait ? k : null;
  }
  const placingFull = new WeakSet();

  // 按卡片正文的固定宽度排一次，再换成屏幕像素。卡片最多半屏高，看完还要滑过两个整屏才自动放。
  function cardNeedsFullPage(text) {
    const box = document.createElement('div');
    box.className = 'answer-measure';
    box.setAttribute('data-lang-keep', '');
    fillText(box, text);
    document.body.appendChild(box);
    const contentHeight = box.offsetHeight;
    box.style.width = 'var(--answer-width)';
    const height = contentHeight * (box.getBoundingClientRect().width - 2) / CARD_W;
    box.remove();
    return height - window.innerHeight / 2 >= window.innerHeight * 2;
  }

  async function placeFullAnswer(a, jump, saved) {
    if (S.nb.local || a.full || a.moved || placingFull.has(a)) return;
    if (needPc()) return; // 离线时放不到推送本子（阶段 2b）
    const nb = S.nb.id, page = S.page, idx = S.idx, key = curKey(), gen = curGen();
    placingFull.add(a);
    if (cardItem() === a) updateCardActs();
    try {
      await (saved || flushSave());
      if (pendingSaves.has(jobKey(nb, key, idx, gen))) { toast('原页还没存好，请稍后再试'); return; }
      const moved = await (await api('/api/answer/full', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nb, key, gen, rev: page.rev, id: a.id }) })).json();
      // 服务已在原页存好去向。手上可能还开着这页或缓存着它，把同一条也换成圈号。
      const live = S.nb?.id === nb && pageInHand(idx, key);
      const item = live && live.ai.find((x) => x.id === a.id);
      if (item) {
        item.moved = moved;
        delete item.spread;
        if (live === S.page) {
          markDirty();
          renderAI();
          if (cardItem() === item) {
            if (S.cardInk || S.cardErase) S.card.stale = true;
            else refreshCard();
          }
        }
      }
      if (jump && S.page === page && cardItem() === a && !S.cardInk && !S.cardErase) await visitFullLink(moved, a);
      else if (item && S.page === live) toast('全文已放到推送本子', 2400);
    } catch (e) {
      toast(e.status ? e.message : '无法放到推送本子，请稍后再试', 3500);
    } finally {
      placingFull.delete(a);
      if (cardItem() === a) updateCardActs();
    }
  }

  async function visitFullLink(ref, a) {
    if (!ref) return;
    const page = S.page;
    let info;
    try {
      const q = new URLSearchParams({ nb: ref.nb, key: ref.key });
      if (typeof ref.gen === 'number') q.set('gen', ref.gen);
      info = await (await api('/api/notebook?' + q)).json();
    } catch (e) {
      if (S.page !== page) return;
      if (e.status !== 404) { toast('暂时打不开，请稍后再试'); return; }
      if (a && a.moved === ref) {
        delete a.moved;
        markDirty();
        if (cardItem() === a) refreshCard();
        await flushSave();
        toast('找不到全文页，全文已在原卡片显示');
      } else toast('找不到原来那一页');
      return;
    }
    if (S.page === page) await openNotebook(info.id, info.at, info);
  }

  function updateCardActs() {
    clearTimeout(S.askTimer);
    const box = $('#acActs'), a = cardItem(), sp = $('#acSpread'), full = $('#acFull');
    full.hidden = !isBadge(a) || S.nb.local;
    full.disabled = Boolean(a && placingFull.has(a));
    full.textContent = a && a.moved ? '去看全文' : '放到推送本子';
    const note = S.card?.note && isPop(a) && blankNb();
    if (!note && (!a || !S.card || S.card.note || a.type !== 'write')) { box.hidden = true; return; }
    box.hidden = false;
    $('#acTiers').hidden = false;
    if (note) {
      const dot = isDot(a);
      sp.hidden = false;
      sp.textContent = dot ? '放回纸上' : '收成蓝点';
      sp.dataset.act = dot ? 'topaper' : 'todot';
    } else {
      const open = isOpen(a);
      sp.hidden = Boolean(a.moved || a.keepNote) || (!open && !blankNb());
      sp.textContent = open ? '收起' : '摊在纸上';
      sp.dataset.act = open ? 'fold' : 'open';
    }
    const ask = askOf(a);
    // 卡片一直开着、到点还没回：到点把两个钮恢复（2026-11-18 外部审查：原来只刷新了「AI」按钮）
    if (ask) S.askTimer = setTimeout(updateCardActs, Math.max(0, ask.t + S.roundWait - Date.now()) + 50);
    const { current, bodies } = answerTiers(a);
    for (const btn of $('#acTiers').children) {
      const want = btn.dataset.want, mine = ask?.want === want;
      btn.disabled = mine || Boolean(ask && !bodies[want]);
      btn.classList.toggle('sent', mine);
      btn.dataset.available = String(Boolean(bodies[want]));
      btn.setAttribute('aria-pressed', String(current === want));
      btn.classList.toggle('marked', current !== want && marksOf(a).some((m) => !m.erasedAt && !m.req && markTier(a, m) === want));
      btn.textContent = mine ? '已发送' : SIZES[want];
    }
  }
  // 点了「摊在纸上」「收起」：卡片照旧开着，挪到新的位置旁边
  function cardSpreadAct() {
    const a = cardItem();
    if (!a) return;
    const act = $('#acSpread').dataset.act;
    if (act === 'todot' || act === 'topaper') { // 短批注：收成蓝点、放回纸上；小卡片照旧开着，换成新样子的那一张
      if (act === 'todot' ? noteToDot(a) : noteToPaper(a)) openCard(a);
      return;
    }
    if (act === 'fold') userFold(a); else userSpread(a);
    updateCardActs();
    placeCard(a);
  }

  // 把卡片里的某一块滑到卡片顶上（滑不到底的就停在最底下）
  function scrollCardTo(blk) {
    const b = cardBlocks().get(blk), card = $('#answerCard');
    if (b) card.scrollTop = Math.max(0, b.y * ((S.card && S.card.k) || 1) - 6);
  }

  // 打开一条长回答的卡片（一次只开一张），记为看过（存盘）。卡片是页面上的浮层，不是画在纸上的。
  // Claude 接着回了新的一段、还没看过：点开时滑到最新的那一段
  // 小蓝点浮出来的小卡片：内容的倍数按原来的 min(460, 半屏) 算（去掉两边的细框），卡片只有那几行宽
  function popScale() { return (Math.min(460, document.documentElement.clientWidth * 0.5) - 2) / CARD_W; }
  function popWidth(a) { const m = popMap(a); return `${Math.ceil((m.w * m.u + 2 * CARD_PX) * popScale() + 2)}px`; }

  function openCard(a) {
    // pop：短批注浮出来的小卡片——小蓝点的，和（2026-11-18 起）空白本子里纸上的短批注点一下浮出的（底下有「收成蓝点」）
    const card = $('#answerCard'), pop = isDot(a) || (isPop(a) && blankNb());
    closeCard();
    const segs = cardReplies(a), jump = !pop && !a.seen && !a.unreadTier && segs.length ? String(segs[segs.length - 1].id) : null;
    S.card = { id: a.id, k: 1, note: pop };
    card.classList.toggle('note-pop', pop); // 短批注浮出来的：样子和长回答的卡片分得开（见 style.css）
    renderCard(a);
    card.style.width = pop ? `min(calc(100vw - 16px), max(${popWidth(a)}, 240px))` : ''; // 底下的三档同组折行，正文仍沿用原来的倍数。
    updateCardNav(); // 顶上的「上一条」「下一条」：先定出不出，卡片多高才量得对
    updateCardActs(); // 底下一排（摊在纸上 / 收起、再短点、展开讲）：同样先定
    card.hidden = false;
    card.scrollTop = 0;
    layoutCard();
    placeCard(a);
    drawCardInk();
    if (jump) scrollCardTo(jump);
    if (pop) { if (isDot(a)) redrawBadge(a); } // 小蓝点：浮着的时候带一圈，看得出是哪一个（纸上的短批注不重画）
    else if (!a.seen) { // 看过了：圈号变空心，存下来
      a.seen = true;
      delete a.unreadTier;
      markDirty();
      renderAI();
    }
    // 手写体、公式的字还在载入：载入好再排一次（宽度固定，只是换行、行高可能变），红字跟着
    if (document.fonts && document.fonts.status !== 'loaded') {
      document.fonts.ready.then(() => {
        if (!S.card || S.card.id !== a.id) return;
        layoutCard();
        placeCard(a);
        drawCardInk();
        if (jump) scrollCardTo(jump);
      });
    }
  }

  // -- 卡片顶上的「上一条」「下一条」（2026-11-16 用户定，暂定）：按这一页圈号的顺序（圈号上的数字）换到相邻那条回答的卡片。
  // 擦掉的回答不算。小蓝点浮出来的小卡片不是回答，不出。用按钮不用滑动（免得和手掌打架）：手掌、手环碰到按钮不算点（bindUI 里的说明）。
  // 跨页（2026-11-16 夜用户试过后定，暂定）：这一页最后一条再点「下一条」，翻到后面最近的、有（没擦掉的）长回答的那一页，打开它的第一条；
  // 「上一条」同理往前，打开那一页的最后一条。要跨页时按钮上写出去哪一页（「下一条（第 5 页）›」）；整本的头和尾才变灰；
  // 整本只有这一条时两个都不出。别的页有没有回答：当前页、连续阅读取来的相邻页看页面数据，别的页看本子信息里服务算的 ans（answersAt）
  function cardSiblings() {
    return S.page ? S.page.ai.filter((a) => isBadge(a) && !a.erasedAt).sort((p, q) => (p.n || 0) - (q.n || 0)) : [];
  }
  const liveAnswers = (pg) => (pg && Array.isArray(pg.ai) ? pg.ai.filter((a) => isBadge(a) && !a.erasedAt).length : 0);
  // 第 i 页上没擦掉的长回答有几条：载着的页（当前页、连续阅读的相邻页）数一数，顺手记回本子信息；别的页用服务给的 ans
  // （打开本子时从各页的数据文件算的；载过、改过又放下的页，放下时记回来——rememberAnswers）
  function answersAt(i) {
    const pi = S.nb && S.nb.pageInfo && S.nb.pageInfo[i];
    const pg = i === S.idx ? S.page : (S.flowCache.get(i) || {}).page;
    if (pg) { if (pi) pi.ans = liveAnswers(pg); return liveAnswers(pg); }
    return pi ? Number(pi.ans) || 0 : 0;
  }
  // 载着的页放下之前（翻走、连续阅读换当前页、相邻页的缓存丢掉）：它上面有几条回答记回本子信息，之后不载它也知道
  function rememberAnswers(i, pg) {
    const pi = S.nb && S.nb.pageInfo && S.nb.pageInfo[i];
    if (pi && pg) pi.ans = liveAnswers(pg);
  }
  // 从第 i 页往 d 方向（1 往后、-1 往前）最近的、有长回答的那一页；没有是 null
  function answerPageFrom(i, d) {
    if (!S.nb) return null;
    for (let j = i + d; j >= 0 && j < S.nb.pages; j += d) if (answersAt(j) > 0) return j;
    return null;
  }
  function updateCardNav() {
    const nav = $('#acNav'), list = S.card && !S.card.note ? cardSiblings() : [], k = list.findIndex((o) => S.card && o.id === S.card.id);
    if (k < 0) { nav.hidden = true; return; }
    const before = k === 0 ? answerPageFrom(S.idx, -1) : null, after = k === list.length - 1 ? answerPageFrom(S.idx, 1) : null;
    nav.hidden = list.length < 2 && before === null && after === null; // 整本只有这一条
    if (nav.hidden) return;
    const prev = $('#acPrev'), next = $('#acNext');
    prev.disabled = k === 0 && before === null;
    next.disabled = k === list.length - 1 && after === null;
    prev.textContent = before === null ? '‹ 上一条' : `‹ 上一条（第 ${before + 1} 页）`;
    next.textContent = after === null ? '下一条 ›' : `下一条（第 ${after + 1} 页）›`;
  }
  // 卡片开着时这一页的回答多了、少了（Claude 又回了一条、撤销找回、擦掉）：按钮跟着变；按钮出来、收起时卡片高矮变了，重新摆
  function syncCardNav() {
    if (!S.card) return;
    const was = $('#acNav').hidden, a = cardItem();
    updateCardNav();
    if (a && was !== $('#acNav').hidden) placeCard(a);
  }
  // 换到前一条（d = -1）或后一条（d = 1）：和点那个圈号打开一样（紧挨它的圈号、它自己的红字和接着的回应、记为看过）。
  // 这一页到头了：翻到那个方向最近的有回答的页，打开它的第一条（往后）或最后一条（往前）
  function stepCard(d) {
    if (!S.card || S.card.note) return;
    const list = cardSiblings(), k = list.findIndex((o) => o.id === S.card.id), b = k >= 0 ? list[k + d] : null;
    if (b) { openCard(b); return; }
    const j = k >= 0 ? answerPageFrom(S.idx, d) : null;
    if (j !== null) answerOnPage(j, d < 0);
  }
  // 翻到第 j 页、打开它的第一条（last：最后一条）回答的卡片，和点那一页的圈号一样。连续阅读时那一页已经画在屏幕上下的，
  // 和点它的圈号一样换成当前页、屏幕不动；不然像 ‹ › 那样翻过去。圈号不在屏幕上（翻过去后在纸的下面）：先把纸挪到看得见它。
  // 输入页码的小框里能「回到」跳之前的那一页（noteJumpBack）
  async function answerOnPage(j, last) {
    const nb = S.nb;
    noteJumpBack();
    const n = S.flow ? flowStrip().find((m) => m.i === j) : null;
    if (!(n && activate(n.i, n.ent, n.D))) await openPage(j);
    if (S.nb !== nb || S.idx !== j || !S.page) return;
    const list = cardSiblings(), a = last ? list[list.length - 1] : list[0];
    if (!a) return;
    revealAt(a.at);
    openCard(a);
  }
  // 纸上 at 这一点不在屏幕里（或太靠下，卡片放不下）：纸挪一下，让它在屏幕上方约三分之一处；在的话不动
  function revealAt(at) {
    measureStage();
    const v = S.view, x = v.tx + at[0] * v.s, y = v.ty + at[1] * v.s, top = S.collapsed ? TOP_SAFE + 40 : 20;
    if (x >= 20 && x <= VW - 20 && y >= top && y <= VH - 160) return;
    S.view = clampView({ s: v.s, tx: x >= 20 && x <= VW - 20 ? v.tx : VW / 2 - at[0] * v.s, ty: VH * 0.3 - at[1] * v.s });
    S.fitMode = null;
    updateSegs();
    redrawAll();
  }

  // 开着的卡片内容变了（Claude 接着回了一段）：重排，滑到的位置不动
  function refreshCard() {
    const a = cardItem(), card = $('#answerCard');
    if (!a) return;
    if (S.card.note !== (isDot(a) || (isPop(a) && blankNb()))) { openCard(a); return; }
    S.card.stale = false;
    const top = card.scrollTop;
    renderCard(a);
    updateCardNav();
    updateCardActs();
    layoutCard();
    placeCard(a);
    card.scrollTop = top;
    drawCardInk();
  }

  // 收起卡片：点别处、落笔、挪动或缩放纸面、翻页、开抽屉时。卡片上正写着的一笔先收好
  function closeCard() {
    if (!S.card) return;
    if (S.cardInk) finishCardInk();
    if (S.cardErase) finishCardErase();
    S.cardDrag = null;
    S.cardShut = { id: S.card.id, t: performance.now() };
    const was = S.card.note && S.page ? S.page.ai.find((o) => o.id === S.card.id) : null;
    S.card = null;
    $('#answerCard').hidden = true;
    $('#acNav').hidden = true;
    $('#acActs').hidden = true;
    $('#acInk').textContent = '';
    if (was && isDot(was)) redrawBadge(was); // 小蓝点收回：那一圈去掉
  }

  // Claude 回应卡片上的红字（write 带 card）：接在那张卡片最下面成为一段，前面写着它回应的那句红字（q）；
  // 上面原来的回答和红字不动；这一轮交上去、还没被回应的红字记进这一段的 on。圈号重新变实心、跳两下。
  // 那张卡片不在了（擦掉了）：返回 null，照普通的长回答另标一个圈号，回应不丢
  function appendToCard(it, T) {
    const n = Number(it.card), text = String(it.text || '').trim();
    const a = S.page.ai.find((o) => o.id === it.cid && (isBadge(o) || (blankNb() && isPop(o) && (sizeOk(it.redo) || o.initialTier === 'brief'))))
      || (!it.echo && !(it.redo && it.cid) && S.page.ai.find((o) => isBadge(o) && o.n === n));
    if (!a || a.erasedAt || a.dismissed || !text) return null;
    if (sizeOk(it.redo)) return receiveTier(a, it, T);
    const more = moreOf(a);
    if (it.echo && more.some((m) => m.echo?.nb === it.echo.nb && m.echo.key === it.echo.key
      && m.echo.part === it.echo.part && m.req === T.req && m.text === text && (m.q || '') === (it.q || ''))) return null;
    // 重写和全文页的抄件都不消原卡片上的红字，等对应投递的回应到了再消。
    let on = [];
    if (!it.echo) {
      const answered = new Set(more.flatMap((m) => (Array.isArray(m.on) ? m.on : [])));
      const open = marksOf(a).filter((m) => m.req && !m.erasedAt && !answered.has(m.id));
      on = open.filter((m) => m.req === T.req);
      if (!on.length) on = open; // 不是按投递回的（比如没带 submission）：交了还没被回应的都算
    }
    const seg = withAuthor({ id: 'm' + uid(), t: it.echo ? T.t : Date.now(), req: T.req, text, on: on.map((m) => m.id) }, T); // 这一段是谁接的（可以和卡片不是同一个对话）
    if (it.echo) seg.echo = it.echo;
    if (it.q) seg.q = String(it.q);
    a.more = (Array.isArray(a.more) ? a.more : []).concat([seg]);
    a.seen = false;
    delete a.unreadTier;
    if (!seg.echo && isOpen(a)) delete a.spread;
    if (!isOpen(a)) S.fresh.set(a.id, performance.now());
    markDirty();
    redrawBadge(a);
    if (S.card && S.card.id === a.id) {
      if (S.cardInk || S.cardErase) S.card.stale = true; // 正在卡片上写：写完再排
      else refreshCard();
    }
    return a;
  }

  // 这一页交上去了，交到 t 为止（平板的时钟）：lastSent 只往后挪。单页交时记交稿的时刻（send）；几页一起交时电脑记下的是
  // 那一页当时最后一次落笔、擦除的时刻（pages.last_touch）——之后写的都比它晚，之前写的都不再算「上次交稿之后写的」。
  // lastSent 以前只有 noteFollowups 用（红笔批过的短批注收成卡片，2026-11-18 起不收了），现在只是记着；服务端判断哪页有新字看的是它自己记的 seen。返回改了没有
  function markPageSent(page, t) {
    if (!page || typeof t !== 'number' || !(t > (page.lastSent || 0))) return false;
    page.lastSent = t;
    return true;
  }

  // 卡片上的这些红字发给 AI 了：cards 是 {长回答 id: [红字 id]}，req 是这一轮的投递编号。
  // 同一笔红字再交一次，记最近的那一轮（投递编号按时间排，只往后换）。返回改了几笔
  function markCardsSent(page, cards, req) {
    if (!page || !cards || typeof cards !== 'object' || !req) return 0;
    let n = 0;
    for (const a of page.ai) {
      const ids = cards[a.id];
      if (!Array.isArray(ids)) continue;
      for (const m of marksOf(a)) if (ids.includes(m.id) && (!m.req || String(req) > String(m.req))) { m.req = String(req); n++; }
    }
    if (n && page === S.page && S.card) updateCardActs();
    return n;
  }

  // -- 纸上的短批注上写了红字。2026-11-14 定的是：点「AI」交稿的那一刻，这条批注收成一个圈号、变成一张卡片（红字挪进卡片，
  // 回应接在卡片下面）。2026-11-18 用户改了（《产品定义》第 2 节「红笔批过的短批注留在纸上」）：蓝字和红字都原样留在纸上，
  // 不再收成圈号、变卡片；交上去时书写过程里写明那组红笔写在哪条蓝字批注上（服务 pages.red_on_notes，「写在上面」的判法和原来一样：
  // 红笔那组有一笔压到批注的字四周放宽 NOTE_PAD 的一块），AI 照别的红笔问题回在红字旁边。收成小蓝点改成用户自己点（noteToDot、noteToPaper）。
  // 以前已经变成的卡片（下面这些字段）留着：{ id（还是原来那条的）, type: 'write', text（原话）, q?, on（原来所指的笔迹）, n, at, seen: true,
  //   adopted?, marks, sheet, from（原来那条批注，原样）, fromMap（纸上那一块怎么换算进卡片：{x0, y0, w, h, u}，卡片里 x = 16 + (纸上 x − x0)·u，
  //   y = (纸上 y − y0)·u，从卡片最上面那块的顶量）, fromAt（变的时刻） }；卡片上照旧能点「摊在纸上」（2026-11-18 起）
  const FOLLOW_TYPES = new Set(['note', 'question']);
  const NOTE_PAD = 10; // 短批注的字（21 号）四周放宽这么多页面单位（约半个字高）：红字压到这一圈里就算写在它上面（服务 pages.NOTE_PAD 同一个数）
  const CARD_PX = 16, CARD_PT = 12, CARD_TW = CARD_W - 32; // 卡片内容的左边距、上边距、一行能排多宽（style.css 里 #acPage 的 padding）

  function fromNote(a) {
    const f = a && a.from, m = a && a.fromMap;
    return Boolean(f && f.lay && Array.isArray(f.lay.lines) && m && m.u > 0 && m.w > 0 && m.h > 0);
  }

  // 短批注在纸上的字占的那一块（页面坐标）：每行按纸上的字体量宽（不按排版时留的整栏宽），高从第一行字顶到最后一行字底
  function noteTextBox(a) {
    const L = a.lay, n = Math.max(1, L.lines.length);
    measure.font = `${L.fs}px ${FONT}`;
    const tw = Math.max(L.fs, ...L.lines.map((ln) => measure.measureText(ln).width));
    return [L.x, L.y + 2, L.x + tw, L.y + (n - 1) * L.lh + L.fs * 1.2];
  }

  // 一笔压到框 b 里的长度（沿笔画每 3 个单位数一点）：0 就是没碰到
  function inkInBox(st, b) {
    const sb = strokeBox(st), p = st.pts, inside = (x, y) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3];
    if (sb[2] < b[0] || sb[0] > b[2] || sb[3] < b[1] || sb[1] > b[3]) return 0;
    if (p.length === 1) return inside(p[0][0], p[0][1]) ? 1 : 0;
    let n = 0;
    for (let i = 1; i < p.length; i++) {
      const [x0, y0] = p[i - 1], [x1, y1] = p[i], k = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / 3));
      for (let j = i === 1 ? 0 : 1; j <= k; j++) if (inside(x0 + ((x1 - x0) * j) / k, y0 + ((y1 - y0) * j) / k)) n++;
    }
    return n;
  }

  // 卡片最上面那块里原来那几行字的排版（相对那一块的顶，卡片的固定宽度下的单位），给服务端画卡片的图用：
  // 和纸上同一个字体量每行的宽；基线和卡片上画的一样（服务端把基线画在 y + h/2 + 0.35·字号）
  function noteRows(a) {
    const L = a.from.lay, m = a.fromMap, fs = L.fs * m.u;
    measure.font = `${L.fs}px ${FONT}`;
    return L.lines.map((ln, i) => ({ ln, base: (L.y + L.fs + i * L.lh - m.y0) * m.u })).filter((r) => r.ln.trim())
      .map((r) => ({ x: r1(CARD_PX + (L.x - m.x0) * m.u), y: r1(r.base - 0.85 * fs), w: r1(measure.measureText(r.ln).width * m.u), h: r1(fs), fs: r1(fs),
        t: r.ln.trim(), k: '' }));
  }
  function noteSheet(a) {
    const m = a.fromMap, h = r1(m.h * m.u);
    return { w: CARD_W, h: r1(CARD_PT + h + 14), t: Date.now(), blocks: [{ id: 'a', y: CARD_PT, h, rows: noteRows(a) }] };
  }

  // 卡片最上面那块：短批注原来那几行，照纸上的样子画（同一个字体、字号、换行、每个字的歪斜），整块按 u 缩放；
  // 写出框的红字要用的地方（左右上下）在 fromMap 里已经留出来了
  // L：纸上那几行的排版（lay），m：纸上那一块怎么换算进卡片（fromMap / popMap），seed：每个字歪斜的种子（和纸上一样，用那条批注的 id）
  function fillNote(box, L, m, seed, limit = L.lines.length) {
    box.textContent = '';
    const h = L.lines.length > limit ? L.y - m.y0 + (limit - 1) * L.lh + L.fs * 1.3 : m.h;
    const sv = el('svg', { class: 'ac-note', width: f1(m.w * m.u), height: f1(h * m.u), viewBox: `${m.x0} ${m.y0} ${m.w} ${h}`, preserveAspectRatio: 'xMinYMin meet' }, box);
    L.lines.slice(0, limit).forEach((line, i) => {
      el('text', { x: f1(L.x), y: f1(L.y + L.fs + i * L.lh), 'font-size': L.fs, rotate: jitter(line, seed + i) }, sv).textContent = line;
    });
  }

  // 小蓝点浮出来的小卡片：纸上那几行字（noteTextBox）四周留一点，下面再留一行写红字的地方，按卡片的固定宽度换算（和以前的 noteToCard 同一个算法）。
  // 第一次在上面写红字时记进 popMap（finishCardInk），之后都照它，变成卡片时也照它
  const POP_PAD = 6, POP_ROOM = 34;
  function popMap(a) {
    const p = a.popMap;
    if (p && p.u > 0 && p.w > 0 && p.h > 0) return p;
    const tb = noteTextBox(a), E = [tb[0] - POP_PAD, tb[1] - POP_PAD, tb[2] + POP_PAD, tb[3] + POP_PAD + POP_ROOM], w = E[2] - E[0], h = E[3] - E[1];
    return { x0: n1(E[0]), y0: n1(E[1]), w: n1(w), h: n1(h), u: Math.floor(Math.min(1 / paperScale(a), CARD_TW / w) * 1000) / 1000 };
  }

  // 收成的圈号放哪：批注原来所指的笔迹旁（和长回答的圈号一样，那组笔迹最后一行的右边）；指着印刷文字（box）的放在那块的右边；
  // 没指着什么（指的笔迹没了、指的是整页）放在它原来那几行字的左上角。那里有东西就往右、往下让
  function noteBadgeAt(page, G, a, except = null) {
    const r = BADGE_R * paperScale(a);
    const ids = new Set(Array.isArray(a.on) ? a.on : []), ss = inkStrokes(page).filter((s) => ids.has(s.id) && !s.erasedAt);
    let row = ss.length ? boxOf(strokeRows(ss).pop()) : null;
    if (!row && !ids.size && Array.isArray(a.box) && a.box.length === 4 && a.box[2] - a.box[0] < 0.9 * G.W) row = a.box;
    if (row) return badgeSpot(row[2] + BADGE_GAP * paperScale(a) + r, (row[1] + row[3]) / 2, page, G, r, except);
    return badgeSpot(a.lay.x + r, a.lay.y + r, page, G, r, except);
  }

  // 收成小蓝点的短批注，浮出来时上面写了红字（阶段 D1）：点「AI」交稿时同样收成圈号、变成卡片。红字本来就在它那张小卡片上
  // （坐标是小卡片里的），换算（popMap）照搬成卡片最上面那块的换算（fromMap），卡片最上面那块和小卡片排得一样，红字不错位。
  // 圈号放在所指的笔迹旁（和以前的 noteToCard 一样）。2026-11-18 起小卡片上不能再写红字，这里只剩以前写下、还没交的。返回新条目
  function dotToCard(page, G, a) {
    const map = popMap(a), from = JSON.parse(JSON.stringify(a));
    delete from.marks;
    delete from.popMap;
    const item = { id: a.id, req: a.req, type: 'write', t: a.t, text: String(a.text || ''), on: Array.isArray(a.on) ? a.on.slice() : [] };
    if (a.blueScale !== undefined) item.blueScale = a.blueScale;
    if (a.author) item.author = a.author; // 收成卡片还是那个对话写的（2026-11-17）
    if (a.q) item.q = String(a.q);
    if (a.adopted) item.adopted = true;
    item.n = nextBadgeNo(page);
    item.seen = true; // 原来那句用户看过了
    item.marks = marksOf(a).map((m) => Object.assign({}, m, { blk: 'a' }));
    if (a.ask || a.tiers) {
      // 旧蓝点上还存着红字，交稿时先变成卡片；在途的切档回包仍要能接回这个 id。
      item.initialTier = 'brief';
      item.tier = 'brief';
      item.tiers = answerTiers(a).bodies;
      for (const key of ['ask', 'tierRev', 'tierRequests']) if (a[key] !== undefined) item[key] = a[key];
      for (const key of ['ask', 'tiers', 'tierRev', 'tierRequests']) delete from[key];
    }
    setNoteSource(item, from, map);
    item.fromAt = Date.now();
    page.ai[page.ai.indexOf(a)] = item;
    item.at = noteBadgeAt(page, G, from);
    return item;
  }

  // 两种变成卡片的入口都用纸上的分行和小卡片的换算，原有红字才会落在同一个字上。
  function setNoteSource(card, from, map) {
    card.from = from;
    card.fromMap = map;
    card.sheet = noteSheet(card);
  }

  // 点「AI」交稿前：把这一页写在短批注上的红字都收成卡片。page、G、undo：哪一页、那一页的纸、那一页的撤销记录（默认当前页）。
  // 撤销记录里「写了这一笔」改成「卡片上写了这一笔」：撤销照样撤得掉它（从卡片上撤），和别的笔迹在同一个次序里。
  // 收成小蓝点、浮出来时写了红字的，也在这时变成卡片（dotToCard；红字本来就记作卡片上的，撤销记录不用改）。返回变了几条
  // 2026-11-18 用户改了 2026-11-14 的决定：纸上的短批注被红笔批过也留在纸上，不再收成圈号、变成卡片——红字照旧是纸上的红笔，
  // 交上去时书写过程里写明那组红笔写在哪条蓝字批注上（服务 pages.red_on_notes），AI 照别的红笔问题回在红字旁边。
  // 这里只剩以前在小蓝点浮出的小卡片上写过、还没交的红字（现在小卡片上不能再写红字）：照旧变成卡片交，红字不丢
  function followupsToCards(page = S.page, G = S, undo = S.undo) {
    const list = [];
    const live = page ? liveIds(page) : new Set();
    const dots = page ? page.ai.filter((a) => isDot(a) && !a.initialTier && hasUnsentMarks(a) && !a.erasedAt && !a.dismissed && !gone(a, live)) : [];
    if (S.card && dots.some((a) => a.id === S.card.id)) closeCard();
    for (const a of dots) dotToCard(page, G, a);
    const n = list.length + dots.length;
    if (n && undo) { redoList(undo).length = 0; updateRedo(); } // 笔迹挪进了卡片：之前撤销的几步对不上了，不再重做
    if (n && page === S.page) { closeCard(); drawInk(); renderAI(); markDirty(); }
    return n;
  }

  // 几页一起交：别的页上（旧数据里）小蓝点浮出时写下、还没交的红字也先收成卡片，排进存盘队列。用手上最新的那份：相邻页的缓存、还没存上的那份；
  // 都没有才从电脑上取（取的时候那一页被翻到了、或又有了没存上的改动，这次就不动它，那一页的红字照旧当普通的红笔交）
  async function followupsElsewhere(list) {
    const nb = S.nb;
    let changed = 0;
    for (const i of list || []) {
      if (S.nb !== nb || i === S.idx) continue;
      const pk = keyAt(nb, i), jk = jobKey(nb.id, pk, i, nbGen(nb)), cached = S.flow ? S.flowCache.get(i) : null, job = pendingSaves.get(jk);
      let page = (cached && cached.page) || (job && job.page) || null;
      if (!page) {
        try { page = await fetchPage(nb, i); } catch (e) { continue; }
        if (S.nb !== nb || i === S.idx || (S.flow && S.flowCache.has(i)) || pendingSaves.has(jk)) continue;
        if (pk && pageKeys.get(page) && pageKeys.get(page) !== pk) continue; // 页序在别处改过了，取来的是别的页：这次不动它
        if (pageGens.has(page) && pageGens.get(page) !== nbGen(nb)) continue; // 书在别处更新过：键一样也可能是别的页，这次不动它
      }
      if (!followupsToCards(page, geomOf(page, i), S.undos.get(nb.id + '#' + i) || (cached && cached.undo) || null)) continue;
      const key = pageKeys.get(page) || (job && job.key) || pk; // 按这一页自己的键存（gen 也按它自己记着的）
      const gen = pageKeys.get(page) ? pageGens.get(page) : job && job.key ? job.gen : nbGen(nb);
      pendingSaves.set(jobKey(nb.id, key, i, gen), { nb: nb.id, i, key, gen, body: JSON.stringify(serializePage(page)), page, seq: ++saveSeq });
      changed++;
    }
    if (changed && S.flow) redrawAll(); // 画在屏幕上的相邻页：那条批注换成了圈号
    return changed;
  }

  // -- 卡片上的笔、橡皮、手指：红笔写在卡片上，黑笔收起卡片，橡皮擦卡片上的红字，手指上下滑（笔刚用过一秒内落下的不算）
  function cardDown(e) {
    if (!S.card) return;
    const tg = e.target && e.target.closest ? e.target : null;
    if (tg && tg.closest('#acNav')) return; // 顶上的「上一条」「下一条」：照常是按钮（不写字、不滑卡片，见 bindUI）
    // 底下一排（2026-11-17）：钮照常是按钮；手指按在钮之间的空处照常滑卡片（卡片底部常是手指要滑的地方），笔落在那里不写字
    if (tg && tg.closest('#acActs') && (tg.closest('button') || e.pointerType !== 'touch')) {
      if (e.pointerType === 'pen') S.penAt = performance.now(); // 笔刚用过：紧接着落下的手指照旧当手掌
      return;
    }
    e.preventDefault();
    const card = $('#answerCard');
    if (e.pointerType === 'touch') {
      // 笔正在卡片上写、擦，或笔刚用过：多半是手掌、手环，不管它；已经有一根手指在滑：第二根不管
      if (S.cardInk || S.cardErase || S.cardDrag || penJustUsed()) return;
      S.cardDrag = { pid: e.pointerId, y: e.clientY, top: card.scrollTop };
      try { card.setPointerCapture(e.pointerId); } catch (err) { /* 有些浏览器不支持 */ }
      return;
    }
    if (e.pointerType === 'pen') S.penAt = performance.now();
    // 笔落下时还按着的手指（手掌、手环）：不再跟着它滑卡片、挪纸
    S.cardDrag = null;
    if (touches.size) { touches.clear(); gesture = null; if (!flowCheck()) redrawAll(); }
    if (S.cardInk) finishCardInk(); // 上一笔的抬笔没到：先收好
    if (S.cardErase) finishCardErase();
    const tool = isEraserButton(e) ? 'eraser' : S.tool;
    if (tool === 'pen' || tool === 'lasso') { closeCard(); return; } // 黑笔落在卡片里：卡片收起，这一笔不留（用户：蓝字上肯定是红笔而不是黑笔）。卡片上没有套索，一样收起
    // 短批注浮出的小卡片（2026-11-18 起）：不在上面写红字——要批它，放回纸上（或就在纸上）用红笔写在它旁边。红笔落下也是收起
    if (tool === 'red' && S.card.note) { closeCard(); return; }
    if (!cardItem()) return;
    try { card.setPointerCapture(e.pointerId); } catch (err) { /* 有些浏览器不支持 */ }
    const [x, y] = cardPoint(e);
    if (tool === 'red') {
      S.cardInk = { id: uid(), t0: Date.now(), w: PEN_W, c: 'r', pts: [[r1(x), r1(y), Math.round(pressureOf(e) * 100) / 100, 0]], _pid: e.pointerId, _ts0: e.timeStamp };
      drawCardLive();
    } else if (tool === 'eraser') {
      S.cardErase = { pid: e.pointerId, ids: [] };
      eraseCardAt(x, y);
    }
  }
  function cardMove(e) {
    const d = S.cardDrag, card = $('#answerCard');
    if (d && e.pointerId === d.pid) { card.scrollTop = d.top - (e.clientY - d.y); return; }
    const st = S.cardInk;
    if (st && e.pointerId === st._pid) {
      const evs = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
      for (const ev of evs.length ? evs : [e]) {
        const [x, y] = cardPoint(ev), p = st.pts, last = p[p.length - 1];
        if (Math.hypot(x - last[0], y - last[1]) < 0.35) continue;
        p.push([r1(x), r1(y), Math.round(((pressureOf(ev) + last[2]) / 2) * 100) / 100, Math.max(last[3], Math.round(ev.timeStamp - st._ts0))]);
      }
      drawCardLive();
      return;
    }
    if (S.cardErase && e.pointerId === S.cardErase.pid) { const [x, y] = cardPoint(e); eraseCardAt(x, y); }
  }
  function cardUp(e) {
    if (S.cardDrag && e.pointerId === S.cardDrag.pid) { S.cardDrag = null; return; }
    if (e.pointerType === 'pen') S.penAt = performance.now();
    if (S.cardInk && e.pointerId === S.cardInk._pid) { finishCardInk(); return; }
    if (S.cardErase && e.pointerId === S.cardErase.pid) finishCardErase();
  }

  // 排版只在落纸时量一次。忽略擦掉的笔和独立记号；附近样本太少时用全页中位数。
  const paperScale = (a) => Number.isFinite(a?.blueScale) ? clamp(a.blueScale, 1, 2.8) : 1;
  function newPaperScale(it, T) {
    let ref = String(it.anchor || '').trim().toLowerCase();
    if ((!ref || ref === 'end') && it.type === 'write') ref = lastQuestion(T);
    if (/^\d+$/.test(ref)) ref = 'g' + ref;
    const group = T.groups.get(ref), ids = new Set(group?.ids || []);
    const target = inkStrokes().filter((s) => ids.has(s.id) && !s.erasedAt && s.pts.length);
    const anchor = it.box ? resolveRef(it, 'anchor', T) : target.length ? boxOf(target) : group?.bbox || lastRowBox();
    // 同一批回复同步落纸，看到的是同一份笔迹；多条批注和读法共用一次分组。
    if (!T.heightSamples) {
      T.heightSamples = [];
      for (const g of computeGroups(inkStrokes())) {
        if (g.mark) continue;
        const ss = g.strokes.filter((s) => !s.erasedAt && s.pts.length);
        const h = charH(ss);
        if (h) T.heightSamples.push({ h, box: boxOf(ss) });
      }
    }
    if (!T.heightSamples.length) return 1;
    const samples = T.heightSamples.map(({ h, box }) => ({ h, d: anchor ? boxDist(anchor, box) : Infinity }));
    const nearest = samples.reduce((a, b) => a.d <= b.d ? a : b);
    const radius = 6 * (charH(target) || nearest.h);
    const near = samples.filter((s) => s.d <= radius);
    const hs = (near.length >= 3 ? near : samples).map((s) => s.h).sort((a, b) => a - b);
    const mid = Math.floor(hs.length / 2);
    const hl = (hs[mid] + hs[Math.floor((hs.length - 1) / 2)]) / 2;
    return clamp(hl / 38, 1, 2.8);
  }

  function buildItem(it, T) {
    const id = uid(), rnd = rng(id);
    const base = withAuthor({ id, req: T.req, type: it.type, t: Date.now(), level: T.level }, T); // 带上是谁写的（下面各种都在 base 上加）
    const on = refIds(it, 'anchor', T);
    if (on) base.on = on;
    if (blankNb() && !it.full && (FOLLOW_TYPES.has(it.type) || MARK_TYPES.has(it.type) ||
        VOTE_TYPES.has(it.type) || it.type === 'write' || it.type === 'formula')) {
      base.blueScale = newPaperScale(it, T);
    }
    if (it.type === 'note' || it.type === 'question' || it.type === 'suggest') {
      if (blankNb()) return buildFreeNote(it, T, base, rnd); // 空白本子：不留批注栏，在所指的笔迹旁找空白
      ensureMargin();
      const box = resolveRef(it, 'anchor', T);
      const lines = wrapText(it.text, NOTE_W, NOTE_FS);
      const h = lines.length * NOTE_LH + 8;
      const ay = (box[1] + box[3]) / 2;
      const nx = noteX();
      const y = findFreeY(clamp(ay - NOTE_LH * 0.7, S.Y0 + 6, S.pageH - h - 6), h, nx - 6, nx + NOTE_W);
      const lay = { x: nx, y, w: NOTE_W, h, lines, fs: NOTE_FS, lh: NOTE_LH };
      const paths = [];
      if (box[0] < S.W - 4) {
        const sx = nx - 8, sy = y + NOTE_LH * 0.55;
        const px = clamp(sx, box[0], box[2]), py = clamp(sy, box[1], box[3]);
        paths.push({ d: sketchLine(px + 6, py, sx, sy, rnd, 10), cls: 'leader', w: 1.3 });
      }
      if (it.type === 'suggest') { // 修改建议：要改的那块框上虚线框；记下它是不是书页上的字
        const b = [box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6].map(f1);
        paths.push({ d: `M${b[0]} ${b[1]} L${b[2]} ${b[1]} L${b[2]} ${b[3]} L${b[0]} ${b[3]} L${b[0]} ${b[1]}`, cls: 'sbox', w: 1.6 });
        // 推送页（「Claude 推送」那本）的底图铺满整页：指着我手写的字（anchor 是笔迹编号）的建议不算在文档上（阶段 C 修的小毛病）
        const onMyInk = Boolean(S.nb && S.nb.kind === 'board' && base.on);
        if (S.bgImg && !onMyInk && centerIn(box, [0, 0, W, S.baseH])) base.onDoc = true;
        else { base.type = 'note'; paths.pop(); } // 写在我自己的字上：我自己改，画成页边批注，不出采纳 / 不采纳
      }
      return Object.assign(base, { text: it.text, box, lay, paths, hit: [nx - 6, y - 4, nx + NOTE_W, y + h + 4] });
    }
    if (it.type === 'write') { // 长回答：纸上只标一个圈号
      if (!String(it.text || '').trim()) return null;
      // 没指着笔迹：答了哪道由服务判（2026-12-16，send-c）——这一页只剩一道没答时服务在条目上带 answersRed（那一组的组号），
      // 照它记那一组的笔；没带的不记（以前把这一轮交上去的红笔全记成它答的，下一轮它们被标成回答过，问题就悄悄掉了）。
      // answersRed 只在这里用，不存进页面（buildAnswer 只抄它认得的字段）
      if (!base.on && it.answersRed) { const ids = refIds({ anchor: it.answersRed }, 'anchor', T); if (ids) base.on = ids; }
      return buildAnswer(it, T, base);
    }
    if (MARK_TYPES.has(it.type)) return buildMark(it, resolveRef(it, 'anchor', T), base, rnd);

    if (MAP_TYPES.has(it.type)) return buildMap(it, T, base, rnd);
    if (it.type === 'sketch') return buildSketch(it, T, base, rnd);
    if (it.type === 'formula') return buildFormula(it, T, base);
    if (it.type === 'figure') return buildFigure(it, T, base);
    if (it.type === 'underline') {
      const b = resolveRef(it, 'anchor', T), y = b[3] + 6;
      const d = sketchLine(b[0] - 4, y, b[2] + 4, y + (rnd() - 0.5) * 4, rnd, 5) + ' ' +
        sketchLine(b[0] + 2, y + 3, b[2] + 1, y + 2 + (rnd() - 0.5) * 3, rnd, 5);
      return Object.assign(base, { box: b, paths: [{ d, w: 2.2 }], hit: [b[0] - 8, b[3] - 4, b[2] + 8, b[3] + 18] });
    }
    if (it.type === 'circle') {
      const b = resolveRef(it, 'anchor', T);
      const cx = (b[0] + b[2]) / 2, cy = (b[1] + b[3]) / 2, rx = (b[2] - b[0]) / 2 + 14, ry = (b[3] - b[1]) / 2 + 11;
      return Object.assign(base, { box: b, paths: [{ d: sketchEllipse(cx, cy, rx, ry, rnd), w: 2.2 }],
        hit: [cx - rx - 6, cy - ry - 6, cx + rx + 6, cy + ry + 6] });
    }
    if (it.type === 'arrow') {
      const a = resolveRef(it, 'from', T), b = resolveRef(it, 'to', T);
      const ar = arrowPaths(a, b, rnd);
      delete base.on;
      const to = refIds(it, 'to', T), from = refIds(it, 'from', T);
      if (to) base.on = to;
      if (from) base.on2 = from;
      const item = Object.assign(base, { box: b, paths: [{ d: ar.shaft, w: 2 }, { d: ar.head, w: 2 }],
        hit: [Math.min(ar.x1, ar.x2) - 10, Math.min(ar.y1, ar.y2) - 10, Math.max(ar.x1, ar.x2) + 10, Math.max(ar.y1, ar.y2) + 10] });
      if (it.text) {
        item.text = it.text;
        item.lay = { x: ar.lx, y: ar.ly - 18, w: 200, h: 24, lines: [it.text.slice(0, 16)], fs: 18, lh: 24 };
      }
      return item;
    }
    return null;
  }

  const BLOCK_TYPES = new Set(['sketch', 'formula', 'figure']); // 占一整块的：示意图、公式、图
  // 页面内容的下沿：书页、推送页只算正文区（页边那一栏是批注）；空白本子没有那一栏，纸上所有的东西都算（批注、小蓝点也算）
  function contentBottom() {
    let b = 0;
    if (blankNb()) { for (const o of roomObstacles()) b = Math.max(b, o[3]); return b || 20; }
    for (const st of inkStrokes()) if (!st.erasedAt) { const bb = strokeBox(st); if (bb[0] < S.W) b = Math.max(b, bb[3]); }
    for (const a of S.page.ai) if (isBadge(a) && !a.erasedAt) b = Math.max(b, (isOpen(a) ? openBox(a) : badgeBox(a))[3]);
    for (const a of S.page.ai) if (BLOCK_TYPES.has(a.type) && a.hit && !a.dismissed) b = Math.max(b, a.hit[3]);
    return b || 20;
  }

  // 从 y 往下找一块不压着笔迹、圈号和其他整块的空白（空白本子：Claude 别的东西——批注、小蓝点、批改符号——也让开）
  function freeBlockY(x, w, h, y) {
    const boxes = [];
    if (blankNb()) boxes.push(...roomObstacles());
    for (const st of inkStrokes()) if (!st.erasedAt) boxes.push(strokeBox(st));
    for (const a of S.page.ai) if (isBadge(a) && !a.erasedAt) boxes.push(badgeBox(a, 4));
    for (const a of S.page.ai) if (BLOCK_TYPES.has(a.type) && a.hit && !a.dismissed) boxes.push(a.hit);
    for (let guard = 0; guard < 300; guard++) {
      const hit = boxes.filter((b) => b[0] < x + w && b[2] > x && b[1] < y + h && b[3] > y);
      if (!hit.length) return y;
      y = Math.max.apply(null, hit.map((b) => b[3])) + 20;
    }
    return y;
  }

  // 书页、推送页的页边批注排在哪一高度：从 y 起找一段高 h 的空，不压别的批注（擦掉的、以前横划掉的、指着的字擦光了的不算：
  // 2026-11-15 修的，原来擦掉的蓝字仍占着位置，把新批注挤到栏底），也不压写在这一栏里（x0–x1）的笔迹和圈号（2026-11-14 修的：
  // 用户的字写进了页边，批注锚在它上面时原来正好压在它上面）。
  // opt（套索挪动时排页边的短批注用，见 colY）：ai 代替 S.page.ai、boxes 代替笔迹的外框（挪过以后的样子），skip 不算的那几条的 id，
  // colOnly 别的批注也只算横向和这一栏（x0–x1）重叠的（到的时候是整页上带排版的批注都算，不管左右）
  function findFreeY(y, h, x0 = -Infinity, x1 = Infinity, opt = {}) {
    const live = liveIds(), ai = (opt.ai || S.page.ai).filter((a) => !opt.skip || !opt.skip.has(a.id));
    const across = (L) => !opt.colOnly || (L.x < x1 && L.x + (L.w || 0) > x0);
    const occ = ai.filter((a) => a.lay && a.type !== 'arrow' && a.type !== 'write' && !a.erasedAt && !a.dismissed && !gone(a, live) && across(a.lay))
      .map((a) => [a.lay.y, a.lay.y + a.lay.h]);
    const boxes = opt.boxes || inkStrokes().filter((st) => !st.erasedAt && st.pts.length).map(strokeBox);
    for (const b of boxes) if (b[2] > x0 && b[0] < x1) occ.push([b[1], b[3]]);
    for (const a of ai) {
      if (!isBadge(a) || a.erasedAt) continue;
      const b = badgeBox(a);
      if (b[2] > x0 && b[0] < x1) occ.push([b[1], b[3]]);
    }
    const free = (yy) => yy >= S.Y0 + 4 && yy + h <= S.pageH - 4 && occ.every((o) => yy + h + 6 <= o[0] || yy >= o[1] + 6);
    if (free(y)) return y;
    const cands = [];
    for (const o of occ) cands.push(o[1] + 6, o[0] - h - 6);
    const ok = cands.filter(free).sort((p, q) => Math.abs(p - y) - Math.abs(q - y));
    return ok.length ? ok[0] : y;
  }

  // ------------------------------------------------------------ 空白本子：Claude 的东西自己找空白，挡路时收成小蓝点（阶段 D1）
  // 《产品定义》第 3 节「短的回在原处」「能画」：空白本子里不预留批注栏，短批注在所指的笔迹旁找一块空白放下、用细线连过去；
  // 找不到空白，或之后用户的黑笔压到了它，就收成所指笔迹旁的一个小蓝点（没有数字；有数字的圈号是长回答），点一下在旁边浮出来，
  // 点别处、落笔收回（和长回答的卡片同一套：浮出来时红笔写在上面不收，点「AI」时连红字一起变成卡片）。不做手动收起（手环会误触）。
  // 收起的状态记在那条批注的 dot 里：{ at: 小蓝点的圆心, t: 收起的时刻, why: 'ink'（被黑笔压到）| 'room'（到的时候旁边放不下）,
  // by?: 压到它的那一笔 }；没有 dot 的就是展开着。lay 的意思不变（那几行字在纸上排在哪；收起了纸上就不画）。
  // 图和公式也先看所指内容的右边、再看下面；它们不收起，在上面写画不碍事。书页、推送页照旧（页边一栏）

  function isDot(a) {
    return Boolean(a) && FOLLOW_TYPES.has(a.type) && Boolean(a.dot) && Array.isArray(a.dot.at) && a.dot.at.length === 2 && a.dot.at.every((v) => typeof v === 'number');
  }
  function dotBox(a, pad = 0) {
    const r = (DOT_R + pad) * paperScale(a);
    return [a.dot.at[0] - r, a.dot.at[1] - r, a.dot.at[0] + r, a.dot.at[1] + r];
  }

  // 页面坐标 (x, y) 处的小蓝点。手指点：范围比点大（屏幕上至少 22 像素，和圈号一样）；笔点（reach 给了）：只认点上和紧挨着的，
  // 免得在它旁边写一个句号、i 上的一点被当成点开它
  function dotAtWorld(x, y, page = S.page, reach) {
    if (!page || !S.aiVisible) return null;
    const live = liveIds(page);
    let best = null, bestD = Infinity;
    for (const a of page.ai) {
      if (!isDot(a) || a.erasedAt || a.dismissed || gone(a, live)) continue;
      const d = Math.hypot(x - a.dot.at[0], y - a.dot.at[1]);
      const r = reach === undefined ? Math.max((DOT_R + 8) * paperScale(a), 22 / S.view.s) : reach * paperScale(a);
      if (d <= r && d < bestD) { best = a; bestD = d; }
    }
    return best;
  }

  // 画一个小蓝点：实心的蓝点，外面一圈淡的光晕（好认、好点）；浮出来的时候光晕加深；上面写了还没交的红字时右上角一个红点；采纳的深蓝带 ★
  function drawDot(a, parent) {
    const k = paperScale(a);
    const [x, y] = a.dot.at, open = Boolean(S.card && S.card.id === a.id);
    const g = el('g', { class: 'ai-item ai-dot' + (a.adopted ? ' adopted' : '') + (open ? ' open' : ''), 'data-id': a.id }, parent);
    const hop = el('g', { class: 'bdg' }, g);
    el('circle', { class: 'halo', cx: f1(x), cy: f1(y), r: (DOT_R + DOT_HALO) * k }, hop);
    el('circle', { class: 'pt', cx: f1(x), cy: f1(y), r: DOT_R * k }, hop);
    if (hasUnsentMarks(a)) el('ellipse', { class: 'bdot', cx: f1(x + DOT_R * k * 0.85), cy: f1(y - DOT_R * k * 0.85), rx: 3.4, ry: 3.4 }, hop);
    if (a.adopted) el('text', { x: f1(x + (DOT_R + DOT_HALO) * k + 1), y: f1(y - DOT_R * k + 4), 'font-size': 14, class: 'adopt-star' }, g).textContent = '★';
    const t0 = S.fresh.get(a.id); // 到的时候旁边放不下、直接收成小蓝点的：和圈号一样跳两下
    if (t0 !== undefined) {
      const age = performance.now() - t0;
      if (age < HOP_MS) { g.classList.add('fresh'); hop.style.animationDelay = `-${Math.round(age)}ms`; } else S.fresh.delete(a.id);
    }
    return g;
  }

  // 小蓝点放哪：紧挨所指的笔迹（那组最后一行的右端外侧、那一行竖直的中间），那里有东西就往右、往下让（和圈号同一个找法，只是小）；
  // 没指着笔迹的放在那几行字原来的左上角
  function dotSpot(page, G, a) {
    const ids = new Set(Array.isArray(a.on) ? a.on : []), ss = inkStrokes(page).filter((s) => ids.has(s.id) && !s.erasedAt), R = (DOT_R + DOT_HALO) * paperScale(a);
    let row = ss.length ? boxOf(strokeRows(ss).pop()) : null;
    if (!row && Array.isArray(a.box) && a.box.length === 4 && a.box[2] - a.box[0] < 0.9 * G.W) row = a.box;
    if (row) return badgeSpot(row[2] + DOT_GAP * paperScale(a) + R, (row[1] + row[3]) / 2, page, G, R, a);
    return badgeSpot(a.lay.x + R, a.lay.y + R, page, G, R, a);
  }

  // 收起一条短批注：成为小蓝点（why、by 见上；why 还可以是 'user'：用户自己点「收成蓝点」）
  function foldNote(a, why, by) {
    a.dot = { at: dotSpot(S.page, S, a), t: Date.now(), why };
    if (by) a.dot.by = by;
  }

  // -- 用户自己收起、放回短批注（2026-11-18 用户改的：「对于缩回蓝点可以改为主动的按钮的方式」；《产品定义》第 2 节「红笔批过的短批注留在纸上」）。
  // 空白本子里纸上的短批注：手指点一下它的字（或黑笔点一下）浮出它的小卡片，底下「收成蓝点」；小蓝点点开浮出的小卡片底下「放回纸上」。
  // 红笔落在它的字上照旧是写字（批它）；黑笔写过它的字（不是点一下）照旧自动收成小蓝点（防遮挡）。两样都能撤销、恢复（nfold）
  function isPop(a) { return Boolean(a) && FOLLOW_TYPES.has(a.type) && Boolean(a.lay) && Array.isArray(a.lay.lines) && a.lay.lines.length > 0; }
  // 纸上 (x, y) 处的一条展开着的短批注（在它的字上，或这一块外 pad 以内）
  function paperTextHit(b, x, y, k, penPad) {
    if (penPad !== undefined) return ptBoxDist(b, x, y) <= penPad;
    const dx = Math.max(4 * k, 22 / S.view.s - (b[2] - b[0]) / 2);
    const dy = Math.max(4 * k, 22 / S.view.s - (b[3] - b[1]) / 2);
    return x >= b[0] - dx && x <= b[2] + dx && y >= b[1] - dy && y <= b[3] + dy;
  }

  function noteAtWorld(x, y, page = S.page, pad) {
    if (!page || !S.aiVisible) return null;
    const live = liveIds(page);
    for (let i = page.ai.length - 1; i >= 0; i--) {
      const a = page.ai[i];
      const note = a.keepNote ? a.from : a;
      if (!isPop(note) || isDot(note) || a.erasedAt || a.dismissed || gone(a, live)) continue;
      if (paperTextHit(noteTextBox(note), x, y, paperScale(note), pad)) return a;
    }
    return null;
  }
  // 撤销、恢复要放回去的样子：小蓝点、那几行字的位置、细线、点得到的范围
  const noteSnap = (a) => JSON.parse(JSON.stringify({ dot: a.dot || null, lay: a.lay || null, paths: a.paths || [], hit: a.hit || null }));
  function putNoteSnap(a, s) {
    if (!a || !s) return;
    if (s.dot) a.dot = JSON.parse(JSON.stringify(s.dot)); else delete a.dot;
    if (s.lay) a.lay = JSON.parse(JSON.stringify(s.lay));
    a.paths = JSON.parse(JSON.stringify(s.paths || []));
    if (s.hit) a.hit = JSON.parse(JSON.stringify(s.hit));
  }
  // 这条短批注找空白时以哪一块为准：批改符号另成的那句话（of）是符号连同它批的那块（细线连回符号）；指着的笔迹还在按它现在的样子；
  // 都没有用到的时候记下的所指那块（box）
  function noteAnchor(a) {
    const m = a.of ? S.page.ai.find((o) => o.id === a.of && !o.erasedAt) : null;
    if (m && m.sym && m.box) return { A: unionBox(m.box.slice(), m.sym), to: m.sym, mark: true, up: m.type === 'strike' || m.type === 'insert' };
    const ids = new Set(Array.isArray(a.on) ? a.on : []), ss = inkStrokes().filter((s) => ids.has(s.id) && !s.erasedAt);
    if (ss.length) { const A = boxOf(ss), r0 = boxOf(strokeRows(ss)[0]); return { A, to: A, mid: (r0[1] + r0[3]) / 2 }; }
    if (Array.isArray(a.box) && a.box.length === 4) return { A: a.box.slice(), to: a.box.slice() };
    return null;
  }
  // 「收成蓝点」：和被字压到时一样收成所指笔迹旁的小蓝点；那几行字的排版留着（放回纸上时先试原处）
  function noteToDot(a) {
    if (!isPop(a) || isDot(a) || a.erasedAt) return false;
    const pre = noteSnap(a);
    foldNote(a, 'user');
    pushUndo({ t: 'nfold', id: a.id, pre, post: noteSnap(a) });
    markDirty();
    renderAI();
    return true;
  }
  // 「放回纸上」：原来那几行字的地方空着（不压字、不压别的蓝字，隔 NOTE_CLEAR）就放回原处；不空照短批注到的时候的办法在所指那块旁边
  // 重新找（findRoom），细线跟着重画；找不到说一句，不动
  function noteToPaper(a) {
    if (!isPop(a) || !isDot(a) || a.erasedAt) return false;
    const pre = noteSnap(a);
    if (!placeBriefNote(a)) { toast('旁边空位不够放回纸上，先用套索把字移开再试', 3200); return false; }
    pushUndo({ t: 'nfold', id: a.id, pre, post: noteSnap(a) });
    markDirty();
    renderAI();
    return true;
  }
  function placeBriefNote(a) {
    const k = paperScale(a);
    const L = a.lay, tb = noteTextBox(a), obs = roomObstacles(S.page, a), c = NOTE_CLEAR * k;
    if (!obs.every((o) => tb[2] + c <= o[0] || tb[0] - c >= o[2] || tb[3] + c <= o[1] || tb[1] - c >= o[3])) {
      const an = noteAnchor(a);
      const spot = an && findRoom(an.A, L.w, L.h, { sides: an.up ? ['above', 'right', 'below', 'left'] : ['right', 'below', 'left', 'above'],
        sideCost: an.up ? UP_COST : SIDE_COST, gap: NOTE_GAP * k, reach: NOTE_REACH * k, clear: NOTE_CLEAR * k, scale: k, obs, zones: writeOnZones(),
        yPref: an.mid !== undefined ? an.mid - NOTE_LH * k * 0.7 : an.A[1], xPref: an.A[0] + 12 * k });
      if (!spot) return false;
      L.x = spot.x;
      L.y = spot.y;
      a.paths = !an.mark || boxDist([L.x, L.y, L.x + L.w, L.y + L.h], an.A) > MARK_LEAD ? leaderTo(L, an.to, rng(a.id), k) : [];
      a.hit = [L.x - 6, L.y - 4, L.x + L.w + 6, L.y + L.h + 4].map(n1);
      maybeExtend(L.y + L.h);
      keepHeight(L.y + L.h + 20);
    }
    delete a.dot;
    if (!marksOf(a).length) delete a.popMap; // 小卡片的换算按新的位置重算（上面写过红字的旧数据照旧留着它，红字不错位）
    return true;
  }

  // 这一笔黑笔压到了哪些展开着的短批注（压到它的字：每行按实际字宽量的那一块，见 noteTextBox）：收成小蓝点。返回收起的那几条的 id。
  // 擦掉的、以前横划掉的、指着的字擦光了的（纸上不画）不管；AI 的批注藏起来时照样收（看不见也是压着了，打开时不叠在字上）
  function foldUnder(st) {
    const live = liveIds(), out = [];
    for (const a of S.page.ai) {
      if (!FOLLOW_TYPES.has(a.type) || isDot(a) || !a.lay || !Array.isArray(a.lay.lines) || !a.lay.lines.length) continue;
      if (a.erasedAt || a.dismissed || gone(a, live) || !inkInBox(st, noteTextBox(a))) continue;
      foldNote(a, 'ink', st.id);
      out.push(a.id);
    }
    if (out.length) {
      renderAI();
      markDirty();
      toast(out.length > 1 ? `被字压到的 ${out.length} 条批注收成了小蓝点，点一下能看` : '被字压到的批注收成了小蓝点，点一下能看', 2200);
    }
    return out;
  }

  // 一条线（M x y Q cx cy x y，或 M x y L x y）沿线的几小块：箭头、连线占的地方按这几块算，不按整个外框（斜着的箭头外框里大多是空的）
  function pathBoxes(d) {
    const n = (String(d).match(/-?\d+(?:\.\d+)?/g) || []).map(Number), out = [];
    if (n.length < 4) return out;
    const p0 = [n[0], n[1]], p2 = [n[n.length - 2], n[n.length - 1]], c = n.length >= 6 ? [n[2], n[3]] : [(p0[0] + p2[0]) / 2, (p0[1] + p2[1]) / 2];
    const k = Math.max(2, Math.ceil(Math.hypot(p2[0] - p0[0], p2[1] - p0[1]) / 24));
    for (let i = 0; i <= k; i++) {
      const t = i / k, u = 1 - t, x = u * u * p0[0] + 2 * u * t * c[0] + t * t * p2[0], y = u * u * p0[1] + 2 * u * t * c[1] + t * t * p2[1];
      out.push([x - 6, y - 6, x + 6, y + 6]);
    }
    return out;
  }

  // 空白本子上已经占着的地方（找空白时要让开）：没擦掉的笔迹，Claude 画在纸上的东西——短批注的字（按实际字宽）、圈号、小蓝点、
  // 图、公式、示意图、批改符号和它旁边那句话、概念图上的建议和它们的 ✓ × 钮；箭头、连线按线上的几小块算。
  // 擦掉的、以前横划掉的、指着的字擦光了的（纸上不画）不算（2026-11-15 用户的页面上擦掉的蓝字仍占着位置，把新批注挤走了）
  // except：不算这一条（摊开一条长回答时，它自己原来摊在哪、圈号在哪都不挡它）
  function roomObstacles(page = S.page, except = null) {
    const out = [];
    for (const st of inkStrokes(page)) if (!st.erasedAt && st.pts.length) out.push(strokeBox(st));
    return out.concat(blueObstacles(page, except));
  }
  function blueObstacles(page, except, byRow = false) {
    const out = [], live = liveIds(page);
    for (const a of page.ai) {
      if (a === except || a.erasedAt || a.dismissed || gone(a, live)) continue;
      if (a.keepNote) out.push(noteTextBox(a.from));
      if (a.type === 'write') { // 圈号（摊开着的，圈号藏着也占着那个位置：收回时它回到那里）；摊在纸上的那一段占整块
        if (isOpen(a)) {
          if (byRow) { out.push(...openRowBoxes(a)); continue; }
          out.push(openBox(a));
        }
        if (isBadge(a)) out.push(badgeBox(a, byRow ? 0 : 2));
        continue;
      }
      if (isDot(a)) { out.push(dotBox(a, DOT_HALO)); continue; }
      if (FOLLOW_TYPES.has(a.type) && a.lay && Array.isArray(a.lay.lines)) {
        if (byRow) out.push(...spreadRowBoxes(noteSpreadLayout(a.lay), a.lay.x, a.lay.y));
        else out.push(noteTextBox(a));
        continue;
      }
      if (MARK_TYPES.has(a.type) && (a.sym || a.lay)) { // 批改符号：占的是画出来的符号和那句话，不是它批的那一块（大括号括住的几行之间是空白）
        if (a.sym) out.push(a.sym);
        if (a.lay) out.push([a.lay.x, a.lay.y, a.lay.x + a.lay.w, a.lay.y + a.lay.h]);
        continue;
      }
      if ((a.type === 'arrow' || a.type === 'link') && a.paths && a.paths[0]) {
        out.push(...pathBoxes(a.paths[0].d));
        if (a.lay) out.push([a.lay.x, a.lay.y, a.lay.x + a.lay.w, a.lay.y + a.lay.h]);
        if (a.type === 'link' && a.vbox) out.push(a.vbox);
        continue;
      }
      if (a.hit) out.push(a.hit);
    }
    if (page === S.page) for (const pair of voteLayout().values()) for (const c of pair) out.push([c.x - c.r, c.y - c.r, c.x + c.r, c.y + c.r]);
    return out;
  }

  // 用户接着往下写的地方（软的，尽量不占）：最后写的那一组的最后一行、整页最底下那一行，各自下面的一行。
  // 横向是这一段的宽：那一行连同它上面 300 以内、左右 600 以内写过的字，最靠左到最靠右（下一行多半也写这么宽）；
  // 竖直方向从那一行的中线往下约一行字（行高按那一行的字高估，44–100）：和那一行齐平、放在它右边的东西碰不到它，紧贴在它下面的才碰到
  function writeOnZones(page = S.page) {
    const live = inkStrokes(page).filter((s) => !s.erasedAt && s.pts.length);
    if (!live.length) return [];
    const zone = (row) => {
      let left = row[0], right = row[2];
      for (const s of live) {
        const b = strokeBox(s);
        if (b[3] > row[1] - 300 && b[1] < row[3] + 2 && b[0] < row[2] + 600 && b[2] > row[0] - 600) { left = Math.min(left, b[0]); right = Math.max(right, b[2]); }
      }
      const lh = clamp(1.6 * (row[3] - row[1]), 44, 100), top = Math.max(row[3] + 4, (row[1] + row[3]) / 2 + 22);
      return [left - 30, top, right + 20, top + lh];
    };
    const out = [], gs = computeGroups(inkStrokes(page)).filter((g) => g.n > g.erased);
    if (gs.length) {
      const last = gs.reduce((p, q) => (q.t1 > p.t1 ? q : p));
      out.push(zone(boxOf(strokeRows(last.strokes.filter((s) => !s.erasedAt)).pop())));
    }
    const low = Math.max(...live.map((s) => strokeBox(s)[3]));
    // 最低的那一笔自己总算（一笔很高时它的中线比最底下高出 50 以上，原来一笔都选不出来，reduce 报错、整条回答落不下：2026-11-17 测出来的）
    out.push(zone(live.map(strokeBox).filter((b) => (b[1] + b[3]) / 2 > low - 50 || b[3] >= low).reduce(unionBox)));
    return out;
  }

  // 在所指的那块 A 旁边找一块 w × h 的空白（页面坐标）。o：sides 按先后试的方向（right、below、left、above），gap 离 A 多远，
  // reach 每个方向最多再找出去多远，clear 和别的东西至少隔多远，obs 要让开的（roomObstacles），zones 尽量不占的（writeOnZones），
  // yPref 放在左右两边时首选的上沿、xPref 放在上下两边时首选的左沿。
  // 每个落点的代价 = 离 A 的距离 + 那个方向的加价（SIDE_COST）+ 压到 zones 的加价（ZONE_COST）+ 离首选位置的一点点，
  // 取代价最小、不压任何东西、在纸上的那个（纸往下长不算出纸）；都不行返回 null
  // sideCost：各方向的加价换一套（批改符号里写在上方的删除线、插入符：先上、再右、下、左；见 buildMarkNote），不给用 SIDE_COST
  function findRoom(A, w, h, o, G = S) {
    const k = o.scale || 1, gap = o.gap, reach = o.reach, clear = o.clear ?? NOTE_CLEAR, step = 8 * k, zones = o.zones || [];
    const sideCost = o.sideCost || SIDE_COST;
    const minX = G.X0 + 6, maxX = G.TW - 6 - w, minY = G.Y0 + 6;
    if (maxX < minX) return null;
    const R = [A[0] - gap - reach - w - clear, A[1] - gap - reach - h - clear, A[2] + gap + reach + w + clear, A[3] + gap + reach + h + clear];
    const obs = o.obs.filter((b) => b[0] < R[2] && b[2] > R[0] && b[1] < R[3] && b[3] > R[1]);
    const free = (x, y) => obs.every((b) => x + w + clear <= b[0] || x - clear >= b[2] || y + h + clear <= b[1] || y - clear >= b[3]);
    const inZone = (x, y) => zones.some((z) => x < z[2] && x + w > z[0] && y < z[3] && y + h > z[1]);
    let best = null;
    const tryAt = (x, y, side, extra) => {
      if (x < minX || x > maxX || y < minY || (o.maxY !== undefined && y + h > o.maxY)) return; // maxY：不让纸为它加长（摊开的长回答）
      const score = boxDist([x, y, x + w, y + h], A) + sideCost[side] * k + extra + (inZone(x, y) ? ZONE_COST * k : 0);
      if (best && score >= best.score) return;
      if (free(x, y)) best = { x: n1(x), y: n1(y), side, score };
    };
    const yPref = o.yPref === undefined ? A[1] : o.yPref, xPref = o.xPref === undefined ? A[0] : o.xPref;
    for (const side of o.sides) {
      if (side === 'right' || side === 'left') { // 竖直方向和 A 至少叠 12：是「旁边」
        const lo = Math.min(A[1] - h + 12, yPref), hi = Math.max(A[3] - 12, yPref);
        for (let dx = 0; dx <= reach; dx += step) {
          const x = side === 'right' ? A[2] + gap + dx : A[0] - gap - w - dx;
          tryAt(x, yPref, side, 0);
          for (let y = lo; y <= hi; y += step) tryAt(x, y, side, Math.abs(y - yPref) * 0.15);
        }
      } else { // 横向和 A 至少叠 30：是「下面」「上面」
        let lo = A[0] - w + 30, hi = A[2] - 30;
        if (lo > hi) [lo, hi] = [hi, lo];
        lo = Math.min(lo, xPref);
        hi = Math.max(hi, xPref);
        for (let dy = 0; dy <= reach; dy += step) {
          const y = side === 'below' ? A[3] + gap + dy : A[1] - gap - h - dy;
          tryAt(xPref, y, side, 0);
          for (let x = lo; x <= hi; x += step) tryAt(x, y, side, Math.abs(x - xPref) * 0.08);
        }
      }
    }
    return best;
  }

  // 这一页最后写的那一组笔迹的最后一行（按第一笔排在最后的那组；没有笔迹时 null）
  function lastRowBox(page = S.page) {
    const live = computeGroups(inkStrokes(page)).filter((g) => g.n > g.erased);
    return live.length ? boxOf(strokeRows(live[live.length - 1].strokes.filter((s) => !s.erasedAt)).pop()) : null;
  }

  // 短批注连到所指笔迹的细线：两块之间最近的两点（批注在左右两边时从第一行字的中间连出去，在上下两边时从左边一点连出去）
  function leaderTo(lay, A, rnd, k = 1) {
    const N = [lay.x - 4, lay.y, lay.x + lay.w, lay.y + lay.h];
    const pick = (a0, a1, b0, b1, want) => {
      if (a0 > b1) return [a0, b1];
      if (a1 < b0) return [a1, b0];
      const v = clamp(want, Math.max(a0, b0), Math.min(a1, b1));
      return [v, v];
    };
    const [nx, ax] = pick(N[0], N[2], A[0], A[2], N[0] + 24), [ny, ay] = pick(N[1], N[3], A[1], A[3], lay.y + NOTE_LH * 0.55 * k);
    if (Math.hypot(nx - ax, ny - ay) < 6) return [];
    return [{ d: sketchLine(ax, ay, nx, ny, rnd, 6), cls: 'leader', w: 1.3 }];
  }

  // 空白本子的短批注（note、question；修改建议写在我自己的字上，和原来一样画成批注）：不留批注栏，在所指的笔迹旁找空白放下，
  // 用细线连过去。宽最多 NOTE_MAXW，按字折行后收窄到最宽那一行。没指着哪组笔迹的（没给 anchor、给了 end）放在最后写的那一行旁边、不连线。
  // 周围都满了：直接以小蓝点落下；那几行字的排版照样记下（浮出来的小卡片、往来稿照它排），放在小蓝点的右下方
  function buildFreeNote(it, T, base, rnd) {
    const k = paperScale(base), fs = NOTE_FS * k, lh = NOTE_LH * k;
    if (base.type === 'suggest') base.type = 'note';
    let ref = String(it.anchor || '').trim().toLowerCase();
    if (/^\d+$/.test(ref)) ref = 'g' + ref;
    const known = Array.isArray(it.box) || T.groups.has(ref);
    let A = known ? resolveRef(it, 'anchor', T) : null, rowMid = null;
    if (base.on) { // 指着的笔迹还在：按它现在的样子（交上去之后可能又擦改过）
      const ids = new Set(base.on), ss = inkStrokes().filter((s) => ids.has(s.id) && !s.erasedAt);
      if (ss.length) { A = boxOf(ss); const r0 = boxOf(strokeRows(ss)[0]); rowMid = (r0[1] + r0[3]) / 2; }
    }
    if (!A) A = lastRowBox() || [48, 48, 48, 48 + lh];
    if (rowMid === null) rowMid = A[3] - A[1] < 70 ? (A[1] + A[3]) / 2 : A[1] + 20;
    const lines = wrapText(it.text, NOTE_MAXW * k, fs);
    measure.font = `${fs}px ${FONT}`;
    const w = Math.ceil(Math.max(fs, ...lines.map((l) => measure.measureText(l).width))) + 4, h = lines.length * lh + 8;
    const spot = findRoom(A, w, h, { sides: ['right', 'below', 'left', 'above'], gap: NOTE_GAP * k, reach: NOTE_REACH * k, clear: NOTE_CLEAR * k, scale: k, obs: roomObstacles(), zones: writeOnZones(),
      yPref: rowMid - lh * 0.7, xPref: A[0] + 12 * k });
    const box = A.map(n1);
    if (spot) {
      const lay = { x: spot.x, y: spot.y, w, h, lines, fs, lh };
      maybeExtend(lay.y + h);
      keepHeight(lay.y + h + 20);
      return Object.assign(base, { text: it.text, box, lay, paths: known ? leaderTo(lay, A, rnd, k) : [], hit: [lay.x - 6, lay.y - 4, lay.x + w + 6, lay.y + h + 4].map(n1) });
    }
    const item = Object.assign(base, { text: it.text, box, paths: [], lay: { x: n1(A[2] + NOTE_GAP * k), y: n1(A[1]), w, h, lines, fs, lh } });
    foldNote(item, 'room');
    item.lay.x = n1(clamp(item.dot.at[0] + DOT_R * k + 10, S.X0 + 6, Math.max(S.X0 + 6, S.TW - 6 - w)));
    item.lay.y = n1(Math.max(S.Y0 + 6, item.dot.at[1] + DOT_R * k + 4));
    item.hit = [item.lay.x - 6, item.lay.y - 4, item.lay.x + w + 6, item.lay.y + h + 4].map(n1);
    return item;
  }

  // ------------------------------------------------------------ 长回答摊在纸上（2026-11-17 用户定方向，细节是用户不在时暂定的）
  // 《产品定义》第 2 节「蓝字摊在纸上、回答长短怎么控制」：长回答还是同一条 write，有两种样子——收着（圈号加卡片，原来的样子）和
  // 摊开（这段话用蓝色手写体直接排在纸上所答内容的旁边，细线连过去）。谁定：草稿纸按空间定——到的时候这段话不太长（OPEN_LINES）、
  // 旁边找得到不压字、不压别的蓝字的空（findRoom，和短批注同一个找法，纸不为它加长加宽），就摊开；否则收着。AI 可以说想放哪
  // （place：right / below / left / above，或消息图里的一个像素框），先试那里，放不下再照常找；AI 说「这条收着」（fold）就不摊。
  // 只在空白本子里摊（书页、推送页上照旧是圈号：书页的字密，页边一栏另有规矩）。
  // 摊开的被用户后来写的黑笔压到（和短批注收成小蓝点同一个判法），收回圈号，不自动再摊开；用户随时能在卡片上点「摊在纸上」「收起」。
  // 数据：write 上多一个 spread = { x, y, w, h（这一段在纸上的位置和大小）, rows: [{ y（相对 y）, h, w, t（一行字）| tex（公式）}],
  //   lead?（连到所答笔迹的细线，SVG 路径）, side（right / below / left / above / box）, by（auto 到的时候 / ai 照 AI 说的 / user 用户点的）,
  //   src?（重写段的 id），note?（照原来的短批注摊开，fs 是原字号，dx、dy 是离原处的位移） }；没有 spread 就是收着（圈号）。
  //   圈号的位置 at 照旧记着（摊开时不画；收回时它在那里）。卡片、红字、上一条下一条、采纳的 ★ 照旧都在这一条上
  function isOpen(a) {
    const p = a && a.type === 'write' ? a.spread : null;
    return Boolean(p) && typeof p === 'object' && ['x', 'y', 'w', 'h'].every((k) => typeof p[k] === 'number') && Array.isArray(p.rows) && p.rows.length > 0;
  }
  // 老版存下的摊开排版没有给末尾圈号留宽。画和点都从末行算，原来的排版保留。
  function replyBadgeAt(a, p = a.spread, x = p.x, y = p.y) {
    if (!moreOf(a).some((m) => !m.redo)) return null;
    const last = p.rows[p.rows.length - 1];
    return [x + last.w + (6 + BADGE_R) * paperScale(a), y + last.y + last.h / 2];
  }
  function openBox(a, pad = 0) {
    const p = a.spread, at = replyBadgeAt(a);
    const right = at ? Math.max(p.x + p.w, at[0] + BADGE_R * paperScale(a) + 1) : p.x + p.w;
    return [p.x - pad, p.y - pad, right + pad, p.y + p.h + pad];
  }
  function spreadRowBoxes(p, x, y, tail, k) {
    const fs = p.fs || NOTE_FS;
    const boxes = p.rows.map((r) => {
      if (r.tex !== undefined) return [x, y + r.y, x + r.w, y + r.y + r.h];
      const w = p.fs ? r.w : Math.max(r.w, fs); // 普通长回答的短行仍至少留一个字的点按范围。
      return [x, y + r.y + 2, x + w, y + r.y + fs * 1.2];
    });
    if (tail) boxes.push([tail[0] - BADGE_R * k - 1, tail[1] - BADGE_R * k - 1, tail[0] + BADGE_R * k + 1, tail[1] + BADGE_R * k + 1]);
    return boxes;
  }
  // 摊开的那一段每一行占的地方（页面坐标）：字按实际的宽（和短批注的 noteTextBox 一样从字顶到字底），公式按排出来的大小
  function openRowBoxes(a) {
    const p = a.spread;
    return spreadRowBoxes(p, p.x, p.y, replyBadgeAt(a), paperScale(a));
  }
  function noteSpreadLayout(lay) {
    measure.font = `${lay.fs}px ${FONT}`;
    const rows = lay.lines.map((t, k) => ({ t, y: k * lay.lh, h: lay.lh, w: n1(measure.measureText(t).width) }));
    return { rows, fs: lay.fs, w: Math.ceil(Math.max(lay.fs, ...rows.map((r) => r.w))) + 4, h: rows.length * lay.lh + 8, lines: rows.length };
  }
  function originalNoteSpot(a, L) {
    const { x, y } = a.from.lay;
    const boxes = spreadRowBoxes(L, x, y, replyBadgeAt(a, L, x, y), paperScale(a));
    const blue = blueObstacles(S.page, a, true);
    const black = inkStrokes().filter((s) => !s.erasedAt && s.c !== 'r' && s.pts.length);
    for (const b of boxes) {
      if (b[0] < S.X0 || b[1] < S.Y0 || b[2] > S.TW || b[3] > S.pageH) return null;
      if (blue.some((o) => overlapArea(b, o) > 0) || black.some((s) => inkInBox(s, b))) return null;
    }
    return { x, y, side: 'original' };
  }
  // 普通摊开按 OPEN_W 折行，全文按纸宽。空行留半行，单独一行的公式按实测宽高留地方。
  function openLayout(text, fullWidth, k = 1) {
    const fs = NOTE_FS * k, lh = NOTE_LH * k, rows = [];
    let y = 0, w = 0;
    for (const para of String(text || '').split(/\r?\n/)) {
      const m = /^\s*\$\$(.+)\$\$\s*$/.exec(para);
      if (m) {
        const tex = m[1].trim();
        let fs = OPEN_TEX_FS * k, sz = measureTex(tex, fs);
        if (fullWidth && sz.w > fullWidth) {
          fs *= (fullWidth - 6) / sz.w;
          sz = measureTex(tex, fs);
        }
        const h = Math.max(sz.h, lh);
        rows.push({ y: n1(y), h: n1(h), w: n1(sz.w), tex, ...(fs !== OPEN_TEX_FS ? { fs } : {}) });
        y += h + 4;
        w = Math.max(w, sz.w);
        continue;
      }
      if (!para.trim()) { if (rows.length) y += lh * 0.5; continue; }
      const lines = wrapLine(para, fullWidth || OPEN_W * k, fs);
      for (const ln of lines) {
        measure.font = `${fs}px ${FONT}`;
        const tw = measure.measureText(ln).width;
        rows.push({ y: n1(y), h: lh, w: n1(tw), t: ln });
        y += lh;
        w = Math.max(w, tw);
      }
    }
    if (!rows.length) return null;
    const last = rows[rows.length - 1];
    return { rows, w: Math.ceil(w) + 4, h: n1(last.y + last.h + 8), lines: (last.y + last.h) / lh };
  }
  // 这条回答答的是哪一块（摊开的那一段放在它旁边、细线连到它）：所指的笔迹（还在的）；指着的笔迹分在几处时（2026-12-16 以前存下的、
  // 没指明答哪句的长回答，把那一轮的红笔问题都记在了 on 里）只取离圈号最近的那一笔所在的那一组。known 为 false：没有笔迹可指，就用圈号那一点（不连线）
  function spreadAnchor(a) {
    const ids = new Set(Array.isArray(a.on) ? a.on : []), at = isBadge(a) ? a.at : null;
    let ss = inkStrokes().filter((s) => ids.has(s.id) && !s.erasedAt && s.pts.length);
    if (ss.length > 1 && at) {
      const d = (s) => ptBoxDist(strokeBox(s), at[0], at[1]), near = ss.reduce((p, q) => (d(q) < d(p) ? q : p));
      const g = computeGroups(inkStrokes()).find((x) => x.strokes.includes(near));
      if (g) { const set = new Set(g.strokes.map((s) => s.id)), sub = ss.filter((s) => set.has(s.id)); if (sub.length) ss = sub; }
    }
    if (ss.length) { const r0 = boxOf(strokeRows(ss)[0]); return { A: boxOf(ss), mid: (r0[1] + r0[3]) / 2, known: true }; }
    if (a.initialTier === 'brief' && a.from) {
      const anchor = noteAnchor(a.from);
      if (anchor) return { A: anchor.A, mid: (anchor.A[1] + anchor.A[3]) / 2, known: Boolean(a.from.paths?.length || a.from.of) };
    }
    if (at) return { A: badgeBox(a), mid: at[1], known: false };
    return null;
  }
  // AI 给的框（页面坐标 b）里找一块放得下这段字（L）、不压东西（obs）的地方，从左上角起一行行找。先和纸面（四周留 6）求交：
  // 交出来的那块放不下整段字（框比字小、框在纸外）就不找，返回 null（照常另找）；框再大也最多试约 61 × 61 个位置
  // （2026-11-18 外部审查：原来从框的起点每 8 个单位同步枚举、进了循环才判断出不出纸，离谱的大框、纸外很远的框会让页面卡死；
  // 框比字小时又硬试一次左上角，伸出框外的也当放进去了）
  function openBoxSpot(b, L, obs, clear) {
    const q = [Math.max(b[0], S.X0 + 6), Math.max(b[1], S.Y0 + 6), Math.min(b[2], S.TW - 6), Math.min(b[3], S.pageH - 6)];
    const rx = q[2] - q[0] - L.w, ry = q[3] - q[1] - L.h;
    if (!(rx >= 0 && ry >= 0)) return null;
    const sx = Math.max(8, rx / 60), sy = Math.max(8, ry / 60);
    const free = (x, y) => obs.every((o) => x + L.w + clear <= o[0] || x - clear >= o[2] || y + L.h + clear <= o[1] || y - clear >= o[3]);
    for (let j = 0; j <= 61; j++) {
      const y = Math.min(q[1] + j * sy, q[1] + ry);
      for (let i = 0; i <= 61; i++) {
        const x = Math.min(q[0] + i * sx, q[0] + rx);
        if (free(x, y)) return { x: n1(x), y: n1(y), side: 'box' };
        if (x >= q[0] + rx) break;
      }
      if (y >= q[1] + ry) break;
    }
    return null;
  }
  // 摊在哪：AI 说了位置的先试那里（一个方向：只在那一边找；一个像素框：框里从左上角起找一块放得下、不压东西的，见 openBoxSpot），
  // 放不下再照常按 OPEN_SIDES 的先后找。都不压字、不压别的蓝字，不出纸，纸不为它加长加宽（maxY）。找不到返回 null
  function spreadSpot(a, L, an, o) {
    const k = paperScale(a);
    const obs = roomObstacles(S.page, a), base = { gap: NOTE_GAP * k, reach: o.reach * k, scale: k, clear: NOTE_CLEAR * k, obs, zones: writeOnZones(),
      yPref: an.mid - NOTE_LH * k * 0.7, xPref: an.A[0] + 12 * k, maxY: S.pageH - 6 };
    const p = o.place, c = o.T && o.T.crop;
    if (Array.isArray(p) && p.length === 4 && p.every(Number.isFinite) && c && [c.x0, c.y0, c.scale].every(Number.isFinite) && c.scale > 0) { // 消息图里的一个像素框：换成页面坐标
      let b = [c.x0 + Math.min(p[0], p[2]) / c.scale, c.y0 + Math.min(p[1], p[3]) / c.scale, c.x0 + Math.max(p[0], p[2]) / c.scale, c.y0 + Math.max(p[1], p[3]) / c.scale];
      if (o.T.conv) b = Turn.box(o.T.conv, b);
      const hit = openBoxSpot(b, L, obs, NOTE_CLEAR * k);
      if (hit) return hit;
    } else if (OPEN_SIDES.includes(p)) {
      const s = findRoom(an.A, L.w, L.h, Object.assign({}, base, { sides: [p] }));
      if (s) return s;
    }
    return findRoom(an.A, L.w, L.h, Object.assign({}, base, { sides: OPEN_SIDES }));
  }
  function fixedSpreadSpot(a, layout, original) {
    const { x, y } = original, right = x + layout.w, bottom = y + layout.h;
    if (x < S.X0 || y < S.Y0 || right > S.TW || bottom > S.pageH) return null;
    const clear = NOTE_CLEAR * paperScale(a);
    const free = roomObstacles(S.page, a).every((b) => right + clear <= b[0] || x - clear >= b[2]
      || bottom + clear <= b[1] || y - clear >= b[3]);
    return free ? original : null;
  }
  // 试着把这条回答（a）的 text 摊在纸上。o：{ lines 最多几行高, reach 每个方向最多找出多远, place AI 说的位置, T 这一轮的投递（换算像素框）,
  // by 谁让摊的, src 摊的是卡片里哪一段 }。摊开了：记进 a.spread，返回 { ok: true, side }；没摊开：a 不动，返回 { ok: false, why: 'long' | 'room' }
  function spreadTry(a, text, o) {
    const note = o.by === 'user' && !o.src && fromNote(a);
    const L = note ? noteSpreadLayout(a.from.lay) : openLayout(text, null, paperScale(a));
    if (!L || !L.rows.length || L.lines > o.lines + 1e-6 || (!note && L.w > OPEN_W_MAX * paperScale(a))) return { ok: false, why: 'long' };
    const tail = replyBadgeAt(a, L, 0, 0);
    if (tail) L.w = Math.max(L.w, tail[0] + BADGE_R * paperScale(a) + 1);
    const an = spreadAnchor(a);
    // 切档只能在原处换字，不能为了放下较长的一档把它挪到别处。
    const spot = o.at ? fixedSpreadSpot(a, L, o.at)
      : (note && originalNoteSpot(a, L)) || (an && spreadSpot(a, L, an, o));
    if (!spot) return { ok: false, why: 'room' };
    const sp = { x: spot.x, y: spot.y, w: L.w, h: L.h, rows: L.rows, side: spot.side, by: o.by || 'auto' };
    if (paperScale(a) !== 1) sp.fs = NOTE_FS * paperScale(a);
    if (o.src) sp.src = o.src;
    if (note) Object.assign(sp, { note: true, dx: sp.x - a.from.lay.x, dy: sp.y - a.from.lay.y, fs: a.from.lay.fs });
    if (an && an.known) { const ld = leaderTo(sp, an.A, rng(a.id), paperScale(a)); if (ld.length) sp.lead = ld[0].d; }
    a.spread = sp;
    return { ok: true, side: spot.side };
  }
  // 摊开用卡片当前档，原文保留旧的空 src，让旧撤销记录仍能对上。
  function openText(a) {
    const view = answerTiers(a);
    return { text: view.text, src: view.current === initialTier(a) ? null : view.current };
  }
  // 纸上 (x, y) 处摊开的那一段（在它的字上，或这一块里离字很近）；page 默认当前页
  function openAtWorld(x, y, page = S.page, pad) {
    if (!page || !S.aiVisible) return null;
    for (let i = page.ai.length - 1; i >= 0; i--) {
      const a = page.ai[i];
      if (a.full || !isOpen(a) || a.erasedAt || a.dismissed) continue;
      if (openRowBoxes(a).some((b) => paperTextHit(b, x, y, paperScale(a), pad))) return a;
    }
    return null;
  }
  // 手指点一下屏幕上的 (cx, cy)：点在摊开的一段上就打开它的卡片（连续阅读时相邻页上的也算，那一页先换成当前页）
  function tapOpenAt(cx, cy) {
    const [x, y] = toWorld(cx, cy);
    let a = openAtWorld(x, y);
    if (!a && S.flow && !S.replay && !S.compare) {
      for (const n of flowStrip()) {
        const b = openAtWorld(x, y - n.D, n.ent.page);
        if (b && activate(n.i, n.ent, n.D)) { a = b; break; }
      }
    }
    if (!a) return false;
    tapBadge(a);
    return true;
  }
  // 块 a 的顶也是 fillNote 里 y0 的位置。保存红字时已经扣掉块顶，反算只要扣左边距。
  // 两种画法都把卡片上的笔触整体缩回 1/u，笔宽、收尖和点的位置一起还原。
  function openNoteInk(a) {
    if (!a.spread.note || !fromNote(a)) return null;
    const m = a.fromMap, k = 1 / m.u;
    return { x: m.x0 + a.spread.dx - CARD_PX * k, y: m.y0 + a.spread.dy, k,
      marks: marksOf(a).filter((mark) => markTier(a, mark) === initialTier(a) && mark.blk === 'a' && !mark.erasedAt) };
  }
  const FULL_TOP = 100, FULL_QUESTION_H = 44, FULL_QUESTION_GAP = 12, FULL_Q_FS = 16, FULL_Q_LH = 22;
  const FULL_Q_FONT = '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';
  const fullQuestion = (it) => String(it.origin?.q || '').trim();
  // 全文页顶上那句原来的问题：灰色小号印刷体（不是 AI 写的字，和蓝色手写体分得开），最多两行，多的省略。
  // 用 SVG 文字画，不用 foreignObject：WebKit 在带 transform 的 SVG 里排 HTML 会错位（公式那一层也是为这个另放的）
  function fullQuestionLines(it, w) {
    const tr = (s) => (window.InkLang ? window.InkLang.t(s) : s);
    const lines = wrapLine(tr('问：') + fullQuestion(it), w, FULL_Q_FS, FULL_Q_FONT);
    if (lines.length <= 2) return lines;
    let last = lines[1];
    measure.font = `${FULL_Q_FS}px ${FULL_Q_FONT}`;
    while (last && measure.measureText(last + '…').width > w) last = last.slice(0, -1);
    return [lines[0], last + '…'];
  }
  function drawFullQuestion(it, g) {
    if (!fullQuestion(it)) return;
    const sp = it.spread, w = S.W - sp.x - 24;
    if (w <= 0) return;
    const lines = fullQuestionLines(it, w), h = lines.length * FULL_Q_LH;
    // 新页：正文落下时已经给它让出了 questionH。旧页（第一步落下的，正文已经排好存着）：不挪正文，顶上的空白放得下才画
    let y = sp.questionH ? sp.y - sp.questionH : Math.min(FULL_TOP, sp.y - FULL_QUESTION_GAP - h);
    if (!sp.questionH && y >= 24) {
      // 旧页的页边可能已写了字。从正文往上找，每碰到一块已有的字就让到它上面。
      measure.font = `${FULL_Q_FS}px ${FULL_Q_FONT}`;
      const right = sp.x + Math.max(...lines.map((ln) => measure.measureText(ln).width));
      for (const b of roomObstacles(S.page, it).sort((a, b) => b[3] - a[3])) {
        if (right > b[0] && sp.x < b[2] && y < b[3] && y + h > b[1]) y = b[1] - h - 2;
      }
    }
    if (y < 24) return;
    const box = el('g', { class: 'full-question' }, g);
    lines.forEach((ln, i) => { el('text', { x: f1(sp.x), y: f1(y + FULL_Q_FS + i * FULL_Q_LH), 'font-size': FULL_Q_FS }, box).textContent = ln; });
  }
  // 画摊开的一段：蓝色手写体（和短批注同一种字、同一个颜色，字的歪斜按这条的 id 定），公式排在公式那一层，细线连到所答的笔迹；
  // 采纳的深蓝带 ★；卡片上有还没交的红字：右上角一个红点（和圈号上的一样）。animate：刚到的，先画线，再一个字一个字写出来
  function drawOpen(it, animate, parent = aiRoot) {
    const sp = it.spread, fs = sp.fs || NOTE_FS;
    const g = el('g', { class: 'ai-item ai-write ai-open' + (it.dismissed ? ' dismissed' : '') + (it.adopted ? ' adopted' : ''), 'data-id': it.id }, parent);
    if (it.full) drawFullQuestion(it, g);
    const lead = sp.lead ? el('path', { d: sp.lead, class: 'leader', 'stroke-width': 1.3 }, g) : null;
    const texts = [];
    sp.rows.forEach((r, k) => {
      if (r.tex !== undefined) { texAt(sp.x, sp.y + r.y, r.h, r.tex, r.fs || OPEN_TEX_FS, it.dismissed, it.id); return; }
      const t = el('text', { x: f1(sp.x), y: f1(sp.y + r.y + fs), 'font-size': fs, rotate: jitter(r.t, (sp.note ? it.from.id : it.id) + k) }, g);
      t.textContent = animate ? '' : r.t;
      texts.push([t, r.t]);
    });
    const ink = openNoteInk(it);
    if (ink && ink.marks.length) {
      const layer = el('g', { class: 'open-note-ink', transform: `translate(${ink.x} ${ink.y}) scale(${ink.k})` }, g);
      for (const m of ink.marks) drawMarkPath(layer, m, 0);
    }
    const tail = replyBadgeAt(it);
    if (tail) drawBadge(it, g, 'reply-badge', tail);
    const right = openBox(it)[2];
    if (it.adopted) el('text', { x: f1(right + 4), y: f1(sp.y + 16), 'font-size': 18, class: 'adopt-star' }, g).textContent = '★';
    if (hasUnsentMarks(it)) el('ellipse', { class: 'bdot', cx: f1(right + (it.adopted ? 29 : 6)), cy: f1(sp.y + 4), rx: 4.6, ry: 4.6 }, g);
    if (!animate) return Promise.resolve();
    return (async () => {
      if (lead) await animPath(lead, 260);
      for (const tl of texts) await typeText(tl[0], tl[1], 24);
    })();
  }
  // 发给 AI 的图（和连续阅读时相邻页的底图）里画摊开的一段：字照纸上的位置写；公式画不出排好的样子，写它的 LaTeX 源码（小一号，
  // 和公式块在图里的画法一样），细线照画
  function paintOpen(ctx, it) {
    const sp = it.spread, fs = sp.fs || NOTE_FS;
    if (sp.lead) { // 和短批注的细线在图里一样画成实线
      ctx.lineWidth = 1.3;
      try { ctx.stroke(new Path2D(sp.lead)); } catch (e) { /* 旧浏览器 */ }
    }
    for (const r of sp.rows) {
      if (r.tex !== undefined) {
        if (it.blueScale !== undefined) paintFormulaSource(ctx, r.tex, { x: sp.x, y: sp.y + r.y, w: r.w, h: r.h });
        else {
          ctx.font = `18px ${FONT}`;
          ctx.fillText(r.tex, sp.x, sp.y + r.y + r.h / 2 + 6);
        }
      } else {
        ctx.font = `${fs}px ${FONT}`;
        ctx.fillText(r.t, sp.x, sp.y + r.y + fs);
      }
    }
    const ink = openNoteInk(it);
    if (ink && ink.marks.length) {
      ctx.save();
      ctx.translate(ink.x, ink.y);
      ctx.scale(ink.k, ink.k);
      for (const m of ink.marks) Brush.draw(ctx, m.pts, m.w || PEN_W, RED, true);
      ctx.restore();
    }
    const tail = replyBadgeAt(it);
    if (tail) paintBadge(ctx, it, tail);
  }

  // 黑笔压到了摊开的一段（压到它的字：每一行按实际的宽量，和短批注收成小蓝点同一个判法）：收回圈号。返回 { id: 原来摊在哪 }
  // （撤销这一笔时照原样摊回去）。红笔写在上面不收：那是用户在它上面批注，照常交给 AI（它在图里看得到红字压着哪句）
  function foldOpenUnder(st) {
    const out = {};
    for (const a of S.page.ai) {
      if (a.full || !isOpen(a) || a.erasedAt || a.dismissed) continue;
      if (!openRowBoxes(a).some((b) => inkInBox(st, b))) continue;
      // 批过的纸面可能显示另一档；撤销黑笔时还原这份纸面。
      out[a.id] = { spread: a.spread, tier: answerTiers(a).current };
      delete a.spread;
    }
    const n = Object.keys(out).length;
    if (n) {
      if (S.card && out[S.card.id]) closeCard();
      renderAI();
      markDirty();
      toast(n > 1 ? `被字压到的 ${n} 条回答收成了圈号，点圈号能看` : '被字压到的回答收成了圈号，点圈号能看', 2200);
    }
    return n ? out : null;
  }

  // 卡片上的「摊在纸上」「收起」（用户自己换，撤销能退回）。摊不开时说一句为什么，不动
  // 纸上的短批注收成的旧卡片（fromNote，2026-11-18 起也能摊）：摊的是 openText 那一段——没有重写过就是原来那条批注的原话；
  // 原话照原换行摊，主回答上的红字跟着显示。有回应的在末行画圈号，点开看。
  function userSpread(a) {
    if (!a || a.full || a.moved || isOpen(a) || !blankNb()) return false;
    const { text, src } = openText(a);
    const r = spreadTry(a, text, { lines: OPEN_USER_LINES, reach: OPEN_USER_REACH, by: 'user', src });
    if (!r.ok) {
      toast(r.why === 'long' ? `这条太长（超过 ${OPEN_USER_LINES} 行），摊开会占太多纸，留在卡片里看` : '旁边空位不够摊开，先用套索把字移开再试', 3200);
      return false;
    }
    pushUndo({ t: 'spread', id: a.id, from: null, to: JSON.parse(JSON.stringify(a.spread)), shut0: Boolean(a.shut), shut1: false });
    delete a.shut;
    a.seen = true;
    markDirty();
    renderAI();
    return true;
  }
  // 用户点「收起」：记下 shut（2026-11-18 外部审查）——之后到的重写的一段不再自动摊开（appendToCard），用户点「摊在纸上」才去掉
  function userFold(a) {
    if (!a || a.full || !isOpen(a)) return false;
    pushUndo({ t: 'spread', id: a.id, from: JSON.parse(JSON.stringify(a.spread)), to: null, shut0: Boolean(a.shut), shut1: true, cardTier: answerTiers(a).current });
    delete a.spread;
    a.shut = true;
    markDirty();
    renderAI();
    return true;
  }
  // 撤销、恢复时要放回去的那份摊开的样子（sp）摊的还是这条现在该摊的那一段（openText：最新重写的一段，没有就是原来的回答）：
  // 不是的不放回去，免得纸上是旧的几行、卡片里已经是新的一段（2026-11-18 外部审查）
  function sameOpenSrc(a, sp) { return !a.moved && !a.full && Boolean(sp) && String(sp.src || '') === String(openText(a).src || ''); }

  // 切档的撤销记录只存当前档和纸面排版，等待时收到的其他档不会因撤销而丢失。
  function tierSnapshot(a) {
    const snap = { tier: answerTiers(a).current, spread: a.spread ? JSON.parse(JSON.stringify(a.spread)) : null };
    if (isPop(a) || a.initialTier === 'brief') snap.paper = copyNoteFields(a, noteTierFields);
    return snap;
  }
  // 只搬纸面字段。请求、各档正文、卡片上的红笔始终属于同一个 id，撤销排版也不会退掉后来收到的正文。
  const noteFields = ['type', 'lay', 'hit', 'dot', 'paths', 'popMap'];
  const noteTierFields = [...noteFields, 'at', 'from', 'fromMap', 'keepNote', 'shut'];
  function copyNoteFields(a, keys) {
    return JSON.parse(JSON.stringify(Object.fromEntries(keys.map((key) => [key, a[key]]))));
  }
  function restoreTier(a, snapshot) {
    if (!a) return;
    a.tier = snapshot.tier;
    a.tierRev = (a.tierRev || 0) + 1;
    if (snapshot.paper) {
      for (const key of noteTierFields) delete a[key];
      Object.assign(a, JSON.parse(JSON.stringify(snapshot.paper)));
    }
    if (!a.moved && snapshot.spread) a.spread = JSON.parse(JSON.stringify(snapshot.spread)); else delete a.spread;
    if (cardItem() === a) refreshCard();
  }
  function redOnRows(rows, after) {
    return inkStrokes().some((st) => {
      if (st.c !== 'r' || st.erasedAt || !st.pts.length || (after && st.t0 <= after)) return false;
      const first = st.pts[0], last = st.pts[st.pts.length - 1];
      const loop = st.pts.length >= 3 && Math.hypot(first[0] - last[0], first[1] - last[1]) < NOTE_FS;
      return rows.some((b) => inkInBox(st, b) || (loop && Lasso.inPolygon((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, st.pts)));
    });
  }
  function replaceBriefNote(a, want, it, T) {
    const [x, y, right, bottom] = noteTextBox(a);
    const reviewed = !isDot(a) && redOnRows([[x - NOTE_PAD, y - NOTE_PAD, right + NOTE_PAD, bottom + NOTE_PAD]], a.t);
    const from = copyNoteFields(a, [...noteFields, 'id', 'req', 't', 'level', 'text', 'box', 'on', 'of', 'author', 'adopted', 'q', 'blueScale']);
    const at = noteBadgeAt(S.page, S, a, reviewed ? null : a);
    setNoteSource(a, from, popMap(a));
    for (const key of noteFields) delete a[key];
    a.type = 'write';
    a.initialTier = 'brief';
    a.n ||= nextBadgeNo(S.page);
    a.at = at;
    if (reviewed) {
      a.keepNote = true;
      toast('纸上保留你批过的原文', 3000);
    } else if (!from.dot && !it?.fold && !a.moved) {
      if (spreadTry(a, a.tiers[want], { lines: OPEN_LINES, reach: OPEN_REACH, src: want, by: 'auto', place: it?.place, T }).ok) a.seen = true;
    }
  }
  function returnBriefNote(a) {
    const pinned = a.keepNote;
    Object.assign(a, copyNoteFields(a.from, noteFields));
    delete a.from;
    delete a.fromMap;
    delete a.at;
    delete a.keepNote;
    delete a.spread;
    delete a.shut;
    if (!isDot(a) && !pinned && !placeBriefNote(a)) foldNote(a, 'room');
  }
  function switchTier(a, want, it, T) {
    const before = tierSnapshot(a);
    a.tiers = answerTiers(a).bodies;
    a.tier = want;
    a.tierRev = (a.tierRev || 0) + 1;
    const reviewed = isOpen(a) && (openNoteInk(a)?.marks.length || redOnRows(openRowBoxes(a)));
    if (isPop(a)) replaceBriefNote(a, want, it, T);
    else if (reviewed) toast('纸上保留你批过的原文', 3000);
    else if (want === 'brief' && a.initialTier === 'brief' && fromNote(a)) returnBriefNote(a);
    else if (a.keepNote) toast('纸上保留你批过的原文', 3000);
    else if (isOpen(a)) {
      const old = a.spread, user = old.by === 'user';
      const ok = spreadTry(a, a.tiers[want], { at: old, by: old.by, src: openText(a).src,
        lines: user ? OPEN_USER_LINES : OPEN_LINES }).ok;
      if (!ok) {
        delete a.spread;
        toast(`旁边放不下，收成了圈号 ${a.n}，点圈号能看`, 3000);
      }
    }
    pushUndo({ t: 'tier', id: a.id, before, after: tierSnapshot(a) });
    markDirty();
    redrawBadge(a);
    if (cardItem() === a) refreshCard();
  }
  function chooseTier(a, want) {
    if (!a) return;
    const { current, bodies } = answerTiers(a);
    if (current === want) {
      if (askOf(a) && initialTier(a) === 'brief') { a.tierRev = (a.tierRev || 0) + 1; markDirty(); }
      return;
    }
    if (bodies[want]) switchTier(a, want);
    else askRedo(a, want);
  }
  function finishTierAfterInk(a) {
    if (cardItem() !== a) return;
    const pending = S.card.tierAfterInk;
    delete S.card.tierAfterInk;
    if (pending && pending.rev === (a.tierRev || 0)) switchTier(a, pending.want, pending.it, pending.T);
    else if (S.card.stale) refreshCard();
  }
  function receiveTier(a, it, T) {
    // 回包可能先于请求回执，也可能在十分钟后重试时才到，只结清匹配的那一次。
    const ask = a.ask, matches = ask?.want === it.redo && (ask.req ? ask.req === T.req : !it.askAt || ask.t === it.askAt);
    const want = it.redo;
    if (T.req) S.redoGot.add(String(T.req));
    if (matches) delete a.ask;
    const previous = a.tierRequests?.[want];
    if (previous && (previous.req === T.req || (it.askAt && previous.t > it.askAt))) return a;
    const writing = cardItem() === a && Boolean(S.cardInk || S.cardErase);
    storeTier(a, want, it.text);
    (a.tierRequests ||= {})[want] = withAuthor({ req: T.req, t: it.askAt || 0 }, T);
    const untouched = (a.tierRev || 0) === (it.startRev ?? ask?.rev ?? 0);
    const show = (!ask || matches) && untouched;
    a.seen = cardItem() === a;
    if (!a.seen) {
      // 重新点圈号要看到正文，不能自动滑到以前对红字的回应。
      a.unreadTier = want;
      S.fresh.set(a.id, performance.now());
    }
    if (show && writing) {
      S.card.tierAfterInk = { want, rev: a.tierRev || 0, it, T };
      markDirty();
    } else if (show && isPop(a) && S.cur?.c === 'r') {
      // 落笔时卡片已经关闭。等这一笔真正进到纸上，再判断要不要保留原文。
      const stroke = S.cur, page = S.page, rev = a.tierRev || 0;
      const afterStroke = () => {
        if (S.cur === stroke) { requestAnimationFrame(afterStroke); return; }
        if (S.page === page && page.ai.includes(a) && !a.erasedAt && !a.dismissed && (a.tierRev || 0) === rev) switchTier(a, want, it, T);
      };
      requestAnimationFrame(afterStroke);
      markDirty();
    } else if (show) switchTier(a, want, it, T);
    else {
      toast(`「${SIZES[want]}」写好了`, 3000);
      markDirty();
      redrawBadge(a);
      if (writing) S.card.stale = true;
      else if (cardItem() === a) refreshCard();
    }
    return a;
  }
  async function askRedo(a, want) {
    if (!a || !S.nb || !S.page || !(a.type === 'write' || (blankNb() && isPop(a))) || askOf(a)) return;
    const offline = () => toast(`连不上电脑，暂时写不了「${SIZES[want]}」；已有的档仍可切换`, 3200);
    if (!S.online || navigator.onLine === false) { offline(); return; }
    if (localBlocked()) return;
    const nb = S.nb, page = S.page, idx = S.idx, key = curKey(), gen = curGen(), who = a.author && a.author.sid;
    const alive = Boolean(who) && (S.sessions || []).some((s) => s.sid === who);
    if (!alive && targetGone(() => askRedo(a, want), false)) return;
    // gen：文档页这一页是第几版时取的（和键配对，2026-12-20 C19），服务按它换成新版的键找这一条
    const body = { nb: nb.id, page: idx, key: key || undefined, gen: key ? gen : undefined, id: a.id, want, to: alive ? who : undefined, target: alive ? undefined : sendTargetArg() };
    const t = Date.now();
    a.ask = { want, t, rev: a.tierRev || 0 };
    body.startRev = a.ask.rev;
    body.askAt = t;
    markDirty();
    if (S.card && S.card.id === a.id) updateCardActs();
    await flushSave(); // 服务按存好的这一页找这一条
    let res;
    try {
      res = await (await api('/api/redo', { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })).json();
    } catch (e) {
      settleAsk({ nb, page, idx, key, gen, id: a.id, t }, null);
      if (e.data?.bookChanged) { bookChanged(); return; } // 这本换了版（2026-12-20 C19）：不是原对话断开
      if (e.status === 410 && (await refreshSessions(), targetGone(() => askRedo(a, want), false))) return;
      if (e instanceof TypeError || !S.online) offline(); else sendFailed(e);
      return;
    }
    settleAsk({ nb, page, idx, key, gen, id: a.id, t }, res.id);
    startRound(res.id, nb.id, res.target);
    if (S.redoGot.has(String(res.id))) return;
    if (isPop(a)) { toast('已发送', 2600); return; }
    if (want === 'clear') { toast(`已请「${sentName(res)}」把圈号 ${a.n} 讲清楚`, 2600); return; }
    toast(`已请「${sentName(res)}」${want === 'brief' ? '把圈号 ' + a.n + ' 写短一点' : '把圈号 ' + a.n + ' 展开讲'}`, 2600);
  }
  // 交出去有了结果：那一页现在在手上的那份（眼前这一页、连续阅读留着的相邻页；都不是了就是交的时候那一份）里的这一条，
  // 「已发送」还是这一次点的（t 对得上）：记下投递编号（rid），回应已经先到了、无法发送（rid 为空）的去掉。按那一页自己存
  function settleAsk(o, rid) {
    const live = S.nb === o.nb ? pageInHand(o.idx, o.key) : null, pg = live || o.page;
    const it = pg && pg.ai.find((x) => x.id === o.id);
    if (!it || !it.ask || typeof it.ask !== 'object' || it.ask.t !== o.t) return; // 已经不是这一次的了
    if (rid && !S.redoGot.has(String(rid))) it.ask.req = rid; else delete it.ask;
    if (pg === S.page) markDirty();
    else {
      const key = pageKeys.get(pg) || o.key, gen = pageKeys.get(pg) ? pageGens.get(pg) : o.gen;
      pendingSaves.set(jobKey(o.nb.id, key, o.idx, gen), { nb: o.nb.id, i: o.idx, key, gen, body: JSON.stringify(serializePage(pg)), page: pg, seq: ++saveSeq });
      flushSave();
    }
    if (S.card && S.card.id === o.id) updateCardActs();
  }

  // ------------------------------------------------------------ AI 层（SVG）

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function renderAI() {
    S.renderGen++;
    S.aiQueue = Promise.resolve();
    for (const root of aiRoots) root.textContent = '';
    texLayer.textContent = '';
    if (!S.page) return;
    if (S.aiVisible) {
      const live = liveIds();
      for (const it of S.page.ai) {
        if (it.erasedAt || gone(it, live)) continue; // 擦掉的不画
        drawItem(it, false);
      }
    }
    markConfirmOnPage();
    markChanges();
    drawNeighborBadges();
    drawReads();
    syncCardNav(); // 卡片顶上的「上一条」「下一条」跟着这一页的回答变
  }

  function drawItem(it, animate) {
    if (it.keepNote) drawItem(it.from, false);
    if (it.type === 'write') { // 长回答：摊开的画那一段字；收着的纸上只有圈号（没有圈号位置的旧样子不画）
      if (isOpen(it)) return drawOpen(it, animate && !it.full);
      if (isBadge(it)) drawBadge(it, aiRoot, 'ai-item ai-write');
      return Promise.resolve();
    }
    if (isDot(it)) { drawDot(it, aiRoot); return Promise.resolve(); } // 收成小蓝点的短批注：纸上只有那个点（没有字、没有连线）
    const vcls = VOTE_TYPES.has(it.type) ? ' v-' + (it.verdict || 'none') + (it.sent ? ' sent' : '') : '';
    const attrs = { class: 'ai-item ai-' + it.type + (it.dismissed ? ' dismissed' : '') + vcls + (it.adopted ? ' adopted' : ''),
      'data-id': it.id };
    const g = el('g', attrs, aiRoot);
    if (it.fig && it.img) { // Claude 放上来的图
      const f = it.fig;
      const under = el('g', attrs, aiUnderRoot);
      el('image', { href: figUrl(it.img), x: f.x, y: f.y, width: f.w, height: f.h, preserveAspectRatio: 'xMidYMid meet', class: 'fig' }, under);
      figImage(it.img);
    }
    const paths = (it.paths || []).map((p) => el('path', { d: p.d, class: p.cls || '', 'stroke-width': p.w || 2.2 }, g));
    const texts = [];
    if (it.type === 'formula' && it.lay) texAt(it.lay.x, it.lay.y, it.lay.h, it.tex || it.text, FORMULA_FS * paperScale(it), it.dismissed);
    else if (it.lay) {
      it.lay.lines.forEach((line, i) => {
        const t = el('text', { x: f1(it.lay.x), y: f1(it.lay.y + it.lay.fs + i * it.lay.lh), 'font-size': it.lay.fs, rotate: jitter(line, it.id + i) }, g);
        t.textContent = animate ? '' : line;
        texts.push([t, line]);
      });
    }
    for (const lb of it.labels || []) { // 示意图里的字
      const t = el('text', { x: f1(lb.x), y: f1(lb.y + lb.fs), 'font-size': lb.fs, rotate: jitter(lb.text, it.id + lb.x) }, g);
      t.textContent = animate ? '' : lb.text;
      texts.push([t, lb.text]);
    }
    if (it.adopted) { // 采纳的：右上角一颗星
      const h = it.hit || it.box;
      if (h) el('text', { x: f1(h[2] + 4), y: f1(h[1] + 16), 'font-size': 18, class: 'adopt-star' }, g).textContent = '★';
    }
    if (VOTE_TYPES.has(it.type) && it.box) {
      const b = it.vbox || it.box;
      let x0 = b[2] + 10; // 状态那行字从哪儿写起
      if (!it.sent) { // ✓ × 两个钮：手指、笔点一下就定，再点一次取消
        const pair = verdictButtons(it);
        if (pair.moved) { // 让开了的那组：一条细虚线连到自己的框，线头一个小点落在框边上（看得出是哪条建议的）
          const ln = vbLink(pair, b), lg = el('g', { class: 'vlink' }, g);
          el('path', { d: `M${f1(ln.from[0])} ${f1(ln.from[1])} L${f1(ln.to[0])} ${f1(ln.to[1])}`, 'stroke-width': 1.3 }, lg);
          el('circle', { cx: f1(ln.to[0]), cy: f1(ln.to[1]), r: 2.6 }, lg);
        }
        for (const vb of pair) {
          const bg = el('g', { class: 'vbtn ' + vb.v + (it.verdict === vb.v ? ' on' : '') }, g);
          el('circle', { cx: f1(vb.x), cy: f1(vb.y), r: vb.r }, bg);
          el('text', { x: f1(vb.x), y: f1(vb.y + vb.r * 0.45), 'font-size': f1(vb.r * 1.3), 'text-anchor': 'middle' }, bg).textContent = vb.v === 'yes' ? '✓' : '×';
          if (vb.y === (b[1] + b[3]) / 2) x0 = Math.max(x0, vb.x + vb.r + 8);
        }
      }
      const [txt0, cls] = voteStatus(it);
      // 这行状态是界面的话（不是 Claude 写的）：英文界面里跟着翻译（批注那一层平时不翻译）
      const txt = txt0 && window.InkLang ? window.InkLang.t(txt0) : txt0;
      if (txt) { // 定了、发出去以后：采纳 / 正在应用 / 已改 / 无法修改 / 已撤回（还没定的有 ✓ × 钮，不再写怎么回应）
        const fs = 20;
        measure.font = `${fs}px ${FONT}`;
        const right = x0 + measure.measureText(txt).width <= S.TW - 8; // 右边放得下就写在右边，否则写在框上方
        const at = right ? { x: f1(x0), y: f1((b[1] + b[3]) / 2 + fs * 0.35), 'text-anchor': 'start' }
          : { x: f1(b[2]), y: f1(b[1] - 8 >= S.Y0 + fs ? b[1] - 8 : b[3] + fs + 4), 'text-anchor': 'end' };
        el('text', Object.assign(at, { 'font-size': fs, class: 'vstat ' + cls }), g).textContent = txt;
      }
    }
    if (!animate) return Promise.resolve();
    if (it.type === 'sketch') return (async () => { // 示意图：线多，先画线（一共约 1.6 秒），再写字
      const ms = clamp(1600 / Math.max(1, paths.length), 60, 420);
      for (const p of paths) await animPath(p, ms);
      for (const tl of texts) await typeText(tl[0], tl[1], 24);
    })();
    return (async () => {
      for (const p of paths) if (p.getAttribute('class') === 'leader') await animPath(p, 260);
      for (const tl of texts) await typeText(tl[0], tl[1], 32);
      for (const p of paths) if (p.getAttribute('class') !== 'leader') await animPath(p, 420);
    })();
  }

  function animPath(p, ms) {
    let L = 0;
    try { L = p.getTotalLength(); } catch (e) { return Promise.resolve(); }
    p.style.strokeDasharray = L;
    p.style.strokeDashoffset = L;
    return new Promise((res) => {
      const t0 = performance.now();
      const step = (now) => {
        const k = Math.min(1, (now - t0) / ms);
        p.style.strokeDashoffset = L * (1 - k);
        if (k < 1) requestAnimationFrame(step);
        else { p.style.strokeDasharray = ''; p.style.strokeDashoffset = ''; res(); }
      };
      requestAnimationFrame(step);
    });
  }

  function typeText(t, line, ms) {
    const chars = Array.from(line);
    return new Promise((res) => {
      let n = 0;
      const tick = () => {
        n++;
        t.textContent = chars.slice(0, n).join('');
        if (n < chars.length) setTimeout(tick, ms || 32);
        else res();
      };
      tick();
    });
  }

  // 用手指点一下 Claude 的东西：圈号打开长回答的卡片；建议旁的 ✓ × 钮；别的蓝字提示怎么用笔回应
  function tapAiItem(cx, cy, allowRead = false) {
    if (!S.page) return false;
    if (!S.aiVisible) {
      const hit = allowRead && readHit(cx, cy);
      return hit ? openReadFix(hit) : false;
    }
    const [x, y] = toWorld(cx, cy), live = liveIds();
    if (tapVote(x, y, true)) return true; // 建议旁的 ✓ × 钮
    if (tapOpenAt(cx, cy)) return true; // 摊在纸上的一段长回答：打开它的卡片（卡片上有「收起」「再短点」「展开讲」）
    if (tapBadgeAt(cx, cy)) return true; // 收着的圈号点按范围较大，先让摊开的字和末尾圈号接到点按。
    const d = dotAtWorld(x, y); // 小蓝点：那条短批注在旁边浮出来（再点一下收回）
    if (d) { tapBadge(d); return true; }
    const nt = blankNb() ? noteAtWorld(x, y) : null; // 空白本子里纸上的短批注（2026-11-18）：浮出它的小卡片，底下「收成蓝点」
    if (nt) { tapBadge(nt); return true; }
    for (let i = S.page.ai.length - 1; i >= 0; i--) {
      const it = S.page.ai[i];
      if (it.erasedAt || VOTE_TYPES.has(it.type) || it.type === 'write' || isDot(it)) continue; // 擦掉的点不着；建议用 ✓ × 钮（或笔打勾、横划）回应，点框本身不动它
      const h = it.hit;
      if (!h || gone(it, live)) continue;
      const symbolHit = (it.type === 'tick' || it.type === 'cross') && it.sym && paperTextHit(it.sym, x, y, paperScale(it));
      if (!symbolHit && (x < h[0] || x > h[2] || y < h[1] || y > h[3])) continue;
      toast('蓝字用笔回应：旁边画个星号采纳；不要的用橡皮擦', 2200);
      return true;
    }
    const hit = allowRead && readHit(cx, cy);
    if (!hit) return false;
    return openReadFix(hit, cx, cy);
  }

  // -- 手绘风格的线、圈、箭头（按批注 id 生成固定的随机抖动）

  function rng(seed) {
    let s = 0;
    for (const ch of String(seed)) s = (s * 31 + ch.charCodeAt(0)) | 0;
    return () => { s = (Math.imul(s, 1103515245) + 12345) | 0; return ((s >>> 16) & 0x7fff) / 0x7fff; };
  }

  function sketchLine(x1, y1, x2, y2, r, amp, bow) {
    const dx = x2 - x1, dy = y2 - y1, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len;
    const off = (r() - 0.5) * amp * Math.min(1, len / 120) + (bow || 0);
    const t = 0.45 + r() * 0.1;
    const mx = x1 + dx * t + nx * off, my = y1 + dy * t + ny * off;
    const j = () => (r() - 0.5) * amp * 0.3;
    return `M${f1(x1 + j())} ${f1(y1 + j())} Q${f1(mx)} ${f1(my)} ${f1(x2 + j())} ${f1(y2 + j())}`;
  }

  function sketchEllipse(cx, cy, rx, ry, r) {
    const n = 26, start = r() * Math.PI * 2, sweep = Math.PI * 2 + 0.3 + r() * 0.35, pts = [];
    for (let i = 0; i <= n; i++) {
      const t = start + (sweep * i) / n, k = 1 + (r() - 0.5) * 0.07;
      pts.push([cx + Math.cos(t) * rx * k, cy + Math.sin(t) * ry * k]);
    }
    let d = `M${f1(pts[0][0])} ${f1(pts[0][1])}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      d += ` C${f1(p1[0] + (p2[0] - p0[0]) / 6)} ${f1(p1[1] + (p2[1] - p0[1]) / 6)} ` +
        `${f1(p2[0] - (p3[0] - p1[0]) / 6)} ${f1(p2[1] - (p3[1] - p1[1]) / 6)} ${f1(p2[0])} ${f1(p2[1])}`;
    }
    return d;
  }

  function edgePoint(box, tx, ty, pad) {
    const cx = (box[0] + box[2]) / 2, cy = (box[1] + box[3]) / 2;
    const hw = (box[2] - box[0]) / 2 + pad, hh = (box[3] - box[1]) / 2 + pad;
    const dx = tx - cx, dy = ty - cy;
    const k = 1 / Math.max(Math.abs(dx) / hw || 0, Math.abs(dy) / hh || 0, 1e-6);
    return [cx + dx * Math.min(k, 1), cy + dy * Math.min(k, 1)];
  }

  function arrowPaths(a, b, r) {
    const ac = [(a[0] + a[2]) / 2, (a[1] + a[3]) / 2], bc = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
    const p1 = edgePoint(a, bc[0], bc[1], 8), p2 = edgePoint(b, ac[0], ac[1], 10);
    const dx = p2[0] - p1[0], dy = p2[1] - p1[1], len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len, ny = dx / len, bow = len * 0.12 * (r() < 0.5 ? 1 : -1);
    const cx = (p1[0] + p2[0]) / 2 + nx * bow, cy = (p1[1] + p2[1]) / 2 + ny * bow;
    const shaft = `M${f1(p1[0])} ${f1(p1[1])} Q${f1(cx)} ${f1(cy)} ${f1(p2[0])} ${f1(p2[1])}`;
    const ang = Math.atan2(p2[1] - cy, p2[0] - cx), hl = 15;
    const h1 = [p2[0] - hl * Math.cos(ang - 0.45), p2[1] - hl * Math.sin(ang - 0.45)];
    const h2 = [p2[0] - hl * Math.cos(ang + 0.45), p2[1] - hl * Math.sin(ang + 0.45)];
    const head = `M${f1(h1[0])} ${f1(h1[1])} L${f1(p2[0])} ${f1(p2[1])} L${f1(h2[0])} ${f1(h2[1])}`;
    const lx = (p1[0] + p2[0]) / 2 + nx * (bow / 2 + 14 * Math.sign(bow || 1)), ly = (p1[1] + p2[1]) / 2 + ny * (bow / 2 + 14 * Math.sign(bow || 1));
    return { shaft, head, x1: p1[0], y1: p1[1], x2: p2[0], y2: p2[1], lx, ly };
  }

  // 批改符号：画在那块（b）上，带的一句话写在旁边，右边放不下就写在那块下面
  const MARK_TYPES = new Set(['tick', 'cross', 'strike', 'insert', 'wavy', 'highlight', 'brace', 'number']);
  const MARK_FS = 20, MARK_LH = 26;
  const MARK_MIN_W = 160;
  function markTextWidth(text, fs, k = 1) {
    measure.font = `${fs}px ${FONT}`;
    return Math.min(320 * k, measure.measureText(text).width + 4);
  }

  // 起点由符号现在的位置决定。套索把符号和字一起挪过以后，也能用同一算法重排旧的窄行。
  function markCaption(type, text, b, sym, G, blank, k = 1, wrap = wrapText) {
    const fs = MARK_FS * k, lh = MARK_LH * k;
    const up = type === 'strike' || type === 'insert', cy = (b[1] + b[3]) / 2;
    const natural = up ? markTextWidth(text, fs, k) : 320 * k;
    const want = blank ? Math.max(MARK_MIN_W * k, natural) : natural;
    let x, y;
    if (up) {
      x = Math.max(G.X0 + 4, (sym[0] + sym[2] - natural) / 2);
    } else if (type === 'wavy') {
      x = b[2] + 12 * k; y = b[3] - 20;
    } else {
      x = sym[2] + (type === 'cross' ? 8 : 6) * k; y = cy - 14;
    }
    const end = G.TW - 12;
    const below = end - x < (blank ? MARK_MIN_W * k : Math.min(120, want));
    if (below) {
      x = b[0]; y = b[3] + 8;
      if (blank) {
        if (end - x < MARK_MIN_W * k) x = end - want;
        y = Math.max(y, sym[3] + 8 * k);
      }
    }
    const width = Math.min(want, end - x), lines = wrap(text, width, fs);
    const h = lines.length * lh + 4;
    if (up && !below) y = b[1] - (blank && lines.length > 1 ? h : lh) - 6 * k;
    // 折行时留足宽度；短到一行就写完的，所占的框仍按实际字宽，否则两个字的改正也会被挤离符号。
    const w = Math.min(width, Math.max(blank && lines.length > 1 ? MARK_MIN_W * k : 0, ...lines.map((line) => markTextWidth(line, fs, k))));
    return { x, y, w, h, lines, fs, lh };
  }

  // 少数旧批改的宽度存坏了，打开时已有一次内存修复。沿用它原先的断行，避免这次改折行后旧字换位置。
  function wrapStoredMark(text, width, fs) {
    measure.font = `${fs}px ${FONT}`;
    const rows = [];
    for (const para of text.split(/\r?\n/)) {
      if (!para.trim()) { if (rows.length && rows.at(-1) !== '') rows.push(''); continue; }
      let line = '';
      for (const token of para.replace(/\s+/g, ' ').match(/[A-Za-z0-9.,'+\-*/^=_()[\]]+|\s|./gu) || []) {
        if (token === ' ' && !line) continue;
        if (!line || measure.measureText(line + token).width <= width || /^[，。、；：？！）》」』,.;:?!)]$/.test(token)) line += token;
        else { rows.push(line.trimEnd()); line = token === ' ' ? '' : token; }
      }
      if (line.trim()) rows.push(line.trimEnd());
    }
    while (rows.length && !rows.at(-1)) rows.pop();
    return rows.length ? rows : [''];
  }

  function repairMarkCaptions(page, G) {
    for (const a of page.ai) {
      const b = a.box || a.sym, k = paperScale(a);
      if (!MARK_TYPES.has(a.type) || a.type === 'number' || a.type === 'highlight' || !b ||
          !Number.isFinite(a.lay?.w) || a.lay.w >= MARK_MIN_W * k || !Array.isArray(a.lay.lines) || a.lay.lines.length <= 1) continue;
      const text = a.text || a.lay.lines.join(''), sym = a.sym || b, up = a.type === 'insert' || a.type === 'strike';
      const wrap = a.blueScale === undefined ? wrapStoredMark : wrapText;
      let lay = markCaption(a.type, text, b, sym, G, true, k, wrap);
      lay.w = Math.max(lay.w, MARK_MIN_W * k);
      a.hit = unionBox(b, sym);
      if (!markSpot(lay, sym, b, up, page, G, a)) {
        // 旧的窄文字框不再占位；用批改符号原有的找空白、连线、收成小点的办法。这里只重排内存里的页面。
        a.lay = null;
        const note = buildMarkNote(a, { text, x: lay.x, y: lay.y, up }, a, page, G, wrap);
        if (note.dot) {
          for (const key of ['adopted', 'erasedAt', 'dismissed']) if (a[key]) note[key] = a[key];
          page.ai.push(note);
          delete a.text;
          continue;
        }
        lay = note.lay;
        if (note.paths.length) a.paths = (a.paths || []).concat(note.paths);
      }
      a.lay = lay;
      a.hit = unionBox(a.hit, [lay.x, lay.y, lay.x + lay.w, lay.y + lay.h]);
    }
  }

  function buildMark(it, b, base, r) {
    const paths = [], text = String(it.text || '').trim(), cy = (b[1] + b[3]) / 2;
    let sym = null, lay = null;
    if (it.type === 'tick') { // 对 ✓
      const y = cy + 4, x = clearX(b[2] + 10, y - 20, y + 8, 32);
      paths.push({ d: sketchLine(x, y - 6, x + 9, y + 6, r, 2) + ' ' + sketchLine(x + 9, y + 6, x + 27, y - 18, r, 3), w: 2.6 });
      sym = [x - 2, y - 20, x + 30, y + 8];
    } else if (it.type === 'cross') { // 错 ✗，旁边一句为什么
      const s = 11, x = clearX(b[2] + 10, cy - s - 2, cy + s + 2, 2 * s + 4);
      paths.push({ d: sketchLine(x, cy - s, x + 2 * s, cy + s, r, 2) + ' ' + sketchLine(x + 2 * s, cy - s, x, cy + s, r, 2), w: 2.6 });
      sym = [x - 2, cy - s - 2, x + 2 * s + 2, cy + s + 2];
    } else if (it.type === 'strike') { // 删除线；text 是改成什么，写在上方
      paths.push({ d: sketchLine(b[0] - 4, cy, b[2] + 4, cy + (r() - 0.5) * 3, r, 3), w: 2.4 });
      sym = [b[0] - 4, cy - 4, b[2] + 4, cy + 4];
    } else if (it.type === 'insert') { // 插入符 ^，补的字写在上方
      const x = it.box ? (b[0] + b[2]) / 2 : b[2] + 6, y = b[3] + 2;
      paths.push({ d: sketchLine(x - 8, y + 13, x, y, r, 1) + ' ' + sketchLine(x, y, x + 8, y + 13, r, 1), w: 2.4 });
      sym = [x - 10, y - 2, x + 10, y + 15];
    } else if (it.type === 'wavy') { // 波浪线：存疑
      const y = b[3] + 6, n = Math.max(2, Math.round((b[2] - b[0]) / 12)), step = (b[2] - b[0]) / n;
      let d = `M${f1(b[0])} ${f1(y)}`;
      for (let i = 0; i < n; i++) d += ` Q${f1(b[0] + step * (i + 0.5))} ${f1(y + (i % 2 ? 4 : -4) + (r() - 0.5))} ${f1(b[0] + step * (i + 1))} ${f1(y)}`;
      paths.push({ d, w: 2.2 });
      sym = [b[0], y - 6, b[2], y + 6];
    } else if (it.type === 'highlight') { // 荧光笔：黄色半透明底，至少一行高
      const ey = Math.max(0, 22 - (b[3] - b[1])) / 2;
      const p = [b[0] - 3, b[1] - 2 - ey, b[2] + 3, b[3] + 2 + ey].map(f1);
      paths.push({ d: `M${p[0]} ${p[1]} L${p[2]} ${p[1]} L${p[2]} ${p[3]} L${p[0]} ${p[3]} L${p[0]} ${p[1]}`, cls: 'hl' });
    } else if (it.type === 'brace') { // 大括号把这几行括起来，旁边一句话
      const w = 9, y0 = b[1], y1 = b[3], ym = cy, x = clearX(b[2] + 10, y0, y1, 2 * w + 2);
      paths.push({ d: `M${f1(x)} ${f1(y0)} Q${f1(x + w)} ${f1(y0)} ${f1(x + w)} ${f1(y0 + 10)} L${f1(x + w)} ${f1(ym - 8)} `
        + `Q${f1(x + w)} ${f1(ym)} ${f1(x + 2 * w)} ${f1(ym)} Q${f1(x + w)} ${f1(ym)} ${f1(x + w)} ${f1(ym + 8)} `
        + `L${f1(x + w)} ${f1(y1 - 10)} Q${f1(x + w)} ${f1(y1)} ${f1(x)} ${f1(y1)}`, w: 2.2 });
      sym = [x, y0, x + 2 * w + 2, y1];
    } else if (it.type === 'number') { // 圈着的编号，放在那块左边
      const cx = Math.max(S.X0 + 16, b[0] - 22), w = markTextWidth(text, 18);
      paths.push({ d: sketchEllipse(cx, cy, Math.max(13, w / 2 + 6), 13, r), w: 1.8 });
      sym = [cx - 16, cy - 15, cx + 16, cy + 15];
      lay = { x: cx - w / 2 + 2, y: cy - 13, w, h: 24, lines: [text], fs: 18, lh: 24 };
    }
    if (sym && text && it.type !== 'number') {
      lay = markCaption(it.type, text, b, sym, S, blankNb(), paperScale(base));
      const up = it.type === 'strike' || it.type === 'insert';
      if (!blankNb()) freeSpot(lay, sym, up); // 书页、推送页照旧
      else if (!markSpot(lay, sym, b, up)) { // 空白本子：紧挨着的老位置都压着东西——符号照画，那句话另成一条短批注（onItem 里接着建，见 buildMarkNote）
        return Object.assign(base, { box: b, paths, lay: null, hit: sym ? unionBox(b.slice(), sym) : b.slice(), sym: sym && sym.map(n1), say: { text, x: lay.x, y: lay.y, up } });
      }
    }
    let hit = b.slice();
    if (sym) hit = unionBox(hit, sym);
    if (lay) hit = unionBox(hit, [lay.x, lay.y, lay.x + lay.w, lay.y + lay.h]);
    return Object.assign(base, { text: text || undefined, box: b, paths, lay, hit, sym: sym && sym.map(n1) });
  }

  // 概念图上的互动：label 给我的箭头补关系词；node、link、group 是建议（虚线，我点 ✓/×）
  const MAP_TYPES = new Set(['label', 'node', 'link', 'group']);
  const NODE_FS = 22;
  function groupOf(ref, T) { // 组号 → 那组的外框和笔迹 id
    let k = String(ref || '').trim().toLowerCase();
    if (/^\d+$/.test(k)) k = 'g' + k;
    const g = T.groups.get(k);
    if (!g) return null;
    const have = new Set(S.page.strokes.map((s) => s.id));
    return { box: g.bbox.slice(), ids: (g.ids || []).filter((x) => have.has(x)) };
  }
  function buildMap(it, T, base, r) {
    const text = String(it.text || '').trim(), tw = (t, fs) => { measure.font = `${fs}px ${FONT}`; return measure.measureText(t).width + 4; };
    if (it.type === 'label') { // 关系词：写在那条箭头中点的一侧（垂直于箭头，偏上）
      const b = resolveRef(it, 'anchor', T), g = it.anchor ? groupOf(it.anchor, T) : null;
      let d = [1, 0];
      if (g && g.ids.length) { // 箭头的方向：组里最长的那一笔，首尾两点
        const ss = S.page.strokes.filter((s) => g.ids.includes(s.id) && s.pts.length > 1);
        const len = (s) => Math.hypot(s.pts[s.pts.length - 1][0] - s.pts[0][0], s.pts[s.pts.length - 1][1] - s.pts[0][1]);
        const s = ss.sort((p, q) => len(q) - len(p))[0];
        if (s && len(s) > 8) d = [(s.pts[s.pts.length - 1][0] - s.pts[0][0]) / len(s), (s.pts[s.pts.length - 1][1] - s.pts[0][1]) / len(s)];
      }
      let n = [-d[1], d[0]];
      if (n[1] > 0 || (n[1] === 0 && n[0] > 0)) n = [-n[0], -n[1]]; // 朝上（竖着的箭头朝左）
      const w = tw(text, MARK_FS), h = MARK_LH + 4, off = 10 + Math.abs(n[0]) * w / 2 + Math.abs(n[1]) * h / 2;
      const cx = (b[0] + b[2]) / 2 + n[0] * off, cy = (b[1] + b[3]) / 2 + n[1] * off;
      const lay = { x: clamp(cx - w / 2, S.X0 + 4, S.TW - w - 4), y: cy - h / 2, w, h, lines: [text], fs: MARK_FS, lh: MARK_LH };
      freeSpot(lay, null, n[1] < 0, g && new Set(g.ids));
      const ul = `M${f1(lay.x)} ${f1(lay.y + h + 1)} L${f1(lay.x + w)} ${f1(lay.y + h + 1)}`; // 建议：虚线，采纳了变实线
      const v = [lay.x - 4, lay.y - 4, lay.x + w + 4, lay.y + h + 4].map(n1);
      return Object.assign(base, { text, box: v, vbox: v, labelOf: b.map(n1), paths: [{ d: ul, cls: 'dash', w: 1.6 }], lay, hit: v.slice() });
    }
    if (it.type === 'node') { // 建议加的概念：虚线椭圆，放在 anchor 旁边的空处；links 用虚线连过去
      const w = Math.min(320, tw(text, NODE_FS)), rx = w / 2 + 20, ry = 24;
      const a = it.anchor || it.box ? resolveRef(it, 'anchor', T) : T.selBox.slice();
      const [cx, cy] = nodeSpot(a, rx, ry), e = [cx - rx, cy - ry, cx + rx, cy + ry].map(n1);
      const paths = [{ d: sketchEllipse(cx, cy, rx, ry, r), cls: 'dash', w: 2 }];
      for (const ref of it.links || []) {
        const g = groupOf(ref, T);
        if (g) paths.push({ d: arrowPaths(e, g.box, r).shaft, cls: 'dash', w: 1.8 });
      }
      const lay = { x: cx - w / 2 + 2, y: cy - 15, w, h: 30, lines: [text], fs: NODE_FS, lh: 28 };
      return Object.assign(base, { text, box: e, vbox: e, sym: e, paths, lay, hit: e.slice() });
    }
    if (it.type === 'link') { // 建议加的连线：from → to 的虚线箭头，关系词写在中点
      const a = resolveRef(it, 'from', T), b = resolveRef(it, 'to', T), ar = arrowPaths(a, b, r);
      delete base.on;
      const to = refIds(it, 'to', T), from = refIds(it, 'from', T);
      if (to) base.on = to;
      if (from) base.on2 = from;
      const paths = [{ d: ar.shaft, cls: 'dash', w: 2 }, { d: ar.head, w: 2 }];
      let lay = null, v = [ar.lx - 24, ar.ly - 18, ar.lx + 24, ar.ly + 18];
      if (text) { // 关系词放在弯线中点的外侧（arrowPaths 的 lx、ly 在中点外 14 处），按字的宽高再让开
        const w = tw(text, MARK_FS), h = MARK_LH + 4, mx = (ar.x1 + ar.x2) / 2, my = (ar.y1 + ar.y2) / 2;
        const L = Math.hypot(ar.lx - mx, ar.ly - my) || 1, u = [(ar.lx - mx) / L, (ar.ly - my) / L];
        const k = -14 + 8 + Math.abs(u[0]) * w / 2 + Math.abs(u[1]) * h / 2, cx = ar.lx + u[0] * k, cy = ar.ly + u[1] * k;
        lay = { x: cx - w / 2, y: cy - h / 2, w, h, lines: [text], fs: MARK_FS, lh: MARK_LH };
        v = [lay.x - 6, lay.y - 4, lay.x + w + 6, lay.y + h + 4];
      }
      v = v.map(n1);
      const hit = unionBox([Math.min(ar.x1, ar.x2) - 10, Math.min(ar.y1, ar.y2) - 10, Math.max(ar.x1, ar.x2) + 10, Math.max(ar.y1, ar.y2) + 10], v);
      return Object.assign(base, { text: text || undefined, box: v, vbox: v, paths, lay, hit });
    }
    if (it.type === 'group') { // 建议的分组：几组外面一个虚线圆角框，类名写在框上方
      const gs = (it.anchors || []).map((x) => groupOf(x, T)).filter(Boolean);
      if (!gs.length) return null;
      const u = gs.map((g) => g.box).reduce(unionBox), R = [u[0] - 16, u[1] - 16, u[2] + 16, u[3] + 16].map(n1), k = 14;
      const j = () => (r() - 0.5) * 2;
      const d = `M${f1(R[0] + k)} ${f1(R[1] + j())} L${f1(R[2] - k)} ${f1(R[1] + j())} Q${R[2]} ${R[1]} ${f1(R[2] + j())} ${f1(R[1] + k)} `
        + `L${f1(R[2] + j())} ${f1(R[3] - k)} Q${R[2]} ${R[3]} ${f1(R[2] - k)} ${f1(R[3] + j())} L${f1(R[0] + k)} ${f1(R[3] + j())} `
        + `Q${R[0]} ${R[3]} ${f1(R[0] + j())} ${f1(R[3] - k)} L${f1(R[0] + j())} ${f1(R[1] + k)} Q${R[0]} ${R[1]} ${f1(R[0] + k)} ${f1(R[1])}`;
      base.on = gs.flatMap((g) => g.ids);
      if (!base.on.length) delete base.on;
      let lay = null, hit = R.slice();
      if (text) {
        const w = Math.min(320, tw(text, MARK_FS));
        lay = { x: R[0] + 8, y: R[1] - MARK_LH - 8, w, h: MARK_LH + 4, lines: [text], fs: MARK_FS, lh: MARK_LH };
        freeSpot(lay, null, true);
        hit = unionBox(hit, [lay.x, lay.y, lay.x + w, lay.y + lay.h]);
      }
      return Object.assign(base, { text: text || undefined, box: R, vbox: R, paths: [{ d, cls: 'dash', w: 2 }], lay, hit });
    }
    return null;
  }

  // 示意图、公式、图放哪：书页、推送页照旧——居中，anchor/box 那块下面，否则接在页面内容后面，往下找不压着笔迹、圈号的空处。
  // 空白本子（阶段 D1）：指着内容的，先看那块的右边、再看下面（findRoom：不压字和别的批注，尽量不占接着往下写的地方）；
  // 都放不下、或没指着（end、没给）的，照旧接在内容后面往下找
  function blockSpot(it, T, w, h) {
    const x = 48 + Math.max(0, (S.W - 96 - w) / 2), anchored = Boolean(it.box || (it.anchor && it.anchor !== 'end'));
    if (anchored && blankNb()) {
      const A = resolveRef(it, 'anchor', T);
      const spot = findRoom(A, w, h, { sides: ['right', 'below'], gap: BLOCK_GAP, reach: BLOCK_REACH, clear: 12, obs: roomObstacles(), zones: writeOnZones(), yPref: A[1], xPref: A[0] });
      if (spot) {
        maybeExtend(spot.y + h + 60);
        keepHeight(spot.y + h + 60);
        return [spot.x, spot.y];
      }
    }
    let y;
    if (anchored) y = resolveRef(it, 'anchor', T)[3] + 30;
    else if (S.bgImg) y = Math.max(contentBottom(), S.baseH) + 40;
    else y = contentBottom() + 44;
    y = freeBlockY(x, w, h, y);
    maybeExtend(y + h + 60);
    keepHeight(y + h + 60);
    return [x, y];
  }

  // 公式：KaTeX 排好放在批注层上面那层 HTML（#tex，和批注层一起缩放）；发给 Claude 的图、服务端的图、PDF 里是 LaTeX 源码（lay 的那一行）
  const FORMULA_FS = 26;
  function texHTML(tex) {
    try {
      if (window.katex) return window.katex.renderToString('\\displaystyle ' + tex, { throwOnError: false, output: 'html' });
    } catch (e) { /* 写错了的公式：显示源码 */ }
    const d = document.createElement('div');
    d.textContent = tex;
    return d.innerHTML;
  }
  const texSizes = new Map();
  // 量的时候 KaTeX 的字体还没载入，量出来偏窄（2026-11-12 查的：打开页面后的第一个公式窄 5–6%）：字体载入了一批就把量过的作废
  if (document.fonts && document.fonts.addEventListener) document.fonts.addEventListener('loadingdone', () => texSizes.clear());
  function texProbe(html, fs) { // 藏在屏幕外的一块，排着这些公式
    const d = document.createElement('div');
    d.className = 'tx';
    d.style.cssText = `position:absolute;left:-9999px;top:0;visibility:hidden;font-size:${fs}px;white-space:nowrap`;
    d.innerHTML = html;
    document.body.appendChild(d);
    return d;
  }
  function measureTex(tex, fs) { // 公式排出来多大（页面坐标）
    const key = fs + '|' + tex;
    if (texSizes.has(key)) return texSizes.get(key);
    const d = texProbe(texHTML(tex), fs);
    const r = { w: Math.ceil(d.offsetWidth) + 4, h: Math.ceil(d.offsetHeight) + 4 };
    d.remove();
    if (window.katex && (!document.fonts || document.fonts.status === 'loaded')) texSizes.set(key, r); // 字体还在载入：这次的不记
    return r;
  }
  // 等这些公式用到的 KaTeX 字体载入（Claude 回的公式落下之前，fetchPending 里等）。哪几种字体看排出来的每个元素用的是什么；
  // 字体载不进来（断网、文件坏了）最多等 ms 毫秒，照旧往下走，退回系统字体量
  async function texFontsReady(texes, ms = 3000) {
    if (!window.katex || !document.fonts || !document.fonts.load) return;
    const d = texProbe(texes.map(texHTML).join(' '), FORMULA_FS), want = new Set();
    for (const e of d.querySelectorAll('*')) {
      const cs = getComputedStyle(e), fam = cs.fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, '');
      if (/^KaTeX_/.test(fam)) want.add(`${cs.fontStyle} ${cs.fontWeight} ${FORMULA_FS}px "${fam}"`);
    }
    d.remove();
    let timer;
    await Promise.race([
      Promise.all([...want].map((f) => document.fonts.load(f).catch(() => null))),
      new Promise((res) => { timer = setTimeout(res, ms); }),
    ]);
    clearTimeout(timer);
  }
  function texAt(x, y, h, tex, fs, faded, id) { // 从 (x, y) 起、高 h 的一块里排一个公式，竖直居中；id：摊开的长回答里的公式记下是哪一条（套索拖动时跟着挪）
    const d = document.createElement('div');
    d.className = 'tx' + (faded ? ' faded' : '');
    if (id) d.dataset.id = id;
    d.style.cssText = `left:${x}px;top:${y}px;height:${h}px;font-size:${fs}px`;
    d.innerHTML = texHTML(tex);
    texLayer.appendChild(d);
  }
  function buildFormula(it, T, base) {
    const tex = String(it.tex || it.text || ''), m = measureTex(tex, FORMULA_FS * paperScale(base));
    const w = Math.min(m.w, S.W - 96), h = Math.max(m.h, 40), [x, y] = blockSpot(it, T, w, h);
    delete base.on;
    const lay = { x, y, w, h, lines: [tex], fs: 18, lh: h };
    const hit = [x - 8, y - 6, x + w + 8, y + h + 6].map(n1);
    return Object.assign(base, { tex, text: tex, box: hit, sym: hit, lay, paths: [], hit });
  }

  // 示意图、方框图：Claude 在自己的坐标（w × h，默认 600 × 300）里给出形状，按页宽缩放，手绘风格画出来；字放进 labels
  const SKETCH_FS = 20;
  function arrowHead(p, q, r) { // q 处的箭头：从 p 指向 q
    const ang = Math.atan2(q[1] - p[1], q[0] - p[0]), hl = 13 + r() * 3;
    const h1 = [q[0] - hl * Math.cos(ang - 0.45), q[1] - hl * Math.sin(ang - 0.45)];
    const h2 = [q[0] - hl * Math.cos(ang + 0.45), q[1] - hl * Math.sin(ang + 0.45)];
    return `M${f1(h1[0])} ${f1(h1[1])} L${f1(q[0])} ${f1(q[1])} L${f1(h2[0])} ${f1(h2[1])}`;
  }
  function smoothPath(pts, r) { // 过这些点的平滑曲线（Catmull-Rom 转三次贝塞尔），带一点抖
    const P = pts.map((p) => [p[0] + (r() - 0.5) * 1.5, p[1] + (r() - 0.5) * 1.5]);
    let d = `M${f1(P[0][0])} ${f1(P[0][1])}`;
    for (let i = 0; i < P.length - 1; i++) {
      const p0 = P[i - 1] || P[i], p1 = P[i], p2 = P[i + 1], p3 = P[i + 2] || p2;
      d += ` C${f1(p1[0] + (p2[0] - p0[0]) / 6)} ${f1(p1[1] + (p2[1] - p0[1]) / 6)} ` +
        `${f1(p2[0] - (p3[0] - p1[0]) / 6)} ${f1(p2[1] - (p3[1] - p1[1]) / 6)} ${f1(p2[0])} ${f1(p2[1])}`;
    }
    return d;
  }
  // 连线上的一行字（宽 lw、高 lh）放在哪，返回字的中心；和服务 sketchlay.label_spot 一样算，两边一起改。
  // 取线的中段：曲线点数是单数时取正中那一点（曲线经过它），否则取正中那一段的中点；沿法线让开，让到字的框离线 gap：
  // 横的线写在上面，竖的写在右边，斜的往上斜着让，曲线写在弯出去的那边。side = -1 写到另一边，shift 沿线挪开中段长的几分之几
  function edgeSpot(type, p, lw, lh, gap, side, shift) {
    const n = p.length, curve = type === 'curve' && n >= 3;
    let c, tx, ty, seg;
    if (curve && n % 2) {
      const i = (n - 1) / 2;
      c = p[i]; tx = p[i + 1][0] - p[i - 1][0]; ty = p[i + 1][1] - p[i - 1][1]; seg = Math.hypot(tx, ty) / 2;
    } else {
      const i = Math.floor((n - 1) / 2), a = p[i], b = p[i + 1];
      c = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; tx = b[0] - a[0]; ty = b[1] - a[1]; seg = Math.hypot(tx, ty);
    }
    const L = Math.hypot(tx, ty) || 1;
    tx /= L; ty /= L;
    let nx = ty, ny = -tx;
    if (ny > 1e-6 || (Math.abs(ny) <= 1e-6 && nx < 0)) { nx = -nx; ny = -ny; }
    if (curve) {
      const mx = (p[0][0] + p[n - 1][0]) / 2, my = (p[0][1] + p[n - 1][1]) / 2;
      if ((c[0] - mx) * nx + (c[1] - my) * ny < -1e-6) { nx = -nx; ny = -ny; }
    }
    const d = (lw / 2) * Math.abs(nx) + (lh / 2) * Math.abs(ny) + gap;
    return [c[0] + side * nx * d + shift * seg * tx, c[1] + side * ny * d + shift * seg * ty];
  }
  const SKETCH_FIT_MIN = 12; // 框里的字放不进框时最小缩到多大（纸上的单位；2026-12-07 S4 暂定）
  // 连线上的字碰上框或别的字时依次试的地方：[哪一边, 沿线挪开中段长的几分之几]，第一处是原来的地方
  const SKETCH_SPOTS = [[1, 0], [-1, 0], [1, 0.3], [1, -0.3], [-1, 0.3], [-1, -0.3]];
  function buildSketch(it, T, base, r) {
    const sw = it.w || 600, sh = it.h || 300, k = clamp(((S.W - 96) * 0.8) / sw, 0.3, 2);
    const W0 = sw * k, cap = it.text ? 36 : 0, H0 = sh * k + cap;
    const [x0, y0] = blockSpot(it, T, W0, H0);
    delete base.on; // 指着的字擦掉了，图照样留着
    const X = (x) => x0 + x * k, Y = (y) => y0 + y * k, paths = [], labels = [];
    const tw = (t, fs) => { measure.font = `${fs}px ${FONT}`; return measure.measureText(t).width + 2; };
    const fsOf = (s) => clamp((s.size || SKETCH_FS) * Math.sqrt(k), 14, 34);
    const label = (text, x, cy, fs, left) => { // left：从 x 往右写；否则以 x 为中心；cy 是这行字竖直的中间
      const w = tw(text, fs);
      labels.push({ x: n1(left ? x : x - w / 2), y: n1(cy - fs * 0.6), w: n1(w), text, fs: n1(fs) });
    };
    // 框按 k 缩、字按 √k 缩（最小 14），图缩得狠了字会比框宽：框里的字量过放不进就缩小，最小 SKETCH_FIT_MIN。
    // 给 Claude 自己报坐标的旧写法兜底。服务排的新图按最后的字号留了框，多数用不着缩，但也会到这一步：
    // 排出来太大、服务整张按比例缩小了的（比如很长的竖排），字体里没有、sketchlay.text_w 没量过的字
    const fitFs = (fs, fits) => {
      let f = fs;
      for (let i = 0; i < 40 && f > SKETCH_FIT_MIN && !fits(f); i++) f = Math.max(SKETCH_FIT_MIN, f * 0.95);
      return f;
    };
    const boxes = [], later = []; // 节点的框（连线上的字要让开）；连线上的字（别的都画完再放）
    const seg = (pts, cls) => { // 折线：一段段手绘线
      let d = '';
      for (let i = 0; i < pts.length - 1; i++) d += (d ? ' ' : '') + sketchLine(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], r, 2.5);
      paths.push(Object.assign({ d, w: 2 }, cls ? { cls } : {}));
    };
    for (const s of it.shapes || []) {
      const dash = s.dash ? 'dash' : null;
      if (s.type === 'line' || s.type === 'curve') {
        const pts = s.pts.map((p) => [X(p[0]), Y(p[1])]), n = pts.length;
        if (s.type === 'line') seg(pts, dash);
        else paths.push(Object.assign({ d: smoothPath(pts, r), w: 2 }, dash ? { cls: dash } : {}));
        if (s.arrow === 'end' || s.arrow === 'both') paths.push({ d: arrowHead(pts[n - 2], pts[n - 1], r), w: 2 });
        if (s.arrow === 'start' || s.arrow === 'both') paths.push({ d: arrowHead(pts[1], pts[0], r), w: 2 });
        if (s.text) later.push({ slot: labels.push(null) - 1, s, pts, fs: fsOf(s) }); // 先占住次序，下面再放
      } else if (s.type === 'rect') {
        const a = [X(s.x), Y(s.y), X(s.x + s.w), Y(s.y + s.h)], o = 3;
        seg([[a[0] - o, a[1]], [a[2] + o, a[1]]], dash);
        seg([[a[2], a[1] - o], [a[2], a[3] + o]], dash);
        seg([[a[2] + o, a[3]], [a[0] - o, a[3]]], dash);
        seg([[a[0], a[3] + o], [a[0], a[1] - o]], dash);
        if (s.text) {
          const bw = Math.abs(a[2] - a[0]), bh = Math.abs(a[3] - a[1]);
          label(s.text, (a[0] + a[2]) / 2, (a[1] + a[3]) / 2, fitFs(fsOf(s), (f) => tw(s.text, f) + 8 <= bw && f * 1.2 + 4 <= bh));
          boxes.push([Math.min(a[0], a[2]), Math.min(a[1], a[3]), Math.max(a[0], a[2]), Math.max(a[1], a[3])]);
        }
      } else if (s.type === 'ellipse') {
        const cx = X(s.cx), cy = Y(s.cy), rx = Math.abs(s.rx * k), ry = Math.abs(s.ry * k);
        paths.push(Object.assign({ d: sketchEllipse(cx, cy, s.rx * k, s.ry * k, r), w: 2 }, dash ? { cls: dash } : {}));
        if (s.text) { // 椭圆在字的上下沿（中心上下 0.6 个字）那里也要比字宽
          label(s.text, cx, cy, fitFs(fsOf(s), (f) => { const q = (0.6 * f) / ry; return q < 0.95 && tw(s.text, f) + 4 <= 2 * rx * Math.sqrt(1 - q * q); }));
          boxes.push([cx - rx, cy - ry, cx + rx, cy + ry]);
        }
      } else if (s.type === 'text') {
        label(s.text, X(s.x), Y(s.y), fsOf(s), true);
      } else if (s.type === 'axes') { // 坐标轴：左下角为原点，带箭头
        const o = [X(s.x), Y(s.y + s.h)], xe = [X(s.x + s.w), o[1]], ye = [o[0], Y(s.y)], fs = fsOf(s);
        seg([o, xe]);
        paths.push({ d: arrowHead(o, xe, r), w: 2 });
        seg([o, ye]);
        paths.push({ d: arrowHead(o, ye, r), w: 2 });
        if (s.xlabel) label(s.xlabel, xe[0] + 8, xe[1], fs, true); // 横轴名写在箭头右边，不和图注挤在一起
        if (s.ylabel) label(s.ylabel, ye[0] + 12, ye[1] + fs * 0.3, fs, true);
      }
    }
    // 连线上的字：先试原来的地方，碰上节点的框或已经写下的字，就换到线的另一边、沿线挪开一点；
    // 都要在图占的那块地方里（blockSpot 只让出了这一块，出去了会压到旁边的字）。都不行时：先要在这块里的，再要原来的地方
    const area = [x0 - 1, y0 - 1, x0 + W0 + 1, y0 + sh * k + 1];
    const meets = (p, q) => p[0] < q[2] && p[2] > q[0] && p[1] < q[3] && p[3] > q[1];
    const inArea = (b) => b[0] >= area[0] && b[1] >= area[1] && b[2] <= area[2] && b[3] <= area[3];
    for (const e of later) {
      const w = tw(e.s.text, e.fs), h = e.fs * 1.2;
      const taken = boxes.concat(labels.filter(Boolean).map((lb) => [lb.x, lb.y, lb.x + lb.w, lb.y + lb.fs * 1.2]));
      const spots = SKETCH_SPOTS.map(([side, shift]) => {
        const c = edgeSpot(e.s.type, e.pts, w, h, 4, side, shift);
        return [c[0] - w / 2, c[1] - h / 2, c[0] + w / 2, c[1] + h / 2];
      });
      const b = spots.find((q) => inArea(q) && !taken.some((o) => meets(q, o))) || spots.find(inArea) || spots[0];
      labels[e.slot] = { x: n1(b[0]), y: n1(b[1]), w: n1(w), text: e.s.text, fs: n1(e.fs) };
    }
    if (it.text) label(it.text, x0 + W0 / 2, y0 + sh * k + cap / 2 + 6, SKETCH_FS); // 图注
    const hit = [x0 - 8, y0 - 8, x0 + W0 + 8, y0 + H0 + 8].map(n1);
    return Object.assign(base, { text: it.text || undefined, box: hit, sym: hit, paths, labels, hit });
  }

  // Claude 在电脑上生成的图（数据图、函数曲线）：放在 anchor 那块下面，按页宽缩放，最高 900；text 是图注
  function buildFigure(it, T, base) {
    const iw = it.iw || 800, ih = it.ih || 600, cap = it.text ? 36 : 0;
    let W0 = Math.min((S.W - 96) * 0.8, Math.max(240, iw / 1.5)), H0 = (W0 * ih) / iw;
    if (H0 > 900) { W0 *= 900 / H0; H0 = 900; }
    const [x0, y0] = blockSpot(it, T, W0, H0 + cap);
    delete base.on; // 指着的字擦掉了，图照样留着
    const labels = [];
    if (it.text) {
      measure.font = `${SKETCH_FS}px ${FONT}`;
      const w = measure.measureText(it.text).width + 2;
      labels.push({ x: n1(x0 + W0 / 2 - w / 2), y: n1(y0 + H0 + 8), w: n1(w), text: it.text, fs: SKETCH_FS });
    }
    const hit = [x0 - 8, y0 - 8, x0 + W0 + 8, y0 + H0 + cap + 8].map(n1);
    return Object.assign(base, { text: it.text || undefined, img: it.img, iw, ih, src: it.src,
      fig: { x: n1(x0), y: n1(y0), w: n1(W0), h: n1(H0) }, box: hit, sym: hit, paths: [], labels, hit });
  }

  // 图的地址（<image> 不能带请求头：访问凭据放在地址里）；画进发给 Claude 的图时用同一张，先载入好
  // 换到出门地址后带上接口地址的前缀（API_BASE）；这时图是跨源的，画进画布（发给 AI 的图）要按跨源取（crossOrigin），
  // 不然画布被「污染」、导不出图。同源时不设，和以前一样（2026-12-13 第四步第一批阶段 2a）
  function figUrl(name) {
    if (!S.online && FIGOFF.has(name)) return FIGOFF.get(name); // 离线：平板上带着的那份（阶段 2b）
    return `${API_BASE}/api/figure?f=${encodeURIComponent(name)}&${TOKEN ? 'd=' + encodeURIComponent(TOKEN) : 'k=' + encodeURIComponent(CODE)}`;
  }
  const FIGS = new Map(); // 图的名字 → Image；换地址时清空（setBase）
  function figImage(name) {
    let im = FIGS.get(name);
    if (!im) {
      im = new Image();
      if (API_BASE) im.crossOrigin = 'anonymous';
      // 跨源时地址多带一个 c=1（服务不看它）：纸上 SVG 里的同一张图是不带 CORS 取的，分开两个地址，免得浏览器拿那一份来画画布
      const u = figUrl(name);
      im.src = u + (API_BASE && !u.startsWith('blob:') ? '&c=1' : '');
      FIGS.set(name, im);
    }
    return im;
  }

  // 新概念放哪：anchor 的右、下、左、上，再远一点；不压着我的字和别的批注，不出页面
  function nodeSpot(a, rx, ry) {
    const obs = aiRects();
    for (const st of S.page.strokes) if (!st.erasedAt && st.pts.length) obs.push(strokeBox(st));
    const mx = (a[0] + a[2]) / 2, my = (a[1] + a[3]) / 2, cands = [];
    for (const gap of [50, 110, 180]) {
      cands.push([a[2] + gap + rx, my], [mx, a[3] + gap * 0.8 + ry], [a[0] - gap - rx, my], [mx, a[1] - gap * 0.8 - ry],
        [a[2] + gap + rx, a[3] + gap * 0.6 + ry], [a[0] - gap - rx, a[3] + gap * 0.6 + ry]);
    }
    const inPage = (c) => c[0] - rx >= S.X0 + 4 && c[0] + rx <= S.W - 4 && c[1] - ry >= S.Y0 + 4 && c[1] + ry <= S.pageH - 4;
    const free = (c) => obs.every((o) => c[0] + rx + 10 <= o[0] || c[0] - rx - 10 >= o[2] || c[1] + ry + 10 <= o[1] || c[1] - ry - 10 >= o[3]);
    return cands.find((c) => inPage(c) && free(c)) || cands.find(inPage) || [clamp(mx, S.X0 + rx + 4, S.W - rx - 4), a[3] + 50 + ry];
  }

  // 页面上已有的批注、符号占着的地方
  function aiRects() {
    const obs = [];
    for (const a of S.page.ai) {
      if (a.dismissed) continue;
      if (isBadge(a)) obs.push(badgeBox(a, 2)); // 长回答的圈号
      if (isOpen(a)) obs.push(openBox(a)); // 摊在纸上的一段长回答
      if (isDot(a)) { obs.push(dotBox(a, DOT_HALO)); continue; } // 收成小蓝点的短批注：只占那个点
      if (a.lay) obs.push([a.lay.x, a.lay.y, a.lay.x + a.lay.w, a.lay.y + a.lay.h]);
      if (a.sym) obs.push(a.sym);
    }
    return obs;
  }

  // 画在那块右边的符号（✓ ✗ 括号）：那里已有别的批注或符号就往右让开
  function clearX(x, y0, y1, w) {
    const obs = aiRects();
    for (let k = 0; k < 6; k++) {
      const o = obs.find((r) => x < r[2] && x + w > r[0] && y0 < r[3] && y1 > r[1]);
      if (!o) break;
      x = o[2] + 6;
    }
    return x;
  }

  // 空白本子里批改符号旁边那句话（2026-11-18 用户在平板上试过后提的「蓝字不压已有的字」；《产品定义》第 2 节，细节暂定）：
  // 紧挨着符号的老位置（和书页上 freeSpot 同一个起点、同样只往下或往上挪至多一行：0、半行、一行，和它的先后一样）不压任何东西
  // （用户的字、别的蓝字、自己的符号；roomObstacles 加上这个符号）就还放那里，样子和以前一样，返回 true；都压着返回 false
  function markSpot(L, mine, target, up, page = S.page, G = S, except = null) {
    const obs = roomObstacles(page, except);
    if (mine) obs.push(mine);
    const clear = (y) => obs.every((o) => L.x + L.w <= o[0] || L.x >= o[2] || y + L.h <= o[1] || y >= o[3]);
    for (const dy of up ? [0, -13, -26] : [0, 13, 26]) {
      const y = L.y + dy * (L.lh / MARK_LH);
      if (y < G.Y0 || boxDist([L.x, y, L.x + L.w, y + L.h], target) === 0) continue;
      if (clear(y)) { L.y = y; return true; }
    }
    return false;
  }
  // 老位置压着东西：那句话另成一条短批注（type note，of 记着是哪个符号的；指着同一处笔迹），照短批注的办法在附近找空白
  // （findRoom：符号连同它批的那块是 A；方向先后：写在上方的删除线、插入符是上、右、下、左，别的是右、下、左、上；找多远、隔多远
  // 和短批注一样），首选老位置；放下后离 A 超过 MARK_LEAD 就用细线连回符号。附近都没有空白：收成小蓝点（和短批注放不下时一样，
  // 那几行字排在小蓝点右下方，浮出来时照它排）。之后小蓝点、点开、被后来的字压到就收、套索跟着走、交给 AI 时的列表都走短批注现成的；
  // 橡皮擦到符号或这句话，两条一起擦（eraseBlue），撤销一起回来
  const MARK_LEAD = 28;
  const UP_COST = { above: 0, right: 40, below: 320, left: 360 };
  function buildMarkNote(mark, say, T, page = S.page, G = S, wrap = wrapText) {
    const k = paperScale(mark), fs = MARK_FS * k, lh = MARK_LH * k;
    const rnd = rng(mark.id + 'say'), sym = mark.sym || mark.box, box = mark.box || sym, A = unionBox(box, sym);
    const lines = wrap(say.text, 320 * k, fs);
    measure.font = `${fs}px ${FONT}`;
    const w = Math.ceil(Math.min(320 * k, Math.max(MARK_MIN_W * k, ...lines.map((l) => measure.measureText(l).width + 4)))), h = lines.length * lh + 4;
    const note = withAuthor({ id: uid(), req: T.req, type: 'note', t: Date.now(), level: T.level, of: mark.id }, T);
    if (mark.blueScale !== undefined) note.blueScale = mark.blueScale;
    if (Array.isArray(mark.on)) note.on = mark.on.slice();
    const spot = findRoom(A, w, h, { sides: say.up ? ['above', 'right', 'below', 'left'] : ['right', 'below', 'left', 'above'], sideCost: say.up ? UP_COST : SIDE_COST,
      gap: NOTE_GAP * k, reach: NOTE_REACH * k, clear: NOTE_CLEAR * k, scale: k, obs: roomObstacles(page), zones: writeOnZones(page), yPref: say.y, xPref: say.x }, G);
    const lay = { x: n1(spot ? spot.x : A[2] + NOTE_GAP * k), y: n1(spot ? spot.y : A[1]), w, h, lines, fs, lh };
    Object.assign(note, { text: say.text, box: box.map(n1), lay, paths: [] });
    if (spot) {
      if (boxDist([lay.x, lay.y, lay.x + w, lay.y + h], A) > MARK_LEAD) note.paths = leaderTo(lay, sym, rnd, k);
    } else {
      note.dot = { at: markDotSpot(mark, note, page, G) || dotSpot(page, G, note), t: Date.now(), why: 'room' };
      lay.x = n1(clamp(note.dot.at[0] + DOT_R * k + 10, G.X0 + 6, Math.max(G.X0 + 6, G.TW - 6 - w)));
      lay.y = n1(Math.max(G.Y0 + 6, note.dot.at[1] + DOT_R * k + 4));
    }
    note.hit = [lay.x - 6, lay.y - 4, lay.x + w + 6, lay.y + h + 4].map(n1);
    return note;
  }

  // 那句话收成的小蓝点放哪：符号右端外侧、符号竖直的中间最好，往四周找离那里最近的一个不压东西（笔迹、别的蓝字，连同这个符号
  // 和它批的那块）的地方，最远横向 160、竖直 120（字写得密时只往右、往下找会跑到一大片字的外面去，离符号太远）。先按连光晕的
  // 大小找；字密得连这个都放不下，再按只算点本身（光晕可以挨着字）找一次；都没有返回 null（照短批注的办法往右、往下找，dotSpot）
  function markDotSpot(mark, except, page = S.page, G = S) {
    const k = paperScale(mark);
    const s = mark.sym || mark.box, all = occupied(except, page);
    for (const [R, pad] of [[(DOT_R + DOT_HALO) * k, 2], [DOT_R * k, 0]]) {
      const cx = s[2] + DOT_GAP * k + R, cy = (s[1] + s[3]) / 2, W = [cx - 160 * k - R - pad, cy - 120 * k - R - pad, cx + 160 * k + R + pad, cy + 120 * k + R + pad];
      const obs = all.filter((o) => o[0] < W[2] && o[2] > W[0] && o[1] < W[3] && o[3] > W[1]);
      const free = (x, y) => x - R >= G.X0 + 2 && x + R <= G.TW - 2 && y - R >= G.Y0 + 2
        && obs.every((o) => x + R + pad <= o[0] || x - R - pad >= o[2] || y + R + pad <= o[1] || y - R - pad >= o[3]);
      let best = null, bd = Infinity;
      for (let dy = -120 * k; dy <= 120 * k; dy += 2 * k) {
        for (let dx = -160 * k; dx <= 160 * k; dx += 2 * k) {
          const d = Math.hypot(dx, dy);
          if (d < bd && free(cx + dx, cy + dy)) { best = [n1(cx + dx), n1(cy + dy)]; bd = d; }
        }
      }
      if (best) return best;
    }
    return null;
  }

  // 符号旁边那句话别压着别的东西（已有的批注、别的符号、我的字）：先试原处，再往下、往上挪半行；都挪不开就放原处
  function freeSpot(L, mine, up, skip) { // up：写在上方的先往上挪；skip：不算这几笔
    const obs = aiRects();
    if (mine) obs.push(mine);
    for (const st of S.page.strokes) if (!st.erasedAt && st.pts.length && !(skip && skip.has(st.id))) obs.push(strokeBox(st));
    const clear = (y) => obs.every((o) => L.x + L.w <= o[0] || L.x >= o[2] || y + L.h <= o[1] || y >= o[3]);
    for (const dy of up ? [0, -13, -26, -39, 13, -52] : [0, 13, 26, 39, -13, 52, -26, 65, 78]) {
      if (clear(L.y + dy)) { L.y += dy; return; }
    }
  }

  function jitter(line, seed) {
    const r = rng(seed);
    return Array.from(line).map(() => ((r() - 0.5) * 5).toFixed(1)).join(' ');
  }

  // family：按哪种字体量宽（默认手写体；「AI 读到了什么」的小灰字是印刷体）
  function wrapText(text, maxW, fs, family = FONT) {
    const out = [];
    for (const para of String(text).split(/\r?\n/)) {
      if (!para.trim()) { if (out.length && out[out.length - 1] !== '') out.push(''); continue; }
      out.push.apply(out, wrapLine(para, maxW, fs, family));
    }
    while (out.length && out[out.length - 1] === '') out.pop();
    return out.length ? out : [''];
  }

  const noHead = /^[，。、；：？！”’」』》）】〉〕］｝,.;:?!\])}\p{M}]$/u;
  // Unicode 兼容分解标为 <super> 或 <sub> 的字符。JS 不能直接查分解标签，范围与服务端的 Unicode 15.1 一致。
  const raisedOrLowered = /[ª²³¹ºʰ-ʸˠ-ˤჼᴬ-ᴮᴰ-ᴺᴼ-ᵍᵏ-ᵪᵸᶛ-ᶿ⁰ⁱ⁴-₎ₐ-ₜ℠™ⱼⱽⵯ㆒-㆟ꚜꚝꝰꟲ-ꟴꟸꟹꭜ-ꭟꭩ\u{10781}-\u{10785}\u{10787}-\u{107b0}\u{107b2}-\u{107ba}\u{1e030}-\u{1e06d}\u{1f16a}-\u{1f16c}]/u;
  const noTail = /[“‘「『《（【〈〔［｛([{]$/u;
  const wordChar = /^[A-Za-z0-9.,'+\-*/^=_()[\]]$/u;

  function wrapLine(text, maxW, fs, family = FONT) {
    measure.font = `${fs}px ${family}`;
    const atoms = [];
    for (const ch of text) {
      const last = atoms.length - 1;
      if (last >= 0 && (noHead.test(ch) || raisedOrLowered.test(ch) || noTail.test(atoms[last]))) atoms[last] += ch;
      else atoms.push(ch);
    }
    const lines = [];
    let line = '';
    const add = (piece) => {
      if (line && measure.measureText(line + piece).width > maxW) { lines.push(line); line = ''; }
      line += piece;
    };
    for (let i = 0; i < atoms.length;) {
      let end = i + 1;
      // 英数串优先整串移动。超过整行时只在可分开的字之间断，哪怕一个字就比整行宽也能往前走。
      while (end < atoms.length && wordChar.test(atoms[end - 1].slice(-1)) && wordChar.test(atoms[end][0])) end++;
      const word = atoms.slice(i, end).join('');
      if (end > i + 1 && measure.measureText(word).width > maxW) {
        for (; i < end; i++) add(atoms[i]);
      } else { add(word); i = end; }
    }
    if (line) lines.push(line);
    return lines.length ? lines : [''];
  }

  // ------------------------------------------------------------ 回放书写过程

  function replay() {
    if (!S.page) return;
    lassoOff(); // 回放时不留着套索的虚线框
    const strokes = S.page.strokes.filter((s) => s.pts.length).slice().sort((a, b) => a.t0 - b.t0);
    if (!strokes.length) { toast('这一页还没写字'); return; }
    const SPEED = 2, CAP = 450, ev = [];
    for (const s of strokes) {
      ev.push({ t: s.t0, kind: 'draw', s });
      if (s.erasedAt) ev.push({ t: s.erasedAt, kind: 'erase', s });
    }
    ev.sort((a, b) => a.t - b.t);
    let v = 0, lastReal = ev[0].t;
    for (const e of ev) {
      v += Math.min(Math.max(0, e.t - lastReal) / SPEED, CAP);
      e.v = v;
      if (e.kind === 'draw') { v += (strokeT1(e.s) - e.s.t0) / SPEED; lastReal = strokeT1(e.s); } else lastReal = e.t;
    }
    S.replay = { ev, next: 0, active: [], shown: [], start: performance.now(), SPEED };
    closeCard();
    for (const root of aiRoots) root.style.display = 'none';
    texLayer.style.display = 'none';
    drawInk();
    toast('正在回放（2 倍速），点一下停止', 2500);
    requestAnimationFrame(replayFrame);
  }

  // 一帧：写到一半的几笔每帧整笔重画在上面那层（drawLive，笔尖处不收尖）；写完的那一刻画到墨迹层上，收笔这时才尖，和平时抬笔一样
  function replayFrame(now) {
    const R = S.replay;
    if (!R) return;
    const t = now - R.start, ctx = cvInk.getContext('2d');
    setT(ctx);
    let redraw = false;
    while (R.next < R.ev.length && R.ev[R.next].v <= t) {
      const e = R.ev[R.next++];
      if (e.kind === 'draw') { const a = { s: e.s, v: e.v, done: 1 }; R.active.push(a); R.shown.push(a); } else {
        R.shown = R.shown.filter((a) => a.s !== e.s);
        R.active = R.active.filter((a) => a.s !== e.s);
        redraw = true;
      }
    }
    const finished = [];
    for (const a of R.active) {
      const target = (t - a.v) * R.SPEED, p = a.s.pts;
      let n = a.done;
      while (n < p.length && p[n][3] <= target) n++;
      a.done = Math.max(a.done, n);
      if (a.done >= p.length) finished.push(a);
    }
    R.active = R.active.filter((a) => a.done < a.s.pts.length);
    if (redraw) drawInk(); // 擦掉了一笔：写完的那些重画（drawInk 回放时只画写完的）
    else for (const a of finished) drawStroke(ctx, a.s, inkOf(a.s));
    drawLive();
    if (R.next >= R.ev.length && !R.active.length) { setTimeout(stopReplay, 700); return; }
    requestAnimationFrame(replayFrame);
  }

  function stopReplay() {
    if (!S.replay) return;
    S.replay = null;
    for (const root of aiRoots) root.style.display = '';
    texLayer.style.display = '';
    drawInk();
    drawLive();
  }

  // ------------------------------------------------------------ 本子、页面、保存

  const pageKey = () => (S.nb ? S.nb.id + '#' + S.idx : '');

  // 页的键（2026-11-17 用户定「存页按页的键，不按页码」）：每份页面数据记着它是哪一页（从电脑上取来时服务在回话头 X-Page-Key 里说的），
  // 存的时候按这个键存——两台设备同时开着同一本，另一台插了页、删了页、挪了页而这台还没刷新，这台的字照样存到它原来那一页上
  const pageKeys = new WeakMap(); // 页面数据 → 页的键
  const keyAt = (nb, i) => { const p = nb && nb.pageInfo && nb.pageInfo[i]; return p && p.key ? String(p.key) : ''; };
  const curKey = () => (S.page && pageKeys.get(S.page)) || keyAt(S.nb, S.idx); // 眼前这一页的键
  // 第 i 页手上那一份的键：当前页、连续阅读取来的相邻页按它们自己记着的；都不在手上就按本子信息
  function keyOfIndex(i) {
    const pg = i === S.idx ? S.page : (S.flowCache.get(i) || {}).page;
    return (pg && pageKeys.get(pg)) || keyAt(S.nb, i);
  }
  // 书原地更新过几次（gen；2026-11-17 用户定「书更新时页的键重新编号」）：书一更新，原文件那些页的键按新页码重排（p0001 → p0002）。
  // 每份书页的数据还记着取它时这本书更新过几次（服务在回话头 X-Page-Gen 里说的），存页、取回答时和键一起带回去：书在那之后更新过，
  // 服务按新旧页对照把键换成新版里的再存，不存到别的页上；换不过来的（那一页在新版里没了）不写进本子、另存在电脑上
  const pageGens = new WeakMap(); // 页面数据 → 取它时这本书更新过几次（书页才有）
  const nbGen = (nb) => (nb && typeof nb.gen === 'number' ? nb.gen : undefined);
  // 和 curKey、keyOfIndex 配对：键是那份页面数据自己记着的，gen 也按它记着的；键是按本子信息找的，gen 也按本子信息
  const curGen = () => (S.page && pageKeys.get(S.page) ? pageGens.get(S.page) : nbGen(S.nb));
  function genOfIndex(i) {
    const pg = i === S.idx ? S.page : (S.flowCache.get(i) || {}).page;
    return pg && pageKeys.get(pg) ? pageGens.get(pg) : nbGen(S.nb);
  }
  // 存盘队列里的一项按「本子#页的键」排（页码会因别处插页、删页、挪页而变，键不变）；没有键的按页码。
  // 书页的键后面再带 gen：书更新以前的 p0001 和更新以后的 p0001 不是同一页，不排成同一项
  const jobKey = (nbId, key, i, gen) => nbId + '#' + (key ? key + (typeof gen === 'number' ? '~' + gen : '') : '@' + i);

  // 从电脑上取第 i 页：页面数据，记下它的键（书页还有 gen）。取来的那一页和本子信息里第 i 页不是同一页、或书在这本信息以后更新过：
  // 这台手上的页序过时了，换成新的（syncOrder）
  async function fetchPage(nb, i) {
    const r = await api(`/api/page?nb=${encodeURIComponent(nb.id)}&i=${i}`);
    const data = await r.json(), page = normalizePage(data), key = r.headers.get('X-Page-Key') || '', g = r.headers.get('X-Page-Gen');
    if (key && !r.headers.get('X-Ink-Local')) carryFetched(nb.id, key, g, data); // 带着的本子：取来的这一页存进平板上那份（阶段 2b）
    if (key) {
      pageKeys.set(page, key);
      if (g !== null && /^\d+$/.test(g)) pageGens.set(page, Number(g));
      if ((keyAt(nb, i) && key !== keyAt(nb, i)) || (pageGens.has(page) && nbGen(nb) !== undefined && pageGens.get(page) !== nbGen(nb))) staleOrder(nb.id);
    }
    return page;
  }

  function normalizePage(p) {
    p = p && typeof p === 'object' ? p : {};
    return {
      v: 1,
      strokes: Array.isArray(p.strokes) ? p.strokes.filter((s) => s && Array.isArray(s.pts)) : [],
      ai: Array.isArray(p.ai) ? p.ai : [],
      reads: Array.isArray(p.reads) ? p.reads : [],
      h: typeof p.h === 'number' ? p.h : 0,
      lastSent: typeof p.lastSent === 'number' ? p.lastSent : 0,
      xw: typeof p.xw === 'number' ? p.xw : 0,
      ox: typeof p.ox === 'number' ? p.ox : 0,
      oy: typeof p.oy === 'number' ? p.oy : 0,
      mg: p.mg === true,
      rot: [90, 180, 270].includes(p.rot) ? p.rot : 0,
      judged: Array.isArray(p.judged) ? p.judged : [], // 以前「文档更新后收起、挪动旧批注」留下的记录：页面不再用、不画、不发给 AI，载入时留着、保存时原样写回（迁移脚本 tools/migrate_cards.py 也不动它；这两处不能删，删了平板一存这页就把它丢了）
      rev: typeof p.rev === 'number' ? p.rev : 0, // 服务端的版本号：存的时候带上，别处改过就不覆盖
    };
  }

  function serializePage(page = S.page) {
    return {
      v: 1,
      strokes: page.strokes.map((s) => {
        const o = { id: s.id, t0: s.t0, w: s.w, pts: s.pts };
        if (s.vw) o.vw = s.vw;
        if (s.c) o.c = s.c;
        if (s.erasedAt) o.erasedAt = s.erasedAt;
        if (s.faded) o.faded = true;
        return o;
      }),
      ai: page.ai,
      reads: page.reads,
      h: page.h || undefined,
      lastSent: page.lastSent || undefined,
      xw: page.xw || undefined,
      ox: page.ox || undefined,
      oy: page.oy || undefined,
      mg: page.mg || undefined,
      rot: page.rot || undefined,
      judged: page.judged.length ? page.judged : undefined,
      rev: page.rev || 0,
    };
  }

  // 什么时候存（2026-12-14 修存盘丢字 F3，用户：「应该优先保证写字过程流畅」）：停笔 1.2 秒存一次；连着写不停笔时，
  // 离第一处没存的改动满 SAVE_MAX_WAIT 就在这一次抬笔时存（暂定 5 秒）。拼存盘内容、写平板都只在抬笔的空当做，笔落着（一笔写到一半、
  // 擦到一半、套索画到一半）时往后挪，不在一笔中间打断。S.saveMaxWait 只给测试和量用时改
  const SAVE_MAX_WAIT = 5000, SAVE_GAP = 300;
  // 笔落着：抬笔事件偶尔会丢（落笔那里有说明），笔已经 INK_IDLE 没动就不算，前面写完的照常存（独立审查查到的）
  const INK_IDLE = 2000;
  const inkBusy = () => Boolean(S.cur || S.erasing || lassoBusy()) && Date.now() - (S.inkAt || 0) < INK_IDLE;
  function saveTick() {
    if (inkBusy()) { S.saveTimer = setTimeout(saveTick, 150); return; }
    flushSave();
  }
  // 这一页现在存不上（断网、要访问码、上次存盘失败在重试、一份存盘挂了两秒还没回话）：这时写的每一笔抬笔就留到平板上，不等停笔。
  // 平时连着、存得上的时候照旧不往平板上写（《产品定义》〔431〕）
  function saveStuck() {
    return !S.online || !$('#locked').hidden || S.saveState === '保存失败，稍后重试'
      || (pendingSaves.size > 0 && S.saveTryAt > 0 && Date.now() - S.saveTryAt > 2000);
  }
  // 留到平板上要拼一份整页、写两处（一页 2000 笔时这台电脑上约 20 毫秒，CPU 放慢 4 倍约 100 毫秒，量的数在交付页）：
  // 抬笔后停 KEEP_IDLE 才留，紧接着落下一笔就往后挪，不让下一笔一落下就卡；连着写不停时最多隔 KEEP_MAX 留一次
  const KEEP_IDLE = 300, KEEP_MAX = 2000;
  function keepTick() {
    if (inkBusy()) { S.keepTimer = setTimeout(keepTick, 150); return; }
    S.keepAt = 0;
    queueSave(); // 断网时它自己留到平板上（留底和带着的本子的那份）
    keepPending(); // 别的存不上的情形：排着的都留一份（同一份已经留过的不重写）
    // 排进了队、还没存上：和 flushSave 一样记下从什么时候起没存上（不然排进队到下一次去存之间，看着像全存上了）
    if (pendingSaves.size && !S.saveTryAt) S.saveTryAt = Date.now();
  }
  // 一些活（存上以后写平板上的镜像）放到笔抬起来的时候做，不在一笔中间做
  function afterInk(fn) {
    if (inkBusy()) { setTimeout(() => afterInk(fn), 150); return; }
    fn();
  }
  // 刚发现存不上（断网、要访问码）：手上没存的这就排进队、留到平板上，不等下一次停笔或存盘失败。
  // 发现之前那 1.2 秒里写的一笔，接着离开页面就丢了（测试加速那一批查到的）
  function keepNow() {
    if (!S.cfg) return;
    clearTimeout(S.keepTimer);
    keepTick();
  }

  function markDirty() {
    S.dirty = true;
    if (!S.dirtyAt) S.dirtyAt = Date.now();
    updateStatus('未保存');
    clearTimeout(S.saveTimer);
    const max = typeof S.saveMaxWait === 'number' ? S.saveMaxWait : SAVE_MAX_WAIT;
    // 满了最长等待：抬笔停 SAVE_GAP 再存，一笔接一笔（抬笔不到这么久就落下一笔）时不在两笔之间的空当存——量到 CPU 放慢 4 倍时，
    // 抬笔那一下就存，30 毫秒后落下的下一笔要晚 50～78 毫秒才落上。这样又连着写满 SAVE_MAX_WAIT，抬笔就存（暂定）
    const since = Date.now() - S.dirtyAt;
    S.saveTimer = setTimeout(saveTick, since >= max + SAVE_MAX_WAIT ? 0 : since >= max ? SAVE_GAP : 1200);
    if (saveStuck()) {
      if (!S.keepAt) S.keepAt = Date.now();
      clearTimeout(S.keepTimer);
      S.keepTimer = setTimeout(keepTick, Date.now() - S.keepAt >= KEEP_MAX ? 0 : KEEP_IDLE);
    }
  }

  // 待保存的页面按「本子#页的键」排队（jobKey）；保存失败的留在队里，翻页后也会继续重试。
  // 每一项：{nb, i（排队时的页码，只给旧服务看）, key（页的键，按它存）, gen（书页：取这一页时这本书更新过几次）, body, page}
  const pendingSaves = new Map();

  // 打开一页时它在存盘队列里还有没存上的：显示的就是队里那一份的页面数据（2026-12-14 修存盘丢字 F4）。
  // 有页面数据（这次打开页面以后写的）就用它本身，没有（重开后补存的、或别处排的）才按存盘内容新建一份并记回这一项：
  // 存上以后的版本号、服务合进来的蓝字都落在屏幕上这一份上（原来落在看不见的旧对象上，之后再写会带着旧版本号去存）
  // 换版重开时换到新版下排的（job.view，见 rehomeSaves）：显示、接着写按新版的键和 gen，存的时候照旧带原来的
  function pageFromQueue(job) {
    const page = job.page || normalizePage(JSON.parse(job.body)), v = job.view || job;
    if (v.key) pageKeys.set(page, v.key);
    if (typeof v.gen === 'number') pageGens.set(page, v.gen);
    job.page = page;
    return page;
  }

  // 正常存盘不写平板。只记真正留过的快照：旧请求回话时不能删掉新写的字。
  let unsavedDb = null;
  const keptHere = new Map();
  const replaying = new Set();
  let recoveredPages = 0, recoveryTold = false;

  function unsavedRequest(req) {
    return new Promise((resolve, reject) => {
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  function disableUnsaved() {
    try { if (unsavedDb) unsavedDb.close(); } catch (e) { /* 存储已经不可用 */ }
    unsavedDb = null;
    keptHere.clear();
    updateStatus();
  }

  async function unsavedTransaction(mode, work) {
    if (!unsavedDb) return;
    try {
      const tx = unsavedDb.transaction('pages', mode);
      const done = new Promise((resolve, reject) => {
        tx.oncomplete = resolve;
        tx.onerror = tx.onabort = () => reject(tx.error);
      });
      const [result] = await Promise.all([work(tx.objectStore('pages')), done]);
      return result;
    } catch (e) { disableUnsaved(); }
  }

  function changeKept(row, remove, knownKey) {
    const key = jobKey(row.nb, row.key, row.i, row.gen);
    return unsavedTransaction('readwrite', async (pages) => {
      // 同一地址换过数据，两本草稿本连页键也可能一样。原键已被另一份数据占着时，两份分开留。
      let slot = knownKey;
      if (slot === undefined) {
        const otherSlot = row.dataId + '\0' + key;
        const base = await unsavedRequest(pages.get(key));
        if (base) slot = base.dataId === row.dataId ? key : otherSlot;
        else slot = (await unsavedRequest(pages.getKey(otherSlot))) || key; // 原键的那份可能已补存，留在另一处的仍沿用原位
      }
      if (!remove) { await unsavedRequest(pages.put(row, slot)); return; }
      // 用户正在答卡片、或另一标签页也在写时，只丢掉原来看到的那份。
      const old = await unsavedRequest(pages.get(slot));
      if (old && old.dataId === row.dataId && old.at === row.at && old.body === row.body) await unsavedRequest(pages.delete(slot));
    });
  }

  function keepUnsaved(key, job) {
    if (!unsavedDb || !job || keptHere.get(key)?.body === job.body) return;
    const { nb, i, gen, body } = job;
    const row = { dataId: S.cfg.dataId, nb, i, key: job.key, gen, body, at: Date.now() };
    keptHere.set(key, row);
    changeKept(row, false);
  }

  function keepPending() {
    for (const [key, job] of pendingSaves) keepUnsaved(key, job);
  }

  function finishQueued(key, job, saved, cleanup) {
    if (job.recovered && saved) recoveredPages++;
    if (pendingSaves.get(key) !== job) return;
    pendingSaves.delete(key);
    const row = keptHere.get(key);
    if (row) {
      keptHere.delete(key);
      const removing = changeKept(row, true);
      if (job.recovered) cleanup.push(removing);
    }
  }

  // 补存、冲突和另一份数据都可能在打开时提示，等上一句收起再显示。
  function unsavedToast(...args) {
    if ($('#toast').hidden) toast(...args);
    else setTimeout(() => unsavedToast(...args), 250);
  }

  function tellRecovered() {
    if (!recoveredPages || recoveryTold) return;
    recoveryTold = true;
    unsavedToast(`上次有 ${recoveredPages} 页的字没存上，已经补存了`, 6000);
  }

  function offerDiscard(rows) {
    const n = rows.length;
    unsavedToast(`这台平板上留着 ${n} 页在另一份草稿纸数据上写的字`, 12000, '丢掉', async () => {
      if (await askLocal({ yes: '丢掉', no: '留着', text: `丢掉这 ${n} 页没存上的字？丢掉后找不回来。` })) {
        for (const [slot, row] of rows) await changeKept(row, true, slot);
      } else offerDiscard(rows);
    });
  }

  async function restoreUnsaved() {
    if (!S.cfg.dataId) return;
    let timer, opening = true;
    // 有的浏览器开库或读库也会挂住，首次打开的八秒把这些时间一起算进去。
    const deadline = new Promise((resolve) => { timer = setTimeout(resolve, 8000); });
    try {
      const req = indexedDB.open('inkthink-unsaved', 1);
      const opened = new Promise((resolve, reject) => {
        req.onupgradeneeded = () => {
          try { req.result.createObjectStore('pages'); } catch (e) { reject(e); }
        };
        req.onblocked = req.onerror = reject;
        req.onsuccess = () => {
          try {
            if (opening) resolve(req.result);
            else req.result.close();
          } catch (e) { reject(e); }
        };
      });
      unsavedDb = await Promise.race([opened, deadline]);
      if (!unsavedDb) return;
      unsavedDb.onversionchange = disableUnsaved;
      const loading = unsavedTransaction('readonly', async (pages) => {
        const [keys, values] = await Promise.all([unsavedRequest(pages.getAllKeys()), unsavedRequest(pages.getAll())]);
        return keys.map((k, i) => [k, values[i]]);
      });
      const rows = await Promise.race([loading, deadline]);
      if (!rows) { disableUnsaved(); return; }
      const foreign = [];
      for (const [slot, row] of rows) {
        if (row.dataId !== S.cfg.dataId) { foreign.push([slot, row]); continue; }
        const key = jobKey(row.nb, row.key, row.i, row.gen);
        keptHere.set(key, row);
        pendingSaves.set(key, { ...row, page: null, recovered: true });
      }
      if (pendingSaves.size) {
        await Promise.race([flushSave(), deadline]);
        tellRecovered();
      }
      if (foreign.length) offerDiscard(foreign);
    } catch (e) { disableUnsaved(); }
    finally { opening = false; clearTimeout(timer); }
  }

  function leavingSave() {
    queueSave();
    keepPending();
    flushSave(undefined, true); // 页面要被切走：前一份还在路上也照发，等不了它回话（先后由服务按存盘序号认）
  }

  // 这一页有改动：排进保存队列（同步，换页前调用）
  function queueSave() {
    if (S.dirty && S.page && S.nb) {
      const key = curKey(), gen = curGen();
      const k = jobKey(S.nb.id, key, S.idx, gen);
      const job = { nb: S.nb.id, i: S.idx, key, gen, body: JSON.stringify(serializePage()), page: S.page, mg0: mergeGen.get(S.page) || 0, seq: ++saveSeq };
      pendingSaves.set(k, job);
      if (!S.online) { keepUnsaved(k, job); carryWrote(job); } // 带着的本子：平板上那份也跟着变，重开还看得到（阶段 2b）
      S.dirty = false;
      S.dirtyAt = 0;
    }
  }

  // 同一页同时只有一份存盘在路上（2026-12-14 修存盘丢字 F1、D）：键 → 那一份的 Promise（回话或出错后了结）。
  // 后来的 flushSave 等它了结，再发队里最新的那份；两份同时在路上时旧的可能后到、整页盖掉新的
  const saveFlight = new Map();
  // 存盘序号：每拼一份存盘加一，随请求带给服务（地址参数 seq），同一份重试用同一个号。服务据此认出同一台先发出、后到的旧份，不写它
  let saveSeq = 0;
  const SAVE_FLIGHT_WAIT = 5000; // 暂定

  // urgent：页面要被切走（leavingSave），前一份还在路上也不等，照发
  async function flushSave(reportNb, urgent) {
    clearTimeout(S.saveTimer);
    queueSave();
    let failed = false, stale = '', saveError;
    const cleanup = [];
    const keepTimer = pendingSaves.size ? setTimeout(keepPending, 2000) : null;
    if (pendingSaves.size && !S.saveTryAt) S.saveTryAt = Date.now(); // 从这时起一直没存上（电脑睡了、网断了时请求会挂很久）：见 troubleText
    for (const key of Array.from(pendingSaves.keys())) {
      if (replaying.has(key)) { failed = true; continue; }
      // 这一页前一份还在路上：等它了结（期间队里这一页可能换成了更新的一份、或已经存上），再发队里这时的那份
      // 前一份一直不回话（连接死了、请求挂住）时最多等 SAVE_FLIGHT_WAIT，过了照发：先后由服务按存盘序号认，翻页、交 AI 也不被它一直挡住
      const waitFrom = Date.now();
      while (!urgent && saveFlight.has(key) && Date.now() - waitFrom < SAVE_FLIGHT_WAIT) {
        await Promise.race([saveFlight.get(key), new Promise((r) => setTimeout(r, SAVE_FLIGHT_WAIT - (Date.now() - waitFrom)))]);
      }
      const job = pendingSaves.get(key);
      if (!job) continue;
      // 等满了、在路上的还是队里这同一份：不再发一遍（慢网时一份份叠着传，独立审查第二轮查到的）；它回了话自己了结，没回就稍后再看
      if (!urgent && saveFlight.get(key)?.job === job) { failed = true; continue; }
      if (replaying.has(key)) { failed = true; continue; }
      // 离线新建的页、本子还没建到电脑上（临时键绝不发出去），或离线副本开着、已经知道连不上：不去碰网络，留在平板上（阶段 2b）
      if (isTempJob(job) || offlineNow()) { failed = true; keepUnsaved(key, job); continue; }
      // 首次打开已经等够八秒后可以接着写；同一页的新请求要等旧的补存回来，以免旧字后到。
      if (job.recovered) replaying.add(key);
      let settle;
      const flight = new Promise((resolve) => { settle = resolve; });
      flight.job = job;
      saveFlight.set(key, flight);
      try {
        const q = (job.key ? '&key=' + encodeURIComponent(job.key) + (typeof job.gen === 'number' ? '&gen=' + job.gen : '') : '') + (job.seq ? '&seq=' + job.seq : '');
        const r = await api(`/api/page?nb=${encodeURIComponent(job.nb)}&i=${job.i}${q}`, {
          method: 'PUT', body: job.body, headers: { 'Content-Type': 'application/json' }, keepalive: job.body.length < 60000,
        });
        let d = {};
        // 版本号只往大里回写：同一页两份的回话先后也可能乱
        try { d = await r.json(); if (job.page && typeof d.rev === 'number' && d.rev > (job.page.rev || 0)) job.page.rev = d.rev; } catch (e) { /* 旧服务 */ }
        // stale：这是先发出的旧份、后到了，服务没写它（更新的那份已经存过）：不回写版本号、不写平板镜像、不算存上。
        // 队里这一页却还是这一份（同一页排成了两个键，比如书原地更新、改了名）：电脑上已经有这台后来存的那份，不拿这份旧的去盖它；
        // 手上还有这一页就照手上的重拼一份再存（不丢东西），没有就算办完了（独立审查查到的）
        if (d.stale && pendingSaves.get(key) === job) { if (job.page) saveAgain(key, job); else finishQueued(key, job, false, cleanup); continue; }
        const both = !d.stale && d.merged && d.page && typeof d.page === 'object' ? d.page : null; // 两边各加了东西、服务合在一起存了（阶段 3）
        if (both) absorbMerged(key, job, both);
        // 合之前拼的那份（和合并那次存盘同时在路上）后到、直接覆盖了合好的：照手上这份再存一次，别处的蓝字不丢
        else if (job.page && !d.stale && !d.deleted && !d.unchanged && (mergeGen.get(job.page) || 0) > (job.mg0 || 0) && (!pendingSaves.has(key) || pendingSaves.get(key) === job)) saveAgain(key, job);
        finishQueued(key, job, !d.stale && !d.deleted && !d.unchanged, cleanup); // unchanged：电脑上已经是这一份了（上次其实存上了），不算补存
        // 带着的本子：存上的那份连新版本号记进平板（阶段 2b）。队里这一页已经有更新的一份（这一份在路上时又写了字、或合好后重排了）时不写：
        // 那样会拿这份旧的盖掉平板上更新的（修存盘丢字 D）；更新的那份存上时自己会写
        // 写镜像要整页拼一次、写一次（大页时几十毫秒）：放到笔抬起来时做（修存盘丢字 F3，量到回话落在一笔中间时这一笔会卡），到时队里又有了更新的一份就不写
        if (!d.stale && !d.deleted && typeof d.rev === 'number' && !pendingSaves.has(key)) {
          const wrote = both ? Object.assign({}, job, { body: JSON.stringify(both) }) : job, rev = d.rev, savedKey = typeof d.key === 'string' ? d.key : '';
          afterInk(() => { if (!pendingSaves.has(key)) carryWrote(wrote, rev, savedKey); });
        }
        // 书页：服务说了实际存到的键和这本现在更新过几次（书在这一页取来以后更新过，键换成了新版里的）。这份页面数据记下新的，之后按新的存
        const k = typeof d.key === 'string' && d.key ? d.key : job.key;
        if (job.page && k && typeof d.gen === 'number') { pageKeys.set(job.page, k); pageGens.set(job.page, d.gen); }
        // 服务按键存的：那一页在别处删除了（字存进了删除的那一页），或它现在的页码和这台手上的不一样——页序在别处改过了，
        // 或这本书在这台手上的本子信息以后原地更新过
        const newer = typeof d.gen === 'number' && nbGen(S.nb) !== undefined && d.gen !== nbGen(S.nb);
        if (d.deleted) { onPageGone(job, ''); stale = job.nb; } else if (typeof d.at === 'number' && S.nb && S.nb.id === job.nb && (d.at !== indexOfKey(k) || newer)) stale = job.nb;
      } catch (e) {
        if (job.nb === reportNb) saveError = e; // 存到平板时，不能把电脑上的旧字当成刚存好的那一份
        if (e.status === 409) { // 这一页在别的设备上改过了：服务端已把这份另存，这边换成那边的版本
          if (job.recovered && job.page && job.page === S.page) queueSave();
          finishQueued(key, job, false, cleanup);
          onConflict(job, e.message);
        } else if (e.status === 410 && e.data && e.data.pageGone) { // 这一页已经不在这本里了（删除的页里也没有）：服务没写进本子，另存在电脑上
          finishQueued(key, job, false, cleanup);
          onPageGone(job, e.message);
          stale = job.nb;
        } else {
          failed = true;
          keepUnsaved(key, pendingSaves.get(key));
        }
      } finally {
        if (job.recovered) replaying.delete(key);
        if (saveFlight.get(key) === flight) saveFlight.delete(key);
        settle();
      }
    }
    if (!pendingSaves.size) clearTimeout(keepTimer);
    if (stale) staleOrder(stale);
    if (failed) {
      updateStatus('保存失败，稍后重试');
      S.saveTimer = setTimeout(saveTick, 5000);
    } else {
      if (!pendingSaves.size) S.saveTryAt = 0;
      updateStatus(S.dirty ? '未保存' : '已保存');
    }
    if (cleanup.length) await Promise.all(cleanup); // 重新打开时，等留底的删除事务落定再结束补存
    tellRecovered();
    return saveError;
  }

  // 存页时服务说「两边各加了东西，合在一起存了」（2026-12-13 第四步第一批阶段 3）：别处落下的蓝字、读法、看全文记下的去向
  // 收进手上这份（m 是服务合好的整页）。这次发出以后又写的字还在手上，不动。之后又排着的、甚至已经发出去的那一份是合之前拼的，
  // 带着旧版本号、又是这台写的，服务会直接拿它覆盖，别处的蓝字就丢了：所以照手上这份（合好的加上后来写的）重新排一份，接着存
  function absorbMerged(key, job, m) {
    const page = job.page;
    if (!page) return; // 补存的那份没显示过（重开后还没翻到）：之后打开时从电脑取，就是合好的
    const mine = new Map(page.ai.map((a) => [a && a.id, a]));
    let added = 0;
    for (const a of Array.isArray(m.ai) ? m.ai : []) {
      if (!a || !a.id) continue;
      const have = mine.get(a.id);
      if (!have) { page.ai.push(a); added++; } else if (a.moved && !have.moved) { have.moved = a.moved; delete have.spread; }
    }
    if (Array.isArray(m.reads)) {
      let sent = null;
      try { sent = JSON.stringify(JSON.parse(job.body).reads || []); } catch (e) { /* 拼不出：按条补 */ }
      if (sent !== null && JSON.stringify(page.reads) === sent) page.reads = m.reads;
      else {
        const seen = new Set(page.reads.map((r) => JSON.stringify(r)));
        for (const r of m.reads) if (!seen.has(JSON.stringify(r))) page.reads.push(r);
      }
    }
    const here = page === S.page;
    if (m.mg === true && !page.mg) { if (here) ensureMargin(); else page.mg = true; }
    if (typeof m.h === 'number' && m.h > (page.h || 0)) {
      page.h = m.h;
      if (here) { S.storedH = Math.max(S.storedH || 0, m.h); S.pageH = Math.max(S.pageH, m.h); }
    }
    if (typeof m.lastSent === 'number' && m.lastSent > (page.lastSent || 0)) page.lastSent = m.lastSent;
    mergeGen.set(page, (mergeGen.get(page) || 0) + 1);
    saveAgain(key, job);
    if (here) renderAI();
    redrawAll();
    if (added) (job.recovered ? unsavedToast : toast)('这一页在别处有了新的蓝字，已和你新写的合在一起', 5000);
  }

  // 合过几次（页面数据 → 次数）：存盘队列里每一份记着拼它时是第几次（mg0），回话到了据此认出合之前拼的
  const mergeGen = new WeakMap();
  function saveAgain(key, job) {
    const page = job.page;
    const again = { nb: job.nb, i: job.i, key: job.key, gen: job.gen, body: JSON.stringify(serializePage(page)), page, mg0: mergeGen.get(page) || 0, seq: ++saveSeq };
    if (job.view) again.view = job.view;
    pendingSaves.set(key, again);
    if (keptHere.has(key)) keepUnsaved(key, again);
    clearTimeout(S.saveTimer);
    S.saveTimer = setTimeout(saveTick, 300);
  }

  // 只有能在平板上留字时才换提示，无痕模式、空间不够或旧服务仍提醒别刷新。
  function troubleText() {
    if (!S.cfg) return S.bootWait ? '连不上电脑' : ''; // 还没连上过：打开时的提示另有；开过「出门也能用」的在等电脑时说连不上（见 init）
    const unsaved = S.dirty || pendingSaves.size > 0;
    if (!S.online) {
      if (!unsaved) return '连不上电脑';
      return unsavedDb ? '连不上电脑：新写的字先留在这台平板上，连上后自动补存' : '连不上电脑：新写的字还没存上，先别刷新这一页';
    }
    const stuck = pendingSaves.size > 0 && S.saveTryAt && Date.now() - S.saveTryAt > 8000;
    if (S.saveState !== '保存失败，稍后重试' && !stuck) return '';
    return unsavedDb ? '新写的字还没存上，正在重试；已先留在这台平板上' : '新写的字还没存上，正在重试；先别刷新这一页';
  }

  // 存的时候发现这一页在别的设备上改过了：相邻页的缓存丢掉，当前页重新载入那边的版本。
  // 哪一页按页面数据本身认（或它的键），不按排队时的页码：排队之后页序可能在别处改过、这台已经换成了新的页序
  function onConflict(job, msg) {
    parkClashed(job); // 离线时排着要发这一页的：先停住
    if (S.nb && S.nb.id === job.nb) {
      for (const [i, e] of Array.from(S.flowCache)) {
        if (e.page !== job.page && !(job.key && pageKeys.get(e.page) === job.key)) continue;
        if (e.url) URL.revokeObjectURL(e.url);
        S.flowCache.delete(i);
        if (S.undos) S.undos.delete(job.nb + '#' + i);
      }
      if (job.page && job.page === S.page) {
        if (S.undos) S.undos.delete(pageKey());
        S.dirty = false;
        S.dirtyAt = 0;
        S.undo = [];
        setTimeout(() => reopenPage(job.key), 0);
      }
    }
    (job.recovered ? unsavedToast : toast)(msg + '（已换成那边的版本）', 9000);
  }

  // 重新载入眼前这一页（存的时候发现它在别的设备上改过了）：按它的键找——先取一次这本现在的样子，页序在别处改过就换上，
  // 再翻到这一页现在的页码（不按旧页码取，免得取来的是别的页）；它已经不在了就翻到原来位置上的那一页
  async function reopenPage(key) {
    const nb = S.nb;
    if (!nb) return;
    let info = null;
    try { info = await (await api('/api/notebook?nb=' + encodeURIComponent(nb.id))).json(); } catch (e) { /* 取不到：照旧按页码 */ }
    if (S.nb !== nb) return;
    if (info && (info.pageInfo || []).map((p) => p.key).join() !== (nb.pageInfo || []).map((p) => p.key).join()) {
      remapOrder(info); // S.idx 跟着这一页的键走
      S.thumbVer = Date.now();
    }
    const j = key ? indexOfKey(key) : -1;
    S.page = null; // 手上这份是没存上的旧版本：不留作相邻页
    await openPage(j >= 0 ? j : clamp(S.idx, 0, S.nb.pages - 1));
  }

  // 第几页是这个键（这台手上的页序；没有是 -1）
  function indexOfKey(key) {
    return key && S.nb && S.nb.pageInfo ? S.nb.pageInfo.findIndex((p) => p && String(p.key) === key) : -1;
  }

  // 存的时候发现那一页已经不在页序里了。msg 空：在别处删除了，服务把字存进了删除的那一页（还原后都在）；
  // msg 不空：哪里都没有了，服务一个字没写进本子、另存在电脑上，msg 是服务说的那句。这台自己刚删的那一页（ownDeleted）不再提示
  const ownDeleted = new Set(), goneTold = new Set();
  function onPageGone(job, msg) {
    if (job.key) goneTold.add(job.key);
    const notify = job.recovered ? unsavedToast : toast;
    if (msg) { notify(msg, 12000); return; }
    if (job.key && ownDeleted.has(job.key)) return;
    notify(`第 ${job.i + 1} 页已在其他设备删除，刚写的字仍保留，可在侧边栏「显示已删的页」里还原`, 12000);
  }

  // 这台手上的页序过时了（别的设备插了页、删了页、挪了页）：取一次这本现在的样子换上（syncOrder）。
  // 存页的回话、取来的页和本子信息对不上时调；同一时刻只换一次
  function staleOrder(nbId) {
    clearTimeout(staleOrder.timer);
    staleOrder.timer = setTimeout(() => syncOrder(nbId), 0);
  }
  let orderBusy = false;
  async function syncOrder(nbId) {
    if (!S.nb || S.nb.id !== nbId) return;
    // 这一页还在载入，正在写字、擦、画套索、挪纸，或回放、对比旧版、正在换页序：等一会儿再换
    if (!S.page || orderBusy || S.cur || S.erasing || lassoBusy() || touches.size || gesture || S.replay || S.compare) {
      staleOrder.timer = setTimeout(() => syncOrder(nbId), 600);
      return;
    }
    orderBusy = true;
    try {
      const nb = S.nb;
      let info;
      try { info = await (await api('/api/notebook?nb=' + encodeURIComponent(nb.id))).json(); } catch (e) { return; }
      if (S.nb !== nb || !S.page) return;
      if (nbGen(info) !== nbGen(nb)) {
        // 这本书在别处原地更新成了新版（「已更新」的通知没收到，或还没到）：新旧两版的键对不上，不能只换页序，整本重新打开，
        // 跟着眼前这一页（reopenFollow：还没存上的先按旧键旧 gen 存，再问电脑这一页在新版里是第几页；2026-12-20 C19 起没存过的也跟着）。
        // 它在新版里没了：停在原来位置附近的那一页，说一句
        const r = await reopenFollow(nb.id);
        if (r) toast('这本在别处更新成了新版：已重新打开' + (r.gone ? '。' + goneText() : ''), r.gone ? 8000 : 5000);
        return;
      }
      const now = (info.pageInfo || []).map((p) => String(p.key)), had = (nb.pageInfo || []).map((p) => String(p.key)), ck = curKey();
      if (now.join() === had.join() && ck === keyAt(nb, S.idx)) return; // 已经是新的了
      if (now.includes(ck)) { // 眼前这一页还在：人留在这一页，页码跟着变
        relabelPages(info);
        toast('页面顺序已在其他设备更新，当前仍留在这一页', 4000);
        return;
      }
      // 眼前这一页在别处删除了：还没存上的字照样按它的键存（存进删除的那一页），翻到原来位置上的那一页
      const told = goneTold.has(ck) || ownDeleted.has(ck);
      queueSave();
      remapOrder(info); // 眼前这一页不在了：S.idx 停在原来的位置上
      S.page = null;
      S.thumbVer = Date.now();
      await openPage(S.idx);
      if (!told && !goneTold.has(ck)) toast(`当前页已在其他设备删除，已切到第 ${S.idx + 1} 页（可在侧边栏「显示已删的页」里还原）`, 8000);
    } finally {
      orderBusy = false;
    }
  }

  // 名字开头一长串相同的本子（如 …进展_202610_v47_…、…进展_202610_v48_…），列表里只显示不同的那段
  const SEP = /[_\-\s·.]/;
  function commonPrefix(a, b) {
    let i = 0;
    while (i < a.length && i < b.length && a[i] === b[i]) i++;
    return i;
  }
  function cutAtSep(t, n) {
    for (let i = n - 1; i >= 0; i--) if (SEP.test(t[i])) return i + 1;
    return 0;
  }
  function shortTitle(t, others) {
    const cut = sharedCut(t, others);
    return cut ? '…' + t.slice(cut) : t;
  }

  // 和别的本子名字开头一样的那一段有多长（同一系列的新旧版本）；没有就是 0
  function sharedCut(t, others) {
    let n = 0;
    for (const o of others) if (o !== t) n = Math.max(n, commonPrefix(t, o));
    const cut = n >= 8 ? cutAtSep(t, n) : 0;
    return cut >= 6 && t.length - cut >= 2 ? cut : 0;
  }

  // 本子名字写成一行：放不下就左右滑着看全；开头和别的本子一样的，先滑到不一样的那段（像原来的「…v48_修改6」）
  function nameLine(el, title, others) {
    const cut = sharedCut(title, others || []), pre = document.createElement('span');
    pre.textContent = title.slice(0, cut);
    el.textContent = '';
    el.append(pre, title.slice(cut));
    el.title = title;
    const fade = () => {
      el.classList.toggle('fade-l', el.scrollLeft > 2);
      el.classList.toggle('fade-r', el.scrollLeft + el.clientWidth < el.scrollWidth - 2);
    };
    el.onscroll = fade;
    requestAnimationFrame(() => {
      el.scrollLeft = cut && el.scrollWidth > el.clientWidth ? Math.max(0, pre.offsetWidth - 12) : 0;
      fade();
    });
  }

  const bookTitles = () => (S.nbList || []).filter((n) => n.id.startsWith('book:')).map((n) => n.title);
  // 两个版本名只留不同的部分：「…v48_按草稿纸批注」「…v50_按意见修改8」
  function diffNames(a, b) {
    const cut = cutAtSep(a, commonPrefix(a, b));
    return cut >= 6 ? ['…' + a.slice(cut), '…' + b.slice(cut)] : [a, b];
  }

  // 本子列表和抽屉里的文件夹一起取（文件夹取不到就当没有，本子照样列出来）
  async function loadNotebooks() {
    const [list, fl] = await Promise.all([api('/api/notebooks').then((r) => r.json()),
      api('/api/folders').then((r) => r.json()).catch(() => ({ folders: S.folders, top: S.top }))]);
    S.nbList = list;
    S.folders = Array.isArray(fl.folders) ? fl.folders : [];
    S.top = Array.isArray(fl.top) ? fl.top : null;
    carryList(); // 带着走：侧边栏存一份，离线时照它列（阶段 2b）
    renderNbList();
    setNbTitle();
    return S.nbList;
  }


  function iconSvg(name) {
    return `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ''}</svg>`;
  }

  function iconButton(icon, label) {
    const b = document.createElement('button');
    b.dataset.icon = icon;
    b.setAttribute('aria-label', label);
    b.innerHTML = iconSvg(icon);
    return b;
  }

  // 给页面里带 data-icon 的按钮插上图标
  function applyIcons(root) {
    for (const b of root.querySelectorAll('[data-icon]')) if (!b.querySelector('svg')) b.innerHTML = iconSvg(b.dataset.icon);
  }

  // 长按图标按钮：提示它是做什么的（iPad 没有鼠标悬停），这次松手不触发按钮
  function initLongPress() {
    let timer = null, start = null;
    document.addEventListener('pointerdown', (e) => {
      const b = e.target.closest && e.target.closest('[data-icon]');
      clearTimeout(timer);
      if (!b) return;
      start = [e.clientX, e.clientY];
      timer = setTimeout(() => { b.dataset.lp = '1'; toast(b.getAttribute('aria-label') || '', 2400); }, 550);
    }, true);
    document.addEventListener('pointermove', (e) => {
      if (start && Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 10) clearTimeout(timer);
    }, true);
    for (const t of ['pointerup', 'pointercancel']) document.addEventListener(t, () => { clearTimeout(timer); start = null; }, true);
    document.addEventListener('click', (e) => {
      const b = e.target.closest && e.target.closest('[data-icon]');
      if (b && b.dataset.lp) { delete b.dataset.lp; e.stopImmediatePropagation(); e.preventDefault(); }
    }, true);
    document.addEventListener('contextmenu', (e) => { if (e.target.closest && e.target.closest('[data-icon]')) e.preventDefault(); }, true);
  }

  function setNbTitle() {
    if (!S.nb) return;
    nameLine($('#nbTitle'), S.nb.title, S.nb.id.startsWith('book:') ? bookTitles() : []);
    updateChip();
  }

  // 全屏时左上角：本子名和页码（只有一页时不写页码），点一下打开抽屉
  function updateChip() {
    if (!S.nb) return;
    const origin = S.nb.pageInfo?.[S.idx]?.fullOrigin;
    for (const b of [$('#chipBackFull'), $('#barBackFull')]) {
      b.hidden = !origin;
      if (origin) b.textContent = `回到《${origin.title}》第 ${origin.page} 页`;
    }
    $('#chipName').textContent = S.nb.title;
    for (const el of [$('#pageNo'), $('#chipPage')]) {
      if (S.page) el.setAttribute('aria-label', `第 ${S.idx + 1} 页，共 ${S.nb.pages} 页`);
      else el.removeAttribute('aria-label');
    }
    $('#chipPage').textContent = S.nb.pages > 1 ? `${S.idx + 1}/${S.nb.pages}` : '';
    updateSegs();
    placeVer(); // 左上角那一排变宽变窄了：右上角的提示条看还挤不挤得下同一行
  }

  // -- 别的页有新回答的记号（2026-11-16 用户定，细节暂定）：Claude 的回答落在不是眼前这一页的页上（几页一起交，或交完翻走了），
  // 页码旁出一个记号（全屏时在左上角本子名后面，退出全屏后在顶栏的 ‹ 页码 › 后面）；那一页成为当前页，它的记号就消失；
  // 抽屉里那一页的缩略图上也带一个点。样子（2026-11-16 夜用户试过后改，暂定）：只有一页有——「● 第 3 页」，点了翻过去；
  // 几页都有——「● 2 页有新回答 ▾」，点了在它下面出一张小单子（newAnsList，屏幕上方），每页一行「第 3 页」，点一行翻过去、收起单子，
  // 点外面收起；看过的页从单子和数目里去掉。原来写「● 2 +1」（最靠前的那页加「+几」）：数字像是条数、「+1」不说是哪几页。
  // 翻过去都算从别处跳过来（输入页码的小框里能「回到第 N 页」）。「眼前这一页」就是当前页 S.idx
  // （单页时翻到的那页，连续阅读时屏幕中线落在的那页；连续阅读时落在屏幕上相邻页上的回答也出记号）。只管当前打开的这一本。
  // 按页的键记（插页、删页、换页序后跟着那一页走）。刷新页面后还在：服务在本子信息里标出还有没落到纸上的回答的页（pageInfo 的 newAns，
  // 从待处理队列只读地算出来）；已经落下、还没翻到过的（连续阅读时落在屏幕上的相邻页上）记在这台设备上（localStorage 的 newAns：本子 → 页的键）
  const newAns = new Set();
  const pageKeyAt = (i) => { const p = S.nb && S.nb.pageInfo && S.nb.pageInfo[i]; return p && p.key ? String(p.key) : null; };
  function saveNewAns() {
    if (!S.nb) return;
    const all = store.get('newAns', {});
    if (newAns.size) all[S.nb.id] = Array.from(newAns); else delete all[S.nb.id];
    store.set('newAns', all);
  }
  // 打开一本时：这台设备上记着的，加上服务说还有没落到纸上的回答的页（都只认这本里现在还有的页）
  function loadNewAns() {
    newAns.clear();
    if (!S.nb) return;
    const info = S.nb.pageInfo || [], keys = new Set(info.map((p) => p && p.key && String(p.key)).filter(Boolean));
    for (const k of store.get('newAns', {})[S.nb.id] || []) if (keys.has(k)) newAns.add(k);
    for (const p of info) if (p && p.key && p.newAns) newAns.add(String(p.key));
    saveNewAns();
  }
  // Claude 回在了这一本的第 i 页（key：服务给的那一页的键；没给按页号查）
  function noteNewAns(i, key) {
    const k = key ? String(key) : pageKeyAt(i);
    if (!k || k === pageKeyAt(S.idx)) return;
    newAns.add(k);
    saveNewAns();
    showNewAns();
  }
  // 有记号的页：现在的页号，从小到大；当前页不算
  function newAnsPages() {
    const out = [];
    ((S.nb && S.nb.pageInfo) || []).forEach((p, i) => { if (p && newAns.has(String(p.key)) && i !== S.idx) out.push(i); });
    return out;
  }
  // 当前页看到了：它的记号去掉（把回复落到相邻页时临时换过去的不算）；左上角、顶栏上的记号和缩略图上的点跟着换
  function showNewAns() {
    const cur = pageKeyAt(S.idx);
    if (!S.landing && cur && newAns.delete(cur)) saveNewAns();
    const list = newAnsPages(), one = list.length === 1;
    for (const id of ['#chipNew', '#barNew']) {
      const b = $(id);
      b.hidden = !list.length;
      if (!list.length) continue;
      b.querySelector('.na-no').textContent = one ? `第 ${list[0] + 1} 页` : `${list.length} 页有新回答`;
      b.querySelector('.na-more').textContent = one ? '' : '▾'; // 几页时点了出单子：像个菜单
      b.setAttribute('aria-label', one ? `AI 在第 ${list[0] + 1} 页有新回答，点一下翻过去`
        : `AI 在第 ${list.map((i) => i + 1).join('、')} 页有新回答，点一下列出来`);
    }
    document.querySelectorAll('#thumbs .th').forEach((d, i) => d.classList.toggle('new-ans', list.includes(i)));
    // 单子开着：跟着换（看过的那页去掉）；只剩一页、没有了就收起。把回复落到相邻页时临时换过去的那一下不管
    if (!S.landing && !$('#newAnsList').hidden) { if (list.length > 1) renderNewAnsList(); else closeNewAnsList(); }
    placeVer(); // 左上角那一排变宽变窄了
  }
  // 点记号（左上角、顶栏上的）：只有一页——翻过去；几页——出、收那张小单子
  function gotoNewAns() {
    const list = newAnsPages();
    if (list.length === 1) { closeNewAnsList(); jumpTo(list[0]); } else if (list.length > 1) toggleNewAnsList();
  }
  function toggleNewAnsList() {
    const box = $('#newAnsList');
    if (!box.hidden) { closeNewAnsList(); return; }
    closePageJump();
    renderNewAnsList();
    box.hidden = false;
    placeNewAnsList();
  }
  function renderNewAnsList() {
    const box = $('#newAnsList');
    box.textContent = '';
    for (const i of newAnsPages()) {
      const b = document.createElement('button');
      b.className = 'row';
      b.dataset.page = String(i);
      const dot = document.createElement('span');
      dot.className = 'na-dot';
      dot.setAttribute('aria-hidden', 'true');
      b.append(dot, `第 ${i + 1} 页`);
      b.addEventListener('click', () => { closeNewAnsList(); jumpTo(i); });
      box.appendChild(b);
    }
  }
  // 摆在记号正下方（全屏时在左上角那一排下面，退出全屏时在顶栏下面），左边和记号对齐，右边放不下就往左挪
  function placeNewAnsList() {
    const box = $('#newAnsList'), btn = $(S.collapsed ? '#chipNew' : '#barNew'), row = $(S.collapsed ? '#chipRow' : '#bar');
    const r = btn.getBoundingClientRect(), vw = document.documentElement.clientWidth, w = box.offsetWidth;
    Object.assign(box.style, { left: `${Math.round(clamp(r.left, 8, Math.max(8, vw - w - 8)))}px`,
      top: `${Math.round(Math.max(r.bottom, row.getBoundingClientRect().bottom) + 6)}px` });
  }
  function closeNewAnsList() { $('#newAnsList').hidden = true; }

  // -- 输入页码翻页（2026-11-16 夜用户定，暂定）：点页码（顶栏上 ‹ › 中间的「3/12」，全屏时左上角的页码）出一个小框：只输数字的输入框
  // （平板上出数字键盘）加「去」，输入 1 到总页数之间的数翻到那一页；超出范围时框里说一句、不翻。从别处跳过来的（卡片里跨页、
  // 在这个框里输入页码跳的、「AI 在别的页写了批注」的「去看看」……，都经 noteJumpBack 记下），框里多一行「回到第 N 页」：
  // N 是跳之前的那一页，按页的键记（插页、挪页后还对），点了回去（回去也算一次跳，之后框里是回到刚才那一页）。
  // 只有一页的本子点页码不出这个框。框放在页码下面、屏幕上方：平板上的数字键盘从下面弹出来，挡不住它
  function noteJumpBack() {
    const k = pageKeyAt(S.idx);
    S.jumpBack = S.nb && k ? { nb: S.nb.id, key: k } : null;
  }
  // 「回到第 N 页」回到的那一页现在是第几页（换了本子、那一页删了、就是眼前这一页：-1）
  function jumpBackIndex() {
    const b = S.jumpBack;
    if (!b || !S.nb || b.nb !== S.nb.id) return -1;
    const i = (S.nb.pageInfo || []).findIndex((p) => p && String(p.key) === b.key);
    return i === S.idx ? -1 : i;
  }
  // 这一下点在左上角的页码上（连同它四周伸出去的那一圈，见 style.css 的 #chipPage::before）：页码在 #nbChip 这个按钮里面，
  // 有的浏览器把点到按钮里面的字的事件算在按钮身上（e.target 是按钮），所以也按点的位置看
  function onChipPage(e) {
    const p = $('#chipPage');
    if (!p.textContent || !p.getClientRects().length) return false;
    if (e.target && e.target.closest && e.target.closest('#chipPage')) return true;
    const r = p.getBoundingClientRect();
    return e.clientX >= r.left - 6 && e.clientX <= r.right + 4 && e.clientY >= r.top - 6 && e.clientY <= r.bottom + 6;
  }
  // 从别处跳到第 i 页：先记下跳之前的那一页
  function jumpTo(i) {
    if (!S.nb || i === S.idx || i < 0 || i >= S.nb.pages) return Promise.resolve();
    noteJumpBack();
    return openPage(i);
  }
  function openPageJump() {
    const box = $('#pageJump');
    if (!box.hidden) { closePageJump(); return; } // 再点一下页码：收起
    if (!S.nb || S.nb.pages < 2) return;
    toggleDrawer(false);
    hideMenu();
    closeNewAnsList();
    const input = $('#pjInput'), back = $('#pjBack'), bi = jumpBackIndex();
    $('#pjTotal').textContent = `页（共 ${S.nb.pages} 页）`;
    input.value = '';
    input.placeholder = String(S.idx + 1);
    $('#pjErr').hidden = true;
    back.hidden = bi < 0;
    if (bi >= 0) back.textContent = `回到第 ${bi + 1} 页`;
    box.hidden = false;
    placePageJump();
    try { input.focus({ preventScroll: true }); } catch (e) { /* */ }
  }
  // 摆在页码正下方（左右放不下就往里挪），全屏时在左上角那一排下面，退出全屏时在顶栏下面
  function placePageJump() {
    const box = $('#pageJump'), num = $(S.collapsed ? '#chipPage' : '#pageNo'), row = $(S.collapsed ? '#chipRow' : '#bar');
    const r = num.getBoundingClientRect(), vw = document.documentElement.clientWidth, w = box.offsetWidth;
    Object.assign(box.style, { left: `${Math.round(clamp(r.left + r.width / 2 - w / 2, 8, Math.max(8, vw - w - 8)))}px`,
      top: `${Math.round(Math.max(r.bottom, row.getBoundingClientRect().bottom) + 6)}px` });
  }
  function closePageJump() {
    const box = $('#pageJump');
    if (box.hidden) return;
    box.hidden = true;
    try { $('#pjInput').blur(); } catch (e) { /* */ }
  }
  function goPageJump() {
    if (!S.nb) return;
    const v = $('#pjInput').value.trim().replace(/[０-９]/g, (c) => String(c.charCodeAt(0) - 0xff10));
    const n = Number(v);
    if (!/^[0-9]+$/.test(v) || n < 1 || n > S.nb.pages) {
      const err = $('#pjErr');
      err.textContent = `输入 1 到 ${S.nb.pages} 之间的页码`;
      err.hidden = false;
      placePageJump();
      try { $('#pjInput').focus({ preventScroll: true }); $('#pjInput').select(); } catch (e) { /* */ }
      return;
    }
    closePageJump();
    jumpTo(n - 1);
  }

  // 抽屉里的本子列表：最上面是草稿本（不进文件夹、不能挪）；下面照服务排好的顺序（S.top），文件夹和不在文件夹里的本子混排
  // （2026-11-18 起能拖动、「⋯」里上移下移改上下顺序；没排过时服务给的就是原来的顺序：文件夹在前，接着是不在文件夹里的本子）。
  // 文件夹一行，点一下折叠或展开，写着里面几本；展开时里面的本子按文件夹里的先后缩进列在下面。文件夹只有一层。
  // 推送本子（各文件夹的「推送 · 文件夹名」、以前那本「Claude 推送」）2026-11-17 起和普通本子一样排在里面，不钉在最上面。
  // 已经设了只在本地的本子，名字后面用小字写「只在本地」（2026-11-14：原来那把小锁图标去掉，设置并进「这本发往」）
  const FIXED_NB = new Set(['scratch']);
  // 能改名、删除、放进文件夹、拖的本子：除了草稿本都行（导入的书、自己建的、推送本子）
  const ownNb = (nb) => nb.id !== 'scratch';
  const pushNb = (nb) => nb.id === 'board' || nb.id.startsWith('board:'); // 推送本子（以前那本「board」和各文件夹的「board:<编号>」）
  // 抽屉里现在的先后：top 最外层（文件夹的 id、不在文件夹里的本子的 id），inF 每个文件夹里的本子（按先后），holder 本子 → 它在的文件夹。
  // 服务没给 top（取不到）时照原来的：文件夹在前，接着是不在文件夹里的本子；服务给的里面缺了的（别处刚建的）接在后面
  function drawerOrder() {
    const list = S.nbList || [], ids = new Set(list.map((n) => n.id)), holder = new Map(), inF = new Map();
    for (const f of S.folders || []) {
      const mine = [];
      for (const id of f.items || []) if (ids.has(id) && !FIXED_NB.has(id) && !holder.has(id)) { holder.set(id, f.id); mine.push(id); }
      inF.set(f.id, mine);
    }
    const ok = (id) => inF.has(id) || (ids.has(id) && !FIXED_NB.has(id) && !holder.has(id));
    const top = [...new Set((S.top || []).filter(ok))], seen = new Set(top);
    for (const f of S.folders || []) if (!seen.has(f.id)) { top.push(f.id); seen.add(f.id); }
    for (const nb of list) if (ok(nb.id) && !seen.has(nb.id)) { top.push(nb.id); seen.add(nb.id); }
    return { top, inF, holder };
  }
  function renderNbList() {
    const box = $('#nbList');
    box.innerHTML = '';
    const books = bookTitles(), list = S.nbList || [], byId = new Map(list.map((n) => [n.id, n]));
    const fById = new Map((S.folders || []).map((f) => [f.id, f])), O = drawerOrder();
    for (const nb of list) if (FIXED_NB.has(nb.id)) nbRow(box, nb, '', books);
    for (const id of O.top) {
      const f = fById.get(id);
      if (!f) { nbRow(box, byId.get(id), '', books); continue; }
      const inside = O.inF.get(id) || [];
      folderRow(box, f, inside.length);
      if (!isFolded(f)) for (const nid of inside) nbRow(box, byId.get(nid), id, books);
    }
    // 正拖着一本（或一个文件夹）时重画（停在收着的文件夹上展开了、别处改了文件夹）：换回原来那个元素——手指、笔后面的事件
    // 还落在它上面，iPad 上被拿掉的元素收不到后面的触摸
    const d = dragging('nb');
    if (d) {
      const fresh = [...box.children].find((r) => d.o.isRow(r));
      if (fresh) fresh.replaceWith(d.el);
      else { d.el.hidden = true; box.appendChild(d.el); }
      if (d.o.folder) for (const r of box.querySelectorAll('.nb-item.nested')) if (r.dataset.in === d.o.folder.id) r.classList.add('carried');
    }
    // 一本的「⋯」菜单开着时重画了（上移下移之后、别的设备改了顺序或文件夹，服务通知抽屉刷新）：挨着那一本新的「⋯」重新打开，
    // 灰掉的项跟着变；那一本不在列表里了（删了、所在的文件夹折起来了）就收起
    const mb = $('#nbMenu');
    if (!mb.hidden) {
      const nb = byId.get(mb.dataset.nb), row = nb && [...box.children].find((r) => r.classList.contains('nb-item') && r.dataset.nb === nb.id);
      const more = row && row.querySelector('.nb-more');
      closeNbMenu();
      if (more) toggleNbMenu(nb, more);
    }
  }

  // 一本的那一行：名字（放不下左右滑），只在本地的写个小字；右边一个「⋯」，点开这本的小菜单（nbMenuItems）。
  // 原来那里排着存回 PDF、文件夹、改名、删除四个图标，名字常要左右滑才看全（2026-11-16 用户定收成「⋯」）。
  // 自己的本子、书、推送本子按住约半秒能拖（dragNb：拖进文件夹、改上下顺序）；草稿本不能拖，「⋯」里只有「复制这本…」（2026-11-18）。
  // inFid：在哪个文件夹里（缩进列在它下面），'' 是最外层
  function nbRow(box, nb, inFid, books) {
    const cur = Boolean(S.nb && nb.id === S.nb.id), own = ownNb(nb);
    const row = document.createElement('div'), name = document.createElement('span'), acts = document.createElement('span');
    row.className = 'nb-item' + (cur ? ' cur' : '') + (inFid ? ' nested' : '');
    row.dataset.nb = nb.id;
    if (inFid) row.dataset.in = inFid;
    name.className = 'nb-name';
    name.setAttribute('role', 'button');
    acts.className = 'nb-acts';
    row.appendChild(name);
    if (nb.local) {
      const tag = document.createElement('small');
      tag.className = 'nb-local';
      tag.textContent = '只在本地';
      row.appendChild(tag);
    }
    row.appendChild(acts);
    // 离线时没带着的本子（阶段 2b）：灰着，点了说一句，不去打开
    const away = !S.online && S.cfg && carryOn() && !CARRY.have.has(nb.id);
    if (away) row.classList.add('nb-away');
    row.addEventListener('click', () => {
      if (away && !S.online) { toast('这一本没带着走，连上电脑才能打开', 4000); return; }
      openNotebook(nb.id, 0);
    });
    if (nbMenuItems(nb).length) {
      const more = document.createElement('button');
      more.className = 'nb-more';
      more.textContent = '⋯';
      more.setAttribute('aria-label', '更多操作');
      more.setAttribute('aria-haspopup', 'menu');
      more.addEventListener('click', (e) => { e.stopPropagation(); toggleNbMenu(nb, more); });
      acts.appendChild(more);
    }
    if (own) dragNb(row, nb);
    // 当前这本能撤回上一次修改（Claude 改的、另存的、存回 PDF 的）：名字下面另起一行一个文字按钮「撤回上次修改」。
    // 不和右边那排图标挤在一行（名字长时会被挤出抽屉）；右上角的提示条关掉以后在这里找（2026-11-14，阶段 C）
    if (cur && S.nb.undo) {
      const sub = document.createElement('div'), b = document.createElement('button');
      sub.className = 'nb-sub';
      b.id = 'actUndoEdit';
      b.textContent = '撤回上次修改';
      b.addEventListener('click', (e) => { e.stopPropagation(); toggleDrawer(false); undoEdit(); });
      sub.appendChild(b);
      row.appendChild(sub);
    }
    box.appendChild(row);
    nameLine(name, nb.title, nb.id.startsWith('book:') ? books : []);
  }

  // 文件夹那一行：▸ / ▾、文件夹名、里面几本；右边「＋」（在这个文件夹里新建本子，2026-11-18）、改名、删除三个图标。
  // 按住约半秒能抓起来拖，换上下顺序（dragFolder）
  function folderRow(box, f, n) {
    const folded = isFolded(f);
    const row = document.createElement('div'), mark = document.createElement('span'), name = document.createElement('span');
    const cnt = document.createElement('small'), acts = document.createElement('span');
    row.className = 'nf-item' + (folded ? '' : ' open');
    row.dataset.fid = f.id;
    row.setAttribute('role', 'button');
    row.setAttribute('aria-expanded', String(!folded));
    mark.className = 'nf-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.innerHTML = (folded ? '▸' : '▾') + iconSvg('folder');
    name.className = 'nf-name';
    name.textContent = f.name;
    cnt.className = 'nf-count';
    cnt.textContent = `${n} 本`;
    acts.className = 'nb-acts';
    for (const [icon, label, fn] of [['plus', '在这个文件夹里新建本子', (x) => openNewNotebook(x)], ['edit', '改这个文件夹的名字', renameFolder],
      ['trash', '删除文件夹', deleteFolder]]) {
      const b = iconButton(icon, label);
      if (icon === 'plus') b.className = 'nf-add';
      b.addEventListener('click', (e) => { e.stopPropagation(); fn(f); });
      acts.appendChild(b);
    }
    row.append(mark, name, cnt, acts);
    row.addEventListener('click', () => toggleFolder(f.id));
    dragFolder(row, f);
    box.appendChild(row);
  }

  // 折叠状态记在这台设备上；这台设备上没点过的，按文件夹自己带的默认（「原先」那个默认折叠，自己新建的默认展开）
  function folds() { const v = store.get('folds', {}); return v && typeof v === 'object' ? v : {}; }
  function isFolded(f) { const v = folds(); return Object.prototype.hasOwnProperty.call(v, f.id) ? Boolean(v[f.id]) : Boolean(f.folded); }
  function setFolded(fid, on) { const v = folds(); v[fid] = on; store.set('folds', v); }
  function toggleFolder(fid) {
    const f = (S.folders || []).find((x) => x.id === fid);
    if (!f) return;
    setFolded(fid, !isFolded(f));
    renderNbList();
  }
  const folderOfNb = (id) => (S.folders || []).find((f) => (f.items || []).includes(id)) || null;
  // 当前打开的本子在一个折叠着的文件夹里：那个文件夹自动展开（记成展开，之后想折叠再点一下）
  function revealCurrent() {
    const f = S.nb && folderOfNb(S.nb.id);
    if (f && isFolded(f)) setFolded(f.id, false);
  }

  // 点一本「⋯」菜单里的「放进文件夹…」：在「⋯」下面弹出一个小列表——现有的各个文件夹（它在的那个打 ✓）、「移出文件夹」（在文件夹里时才有）、「新建文件夹…」
  function openFolderPick(nb, anchor) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    $('#targetPick').hidden = true;
    const box = $('#folderPick'), list = $('#folderPickList'), inF = folderOfNb(nb.id);
    list.innerHTML = '';
    for (const f of S.folders || []) {
      const b = pickRow('fp-folder', inF === f);
      b.dataset.fid = f.id;
      const l1 = b.querySelector('.tp-l1');
      l1.textContent = f.name;
      l1.setAttribute('data-lang-keep', ''); // 文件夹名是你起的，不翻译
      b.addEventListener('click', () => { closeFolderPick(); if (inF !== f) moveToFolder(nb, f); });
      list.appendChild(b);
    }
    if (!(S.folders || []).length) {
      const d = document.createElement('div');
      d.className = 'row small';
      d.textContent = '还没有文件夹';
      list.appendChild(d);
    }
    const sep = document.createElement('div');
    sep.className = 'tp-sep';
    list.appendChild(sep);
    if (inF) {
      const out = document.createElement('button');
      out.className = 'row';
      out.id = 'fpOut';
      out.textContent = '移出文件夹';
      out.addEventListener('click', () => { closeFolderPick(); moveToFolder(nb, null); });
      list.appendChild(out);
    }
    const add = document.createElement('button');
    add.className = 'row';
    add.id = 'fpNew';
    add.textContent = '新建文件夹…';
    add.addEventListener('click', () => { closeFolderPick(); newFolder(nb); });
    list.appendChild(add);
    box.dataset.nb = nb.id;
    box.hidden = false;
    // 紧挨着那个图标：放在它下面，靠右对齐；下面放不下就放到上面
    placeNotebookMenu(box, anchor);
  }
  function placeNotebookMenu(box, anchor) {
    const r = anchor.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = clamp(r.right - w, 8, document.documentElement.clientWidth - w - 8) + 'px';
    box.style.top = (r.bottom + 4 + h <= innerHeight - 8 ? r.bottom + 4 : Math.max(8, r.top - 4 - h)) + 'px';
  }

  function closeFolderPick() { $('#folderPick').hidden = true; }

  // 一本右边「⋯」点开的小菜单（2026-11-16 用户定）：写着字的几项——放进文件夹…（现有的选文件夹小列表）、改名…、删除这本…，
  // 当前这本有原 PDF 时多一项「存回 PDF」。各项做的事和确认框都照旧，只是入口从图标换成了这里。草稿本不改名、不删、
  // 不进文件夹，可以复制和存到平板；推送本子 2026-11-17 起和普通本子一样。当前这本的各项沿用原来图标的 id
  // 「上移」「下移」（2026-11-18）：在它所在的那一层里（最外层，或它在的文件夹里）和上一个、下一个换位置，文件夹算一个；
  // 到头了的那一项灰掉。点了菜单不收，在这本挪到的新位置旁边重新打开，可以接着点（拖不动时的另一种做法）
  // 「复制这本…」（2026-11-18 用户提的）：紧跟在「改名…」后面；草稿本也有，推送本子没有（openCopy）；「存到平板…」每本都有
  function nbMenuItems(nb) {
    const cur = Boolean(S.nb && nb.id === S.nb.id), own = ownNb(nb), out = [];
    if (own) out.push(['folder', '移入文件夹…', 'actFolder', (anchor) => openFolderPick(nb, anchor)]);
    if (own) {
      const O = drawerOrder(), into = O.holder.get(nb.id) || '', lst = into ? O.inF.get(into) || [] : O.top, k = lst.indexOf(nb.id);
      out.push(['up', '上移', 'actUp', () => nbStep(nb, -1), k <= 0]);
      out.push(['down', '下移', 'actDown', () => nbStep(nb, 1), k < 0 || k >= lst.length - 1]);
    }
    if (own) out.push(['rename', '改名…', 'actRename', () => renameNotebook(nb)]);
    if (!pushNb(nb)) out.push(['copy', '复制这本…', 'actCopyNb', () => openCopy('nb', nb)]);
    out.push(['pad', '存到平板…', 'actToPad', () => openPadAsk(nb)]);
    // 带着走（阶段 2b）：离线副本开着时才有；只记在这台平板上
    if (carryOn() && !isTempNb(nb.id)) out.push(['carry', carryPinned(nb.id) ? '不再带着走' : '带着走', 'actCarry', () => toggleCarry(nb)]);
    if (cur && S.nb.savePdf) out.push(['save', '存回 PDF', 'actSavePdf', () => savePdf()]);
    if (own) out.push(['delete', '删除这本…', 'actDelete', () => deleteNotebook(nb)]);
    return out;
  }

  // 点「⋯」：开着这本的菜单就收起，否则（先收起别的）在它下面开这本的。同时只开一张；点菜单外面收起（bindUI 里）
  function toggleNbMenu(nb, anchor) {
    const box = $('#nbMenu');
    if (!box.hidden && box.dataset.nb === nb.id) { closeNbMenu(); return; }
    closeFolderPick();
    $('#targetPick').hidden = true;
    closeNbMenu();
    box.innerHTML = '';
    const cur = Boolean(S.nb && nb.id === S.nb.id);
    for (const [act, label, id, fn, off] of nbMenuItems(nb)) {
      const b = document.createElement('button');
      b.className = 'row';
      b.dataset.act = act;
      if (cur) b.id = id;
      b.textContent = window.InkLang.t(label); // 用显示的语言量宽后再定位
      if (off) b.disabled = true;
      b.addEventListener('click', (e) => { e.stopPropagation(); closeNbMenu(); fn(anchor); });
      box.appendChild(b);
    }
    box.dataset.nb = nb.id;
    box.hidden = false;
    anchor.classList.add('on');
    // 紧挨着「⋯」：放在它下面，靠右对齐；下面放不下就放到上面（和选文件夹的小列表一样）
    placeNotebookMenu(box, anchor);
  }
  function closeNbMenu() {
    $('#nbMenu').hidden = true;
    for (const b of document.querySelectorAll('#nbList .nb-more.on')) b.classList.remove('on');
  }

  // -- 抽屉里「按住抓起再拖」（2026-11-16 用户定）：把本子拖进文件夹（dragNb）、拖缩略图换页序（dragThumb）共用这一套。
  // 按住约半秒不动（手指、笔、鼠标都行）抓起：原处那一项变淡，一个影子跟着走；不到半秒就挪动的不管，照旧是滚动列表、左右滑着看名字。
  // 抓起以后拦下系统的滚动：iPad Safari 里手指一挪浏览器就接管滚动、发 pointercancel，所以抓起后抽屉上的 touchmove 都 preventDefault
  // （和纸上、卡片上拦 touchmove 是同一个办法；抓起之前不拦，原来的滚动照旧）。长按的系统菜单、选字、把图片拖出去靠 style.css
  // （-webkit-touch-callout、user-select、-webkit-user-drag）和缩略图的 draggable=false；contextmenu 本来就整页拦着。
  // 拖到抽屉上下边缘时抽屉自己滚。松手：o.drop 放得下就放（返回 true），放不下或没挪地方就回到原处、什么都不改；
  // 抓起以后的松手不算一次点击（紧跟着的 click 吞掉），不会去打开那本、翻到那页。
  // o：kind（'nb' 抽屉列表里的本子和文件夹、'th' 缩略图）、can()（这会儿能不能抓）、ghost(rect)（影子）、above（影子浮在手指上方，
  // 不盖住手指底下那一行）、lift(L)（刚抓起时）、move(L, x, y)（指着哪、标出来）、drop(L)、end(L)（收尾）
  const HOLD_MS = 500, HOLD_SLOP = 8, EDGE_PX = 56;
  let lift = null; // 正按着（还没到半秒）或已经抓起的那一项：{ el, o, id, x0, y0, x, y, on, ghost, dx, dy, timer }
  let liftClickUntil = 0;
  function holdDrag(el, o) {
    initHoldDrag();
    el.addEventListener('pointerdown', (e) => {
      if ((lift && lift.on) || (e.pointerType === 'mouse' && e.button !== 0)) return;
      if (lift) endLift(false); // 又一根手指按下来：前一根还没到半秒的不算
      const btn = e.target.closest && e.target.closest('button');
      if (btn && btn !== el) return; // 一行里的按钮（「⋯」「撤回上次修改」）照常是按钮
      const L = { el, o, id: e.pointerId, x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY, on: false };
      L.timer = setTimeout(() => liftNow(L), HOLD_MS);
      lift = L;
    });
  }
  function initHoldDrag() {
    if (initHoldDrag.done) return;
    initHoldDrag.done = true;
    window.addEventListener('pointermove', (e) => {
      const L = lift;
      if (!L || e.pointerId !== L.id) return;
      L.x = e.clientX;
      L.y = e.clientY;
      if (e.pointerType === 'mouse' && !(e.buttons & 1)) { endLift(L.on); return; } // 鼠标在窗口外松开的：回来时当它松手了
      if (!L.on) { if (Math.hypot(L.x - L.x0, L.y - L.y0) > HOLD_SLOP) endLift(false); return; } // 不到半秒就挪动：是在滚动、滑名字
      if (e.cancelable) e.preventDefault();
      placeGhost(L);
      L.o.move(L, L.x, L.y);
    }, { passive: false });
    window.addEventListener('pointerup', (e) => { if (lift && e.pointerId === lift.id) endLift(lift.on); });
    window.addEventListener('pointercancel', (e) => { if (lift && e.pointerId === lift.id) endLift(false); });
    $('#drawer').addEventListener('touchmove', (e) => { if (lift && lift.on && e.cancelable) e.preventDefault(); }, { passive: false });
    document.addEventListener('click', (e) => {
      if (performance.now() < liftClickUntil) { e.stopImmediatePropagation(); e.preventDefault(); }
    }, true);
  }
  function liftNow(L) {
    if (lift !== L || L.on) return;
    if (L.o.can && !L.o.can()) { lift = null; return; }
    L.on = true;
    const r = L.el.getBoundingClientRect();
    L.dx = L.x - r.left;
    L.dy = L.o.above ? r.height + 10 : L.y - r.top; // above：影子浮在手指上方，手指底下指着的那一行（标出来的文件夹）露在外面
    L.ghost = L.o.ghost(r);
    L.ghost.classList.add('drag-ghost');
    Object.assign(L.ghost.style, { position: 'fixed', margin: '0', pointerEvents: 'none' }); // 缩略图的影子带着 .th 的 position: relative：这里压过它
    document.body.appendChild(L.ghost);
    L.el.classList.add('lifted');
    if (L.o.lift) L.o.lift(L);
    try { L.el.setPointerCapture(L.id); } catch (err) { /* 有些浏览器不支持 */ }
    placeGhost(L);
    L.o.move(L, L.x, L.y);
    requestAnimationFrame(() => dragScroll(L));
  }
  function placeGhost(L) {
    L.ghost.style.left = (L.x - L.dx) + 'px';
    L.ghost.style.top = (L.y - L.dy) + 'px';
  }
  // 拖到抽屉上下边缘（各约 56 像素）：抽屉往那边滚，越靠边越快；滚了就按手指现在的位置重新看指着哪
  function dragScroll(L) {
    if (lift !== L || !L.on) return;
    const d = $('#drawer'), r = d.getBoundingClientRect(), top = Math.max(r.top, 0), bottom = Math.min(r.bottom, innerHeight);
    let v = 0;
    if (L.x >= r.left && L.x <= r.right) {
      if (L.y < top + EDGE_PX) v = -Math.ceil((top + EDGE_PX - L.y) / 4);
      else if (L.y > bottom - EDGE_PX) v = Math.ceil((L.y - bottom + EDGE_PX) / 4);
    }
    if (v) {
      const before = d.scrollTop;
      d.scrollTop += clamp(v, -16, 16);
      if (d.scrollTop !== before) L.o.move(L, L.x, L.y);
    }
    requestAnimationFrame(() => dragScroll(L));
  }
  // 松手（drop 为真）或被系统取消：放下或回到原处
  function endLift(drop) {
    const L = lift;
    lift = null;
    if (!L) return;
    clearTimeout(L.timer);
    if (!L.on) return;
    liftClickUntil = performance.now() + 400;
    let done = false;
    if (drop) { try { done = L.o.drop(L) === true; } catch (err) { done = false; } }
    L.el.classList.remove('lifted');
    const g = L.ghost;
    if (done || !L.el.isConnected) g.remove();
    else { // 回到原处：影子飘回原来那一项再消失
      const r = L.el.getBoundingClientRect();
      g.style.transition = 'left .15s ease-out, top .15s ease-out, opacity .15s';
      g.style.left = r.left + 'px';
      g.style.top = r.top + 'px';
      g.style.opacity = '0';
      setTimeout(() => g.remove(), 200);
    }
    if (L.o.end) L.o.end(L);
  }
  const dragging = (kind) => (lift && lift.on && lift.o.kind === kind ? lift : null);

  // 抽屉列表里的拖动：本子（dragNb）和文件夹（dragFolder）用同一套。
  // 把本子拖进文件夹（2026-11-16 用户定）：按住一本约半秒抓起，拖到文件夹那一行中间（它白底加粗边框）松手放进去；收着的文件夹上停约 0.7 秒
  // 自己展开。拖动改上下顺序（2026-11-18 用户定，同一个动作）：拖到两行之间出现一条插入线，松手就排到那里——排在文件夹里两本之间的
  // 插入线缩进（和里面的本子对齐），排在外面的整行宽；文件夹也能这样抓起来和别的文件夹、本子换上下顺序。本子排到了别的文件夹里就顺带
  // 放进去，从文件夹里排到外面就顺带移出（整个列表再画一圈虚线）。一行怎么分见 listDropAt。拖到列表外面、或放下去不会变的地方松手：
  // 回到原处，什么都不改。放下后屏幕上方一句，带「撤销」（回到抓起时的那一层、那个位置）。
  // 不拖也能办：「⋯」菜单里的「放进文件夹…」「上移」「下移」（文件夹那一行没有菜单，只能拖）。草稿本不能拖（nbRow 不给它挂上），
  // 也没有东西能排到它上面
  const SPRING_MS = 700, LINE_END = 20, NEST_PX = 22; // NEST_PX：文件夹里的本子缩进多少（style.css 的 .nb-item.nested）
  function dragNb(row, nb) {
    holdDrag(row, listDrag({ nb, id: nb.id, title: nb.title, isRow: (r) => r.classList.contains('nb-item') && r.dataset.nb === nb.id }));
  }
  function dragFolder(row, f) {
    holdDrag(row, listDrag({ folder: f, id: f.id, title: f.name, isRow: (r) => r.classList.contains('nf-item') && r.dataset.fid === f.id }));
  }
  function listDrag(o) {
    return Object.assign(o, {
      kind: 'nb', above: true,
      ghost: (r) => {
        const g = document.createElement('div');
        g.className = 'nb-ghost';
        g.setAttribute('data-lang-keep', ''); // 本子名、文件夹名是你起的，不翻译
        g.textContent = o.title;
        g.style.width = r.width + 'px';
        return g;
      },
      lift: (L) => {
        L.home = listHome(o.id, Boolean(o.folder));
        if (o.folder) for (const r of document.querySelectorAll('#nbList .nb-item.nested')) if (r.dataset.in === o.id) r.classList.add('carried');
      },
      move: (L, x, y) => listDropMark(L, listDropAt(L, x, y)),
      drop: (L) => listDrop(L),
      end: (L) => {
        clearTimeout(L.spring);
        listDropMark(L, null);
        for (const r of document.querySelectorAll('#nbList .carried')) r.classList.remove('carried');
      },
    });
  }
  // 这一项现在在哪：into（它在的文件夹的 id，'' 是最外层）、after / before（同一层里它上面、下面那一个，没有是 ''）
  function listHome(id, isFolder) {
    const O = drawerOrder(), into = (!isFolder && O.holder.get(id)) || '', lst = into ? O.inF.get(into) || [] : O.top, k = lst.indexOf(id);
    return { into, after: k > 0 ? lst[k - 1] : '', before: (k >= 0 && lst[k + 1]) || '' };
  }
  // 和服务一样的排法（folders.py 的 _insert）：after 为空排在最前；after 在里面排在它后面；不在就排在 before 前面；都不在排在最后
  function insertAt(lst, x, after, before) {
    let k = lst.length;
    if (!after) k = 0;
    else if (lst.includes(after)) k = lst.indexOf(after) + 1;
    else if (before && lst.includes(before)) k = lst.indexOf(before);
    return [...lst.slice(0, k), x, ...lst.slice(k)];
  }
  // 手指（笔）底下会放到哪：{ kind: 'into', fid }（放进那个文件夹，和以前一样）或 { kind: 'line', into, after, before, y, indent }
  // （排到 into 这一层 after 的后面；y、indent 是插入线画在哪）；不在本子列表上是 null。按行的位置算，不看手指底下是哪个元素。
  // 一行怎么分（暂定）：本子那一行上半截是排到它上面、下半截是排到它下面（文件夹里的本子就是排在文件夹里）；
  // 文件夹那一行上面四分之一是排到文件夹上面，中间一半是放进去，下面四分之一是排到文件夹里第一本的上面（展开着、里面有本子时）、
  // 不然是排到文件夹下面。拖的是文件夹时：文件夹那一行上下各一半；展开着的文件夹里的本子那几行算那个文件夹整块的上半、下半。
  // 草稿本那一行上都算排到最前（草稿本下面）；最后一行下面再往下 20 像素以内算排到最外层的最后。行与行之间的空归上下两行各一半
  function listDropAt(L, x, y) {
    const list = $('#nbList'), lr = list.getBoundingClientRect();
    if (x < lr.left || x > lr.right) return null;
    const rows = [...list.children].filter((r) => !r.hidden && (r.classList.contains('nb-item') || r.classList.contains('nf-item')));
    if (!rows.length) return null;
    const box = (r) => r.getBoundingClientRect(), id = L.o.id, isF = Boolean(L.o.folder), O = drawerOrder();
    if (y < box(rows[0]).top - 2) return null;
    const line = (into, ab, yy) => ({ kind: 'line', into, after: ab[0], before: ab[1], y: yy, indent: into ? NEST_PX : 0 });
    // 同一层里排到 ref 的上面（below 为假）或下面：after / before。ref 就是拖着的这一项时，就是它现在的位置
    const near = (into, ref, below) => {
      if (ref === id) return L.home && L.home.into === into ? [L.home.after, L.home.before] : ['', ''];
      const lst = (into ? O.inF.get(into) || [] : O.top).filter((i) => i !== id), k = lst.indexOf(ref);
      return below ? [ref, lst[k + 1] || ''] : [k > 0 ? lst[k - 1] : '', ref];
    };
    // 最外层一个文件夹整块（那一行连同展开着的里面几本）的最后一行
    const blockEnd = (fid) => { let last = rows.find((r) => r.classList.contains('nf-item') && r.dataset.fid === fid); for (const r of rows) if (r.dataset.in === fid) last = r; return last; };
    const r = rows.find((e) => y < box(e).bottom + 2);
    if (!r) {
      const lb = box(rows[rows.length - 1]).bottom;
      if (y > lb + LINE_END) return null;
      const lastTop = O.top.filter((i) => i !== id).pop();
      return line('', lastTop ? [lastTop, ''] : ['', ''], lb + 2);
    }
    const b = box(r), frac = (y - b.top) / Math.max(1, b.height);
    if (r.dataset.nb && FIXED_NB.has(r.dataset.nb)) return line('', ['', O.top.filter((i) => i !== id)[0] || ''], b.bottom + 2);
    if (r.classList.contains('nf-item')) {
      const fid = r.dataset.fid, f = (S.folders || []).find((x) => x.id === fid), inside = O.inF.get(fid) || [];
      if (isF) return frac < 0.5 ? line('', near('', fid, false), b.top - 2) : line('', near('', fid, true), box(blockEnd(fid)).bottom + 2);
      if (frac < 0.25) return line('', near('', fid, false), b.top - 2);
      if (frac <= 0.75) return { kind: 'into', fid };
      if (f && !isFolded(f) && inside.length) return line(fid, near(fid, inside[0], false), b.bottom + 2);
      return line('', near('', fid, true), b.bottom + 2);
    }
    const inFid = r.dataset.in || '';
    if (inFid && isF) { // 拖的是文件夹，指着另一个文件夹里的本子：算那个文件夹整块
      const head = rows.find((e) => e.classList.contains('nf-item') && e.dataset.fid === inFid), top0 = box(head).top, bot = box(blockEnd(inFid)).bottom;
      return y < (top0 + bot) / 2 ? line('', near('', inFid, false), top0 - 2) : line('', near('', inFid, true), bot + 2);
    }
    return frac < 0.5 ? line(inFid, near(inFid, r.dataset.nb, false), b.top - 2) : line(inFid, near(inFid, r.dataset.nb, true), b.bottom + 2);
  }
  // 放下去会不会变：换了一层，或同一层里排出来的先后和现在不一样
  function listChanges(L, at) {
    const O = drawerOrder(), id = L.o.id, now = (!L.o.folder && O.holder.get(id)) || '';
    if (at.kind === 'into') return Boolean(L.o.nb) && now !== at.fid;
    if (at.into !== now) return true;
    const lst = at.into ? O.inF.get(at.into) || [] : O.top;
    return insertAt(lst.filter((i) => i !== id), id, at.after, at.before).join('\n') !== lst.join('\n');
  }
  // 标出松手会放到哪（放下去会变的才标），记在 L.at：放进文件夹的那个文件夹白底加粗边框；排到哪的画一条插入线；本子从文件夹里
  // 排到外面的，整个列表再画一圈虚线（和以前「移出文件夹」一样）。停在收着的文件夹那一行中间约 0.7 秒：展开它
  function listDropMark(L, at) {
    const act = at && listChanges(L, at) ? at : null, now = L.o.nb ? drawerOrder().holder.get(L.o.id) || '' : '';
    L.at = act;
    for (const e of document.querySelectorAll('#nbList .nf-item')) e.classList.toggle('drop', Boolean(act && act.kind === 'into' && e.dataset.fid === act.fid));
    $('#nbList').classList.toggle('drop-out', Boolean(act && act.kind === 'line' && !act.into && now));
    let bar = $('#nbDropLine');
    if (act && act.kind === 'line') {
      if (!bar) { bar = document.createElement('div'); bar.id = 'nbDropLine'; bar.className = 'drag-line'; document.body.appendChild(bar); }
      const lr = $('#nbList').getBoundingClientRect();
      Object.assign(bar.style, { left: `${Math.round(lr.left + act.indent)}px`, width: `${Math.round(lr.width - act.indent)}px`, top: `${Math.round(act.y - 1.5)}px` });
      bar.hidden = false;
    } else if (bar) bar.hidden = true;
    const fid = at && at.kind === 'into' ? at.fid : '';
    if (fid === L.springFid) return;
    clearTimeout(L.spring);
    L.springFid = fid;
    const f = fid && (S.folders || []).find((x) => x.id === fid);
    if (f && isFolded(f)) {
      L.spring = setTimeout(() => {
        if (lift !== L || L.springFid !== fid) return;
        setFolded(fid, false);
        renderNbList();
        listDropMark(L, listDropAt(L, L.x, L.y));
      }, SPRING_MS);
    }
  }
  // 松手：放进文件夹（和以前一样走 /api/folders/move），或排到插入线那里（/api/folders/place）。提示带「撤销」，点了回到抓起时的地方
  function listDrop(L) {
    const at = L.at, o = L.o, home = L.home;
    if (!at || !home) return false;
    if (needPc()) return false; // 离线时挪不了（阶段 2b）：回到原处
    const fname = (fid) => ((S.folders || []).find((f) => f.id === fid) || {}).name || '';
    if (at.kind === 'into' && !fname(at.fid)) return false;
    const was = (o.nb && drawerOrder().holder.get(o.id)) || '', moved = at.kind === 'into' || at.into !== was;
    const req = at.kind === 'into' ? ['/api/folders/move', { nb: o.id, folder: at.fid }]
      : ['/api/folders/place', { id: o.id, into: at.into, after: at.after, before: at.before }];
    const said = at.kind === 'into' ? `已移入「${fname(at.fid)}」` : !moved ? '已调整顺序' : at.into ? `已移入「${fname(at.into)}」` : '已移出文件夹';
    listMove(req, said, async () => {
      try { await folderOp('/api/folders/place', { id: o.id, into: home.into, after: home.after, before: home.before }); } catch (e) { toast('无法移动：' + e.message, 4000); return; }
      revealCurrent();
      renderNbList();
      toast(!moved ? '已移回原处' : home.into ? `已移回「${fname(home.into)}」` : '已移回文件夹外', 2200);
    });
    return true;
  }
  async function listMove(req, said, undo) {
    try { await folderOp(req[0], req[1]); } catch (e) { toast('无法移动：' + e.message, 4000); renderNbList(); return; }
    revealCurrent();
    renderNbList();
    toast(said, 5000, '撤销', undo);
  }
  // 「⋯」里的「上移」「下移」：和同一层里上一个（dir 为 -1）、下一个换位置；挪完在它的新位置旁边重新打开菜单，可以接着点
  async function nbStep(nb, dir) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const O = drawerOrder(), into = O.holder.get(nb.id) || '', lst = into ? O.inF.get(into) || [] : O.top, k = lst.indexOf(nb.id), j = k + dir;
    if (k < 0 || j < 0 || j >= lst.length) return;
    const rest = lst.filter((i) => i !== nb.id), after = dir < 0 ? (rest[j - 1] || '') : lst[j];
    try {
      await folderOp('/api/folders/place', { id: nb.id, into, after, before: dir < 0 ? lst[j] : (rest[j] || '') });
    } catch (e) { toast('无法移动：' + e.message, 4000); return; }
    renderNbList();
    const more = [...document.querySelectorAll('#nbList .nb-item')].find((r) => r.dataset.nb === nb.id);
    const btn = more && more.querySelector('.nb-more');
    if (!btn) return;
    more.scrollIntoView({ block: 'nearest' });
    toggleNbMenu((S.nbList || []).find((x) => x.id === nb.id) || nb, btn);
  }

  async function folderOp(path, body) {
    const res = await (await api(path, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })).json();
    if (Array.isArray(res.folders)) S.folders = res.folders;
    if (Array.isArray(res.top)) S.top = res.top;
    return res;
  }

  // 放进文件夹（f 为 null 是移出）。放进去的是当前这本、那个文件夹又折叠着：展开它，免得当前这本看不见了
  async function moveToFolder(nb, f) {
    try {
      await folderOp('/api/folders/move', { nb: nb.id, folder: f ? f.id : '' });
    } catch (e) { toast('无法移动：' + e.message, 4000); return; }
    revealCurrent();
    renderNbList();
    toast(f ? `已移入「${f.name}」` : '已移出文件夹', 1800);
  }

  // 新建文件夹：起个名字（和新建本子一样，在一张卡片里写）；nb 给了就顺手把它放进去
  async function newFolder(nb) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const name = await askName('新建文件夹', '', '新建文件夹');
    if (name === null) return;
    try {
      await folderOp('/api/folders/new', nb ? { name, nb: nb.id } : { name });
    } catch (e) { toast('无法新建：' + e.message, 4000); return; }
    revealCurrent();
    renderNbList();
    toast(nb ? `已移入「${name}」` : `已新建文件夹「${name}」`, 2200);
  }

  async function renameFolder(f) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const name = await askName('文件夹改名', f.name, '改名');
    if (name === null || name === f.name) return;
    try { await folderOp('/api/folders/rename', { id: f.id, name }); } catch (e) { toast('无法修改：' + e.message, 4000); return; }
    renderNbList();
    toast(`已改名为「${name}」`, 2000);
  }

  // 删非空文件夹前问一句；删了以后里面的本子回到外面，本子本身不动
  async function deleteFolder(f) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const n = f.items.length; // 服务给抽屉的列表只含还在的本子
    if (n && !(await askLocal({ yes: '删除文件夹', text: `删除文件夹「${f.name}」？\n里面的 ${n} 本回到外面，本子本身不动。` }))) return;
    try { await folderOp('/api/folders/delete', { id: f.id, onlyEmpty: !n }); }
    catch (e) {
      if (!n && e.status === 409 && e.data?.folder?.items?.length) return deleteFolder(e.data.folder);
      toast('无法删除：' + e.message, 4000);
      return;
    }
    renderNbList();
    toast(`已删除文件夹「${f.name}」`, 2000);
  }

  // 起名字的卡片（新建文件夹、给文件夹或本子改名）：和「新建本子」同一种卡片，不用浏览器自带的输入框。返回写的名字，取消是 null
  function askName(title, value, action) {
    const card = $('#nameAsk'), input = $('#nameAskInput');
    if (S.nameAsk) S.nameAsk(null); // 上一张还开着：当作取消
    $('#nameAskTitle').textContent = title;
    $('#nameAskOk').textContent = action;
    input.value = value || '';
    card.hidden = false;
    setTimeout(() => { try { input.focus(); input.select(); } catch (e) { /* */ } }, 50);
    return new Promise((res) => {
      S.nameAsk = (v) => { S.nameAsk = null; card.hidden = true; res(v); };
    });
  }
  function answerName(ok) {
    if (!S.nameAsk) return;
    const v = $('#nameAskInput').value.trim();
    if (ok && !v) { toast('请输入名称', 1800); return; }
    S.nameAsk(ok ? v : null);
  }

  // 只在本地（不发给 AI）：在「这本发往」的列表里选（最下面那一项），选一个对话就取消。
  // 发送、整本发送都在平板上先拦下（服务端也拦）；设置记在电脑上
  async function setLocal(nb, on) {
    if (needPc()) return false; // 离线时做不了（阶段 2b）
    if (!nb) return false;
    try {
      await api('/api/notebook/setting', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nb: nb.id, key: 'local', value: on }) });
    } catch (e) { toast('无法设置：' + e.message); return false; }
    nb.local = on;
    const inList = (S.nbList || []).find((x) => x.id === nb.id);
    if (inList) inList.local = on;
    if (S.nb && S.nb.id === nb.id) {
      S.nb.local = on;
      if (S.card) refreshCard();
    }
    renderNbList();
    updateTargetRow();
    updateCheck(); // 「AI」按钮换成「只在本地」，或换回来
    toast(on ? `《${nb.title}》只在本地：不会发给 AI` : `《${nb.title}》可以发给 AI 了`, 2600);
    return true;
  }

  function localBlocked() {
    if (!S.nb || !S.nb.local) return false;
    toast(`《${S.nb.title}》当前只在本地；要发给 AI，请在侧边栏点「这本发往」选择对话`, 4000);
    return true;
  }

  async function openNotebook(id, idx, knownInfo) {
    const firstOpen = !S.nb;
    if (!firstOpen) await flushSave(); // 首次打开前已经等过补存，不能再被挂着的请求挡住
    let info = knownInfo;
    try { if (!info) info = await (await api('/api/notebook?nb=' + encodeURIComponent(id))).json(); } catch (e) {
      toast('无法打开这本：' + e.message);
      if (id !== 'scratch') return openNotebook('scratch', 0);
      return;
    }
    for (const [k, v] of Array.from(held)) { // 离开的那一本还没落下的：按页的键收着，下次打开时页序可能变了
      const j = k.lastIndexOf('#'), i = Number(k.slice(j + 1)), key = S.nb && k.slice(0, j) === S.nb.id ? keyOfIndex(i) : '';
      if (!key) continue;
      held.delete(k);
      stowInk(S.nb.id, key, genOfIndex(i), v);
    }
    S.nb = info;
    bringStowed(true);
    S.opens = (S.opens || 0) + 1; // 重新打开过几次：取批注的请求在路上时重开了，回来的按那一页的键和 gen 放（fetchPending，C19）
    carryOpened(id); // 带着走：记进最近开过的，连着电脑就在后台存一份（阶段 2b）
    updateCheck(); // 「AI」按钮换成这一本的样子（这本交过、还没走完的那一轮；只在本地）
    S.page = null; // 别把上一本的页当成这一本的相邻页
    flowReset();
    loadNewAns(); // 别的页有新回答的记号：换成这一本的
    // 这本上没选过就上下页接在一起、滑着翻；在抽屉、左上角或顶栏里选过「单页」的照选的来
    S.flow = info.flowSet ? Boolean(info.flow) : true;
    updateSegs();
    if (!(S.nbList || []).some((n) => n.id === id)) await loadNotebooks();
    revealCurrent(); // 这本在一个折叠着的文件夹里：抽屉里那个文件夹展开
    setNbTitle();
    updateTargetRow(); // 「这本发往」那一行换成这一本的（只在本地的写只在本地）
    renderNbList();
    await openPage(clamp(idx || 0, 0, info.pages - 1), firstOpen);
  }

  // 按页面数据摆纸：存下来的高度、正文区和页边宽度、向左向上扩出的纸
  function layoutPage() {
    const G = geomOf(S.page, S.idx);
    Object.assign(S, { baseH: G.baseH, storedH: G.storedH, pageH: G.pageH, W: G.W, M: G.M, TW: G.TW, X0: G.X0, Y0: G.Y0 });
    if (G.blank) repairMarkCaptions(S.page, G);
  }

  // 一页的纸（当前页和连续阅读的相邻页共用）：没转 / 转后的底图高度、存下来的高度、正文区和页边宽度、向左向上扩出的纸
  function geomOf(page, i) {
    const baseH0 = S.nb && S.nb.sizes && S.nb.sizes[i] ? S.nb.sizes[i].h : SCRATCH_H;
    const baseH = Turn.heightAt(page.rot, baseH0), storedH = Math.max(baseH, page.h || 0), Wp = W + (page.xw || 0);
    const Mp = needsMargin(page, Wp) ? M : 0;
    const G = { baseH0, baseH, storedH, pageH: storedH, W: Wp, M: Mp, TW: Wp + Mp, X0: -(page.ox || 0), Y0: -(page.oy || 0), rot: page.rot || 0, blank: blankNb() };
    if (G.blank) {
      // 相邻页随每次重画取几何，但只有切成当前页才能落笔；缓存项随切页换掉，不必逐帧遍历全页笔迹。
      const entry = S.flowCache.get(i);
      let b = entry?.page === page ? entry.inkBox : undefined;
      if (b === undefined) {
        b = null;
        for (const st of inkStrokes(page)) if (!st.erasedAt && st.pts.length) b = b ? unionBox(b, strokeBox(st)) : strokeBox(st);
        if (entry?.page === page) entry.inkBox = b;
      }
      coverBlankInk(G, page, b);
    }
    // 连续阅读的最后一页下面没有别的页：纸至少铺到屏幕底，和 fit() 里单页时的算法一样（「整页」适配时不铺）
    if (S.flow && S.fitMode !== 'page' && lastPage(i)) {
      const pad = S.collapsed ? 0 : 10;
      G.pageH = Math.max(G.storedH, Math.floor(G.Y0 + (VH - 2 * pad) * (G.TW - G.X0) / (VW - 2 * pad)));
    }
    return G;
  }
  const lastPage = (i) => Boolean(S.nb) && i === S.nb.pages - 1;

  async function openPage(i, firstOpen = false) {
    if (S.qLocal?.kind === 'readFix') S.qLocal.done(false);
    S.compare = false;
    stopReplay();
    if (S.page) rememberAnswers(S.idx, S.page); // 卡片的上一条、下一条跨页：这一页上有几条回答记下（answersAt）
    if (!firstOpen) await flushSave();
    if (S.flow && S.page && S.idx !== i) { // 连续阅读：离开的这页留着（数据、底图、撤销记录）
      S.flowCache.set(S.idx, { page: S.page, img: S.bgImg, url: S.bgUrl, undo: S.undo });
      S.undos.set(pageKey(), S.undo);
      S.bgUrl = null;
    }
    const cached = S.flow ? S.flowCache.get(i) : null;
    S.idx = i;
    S.baseH0 = S.nb.sizes && S.nb.sizes[i] ? S.nb.sizes[i].h : SCRATCH_H;
    S.baseH = S.baseH0;
    S.pageH = S.baseH;
    S.undo = S.flow ? S.undos.get(pageKey()) || (cached && cached.undo) || [] : [];
    closeCard(); // 翻页：卡片收起
    S.page = null;
    if (!S.online) updateStatus(); // 离开旧页后，等新页真正打开才有能存的纸
    if (S.bgUrl) { URL.revokeObjectURL(S.bgUrl); S.bgUrl = null; }
    S.bgImg = null;
    $('#pageNo').textContent = `${i + 1}/${S.nb.pages}`;
    updateChip();
    $('#prev').disabled = i <= 0;
    $('#next').disabled = i >= S.nb.pages - 1;
    let page, img;
    if (cached) {
      S.flowCache.delete(i);
      page = cached.page;
      img = cached.img;
      S.bgUrl = cached.url;
    } else {
      const key = pageKey();
      const k = jobKey(S.nb.id, keyAt(S.nb, i), i, nbGen(S.nb));
      if (pendingSaves.get(k)) {
        // 这一页有没存上的（存不上在重试、断网、补存仍在路上）：以存盘队列里那份为准，连着网和断网都一样，
        // 继续写要接在它后面（2026-12-14 修存盘丢字 F4；原来只对补存的这样，普通的从电脑取，没存上的字被旧页换掉）。
        // 等底图期间也有可能已经存好或另存：那时从电脑取
        const nb = S.nb;
        img = await loadBgImage(nb, i);
        if (key !== pageKey()) return;
        const job = pendingSaves.get(k);
        page = job ? pageFromQueue(job) : await fetchPage(nb, i);
      } else [page, img] = await Promise.all([fetchPage(S.nb, i), loadBgImage(S.nb, i)]); // fetchPage 记下这一页的键
      if (key !== pageKey()) return; // 用户已经翻走了
    }
    S.page = page;
    S.bgImg = img;
    layoutPage();
    fit(S.fitMode || 'width');
    showPage();
  }

  // 当前页换好之后：页码、按钮、记住位置、批注、提示条、缩略图、Claude 的新回复、连续阅读的相邻页。
  // 把 Claude 的回复落到相邻页时（S.landing）只是临时换过去又换回来：不报位置、不另去取待处理的回复
  function showPage() {
    const i = S.idx;
    $('#pageNo').textContent = `${i + 1}/${S.nb.pages}`;
    updateChip();
    showNewAns(); // 这一页看到了：它的「别的页有新回答」记号去掉
    $('#prev').disabled = i <= 0;
    $('#next').disabled = i >= S.nb.pages - 1;
    updateRedo(); // 换了一页：「恢复」按这一页的重做记录亮不亮
    if (!S.landing) {
      // key：这一页的键（2026-11-17），Claude 写到「平板当前那一页」时服务按它找
      // gen：文档页这一页是第几版时取的（2026-12-20 C19），AI 写到「平板当前那一页」时服务按它换到新版的键
      api('/api/where', { method: 'POST', body: JSON.stringify({ nb: S.nb.id, page: i, key: curKey() || undefined, gen: curKey() ? curGen() : undefined }), headers: { 'Content-Type': 'application/json' } })
        .catch(() => {});
      store.set('pos', { nb: S.nb.id, i });
    }
    renderAI();
    updateStatus(S.dirty ? '未保存' : '已保存');
    updateVerChip();
    if (!S.landing) updateTargetRow(); // 写回相邻页时临时切过去，用户还在原页。
    if (!$('#drawer').hidden) renderThumbs();
    if (!S.landing) processPending();
    ensureNeighbors();
  }

  // ------------------------------------------------------------ 书更新：原文件改了、这一页改了什么、对比旧版

  function pageChange() {
    const ch = S.nb && S.nb.changes, pi = S.nb && S.nb.pageInfo && S.nb.pageInfo[S.idx];
    if (!ch || !ch.pages || !pi || pi.pdf === null || pi.pdf === undefined) return null;
    return ch.pages[String(pi.pdf)] || null;
  }

  function updateVerChip() {
    const chip = $('#verchip'), act = $('#verAct'), nb = S.nb;
    chip.classList.remove('old');
    const pc = pageChange();
    if (nb && nb.kind === 'book' && !nb.sourceChanged && nb.hiddenMissing && !S.verHidden['src:' + nb.id]) {
      $('#verText').textContent = `原 PPT 有 ${nb.hiddenMissing} 张隐藏页未导入`;
      act.textContent = '重新转换';
      act.hidden = false;
      chip.dataset.kind = 'source';
      chip.hidden = false;
    } else if (nb && nb.kind === 'book' && nb.sourceChanged && !S.verHidden['src:' + nb.id]) {
      $('#verText').textContent = `原文件「${nb.source}」改过了`;
      act.textContent = '更新这本';
      act.hidden = false;
      chip.dataset.kind = 'source';
      chip.hidden = false;
    } else if (pc && !S.verHidden[verKey('page', nb)]) {
      chip.dataset.kind = 'page';
      if (pc.status === 'new') {
        $('#verText').textContent = nb.changes.undo ? '这一页是撤回后回来的' : '这一页是更新后新加的'; // 撤回换回去的不是新加的（2026-12-30）
        act.hidden = true;
      } else {
        const ch = nb.changes, [from, to] = ch.from && ch.to && ch.from !== ch.to ? diffNames(ch.from, ch.to) : ['', ''];
        $('#verText').textContent = S.compare ? `正在看更新前的旧版${from ? '（' + from + '）' : ''}` : `这一页更新时改过（${from ? `${from} → ${to}，` : ''}见橙框）`;
        act.textContent = S.compare ? '回到新版' : '对比旧版';
        act.hidden = false;
        chip.classList.toggle('old', S.compare);
      }
      chip.hidden = false;
    } else {
      chip.hidden = true;
    }
    // 这次换新版是 Claude 改文件后导入的（或刚撤回过一次）：提示条上带「撤回这次修改」（「再往回撤一次」）
    const ub = $('#verUndo'), ut = !chip.hidden && chip.dataset.kind === 'page' && !S.compare ? chipUndoText() : '';
    ub.textContent = ut;
    ub.hidden = !ut;
    placeVer();
    placeQ(); // 右上角的提示条出来、收起：顶上的卡片跟着让开
  }

  // 关掉的提示条记在哪个键下：「原文件改过了」按这本记；「这一页更新时改过」按这本的这一版记——
  // 关掉的是这一次更新的提示，之后再换新版（Claude 又改了、撤回了一次）照样出来（2026-11-14，阶段 C）
  function verKey(kind, nb) {
    nb = nb || S.nb;
    return kind === 'source' ? 'src:' + nb.id : `chg:${nb.id}@${nb.v || 0}`;
  }

  // 提示条上撤回按钮的字：这次换新版就是能撤回的那一次修改 →「撤回这次修改」；刚在平板上撤回过（换回去的）、还能往回撤 →「再往回撤一次」；
  // 别的情况（比如原文件是用户自己在电脑上改的、点了更新）不出，抽屉里这本那一行照样能撤回
  function chipUndoText() {
    const nb = S.nb, u = nb && nb.undo, ch = nb && nb.changes;
    if (!u || !ch) return '';
    if (ch.undo) return '再往回撤一次';
    return ch.edit && ch.edit === u.edit ? '撤回这次修改' : '';
  }

  // 右上角的提示条放在哪（2026-11-14，阶段 C：原来全屏时压在页面右上角）：全屏时和左上角那一排同一行、靠右，
  // 放不下就排在那一排下面；退出全屏时在顶栏下面靠右。挪到上面来的右下角那一条正好在那儿的话，排在它下面。
  // 顶上居中归问话卡片和小条（placeQ 让它们排在提示条下面）
  function placeVer() {
    const c = $('#verchip');
    if (c.hidden) return;
    const vw = document.documentElement.clientWidth, w = c.offsetWidth, h = c.offsetHeight;
    let top;
    if (S.collapsed) {
      const row = $('#chipRow').getBoundingClientRect();
      top = row.top + (row.height - h) / 2;
      if (row.right + 12 > vw - 10 - w) top = row.bottom + 6; // 和左上角那一排挤不下
    } else {
      top = $('#bar').getBoundingClientRect().bottom + 8;
    }
    const t = $('#tools');
    if (S.collapsed && t.offsetWidth) {
      const r = t.getBoundingClientRect();
      if (r.left < vw - 10 && r.right > vw - 10 - w && r.top < top + h && r.bottom > top) top = r.bottom + 6;
    }
    c.style.top = `${Math.round(Math.max(0, top))}px`;
  }

  // 改动的地方用橙色虚线框标出来（新版、旧版上都标）
  function markChanges() {
    const old = aiRoot.querySelector('.chg-marks');
    if (old) old.remove();
    const pc = pageChange();
    if (!pc || pc.status !== 'changed' || S.verHidden[verKey('page')]) return;
    const g = el('g', { class: 'ai-temp chg-marks' }, aiRoot);
    const m = Turn.between(0, S.page.rot || 0, S.baseH0); // 改动框按没转的页面算的
    for (const b0 of pc.boxes) {
      const b = Turn.box(m, b0);
      el('rect', { x: f1(b[0]), y: f1(b[1]), width: f1(b[2] - b[0]), height: f1(b[3] - b[1]), rx: 6, class: 'chg' }, g);
    }
  }

  async function toggleCompare() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const pc = pageChange();
    if (!pc || pc.old === null || pc.old === undefined) return;
    const key = pageKey();
    const img = await loadBgImage(S.nb, S.idx, !S.compare);
    if (key !== pageKey() || !img) return;
    S.compare = !S.compare;
    S.bgImg = img;
    redrawAll();
    renderAI();
    updateVerChip();
  }

  // 「已换成新版（…v48 → …v50）：第 2 页有改动」或「《例会》已更新：第 3 页有改动」
  function updateMessage(title, prev, text) {
    if (prev) {
      const [a, b] = diffNames(prev, title);
      return `已换成新版（${a} → ${b}）：${text}`;
    }
    return `《${shortTitle(title, [])}》已更新：${text}`;
  }

  // 改名：自己建的本子、推送本子改标题；导入的书连 PDF 文件一起改名，笔迹跟着走
  async function renameNotebook(target) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const nb = target || S.nb;
    if (!nb || !ownNb(nb)) return;
    const title = await askName('本子改名', nb.title, '改名');
    if (title === null || title === nb.title) return;
    try {
      await flushSave();
      const res = await (await api('/api/notebook/rename', { method: 'POST', body: JSON.stringify({ nb: nb.id, title }),
        headers: { 'Content-Type': 'application/json' } })).json();
      carryRenamed(nb.id, res.id); // 带着走的标记跟着新名字（阶段 2b）
      await loadNotebooks();
      if (S.nb && nb.id === S.nb.id) await openNotebook(res.id, S.idx); // 改的是正开着的这本
      toast(`已改名为「${res.title}」`, 2500);
    } catch (e) {
      toast('无法修改：' + e.message, 5000);
    }
  }

  async function deleteNotebook(target) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    hideMenu();
    // pad：没有电脑上原文件的本子（自己建的、推送本子），确认的话里不说文件
    const nb = target || S.nb, pad = nb && !nb.id.startsWith('book:');
    if (!nb || !ownNb(nb)) return;
    // 平板上没有找回的入口：电脑上是挪开留着（PDF 进 books/_已删除，笔迹文件夹改成 _deleted 开头），要找回得让 Claude 挪回来
    if (!(await askLocal({ yes: '删除这本', text: pad ? `删除「${nb.title}」？\n手写内容仍保留在电脑上，需要时可让 AI 找回。`
      : `删除《${nb.title}》？\n原文件和手写仍保留在电脑上，需要时可让 AI 找回。` }))) return;
    try {
      await flushSave();
      await api('/api/notebook/delete', { method: 'POST', body: JSON.stringify({ nb: nb.id }), headers: { 'Content-Type': 'application/json' } });
      await loadNotebooks();
      if (!S.nb || nb.id === S.nb.id) await openNotebook('scratch', 0); // 删的是正开着的这本：回到草稿本
      toast(`已删除「${nb.title}」`, 5000);
    } catch (e) {
      toast('无法删除：' + e.message, 5000);
    }
  }

  // 存回 PDF：手写和 AI 的批注作为标准 PDF 批注写进原文件（电脑上先留底，存完能撤回；再存时替换上次写的）
  async function savePdf() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const nb = S.nb;
    if (!nb || !nb.savePdf) return;
    if (!nb.saved) {
      const text = `把这本上的手写和 AI 的批注写进原文件「${nb.source}」？\n写入前会先备份原文件，存完能撤回；以后再存会替换上次写进去的。`;
      if (!(await askLocal({ yes: '写进原文件', text })) || S.nb !== nb) return;
    }
    toast(`正在存回 ${nb.source}…`, 60000);
    try {
      await flushSave();
      const res = await (await api('/api/book/save-pdf', { method: 'POST', body: JSON.stringify({ nb: nb.id }),
        headers: { 'Content-Type': 'application/json' } })).json();
      nb.saved = new Date().toISOString();
      // 存之前留了底：提示上带「撤回」（先在顶上问一句，和撤回 Claude 的修改同一套）
      if (res.undo) toast(savedMessage(res), 10000, '撤回', () => undoEdit());
      else toast(savedMessage(res), 6000);
      refreshBookInfo(); // 抽屉里这本那一行出「撤回上次修改」
    } catch (e) {
      toast('无法保存：' + e.message, 6000);
    }
  }

  function savedMessage(r) {
    const done = [`手写 ${r.ink} 处`];
    if (r.marks + r.notes) done.push(`AI 批注 ${r.marks + r.notes} 条`);
    const skip = [];
    if (r.outside) skip.push(`页边和加长纸上的 ${r.outside} 处`);
    if (r.blank) skip.push(`插入空白页上的 ${r.blank} 处`);
    if (r.outside_ai) skip.push(`AI 指着页面外的 ${r.outside_ai} 条`);
    const msg = `已存回 ${r.name}：${done.join('、')}` + (skip.length ? `（${skip.join('、')}无法写入 PDF）` : '');
    return msg + (r.unplaced ? `。第 ${r.unplaced_pages.join('、')} 页还有 AI 的 ${r.unplaced} 条回复尚未显示在纸上，未写入：翻到对应页面后再存一次` : '');
  }

  async function updateBook() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const nb = S.nb;
    if (!nb || nb.kind !== 'book') return;
    // 只有原文件真要先转换的（PPT、Word 等）才说要等（阶段 D2 修的：原来 PDF 也这么说）
    toast(`正在更新《${nb.title}》…` + (needsConvert(nb.source || '') ? '（PPT/Word 要先转换，稍等）' : ''), 180000);
    await flushSave();
    S.selfUpdate = nb.id;
    try {
      const body = JSON.stringify({ nb: nb.id });
      const res = await (await api('/api/book-update', { method: 'POST', body, headers: { 'Content-Type': 'application/json' } })).json();
      const r = await reopenFollow(res.id || nb.id); // 跟着原来那一页（2026-12-20 C19）
      const msg = updateMessage(res.title, res.prev, res.text);
      toast(r && r.gone ? `${msg}。${goneText()}` : msg, 8000);
    } catch (e) {
      toast('无法更新：' + e.message, 6000);
    }
  }

  // ------------------------------------------------------------ 撤回对原文件的上一次修改（2026-11-14，阶段 C；《产品定义》第 4 节）
  // 入口：右上角提示条上的「撤回这次修改」、抽屉里这本那一行的「撤回上次修改」、存回 PDF 后提示上的「撤回」。
  // 点了先在顶上问一句（和问话卡片同一种卡片）；文件在那次修改之后又改过的，那一句写明会连后来的改动一起回退、现在这份另留一份。
  // 确认后电脑上的文件回到修改之前（另存的那次：这本换回原文件，另存出来的留在电脑上），这本原地换回去；纸上那几条「已改」写成「已撤回」。
  // 不需要 Claude 在场；撤回后服务给改它的那个对话送一条简短的消息。

  async function undoEdit() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const nb = S.nb;
    if (!nb || nb.kind !== 'book' || S.undoing) return;
    let u;
    try {
      await flushSave();
      u = await (await api(`/api/book/undo?nb=${encodeURIComponent(nb.id)}`)).json();
    } catch (e) {
      toast('无法撤回：' + e.message, 6000);
      return;
    }
    if (S.nb !== nb) return;
    if (!u.can) { toast('没有可撤回的修改了', 3000); refreshBookInfo(); return; }
    toggleDrawer(false); // 顶上的卡片在抽屉底下：先收起抽屉
    if (!(await askLocal({ head: '撤回修改', text: undoQuestion(u), yes: '撤回' })) || S.nb !== nb) return;
    S.undoing = true;
    S.selfUpdate = nb.id;
    toast('正在撤回…', 180000);
    try {
      const res = await (await api('/api/book/undo', { method: 'POST', body: JSON.stringify({ nb: nb.id, id: u.id, changed: u.changed }),
        headers: { 'Content-Type': 'application/json' } })).json();
      await loadNotebooks();
      const r = await reopenFollow(res.id || nb.id); // 跟着原来那一页（2026-12-20 C19）
      toast(r && r.gone ? `${undoMessage(res)}。${goneText()}` : undoMessage(res), res.ok && !res.warning ? 8000 : 12000);
    } catch (e) {
      S.selfUpdate = null;
      toast('无法撤回：' + e.message, 8000);
      refreshBookInfo();
    } finally {
      S.undoing = false;
    }
  }

  // 撤回前问的那一句：平常的、另存的、存回 PDF 的；文件在那次修改之后又改过的，加上会连后来的改动一起回退、现在这份另留一份
  function undoQuestion(u) {
    if (u.kind === 'saveas') return `撤回对《${u.file}》的另存？平板上这本换回原文件《${u.back}》，另存出来的《${u.file}》留在电脑上，不删。`;
    const head = u.mode === 'savepdf' ? `撤回对《${u.file}》的上一次存回？电脑上的文件会回到存回之前。` : `撤回对《${u.file}》的上一次修改？电脑上的文件会回到修改之前。`;
    return head + (u.changed ? '\n这个文件在那次修改之后又改过，撤回会连后来的改动一起回退；会先备份当前版本，要用可以让 AI 找回。' : '');
  }

  // 撤回之后的一句话。撤回成了：说回到了哪里、还能不能再往回撤；没成（没有可撤的、那一版的留底用不了、写不回去）：
  // 中文界面照服务说的原话（比如文件正被 Word 开着，关掉再撤），英文界面按是哪一种出一句英文
  const UNDO_FAIL = {
    nothing: '没有可撤回的修改了',
    skipped: '那一版的备份已失效（可能被手动删了），这条记录已去掉；文件没动，再点撤回会接着撤更早的一次',
    failed: '无法撤回：文件可能正被 Word、PowerPoint 等程序开着，或者没有权限写；关掉后再撤。电脑上的文件没动',
  };
  function undoMessage(r) {
    const en = window.InkLang && window.InkLang.lang === 'en';
    if (!r.ok) {
      if (!en && r.action === 'failed' && r.message) return r.message;
      return UNDO_FAIL[r.action] || UNDO_FAIL.failed;
    }
    let msg = r.action === 'switched' && !r.summary ? `已撤回另存，但这本没能换回《${r.back || ''}》；《${r.file}》留在电脑上`
      : r.action === 'switched' ? `已撤回另存：这本换回了《${r.back || ''}》，《${r.file}》留在电脑上`
      : r.mode === 'savepdf' ? `已撤回：《${r.file}》回到了存回之前` : `已撤回：《${r.file}》回到了修改之前`;
    if (r.aside) msg += '；后来改过的版本已备份';
    if (r.action !== 'switched') msg += r.left ? `（还能再往回撤 ${r.left} 次）` : '（已无更早备份）';
    if (r.summary && r.summary.ink) msg += `。${r.summary.ink}`; // 那次修改去掉的页和上面的手写回来了没有（2026-12-30）
    if (r.warning) msg += en ? '' : `。${r.warning}`;
    return msg;
  }

  // 顶上问一句（和问话卡片同一张卡片、同一个位置，排在服务发来的卡片前面）：点操作按钮继续，点「取消」或点卡片外面就取消
  function askLocal(o) {
    return new Promise((res) => {
      if (S.qLocal) S.qLocal.done(false);
      const c = Object.assign({ id: 'local-' + uid(), kind: 'local', head: o.yes }, o);
      c.done = (v) => {
        if (S.qLocal !== c) return;
        S.qLocal = null;
        S.qShown = null;
        renderQ();
        res(Boolean(v));
      };
      S.qLocal = c;
      S.qMin = false;
      $('#toast').hidden = true; // 之前那句提示（比如「已更新」）已经过时了，别压在这一句上
      renderQ();
    });
  }

  // 回到前台（或别的设备撤回过）：重新问一下这本书的情况——原文件在电脑上改过了没有、还能不能撤回、哪几次撤回过。
  // 书本身换了版本（别处更新过）就整本重新打开
  async function refreshBookInfo() {
    const nb = S.nb;
    if (!nb || nb.kind !== 'book') return;
    let info;
    try { info = await (await api('/api/notebook?nb=' + encodeURIComponent(nb.id))).json(); } catch (e) { return; }
    if (S.nb !== nb) return;
    if (info.v !== nb.v || info.pages !== nb.pages) { await openNotebook(nb.id, S.idx); return; }
    for (const k of ['sourceChanged', 'undo', 'undone', 'changes', 'saved', 'savePdf', 'source']) nb[k] = info[k];
    updateVerChip();
    markChanges();
    renderAI();
    if (!$('#drawer').hidden) renderNbList();
  }

  // 书页和 Claude 推送的页面有背景图；草稿本没有
  async function loadBgImage(nb, i, old) {
    try {
      const r = await fetchBg(nb, i, old);
      if (!r) return null;
      S.bgUrl = r.url;
      return r.img;
    } catch (e) {
      toast('无法加载页面背景：' + e.message);
      return null;
    }
  }

  // 一页的底图：{img, url}（url 用完要放掉）；没有底图的页为 null
  async function fetchBg(nb, i, old) {
    const path = nb.kind === 'book' ? '/api/bookpage' : nb.kind === 'board' ? '/api/boardbg' : null;
    const pi = nb.pageInfo && nb.pageInfo[i];
    if (!path || (pi && pi.blank)) return null; // 插入的空白纸没有底图
    // v：书的版本（文件修改时间），书更新后地址变了，不会拿到缓存里的旧图
    // 推送页：b 是这一页是推送本子里推的第几张（图片地址按它分开，挪过页序后不会拿到缓存里别的页的图）
    const extra = nb.kind === 'book' ? `&v=${nb.v || 0}${old ? '&old=1' : ''}` : pi && pi.board != null ? `&b=${pi.board}` : '';
    const blob = await (await api(`${path}?nb=${encodeURIComponent(nb.id)}&i=${i}${extra}`)).blob();
    const url = URL.createObjectURL(blob);
    const img = new Image();
    img.src = url;
    await img.decode();
    return { img, url };
  }

  // ------------------------------------------------------------ 左侧抽屉：本子、页面缩略图、加页删页

  function toggleDrawer(show) {
    const d = $('#drawer');
    const on = show === undefined ? d.hidden : show;
    d.hidden = !on;
    if (!on) { closeFolderPick(); closeNbMenu(); }
    if (on) {
      closeCard(); // 开抽屉：卡片收起
      hideOfferBar(); // 屏幕上方「新文件」那一条：抽屉最上面就是那一组，收起
      S.thumbVer = Date.now();
      renderOffers();
      renderNbList();
      updateTargetRow();
      renderThumbs();
      updateSegs();
      $('#hiddenList').hidden = true;
    }
  }

  // 抽屉里「这本发往」那一行：点开选对话（某个项目的专用对话在这里绑一次），或选「不发给 AI（只在本地）」
  function updateTargetRow() {
    const normal = targetText(), choice = currentOnce(), target = nbTarget();
    $('#actTarget').textContent = targetRowHead() + normal + ' ▾';
    const session = choice && (S.sessions || []).find((s) => s.sid === choice.session.sid);
    const name = choice ? (session ? btnName(session) : `「${btnName(choice.session)}」（已断开）`)
      : S.nb?.local ? '只在本地' : target.pick ? '选对话' : target.s ? btnName(target.s) : normal;
    const tr = (s) => window.InkLang ? window.InkLang.t(s) : s;
    const liveName = choice ? session : !S.nb?.local && target.s;
    const label = (choice ? tr('这一次') + ' ' : '') + (liveName ? name : tr(name));
    for (const btn of document.querySelectorAll('.target-btn')) {
      btn.querySelector('.target-name').textContent = clip(label, 22);
      btn.classList.toggle('once', Boolean(choice));
      btn.title = tr('发往：') + label;
      btn.setAttribute('aria-label', btn.title);
    }
  }

  function renderThumbs() {
    const box = $('#thumbs');
    if (dragging('th')) { thumbsLate = true; return; } // 正拖着一张：松手后再重画
    box.innerHTML = '';
    if (!S.nb) return;
    updateCopyPageBtn();
    $('#thumbCount').textContent = `（${S.nb.pages} 页${S.nb.hidden ? `，已删 ${S.nb.hidden} 页` : ''}）`;
    for (let i = 0; i < S.nb.pages; i++) {
      const pi = (S.nb.pageInfo || [])[i] || {};
      const d = document.createElement('div'), blank = pi.blank && S.nb.kind !== 'scratch' && S.nb.kind !== 'pad';
      d.className = 'th' + (i === S.idx ? ' cur' : '') + (blank ? ' blank' : '') + (pi.hiddenSlide ? ' hid' : '');
      if (i !== S.idx && newAns.has(String(pi.key))) d.classList.add('new-ans'); // 别的页有新回答：右上角一个蓝点
      const img = document.createElement('img');
      img.loading = 'lazy';
      img.draggable = false; // 按住拖是换页序（dragThumb），不是把图片拖出去
      img.alt = `第 ${i + 1} 页`;
      if (!S.online && S.cfg && carryOn()) { // 离线：缩略图没带着，留个和这一页一样比例的空白（阶段 2b）
        d.classList.add('th-off');
        img.hidden = true;
        const sz = (S.nb.sizes || [])[i];
        d.style.aspectRatio = `${W} / ${(sz && sz.h) || SCRATCH_H}`;
      } else img.src = `${API_BASE}/api/thumb?nb=${encodeURIComponent(S.nb.id)}&i=${i}&${TOKEN ? 'd=' + encodeURIComponent(TOKEN) : 'k=' + encodeURIComponent(CODE)}&t=${S.thumbVer || 0}`;
      // 页码后面的小字：书里插进去的空白页写「空白」，PPT 的隐藏页写「隐藏页」（以前写在 style.css 的 content 里，英文界面换不了；阶段 E 挪到这里，i18n.js 照常换）
      const label = document.createElement('span');
      label.textContent = String(i + 1);
      for (const [on, tag] of [[blank, '空白'], [pi.hiddenSlide, '隐藏页']]) {
        if (!on) continue;
        const t = document.createElement('i');
        t.className = 'th-tag';
        t.textContent = tag;
        label.append(' ', t);
      }
      d.append(img, label);
      d.addEventListener('click', () => openPage(i));
      dragThumb(d, i);
      box.appendChild(d);
    }
    const cur = box.querySelector('.th.cur');
    if (cur) cur.scrollIntoView({ block: 'nearest' });
  }

  // 拖缩略图换页序（2026-11-16 用户定）：按住一张约半秒抓起（holdDrag），拖到两页之间，一条蓝色竖线标出会落在哪，松手页就挪到那里。
  // 拖回原处、拖到缩略图外面松手：回到原处，什么都不改。只有一页、回放书写过程、对比旧版时不能拖
  let thumbsLate = false, thumbBarEl = null;
  function dragThumb(d, i) {
    holdDrag(d, {
      kind: 'th',
      can: () => Boolean(S.nb && S.page) && S.nb.pages > 1 && !S.replay && !S.compare,
      ghost: (r) => {
        const g = d.cloneNode(true);
        g.classList.remove('cur', 'lifted');
        g.style.width = r.width + 'px';
        return g;
      },
      move: (L, x, y) => { L.slot = thumbSlot(x, y); thumbBar(L.slot, i); },
      drop: (L) => {
        const s = L.slot;
        if (!s || s.k === i || s.k === i + 1) return false; // 落在它自己前后的缝里：没挪地方
        movePage(i, s.k > i ? s.k - 1 : s.k);
        return true;
      },
      end: () => { thumbBar(null, i); if (thumbsLate) { thumbsLate = false; renderThumbs(); } },
    });
  }
  // 拖着的缩略图落在哪个缝里：k 是落下以后排在它前面的有几张（0 是第一页前面，n 是最后一页后面）；ref、side：竖线画在第 ref 张的
  // 左边（before）还是右边（after）。按行算（两列，同一行的几张 top 一样），行与行之间以中线为界。不在缩略图那一块上（四周各放宽一点）返回 null
  function thumbSlot(x, y) {
    const ths = [...$('#thumbs').querySelectorAll('.th')], br = $('#thumbs').getBoundingClientRect();
    if (!ths.length || x < br.left - 24 || x > br.right + 24 || y < br.top - 40 || y > br.bottom + 40) return null;
    const rows = [];
    ths.forEach((t, k) => {
      const r = t.getBoundingClientRect(), row = rows.find((w) => Math.abs(w.top - r.top) < 2);
      if (row) { row.items.push([k, r]); row.bottom = Math.max(row.bottom, r.bottom); } else rows.push({ top: r.top, bottom: r.bottom, items: [[k, r]] });
    });
    for (let w = 0; w < rows.length; w++) {
      const next = rows[w + 1];
      if (next && y > (rows[w].bottom + next.top) / 2) continue;
      for (const [k, r] of rows[w].items) if (x < r.left + r.width / 2) return { k, ref: k, side: 'before' };
      const k = rows[w].items[rows[w].items.length - 1][0];
      return { k: k + 1, ref: k, side: 'after' };
    }
    return null;
  }
  // 两张缩略图之间的蓝色竖线：拖着的第 from 张会落在这里；落下去不变（或指着缩略图外面）时不画
  function thumbBar(s, from) {
    const t = s && s.k !== from && s.k !== from + 1 ? $('#thumbs').querySelectorAll('.th')[s.ref] : null;
    if (!t) { if (thumbBarEl) thumbBarEl.hidden = true; return; }
    if (!thumbBarEl) {
      thumbBarEl = document.createElement('div');
      thumbBarEl.className = 'drag-bar';
      document.body.appendChild(thumbBarEl);
    }
    const r = t.getBoundingClientRect(), x = s.side === 'before' ? r.left - 4 : r.right + 4; // 缩略图之间隔 8 像素：画在正中
    Object.assign(thumbBarEl.style, { left: (x - 2) + 'px', top: r.top + 'px', height: r.height + 'px' });
    thumbBarEl.hidden = false;
  }

  // 挪页（拖缩略图放下、点提示里的「撤销」）：把第 from 页挪到第 to 页（to 按挪完以后的位置算）。只改页序，各页的笔迹文件不动、不改名。
  // 先存好手上的字，还有没存上的就不挪：存页是按页码存的，先挪了页，没存上的那份之后会存到别的页上。
  // 挪完眼前还是同一页（按页的键跟着走），页码跟着变；提示带「撤销」（挪回原位）
  async function movePage(from, to, undone) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const nb = S.nb, info = nb && nb.pageInfo;
    if (!nb || !info || !info[from] || S.replay || S.compare) return;
    const key = info[from].key;
    let res;
    try {
      await flushSave();
      if (S.nb !== nb) return;
      if (S.dirty || [...pendingSaves.values()].some((j) => j.nb === nb.id)) { toast('新写的字还没存好，存完再移动页面', 4000); return; }
      // gen：平板上的页序是第几版的；电脑上换了版就不挪（「第几页」在新版里不是同一处），平板打开新版
      res = await (await api('/api/page/move', { method: 'POST', body: JSON.stringify({ nb: nb.id, from, to, key, gen: nbGen(nb) }),
        headers: { 'Content-Type': 'application/json' } })).json();
    } catch (e) { opFailed(undone ? '无法移回：' : '无法移动：', e, 4000); return; }
    if (S.nb !== nb) return;
    relabelPages(res.notebook);
    if (undone) { toast(`已移回第 ${res.page + 1} 页`, 2200); return; }
    toast(`第 ${from + 1} 页已移到第 ${res.page + 1} 页`, 5000, '撤销', () => {
      if (!S.nb || S.nb.id !== nb.id) { toast('无法移回：已经换了本子', 3000); return; }
      if (nbGen(S.nb) !== nbGen(nb)) { toast('无法移回：这本已更新', 3000); return; } // 换过版：同一个键可能是别的页
      const k = (S.nb.pageInfo || []).findIndex((p) => p.key === key);
      if (k >= 0) movePage(k, Math.min(from, S.nb.pages - 1), true);
    });
  }

  // 页序变了（挪页；2026-11-17 起也包括别的设备插了页、删了页、挪了页，这台存页时才知道——syncOrder）：眼前这一页不换——页面数据、
  // 底图、撤销记录、缩放和位置都留着，只是页码跟着它的键变（眼前这一页的键按页面数据自己记着的，curKey）。
  // 按「本子#页码」记着的（连续阅读时各页另存的撤销记录、Claude 回了还没落下的、等滑到屏幕上再落的页）按页的键改到新页码；
  // 相邻页的缓存丢掉重取；存盘队列按页的键排，不用改。字迹确认卡片上的页号由服务按那一页的键现找：重新取一次
  function relabelPages(info) {
    remapOrder(info);
    S.baseH0 = info.sizes && info.sizes[S.idx] ? info.sizes[S.idx].h : SCRATCH_H;
    layoutPage();
    S.thumbVer = Date.now(); // 缩略图的地址按页码：换个版本号，不拿缓存里别的页的图
    showPage();
    redrawAll();
    loadCards();
  }

  // relabelPages 里换本子信息的那一半（不重画）：按「本子#页码」记着的改到新页码，相邻页的缓存丢掉，S.idx 跟着眼前这一页的键走；
  // 眼前这一页不在新的页序里了（在别处删除了），S.idx 停在原来的位置上（超出就是最后一页）。手上各页的键按它们自己记着的（keyOfIndex）
  function remapOrder(info) {
    const old = S.nb, oldKeys = (old.pageInfo || []).map((p, k) => keyOfIndex(k)), now = new Map((info.pageInfo || []).map((p, k) => [String(p.key), k]));
    const re = (pk) => {
      const at = pk.lastIndexOf('#');
      if (pk.slice(0, at) !== old.id) return pk;
      const j = now.get(oldKeys[Number(pk.slice(at + 1))]);
      return j === undefined ? null : `${old.id}#${j}`;
    };
    const undos = [...S.undos].map(([k, v]) => [re(k), v]).filter(([k]) => k);
    const hl = [...held].map(([k, v]) => [re(k), v, k]);
    for (const [k, v, was] of hl) if (!k) stowInk(old.id, oldKeys[Number(was.slice(was.lastIndexOf('#') + 1))], nbGen(old), v);
    const pp = [...S.pendingPages].map(re).filter(Boolean);
    const cur = now.get(oldKeys[S.idx]);
    S.nb = info;
    S.opens = (S.opens || 0) + 1; // 还在路上的取蓝字请求：回来以后按那一页的键放，不按原来的页码（fetchPending）
    flowReset();
    for (const [k, v] of undos) S.undos.set(k, v);
    held.clear();
    for (const [k, v] of hl) if (k) held.set(k, v);
    bringStowed(true); // 删掉的页还原了：那时没落下的蓝字也回来
    S.pendingPages.clear();
    for (const k of pp) S.pendingPages.add(k);
    S.idx = cur === undefined ? Math.min(S.idx, info.pages - 1) : cur;
  }

  async function pageOp(path, body) {
    await flushSave();
    return (await api(path, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })).json();
  }

  // 插页、删页、还原、复制一页办成以后：换上新的页序，翻到第 at 页。这期间电脑上换过版（服务已经按新旧页对照办在对的那一页上）：
  // 整本照换版那条路重新打开（没存上的、没落下的都换到新版的页），再翻到那一页
  async function showAfterOp(info, at) {
    if (nbGen(info) !== nbGen(S.nb)) {
      const key = String(((info.pageInfo || [])[at] || {}).key || '');
      if (!(await reopenFollow(info.id))) return;
      const j = S.nb.id === info.id && key ? indexOfKey(key) : -1;
      S.thumbVer = Date.now();
      if (j >= 0 && j !== S.idx) await openPage(j);
      return;
    }
    queueSave();
    remapOrder(info); // 取来了还没落下的蓝字按页的键跟到新页码
    S.undos.clear(); // 各页另存的撤销记录照旧作废
    S.page = null;
    S.thumbVer = Date.now();
    await openPage(at);
  }

  // 没办成：说原因。因为电脑上换了版（410 bookChanged）的，什么都没动，接着打开新版、跟着原来那一页，再点就是对的页
  function opFailed(what, e, ms = 4000) {
    const moved = Boolean(e.data && e.data.bookChanged && S.nb);
    toast(what + e.message, moved ? 6000 : ms);
    if (moved) reopenFollow(S.nb.id);
  }

  async function addPageAfter(orient) {
    if (!S.nb) return;
    if (offlineNow()) { await offlineInsert(orient); return; } // 离线：先在平板上加，连上后建到电脑上（阶段 2b）
    // 离线副本开着时带上操作编号：这一次连不上（请求可能其实到了电脑）转成离线插页时用同一个编号，重放不会多建一页
    const opId = carryOn() && !isTempNb(S.nb.id) && !isTempKey(curKey()) ? newOpId() : undefined;
    try {
      if (isTempNb(S.nb.id) || isTempKey(curKey())) throw new TypeError('offline'); // 插在还没建到电脑上的页后面：照离线的办
      // afterKey：眼前这一页的键（2026-11-17），页序在别处改过时服务照样插在它后面
      const res = await pageOp('/api/page/insert', { nb: S.nb.id, after: S.idx, orient, afterKey: curKey() || undefined, gen: curGen(), op: opId });
      await showAfterOp(res.notebook, res.page);
      toast(`已在第 ${res.page} 页后加了一张空白页`, 2000);
    } catch (e) {
      if (e instanceof TypeError && (carryOn() || store.get('offOps', false)) && S.nb) { await offlineInsert(orient, opId); return; } // 这一次连不上：照离线的办
      opFailed('无法添加：', e);
    }
  }

  // 左上角和顶栏上的「加页」：在这一页后面加一张和它同方向的空白页（这一页横着——转过的算转过以后——就加横版，否则竖版），
  // 翻过去。用的是抽屉里两个加页图标的同一个办法；这一页还没载入完时不动（还不知道它是横是竖）
  function addPageLikeThis() {
    if (!S.nb || !S.page) return;
    addPageAfter(S.baseH < W ? 'landscape' : 'portrait');
  }

  // 旋转这一页：底图、笔迹、AI 的批注一起转 90°（dir 1 右转，-1 左转），存下来；不进撤销，反向转回去
  async function rotatePage(dir) {
    if (!S.page || S.replay) return;
    closeCard();
    Turn.turnPage(S.page, dir, { h0: S.baseH0, mainW: S.W });
    S.undo = [];
    updateRedo(); // 重做记录跟着撤销记录清掉
    layoutPage();
    markDirty();
    fit(S.fitMode || 'width');
    renderAI();
    S.thumbVer = Date.now();
    await flushSave();
    if (!$('#drawer').hidden) renderThumbs();
  }

  async function deletePage() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    if (!S.nb) return;
    if (S.nb.pages <= 1) { toast('无法删除最后一页'); return; }
    // 先记住正在删的页；提示条和抽屉都按键还原，页序变了也不会还原错。
    // gen：这个键是第几版的（换过版以后同一个键是别的页，服务据此对照）
    const key = curKey(), gen = curGen(), nb = S.nb.id, i = S.idx;
    if (key) ownDeleted.add(key);
    try {
      const res = await pageOp('/api/page/delete', { nb, i, key: key || undefined, gen });
      if (S.nb?.id !== nb) return;
      await showAfterOp(res.notebook, Math.min(S.idx, res.notebook.pages - 1));
      toast(`已删除第 ${i + 1} 页`, 5000, key ? '还原' : '', () => restorePage(res.notebook.id, key, gen));
    } catch (e) { if (key) ownDeleted.delete(key); opFailed('无法删除：', e); }
  }

  // gen：删的时候（或列出已删的页时）这本是第几版；没有（空白本子、推送本子）就不带
  async function restorePage(nb, key, gen) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    try {
      const res = await pageOp('/api/page/restore', { nb, key, gen });
      ownDeleted.delete(key);
      goneTold.delete(key);
      if (S.nb?.id !== nb && S.nb?.id !== res.notebook.id) return;
      $('#hiddenList').hidden = true;
      await showAfterOp(res.notebook, res.page);
    } catch (e) { opFailed('无法还原：', e); }
  }

  async function showHidden() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    const box = $('#hiddenList');
    if (!box.hidden) { box.hidden = true; return; }
    const nb = S.nb.id;
    let list;
    try { list = await (await api(`/api/page/hidden?nb=${encodeURIComponent(nb)}`)).json(); } catch (e) { return; }
    if (S.nb?.id !== nb) return;
    box.innerHTML = '';
    if (!list.length) box.textContent = '这本没有已删除的页。';
    for (const h of list) {
      const row = document.createElement('div');
      row.className = 'hr';
      const t = document.createElement('span');
      t.textContent = h.label + (h.ink ? '（写过字）' : '');
      const b = document.createElement('button');
      b.textContent = '还原'; // 2026-11-16 夜以前叫「恢复」：「恢复」现在是撤销旁边那个按钮（重做）
      b.addEventListener('click', () => restorePage(nb, h.key, h.gen));
      row.append(t, b);
      box.appendChild(row);
    }
    box.hidden = false;
  }

  // ------------------------------------------------------------ 新建本子

  // f 给了（文件夹那一行上的「＋」，2026-11-18）：建在那个文件夹里。问的照旧（名字、纸张方向），卡片上多一行写着放进哪个文件夹
  function openNewNotebook(f) {
    toggleDrawer(false);
    S.newNbIn = f && f.id ? f.id : '';
    $('#newNbIn').textContent = S.newNbIn ? `建好放进文件夹「${f.name}」` : '';
    $('#newNbIn').hidden = !S.newNbIn;
    $('#newNbTitle').value = '';
    $('#newNbPaper').value = 'portrait';
    $('#newNb').hidden = false;
  }

  async function createNotebook() {
    const title = $('#newNbTitle').value.trim() || '新本子', fid = S.newNbIn || '';
    try {
      const body = { title, paper: $('#newNbPaper').value };
      if (fid) body.folder = fid;
      let info;
      if (carryOn()) body.op = newOpId(); // 这一次连不上转成离线新建时用同一个编号，重放不会多建一本
      try {
        if (offlineNow()) throw new TypeError('offline');
        info = await pageOp('/api/notebook/new', body);
      } catch (e) {
        if (!(e instanceof TypeError && carryOn())) throw e;
        // 离线（或这一次连不上）：先在平板上建，连上后建到电脑上（阶段 2b）
        const op = await offlineNewNotebook(title, body.paper, fid, body.op);
        if (!op) return;
        info = { id: op.nb, title, folder: fid && (S.folders || []).some((f) => f.id === fid) ? fid : '' };
      }
      $('#newNb').hidden = true;
      S.newNbIn = '';
      if (info.folder) setFolded(info.folder, false); // 收着的文件夹展开：抽屉里看得到新建的那本
      await loadNotebooks();
      await openNotebook(info.id, 0);
      const fname = ((S.folders || []).find((x) => x.id === info.folder) || {}).name;
      if (!fid) toast(`已新建「${info.title}」`, 2000);
      else if (fname) toast(`已在「${fname}」里新建「${info.title}」`, 2400);
      else toast(`已新建「${info.title}」（那个文件夹已经不在了，放在了外面）`, 4000);
    } catch (e) { toast('无法新建：' + e.message, 4000); }
  }

  // ------------------------------------------------------------ 存到平板

  function padName(nb) {
    if (nb.id === 'scratch') return window.InkLang.t('草稿本');
    if (pushNb(nb) && /^(Claude 推送|推送(?: · .+)?)$/.test(nb.title)) return window.InkLang.t(nb.title);
    return nb.title;
  }

  function pickPadOption(button) {
    for (const b of button.parentElement.querySelectorAll('.cp-opt')) {
      b.classList.toggle('on', b === button);
      b.setAttribute('aria-checked', String(b === button));
    }
  }

  function openPadAsk(nb) {
    const here = S.nb && S.nb.id === nb.id && S.page;
    if (!S.online && !here) {
      closePadAsk();
      toast('连不上电脑，现在存不了这一本');
      return;
    }
    S.padAsk = { nb, idx: S.idx, key: here ? curKey() : '', gen: here ? curGen() : undefined, online: S.online };
    $('#padAskTitle').textContent = `把《${padName(nb)}》存到平板`;
    const whole = $('#padScope [data-scope=nb]'), one = $('#padScope [data-scope=page]');
    one.textContent = `这一页（第 ${S.idx + 1} 页）`;
    $('#padScope').hidden = !here;
    whole.hidden = !S.online;
    pickPadOption(S.online ? whole : one);
    $('#padMode').hidden = !S.online;
    pickPadOption($('#padMode [data-mode=all]'));
    $('#padAskHint').textContent = S.online ? '存成一份 PDF。整本只含写过东西的页。'
      : '连不上电脑：只能由平板把眼前这一页存成 PDF，只有纸和你写的字，不含 AI 的蓝字。';
    $('#padAsk').hidden = false;
  }

  function closePadAsk() {
    S.padAsk = null;
    $('#padAsk').hidden = true;
  }

  function confirmPadAsk() {
    const a = S.padAsk;
    if (!a) return;
    const scope = $('#padScope .on').dataset.scope, mode = $('#padMode .on').dataset.mode;
    closePadAsk();
    saveToPad(a, scope, mode);
  }

  function handPadPdf(blob, name) {
    const a = document.createElement('a');
    a.download = name;
    a.href = URL.createObjectURL(blob);
    try {
      document.body.appendChild(a);
      a.click();
    } finally {
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 60000); // iPad 的预览可能要过一会儿才读取文件
    }
  }

  // JPEG 原样放进 PDF，每段写进去时记下字节数，xref 才能直接指到各对象。
  function jpegPagePdf(jpeg, width, height, pageW, pageH) {
    const parts = [], offsets = [0], encoder = new TextEncoder();
    let size = 0;
    function put(data) {
      const bytes = typeof data === 'string' ? encoder.encode(data) : data;
      parts.push(bytes);
      size += bytes.byteLength;
    }
    function object(body) {
      offsets.push(size);
      put(`${offsets.length - 1} 0 obj\n${body}`);
    }
    put('%PDF-1.4\n');
    put(Uint8Array.of(37, 226, 227, 207, 211, 10)); // 二进制 PDF 的标记行
    object('<< /Type /Catalog /Pages 2 0 R >>\nendobj\n');
    object('<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n');
    object(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pageW} ${pageH}] /Resources << /XObject << /Im 4 0 R >> >> /Contents 5 0 R >>\nendobj\n`);
    object(`<< /Type /XObject /Subtype /Image /Width ${width} /Height ${height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.byteLength} >>\nstream\n`);
    put(jpeg);
    put('\nendstream\nendobj\n');
    const draw = encoder.encode(`q\n${pageW} 0 0 ${pageH} 0 0 cm\n/Im Do\nQ\n`);
    object(`<< /Length ${draw.byteLength} >>\nstream\n`);
    put(draw);
    put('endstream\nendobj\n');
    const xref = size;
    put(`xref\n0 ${offsets.length}\n0000000000 65535 f \n`);
    for (const pos of offsets.slice(1)) put(String(pos).padStart(10, '0') + ' 00000 n \n');
    put(`trailer\n<< /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
    return new Blob(parts, { type: 'application/pdf' });
  }

  async function offlinePadPdf() {
    const w = paperW(), h = paperH(), scale = Math.min(2, 4096 / Math.max(w, h));
    const cv = document.createElement('canvas');
    cv.width = Math.max(1, Math.round(w * scale));
    cv.height = Math.max(1, Math.round(h * scale));
    try {
      const ctx = cv.getContext('2d');
      if (!ctx) throw new Error('无法生成页面图片');
      ctx.scale(cv.width / w, cv.height / h);
      ctx.translate(-S.X0, -S.Y0);
      // 只用已经在平板上的底图。书页转过、向左或向上加过纸，都照当前页的画法。
      paintPaper(ctx, { grid: true }, S.bgImg && S.bgImg.naturalWidth ? S.bgImg : null);
      for (const st of inkStrokes()) if (!st.erasedAt) drawStroke(ctx, st, inkOf(st));
      const jpeg = await new Promise(resolve => cv.toBlob(resolve, 'image/jpeg', 0.92));
      if (!jpeg || jpeg.type !== 'image/jpeg') throw new Error('无法生成页面图片');
      return jpegPagePdf(new Uint8Array(await jpeg.arrayBuffer()), cv.width, cv.height, Math.round(w * 100) / 100, Math.round(h * 100) / 100);
    } finally {
      cv.width = cv.height = 0; // 生成后就释放这张大画布，再存一次只需要 PDF
    }
  }

  async function saveToPad(a, scope, mode) {
    const online = S.online;
    toast('正在生成 PDF…');
    try {
      const here = S.nb && S.nb.id === a.nb.id;
      let blob;
      if (!online) {
        if (!here || !S.page || scope !== 'page' || a.key !== curKey()) throw new Error('连不上电脑，现在存不了这一本');
        blob = await offlinePadPdf();
      } else {
        if (here) {
          const err = await flushSave(a.nb.id);
          if (err) throw err;
          if (Array.from(pendingSaves.values()).some(job => job.nb === a.nb.id)) throw new Error('新写的字还没存好');
        }
        const q = new URLSearchParams({ nb: a.nb.id, scope, mode });
        if (scope === 'page') {
          q.set('i', a.idx);
          if (a.key) q.set('key', a.key);
          if (a.key && typeof a.gen === 'number') q.set('gen', a.gen);
        }
        const r = await api('/api/pad-pdf?' + q);
        blob = await r.blob();
      }
      const suffix = scope === 'page' ? ' ' + window.InkLang.t(`第${a.idx + 1}页`) : '';
      const name = padName(a.nb).replace(/[<>:"/\\|?*\x00-\x1f]/g, '_') + suffix + '.pdf';
      handPadPdf(blob, name);
      toast('PDF 已交给平板', 10000, '再存一次', () => {
        try { handPadPdf(blob, name); } catch (e) { toast('无法存到平板：' + e.message, 5000); }
      });
    } catch (e) {
      toast('无法存到平板：' + (e instanceof TypeError && online ? '连不上电脑' : e.message), 5000);
    }
  }

  // ------------------------------------------------------------ 复制这本、复制这一页（2026-11-18 用户提的：「还希望保留复制草稿纸的功能，
  // 这样可以更改批注或者留一份有标注一份没标注」；弹窗里定的「整本和单页都能复制，复制时选带什么」）
  // 一张卡片三选一：全部照样（默认）/ 不带 AI 的蓝字 / 只留黑笔；复制在电脑上做（server.py 的 copy_notebook、copy_page）。
  // 整本：副本排在原来那本后面、同一个文件夹里，顶上说一句带「打开」，不翻过去。一页：接在这一页后面、翻过去，顶上说一句带「撤销」
  // （撤销走删页那条路：删除新的那一页，在「显示已删的页」里还找得回来）。推送本子不能复制；书页、推送的页不能单独复制（底图对不上），
  // 抽屉里那个图标在这些页上灰着，点了说一句为什么

  // kind：'nb' 整本（nb 是抽屉列表里那一本）、'page' 眼前这一页
  function openCopy(kind, nb) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    if (kind === 'nb' && (!nb || pushNb(nb))) return;
    if (kind === 'page') {
      if (!S.nb || !S.page) return;
      const why = pageCopyBlocked();
      if (why) { toast(why, 4000); return; }
    }
    S.copyAsk = kind === 'nb' ? { kind, nb } : { kind, nbId: S.nb.id, key: curKey(), gen: curGen(), idx: S.idx };
    $('#copyAskTitle').textContent = kind === 'nb' ? `复制《${nb.title}》` : `复制第 ${S.idx + 1} 页`;
    $('#copyAskWhere').textContent = kind === 'nb' ? '副本排在原来那本后面，原来那本不动。' : '复制出的页接在这一页后面，复制完翻过去。';
    pickCopyMode('all');
    $('#copyAsk').hidden = false;
  }
  function pickCopyMode(mode) {
    for (const b of document.querySelectorAll('#copyAsk .cp-opt')) {
      const on = b.dataset.mode === mode;
      b.classList.toggle('on', on);
      b.setAttribute('aria-checked', String(on));
    }
  }
  function answerCopy(ok) {
    const a = S.copyAsk, sel = document.querySelector('#copyAsk .cp-opt.on');
    S.copyAsk = null;
    $('#copyAsk').hidden = true;
    if (!ok || !a) return;
    const mode = (sel && sel.dataset.mode) || 'all';
    if (a.kind === 'nb') copyNotebook(a.nb, mode);
    else copyPage(a, mode);
  }
  // 书页、推送的页不能单独复制：返回说给用户的一句；能复制返回 ''
  function pageCopyBlocked() {
    const pi = (S.nb && S.nb.pageInfo || [])[S.idx];
    if (!pi || pi.blank) return '';
    return S.nb.kind === 'book' ? '导入的文档页无法单独复制（可在「⋯」里复制整本）' : '推送的页不能复制';
  }

  async function copyNotebook(nb, mode) {
    const en = window.InkLang && window.InkLang.lang === 'en';
    // 副本的名字：「原名 副本」（英文界面「Name copy」），重名的服务再加 2、3……；草稿本按界面上的叫法
    const base = nb.id === 'scratch' ? (window.InkLang ? window.InkLang.t('草稿本') : '草稿本') : nb.title;
    try {
      const res = await pageOp('/api/notebook/copy', { nb: nb.id, mode, base, suffix: en ? 'copy' : '副本' });
      await loadNotebooks();
      toast(`已复制成《${res.title}》`, 6000, '打开', () => openNotebook(res.id, 0));
    } catch (e) { toast('无法复制：' + e.message, 5000); }
  }

  async function copyPage(a, mode) {
    if (!S.nb || S.nb.id !== a.nbId) { toast('已经换了本子', 2500); return; }
    try {
      // key：打开卡片时眼前那一页的键，页序在别处改过时服务照样复制的是它
      const res = await pageOp('/api/page/copy', { nb: a.nbId, page: a.idx, key: a.key || undefined, gen: a.gen, mode });
      if (!S.nb || S.nb.id !== a.nbId) return;
      const made = ((res.notebook.pageInfo || [])[res.page] || {}).key;
      await showAfterOp(res.notebook, res.page);
      toast('已复制这一页', 6000, '撤销', () => undoCopyPage(res.notebook.id, made, a.key, nbGen(res.notebook)));
    } catch (e) { opFailed('无法复制：', e, 5000); }
  }

  // 复制一页后的「撤销」：删除复制出的那一页（和删页一样能在「显示已删的页」里还原），翻回原来那一页
  async function undoCopyPage(nbId, made, from, gen) {
    if (!S.nb || S.nb.id !== nbId) { toast('已经换了本子', 2500); return; }
    if (!made) return;
    ownDeleted.add(made); // 删的时候刚写的几笔存进删除的这一页，不再提示
    try {
      const res = await pageOp('/api/page/delete', { nb: nbId, i: S.idx, key: made, gen });
      if (!S.nb || S.nb.id !== nbId) return;
      const back = (res.notebook.pageInfo || []).findIndex((p) => p.key === from);
      await showAfterOp(res.notebook, back >= 0 ? back : Math.min(S.idx, res.notebook.pages - 1));
      toast('已撤销复制', 2000);
    } catch (e) { ownDeleted.delete(made); opFailed('无法撤销：', e); }
  }

  // 抽屉里「复制这一页」那个图标：书页、推送的页上灰着（点了说一句为什么，长按照样看说明）
  function updateCopyPageBtn() {
    const b = $('#actCopyPage');
    if (!b) return;
    const off = Boolean(S.nb) && Boolean(pageCopyBlocked());
    b.classList.toggle('off', off);
    b.setAttribute('aria-disabled', String(off));
  }

  // ------------------------------------------------------------ 导入：浏览电脑上对话所在的文件夹

  const FILE_ICON = (ext) => (/^\.(pptx?|odp)$/.test(ext) ? '📊' : /^\.(png|jpe?g|svg|gif|webp|bmp|tiff?)$/.test(ext) ? '🖼' : '📄');

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes < 0) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let size = bytes, unit = 0;
    while (size >= 1024 && unit < units.length - 1) { size /= 1024; unit++; }
    return `${size.toFixed(unit >= 2 && size < 10 ? 1 : 0)} ${units[unit]}`;
  }

  async function openImport() {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    hideMenu();
    toggleDrawer(false);
    await refreshSessions();
    const sel = $('#isSession');
    sel.innerHTML = '';
    for (const s of S.sessions) { // 和「这本发往」同一套叫法：AI 的名字加文件夹名，同一个文件夹开着几个对话时加上最近打的那句话的开头
      const o = document.createElement('option');
      o.value = s.sid;
      o.textContent = sessName(s);
      sel.appendChild(o);
    }
    const t = effectiveTarget();
    if (S.sessions.some((s) => s.sid === t)) sel.value = t;
    $('#importSheet').hidden = false;
    browseTo('');
    S.zView = null; // Zotero 一栏每次打开面板都重新读（导入过的标记可能变了）
    showImportTab(store.get('importTab', 'folder'));
  }

  function showImportTab(tab) {
    store.set('importTab', tab);
    document.querySelectorAll('#importSheet .is-tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
    $('#isFolder').hidden = tab !== 'folder';
    $('#isZotero').hidden = tab !== 'zotero';
    if (tab === 'zotero' && !S.zView) zoteroTo({ q: $('#zq').value.trim() });
  }

  async function browseTo(path) {
    const sid = $('#isSession').value, list = $('#isList'), crumbs = $('#isCrumbs');
    list.innerHTML = '';
    crumbs.innerHTML = '';
    if (!sid) { list.append(NO_SESSION, ' ', '也可以从平板上传。'); return; }
    let d;
    try { d = await (await api(`/api/files?sid=${encodeURIComponent(sid)}&path=${encodeURIComponent(path)}`)).json(); } catch (e) {
      list.textContent = '无法打开这个文件夹：' + e.message;
      return;
    }
    // 路径：根文件夹 › 子文件夹 …，每一级都能点回去
    const parts = d.path ? d.path.split('/') : [];
    const link = (text, p) => { const a = document.createElement('a'); a.textContent = text; a.addEventListener('click', () => browseTo(p)); return a; };
    crumbs.appendChild(link(d.rootName, ''));
    parts.forEach((name, k) => { crumbs.append(' › '); crumbs.appendChild(link(name, parts.slice(0, k + 1).join('/'))); });
    const head = (text) => { const h = document.createElement('div'); h.className = 'is-head'; h.textContent = text; list.appendChild(h); };
    if (d.recent && d.recent.length) {
      head('最近改过的');
      for (const e of d.recent) list.appendChild(importRow(e, true));
      head('文件夹里');
    }
    if (!d.entries.length) head('这里没有能导入的文件（PDF、PPT、Word、EPUB、图片、Markdown 和纯文本）。'); // 和 server.py 的 IMPORT_KINDS 一样
    for (const e of d.entries) list.appendChild(importRow(e, false));
  }

  function importRow(e, showPath) {
    const row = document.createElement('div');
    row.className = 'is-item';
    const ico = document.createElement('span');
    ico.className = 'is-ico';
    ico.textContent = e.kind === 'dir' ? '📁' : FILE_ICON(e.ext);
    const nm = document.createElement('div');
    nm.className = 'is-name';
    nm.textContent = showPath ? e.path : e.name;
    row.append(ico, nm);
    if (e.kind === 'dir') {
      row.addEventListener('click', () => browseTo(e.path));
      return row;
    }
    const small = document.createElement('small');
    for (const part of [window.InkLang.t(whenText(e.mtime)), formatBytes(e.size)]) {
      if (part) small.appendChild(textSpan(part));
    }
    nm.appendChild(small);
    if (e.imported) {
      const b = document.createElement('span');
      b.className = 'is-badge' + (e.changed ? ' chg' : '');
      b.textContent = e.changed ? '有更新 ›' : '已导入 ›';
      row.appendChild(b);
      row.addEventListener('click', () => importFile(e));
    } else if (e.replace) {
      small.appendChild(textSpan(window.InkLang.t(`像是《${diffNames(e.name.replace(/\.[^.]+$/, ''), e.replace)[1]}》的新版`)));
      const rep = document.createElement('button');
      rep.textContent = '替换旧版';
      rep.className = 'primary';
      rep.addEventListener('click', (ev) => { ev.stopPropagation(); importFile(e, 'replace'); });
      const add = document.createElement('button');
      add.textContent = '导入为新本子';
      add.addEventListener('click', (ev) => { ev.stopPropagation(); importFile(e, 'new'); });
      row.append(rep, add);
    } else {
      row.addEventListener('click', () => importFile(e));
    }
    return row;
  }

  // 导入时纸上的提示：一律「正在导入 X…」，真要先转换的（PPT、Word 等，用电脑上的 Office）才说要等
  const needsConvert = (name) => /\.(pptx?|docx?|odp|odt|rtf)$/i.test(name);
  const importingText = (name) => `正在导入 ${name}…` + (needsConvert(name) ? '（要先转换，稍等）' : '');

  async function importFile(e, mode) {
    $('#importSheet').hidden = true; // 先关面板：「正在导入」的提示在草稿纸上，面板开着会盖住它
    toast(e.imported && !e.changed ? `正在打开 ${e.name}…` : importingText(e.name), 180000); // 导入过、原文件没改：只是打开那本
    try {
      await flushSave();
      const res = await (await api('/api/files/import', { method: 'POST', body: JSON.stringify({ sid: $('#isSession').value, path: e.path, mode }),
        headers: { 'Content-Type': 'application/json' } })).json();
      await openImported(res);
    } catch (err) {
      toast('无法导入：' + err.message, 6000);
    }
  }

  async function openImported(res) {
    $('#importSheet').hidden = true;
    await loadNotebooks();
    await openNotebook(res.nb, res.page || 0);
    toast(res.updated ? updateMessage(res.title, res.prev, res.summary) : res.opened ? `已打开《${res.title}》` : `已导入《${res.title}》`, 4000);
  }

  // ------------------------------------------------------------ 导入：Zotero 里的文献（电脑上 Zotero 的本机接口）

  // v：{q 搜索词, coll 分类, start 从第几篇起}；more 为 true 时接在已列出的后面（「再显示 30 篇」）
  async function zoteroTo(v, more) {
    v = Object.assign({ q: '', coll: '', start: 0 }, v);
    S.zView = v;
    const list = $('#zList'), crumbs = $('#zCrumbs');
    if (!more) { list.textContent = '正在加载 Zotero…'; crumbs.innerHTML = ''; }
    let d;
    try { d = await (await api(`/api/zotero?q=${encodeURIComponent(v.q)}&coll=${encodeURIComponent(v.coll)}&start=${v.start}`)).json(); } catch (e) {
      if (S.zView === v) list.textContent = e.message;
      return;
    }
    if (S.zView !== v) return; // 等的时候又搜了别的
    const head = (text) => { const h = document.createElement('div'); h.className = 'is-head'; h.textContent = text; list.appendChild(h); };
    if (!more) {
      list.innerHTML = '';
      const link = (text, to) => {
        const a = document.createElement('a');
        a.textContent = text;
        a.addEventListener('click', () => { $('#zq').value = ''; zoteroTo(to); });
        return a;
      };
      crumbs.appendChild(link('Zotero', {}));
      for (const c of d.path) { crumbs.append(' › '); crumbs.appendChild(link(c.name, { coll: c.key })); }
      if (v.q) crumbs.append(` › 搜索“${v.q}”`);
      const cols = document.createElement('div');
      for (const c of d.collections) cols.appendChild(zoteroDir(c));
      if (d.collections.length && v.coll) list.append(cols); // 分类里：子分类在前
      if (v.q) head(d.total ? `找到 ${d.total} 篇` : '没有找到');
      else if (!v.coll) head('最近添加');
      else if (!d.items.length) head('这个分类里没有文献');
      S.zItems = document.createElement('div');
      list.appendChild(S.zItems);
      if (d.collections.length && !v.coll) { head('分类'); list.append(cols); } // 首页：分类在最近添加后面
    }
    const old = list.querySelector('.is-more');
    if (old) old.remove();
    for (const e of d.items) S.zItems.appendChild(zoteroRow(e));
    if (d.items.length && d.start + d.items.length < d.total) {
      const b = document.createElement('button');
      b.className = 'is-more';
      b.textContent = `再显示 30 篇（共 ${d.total} 篇）`;
      b.addEventListener('click', () => zoteroTo(Object.assign({}, v, { start: v.start + 30 }), true));
      S.zItems.after(b);
    }
  }

  function zoteroDir(c) {
    const row = document.createElement('div');
    row.className = 'is-item';
    const ico = document.createElement('span');
    ico.className = 'is-ico';
    ico.textContent = '📁';
    const nm = document.createElement('div');
    nm.className = 'is-name';
    nm.textContent = c.name;
    row.append(ico, nm);
    row.addEventListener('click', () => { $('#zq').value = ''; zoteroTo({ coll: c.key }); });
    return row;
  }

  function zoteroRow(e) {
    const row = document.createElement('div');
    row.className = 'is-item' + (e.pdf ? '' : ' off');
    const ico = document.createElement('span');
    ico.className = 'is-ico';
    ico.textContent = '📄';
    const nm = document.createElement('div');
    nm.className = 'is-name';
    nm.textContent = e.title;
    const small = document.createElement('small');
    if (e.creators) small.appendChild(textSpan(e.creators, '', true));
    if (e.year) small.appendChild(textSpan(e.year));
    if (e.type) small.appendChild(textSpan(window.InkLang.t(e.type)));
    if (!e.pdf) small.appendChild(textSpan(window.InkLang.t('没有 PDF')));
    nm.appendChild(small);
    row.append(ico, nm);
    if (e.imported) {
      const b = document.createElement('span');
      b.className = 'is-badge' + (e.changed ? ' chg' : '');
      b.textContent = e.changed ? '有更新 ›' : '已导入 ›';
      row.appendChild(b);
    }
    row.addEventListener('click', () => (e.pdf ? importZotero(e) : toast('这篇在 Zotero 里没有 PDF', 2500)));
    return row;
  }

  async function importZotero(e) {
    $('#importSheet').hidden = true; // 先关面板，提示才看得见
    toast(e.imported && !e.changed ? `正在打开《${e.title}》…` : `正在导入《${e.title}》…`, 180000);
    try {
      await flushSave();
      const res = await (await api('/api/zotero/import', { method: 'POST', body: JSON.stringify({ key: e.key }),
        headers: { 'Content-Type': 'application/json' } })).json();
      await openImported(res);
    } catch (err) {
      toast('无法导入：' + err.message, 6000);
    }
  }

  async function uploadPdf(file) {
    if (needPc()) return; // 离线时做不了（阶段 2b）：按钮照旧在，点了说「连上电脑才能用」
    if (!file) return;
    $('#importSheet').hidden = true; // 先关面板，提示才看得见
    toast(importingText(file.name), 180000);
    try {
      const r = await api('/api/upload?name=' + encodeURIComponent(file.name), { method: 'POST', body: file });
      const { id } = await r.json();
      await loadNotebooks(id);
      await openNotebook(id, 0);
      toast(`已导入《${S.nb && S.nb.id === id ? S.nb.title : file.name}》`, 3000); // 和别处导入完的说法一样（原来写「已打开」）
    } catch (e) {
      toast('无法导入：' + e.message, 6000);
    }
  }

  // ------------------------------------------------------------ 整本发送、确认字迹

  // 整本发给 AI：服务器把这本里有新笔迹的页（onlyNew）或写过字的页都画成图，一起投递；各页的 ✓/× 决定由服务器从存好的页面里带上
  // others：这一页以外有新写的页（点「AI」时已经问过电脑；没给就再问一次）；tap：点「AI」那一刻（分段计时，见 prepSent），不带就不计
  // queued：重放排着的那一项时给（同 send）
  async function sendAll(onlyNew, others, viewport, tap, queued) {
    const sentPage = S.page, retry = () => S.page === sentPage && sendAll(onlyNew, others, viewport);
    if (!S.nb || S.sending || localBlocked() || (!queued && targetGone(retry))) return;
    const nbId = S.nb.id, key = curKey(), gen = curGen(), choice = queued ? null : currentOnce(), onceSid = queued ? queued.once || undefined : choice?.session.sid;
    S.sending = true;
    updateCheck();
    try {
      // 以前在小蓝点浮出的小卡片上写下、还没交的红字（旧数据）：这一页和别的有新写的页上的，都先收成卡片、存好，再交
      // （服务端按存好的页画图、挑要交的卡片）。纸上的短批注被红笔批过不再收成卡片（2026-11-18，见 followupsToCards）
      followupsToCards();
      await followupsElsewhere(others || (await newPages(queued)).others);
      await flushSave();
      const skip = await skipKeysFor(nbId, key, gen); // 这次不带的页：「不发了」的、还排着只发圈中的（2026-12-16）
      // key：眼前这一页的键——推送本子里几页一起交，按眼前这一页发往的对话算（2026-11-17）
      if (S.nb.id !== nbId || curKey() !== key || curGen() !== gen || (!queued && currentOnce() !== choice)) return;
      // gen：文档页眼前这一页是第几版时取的（2026-12-20 C19），服务按它把 key 和 skip_keys 换成新版的键
      const body = { nb: nbId, target: sendTargetArg(), once: onceSid, only_new: onlyNew, key: key || undefined, gen: key ? gen : undefined, size: S.size }; // size：回答要多长（2026-11-17）
      if (viewport) body.viewport = viewport;
      if (skip.length) body.skip_keys = skip;
      const res = await (await api('/api/send-all', { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })).json();
      prepSent(tap, res.id, 'send_all'); // 分段计时：点「AI」到拿到回话（悄悄发，不等）
      finishOnce(choice);
      startRound(res.id, nbId, res.target); // 「AI」按钮变成「已发送」
      sentNotice(sentAllText(res), res.more > 0 ? 5000 : 3000);
      catchUpSend(res.id);
      return { sent: true, keys: sentKeys(res) }; // 交出去了：带上服务说的这次交了哪几页（排着的那几页据此从队里拿掉）
    } catch (e) {
      if (e.data?.onceGone) finishOnce(choice);
      if (e.data?.bookChanged) { bookChanged(); return e; } // 这本换了版（2026-12-20 C19）：不是原对话断开
      if (!choice && !queued && e.status === 410 && (await refreshSessions(), targetGone(retry))) return e;
      sendFailed(e);
      return e;
    } finally {
      earlyRoundEvents.length = 0;
      S.sending = false;
      updateCheck();
    }
  }

  // 点「AI」：把上次交过之后写过的页交上去。只有这一页就整页交；别的页也有新写的，就一起交，不再问。
  // 这本只在本地：只提示，不发。上一轮还在走时也能再点（再交一次，按钮上显示新的这一轮）；只是交出去之前的这一小会儿不重复交
  async function check() {
    const tap = prepTap(); // 分段计时：这一次点「AI」的时刻，传给 send / sendAll（只为统计）
    const selection = lassoSel();
    const only = selection && new Set(lassoInk(selection).map((s) => s.id));
    lassoOff();
    if (!S.page || S.sending || S.checking) return;
    if (localBlocked()) return;
    skipDrop(S.nb.id, curKey()); // 用户在这一页自己点了「AI」：不再是「先不带的页」（2026-12-16）
    // 连不上电脑，或这一页、这本是离线新建、还没建到电脑上的：先排着，连上后自动交（2026-12-13 第四步第一批阶段 3）
    if ((!S.online || isTempNb(S.nb.id) || isTempKey(curKey())) && canQueueSend()) {
      if (!only?.size && !S.page.strokes.some((s) => !s.erasedAt) && !(S.page.ai || []).some((a) => !a.erasedAt)) { toast('这一页还没写字'); return; }
      return queueSend(only);
    }
    S.checking = true;
    try {
      const page = S.page, choice = currentOnce(), nbId = S.nb.id, key = curKey(), gen = curGen();
      const viewport = only?.size ? undefined : { ...visiblePageWindow(), w: VW, h: VH };
      if (!S.sessions.length) {
        const refreshed = await refreshSessions();
        if (page !== S.page || choice !== currentOnce()) return;
        if (refreshed && !S.sessions.length) { toast(NO_SESSION, 6000); return; }
      }
      let r;
      if (only?.size) r = await send(only, undefined, tap);
      else {
        const d = await newPages();
        if (page !== S.page || choice !== currentOnce()) return;
        // 擦掉的（连同「清除本页 AI 批注」清掉的）蓝字不算这一页上有东西
        if (!d.more && !S.page.strokes.some((s) => !s.erasedAt) && !(S.page.ai || []).some((a) => !a.erasedAt)) { toast('这一页还没写字'); return; }
        r = d.more ? await sendAll(true, d.others, viewport, tap) : await send(undefined, viewport, tap);
      }
      // 交出去了：这一页还排着的那一项（比如停着等回原页核对的）由这次替掉，不再另交一次（2026-12-16，暂定）
      if (r === true || r?.sent) await unqueuePage(nbId, key, gen);
      return r;
    } finally {
      S.checking = false;
    }
  }

  // ------------------------------------------------------------ 顶上的卡片：问话卡片、字迹确认卡片（2026-11-14，阶段 C）
  // 同一种卡片、排同一个队：Claude 用 ink_ask 发来的问题、结果，用 ink_confirm 问的字迹，按先后排，一次只显示一张，从屏幕顶上落下、居中。
  // 在卡片外的纸上落笔，卡片缩成顶上一小条（写着问的是什么、还有几张），点小条再展开；答了、点了「知道了」，这张消失，下一张落下。
  // 没答的记在电脑上（服务），刷新、重开页面还在；答过的平板上不留。

  async function loadCards() {
    const gen = ++S.qGen;
    // 两样各取各的：一样取不到（比如电脑上的服务还是没有问话卡片的旧版本）不连累另一样
    const list = (path) => api(path).then((r) => r.json()).then((v) => (Array.isArray(v) ? v : [])).catch(() => null);
    const [asks, confirms] = await Promise.all([list('/api/asks'), list('/api/confirms')]);
    if (!asks && !confirms) return; // 都没取到（连不上）：照旧显示手上的
    if (gen !== S.qGen) return; // 后发的那次已经回来了：这次的作废
    const keep = (kind) => S.cards.filter((c) => (kind === 'confirm' ? c.kind === 'confirm' : c.kind !== 'confirm')); // 这次没取到的那一样：先留着手上的
    S.cards = (asks || keep('ask')).concat(confirms ? confirms.map((c) => Object.assign({ kind: 'confirm' }, c)) : keep('confirm'))
      .filter((c) => !S.qDone.has(c.id)) // 刚在这里答掉的不再放回来（取列表的请求可能是答之前发出的）
      .sort((a, b) => (a.t || 0) - (b.t || 0));
    renderQ();
  }

  // 队首那一张：展开（卡片）或收着（小条）；换了一张才重新填内容（同一张不重填：写了一半的手写、输入框里的字不冲掉）。
  // 平板自己要问的一句（S.qLocal）排在最前面，答了才轮到服务发来的
  function renderQ() {
    const c = S.qLocal || S.cards[0] || null, box = $('#qcard'), bar = $('#qbar');
    if (!c) {
      box.hidden = true;
      bar.hidden = true;
      $('#qbarAll').hidden = true;
      S.qShown = null;
      S.qMin = false;
      S.qInk = null;
      markConfirmOnPage();
      return;
    }
    if (c === S.qLocal) S.qMin = false; // 平板自己问的一句不缩成小条（在纸上落笔就当「取消」）
    const fresh = S.qShown !== c.id, wasHidden = box.hidden;
    if (fresh) { fillQ(c); S.qShown = c.id; }
    box.hidden = S.qMin;
    bar.hidden = !S.qMin;
    fillQBar(c);
    updateQAll(c);
    placeQ();
    if (!S.qMin) {
      if (fresh || wasHidden) { box.classList.remove('qc-drop'); void box.offsetWidth; box.classList.add('qc-drop'); } // 从顶上落下来
      sizePads();
    }
    markConfirmOnPage();
  }

  function firstLine(s) { return (String(s || '').split(/\r?\n/).find((x) => x.trim()) || '').trim(); }

  // 「全部忽略（N 张）」：服务发来的卡片排着不止一张时，卡片底下左边和小条旁边各一个（N 是排着的张数）
  function updateQAll(c) {
    const n = S.cards.length, on = n > 1 && c && c !== S.qLocal, label = `全部忽略（${n} 张）`;
    const inCard = $('#qcAll');
    if (inCard) { inCard.hidden = !on; inCard.textContent = label; }
    const nearBar = $('#qbarAll');
    nearBar.hidden = !on || !S.qMin;
    nearBar.textContent = label;
  }

  // 忽略这一张问题卡片：不答了，这张消失、不算回答，下一张落下。Claude 还在等的会被告知用户忽略了；已经不等了的不往对话里送消息
  async function ignoreQ(c) {
    if (S.qBusy) return;
    S.qBusy = true;
    let gone = true;
    try {
      await api('/api/ask-ignore', { method: 'POST', body: JSON.stringify({ id: c.id }), headers: { 'Content-Type': 'application/json' } });
    } catch (e) {
      toast(e.message, 3000);
      gone = e.status === 404; // 别处已经答过、过期了：收走；连不上电脑：留着
    } finally {
      S.qBusy = false;
    }
    if (gone) dropQ(c.id);
  }

  // 全部忽略：一次清掉排着的所有卡片（不再问一句）：问题卡片按忽略算，字迹确认卡片按「看不清，跳过」算，结果卡片按点了「知道了」算
  async function ignoreAllQ() {
    if (S.qBusy || !S.cards.length) return;
    const ids = S.cards.map((x) => x.id);
    S.qBusy = true;
    try {
      await api('/api/cards/ignore-all', { method: 'POST', body: JSON.stringify({ ids }), headers: { 'Content-Type': 'application/json' } });
    } catch (e) {
      toast(e.message, 3000);
      S.qBusy = false;
      return;
    }
    S.qBusy = false;
    for (const id of ids) S.qDone.add(id);
    S.cards = S.cards.filter((x) => !ids.includes(x.id));
    S.qMin = false;
    renderQ();
    toast(`已忽略 ${ids.length} 张卡片`, 1800);
  }

  // 小条上的字：谁在问、问的开头（或结果的开头），还排着几张
  function fillQBar(c) {
    if (c === S.qLocal) { $('#qbarLead').textContent = c.head; $('#qbarText').textContent = ''; $('#qbarMore').textContent = ''; return; }
    const who = c.label || 'AI', more = S.cards.length - 1;
    $('#qbarLead').textContent = c.kind === 'confirm' ? `${who} 想确认字迹` : c.kind === 'result' ? `${who} 的结果：` : `${who} 问：`;
    $('#qbarText').textContent = c.kind === 'confirm' ? '' : clip(firstLine(c.kind === 'result' ? c.text : c.question), 20);
    $('#qbarMore').textContent = more > 0 ? `还有 ${more} 张` : '';
  }

  function qButton(label, id, fn, primary) {
    const b = document.createElement('button');
    b.textContent = label;
    if (id) b.id = id;
    if (primary) b.className = 'primary';
    b.addEventListener('click', fn);
    return b;
  }

  // 卡片的内容：问题（问的话、选项、手写那一小块纸）、结果（一段话、「知道了」）、字迹确认（照旧）、平板自己问的一句。
  // 卡片底下左边：问题卡片有「忽略」（不答了，这张消失、不算回答）；排着不止一张时另有「全部忽略（N 张）」。
  // 和右上角的「稍后」（收成小条、卡片还在）分在两头，免得点混（2026-11-14 用户在 iPad 上试过后定）
  function fillQ(c) {
    const head = $('#qcHead'), body = $('#qcBody'), foot = $('#qcFoot'), who = c.label || 'AI';
    body.textContent = '';
    foot.textContent = '';
    body.scrollTop = 0;
    S.qPad = [];
    S.qInk = null;
    S.confirmInputs = [];
    $('#qcard').dataset.kind = c.kind;
    $('#qcLater').hidden = c === S.qLocal;
    const left = document.createElement('span'); // 底下左边：忽略、全部忽略
    left.className = 'qc-left';
    const all = qButton('', 'qcAll', ignoreAllQ);
    all.className = 'qc-ign';
    all.hidden = true;
    if (c.kind === 'question') {
      const ign = qButton('忽略', 'qcIgnore', () => ignoreQ(c));
      ign.className = 'qc-ign';
      left.appendChild(ign);
    }
    if (c !== S.qLocal) left.appendChild(all);
    foot.appendChild(left);
    if (c.kind === 'local') { // 平板自己问的一句：先整句翻译，再分行显示
      head.textContent = c.head;
      const t = document.createElement('div');
      t.className = 'qc-local';
      const question = window.InkLang ? window.InkLang.t(c.text) : c.text;
      for (const line of question.split('\n')) { const d = document.createElement('div'); d.textContent = line; t.appendChild(d); }
      body.appendChild(t);
      foot.append(qButton(c.no || '取消', 'qcNo', () => c.done(false)), qButton(c.yes, 'qcYes', () => c.done(true), true));
      return;
    }
    if (c.kind === 'readFix') {
      head.textContent = '更正读法';
      fillConfirm(c, body, foot);
      return;
    }
    if (c.kind === 'confirm') { head.textContent = `${who} 想确认字迹`; fillConfirm(c, body, foot); return; }
    if (c.kind === 'result') {
      head.textContent = `${who} 的结果`;
      const t = document.createElement('div');
      t.className = 'qc-text';
      t.setAttribute('data-lang-keep', ''); // Claude 写的，不翻译
      fillText(t, c.text);
      body.appendChild(t);
      foot.appendChild(qButton('知道了', 'qcSeen', () => answerQ(c, {}), true));
      return;
    }
    head.textContent = `${who} 问你`;
    const mine = c.origin === 'server'; // 服务自己问的（改文件前问覆盖还是另存）：界面的话，英文界面跟着翻译；Claude 写的照原文
    const q = document.createElement('div');
    q.className = 'qc-q';
    if (!mine) q.setAttribute('data-lang-keep', '');
    fillText(q, c.question);
    body.appendChild(q);
    if (c.options.length) {
      const opts = document.createElement('div');
      opts.className = 'qc-opts';
      if (!mine) opts.setAttribute('data-lang-keep', ''); // Claude 写的选项，不翻译
      for (const o of c.options) {
        const b = document.createElement('button');
        b.textContent = o;
        // 点一个就是回答：那个按钮亮一下（白底加粗边框），随即交上去、卡片消失
        b.addEventListener('click', () => { if (S.qBusy) return; b.classList.add('on'); answerQ(c, { choice: o }); });
        opts.appendChild(b);
      }
      body.appendChild(opts);
    }
    if (c.write) {
      // 手写回答：卡片里一小块纸，用笔写（黑笔红笔都行，写出来都是黑字）；交的是这块纸上笔迹的图，不经过 iPad 的手写转文字
      const hint = document.createElement('div'), pad = document.createElement('canvas');
      hint.className = 'qc-padhint';
      hint.textContent = c.options.length ? '或者用笔写在下面' : '用笔写在下面';
      pad.className = 'qc-pad';
      pad.addEventListener('pointerdown', padDown);
      pad.addEventListener('pointermove', padMove);
      for (const t of ['pointerup', 'pointercancel', 'lostpointercapture']) pad.addEventListener(t, padUp);
      pad.addEventListener('touchmove', (e) => { if (e.cancelable) e.preventDefault(); }, { passive: false });
      body.append(hint, pad);
      foot.append(qButton('重写', 'qcRedo', () => { S.qPad = []; S.qInk = null; drawPad(); }), qButton('发送回答', 'qcSend', sendPad, true));
      updatePadBtns();
    }
  }

  // 答了这张（点了选项、交了手写、点了「知道了」）：交给电脑，这张消失，下一张落下来。
  // 交不上（连不上电脑）卡片留着可以再交；别处已经答过了、过期了（404）就收走
  async function answerQ(c, extra) {
    if (S.qBusy) return;
    S.qBusy = true;
    let gone = true;
    try {
      await Promise.all([
        api('/api/ask-answer', { method: 'POST', body: JSON.stringify(Object.assign({ id: c.id }, extra)), headers: { 'Content-Type': 'application/json' } }),
        new Promise((r) => setTimeout(r, extra.choice !== undefined ? 220 : 0)), // 点的那个选项亮一下再走
      ]);
      if (c.kind === 'question' && !S.cards.some((x) => x.id !== c.id)) toast('已告诉 AI', 1500); // 后面还有卡片落下来时不说（提示条会压在它上面）
    } catch (e) {
      toast(e.message, 3000);
      gone = e.status === 404;
    } finally {
      S.qBusy = false;
    }
    if (!gone) {
      document.querySelectorAll('#qcBody .qc-opts button.on').forEach((b) => b.classList.remove('on'));
      return;
    }
    dropQ(c.id);
  }

  function dropQ(id) {
    S.qDone.add(id);
    S.cards = S.cards.filter((x) => x.id !== id);
    S.qMin = false; // 下一张落下来
    renderQ();
  }

  // 缩成顶上一小条（在纸上落笔、点「稍后」）；点小条再展开。平板自己问的一句不缩
  function minQ() {
    if (!S.cards.length || S.qMin || S.qLocal) return;
    S.qMin = true;
    renderQ();
  }
  function expandQ() {
    if (!S.cards.length) return;
    S.qMin = false;
    renderQ();
  }

  // 卡片和小条的上沿：左上角那一排（全屏）、顶栏（退出全屏）、右上角的提示条、出问题时那一句、挪到屏幕上部的右下角那一条，都让开，排在它们下面；
  // 卡片最低到右下角那一条（左右和卡片有重叠时）上面为止，多了在卡片里滑。全屏时屏幕最顶上那一条归 Safari，不放东西（TOP_SAFE）
  // 屏幕上方「AI 生成了某某文件」那一条（阶段 D2）也在顶上：它先摆，卡片和小条排在它下面。
  // 手写回答正写到一半（S.qInk）时卡片不挪（挪了那一笔就断了），抬笔后再摆
  function placeQ() {
    placeOfferBar();
    const box = $('#qcard'), bar = $('#qbar');
    if (box.hidden && bar.hidden) return;
    if (S.qInk) { S.qPlaceLater = true; return; }
    S.qPlaceLater = false;
    const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
    const w = Math.min(560, vw - 32), L = (vw - w) / 2, R = L + w;
    let top = TOP_SAFE + 8, bottom = vh - 12;
    for (const sel of ['#chipRow', '#bar', '#verchip', '#trouble', '#awayTip', '#sendQ', '#offerBar', '#tools']) {
      const e = $(sel);
      if (!e || e.hidden || !e.getClientRects().length) continue;
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      // 新文件那一条刚出来时在做落下的动画（往上偏 14px）：按它停稳后的位置算
      const rb = sel === '#offerBar' ? e.offsetTop + e.offsetHeight : r.bottom;
      if (r.top < vh / 3) top = Math.max(top, rb + 8);
      else if (r.right > L && r.left < R) bottom = Math.min(bottom, r.top - 8);
    }
    box.style.top = bar.style.top = `${Math.round(top)}px`;
    box.style.maxHeight = `${Math.max(160, Math.round(bottom - top))}px`;
    // 小条旁边的「全部忽略（N 张）」：紧挨着小条的右边，放不下就排在小条下面（不放进小条里：点小条是展开）
    const all = $('#qbarAll');
    if (!all.hidden && !bar.hidden) {
      const r = bar.getBoundingClientRect(), aw = all.offsetWidth;
      if (r.right + 8 + aw <= vw - 8) Object.assign(all.style, { left: `${Math.round(r.right + 8)}px`, top: `${Math.round(r.top + (r.height - all.offsetHeight) / 2)}px` });
      else Object.assign(all.style, { left: `${Math.round(Math.max(8, r.right - aw))}px`, top: `${Math.round(r.bottom + 6)}px` });
    }
  }

  // -- 手写回答那一小块纸：笔写（「手指也能书写」时手指也写），坐标是这块纸上的屏幕像素
  function sizePads() {
    const pad = $('#qcBody .qc-pad');
    if (!pad || !pad.clientWidth) return;
    const dpr = window.devicePixelRatio || 1, w = Math.round(pad.clientWidth * dpr), h = Math.round(pad.clientHeight * dpr);
    if (pad.width !== w || pad.height !== h) { pad.width = w; pad.height = h; }
    drawPad();
  }
  // 发给 AI 的那张 PNG 照旧用原来的画法（发给 Claude 的图画法不变）；平板上显示用纸上同一种笔触（drawPad）
  function padStrokes(x, list) {
    x.strokeStyle = INK;
    x.fillStyle = INK;
    x.lineWidth = 2.6;
    x.lineCap = 'round';
    x.lineJoin = 'round';
    for (const p of list) {
      x.beginPath();
      if (p.length === 1) { x.arc(p[0][0], p[0][1], 1.6, 0, Math.PI * 2); x.fill(); continue; }
      x.moveTo(p[0][0], p[0][1]);
      for (let i = 1; i < p.length; i++) x.lineTo(p[i][0], p[i][1]);
      x.stroke();
    }
  }
  const PAD_PEN_W = 2.6 / Brush.PEN.w;
  function drawPad() {
    const pad = $('#qcBody .qc-pad');
    if (!pad) return;
    const x = pad.getContext('2d'), k = pad.width / Math.max(1, pad.clientWidth);
    x.setTransform(1, 0, 0, 1, 0, 0);
    x.clearRect(0, 0, pad.width, pad.height);
    x.setTransform(k, 0, 0, k, 0, 0);
    // 坐标是这块纸上的屏幕像素：线主体约 2.6 像素，和原来一样粗
    for (const p of S.qPad) Brush.draw(x, p, PAD_PEN_W, INK, true);
    if (S.qInk) Brush.draw(x, S.qInk.pts, PAD_PEN_W, INK, false);
    updatePadBtns();
  }
  function updatePadBtns() {
    for (const id of ['#qcSend', '#qcRedo']) { const b = $(id); if (b) b.disabled = !S.qPad.length; }
  }
  function padDown(e) {
    const pad = e.currentTarget;
    e.preventDefault();
    if (e.pointerType === 'touch' && !S.fingerDraw) return; // 手指（多半是搭着的手掌、手环）不写
    if (e.pointerType === 'pen') S.penAt = performance.now();
    if (S.qInk) { S.qPad.push(S.qInk.pts); S.qInk = null; } // 上一笔的抬笔没到：先收好
    sizePads();
    try { pad.setPointerCapture(e.pointerId); } catch (err) { /* 有些浏览器不支持 */ }
    const r = pad.getBoundingClientRect();
    // 点：[x, y, 轻重, 离落笔多少毫秒]（轻重、时刻只给平板上的笔触用：报轻重的笔照样分粗细，收笔的尖按抬笔前的快慢）
    S.qInk = { pid: e.pointerId, ts0: e.timeStamp, pts: [[r1(e.clientX - r.left), r1(e.clientY - r.top), pressureOf(e), 0]] };
    drawPad();
  }
  function padMove(e) {
    const st = S.qInk;
    if (!st || e.pointerId !== st.pid) return;
    const r = e.currentTarget.getBoundingClientRect(), evs = (e.getCoalescedEvents && e.getCoalescedEvents()) || [];
    for (const ev of evs.length ? evs : [e]) {
      const last = st.pts[st.pts.length - 1];
      const p = [r1(ev.clientX - r.left), r1(ev.clientY - r.top), pressureOf(ev), Math.max(last[3], Math.round(ev.timeStamp - st.ts0))];
      if (Math.hypot(p[0] - last[0], p[1] - last[1]) >= 0.5) st.pts.push(p);
    }
    drawPad();
  }
  function padUp(e) {
    const st = S.qInk;
    if (!st || e.pointerId !== st.pid) return;
    if (e.pointerType === 'pen') S.penAt = performance.now();
    S.qInk = null;
    S.qPad.push(st.pts);
    drawPad();
    if (S.qPlaceLater) placeQ(); // 写的时候顶上来了（或收起了）「新文件」那一条：这时再挪卡片
  }
  // 交手写回答：这块纸上的笔迹画成白底 PNG（两倍大）交上去
  function sendPad() {
    const c = S.cards[0], pad = $('#qcBody .qc-pad');
    if (!c || !pad || !S.qPad.length) return;
    const k = 2, cv = document.createElement('canvas');
    cv.width = Math.round((pad.clientWidth || 500) * k);
    cv.height = Math.round((pad.clientHeight || 140) * k);
    const x = cv.getContext('2d');
    x.fillStyle = '#fff';
    x.fillRect(0, 0, cv.width, cv.height);
    x.setTransform(k, 0, 0, k, 0, 0);
    padStrokes(x, S.qPad);
    answerQ(c, { image: cv.toDataURL('image/png') });
  }

  // 字迹确认卡片的内容（和以前一样）：哪一页（不是当前页就有「翻到那页」）、每处问的话、截图、候选、更正框（iPad 把手写转成文字）
  function fillConfirm(c, body, foot) {
    const onPage = S.nb && S.nb.id === c.nb && S.idx === c.page;
    const where = document.createElement('div');
    where.className = 'q';
    where.textContent = c.where;
    if (!onPage) {
      const go = document.createElement('button');
      go.textContent = '翻到那页';
      go.style.marginLeft = '8px';
      go.addEventListener('click', () => openNotebook(c.nb, c.page));
      where.appendChild(go);
    }
    const fixing = c.kind === 'readFix';
    if (!fixing) body.appendChild(where);
    c.questions.forEach((q, k) => {
      const row = document.createElement('div');
      row.className = 'cq';
      const t = document.createElement('div');
      t.className = 'q';
      // AI 没写问题时服务给的缺省问话（server.py CONFIRM_ASK）是界面的话：英文界面跟着翻译（这一块别的字是 AI 写的，i18n.js 不换）
      const ask = q.question === CONFIRM_ASK && window.InkLang ? window.InkLang.t(q.question) : q.question;
      t.textContent = `${c.questions.length > 1 ? k + 1 + '. ' : ''}${ask}`;
      if (fixing) t.setAttribute('data-lang-keep', '');
      row.appendChild(t);
      if (q.img) {
        const img = document.createElement('img');
        if (q.iw && q.ih) { // 先按截图的大小留好位置（最高 200）：图后到时卡片不跳高、按钮不挪
          img.style.width = `min(100%, ${Math.round(Math.min(q.iw, (200 * q.iw) / q.ih))}px)`;
          img.style.aspectRatio = `${q.iw} / ${q.ih}`;
        }
        if (fixing) img.src = q.img;
        else api(`/api/confirm-img?id=${c.id}&k=${k}`).then((r) => r.blob()).then((b) => { img.src = URL.createObjectURL(b); }).catch(() => img.remove());
        row.appendChild(img);
      }
      const input = document.createElement('input');
      input.setAttribute('autocomplete', 'off');
      row.appendChild(input);
      const fillOptions = (values) => {
        input.placeholder = values.length ? '都不对就在这里写（可以用笔直接写）' : '在这里写（可以用笔直接写）';
        if (!values.length) return;
        const opts = document.createElement('div');
        opts.className = 'opts';
        for (const o of values) {
          const b = document.createElement('button');
          b.textContent = o;
          b.addEventListener('click', () => {
            if (fixing) { c.done(o); return; }
            input.value = o;
            opts.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
            updateConfirmOk();
          });
          opts.appendChild(b);
        }
        input.addEventListener('input', () => {
          opts.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x.textContent === input.value));
        });
        input.before(opts);
      };
      fillOptions(q.options);
      if (fixing) {
        // 只补上候选，不重建输入框，以免丢掉用户已经写进来的字。
        c.options.then((result) => {
          if (S.qLocal !== c) return;
          q.recognition = result.recognition;
          fillOptions(result.options);
          updateConfirmOk();
          placeQ();
        }).catch((e) => {
          if (S.qLocal !== c) return;
          // 缺候选时不能存更正，仍可就眼前的原图点「读对了」，和笔迹一起排队存盘。
          toast(e instanceof TypeError ? '连不上电脑，暂时改不了读法' : e.message, 3000);
        });
      }
      const submit = () => fixing ? c.done(input.value) : answerConfirm();
      input.addEventListener('input', updateConfirmOk);
      input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) submit(); });
      S.confirmInputs.push(input);
      body.appendChild(row);
    });
    if (fixing) foot.append(qButton('不改', 'qcNo', () => c.done(false)),
      qButton('读对了', 'qcRight', () => c.done(true)));
    foot.appendChild(qButton(fixing ? '保存更正' : '回答', 'confirmOk',
      fixing ? () => c.done(S.confirmInputs[0].value) : answerConfirm, true));
    updateConfirmOk();
  }

  function updateConfirmOk() {
    const any = (S.confirmInputs || []).some((i) => i.value.trim()), ok = $('#confirmOk');
    if (ok && S.qLocal?.kind === 'readFix') { ok.disabled = !any || !S.qLocal.questions[0].recognition; return; }
    if (ok) ok.textContent = any ? '回答' : '看不清，跳过';
  }

  async function answerConfirm() {
    const c = S.cards[0];
    if (!c || c.kind !== 'confirm' || S.qBusy) return;
    const answers = S.confirmInputs.map((i) => ({ text: i.value.trim() }));
    S.qBusy = true;
    try {
      if (answers.some((a, i) => a.text && a.text === c.questions[i].guess)) await flushSave();
      await api('/api/confirm-answer', { method: 'POST', body: JSON.stringify({ id: c.id, answers }), headers: { 'Content-Type': 'application/json' } });
      if (S.nb?.id === c.nb && S.idx === c.page && answers.some((a, i) => a.text && a.text === c.questions[i].guess)) {
        await processPending();
        await flushSave();
      }
      if (!S.cards.some((x) => x.id !== c.id)) toast('已告诉 AI', 1500); // 后面还有卡片落下来时不说
    } catch (e) {
      toast(e.message, 3000);
      if (e.status !== 404) return; // 交不上（连不上电脑）：卡片留着可以再交；别处答过、过期了就收走
    } finally {
      S.qBusy = false;
    }
    dropQ(c.id);
  }

  // 字迹确认卡片问的那几处，在页面上用闪动的框标出来（卡片展开、问的就是这一页时）
  function markConfirmOnPage() {
    const old = aiRoot.querySelector('.confirm-marks');
    if (old) old.remove();
    const c = (S.cards || [])[0];
    if (!c || S.qLocal || c.kind !== 'confirm' || S.qMin || !S.nb || S.nb.id !== c.nb || S.idx !== c.page) return;
    const g = el('g', { class: 'ai-temp confirm-marks' }, aiRoot);
    for (const q of c.questions) {
      if (!q.bbox) continue;
      const b = q.bbox;
      el('rect', { x: f1(b[0] - 8), y: f1(b[1] - 8), width: f1(b[2] - b[0] + 16), height: f1(b[3] - b[1] + 16), rx: 8, class: 'confirm-mark' }, g);
    }
  }

  // ------------------------------------------------------------ AI 读到了什么（阶段 D2，《产品定义》第 3 节）
  // Claude 每次回都交红笔那几组和这次回应到的那几组的读法（ink_reply 的 read，anchor 填组号）。组会随用户接着写而变，笔迹 id 不变：
  // 平板落下时按那组的笔迹 id 记下这条读法属于哪几笔，page.reads 里一条是 { req, t, text, anchor, ids }。
  // 没带 anchor 的（以前的都是）、anchor 对不上这一页笔迹的：照旧存着，不显示。
  // 在「⋯」菜单里（全屏时在抽屉最下面）打开「AI 读到了什么」后，每条读法用小号灰色印刷体写在它那几笔的下面（下面挤着别的字就放到上面、
  // 再不行放右边），再点一次关掉；开关记在这台设备上。那几笔都擦掉了的不写；同一笔后来又交了新的读法，只写新的；读法跟着它那几笔走，
  // 不跟着变了的组走（接着在旁边写的字不算进去）。小灰字画在批注层上，手指轻点才打开更正卡片；读法原样显示。
  const READ_FS = 18, READ_LH = 22, READ_GAP = 5; // 字号、行高、离那几笔多远（页面单位）
  const READ_FAMILY = '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';

  function readEntry(it, T) {
    const r = withAuthor({ req: T.req, t: Date.now(), text: String(it.text || '') }, T); // 读法也记是谁读的（不算进「别的对话写的蓝字」）
    if (T.level) r.level = T.level;
    if (it.anchor) r.anchor = String(it.anchor);
    const ids = refIds(it, 'anchor', T); // 组编号（g3、g3:1）→ 那组的笔迹 id，只留这一页上有的
    if (ids) {
      r.ids = ids;
      const ref = String(it.anchor).trim().toLowerCase().replace(/^(\d+)$/, 'g$1');
      if (T.groups.get(ref)?.version) r.version = T.groups.get(ref).version;
    }
    return r;
  }

  // 新读法落下时清掉用不着的旧读法（阶段 E；以前 page.reads 只增不减，用久了越来越长）：一条旧读法所指的笔迹，每一笔都已经在比它新的
  // 读法（有字、带 ids 的）里，就清掉——readLabels 本来就「同一笔后来又交了读法，旧的不写」，这样的旧条目只是占地方。
  // 只看笔迹 id，不看擦没擦：擦掉、撤销擦除、撤销写字之后该写哪条，还是 readLabels 照原来的办法挑。不带 ids 的（以前的、整页的）不动
  function pruneReads(list) {
    const covered = new Set(), keep = [];
    for (let k = list.length - 1; k >= 0; k--) { // 从新到旧
      const r = list[k], ids = r && Array.isArray(r.ids) && r.ids.length ? r.ids : null;
      if (r?.reviewOnly && !r.fix) { keep.push(r); continue; }
      // 保留分过号的旧条目，后来即使重读或撤销，也不把这个号发给另一段。
      if (!r?.pid && !r?.fix && ids && ids.every((id) => covered.has(id))) continue;
      keep.push(r);
      if (ids && String(r.text || '').trim()) for (const id of ids) covered.add(id);
    }
    return keep.reverse();
  }

  const overlapArea = (a, b) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));

  // 这一页要写出来的读法和位置（页面坐标）：[{ x, y, w, h, lines, k }]，k 是那条在 page.reads 里的序号
  function readLabels(page) {
    const reads = page && Array.isArray(page.reads) ? page.reads : [];
    if (!reads.length) return [];
    const byId = new Map(inkStrokes(page).map((s) => [s.id, s])), claimed = new Set(), picked = [];
    const verified = new Set();
    if (reads.some(r => r?.fix)) {
      const reviewedGroup = new Map();
      for (const g of computeGroups(inkStrokes(page))) {
        for (const s of g.strokes) reviewedGroup.set(s.id, g);
      }
      for (const r of reads) {
        const fix = r?.fix, group = fix && reviewedGroup.get(fix.live?.[0]);
        if (!group || r.apart) continue;
        const version = readVersion(group.strokes);
        if (fix.version ? JSON.stringify(version) === JSON.stringify(fix.version)
          : version.length === fix.live.length && version.every(v => fix.live.includes(v[0]))) verified.add(r);
      }
    }
    // 先显示核对过且仍有效的读法；随后按原先的逆序排其余灰字。
    const order = reads.map((_, i) => i).reverse();
    if (verified.size) order.sort((i, j) => Number(verified.has(reads[j])) - Number(verified.has(reads[i])));
    for (const k of order) {
      const r = reads[k];
      if (!r || r.reviewOnly && !r.fix || !Array.isArray(r.ids) || !r.ids.length || !String(r.text || '').trim()) continue;
      const live = r.ids.map((id) => byId.get(id)).filter((s) => s && !s.erasedAt && s.pts.length);
      if (!live.length || live.some((s) => claimed.has(s.id))) continue;
      for (const s of live) claimed.add(s.id);
      if (r.apart) continue; // 套索只挪了这组的一部分：字分在了两处，这条读法先不写（也不让更早的读法顶上来），见 splitReads
      picked.push({ k, r, box: boxOf(live) });
    }
    if (!picked.length) return [];
    // 让开没擦掉的笔迹和 Claude 画在纸上的东西（和 AI 的批注找空白时让开的一样，见 roomObstacles），也让开先排好的小灰字
    const obs = roomObstacles(page), placed = [], out = [];
    measure.font = `${READ_FS}px ${READ_FAMILY}`;
    for (const p of picked.sort((a, b) => a.box[1] - b.box[1] || a.box[0] - b.box[0])) {
      const suffix = verified.has(p.r) ? ' · ' + window.InkLang.t(p.r.fix.confirmed ? '已确认' : '已更正') : '';
      const B = p.box, lines = wrapText(p.r.text.trim() + suffix, clamp(B[2] - B[0], 200, 560), READ_FS, READ_FAMILY);
      measure.font = `${READ_FS}px ${READ_FAMILY}`;
      const w = Math.ceil(Math.max(READ_FS, ...lines.map((l) => measure.measureText(l).width))) + 2, h = lines.length * READ_LH;
      let best = null;
      for (const [x, y] of [[B[0], B[3] + READ_GAP], [B[0], B[1] - READ_GAP - h], [B[2] + 12, B[3] - h]]) { // 正下方、正上方、右边
        const b = [x, y, x + w, y + h], n = obs.concat(placed).reduce((m, o) => m + overlapArea(b, o), 0);
        if (!best || n < best.n) best = { b, n };
        if (!n) break;
      }
      placed.push(best.b);
      out.push({ x: n1(best.b[0]), y: n1(best.b[1]), w, h, lines, k: p.k, hitScale: paperScale(p.r) });
    }
    return out;
  }

  function keepsReadFix(page, entry) {
    if (!entry.ids?.length || !page.reads?.some((r) => r?.fix)) return false;
    const live = liveIds(page), ids = new Set(entry.ids.filter((id) => live.has(id)));
    const prior = page.reads.slice().reverse().find((r) => r?.text && (!r.reviewOnly || r.fix) && r.ids?.some((id) => ids.has(id)));
    if (prior?.fix?.version && !prior.apart) {
      // 晚到的 AI 读法甚至可能只指一行；核对的是当前整组是否仍为用户看过的那一版。
      const group = computeGroups(inkStrokes(page)).find(g => g.strokes.some(s => ids.has(s.id)));
      return group && entry.ids.every(id => group.strokes.some(s => s.id === id))
        && JSON.stringify(prior.fix.version) === JSON.stringify(readVersion(group.strokes));
    }
    // 单页和整本投递对已擦笔迹的 ids 记法不同。以更正时可见的几笔为准，拆开、补笔后照旧取新读法。
    return Boolean(prior?.fix && !prior.apart && prior.fix.live.length === ids.size
      && prior.fix.live.every((id) => ids.has(id)) && prior.ids.filter((id) => live.has(id)).length === ids.size);
  }

  function recordReview(r, text, version, details) {
    if (r.fix && !r.pid) numberReviewed(S.page);
    const old = r.fix?.version || r.version;
    const members = version.map(v => v[0]);
    const changed = old ? JSON.stringify(old) !== JSON.stringify(version)
      : JSON.stringify((r.fix?.live || r.ids).slice().sort()) !== JSON.stringify(members);
    if (r.pid && changed || members.some(id => !r.ids.includes(id))) {
      // 原段已经作废；用户重新核对现在的字才另起一条。撤销后留着新号，旧读法重新按自己的版本判断。
      r = { ...r, ids: members, reviewOnly: true, t: Date.now() };
      delete r.pid;
      delete r.fix;
      delete r.cardId;
      S.page.reads.push(r);
    }
    const fix = { ...details, version, live: version.map(v => v[0]), guess: r.text };
    if (r.fix) fix.previous = r.fix;
    r.fix = fix;
    r.text = text;
    numberReviewed(S.page);
    pushUndo(readFixUndo(r));
  }

  function readFixUndo(r) {
    return { t: 'readFix', pid: r.pid, fix: r.fix, text: r.text, req: r.req, anchor: r.anchor, ids: r.ids, time: r.t };
  }

  function restoreReadFix(a, redo) {
    const r = S.page.reads.find((v) => v && (!a.pid || a.pid === v.pid) && v.req === a.req && v.anchor === a.anchor && v.t === a.time
      && v.ids?.length === a.ids.length && a.ids.every((id) => v.ids.includes(id)));
    if (!r || (r.fix?.id !== (redo ? a.fix.previous?.id : a.fix.id))) return;
    r.text = redo ? a.text : a.fix.guess;
    if (redo) r.fix = a.fix;
    else if (a.fix.previous) r.fix = a.fix.previous;
    else delete r.fix;
  }

  // 按画出来的屏幕位置找最近的一条；缩放和连续阅读都保留至少 44 像素的点按范围。
  function readHit(cx, cy) {
    if (!S.readsOn || S.replay || S.compare) return null;
    let best = null, distance = Infinity;
    for (const t of aiRoot.querySelectorAll('g.reads > .read')) {
      const b = t.getBoundingClientRect();
      if (!b.width || !b.height) continue;
      const dx = Math.abs(cx - b.left - b.width / 2), dy = Math.abs(cy - b.top - b.height / 2);
      const k = Number(t.dataset.hitScale) || 1;
      if (dx > Math.max(22, k * b.width / 2) || dy > Math.max(22, k * b.height / 2)) continue;
      const d = Math.hypot(Math.max(0, dx - b.width / 2), Math.max(0, dy - b.height / 2));
      if (d < distance) { best = t; distance = d; }
    }
    return best;
  }

  function openReadFix(label, cx, cy) {
    if (!S.readsOn || S.qLocal || S.replay || S.compare) return false;
    const k = Number(label.dataset.k), neighbor = label.parentNode.dataset.page;
    if (neighbor !== undefined) {
      const n = flowStrip().find((item) => item.i === Number(neighbor));
      if (!n || !activate(n.i, n.ent, n.D)) return false;
      // 相邻页现在成了当前页，让那一页的蓝点、短批注和建议钮也先接这一下。
      if (cx !== undefined && tapAiItem(cx, cy)) return true;
    }
    const page = S.page, r = page.reads[k];
    if (!r) return false;
    let strokes = inkStrokes().filter((s) => !s.erasedAt && r.ids.includes(s.id));
    if (!strokes.length) return false;
    // 整组读法被补写后，重新核对要让用户看到当前完整的组。单行锚点仍只给它原来的笔迹。
    if (!String(r.anchor).includes(':')) {
      const group = computeGroups(inkStrokes()).find(g => strokes.every(s => g.strokes.includes(s)));
      if (group) strokes = group.strokes.filter(s => !s.erasedAt);
    }
    const shotVersion = readVersion(strokes);
    const [x0, y0, x1, y1] = boxOf(strokes);
    const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
    const hw = Math.max(160, (x1 - x0) / 2 + 60), hh = Math.max(60, (y1 - y0) / 2 + 40);
    const shot = renderForAI({ x0: mx - hw, y0: my - hh, x1: mx + hw, y1: my + hh }, [], [], [x0, y0, x1, y1]);
    const q = { question: r.text, img: shot.crop, iw: shot.cropInfo.w, ih: shot.cropInfo.h, options: [] };
    const c = { id: uid(), kind: 'readFix', nb: S.nb.id, page: S.idx, questions: [q], head: '更正读法' };
    const args = { nb: c.nb, key: curKey(), gen: curGen(), req: r.req || '', anchor: r.anchor, text: r.text };
    c.options = api('/api/read-options', { method: 'POST', body: JSON.stringify(args),
      headers: { 'Content-Type': 'application/json' } }).then((res) => res.json());
    c.done = (value) => {
      if (S.qLocal !== c) return;
      const text = typeof value === 'string' && value.trim();
      if ((value === true || text && text !== q.question) && page === S.page && page.reads.includes(r) && r.text === q.question && !r.apart) {
        if (value !== true && !q.recognition) return;
        recordReview(r, value === true ? r.text : text, shotVersion, {
          id: uid(), at: Date.now(), ...(value === true ? { confirmed: true } : { recognition: q.recognition })
        });
        drawReads();
        markDirty();
        flushSave();
      }
      S.qLocal = null;
      renderQ();
    };
    closeCard();
    S.qLocal = c;
    renderQ();
    return true;
  }

  function paintReads(g, labels) {
    for (const L of labels) {
      const t = el('g', { class: 'read', 'data-k': L.k, 'data-hit-scale': L.hitScale }, g);
      t.setAttribute('role', 'button');
      t.setAttribute('tabindex', '0');
      t.setAttribute('aria-label', window.InkLang.t('更正读法') + ' ' + L.lines.join(''));
      t.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openReadFix(t); }
      });
      L.lines.forEach((ln, i) => {
        el('text', { x: f1(L.x), y: f1(L.y + i * READ_LH + (READ_LH - READ_FS) / 2 + READ_FS * 0.86), 'font-size': READ_FS }, t).textContent = ln;
      });
    }
  }

  // 当前页的小灰字（连续阅读时连同画出来的相邻页的）：只重画这几行，不动别的蓝字
  function drawReads() {
    const old = aiRoot.querySelector(':scope > g.reads');
    if (old) old.remove();
    if (S.readsOn && S.page && !S.replay) {
      const labels = readLabels(S.page);
      if (labels.length) paintReads(el('g', { class: 'reads' }, aiRoot), labels);
    }
    drawNeighborReads();
  }

  // 连续阅读：画出来的相邻页上的读法，也画在批注层上（往下挪 D），和相邻页上的圈号一样
  function drawNeighborReads() {
    const old = aiRoot.querySelector(':scope > g.nbr-reads');
    if (old) old.remove();
    if (!S.readsOn || !S.flow || !S.page || S.replay) return;
    const strip = flowStrip();
    if (!strip.length) return;
    const g = el('g', { class: 'nbr-reads' }, aiRoot);
    for (const n of strip) {
      const labels = readLabels(n.ent.page);
      if (labels.length) paintReads(el('g', { class: 'reads', transform: `translate(0 ${f1(n.D)})`, 'data-page': n.i }, g), labels);
    }
  }

  // 开、关「AI 读到了什么」（「⋯」菜单和抽屉最下面的两个勾选框是同一个开关）
  function setReads(on) {
    S.readsOn = Boolean(on);
    if (!S.readsOn && S.qLocal?.kind === 'readFix') S.qLocal.done(false);
    store.set('reads', S.readsOn);
    for (const id of ['#optReads', '#drReads']) $(id).checked = S.readsOn;
    drawReads();
    if (S.readsOn && S.page && !readLabels(S.page).length && !flowStrip().some((n) => readLabels(n.ent.page).length)) {
      toast('这一页还没有 AI 读过的字', 2600);
    }
  }

  // ------------------------------------------------------------ 新手引导（阶段 D2，《产品定义》第 7 节第 5 条）
  // 一屏标注：在真实的按钮旁各浮一个小标签（细线连到按钮），中间一张短说明（三种颜色、写完点「AI」、蓝字和圈号）；一屏看完，
  // 点「知道了」或落第一笔就消失。第一次打开出一次（记在这台设备上：guideSeen），之后在「⋯」菜单和抽屉最下面能再看。
  // 这一层不接点按（只有「知道了」接）：落笔照常写在纸上、点真实的按钮照常起作用，同时引导消失；搭在纸上的手指（手掌、手环）不算。
  // 标签贴着当时真在屏幕上的按钮：全屏时是左上角那一排和右下角那一条（拖到哪儿跟到哪儿），退出全屏时是顶栏和左侧工具栏；
  // 开着时每 0.4 秒量一次，按钮挪了、出来了、收起了就重排
  const GUIDE_TEXT = { menu: '本子和页面', turn: '翻页', pair: '单页 / 连续', add: '加一页', more: '更多', grip: '按住拖动', bars: '显示工具栏',
    full: '只留纸', pen: '黑笔', red: '红笔', eraser: '橡皮', lasso: '套索', undo: '撤销', redo: '恢复', size: '回答长短', target: '发往', check: '发给 AI' };
  const GUIDE_GAP = 10, GUIDE_ROW = 6, GUIDE_IN = 14; // 标签离按钮那一排多远、两排标签之间、标签从按钮中线往回伸进来多少

  // 当时在屏幕上的几组按钮：side 是标签放在哪边（top：顶上那一排的下面；tools：右下角那一条的上面或下面；rail：左侧工具栏的右边）
  function guideGroups() {
    if (S.collapsed) return [
      { side: 'top', panel: '#chipRow', items: [['menu', '#nbChip .chip-menu'], ['turn', '#chipPrev, #chipNext'], ['pair', '#chipPair'], ['add', '#chipAdd']] },
      { side: 'tools', panel: '#tools', items: [['grip', '#toolsGrip'], ['bars', '#toolsBars'], ['pen', '#tools [data-tool=pen]'], ['red', '#tools [data-tool=red]'],
        ['eraser', '#tools [data-tool=eraser]'], ['lasso', '#tools [data-tool=lasso]'], ['undo', '#toolsUndo'], ['redo', '#toolsRedo'], ['size', '#sizeBtn'], ['target', '#targetBtn'], ['check', '#check']] },
    ];
    return [
      { side: 'rail', panel: '#rail', items: [['pen', '#rail [data-tool=pen]'], ['red', '#rail [data-tool=red]'], ['eraser', '#rail [data-tool=eraser]'],
        ['lasso', '#rail [data-tool=lasso]'], ['undo', '#undo'], ['redo', '#redo'], ['full', '#fsBtn']] },
      { side: 'top', panel: '#bar', items: [['menu', '#drawerBtn'], ['turn', '#prev, #next'], ['pair', '#barPair'], ['add', '#barAdd'], ['size', '#barSize'], ['target', '#barTarget'], ['check', '#barCheck'], ['more', '#menuBtn']] },
    ];
  }

  // 这几个元素里看得见的那些在屏幕上合起来占的地方 [左, 上, 右, 下]；都看不见是 null
  function shownRect(sel) {
    let out = null;
    for (const e of document.querySelectorAll(sel)) {
      if (e.hidden || e.closest('[hidden]') || !e.getClientRects().length) continue;
      const r = e.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      out = out ? unionBox(out, [r.left, r.top, r.right, r.bottom]) : [r.left, r.top, r.right, r.bottom];
    }
    return out;
  }

  // 一段线（x1, y1 → x2, y2）有没有穿过框 b（四周再缩进 m）：沿线取点看
  function segHits(s, b, m = 2) {
    for (let i = 1; i < 40; i++) {
      const x = s[0] + ((s[2] - s[0]) * i) / 40, y = s[1] + ((s[3] - s[1]) * i) / 40;
      if (x > b[0] + m && x < b[2] - m && y > b[1] + m && y < b[3] - m) return true;
    }
    return false;
  }
  const boxesMeet = (a, b, m = 0) => a[0] < b[2] + m && b[0] < a[2] + m && a[1] < b[3] + m && b[1] < a[3] + m;

  function layoutGuide() {
    const G = S.guide;
    if (!G) return;
    const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
    const groups = guideGroups().map((gr) => ({ side: gr.side, pr: shownRect(gr.panel),
      items: gr.items.map(([key, sel]) => ({ key, r: shownRect(sel) })).filter((x) => x.r) }));
    const sig = JSON.stringify([vw, vh, S.collapsed, groups.map((gr) => gr.items.map((x) => [x.key, x.r.map(Math.round)]))]);
    if (sig === G.sig) return; // 按钮都没挪：不重排
    G.sig = sig;
    const tags = $('#guideTags'), lines = $('#guideLines'), tr = (s) => (window.InkLang ? window.InkLang.t(s) : s);
    tags.textContent = '';
    lines.textContent = '';
    lines.setAttribute('width', vw);
    lines.setAttribute('height', vh);
    const buttons = groups.flatMap((gr) => gr.items.map((x) => x.r)), panels = groups.map((gr) => gr.pr).filter(Boolean);
    const placed = [], minY = S.collapsed ? TOP_SAFE : 6;
    const tagOf = (key) => {
      const t = document.createElement('div');
      t.className = 'g-tag';
      t.dataset.for = key;
      t.textContent = tr(GUIDE_TEXT[key]);
      tags.appendChild(t);
      return t;
    };
    const put = (t, b, seg) => {
      Object.assign(t.style, { left: `${Math.round(b[0])}px`, top: `${Math.round(b[1])}px` });
      placed.push({ b, seg });
      el('line', { x1: f1(seg[0]), y1: f1(seg[1]), x2: f1(seg[2]), y2: f1(seg[3]), 'data-for': t.dataset.for }, lines);
      el('circle', { cx: f1(seg[0]), cy: f1(seg[1]), r: 2.5 }, lines);
    };
    // 一个标签能不能放在框 b、连线 seg：不出屏幕；不盖住按钮和那几排（条、栏）；不压别的标签；线不穿过别的标签和别的按钮，别的线也不穿过它
    // （线离别的标签至少留 3px：贴着标签边擦过去，看着像连在那个标签上）
    const fits = (b, seg, own) => b[0] >= 6 && b[2] <= vw - 6 && b[1] >= minY && b[3] <= vh - 6
      && !buttons.concat(panels).some((o) => boxesMeet(b, o, 3))
      && !placed.some((p) => boxesMeet(b, p.b, 4) || segHits(p.seg, b, -3) || segHits(seg, p.b, -3))
      && !buttons.some((o) => o !== own && segHits(seg, o));
    for (const gr of groups) {
      if (gr.side === 'rail') { // 左侧工具栏：标签就在每个按钮的右边，同一高度
        for (const x of gr.items) {
          const t = tagOf(x.key), w = t.offsetWidth, h = t.offsetHeight, cy = (x.r[1] + x.r[3]) / 2, x0 = (gr.pr ? gr.pr[2] : x.r[2]) + GUIDE_GAP;
          put(t, [x0, cy - h / 2, x0 + w, cy + h / 2], [x.r[2], cy, x0, cy]);
        }
        continue;
      }
      // 横着的一排：标签排在它下面（顶上那一排）或上面（右下角那一条，上面放不下就放下面），一排排往外排。
      // 这一排在屏幕左半边，标签都从按钮中线往右伸、从右往左排；在右半边，都往左伸、从左往右排：
      // 后排的标签伸向已经排好的那边，前面那些标签的边都在它的中线另一侧，它的连线竖着上去（下去）不会穿过它们，挤不下就上一排，排成两三排的锯齿。
      // 每个标签：先试正好的位置，一排排往外；都不行再在「标签还横跨按钮中线」的范围里左右挪（线还是竖的）；还不行才挪远（线斜着）
      const E0 = gr.pr || gr.items.reduce((a, x) => unionBox(a, x.r), gr.items[0].r);
      const dir = gr.side === 'top' || E0[1] - minY < 130 ? 1 : -1, E = dir > 0 ? E0[3] : E0[1];
      const mid = (x) => (x.r[0] + x.r[2]) / 2, toRight = (E0[0] + E0[2]) / 2 < vw / 2;
      const order = gr.items.slice().sort((a, b) => (toRight ? mid(b) - mid(a) : mid(a) - mid(b)));
      for (const x of order) {
        const t = tagOf(x.key), w = t.offsetWidth, h = t.offsetHeight, cx = mid(x), ay = dir > 0 ? x.r[3] : x.r[1];
        const base = toRight ? cx - GUIDE_IN : cx + GUIDE_IN - w;
        let hit = null;
        for (const pass of ['base', 'narrow', 'wide']) {
          for (let row = 0; row < 9 && !hit; row++) {
            const y0 = dir > 0 ? E + GUIDE_GAP + row * (h + GUIDE_ROW) : E - GUIDE_GAP - h - row * (h + GUIDE_ROW);
            for (let k = 0, kmax = { base: 0, narrow: Math.ceil(w / 2) + 2, wide: 160 }[pass]; k <= kmax && !hit; k++) {
              const s = (k % 2 ? 1 : -1) * Math.ceil(k / 2) * 4, x0 = base + s;
              if (pass === 'narrow' && (cx < x0 + 8 || cx > x0 + w - 8)) continue;
              const b = [x0, y0, x0 + w, y0 + h], seg = [cx, ay, clamp(cx, x0 + 8, x0 + w - 8), dir > 0 ? y0 : y0 + h];
              if (fits(b, seg, x.r)) hit = { b, seg };
            }
          }
          if (hit) break;
        }
        if (!hit) { // 实在放不下（屏幕太小、那一条拖到了角落里）：放在第一排、正对着按钮，宁可叠着也要有
          const y0 = dir > 0 ? E + GUIDE_GAP : E - GUIDE_GAP - h, x0 = clamp(cx - w / 2, 6, vw - 6 - w);
          hit = { b: [x0, y0, x0 + w, y0 + h], seg: [cx, ay, cx, dir > 0 ? y0 : y0 + h] };
        }
        put(t, hit.b, hit.seg);
      }
    }
    // 中间那张说明：放在屏幕中间（退出全屏时是纸那一块的中间），压到标签、连线就往上或往下挪
    const card = $('#guideCard'), w = card.offsetWidth, h = card.offsetHeight;
    measureStage();
    const top0 = S.collapsed ? TOP_SAFE : stageRect.top + 6, bottom0 = vh - 6, left = clamp(stageRect.left + (stageRect.width - w) / 2, 8, Math.max(8, vw - 8 - w));
    const want = clamp((top0 + bottom0 - h) / 2, top0, Math.max(top0, bottom0 - h));
    let top = want;
    for (let k = 0; k <= 120; k++) {
      const y = want + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * 8, b = [left, y, left + w, y + h];
      if (y < top0 || y + h > bottom0) continue;
      if (!placed.some((p) => boxesMeet(b, p.b, 10) || segHits(p.seg, b, -6))) { top = y; break; }
    }
    Object.assign(card.style, { left: `${Math.round(left)}px`, top: `${Math.round(top)}px` });
  }

  function openGuide() {
    hideMenu();
    toggleDrawer(false);
    closeCard();
    $('#targetPick').hidden = true;
    if (S.guide) return;
    S.guide = { sig: null };
    $('#guide').hidden = false;
    layoutGuide();
    S.guide.timer = setInterval(layoutGuide, 400);
  }

  // 收起引导（点了「知道了」、落了笔、点了别的按钮）：记下看过了，这台设备上以后不再自己出来
  function closeGuide() {
    if (!S.guide) return;
    clearInterval(S.guide.timer);
    S.guide = null;
    $('#guide').hidden = true;
    store.set('guideSeen', true);
  }

  // ------------------------------------------------------------ 新文件提示（阶段 D2，《产品定义》第 7 节第 5 条）
  // 插件在对话每轮结束时把对话文件夹里新生成的文件报给电脑（/bridge/offer），电脑记在 data/offers.json，有新的就发 offers 事件（带文件名）。
  // 平板上：屏幕上方出一条「AI 生成了某某 [导入] [忽略]」，约 8 秒后自己收起；一次来了几个合成一条（「AI 生成了某某 等 N 个文件」
  // [在抽屉里看] [忽略这 N 个]），还开着时又来了也并进这一条、重新计时，不叠好几条。抽屉开着时不出这一条（抽屉最上面就是那一组）。
  // 没处理的列在抽屉最上面的「新文件」一组（条数多时这一组限高、在里面滑，不把下面那两组开关挤下去），☰ 上带一个小圆点。
  // 电脑说它是某本的原文件改过了（update）或像某本的新版本（replace）时，按钮写清做什么、去哪：「更新《某本》」「替换《某本》」「另加一本」。
  // 导入：电脑把它导入成一本（图片、单页 PDF 也自己成一本），平板打开它；没成就说一句属实的话。这一条出现、收起都不碰纸上正在写的那一笔
  // （那一笔在落笔时就把笔「抓」在纸上了，之后条出来、收起都只是挪别的东西；顶上的问话卡片里手写回答写到一半时卡片不挪，写完再挪）
  const offerKey = (o) => `${o.id}@${o.mtime || 0}`; // 同一个文件又生成了一次（电脑那边还是那一条、时间变了）：算新来的

  // 取一次待处理的新文件；fresh：这是插件刚报上来的（offers 事件带着文件名），没见过的那几个在屏幕上方出一条
  async function loadOffers(fresh) {
    let list;
    try { list = await (await api('/api/offers')).json(); } catch (e) { return; }
    if (!Array.isArray(list)) return;
    list = list.filter((o) => o && o.id && o.name).sort((a, b) => (b.t || 0) - (a.t || 0));
    const news = fresh ? list.filter((o) => !S.offerKeys.has(offerKey(o))) : [];
    for (const o of list) S.offerKeys.add(offerKey(o));
    S.offers = list;
    renderOffers();
    if (S.offerBar) { // 条上那几个里已经处理掉的（在抽屉里、在别的设备上）：拿掉，都没了就收起
      const keep = S.offerBar.items.map((o) => list.find((x) => x.id === o.id)).filter(Boolean);
      if (!keep.length) hideOfferBar();
      else if (keep.length !== S.offerBar.items.length) { S.offerBar.items = keep; fillOfferBar(); }
    }
    if (news.length) showOfferBar(news);
  }

  // 一条新文件的几个做法：原文件改过了的只有「更新《那本》」；像某本新版本的「替换《那本》」或「另加一本」；别的「导入」
  function offerActions(o) {
    if (o.update) return [{ label: `更新《${o.update}》`, mode: 'update' }];
    if (o.replace) return [{ label: `替换《${o.replace}》`, mode: 'replace' }, { label: '导入为新本子', mode: 'new' }];
    return [{ label: '导入', mode: null }];
  }

  function offerButton(label, primary, fn, cls) {
    const b = document.createElement('button');
    b.textContent = label;
    if (primary) b.classList.add('primary');
    if (cls) b.classList.add(cls);
    b.addEventListener('click', (e) => { e.stopPropagation(); fn(); });
    return b;
  }
  function textSpan(text, cls, keep) {
    const s = document.createElement('span');
    s.textContent = text;
    if (cls) s.className = cls;
    if (keep) s.setAttribute('data-lang-keep', ''); // 文件名、对话的文件夹名：不翻译
    return s;
  }

  // 抽屉最上面的「新文件」一组和 ☰ 上的小圆点：没有待处理的就都不出
  function renderOffers() {
    const n = S.offers.length, list = $('#offerList');
    for (const d of document.querySelectorAll('.new-dot')) d.hidden = !n;
    $('#offerBox').hidden = !n;
    list.textContent = '';
    if (!n) return;
    $('#offerHead').textContent = `新文件（${n}）`;
    $('#offerAll').hidden = n < 2;
    for (const o of S.offers) {
      const row = document.createElement('div'), top = document.createElement('div'), meta = document.createElement('div'), acts = document.createElement('div');
      row.className = 'of-item';
      row.dataset.id = o.id;
      top.className = 'of-top';
      top.append(textSpan(FILE_ICON(String(o.ext || '')), 'of-ico'), textSpan(o.name, 'of-name', true));
      top.lastChild.title = o.name;
      meta.className = 'of-meta';
      // 哪个对话生成的（对话所在的文件夹名，不翻译）：英文界面用英文的引号，不带中文的「」
      const en = window.InkLang && window.InkLang.lang === 'en';
      if (o.label) meta.append(textSpan('来自'), textSpan(en ? `“${o.label}”` : `「${o.label}」`, '', true));
      const when = whenText(o.t), size = formatBytes(o.size);
      if (when) meta.append(textSpan(when));
      if (size) meta.append(textSpan(size));
      acts.className = 'of-acts';
      offerActions(o).forEach((a, k) => acts.appendChild(offerButton(a.label, k === 0, () => acceptOffer(o, a.mode))));
      acts.appendChild(offerButton('忽略', false, () => dismissOffers([o.id]), 'of-no'));
      row.append(top, meta, acts);
      list.appendChild(row);
    }
  }

  // 屏幕上方那一条：items 是这次新来的（并进还开着的那一条），重新计时 S.offerMs 后收起
  function showOfferBar(items) {
    if (!$('#drawer').hidden) return; // 抽屉开着：最上面就是「新文件」那一组，不另出一条
    const had = S.offerBar ? S.offerBar.items : [];
    if (S.offerBar) clearTimeout(S.offerBar.timer);
    S.offerBar = { items: items.concat(had.filter((o) => !items.some((x) => x.id === o.id))) };
    fillOfferBar();
    $('#offerBar').hidden = false;
    placeQ(); // 这一条排在顶上（左上角那一排、顶栏下面），问话卡片排在它下面
    S.offerBar.timer = setTimeout(hideOfferBar, S.offerMs);
  }

  function fillOfferBar() {
    const items = S.offerBar.items, o = items[0], n = items.length, text = $('#obText'), btns = $('#obBtns');
    text.textContent = '';
    btns.textContent = '';
    text.append(textSpan('AI 生成了', 'ob-lead'), textSpan(o.name, 'ob-name', true));
    if (n > 1) text.append(textSpan(`等 ${n} 个文件`, 'ob-more'));
    if (n === 1) {
      const a = offerActions(o)[0];
      btns.append(offerButton(a.label, true, () => acceptOffer(o, a.mode)), offerButton('忽略', false, () => { hideOfferBar(); dismissOffers([o.id]); }));
    } else {
      btns.append(offerButton('在侧边栏查看', true, () => { hideOfferBar(); toggleDrawer(true); $('#offerList').scrollTop = 0; }),
        offerButton(`忽略这 ${n} 个`, false, () => { const ids = items.map((x) => x.id); hideOfferBar(); dismissOffers(ids); }));
    }
  }

  function hideOfferBar() {
    if (S.offerBar) clearTimeout(S.offerBar.timer);
    S.offerBar = null;
    const bar = $('#offerBar');
    if (bar.hidden) return;
    bar.hidden = true;
    placeQ(); // 问话卡片挪回顶上
  }

  // 这一条的上沿：左上角那一排（全屏）、顶栏（退出全屏）、右上角的提示条、出问题时那一句、挪到屏幕上部的右下角那一条，都让开；
  // 问话卡片、小条排在它下面（placeQ）
  function placeOfferBar() {
    const bar = $('#offerBar');
    if (bar.hidden) return;
    const vh = document.documentElement.clientHeight;
    let top = TOP_SAFE + 8;
    for (const sel of ['#chipRow', '#bar', '#verchip', '#trouble', '#tools']) {
      const e = $(sel);
      if (!e || e.hidden || !e.getClientRects().length) continue;
      const r = e.getBoundingClientRect();
      if (r.width && r.height && r.top < vh / 3) top = Math.max(top, r.bottom + 8);
    }
    bar.style.top = `${Math.round(top)}px`;
  }

  // 抽屉里的书按名字（不带 .pdf）找它的 id
  function bookIdOf(stem) {
    const hit = (S.nbList || []).find((n) => n.id.startsWith('book:') && n.title === stem);
    return hit ? hit.id : `book:${stem}.pdf`;
  }

  // 导入：mode 为 update（原地更新那本）、replace（替换那本）、new（另加一本），不给是加成一本。成了打开它（更新、替换的打开有改动的那一页）
  async function acceptOffer(o, mode) {
    if (S.offerBusy) return;
    S.offerBusy = true;
    if (S.offerBar && S.offerBar.items.some((x) => x.id === o.id)) hideOfferBar();
    toast(importingText(o.name), 180000);
    const target = mode === 'update' || mode === 'replace' ? bookIdOf(o[mode]) : null;
    if (target) S.selfUpdate = target; // 电脑同时发来的「已更新」事件由这里处理，不重复打开
    try {
      await flushSave();
      const res = await (await api('/api/offer-accept', { method: 'POST', body: JSON.stringify(Object.assign({ id: o.id }, mode ? { mode } : {})),
        headers: { 'Content-Type': 'application/json' } })).json();
      await loadNotebooks();
      toggleDrawer(false);
      await openNotebook(res.nb, res.page || 0);
      toast(res.updated ? updateMessage(res.title, res.prev, res.summary) : `已导入《${res.title}》`, 4000);
    } catch (e) {
      if (target && S.selfUpdate === target) S.selfUpdate = null;
      toast('无法导入：' + e.message, 6000);
    } finally {
      S.offerBusy = false;
      loadOffers(false);
    }
  }

  // 忽略这几条（不再提示；文件之后又改了照样会再提示）
  async function dismissOffers(ids, all) {
    let bad = null;
    for (const id of all ? [null] : ids) {
      try {
        await api('/api/offer-dismiss', { method: 'POST', body: JSON.stringify(all ? { all: true } : { id }), headers: { 'Content-Type': 'application/json' } });
      } catch (e) { if (e.status !== 404) bad = e; } // 404：别处已经处理过了
    }
    if (bad) toast('无法忽略：' + bad.message, 4000);
    await loadOffers(false);
  }

  // ------------------------------------------------------------ 界面

  let toastTimer = null;
  function toast(msg, ms, actionLabel, action) {
    const t = $('#toast');
    t.innerHTML = '';
    t.appendChild(document.createTextNode(msg));
    if (actionLabel) {
      const b = document.createElement('button');
      b.textContent = actionLabel;
      b.addEventListener('click', () => { t.hidden = true; action(); });
      t.appendChild(b);
    }
    t.hidden = false;
    placeToast();
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, ms || 2500);
  }

  // 出问题那一句（#trouble）开着时，提示排到它下面：那一句里有「把这一页存到平板」，不能被提示盖住（2026-11-24）。
  // 平时提示的位置照样式表里的，不动
  function placeToast() {
    const t = $('#toast'), tr = $('#trouble');
    t.style.top = '';
    if (t.hidden || tr.hidden) return;
    const a = tr.getBoundingClientRect(), b = t.getBoundingClientRect();
    if (a.height && b.top < a.bottom + 8) t.style.top = Math.round(a.bottom + 8) + 'px';
  }

  // 记下保存状态（saveState）；出问题时顶上那一句跟着亮起、收起（见 troubleText）。这一轮到哪一步写在「AI」按钮上（见 updateCheck）
  function updateStatus(saveState) {
    if (saveState) S.saveState = saveState;
    const tr = $('#trouble'), msg = troubleText();
    const was = tr.hidden;
    $('#troubleMsg').textContent = msg;
    $('#troublePad').hidden = S.online || !S.page || !S.nb;
    tr.classList.toggle('with-pad', !$('#troublePad').hidden);
    if (S.padAsk && S.padAsk.online !== S.online) openPadAsk(S.padAsk.nb);
    tr.hidden = !msg;
    placeToast();
    placeAwayTip();
    if (SENDQ.list.length) renderSendQ(); // 排着交给 AI 的那一条（阶段 3）：连上、断开时那句话跟着变，排在这一句下面
    if (was !== tr.hidden) placeQ(); // 出问题时那一句出来、收起：顶上的卡片跟着让开
  }

  function setTool(t) {
    if (t !== S.tool) lassoOff(); // 换工具：套索选中的取消
    S.tool = t;
    document.querySelectorAll('[data-tool]').forEach((b) => b.classList.toggle('on', b.dataset.tool === t));
  }

  function hideMenu() { $('#menu').hidden = true; }

  function showLocked() {
    $('#pairUrl').textContent = 'http://127.0.0.1' + (location.port ? ':' + location.port : '') + '/qr';
    $('#locked').hidden = false;
    $('#codeInput').value = CODE || '';
    keepNow(); // 存不上了：手上没存的这就留到平板上
  }

  function bindUI() {
    document.querySelectorAll('[data-tool]').forEach((b) => b.addEventListener('click', () => setTool(b.dataset.tool)));
    $('#undo').addEventListener('click', undo);
    $('#redo').addEventListener('click', redo);
    // 右下角一条、左上角的本子名、顶栏上的「AI」
    $('#toolsUndo').addEventListener('click', undo);
    $('#toolsRedo').addEventListener('click', redo);
    $('#check').addEventListener('click', () => check());
    // 离线时点「AI」排着的那一条（阶段 3）：列出排着哪几页、收起；没交成的那一项再交一次
    $('#sendQMore').addEventListener('click', () => { SENDQ.open = !SENDQ.open; renderSendQ(); });
    $('#sendQRetry').addEventListener('click', () => sendQueued(SENDQ.stop));
    $('#barCheck').addEventListener('click', () => check());
    // 「AI」旁边的回答长短开关（右下角那一条、顶栏上各一个）：点开小单子，点一行换成那一档。单子里的行：手掌、手环碰到不算
    for (const id of ['#sizeBtn', '#barSize']) $(id).addEventListener('click', (e) => { e.stopPropagation(); openSizePick(e.currentTarget); });
    for (const r of document.querySelectorAll('#sizePick .sz-row')) {
      r.addEventListener('pointerdown', (e) => { r._palm = e.pointerType === 'touch' && (bigTouch(e) || penJustUsed()); });
      r.addEventListener('click', (e) => { e.stopPropagation(); const palm = r._palm; r._palm = false; if (!palm) pickSize(r.dataset.size); });
    }
    $('#chipPrev').addEventListener('click', (e) => { e.stopPropagation(); if (S.idx > 0) openPage(S.idx - 1); });
    $('#chipNext').addEventListener('click', (e) => { e.stopPropagation(); if (S.nb && S.idx < S.nb.pages - 1) openPage(S.idx + 1); });
    // 别的页有新回答的记号（左上角、顶栏上各一个）：只有一页时翻过去，几页时出那张小单子
    $('#chipNew').addEventListener('click', (e) => { e.stopPropagation(); gotoNewAns(); });
    $('#barNew').addEventListener('click', gotoNewAns);
    // 连续 / 单页（每本记在电脑上）：抽屉里那组开关、左上角和顶栏上的一对图标是同一个状态；点哪个就是哪个，点已选中的不变
    const pickFlow = (e) => { const b = e.target.closest && e.target.closest('button[data-v]'); if (b && (b.dataset.v === 'flow') !== S.flow) toggleFlow(); };
    $('#chipPair').addEventListener('click', (e) => { e.stopPropagation(); pickFlow(e); });
    $('#barPair').addEventListener('click', pickFlow);
    // 加页图标（左上角、顶栏上各一个）：在这一页后面加一张同方向的空白页，翻过去
    for (const id of ['#chipAdd', '#barAdd']) $(id).addEventListener('click', (e) => { e.stopPropagation(); addPageLikeThis(); });
    // 抽屉最上面的两组开关：连续 / 单页、适配宽度 / 整页
    $('#segFlow').addEventListener('click', pickFlow);
    $('#segFit').addEventListener('click', (e) => { const v = e.target.dataset.v; if (v) { fit(v); updateSegs(); } });
    // 全屏和退出全屏各有自己的按钮（记在这台设备上）：全屏时在右下角那一条上点「退出全屏」，退出后在左侧工具栏最下面点「全屏」
    $('#toolsBars').addEventListener('click', exitFullscreen);
    $('#fsBtn').addEventListener('click', enterFullscreen);
    // 左上角「☰ 本子名 页码」：点 ☰ 和本子名开抽屉；点页码那几个字（2026-11-16 夜起）出输入页码的小框（只有一页时没有页码）
    $('#nbChip').addEventListener('click', (e) => {
      e.stopPropagation();
      if (S.nb && S.nb.pages > 1 && onChipPage(e)) openPageJump();
      else toggleDrawer();
    });
    // 顶栏上 ‹ › 中间的页码：出输入页码的小框；框里「去」、回车翻过去，Esc 收起；「回到第 N 页」
    $('#pageNo').addEventListener('click', (e) => { e.stopPropagation(); openPageJump(); });
    $('#pjGo').addEventListener('click', goPageJump);
    $('#pjInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); goPageJump(); } else if (e.key === 'Escape') closePageJump();
    });
    $('#pjInput').addEventListener('input', () => { $('#pjErr').hidden = true; });
    $('#pjBack').addEventListener('click', () => { const i = jumpBackIndex(); closePageJump(); if (i >= 0) jumpTo(i); });
    for (const btn of document.querySelectorAll('.target-btn')) btn.addEventListener('click', (e) => { e.stopPropagation(); openTargetPick(); });
    $('#actTarget').addEventListener('click', (e) => { e.stopPropagation(); openTargetPick(); });
    $('#targetPickCancel').addEventListener('click', () => { $('#targetPick').hidden = true; });
    $('#prev').addEventListener('click', () => S.idx > 0 && openPage(S.idx - 1));
    $('#next').addEventListener('click', () => S.nb && S.idx < S.nb.pages - 1 && openPage(S.idx + 1));
    $('#drawerBtn').addEventListener('click', (e) => { e.stopPropagation(); toggleDrawer(); });
    $('#nbTitle').addEventListener('click', (e) => { e.stopPropagation(); toggleDrawer(); });
    $('#actAddPortrait').addEventListener('click', () => addPageAfter('portrait'));
    $('#actAddLandscape').addEventListener('click', () => addPageAfter('landscape'));
    for (const [id, dir] of [['#extDown', 'down'], ['#extRight', 'right'], ['#extUp', 'up'], ['#extLeft', 'left']]) {
      // 按钮在舞台里面：拦下 pointerdown，免得同时落下一笔
      $(id).addEventListener('pointerdown', (e) => { e.stopPropagation(); e.preventDefault(); extendPage(dir); });
    }
    document.addEventListener('fullscreenchange', syncFullscreen);
    document.addEventListener('webkitfullscreenchange', syncFullscreen);
    initToolsBar();
    $('#actTurnL').addEventListener('click', () => rotatePage(-1));
    $('#actTurnR').addEventListener('click', () => rotatePage(1));
    $('#actDelPage').addEventListener('click', deletePage);
    $('#actCopyPage').addEventListener('click', () => openCopy('page'));
    for (const b of document.querySelectorAll('#copyAsk .cp-opt')) b.addEventListener('click', () => pickCopyMode(b.dataset.mode));
    $('#copyAskCancel').addEventListener('click', () => answerCopy(false));
    $('#copyAskOk').addEventListener('click', () => answerCopy(true));
    for (const b of document.querySelectorAll('#padAsk .cp-opt')) b.addEventListener('click', () => pickPadOption(b));
    $('#padCancel').addEventListener('click', closePadAsk);
    $('#padOk').addEventListener('click', confirmPadAsk);
    $('#troublePad').addEventListener('click', () => {
      if (!S.online && S.page && S.nb) saveToPad({ nb: S.nb, idx: S.idx, key: curKey() }, 'page', 'noai');
    });
    $('#actHidden').addEventListener('click', showHidden);
    $('#actNewNb').addEventListener('click', () => openNewNotebook(null));
    $('#actNewFolder').addEventListener('click', () => newFolder(null));
    $('#nameAsk').addEventListener('click', (e) => { if (e.target === e.currentTarget) answerName(false); });
    $('#nameAskCancel').addEventListener('click', () => answerName(false));
    $('#nameAskOk').addEventListener('click', () => answerName(true));
    $('#nameAskInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); answerName(true); } else if (e.key === 'Escape') answerName(false);
    });
    $('#folderPickCancel').addEventListener('click', closeFolderPick);
    $('#newNbCancel').addEventListener('click', () => { $('#newNb').hidden = true; S.newNbIn = ''; });
    $('#newNbOk').addEventListener('click', createNotebook);
    $('#menuBtn').addEventListener('click', (e) => { e.stopPropagation(); $('#menu').hidden = !$('#menu').hidden; });
    const opt = (id, key, prop, after) => {
      const c = $(id);
      c.checked = S[prop];
      c.addEventListener('change', () => { S[prop] = c.checked; store.set(key, c.checked); if (after) after(); });
    };
    opt('#optAi', 'aiv', 'aiVisible', renderAI);
    opt('#optFinger', 'finger', 'fingerDraw');
    // 「AI 读到了什么」：「⋯」菜单里一个勾选框，抽屉最下面一个（全屏时没有「⋯」），同一个开关
    for (const id of ['#optReads', '#drReads']) {
      $(id).checked = S.readsOn;
      $(id).addEventListener('change', (e) => setReads(e.target.checked));
    }
    // 「画线停住变直」：和上面一样，「⋯」菜单里一个、抽屉最下面一个，同一个开关，记在这台设备上（默认开）；关了就完全是原来的写法。
    // 2026-11-16 夜起先藏着：STRAIGHT_SHOWN 是 false 时两个开关都不在页面上，功能关着（showStraight、straightActive）
    showStraight(STRAIGHT_SHOWN);
    for (const id of ['#optStraight', '#drStraight']) {
      $(id).checked = S.straightOn;
      $(id).addEventListener('change', (e) => {
        S.straightOn = e.target.checked;
        store.set('straight', S.straightOn);
        for (const j of ['#optStraight', '#drStraight']) $(j).checked = S.straightOn;
      });
    }
    // 新手引导：「⋯」菜单里、抽屉最下面都能再看；「知道了」收起
    $('#actGuide').addEventListener('click', () => openGuide());
    $('#actGuide2').addEventListener('click', () => openGuide());
    $('#guideOk').addEventListener('click', closeGuide);
    // 引导开着时：落笔、点任何真实的按钮，引导都收起，那一下照常起作用（这里不拦）；搭在纸上的手指（挪纸、手掌、手环）不算
    document.addEventListener('pointerdown', (e) => {
      if (!S.guide || $('#guideOk').contains(e.target)) return;
      if (stage.contains(e.target) && e.pointerType === 'touch' && !S.fingerDraw) return;
      closeGuide();
    }, true);
    // 抽屉最上面「新文件」一组的「全部忽略」
    $('#offerAll').addEventListener('click', (e) => { e.stopPropagation(); hideOfferBar(); dismissOffers([], true); });
    // 顶上的卡片：「稍后」缩成顶上一小条，点小条再展开
    $('#qcLater').addEventListener('click', minQ);
    $('#qbar').addEventListener('click', expandQ);
    $('#qbarAll').addEventListener('click', ignoreAllQ); // 小条旁边的「全部忽略（N 张）」
    // 右上角的提示条：原文件改过了（点一下更新），或这一页更新时改过（对比旧版 / 回到新版）
    $('#verAct').addEventListener('click', () => {
      if ($('#verchip').dataset.kind === 'source') updateBook();
      else toggleCompare();
    });
    $('#verUndo').addEventListener('click', () => undoEdit()); // 撤回这次修改（先在顶上问一句）
    // 提示条变宽变窄（英文界面在填好字之后才换成英文、按钮多一个少一个）：重新量它放哪，顶上的卡片跟着让开
    if (window.ResizeObserver) new ResizeObserver(() => { placeVer(); placeQ(); }).observe($('#verchip'));
    $('#verClose').addEventListener('click', () => {
      S.verHidden[verKey($('#verchip').dataset.kind)] = true;
      if (S.compare) toggleCompare();
      markChanges();
      updateVerChip();
    });
    $('#actReplay').addEventListener('click', () => { hideMenu(); replay(); });
    $('#actFit').addEventListener('click', () => { hideMenu(); fit(S.fitMode === 'width' ? 'page' : 'width'); });
    // 清除本页 AI 批注：和橡皮擦蓝字同一个做法——每条记下 erasedAt、当作划掉，数据留着；整页一起记成撤销里的一步（t: 'erase'），
    // 撤销一次整页原样回来（看过没看过、采纳、✓ × 这些都没动过）。擦掉的圈号照旧占着号，之后再来的回答接着往下编
    $('#actClearAi').addEventListener('click', () => {
      hideMenu();
      const page = S.page;
      if (!page || !page.ai.some((a) => !a.erasedAt)) return;
      const list = page.ai.filter((a) => !a.erasedAt);
      closeCard();
      const now = Date.now(), rec = { t: 'erase', ids: [], ai: [] };
      for (const a of list) {
        rec.ai.push({ id: a.id, dismissed: Boolean(a.dismissed) });
        a.erasedAt = now;
        a.dismissed = true;
      }
      pushUndo(rec);
      renderAI();
      markDirty();
      const nb = S.nb.id, key = curKey();
      toast('已清除本页 AI 批注', 5000, '撤销', async () => {
        if (S.nb?.id !== nb) { toast('已经换了本子'); return; }
        if (curKey() !== key && indexOfKey(key) >= 0) await openPage(indexOfKey(key));
        if (!S.page || curKey() !== key || S.nb?.id !== nb) return;
        // 提示还在时可能又写了一笔，只撤掉这次清除。已被普通撤销找回的批注不再动。
        const ai = rec.ai.filter((x) => S.page.ai.some((a) => a.id === x.id && a.erasedAt === now));
        if (!ai.length) return;
        const i = S.undo.indexOf(rec);
        if (i >= 0) S.undo.splice(i, 1);
        lassoOff();
        undoRecord({ ...rec, ai });
      });
    });
    $('#actUpload').addEventListener('click', openImport);
    $('#isUpload').addEventListener('click', () => { $('#importSheet').hidden = true; $('#pdfFile').click(); });
    $('#isClose').addEventListener('click', () => { $('#importSheet').hidden = true; });
    document.querySelectorAll('#importSheet .is-tabs button').forEach((b) => b.addEventListener('click', () => showImportTab(b.dataset.tab)));
    $('#zq').addEventListener('input', () => { // 停手 0.4 秒再搜
      clearTimeout(S.zqTimer);
      S.zqTimer = setTimeout(() => zoteroTo({ q: $('#zq').value.trim() }), 400);
    });
    $('#zq').addEventListener('keydown', (e) => { if (e.key === 'Enter') { clearTimeout(S.zqTimer); zoteroTo({ q: $('#zq').value.trim() }); } });
    $('#isSession').addEventListener('change', () => browseTo(''));

    $('#pdfFile').addEventListener('change', (e) => { uploadPdf(e.target.files[0]); e.target.value = ''; });
    $('#codeInput').addEventListener('input', () => { $('#codeErr').hidden = true; });
    $('#awayTipClose').addEventListener('click', closeAwayTip);
    $('#codeOk').addEventListener('click', () => {
      const code = $('#codeInput').value.trim();
      if (!code) {
        $('#codeErr').hidden = false;
        $('#codeInput').focus();
        return;
      }
      CODE = code;
      store.set('k', CODE);
      store.set('device', ''); // 用新输入的访问码重新配对
      const u = new URL(location.href); // 地址里带着旧访问码（比如主屏幕图标的地址）：换成新的，免得刷新后又用旧的
      if (u.searchParams.has('k')) u.searchParams.set('k', CODE);
      location.replace(u.toString());
    });
    // 长回答的卡片：笔、橡皮、手指在卡片里（见 cardDown）
    const cardEl = $('#answerCard');
    cardEl.addEventListener('pointerdown', cardDown);
    cardEl.addEventListener('pointermove', cardMove);
    for (const t of ['pointerup', 'pointercancel', 'lostpointercapture']) cardEl.addEventListener(t, cardUp);
    cardEl.addEventListener('touchmove', (e) => { if (e.cancelable) e.preventDefault(); }, { passive: false }); // 滑卡片由 cardMove 做，不让系统再滑页面
    // 卡片顶上的「上一条」「下一条」：笔、手指、鼠标点都行。手掌、手环碰到不算（和卡片外不收卡片同几条）：接触面大的触点、
    // 笔刚用过一秒内落下的手指、笔正在卡片上写或擦时落下的手指；系统取消的触摸本来就没有 click
    for (const [id, d] of [['#acPrev', -1], ['#acNext', 1]]) {
      const b = $(id);
      b.addEventListener('pointerdown', (e) => { b._palm = e.pointerType === 'touch' && (bigTouch(e) || penJustUsed() || Boolean(S.cardInk || S.cardErase)); });
      b.addEventListener('pointerup', (e) => { if (e.pointerType === 'touch' && bigTouch(e)) b._palm = true; });
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        const palm = b._palm;
        b._palm = false;
        if (!palm) stepCard(d);
      });
    }
    // 卡片底下一排（2026-11-17）：「摊在纸上」/「收起」、「再短点」「展开讲」。手掌、手环碰到不算（和上面两个同几条）
    const backFull = () => visitFullLink(S.nb.pageInfo?.[S.idx]?.fullOrigin);
    const fullAct = () => {
      const a = cardItem();
      if (a?.moved) visitFullLink(a.moved, a); else if (a) placeFullAnswer(a, true);
    };
    for (const [id, fn] of [
      ['#acFull', fullAct], ['#chipBackFull', backFull], ['#barBackFull', backFull], ['#acSpread', cardSpreadAct],
      ...Array.from($('#acTiers').children, (b) => ['#' + b.id, () => chooseTier(cardItem(), b.dataset.want)]),
    ]) {
      const b = $(id);
      b.addEventListener('pointerdown', (e) => { b._palm = e.pointerType === 'touch' && (bigTouch(e) || penJustUsed() || Boolean(S.cardInk || S.cardErase)); });
      b.addEventListener('pointerup', (e) => { if (e.pointerType === 'touch' && bigTouch(e)) b._palm = true; });
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        const palm = b._palm;
        b._palm = false;
        if (!palm && !b.disabled) fn();
      });
    }
    // 随手写刚抬笔的一秒里，搭着的手掌也不能替用户选候选或取消。
    const qcard = $('#qcard');
    qcard.addEventListener('pointerup', (e) => {
      if (S.qLocal?.kind !== 'readFix') return;
      if (e.pointerType === 'pen') S.penAt = performance.now();
      if (e.pointerType === 'touch' && bigTouch(e)) qcard._palm = true;
    });
    qcard.addEventListener('click', (e) => {
      if (S.qLocal?.kind === 'readFix' && qcard._palm && e.detail) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);
    document.addEventListener('pointerdown', (e) => {
      if (!S.qLocal) return;
      if (S.qLocal.kind === 'readFix') {
        qcard._palm = e.pointerType === 'touch' && (penJustUsed() || bigTouch(e));
        if (qcard._palm) return;
      }
      if (!qcard.contains(e.target)) S.qLocal.done(false);
    }, true);
    document.addEventListener('pointerdown', (e) => {
      // 长回答的卡片开着，这一下落在卡片外：笔（电脑上是鼠标）落下就收起，那一笔照常写在纸上。
      // 手指落在纸上不马上收：干净的一下轻点（touchUp）或明确地挪纸、缩放（touchMove 里的 firmMove）时才收——搭在纸上的手掌、手环
      // （常被认成两三个点、会晃一点、接触面大）不收（用户写字的手上戴手环）。笔刚用过、笔正在卡片上写
      // 时落下的手指是手掌，哪里都不收。点工具条（换笔、橡皮、撤销、AI）不收：换了红笔、橡皮接着在卡片上用
      if (S.card && !cardEl.contains(e.target) && !$('#tools').contains(e.target) && !$('#rail').contains(e.target)) {
        const finger = e.pointerType === 'touch' && !S.fingerDraw;
        if (!finger) closeCard();
        else if (!stage.contains(e.target) && !penJustUsed() && !bigTouch(e) && !S.cardInk && !S.cardErase) closeCard();
      }
      // 顶上的卡片展开着，笔（电脑上是鼠标；「手指也能书写」时也算手指）落在纸上：卡片缩成顶上一小条，这一笔照常写上。
      // 挪纸的手指、搭着的手掌和手环不算
      if (stage.contains(e.target) && (e.pointerType !== 'touch' || S.fingerDraw)) {
        if (S.cards.length && !S.qMin) minQ();
      }
      if (!$('#menu').contains(e.target) && e.target !== $('#menuBtn')) hideMenu();
      // 回答长短的小单子：点外面收起（点的是那两个钮时由它自己开、关）
      if (!$('#sizePick').hidden && !$('#sizePick').contains(e.target) && !(e.target.closest && e.target.closest('.size-btn'))) closeSizePick();
      if (!$('#targetPick').hidden && !$('#targetPick').contains(e.target)) $('#targetPick').hidden = true;
      // 输入页码的小框：点框外面收起（点的是页码时由它自己开、关）
      if (!$('#pageJump').hidden && !$('#pageJump').contains(e.target) && !(e.target.closest && e.target.closest('#pageNo')) && !onChipPage(e)) closePageJump();
      // 「几页有新回答」的小单子：点外面收起（点的是那个记号时由它自己开、关）
      if (!$('#newAnsList').hidden && !$('#newAnsList').contains(e.target) && !(e.target.closest && e.target.closest('#chipNew, #barNew'))) closeNewAnsList();
      if (!$('#folderPick').hidden && !$('#folderPick').contains(e.target)) closeFolderPick();
      // 一本的「⋯」菜单：点菜单外面收起（点的是某个「⋯」时由它自己开、关）
      if (!$('#nbMenu').hidden && !$('#nbMenu').contains(e.target) && !(e.target.closest && e.target.closest('.nb-more'))) closeNbMenu();
      // 点纸面（或别处）收起抽屉（从抽屉里点开的小列表、菜单、起名字的卡片不算别处；屏幕上方提示里的按钮也不算——
      // 在抽屉里拖完点「撤销」，抽屉还开着）
      if (!$('#drawer').hidden && !$('#drawer').contains(e.target)
        && e.target !== $('#drawerBtn') && e.target !== $('#nbTitle') && !$('#nbChip').contains(e.target)
        && !$('#targetPick').contains(e.target) && !$('#folderPick').contains(e.target) && !$('#nbMenu').contains(e.target)
        && !(S.qLocal && $('#qcard').contains(e.target)) && !$('#nameAsk').contains(e.target) && !$('#copyAsk').contains(e.target) && !$('#padAsk').contains(e.target) && !$('#toast').contains(e.target)) toggleDrawer(false);
    });
    document.addEventListener('keydown', (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
      if (S.padAsk) {
        if (e.key === 'Escape') closePadAsk();
        else if (e.key === 'Enter' && !e.target.closest('button')) { e.preventDefault(); confirmPadAsk(); }
        return;
      }
      if (!$('#copyAsk').hidden) { // 复制时带什么的卡片开着：Esc 取消、回车复制；别的键不管（不换笔、不交给 AI）
        if (e.key === 'Escape') answerCopy(false);
        else if (e.key === 'Enter') { e.preventDefault(); answerCopy(true); }
        return;
      }
      // Ctrl+Z 撤销；Ctrl+Shift+Z、Ctrl+Y 重做（Mac 上 Cmd 一样）
      if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) { e.preventDefault(); redo(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); } else if (e.key === 'p') setTool('pen');
      else if (e.key === 'r') setTool('red');
      else if (e.key === 'e') setTool('eraser');
      else if (e.key === 'l') setTool('lasso');
      else if (e.key === 'Enter') check();
      else if (e.key === 'Escape' && S.guide) closeGuide();
      else if (e.key === 'Escape' && !$('#sizePick').hidden) closeSizePick();
      else if (e.key === 'Escape' && !$('#pageJump').hidden) closePageJump();
      else if (e.key === 'Escape' && !$('#newAnsList').hidden) closeNewAnsList();
      else if (e.key === 'Escape' && S.card) closeCard();
      else if (e.key === 'Escape' && S.sel) lassoOff(); // 套索选中的取消
      else if (e.key === 'Escape' && !$('#drawer').hidden) toggleDrawer(false);
    });
    window.addEventListener('resize', () => { closeCard(); resize(); if (S.guide) { S.guide.sig = null; layoutGuide(); } }); // 转动 iPad、窗口变化：卡片收起，重新量、重新摆（引导的标签也重排）
    // 输入页码的小框、「几页有新回答」的单子开着时转动 iPad：不收起（输入框里可能已经打了字），跟着页码、记号挪到它们新的位置下面
    window.addEventListener('resize', () => {
      if (!$('#pageJump').hidden) placePageJump();
      if (!$('#newAnsList').hidden) placeNewAnsList();
      placeSizePick();
      for (const box of [$('#nbMenu'), $('#folderPick')]) {
        if (box.hidden) continue;
        const anchor = document.querySelector(`.nb-item[data-nb="${CSS.escape(box.dataset.nb)}"] .nb-more`);
        if (anchor) placeNotebookMenu(box, anchor);
      }
    });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') { resetInput(); leavingSave(); return; }
      processPending();
      refreshBookInfo(); // 回到前台：原文件在电脑上改过了没有（以前要重新打开这本才提示）、还能不能撤回
    });
    window.addEventListener('pagehide', leavingSave);
  }

  // ------------------------------------------------------------ 离线副本和「出门也能用」的提示（2026-12-13 第四步第一批阶段 2a）

  const SHELL_CACHE = 'ink-shell'; // 离线副本的缓存名都以它开头（static/sw.js）
  const SHELL_META = 'ink-shell-meta'; // 其中不随版本换的那一个：启动状况、起不来过的版本（static/sw.js 的 META）
  const isLoopback = (host) => ['127.0.0.1', 'localhost', '[::1]', '::1'].includes(host);

  // 清掉这台平板上的离线副本：注销 Service Worker、删掉它的缓存。服务那边的开关、「出门也能用」关了时都走这里。
  // 带着走的本子副本也在这里一起清（阶段 2b，clearCarry）。没存上的字（IndexedDB inkthink-unsaved）、离线新建还没重放的页不动
  async function clearOffline() {
    try {
      if (navigator.serviceWorker) for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister();
      if (window.caches) for (const k of await caches.keys()) if (k.startsWith(SHELL_CACHE)) await caches.delete(k);
    } catch (e) { /* 存储用不了：本来也没有离线副本 */ }
    await clearCarry(); // 带着走的本子副本（阶段 2b）：镜像清掉；离线时新建、还没重放的页和本子留着
  }

  // 按 /api/config 的 away 登记或注销离线副本。登记的条件：开着「出门也能用」，并且页面就是从页面地址或出门地址打开的；
  // 别的情形（没开；局域网的 http 地址；电脑本机 127.0.0.1、localhost）一律不登记，已经登记过的注销、清掉缓存。
  // away.reset 和这台记着的上一次不一样（二维码页上点了「让平板清掉离线副本」）：打开时（opening）清掉、重新打开这一页（返回 'reload'），
  // 重新打开时重新登记；开着页面时连上读到的不在这时清，留到下次打开。第一次见到只记下、不清。只在和页面同一个地址连着时才清（这时重新打开取得到网上那一版；只连得上出门地址时
  // 清了，页面地址又打不开，就什么都没有了），换回来以后再清
  async function syncShell(opening) {
    const a = (S.cfg && S.cfg.away) || null;
    // 没开「出门也能用」时平板上不多存一个字节（默认不变）：只在开着时记下，关了就删掉以前记的
    if (a) store.set('away', a);
    else { try { localStorage.removeItem('inkthink.away'); } catch (e) { /* 隐私模式 */ } }
    if (!navigator.serviceWorker || !window.caches) return null;
    try {
      if (!a || ![a.page, a.alt].includes(location.origin)) {
        if ((await navigator.serviceWorker.getRegistrations()).length || (await caches.keys()).some((k) => k.startsWith(SHELL_CACHE))) await clearOffline();
        return null;
      }
      const seen = store.get('awayReset', null);
      if (seen === null) store.set('awayReset', a.reset);
      else if (seen !== a.reset && !API_BASE && opening) { // 开着页面时（断了又连上）不清：留到下次打开，清完重新打开这一页
        store.set('awayReset', a.reset); // 先记下再清：清完重新打开时不再清一遍
        await clearOffline(); // 连同「起不来过」的记录一起清：服务那边让清，就从头再来
        location.reload();
        return 'reload';
      }
      // 这一版在这台平板上从离线副本起不来过（static/sw.js 的 giveUp 记在 META 里）：不再登记，等上线了新的一版
      const meta = await (await caches.open(SHELL_META)).match('/__ink_shell_meta').then((r) => (r ? r.json() : {})).catch(() => ({}));
      if (S.cfg.shell && (meta.bad || []).includes(S.cfg.shell)) {
        for (const r of await navigator.serviceWorker.getRegistrations()) await r.unregister();
        for (const k of await caches.keys()) if (k.startsWith(SHELL_CACHE) && k !== SHELL_META) await caches.delete(k);
        return null;
      }
      const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' });
      reg.update().catch(() => { /* 连不上页面地址：接着用现有的这一版 */ });
      S.shellReg = reg;
    } catch (e) { /* 登记不上（存储用不了、证书不认……）：照旧在线用 */ }
    return null;
  }

  // 连上电脑时（刚打开以外，比如断了又连上）再看一次 away：「出门也能用」关了就注销；开关变了留到下次打开再清（见 syncShell）
  async function refreshAway() {
    if (!S.cfg) return;
    try { const d = await (await api('/api/config')).json(); S.cfg.away = d.away; S.cfg.shell = d.shell; } catch (e) { return; }
    syncShell(false);
  }

  // 没补存的字还有几页（这台平板、这个地址的 inkthink-unsaved）
  async function unsavedCount() {
    try { return (await unsavedTransaction('readonly', (pages) => unsavedRequest(pages.count()))) || 0; } catch (e) { return 0; }
  }

  // 打开以后的两句提示（一次只出一句，点「不再提示」这台设备上就不再出）：
  // ① 开着「出门也能用」、页面却是从别的地址（局域网 http）打开的：有新地址，换之前先等没存上的字补存完；给新地址（不带访问码，
  //    新地址要重新配对一次）。电脑本机（127.0.0.1、localhost）上打开的不提示（页面地址本身就是本机名时除外，那是测试）。
  // ② 离线副本登记上了、但不是从主屏幕图标打开的：添加到主屏幕，出门没网也能打开（Safari 标签页里的网站数据可能被系统清掉）
  async function showAwayTips() {
    const a = S.cfg && S.cfg.away;
    if (!a) return;
    if (![a.page, a.alt].includes(location.origin) && !store.get('tipMoveOff', false)) {
      if (isLoopback(location.hostname) && !isLoopback(new URL(a.page).hostname)) return;
      const n = await unsavedCount();
      showAwayTip('move', n ? `「出门也能用」已开启，草稿纸有了新地址。请先等这台平板上没存上的 ${n} 页存完再换过去，新地址要重新扫码配对一次：`
        : '「出门也能用」已开启，草稿纸有了新地址。请先等没存上的字存完再换过去，新地址要重新扫码配对一次：', a.page + '/');
      return;
    }
    if (!S.shellReg || store.get('tipHomeOff', false)) return;
    const standalone = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
    if (standalone) return;
    // 等离线副本装好（装不上的——比如这一版起不来过——不提示）
    const ok = await Promise.race([navigator.serviceWorker.ready.then(() => true), new Promise((r) => setTimeout(() => r(false), 30000))]);
    if (ok && !store.get('tipHomeOff', false) && $('#awayTip').hidden) showAwayTip('home', '添加到主屏幕，出门没网也能打开：点 Safari 的分享按钮，再点「添加到主屏幕」');
  }

  function showAwayTip(kind, msg, link) {
    const tip = $('#awayTip'), a = $('#awayTipLink');
    tip.dataset.kind = kind;
    $('#awayTipMsg').textContent = msg;
    $('#awayTipClose').textContent = kind === 'carry' ? '知道了' : '不再提示'; // 没带全那句（阶段 2b）只是收起，下次没带全照样说
    a.hidden = !link;
    if (link) { a.href = link; a.textContent = link; }
    tip.hidden = false;
    placeAwayTip();
    placeQ();
  }

  // 出问题那一句（#trouble）也在时，排到它下面
  function placeAwayTip() {
    const tip = $('#awayTip'), tr = $('#trouble');
    tip.style.top = '';
    if (tip.hidden || tr.hidden) return;
    const r = tr.getBoundingClientRect();
    if (r.height) tip.style.top = Math.round(r.bottom + 8) + 'px';
  }

  function closeAwayTip() {
    const tip = $('#awayTip');
    if (tip.dataset.kind !== 'carry') store.set(tip.dataset.kind === 'move' ? 'tipMoveOff' : 'tipHomeOff', true);
    tip.hidden = true;
    placeQ();
  }

  // ------------------------------------------------------------ 带着走的本子：离线打开、写、新建页和本子（2026-12-13 第四步第一批阶段 2b）
  //
  // 只在离线副本开着时（carryOn：开着「出门也能用」、页面从页面地址或出门地址打开、Service Worker 登记上了）才往平板多存东西；
  // 没开时不开这个库、不写这些 localStorage 键，什么都和以前一样。
  // 带着的：最近开过的 CARRY_RECENT 本，加上「⋯」里标了「带着走」的（标记只记在这台平板上）。存在 IndexedDB inkthink-offline 里，
  // 按数据编号（dataId）分开：nb（本子信息）、page（每页的页面数据）、blob（文档页、推送页的底图，AI 放上来的图）、meta（侧边栏的本子和文件夹），
  // 这四样只是电脑上那份的镜像，退路（clearOffline）整个清掉。
  // 用户的笔迹只认两处：inkthink-unsaved（没补存的字，照以前的路子）和 ops（离线时插的页、建的本子，连上后按顺序重放）。
  // 离线插的页、建的本子先用临时的键（t 开头）、临时的本子 id（tnb: 开头），这些键绝不发给电脑（flushSave 里挡着）；
  // 重放时插页、建本子带着操作编号 op（服务记着，同一个编号只办一次），拿到真键后平板各处换成真键，再补存。
  // 连得上电脑时在后台更新镜像：打开本子时、存完一页后、收到这一页或这一本有更新的事件时；一次一个请求，有字在写、在存时让着。

  const CARRY_RECENT = 5; // 带着最近开过的几本（暂定）
  const CARRY_FULL_MS = 10 * 60 * 1000; // 打开一本时离上次把每页都重取一遍超过这么久，才再全取一遍（暂定）；不到的只取本子信息、缺的页
  const OFF_DB = 'inkthink-offline';
  const OFF_MIRROR = ['nb', 'page', 'blob', 'meta']; // 镜像（退路清掉）；ops 不在里面
  // have：平板上带着（有镜像）的本子 id；short：存储不够、没带全的；queue：等着更新的（id → {mode, keys}）；told：说过没带全的
  const CARRY = { have: new Set(), short: new Set(), queue: new Map(), busy: false, told: new Set() };
  const FIGOFF = new Map(); // 离线时 AI 放上来的图：图的名字 → 平板上那份的 blob 地址（figUrl 用）
  const isTempKey = (k) => typeof k === 'string' && /^t[0-9a-f]+$/.test(k);
  const isTempNb = (id) => typeof id === 'string' && id.startsWith('tnb:');
  const isTempJob = (job) => isTempKey(job.key) || isTempNb(job.nb);
  const tempHex = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, '0')).join('');
  const nap = (ms) => new Promise((r) => setTimeout(r, ms));
  S.carryGap = 120; // 后台更新镜像时两个请求之间至少隔这么久（毫秒，暂定；测试里不调）

  // 离线副本开着：只有这时才带本子
  function carryOn() {
    const a = awayCfg();
    if (!a || ![a.page, a.alt].includes(location.origin) || !window.indexedDB) return false;
    return Boolean(S.shellReg || (navigator.serviceWorker && navigator.serviceWorker.controller));
  }
  const offlineNow = () => !S.online && Boolean(S.cfg) && carryOn();
  const offData = () => (S.cfg && S.cfg.dataId) || '';
  const offKey = (...parts) => [offData(), ...parts].join('\n');
  const offRange = (...parts) => IDBKeyRange.bound(offKey(...parts, ''), offKey(...parts, '￿'));

  // 这个请求取的是离线新建的本子、或眼前这本里离线新建的那一页
  function tempPath(path) {
    if (!store.get('offOps', false)) return false;
    const u = new URL(path, location.href), q = u.searchParams, nb = q.get('nb') || '';
    if (isTempNb(nb)) return true;
    return u.pathname === '/api/page' && Boolean(S.nb) && S.nb.id === nb && isTempKey(keyAt(S.nb, Number(q.get('i') || 0)));
  }

  // 离线时做不了的（导入、复制、删页、挪页、改名、换文件夹……）：按钮照旧在，点了说一句
  function needPc() {
    if (!offlineNow()) return false;
    toast('连上电脑才能用', 3000);
    return true;
  }

  // ---- 库
  let offDbP = null;
  function offDb() {
    if (!offDbP) {
      store.set('offDb', true); // 平板上有这个库了（退路只在有的时候才去开它：开库就会建库）
      const p = new Promise((resolve, reject) => {
        const req = indexedDB.open(OFF_DB, 1);
        req.onupgradeneeded = () => {
          const db = req.result;
          for (const n of OFF_MIRROR) if (!db.objectStoreNames.contains(n)) db.createObjectStore(n);
          if (!db.objectStoreNames.contains('ops')) db.createObjectStore('ops', { keyPath: 'seq', autoIncrement: true });
        };
        req.onsuccess = () => {
          const db = req.result;
          db.onversionchange = () => { db.close(); offDbP = null; };
          resolve(db);
        };
        req.onerror = () => reject(req.error);
        req.onblocked = () => reject(new Error('blocked'));
      });
      offDbP = p;
      p.catch(() => { if (offDbP === p) offDbP = null; });
    }
    return offDbP;
  }

  // 一次事务：work 里只能等 IndexedDB 自己的请求（等别的会让事务先提交掉）。写失败（存储不够、配额错误……）抛出的错带 store: true
  async function offTx(names, mode, work) {
    let out;
    try {
      const db = await offDb();
      const tx = db.transaction(names, mode);
      const done = new Promise((resolve, reject) => {
        tx.oncomplete = resolve;
        tx.onerror = tx.onabort = () => reject(tx.error || new DOMException('aborted', 'AbortError'));
      });
      done.catch(() => {});
      const os = {};
      for (const n of [].concat(names)) os[n] = tx.objectStore(n);
      try { out = await work(os); } catch (e) { try { tx.abort(); } catch (x) { /* 已经结束了 */ } throw e; }
      await done;
    } catch (e) {
      const err = e instanceof Error ? e : new Error(String(e && e.name || e));
      err.store = true;
      throw err;
    }
    return out;
  }
  const offGet = (name, key) => offTx(name, 'readonly', (o) => unsavedRequest(o[name].get(key)));
  const offPut = (name, key, value) => offTx(name, 'readwrite', (o) => unsavedRequest(o[name].put(value, key)));

  // ---- 带哪几本：最近开过的、标了带着走的（记在这台平板的 localStorage，按数据编号分开）
  function carryState() {
    const st = (store.get('carry', {}) || {})[offData()] || {};
    return { recent: Array.isArray(st.recent) ? st.recent : [], pin: Array.isArray(st.pin) ? st.pin : [] };
  }
  function saveCarryState(st) {
    const all = store.get('carry', {}) || {};
    all[offData()] = st;
    store.set('carry', all);
  }
  const carryWanted = () => { const st = carryState(); return new Set([...st.recent, ...st.pin]); };
  const carryPinned = (id) => carryState().pin.includes(id);

  // 打开了一本：记进最近开过的，连着电脑就在后台把它存一份
  function carryOpened(id) {
    if (!carryOn() || !offData() || isTempNb(id)) return;
    const st = carryState();
    st.recent = [id, ...st.recent.filter((x) => x !== id)].slice(0, CARRY_RECENT);
    saveCarryState(st);
    if (S.online) carryLater(id, 'open');
  }

  // 「⋯」里的「带着走」「不再带着走」
  function toggleCarry(nb) {
    const st = carryState(), on = !st.pin.includes(nb.id);
    st.pin = on ? [...st.pin, nb.id] : st.pin.filter((x) => x !== nb.id);
    saveCarryState(st);
    toast(on ? `《${padName(nb)}》带着走了：连不上电脑也能打开` : `《${padName(nb)}》不再带着走`, 3000);
    if (on && S.online) carryLater(nb.id, 'open');
    else carryLater(null); // 不再带着的（也不在最近开过的里）删掉
  }

  // ---- 后台更新镜像
  // mode：open（打开时：本子信息，隔一阵每页重取一遍）、light（本子信息、缺的页）；keys：这几页要重取
  function carryLater(id, mode, key) {
    if (!carryOn() || !offData()) return;
    if (id && !isTempNb(id)) {
      const job = CARRY.queue.get(id) || { mode: 'light', keys: new Set() };
      if (mode === 'open') job.mode = 'open';
      if (key) job.keys.add(String(key));
      CARRY.queue.set(id, job);
    }
    if (!CARRY.busy) setTimeout(carryRun, 0);
  }

  async function carryRun() {
    if (CARRY.busy) return;
    CARRY.busy = true;
    try {
      while (CARRY.queue.size && carryOn() && S.online) {
        const [id, job] = CARRY.queue.entries().next().value;
        CARRY.queue.delete(id);
        if (!carryWanted().has(id)) continue;
        try { await carryNb(id, job); } catch (e) { if (e.store) carryShort(id, e); }
      }
      if (carryOn() && S.online) await carryPrune().catch(() => {});
    } finally {
      CARRY.busy = false;
      if (CARRY.queue.size && carryOn() && S.online) setTimeout(carryRun, 0); // 清的时候又排进来的
    }
  }

  // 一次一个请求，不和写字、存页抢：有字在写、有没存上的页时先等一会儿（最多十秒）
  async function carryPace() {
    await nap(S.carryGap);
    for (let t = 0; t < 50 && (S.cur || S.dirty || pendingSaves.size); t++) await nap(200);
  }

  // 一本的底图存在哪个键下：书页按页的键和书的版本，推送页按页的键；空白纸没有底图
  function bgKeyOf(info, i) {
    const pi = (info.pageInfo || [])[i];
    if (!pi || pi.blank || (info.kind !== 'book' && info.kind !== 'board')) return null;
    return offKey('bg', info.id, String(pi.key), String(info.kind === 'book' ? info.v || 0 : ''));
  }
  function bgPathOf(info, i) {
    const pi = info.pageInfo[i];
    return info.kind === 'book' ? `/api/bookpage?nb=${encodeURIComponent(info.id)}&i=${i}&v=${info.v || 0}`
      : `/api/boardbg?nb=${encodeURIComponent(info.id)}&i=${i}${pi && pi.board != null ? '&b=' + pi.board : ''}`;
  }
  const figNames = (text) => {
    if (!text.includes('"fig"')) return []; // 没有图的页不用整页解析一遍
    try { return (JSON.parse(text).ai || []).filter((a) => a && a.fig && typeof a.img === 'string').map((a) => a.img); } catch (e) { return []; }
  };
  async function blobRec(r) { return { dataId: offData(), type: r.headers.get('Content-Type') || '', buf: await r.arrayBuffer() }; }

  async function carryNb(id, job) {
    const info = await (await api('/api/notebook?nb=' + encodeURIComponent(id))).json();
    if (!carryOn() || !S.online || info.id !== id) return;
    const old = await offGet('nb', offKey(id));
    const all = job.mode === 'open' && (!old || !old.full || Date.now() - (old.fullAt || 0) > CARRY_FULL_MS
      || (old.info || {}).v !== info.v || (old.info || {}).gen !== info.gen);
    const rec = { dataId: offData(), id, info, full: false, fullAt: (old && old.fullAt) || 0, at: Date.now() };
    await offPut('nb', offKey(id), rec);
    CARRY.have.add(id);
    const keys = (info.pageInfo || []).map((p) => String(p.key));
    const had = new Set((await offTx('page', 'readonly', (o) => unsavedRequest(o.page.getAllKeys(offRange(id))))).map((k) => k.split('\n').pop()));
    const bgs = new Set((await offTx('blob', 'readonly', (o) => unsavedRequest(o.blob.getAllKeys(offRange('bg', id))))));
    for (let i = 0; i < keys.length; i++) {
      const k = keys[i];
      let text = null;
      if (all || !had.has(k) || job.keys.has(k)) {
        await carryPace();
        if (!carryOn() || !S.online) return;
        const r = await api(`/api/page?nb=${encodeURIComponent(id)}&i=${i}`);
        if (r.headers.get('X-Page-Key') !== k) { carryLater(id, 'light'); return; } // 页序在这当中变了：重来一遍
        text = await r.text();
        await carryPutPage(id, k, text, r.headers.get('X-Page-Gen'), false);
      }
      const bk = bgKeyOf(info, i);
      if (bk && !bgs.has(bk)) {
        await carryPace();
        if (!carryOn() || !S.online) return;
        await offPut('blob', bk, await blobRec(await api(bgPathOf(info, i))));
        bgs.add(bk);
      }
      if (text) for (const name of figNames(text)) await carryFig(name);
    }
    // 页序里已经没有的页、旧版本的底图：删掉
    await offTx(['page', 'blob'], 'readwrite', async (o) => {
      for (const k of had) if (!keys.includes(k)) await unsavedRequest(o.page.delete(offKey(id, k)));
      const now = new Set(keys.map((k, i) => bgKeyOf(info, i)).filter(Boolean));
      for (const bk of bgs) if (!now.has(bk)) await unsavedRequest(o.blob.delete(bk));
    });
    await offPut('nb', offKey(id), Object.assign(rec, { full: true, fullAt: all ? Date.now() : rec.fullAt, short: false }));
    CARRY.short.delete(id);
  }

  async function carryFig(name) {
    const fk = offKey('fig', name);
    if (await offTx('blob', 'readonly', (o) => unsavedRequest(o.blob.count(fk)))) return;
    await carryPace();
    if (!carryOn() || !S.online) return;
    await offPut('blob', fk, await blobRec(await api(`/api/figure?f=${encodeURIComponent(name)}`)));
  }

  // 平板拼的存盘内容 rev 在最后（serializePage）：从结尾直接读、直接换，不为一个版本号把整页解析、再拼一遍（大页时几十毫秒，修存盘丢字 F3）。
  // 结尾对不上（服务合好的那份，键的次序不定）时返回 null，照旧整页解析
  const REV_TAIL = /"rev":(-?\d+)\}$/;
  function bodyRev(text) {
    const m = REV_TAIL.exec(text.slice(-32));
    return m ? Number(m[1]) || 0 : null;
  }

  // 存一页的镜像。force：平板自己刚写的、刚存上的（不比版本号）；否则是从电脑取来的：已存的版本号更新、或这一页还有没补存的字，不盖
  async function carryPutPage(nb, key, text, gen, force) {
    let rev = bodyRev(text);
    if (rev === null) { try { rev = Number(JSON.parse(text).rev) || 0; } catch (e) { return; } }
    const k = offKey(nb, key);
    await offTx('page', 'readwrite', async (o) => {
      if (!force) {
        const cur = await unsavedRequest(o.page.get(k));
        if (cur && cur.rev > rev) return;
        for (const job of pendingSaves.values()) if (job.nb === nb && job.key === key) return;
      }
      await unsavedRequest(o.page.put({ dataId: offData(), nb, key, gen: gen == null ? null : Number(gen), rev, body: text }, k));
    });
  }

  // 平板上写了（离线时排进存盘队列）、存上了（服务回了新版本号）、取来了（在线打开一页）：镜像跟着变
  // 每页镜像最后写的是哪一份存盘（存盘序号）：先发出的那份回话后到时，不拿它的旧内容去盖更新的（独立审查查到的：页面要被切走时新的一份照发、先到）
  const carrySeq = new Map();
  function carryWrote(job, rev, savedKey) {
    if (!carryOn() || !offData() || !(CARRY.have.has(job.nb) || isTempNb(job.nb))) return;
    const key = savedKey || job.key;
    if (!key) return;
    if (job.seq) {
      const mk = job.nb + '\n' + key;
      if ((carrySeq.get(mk) || 0) > job.seq) return;
      carrySeq.set(mk, job.seq);
    }
    let text = job.body;
    if (typeof rev === 'number') {
      const tail = REV_TAIL.exec(text.slice(-32));
      if (tail) text = text.slice(0, text.length - tail[0].length) + '"rev":' + rev + '}';
      else { try { const p = JSON.parse(job.body); p.rev = rev; text = JSON.stringify(p); } catch (e) { return; } }
    }
    carryPutPage(job.nb, key, text, job.gen, true).catch((e) => carryShort(job.nb, e));
    // AI 放上来的图是落到纸上、存了这一页才进页面数据的：存上时顺手把图带上
    if (S.online) for (const name of figNames(text)) carryFig(name).catch((e) => carryShort(job.nb, e));
  }

  // 本子换了 id（改名、书换了新版）：带着走的标记、最近开过的跟着换
  function carryRenamed(oldId, newId) {
    if (!oldId || !newId || oldId === newId || !offData() || !store.get('carry', null)) return;
    const st = carryState(), m = (x) => (x === oldId ? newId : x);
    saveCarryState({ recent: [...new Set(st.recent.map(m))], pin: [...new Set(st.pin.map(m))] });
    carryLater(newId, 'open');
  }
  function carryFetched(nb, key, gen, data) {
    if (!carryOn() || !offData() || !CARRY.have.has(nb) || !key) return;
    carryPutPage(nb, key, JSON.stringify(data), gen, false).catch((e) => carryShort(nb, e));
  }

  // 不带着的本子（掉出了最近开过的、又没标带着走）：删掉镜像
  async function carryPrune() {
    const want = carryWanted();
    const ids = (await offTx('nb', 'readonly', (o) => unsavedRequest(o.nb.getAllKeys(offRange()))))
      .map((k) => k.slice(offData().length + 1)).filter((id) => !id.includes('\n'));
    for (const id of ids) {
      if (want.has(id) || isTempNb(id)) continue;
      await offTx(['nb', 'page', 'blob'], 'readwrite', async (o) => {
        await unsavedRequest(o.nb.delete(offKey(id)));
        await unsavedRequest(o.page.delete(offRange(id)));
        await unsavedRequest(o.blob.delete(offRange('bg', id)));
      });
      CARRY.have.delete(id);
      CARRY.short.delete(id);
    }
  }

  // 存储不够（写入报错、配额错误）：顶上说一句哪本没带全，那本标成不全
  function carryShort(id, e) {
    if (!e || !e.store) return;
    CARRY.short.add(id);
    offGet('nb', offKey(id)).then((rec) => rec && offPut('nb', offKey(id), Object.assign(rec, { full: false, short: true }))).catch(() => {});
    if (CARRY.told.has(id)) return;
    CARRY.told.add(id);
    const nb = (S.nbList || []).find((n) => n.id === id) || (S.nb && S.nb.id === id ? S.nb : null);
    showAwayTip('carry', `平板空间不够，《${nb ? padName(nb) : id}》没存全，离线时可能打不开其中几页`);
  }

  // 侧边栏的本子和文件夹（连着时存一份，离线时侧边栏照它列）
  function carryList() {
    if (!carryOn() || !offData() || !S.online) return;
    offPut('meta', offData(), { dataId: offData(), list: S.nbList || [], folders: S.folders || [], top: S.top || null })
      .catch(() => {});
  }

  // 平板上带着哪几本（离线打开时侧边栏据此把没带的灰掉）
  async function carryLoadHave() {
    if (!offData()) return;
    try {
      const keys = await offTx('nb', 'readonly', (o) => unsavedRequest(o.nb.getAllKeys(offRange())));
      for (const k of keys) { const id = k.slice(offData().length + 1); if (!id.includes('\n')) CARRY.have.add(id); }
      for (const op of await opsList()) if (op.type === 'newnb') CARRY.have.add(op.nb);
    } catch (e) { /* 存储用不了 */ }
  }

  // 服务来的事件：这一页、这一本有更新，重取镜像；删了的本子删掉
  function carryEvent(ev) {
    if (ev && (ev.type === 'updated' || ev.type === 'undone') && ev.old && ev.old !== ev.nb && carryOn()) carryRenamed(ev.old, ev.nb);
    if (!carryOn() || !ev || !CARRY.have.has(ev.nb)) { if (ev && ev.type === 'deleted') carryLater(null); return; }
    if (ev.type === 'ai' && ev.key) carryLater(ev.nb, 'light', ev.key);
    else if (ev.type === 'fullPage' || ev.type === 'show') carryLater(ev.nb, 'light');
    else if (ev.type === 'updated' || ev.type === 'undone') carryLater(ev.nb, 'open');
    else if (ev.type === 'deleted') carryLater(null);
  }

  // ---- 离线时从平板上取（api() 在知道连不上、或这一次连不上时调）。取不到返回 null
  const localJson = (d, head) => new Response(JSON.stringify(d), { status: 200, headers: Object.assign({ 'Content-Type': 'application/json', 'X-Ink-Local': '1' }, head || {}) });

  async function localGet(path) {
    if (!offData() || !store.get('offDb', false)) return null;
    const u = new URL(path, location.href), q = u.searchParams;
    try {
      switch (u.pathname) {
        case '/api/notebooks': return localJson((await localLists()).list);
        case '/api/folders': { const l = await localLists(); return localJson({ folders: l.folders, top: l.top }); }
        case '/api/notebook': {
          const info = await localInfo(q.get('nb') || 'scratch');
          if (!info) return null;
          if (q.get('key')) {
            // 平板上存的是另一版：同一个键可能是别的页，新旧页对照只有电脑知道。答不了，当成连不上
            if (q.get('gen') && typeof info.gen === 'number' && Number(q.get('gen')) !== info.gen) return null;
            info.at = info.pageInfo.findIndex((p) => String(p.key) === q.get('key'));
            if (info.at < 0) return null;
          }
          return localJson(info);
        }
        case '/api/page': return await localPage(q.get('nb') || 'scratch', Number(q.get('i') || 0));
        case '/api/bookpage': case '/api/boardbg': {
          if (q.get('old')) return null;
          const info = await localInfo(q.get('nb') || ''), bk = info && bgKeyOf(info, Number(q.get('i') || 0));
          const rec = bk && await offGet('blob', bk);
          return rec ? new Response(new Blob([rec.buf], { type: rec.type }), { headers: { 'Content-Type': rec.type, 'X-Ink-Local': '1' } }) : null;
        }
        default: return null;
      }
    } catch (e) { return null; }
  }

  // 侧边栏：上次连着时存的那份，加上离线新建的本子（放进它建在的那个文件夹）
  async function localLists() {
    const meta = await offGet('meta', offData());
    const ops = await opsList();
    let list, flds, top = null;
    if (meta) { list = meta.list.slice(); flds = JSON.parse(JSON.stringify(meta.folders || [])); top = meta.top; } else {
      // 没存过侧边栏：列带着的那几本
      list = [];
      for (const id of CARRY.have) {
        const rec = await offGet('nb', offKey(id));
        if (rec) list.push({ id, title: rec.info.title });
      }
      flds = [];
    }
    for (const op of ops) {
      if (op.type !== 'newnb' || op.done || list.some((n) => n.id === op.nb)) continue;
      list.push({ id: op.nb, title: op.title });
      const f = op.folder && flds.find((x) => x.id === op.folder);
      if (f) f.items = [...(f.items || []), op.nb];
    }
    return { list, folders: flds, top };
  }

  // 一本的样子：电脑上那份的镜像（离线新建的本子照它的建本操作现编），再叠上离线插的页
  async function localInfo(id) {
    const ops = await opsList();
    const mk = ops.find((o) => o.type === 'newnb' && o.nb === id && !o.done);
    let info;
    if (mk) {
      info = { id, title: mk.title, kind: 'pad', pages: 1, sizes: [{ w: W, h: blankH(mk.paper, null, 0) }],
        pageInfo: [{ key: mk.tkey, pdf: null, board: null, blank: true, hiddenSlide: false }], hidden: 0, paper: mk.paper,
        flow: false, flowSet: false, local: false, target: null };
    } else {
      const rec = await offGet('nb', offKey(id)).catch(() => null);
      if (rec) info = JSON.parse(JSON.stringify(rec.info));
      else if (S.nb && S.nb.id === id) info = JSON.parse(JSON.stringify(S.nb)); // 没带着（或退路清掉了），可眼前开着它：照手上的
      else return null;
    }
    for (const op of ops) if (op.type === 'insert' && op.nb === id && !op.done) overlayInsert(info, op);
    return info;
  }

  // 空白纸的高度：和服务的 blank_height 一样（竖版 A4；横版跟前面最近一页文档页一样大，那一页是横的话，否则 A4 横向）
  function blankH(orient, info, at) {
    if (orient !== 'landscape') return SCRATCH_H;
    for (let j = at - 1; info && j >= 0; j--) {
      const p = info.pageInfo[j];
      if (p && p.pdf !== null && p.pdf !== undefined) { const h = info.sizes[j].h; if (h < W) return h; break; }
    }
    return Math.round((W / 1.414) * 10) / 10;
  }

  function overlayInsert(info, op) {
    if (info.pageInfo.some((p) => String(p.key) === op.tkey)) return;
    const j = info.pageInfo.findIndex((p) => String(p.key) === op.afterKey), at = j < 0 ? info.pageInfo.length : j + 1;
    info.pageInfo.splice(at, 0, { key: op.tkey, pdf: null, board: null, blank: true, hiddenSlide: false });
    info.sizes.splice(at, 0, { w: W, h: blankH(op.orient || info.paper, info, at) });
    if (Array.isArray(info.titles)) info.titles.splice(at, 0, '空白页');
    info.pages = info.pageInfo.length;
  }

  // 一页：平板上最新的那份——存盘队列里还没存上的（离线写的、没补存的）先，没有再用镜像；离线新建的页一开始是空的
  async function localPage(nb, i) {
    const info = await localInfo(nb), pi = info && info.pageInfo[i];
    if (!pi) return null;
    const key = String(pi.key);
    let body = null;
    for (const job of pendingSaves.values()) if (job.nb === nb && job.key === key) body = job.body;
    if (!body) { const rec = await offGet('page', offKey(nb, key)); if (rec) body = rec.body; }
    if (!body && isTempKey(key)) body = JSON.stringify({ v: 1, strokes: [], ai: [], reads: [] });
    if (!body) return null;
    for (const name of figNames(body)) {
      if (FIGOFF.has(name)) continue;
      const rec = await offGet('blob', offKey('fig', name)).catch(() => null);
      if (rec) FIGOFF.set(name, URL.createObjectURL(new Blob([rec.buf], { type: rec.type })));
    }
    const head = { 'X-Page-Key': key };
    if (typeof info.gen === 'number') head['X-Page-Gen'] = String(info.gen);
    return new Response(body, { headers: Object.assign({ 'Content-Type': 'application/json', 'X-Ink-Local': '1' }, head) });
  }

  // ---- 离线操作队列（ops）：离线插的页、建的本子。阶段 3 往里排「离线点 AI」
  // 一项：{ seq（自动编号，顺序）, dataId, id（操作编号，发给服务的 op）, type: 'insert' | 'newnb', at,
  //        insert: nb（本子 id，可以是临时的）, afterKey（插在哪一页后面，可以是临时键）, orient, tkey（新页的临时键）
  //        newnb: nb（临时 id）, title, paper, folder, tkey（第一页的临时键）
  //        done（重放完了：{ nb（真 id）, key（真键）}；换完键就删掉这一项） }
  // localStorage 的 offOps 记着有没有排着的（没开离线副本时也照样重放：里面是用户新建的页）
  async function opsList() {
    if (!offData() || !store.get('offDb', false)) return [];
    try { return (await offTx('ops', 'readonly', (o) => unsavedRequest(o.ops.getAll()))).filter((op) => op.dataId === offData()); } catch (e) { return []; }
  }
  const newOpId = () => 'op-' + tempHex() + tempHex();
  async function opsAdd(op) {
    await offTx('ops', 'readwrite', (o) => unsavedRequest(o.ops.add(Object.assign({ dataId: offData(), id: newOpId(), at: Date.now() }, op))));
    store.set('offOps', true);
  }

  // 离线（或这一次连不上）时插一页：先用临时键排进队列，眼前这本叠上这一页，翻过去
  async function offlineInsert(orient, opId) {
    const nb = S.nb;
    queueSave();
    const op = { type: 'insert', nb: nb.id, afterKey: curKey(), orient: orient || undefined, tkey: 't' + tempHex() };
    if (opId) op.id = opId;
    try { await opsAdd(op); } catch (e) { toast('平板存储用不了，离线时不能加页', 4000); return; }
    if (S.nb !== nb) return;
    const info = JSON.parse(JSON.stringify(nb));
    overlayInsert(info, op);
    const at = info.pageInfo.findIndex((p) => String(p.key) === op.tkey);
    remapOrder(info);
    S.page = null;
    S.thumbVer = Date.now();
    await openPage(at);
    toast(`已在第 ${at} 页后加了一张空白页`, 2000);
    if (S.online) setTimeout(replayOps, 1500); // 其实连着（只是这一次没连上）：过一会儿就建到电脑上
  }

  // 离线（或这一次连不上）时新建本子
  async function offlineNewNotebook(title, paper, folder, opId) {
    const op = { type: 'newnb', nb: 'tnb:' + tempHex(), title, paper: paper === 'landscape' ? 'landscape' : 'portrait', folder: folder || '', tkey: 't' + tempHex() };
    if (opId) op.id = opId;
    try { await opsAdd(op); } catch (e) { toast('平板存储用不了，离线时不能新建本子', 4000); return null; }
    CARRY.have.add(op.nb);
    if (S.online) setTimeout(replayOps, 1500);
    return op;
  }

  // ---- 离线点「AI」先排着（2026-12-13 第四步第一批阶段 3）：ops 里 type 为 'send' 的那几项，不走上面 done 那一套
  // 一项：{ seq, dataId, id, at（点的时刻）, type: 'send', nb（本子 id，可以是临时的）, key（页的键，可以是临时的），
  //        i（点时是第几页）、title（本子名）——只给顶上那一条说是哪一页，entry：'page'（点「AI」）| 'sel'（套索圈着点的，ids 是圈中的笔迹），
  //        viewport（点的时候屏幕上看得见的那块，交的时候照它）, fail（上次没交成的原因：停在这一项，等用户「再交一次」或「不交了」） }
  // 同一页排两次只算一页：后点的那次换掉前一次的内容，位置不动。连上以后等重放、补存都办完，按顺序照现有交稿那条路交出去，
  // 交的是交出去那一刻这一页的样子（暂定：服务按存着的页拼消息，排队那一刻的样子服务那边没有；排着以后接着写的字多半也想让 AI 看到）
  const SENDQ = { list: [], busy: false, open: false };
  const canQueueSend = () => Boolean(window.indexedDB && offData() && (carryOn() || store.get('offOps', false)));
  async function sendOps() { return (await opsList()).filter((op) => op.type === 'send').sort((a, b) => a.seq - b.seq); }
  async function refreshSendQ() {
    SENDQ.list = await sendOps().catch(() => []);
    renderSendQ();
  }
  const putOp = (op) => offTx('ops', 'readwrite', (o) => unsavedRequest(o.ops.put(op)));
  const dropOp = (seq) => offTx('ops', 'readwrite', (o) => unsavedRequest(o.ops.delete(seq)));
  // 排着只发圈中的、连回时没法照套索交的（人不在那一页、圈中的笔擦光了）：这一项停着（op.park 写这句），不改成整页交，
  // 也不挡后面排着的；人回到那一页点「再发一次」时照套索交（2026-12-16 A2）
  const PARK = '回原页核对后再发';
  // 排着的页存字时撞上了别的设备的改动（409）：屏幕上换成了那边的版本，这边写的另存在电脑上。照排着的发，交出去的是没写过这些字的那一页，
  // 所以停住、说明，等人看过再发。clash：存盘队列的键 → 撞上的时刻（比它早排的才停；人看过以后又点「AI」的照常发）
  const CLASH = '这一页已换成别的设备上的版本，看过后再发';
  const clash = new Map();
  const clashed = (op) => op.at < (clash.get(jobKey(op.nb, op.key, op.i, op.gen)) || 0);
  async function parkClashed(job) {
    const at = Date.now();
    for (const v of [job, job.view]) if (v && v.key) clash.set(jobKey(job.nb, v.key, job.i, v.gen), at);
    if (!(await opsList()).length) return;
    for (const op of await sendOps()) if (clashed(op)) await putSame(op, { park: CLASH });
    await refreshSendQ();
  }
  // 改、拿掉排着的一项以前先看它还是不是手上这一份：正在发的时候人又在那一页点了「AI」，那一项已经换成新的一次（at 变了），留着它。
  // 看和改在同一次事务里，中间插不进别的。改成了返回 true，已经换成新的一次（或没了）返回 false，平板存储出错返回 null
  async function sameOp(op) {
    const now = (await sendOps()).find((o) => o.seq === op.seq);
    return now && now.at === op.at ? now : null;
  }
  async function changeSame(op, work) {
    try {
      return await offTx('ops', 'readwrite', async (o) => {
        const now = await unsavedRequest(o.ops.get(op.seq));
        if (!now || now.at !== op.at) return false;
        await unsavedRequest(work(o.ops));
        return true;
      });
    } catch (e) { return null; }
  }
  function putSame(op, set) {
    delete op.fail;
    delete op.park;
    Object.assign(op, set);
    return changeSame(op, (ops) => ops.put(op));
  }
  // 交成了的：拿掉。平板存储出错、一时删不掉的记在 sentOps 里，以后只再删、不再交
  const sentOps = new Set();
  const sentMark = (op) => op.seq + '@' + op.at;
  function dropSame(op) {
    sentOps.add(sentMark(op));
    return changeSame(op, (ops) => ops.delete(op.seq));
  }
  // 点「AI」那一刻选的「只这一次」发往的对话，连回时已经断开：这一项停住，不改发给别的对话（2026-12-16 A2）
  const ONCE_GONE = '「只这一次」选的对话已断开：打开这一页再点「AI」另选一个';

  // 「先不带的页」（2026-12-16 A1，暂定）：排队列表里点了「不发了」的页记在这台平板上（localStorage，按数据文件夹、本子、页的键），
  // 以后这本里几页一起交——连回后自动发的、在别的页点「AI」带上的——都不带它（发给服务的 skip_keys）；
  // 用户在那一页自己再点「AI」（在线点、离线排队都算）就拿掉。离线新建的页先记临时键，建到电脑上以后换成真键（doReplay）
  const skipList = () => (store.get('sendSkip', []) || []).filter((x) => x && typeof x.nb === 'string' && typeof x.key === 'string');
  function skipAdd(nb, key) {
    const d = offData(), list = skipList();
    if (key && !list.some((x) => x.d === d && x.nb === nb && x.key === key)) store.set('sendSkip', list.concat([{ d, nb, key }]));
  }
  function skipDrop(nb, key) {
    const d = offData(), list = skipList(), rest = list.filter((x) => !(x.d === d && x.nb === nb && x.key === key));
    if (rest.length !== list.length) store.set('sendSkip', rest);
  }
  // 几页一起交时这本不带哪几页：「先不带的页」，加上还排着只发圈中的那几页（免得被整页带走，A2）、撞上别处改动等人看过的那几页；
  // except（眼前这一页）不算。gen：这次交的是第几版——排着的还记着旧版的键的，先问电脑它在这一版里是哪一页
  async function skipKeysFor(nb, except, gen) {
    const d = offData(), out = new Set(skipList().filter((x) => x.d === d && x.nb === nb).map((x) => x.key));
    for (const op of await sendOps().catch(() => [])) {
      if (op.entry !== 'sel' && op.park !== CLASH && !clashed(op)) continue;
      if (op.nb === nb && sameGen(op.gen, gen)) out.add(op.key);
      else if (typeof op.gen === 'number' && typeof gen === 'number') {
        const r = await placeOf(op.nb, op.key, op.gen);
        // 问不到它在这一版里是哪一页（连不上、回的是另一版）：这次先不交，免得把它整页带走。当成连不上办，过一会儿再来
        if (!r.gone && (!r.info || (r.info.id === nb ? nbGen(r.info) !== gen : op.nb === nb))) throw new TypeError('Failed to fetch');
        const p = r.info && r.info.id === nb ? (r.info.pageInfo || [])[r.at] : null;
        if (p) out.add(String(p.key));
      }
    }
    out.delete(except);
    return [...out];
  }
  // 在线点「AI」交出去了：这一页还排着的那几项拿掉（不再另交一次）
  // gen：文档页那一页是第几版时取的（2026-12-20 C19）：排着的是另一版的同一个键（新版里可能是别的页）时不算这一页
  const sameGen = (a, b) => !(typeof a === 'number' && typeof b === 'number' && a !== b);
  async function unqueuePage(nb, key, gen) {
    const mine = (await sendOps().catch(() => [])).filter((o) => o.nb === nb && o.key === key && sameGen(o.gen, gen));
    if (!mine.length) return;
    for (const o of mine) await dropOp(o.seq).catch(() => {});
    if (!(await opsList()).length) store.set('offOps', false);
    await refreshSendQ();
  }

  async function queueSend(only) {
    queueSave();
    const nb = S.nb, sel = Boolean(only && only.size), choice = currentOnce();
    // once：点「AI」那一刻选的「只这一次」发往的对话（2026-12-16）：连回后发给它，它不在了这一项停住
    // gen：文档页这一页是第几版时取的（2026-12-20 C19）：重发时按排的时候记下的键和 gen 找它现在是哪一页（sendOne），不按重发那一刻手上的
    const op = { type: 'send', nb: nb.id, key: curKey(), gen: curKey() && typeof curGen() === 'number' ? curGen() : undefined, i: S.idx, title: nb.title || '', entry: sel ? 'sel' : 'page',
      ids: sel ? [...only] : undefined, viewport: sel ? undefined : { ...visiblePageWindow(), w: VW, h: VH },
      once: choice ? { sid: choice.session.sid } : undefined };
    let again = null;
    try {
      again = (await sendOps()).find((o) => o.nb === op.nb && o.key === op.key && sameGen(o.gen, op.gen)) || null;
      if (again) { delete again.fail; delete again.park; await putOp(Object.assign(again, op, { at: Date.now() })); } else await opsAdd(op);
    } catch (e) { toast('平板存储用不了，离线时不能排队发给 AI', 4000); return; }
    await refreshSendQ();
    toast(again ? '这一页已在排队，连上电脑后自动发给 AI' : '已排队，连上电脑后自动发给 AI', 3000);
    if (S.online) setTimeout(() => replayOps().then(() => sendQueued()), 1500); // 连着（这一页是离线新建的）：先建到电脑上再交
  }

  async function unqueueSend(seq) {
    const op = SENDQ.list.find((o) => o.seq === seq);
    await dropOp(seq).catch(() => {});
    if (op) skipAdd(op.nb, op.key); // 「不发了」的页：以后这本几页一起交时也不带（2026-12-16 A1）
    if (!(await opsList()).length) store.set('offOps', false);
    await refreshSendQ();
    if (S.online && SENDQ.list.length) sendQueued(); // 拿掉的是停住的那一项：后面的接着交
  }

  // 连上以后按顺序交排着的。retry：用户点了「再发一次」时顶上写着的那一项的 seq（上次停在没交成的那一项上，平时不自动再试它；
  // 停着等回原页核对的也再看一次。撞上别处改动停着的，只放行顶上写着的这一项：别的那几页人还没看过）
  async function sendQueued(retry) {
    if (SENDQ.busy || !S.online || !S.cfg || !offData() || !store.get('offDb', false)) return;
    SENDQ.busy = true;
    let later = false, again = false;
    try {
      const ops = await sendOps(), head = ops.find((o) => !o.park); // 停着等回原页核对的不挡后面（2026-12-16 A2）
      if (!ops.length || (!retry && (!head || head.fail))) return;
      renderSendQ();
      await refreshSessions();
      const covered = new Set(); // 几页一起交时一起交掉的：「本子\n键\n第几版」（服务回话里的 keys，实际带了的）
      const mark = (op, key) => [op.nb, key, op.gen ?? ''].join('\n');
      for (const op of ops) {
        if (sentOps.has(sentMark(op))) { await dropSame(op); continue; }
        if (covered.size) await settleOp(op); // 前面那几项换成了新版的键：这一项也先换了再比，旧版的同一个键可能是别的页
        if (covered.has(mark(op, op.key))) { if ((await dropSame(op)) === false) again = true; continue; }
        if (op.park && (!retry || (op.park === CLASH && op.seq !== retry))) continue;
        const now = await sameOp(op);
        if (!now) { again = true; continue; } // 交前面那几项时这一项拿掉了（在线点「AI」替掉的、「不发了」的），或又点了一次：过一会儿照新的发
        if (now.park === CLASH && op.seq !== retry) continue; // 交前面那几项时撞上的
        if (op.seq === retry) for (const [k, t] of clash) if (t > op.at && k === jobKey(op.nb, op.key, op.i, op.gen)) clash.delete(k); // 人看过了，点了「再发一次」
        const r = await sendOne(op);
        if (r && r.ok) {
          for (const k of r.keys) covered.add(mark(op, k));
          // 只撤服务说带了的（2026-12-16 A3）；这一页没带上（比如空了）：留着，过一会儿再试，那时照实说为什么
          if (!r.keys.includes(op.key) || (await dropSame(op)) === false) again = true;
          await refreshSendQ();
          continue;
        }
        if (r && r.park) { // 回原页核对后再发：留着、写原因，接着交后面的
          if ((op.park !== r.park || op.fail) && (await putSame(op, { park: r.park })) === false) again = true;
          continue;
        }
        if (r === null) { later = true; break; } // 又连不上了、还在补存、这一页还没建到电脑上：过一会儿接着，不算没交成
        if ((await putSame(op, { fail: String(r || '没发出去') })) === false) again = true;
        break;
      }
      if (!(await opsList()).length) store.set('offOps', false);
    } finally {
      SENDQ.busy = false;
      await refreshSendQ();
    }
    if ((later || again) && S.online) setTimeout(sendQueued, 5000);
  }

  // 文档页（排的时候记了 gen，2026-12-20 C19）：先按排的时候记下的键和 gen 问电脑它现在是哪一页，这一项换成新版的键和 gen
  // （书在那之后换了版，原来的键在新版里可能是别的页）；那一页在新版里没了就停住、说明，不交别的页。
  // 换好了（或不用换）返回 undefined；没换成的返回 sendOne 该回的：一句原因，或 null（连不上，过一会儿再试）
  async function settleOp(op) {
    if (typeof op.gen !== 'number') return undefined;
    const r = await placeOf(op.nb, op.key, op.gen);
    if (!r.info && !r.gone) return null;
    const p = r.info ? (r.info.pageInfo || [])[r.at] : null;
    if (!p) {
      try { await api('/api/notebook?nb=' + encodeURIComponent(op.nb)); } catch (e) { if (e.status === 404) return '这一本已经删了'; if (e instanceof TypeError) return null; }
      return GONE_Q;
    }
    if (String(p.key) !== op.key || nbGen(r.info) !== op.gen || r.info.id !== op.nb) {
      Object.assign(op, { nb: r.info.id, key: String(p.key), gen: nbGen(r.info), i: r.at }); // i：顶上那一条写第几页用
      await changeSame(op, (ops) => ops.put(op));
    }
    return undefined;
  }

  // 交一项：交出去了 { ok, keys（这次一起交掉的页的键）}；没交成是一句原因；null 是先等一会儿
  async function sendOne(op) {
    if (isTempNb(op.nb) || isTempKey(op.key)) return null; // 这一页（这本）还没建到电脑上：等重放办完
    if (clashed(op)) return { park: CLASH };
    const bad = await settleOp(op);
    if (bad !== undefined) return bad;
    const here = () => S.nb && S.nb.id === op.nb && curKey() === op.key && sameGen(curGen(), op.gen);
    // 还没存上的：换版重开时换到新版下排的那一项按它显示的键和 gen（job.view）认
    const unsaved = () => (S.dirty && here())
      || Array.from(pendingSaves.values()).some((j) => { const v = j.view || j; return j.nb === op.nb && v.key === op.key && sameGen(v.gen, op.gen); });
    if (unsaved()) await flushSave();
    if (clashed(op)) return { park: CLASH }; // 刚才那一下撞上了别的设备的改动
    if (unsaved()) return null; // 这一页的字还没存上：交出去的会是旧的，等存上
    if (S.page && here()) return sendHere(op);
    return sendElsewhere(op);
  }
  const GONE_Q = '这本已更新，这页已不在新版里';
  // keys：交出去了却没说交了哪几页时（只交这一页的 send，或旧的服务）照这个算；几页一起交的按回话里的 keys
  const sendOutcome = (r, keys) => (r === true ? { ok: true, keys } : r && r.sent ? { ok: true, keys: r.keys || keys }
    : r instanceof TypeError ? null : r?.data?.onceGone ? ONCE_GONE : r && r.message ? r.message : r === undefined ? null : '没发出去');

  // 排着的正是眼前这一页：照点「AI」的那条路（别的页也有新写的就几页一起交，否则交这一页；套索圈着点的只交圈中的）。
  // 发往点「AI」那一刻选的「只这一次」（op.once），没选的发往这本的对话，不看现在选的（2026-12-16 A2）
  async function sendHere(op) {
    const page = S.page, nb = S.nb, tap = prepTap(true); // 分段计时：排着的从真正交出去这一刻算，标 queued
    if (S.sending || S.checking) return null;
    if (nb.local) return `《${nb.title}》当前只在本地，不发给 AI`;
    if (!S.sessions.length) return NO_SESSION;
    const queued = { once: (op.once && op.once.sid) || '' };
    if (queued.once && !S.sessions.some((s) => s.sid === queued.once)) return ONCE_GONE;
    const t = nbTarget();
    // 交出去了：这一页上还选着同一个「只这一次」的，算用掉了（和在线点「AI」交出去一样）
    const out = (r, keys) => {
      const c = currentOnce();
      if ((r === true || r?.sent) && c && c.session.sid === queued.once) finishOnce(c);
      return sendOutcome(r, keys);
    };
    if (!queued.once && (t.gone || t.pick)) return t.gone ? `原对话「${t.gone.label}」已断开：打开这一页再点「AI」换个对话` : '这本还没选对话：打开这一页再点「AI」选一个';
    if (op.entry === 'sel' && Array.isArray(op.ids)) {
      const only = new Set(op.ids.filter((id) => page.strokes.some((s) => s.id === id && !s.erasedAt)));
      if (!only.size) return { park: PARK }; // 圈中的笔都擦掉了：不改成整页交，留着等用户核对
      return out(await send(only, undefined, tap, queued), [op.key]);
    }
    const d = await newPages(queued);
    if (page !== S.page || nb !== S.nb) return null;
    if (d.more) return out(await sendAll(true, d.others, op.viewport, tap, queued), [op.key, ...d.others.map((i) => keyAt(nb, i))]);
    if (!page.strokes.some((s) => !s.erasedAt) && !(page.ai || []).some((a) => !a.erasedAt)) return '这一页还没写字';
    return out(await send(undefined, op.viewport, tap, queued), [op.key]);
  }

  // 排着的不是眼前这一页：不翻过去（用户可能正在别的页上写），照「几页一起交」那条路由电脑画这本里新写的页交出去。
  // 排着只发圈中的不这样交（会变成交整本新写的页）：停着，等人回到那一页（2026-12-16 A2）
  async function sendElsewhere(op) {
    const enc = encodeURIComponent, once = (op.once && op.once.sid) || '';
    if (op.entry === 'sel') return { park: PARK };
    try {
      const info = await (await api('/api/notebook?nb=' + enc(op.nb))).json();
      if (info.local) return `《${info.title || op.title}》当前只在本地，不发给 AI`;
      if (!(info.pageInfo || []).some((p) => p && String(p.key) === op.key)) return '这一页已经删了';
      const d = await (await api(`/api/new-pages?nb=${enc(op.nb)}&key=${enc(op.key)}${once ? '&once=' + enc(once) : ''}`)).json();
      const keys = (d.keys || []).map(String);
      if (!keys.includes(op.key)) return '上次发给 AI 以后没写新的：打开这一页再点「AI」';
      const body = { nb: op.nb, target: '', only_new: true, key: op.key, size: S.size };
      if (typeof op.gen === 'number') body.gen = op.gen; // 文档页：sendOne 刚换成的新版的键和 gen（C19）
      if (once) body.once = once;
      if (op.viewport) body.viewport = op.viewport;
      const skip = await skipKeysFor(op.nb, op.key, op.gen); // 这次不带的页：「不发了」的、还排着只发圈中的
      if (skip.length) body.skip_keys = skip;
      const res = await postJson('/api/send-all', body);
      if (S.nb && S.nb.id === op.nb) startRound(res.id, op.nb, res.target);
      sentNotice(sentAllText(res), res.more > 0 ? 5000 : 3000);
      catchUpSend(res.id);
      return { ok: true, keys: sentKeys(res) || keys };
    } catch (e) {
      if (e instanceof TypeError) return null;
      if (e.status === 404) return '这一本已经删了';
      if (e.status === 410 && e.data && e.data.onceGone) return ONCE_GONE;
      if (e.status === 410 && e.data && (e.data.gone || e.data.pick)) return '原对话不在了：打开这一页再点「AI」另选一个';
      return e.message || '没发出去';
    }
  }

  // 顶上那一条：排着几页、正在交、哪一页没交成；点「排着哪几页」列出每一页，各带一个「不交了」
  function sendQPageNo(op) {
    const j = S.nb && S.nb.id === op.nb ? indexOfKey(op.key) : -1;
    return (j >= 0 ? j : op.i || 0) + 1;
  }
  function renderSendQ() {
    const bar = $('#sendQ');
    if (!bar) return;
    const list = SENDQ.list, n = list.length;
    bar.hidden = !n;
    if (!n) { SENDQ.open = false; $('#sendQList').hidden = true; placeQ(); return; }
    // 顶上写哪一项：没交成停住的那一项；没有就写停着等回原页核对的那一项（正在交别的时先写正在交）
    const busy = SENDQ.busy && S.online, stop = list.find((o) => o.fail) || (busy ? null : list.find((o) => o.park));
    SENDQ.stop = stop ? stop.seq : 0; // 点「再发一次」放行的是这一项（sendQueued）
    $('#sendQMsg').textContent = stop ? `《${stop.title}》第 ${sendQPageNo(stop)} 页没发出去：${stop.fail || stop.park}`
      : busy ? `正在把排队的 ${n} 页发给 AI` : `${n} 页在排队，连上电脑后自动发给 AI`;
    $('#sendQRetry').hidden = !stop || !S.online;
    const more = $('#sendQMore');
    more.textContent = SENDQ.open ? '收起' : '看排队的页';
    more.setAttribute('aria-expanded', String(SENDQ.open));
    const ul = $('#sendQList');
    ul.hidden = !SENDQ.open;
    ul.textContent = '';
    for (const op of list) {
      const li = document.createElement('li');
      const name = document.createElement('span');
      name.textContent = `《${op.title}》第 ${sendQPageNo(op)} 页`;
      const b = document.createElement('button');
      b.textContent = '不发了';
      b.addEventListener('click', () => unqueueSend(op.seq));
      li.append(name, b);
      ul.append(li);
    }
    placeSendQ();
    placeQ();
  }
  // 排在出问题那一句、「出门也能用」那句提示下面
  function placeSendQ() {
    const bar = $('#sendQ');
    if (!bar || bar.hidden) return;
    bar.style.top = '';
    let bottom = 0;
    for (const sel of ['#trouble', '#awayTip']) {
      const e = $(sel);
      if (e && !e.hidden) { const r = e.getBoundingClientRect(); if (r.height) bottom = Math.max(bottom, r.bottom); }
    }
    if (bottom) bar.style.top = Math.round(bottom + 8) + 'px';
  }

  // 连上了：按顺序重放，拿到真键再换掉平板各处的临时键，补存。重放到一半又断了的，下次接着（已经办完的记着结果，不再发）
  let replaying2 = null;
  function replayOps() {
    if (!replaying2) replaying2 = doReplay().finally(() => { replaying2 = null; });
    return replaying2;
  }
  async function doReplay() {
    if (!store.get('offOps', false) || !offData()) return;
    const ops = (await opsList()).sort((a, b) => a.seq - b.seq);
    const nbMap = {}, keyMap = {};
    for (const op of ops) if (op.done) { nbMap[op.nb] = op.done.nb; keyMap[op.tkey] = op.done.key; }
    for (const op of ops) {
      if (op.done) continue;
      let done;
      try {
        if (op.type === 'newnb') done = await replayNew(op, op.id, op.title, op.paper, op.folder);
        else if (op.type === 'insert') {
          const nb = nbMap[op.nb] || op.nb, after = keyMap[op.afterKey] || op.afterKey;
          if (isTempNb(nb)) continue; // 建它的那一步没办成：等下次
          done = await replayInsert(op, nb, after);
        } else continue; // 阶段 3 以后排的别的事
      } catch (e) {
        if (e instanceof TypeError) break; // 又连不上了：下次接着
        toast('离线加的页没能存到电脑上：' + e.message + '（字还留在这台平板上）', 8000);
        break;
      }
      nbMap[op.nb] = done.nb;
      keyMap[op.tkey] = done.key;
      op.done = done;
      await offTx('ops', 'readwrite', (o) => unsavedRequest(o.ops.put(op))).catch(() => {});
    }
    if (!Object.keys(keyMap).length) return;
    // 排着交给 AI 的（阶段 3）：临时的本子 id、页键换成真的（办完的那几项下面就删了，换的对照表留不到下次）
    await offTx('ops', 'readwrite', async (o) => {
      for (const op of await unsavedRequest(o.ops.getAll())) {
        if (op.type !== 'send' || op.dataId !== offData() || !(nbMap[op.nb] || keyMap[op.key])) continue;
        await unsavedRequest(o.ops.put(Object.assign(op, { nb: nbMap[op.nb] || op.nb, key: keyMap[op.key] || op.key })));
      }
    }).catch(() => {});
    // 「先不带的页」（2026-12-16）：临时的本子 id、页键同样换成真的
    const skips = skipList();
    if (skips.some((x) => nbMap[x.nb] || keyMap[x.key])) store.set('sendSkip', skips.map((x) => Object.assign({}, x, { nb: nbMap[x.nb] || x.nb, key: keyMap[x.key] || x.key })));
    await remapTemp(nbMap, keyMap); // 眼前这本的页序换成电脑上的：连回来时 carryBack 在重放、补存以后做（carrySyncCurrent，阶段 3 起这里不再重复做）
    // 换完了：办完的那几项删掉
    await offTx('ops', 'readwrite', async (o) => { for (const op of ops) if (op.done) await unsavedRequest(o.ops.delete(op.seq)); }).catch(() => {});
    if (!(await opsList()).length) store.set('offOps', false);
    await flushSave();
    await refreshSendQ();
  }

  // 眼前这本的页序、本子信息换成电脑上的（离线新建的本子拿到全的信息、离线插的页排到电脑上的位置）。
  // 照 syncOrder 的规矩：这一页还在载入、正在写、擦、套索、挪纸、回放、对比时等一会儿再换
  async function carrySyncCurrent() {
    const busy = () => !S.page || orderBusy || S.cur || S.erasing || lassoBusy() || touches.size || gesture || S.replay || S.compare;
    for (let t = 0; t < 200 && S.nb && busy(); t++) await nap(300);
    const nb = S.nb;
    if (!nb || isTempNb(nb.id) || busy()) return;
    orderBusy = true;
    try {
      let info;
      try { info = await (await api('/api/notebook?nb=' + encodeURIComponent(nb.id))).json(); } catch (e) { return; }
      if (S.nb !== nb || !S.page || info.id !== nb.id || nbGen(info) !== nbGen(nb)) return;
      relabelPages(info);
    } finally {
      orderBusy = false;
    }
  }

  const postJson = async (path, body) => (await api(path, { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } })).json();

  async function replayNew(op, id, title, paper, folder) {
    const body = { title, paper, op: id };
    if (folder) body.folder = folder;
    const info = await postJson('/api/notebook/new', body);
    return { nb: info.id, key: String(info.pageInfo[0].key) };
  }

  // 插页的退路：插在后面的那一页在别处删掉了，就插到这本最后；整本在别处删掉了，另建一本「原名（离线时加的页）」放这一页
  async function replayInsert(op, nb, after) {
    const body = { nb, after: -1, orient: op.orient, op: op.id };
    if (after && !isTempKey(after)) body.afterKey = after;
    try {
      const res = await postJson('/api/page/insert', body);
      return { nb, key: String(res.key) };
    } catch (e) {
      if (e.status === 400 && body.afterKey) {
        delete body.afterKey;
        body.after = 1e6;
        const res = await postJson('/api/page/insert', body);
        return { nb, key: String(res.key) };
      }
      if (e.status === 404) {
        const t = ((S.nbList || []).find((n) => n.id === nb) || {}).title || '';
        return replayNew(op, op.id + '.nb', (t ? t + '（' : '（') + '离线时加的页）', op.orient === 'landscape' ? 'landscape' : 'portrait', '');
      }
      throw e;
    }
  }

  // 临时键、临时本子 id 换成真的：存盘队列、留在平板的字、手上的页、本子信息、侧边栏、记着的位置、最近开过的、镜像
  // 先把手上（内存里）的全换完，中间不等任何东西：换到一半时存盘的定时器到了，排进来的也是真键；再改库里的留底和镜像。
  // 返回眼前这本换过没有
  async function remapTemp(nbMap, keyMap) {
    const nbOf = (id) => nbMap[id] || id, keyOf = (k) => keyMap[k] || k;
    for (const [k, job] of Array.from(pendingSaves)) {
      const nn = nbOf(job.nb), nk = keyOf(job.key);
      if (nn === job.nb && nk === job.key) continue;
      pendingSaves.delete(k);
      job.nb = nn;
      job.key = nk;
      if (job.page) pageKeys.set(job.page, nk);
      const k2 = jobKey(nn, nk, job.i, job.gen);
      pendingSaves.set(k2, job);
      const row = keptHere.get(k);
      if (row) { keptHere.delete(k); keptHere.set(k2, Object.assign({}, row, { nb: nn, key: nk })); } // 库里那一份下面一起改
    }
    for (const [k, row] of Array.from(keptHere)) { // 不在存盘队列里的留底（正在存的那一刻）
      if (!nbMap[row.nb] && !keyMap[row.key]) continue;
      keptHere.delete(k);
      keptHere.set(jobKey(nbOf(row.nb), keyOf(row.key), row.i, row.gen), Object.assign({}, row, { nb: nbOf(row.nb), key: keyOf(row.key) }));
    }
    for (const pg of [S.page, ...Array.from(S.flowCache.values()).map((e) => e.page)]) if (pg && keyMap[pageKeys.get(pg)]) pageKeys.set(pg, keyMap[pageKeys.get(pg)]);
    const cur = S.nb;
    let touched = false;
    if (cur) {
      if (nbMap[cur.id]) {
        const old = cur.id;
        cur.id = nbMap[old];
        const re = (pk) => (pk.startsWith(old + '#') ? cur.id + pk.slice(old.length) : pk);
        for (const [k, v] of Array.from(S.undos)) { S.undos.delete(k); S.undos.set(re(k), v); }
        for (const [k, v] of Array.from(held)) { held.delete(k); held.set(re(k), v); }
        for (const k of Array.from(S.pendingPages)) { S.pendingPages.delete(k); S.pendingPages.add(re(k)); }
        touched = true;
      }
      for (const p of cur.pageInfo || []) if (keyMap[p.key]) { p.key = keyMap[p.key]; touched = true; }
    }
    for (const n of S.nbList || []) if (nbMap[n.id]) n.id = nbMap[n.id];
    for (const f of S.folders || []) if (Array.isArray(f.items)) f.items = f.items.map(nbOf);
    const pos = store.get('pos', null);
    if (pos && nbMap[pos.nb]) store.set('pos', Object.assign(pos, { nb: nbMap[pos.nb] }));
    if (store.get('carry', null)) {
      const st = carryState();
      saveCarryState({ recent: st.recent.map(nbOf), pin: st.pin.map(nbOf) });
    }
    for (const id of Object.keys(nbMap)) { CARRY.have.delete(id); if (carryOn()) CARRY.have.add(nbMap[id]); }
    if (touched) { renderNbList(); setNbTitle(); S.thumbVer = Date.now(); if (!$('#drawer').hidden) renderThumbs(); }
    S.remapped = (S.remapped || 0) + 1;
    // 库里：留在平板上的字（这次打开载入过的、没载入过的都在这里）换成真的本子 id 和键
    await unsavedTransaction('readwrite', async (pages) => {
      const [slots, rows] = await Promise.all([unsavedRequest(pages.getAllKeys()), unsavedRequest(pages.getAll())]);
      for (let n = 0; n < rows.length; n++) {
        const row = rows[n];
        if (!row || row.dataId !== offData() || (!nbMap[row.nb] && !keyMap[row.key])) continue;
        await unsavedRequest(pages.delete(slots[n]));
        await unsavedRequest(pages.put(Object.assign({}, row, { nb: nbOf(row.nb), key: keyOf(row.key) }), jobKey(nbOf(row.nb), keyOf(row.key), row.i, row.gen)));
      }
    });
    // 镜像里临时的那几份删掉（连着时后台重取真的）
    if (carryOn()) {
      await offTx('page', 'readwrite', async (o) => {
        const ks = await unsavedRequest(o.page.getAllKeys(offRange()));
        for (const k of ks) { const parts = k.split('\n'); if (isTempKey(parts[2]) || isTempNb(parts[1])) await unsavedRequest(o.page.delete(k)); }
      }).catch(() => {});
      for (const id of new Set(Object.values(nbMap))) carryLater(id, 'open');
    }
    return touched;
  }

  // ---- 离线打开：开过「出门也能用」、带着本子、连不上电脑时，不等电脑，用平板上的那份打开
  function canBootOffline() {
    const c = store.get('offCfg', null);
    return Boolean(TOKEN && c && c.dataId && carryOn() && store.get('offDb', false));
  }

  async function bootOffline() {
    const c = store.get('offCfg', null);
    S.cfg = { pdf: Boolean(c.pdf), dataId: c.dataId, away: awayCfg(), shell: c.shell };
    await carryLoadHave();
    if (!CARRY.have.size) { S.cfg = null; return false; } // 一本也没带着：照旧在等电脑
    S.offBoot = true;
    S.online = false;
    S.bootWait = false;
    booted();
    $('#actUpload').hidden = !S.cfg.pdf;
    await restoreUnsaved(); // 没补存的字载进存盘队列（这时连不上，先不补存）
    await loadNotebooks().catch(() => { S.nbList = []; });
    const pos = store.get('pos', { nb: 'scratch', i: 0 });
    const first = CARRY.have.has('scratch') ? 'scratch' : (S.nbList || []).map((n) => n.id).find((id) => CARRY.have.has(id)) || [...CARRY.have][0];
    const start = CARRY.have.has(pos.nb) ? pos : { nb: first, i: 0 };
    await openNotebook(start.nb, start.i);
    updateStatus();
    refreshSendQ(); // 排着交给 AI 的（阶段 3）
    eventsLoop();
    setInterval(() => { if (S.saveTryAt) updateStatus(); }, 3000);
    return true;
  }

  // 断了又连上（eventsLoop 里）：核对是同一份数据，重放离线时排下的、换键、补存，侧边栏和页序换成电脑上的，镜像接着更新。
  // 从平板上那份打开的（离线打开），init 里没走完的这时补上
  async function carryBack() {
    if (S.rejoining) return;
    S.rejoining = true;
    try {
      let cfg;
      try { cfg = await (await api('/api/config')).json(); } catch (e) { return; }
      if (S.cfg.dataId && cfg.dataId !== S.cfg.dataId) { // 换了一份数据：留着的字留着（另一份的不补存），重新打开
        queueSave();
        keepPending();
        location.reload();
        return;
      }
      S.cfg.pdf = cfg.pdf;
      $('#actUpload').hidden = !S.cfg.pdf;
      if (S.offBoot) { S.offBoot = false; saveOffCfg(cfg); }
      await replayOps();
      await flushSave();
      await loadNotebooks().catch(() => {});
      await carrySyncCurrent(); // 页序、本子信息换成电脑上的
      if (carryOn()) for (const id of carryWanted()) carryLater(id, 'light');
    } finally {
      S.rejoining = false;
    }
    sendQueued(); // 离线时点了「AI」排着的（阶段 3）：重放、补存都办完了，按顺序交出去
  }

  function saveOffCfg(cfg) {
    if (!carryOn() || !cfg || !cfg.dataId) return;
    store.set('offCfg', { pdf: Boolean(cfg.pdf), dataId: cfg.dataId, shell: cfg.shell || '' });
  }

  // 退路（clearOffline 调）：镜像整个清掉；离线操作队列里重放完的删掉，没重放的留着（那是用户新建的页）
  async function clearCarry() {
    CARRY.have.clear();
    CARRY.queue.clear();
    CARRY.short.clear();
    if (!store.get('offDb', false) || !window.indexedDB) return;
    try {
      const left = await offTx([...OFF_MIRROR, 'ops'], 'readwrite', async (o) => {
        for (const n of OFF_MIRROR) await unsavedRequest(o[n].clear());
        const ops = await unsavedRequest(o.ops.getAll());
        for (const op of ops) if (op.done) await unsavedRequest(o.ops.delete(op.seq));
        return ops.filter((op) => !op.done).length;
      });
      if (!left) {
        const db = await offDb();
        db.close();
        offDbP = null;
        await new Promise((resolve) => { const r = indexedDB.deleteDatabase(OFF_DB); r.onsuccess = r.onerror = r.onblocked = resolve; });
        store.set('offDb', false);
        store.set('offOps', false);
      }
    } catch (e) { /* 存储用不了：本来也没有 */ }
  }

  // 主屏幕打开时请浏览器别清这台平板上的存储（结果记在 localStorage 的 offPersist，iPad 上给不给看 WebKit 的规矩）
  function askPersist() {
    const standalone = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
    if (!standalone || !carryOn() || !navigator.storage || !navigator.storage.persist || store.get('offPersist', null)) return;
    navigator.storage.persist().then((ok) => store.set('offPersist', { ok, at: Date.now() }), () => {});
  }

  async function init() {
    applyIcons(document);
    initLongPress();
    bindUI();
    document.body.classList.toggle('collapsed', S.collapsed);
    resize();
    fitCheckWidth(); // 「AI」按钮按最长的那几个字定宽：要在摆右下角那一条之前
    updateSize(); // 「AI」旁边的回答长短开关：写上这台设备记着的那一档，钮按最长的档名定宽（2026-11-17）
    fitSizeWidth();
    watchBarFit(); // 顶栏挤不下时那个开关收成小格子
    restoreRounds(); // 刷新前交的、还没走完的那一轮
    placeTools(); // 右下角那一条这时才显示出来：摆回拖到过的位置
    try { await document.fonts.load(`${NOTE_FS}px Xiaolai`); } catch (e) { /* 用系统字体 */ }
    if (!TOKEN && !CODE) { showLocked(); return; }
    // 开着「出门也能用」（上次记下了 away）：先挑一个通的地址——页面地址连不上、出门地址通，就走出门地址
    // 两个都不通：先说「连不上电脑」（下面接着等）
    if (awayOrigins() && !(await reroute())) { S.bootWait = true; updateStatus(); booted(); }
    if (!TOKEN) {
      try {
        const ua = navigator.userAgent, pad = /iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
        const name = (pad ? 'iPad' : /iPhone/.test(ua) ? 'iPhone' : /Android/.test(ua) ? 'Android' : '电脑浏览器')
          + (navigator.standalone || matchMedia('(display-mode: standalone)').matches ? '（主屏幕）' : '');
        const d = await (await api('/api/pair', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })).json();
        TOKEN = d.token;
        store.set('device', TOKEN);
        store.set('k', ''); // 访问码不留在平板上：断开这台设备后，它就进不来了
        CODE = '';
      } catch (e) {
        if (e.message !== '访问码不对') toast('无法连接电脑：' + e.message, 8000);
        return;
      }
    }
    for (;;) {
      try {
        S.cfg = await (await api('/api/config', awayCfg() ? { timeout: PROBE_MS } : undefined)).json();
        break;
      } catch (e) {
        if (e.message === '访问码不对') return;
        // 开过「出门也能用」的（上次记下了 away）连不上电脑时不就此停下：顶上说「连不上电脑」，隔几秒再试，连上了接着打开
        // （这时页面多半是从离线副本打开的；离线时打开带着走的本子是阶段 2b 的事）。没开过的和以前一样
        if (!(awayCfg() && e instanceof TypeError)) { toast('无法连接电脑：' + e.message, 8000); return; }
        // 带着本子（阶段 2b）：不等电脑，用平板上的那份打开；连上了由 eventsLoop 接上（carryBack）
        if (canBootOffline() && await bootOffline()) return;
        if (!S.bootWait) { S.bootWait = true; updateStatus(); booted(); }
        await new Promise((r) => setTimeout(r, 3000));
      }
    }
    if (S.bootWait) { S.bootWait = false; updateStatus(); }
    if (await syncShell(true) === 'reload') return;
    saveOffCfg(S.cfg); // 带着走（阶段 2b）：离线打开时要用的数据编号这些（只在离线副本开着时记）
    if (carryOn()) await carryLoadHave();
    // 脚本都跑起来了、和电脑说上了话：算走完启动（离线副本那一版起得来）。不等载本子、载底图：出门时网慢，那一步可能要好几秒，
    // 不能因此把好好的一版当成起不来
    booted();
    $('#actUpload').hidden = !S.cfg.pdf;
    S.online = true;
    await restoreUnsaved();
    if (store.get('offOps', false)) await replayOps(); // 上次离线时新建的页、本子还没建到电脑上：先建、换键、补存（阶段 2b）
    await refreshSessions();
    const pos = store.get('pos', { nb: 'scratch', i: 0 });
    const list = await loadNotebooks(pos.nb);
    const start = list.some((n) => n.id === pos.nb) ? pos : { nb: 'scratch', i: 0 };
    await openNotebook(start.nb, start.i);
    eventsLoop();
    if (store.get('offOps', false)) refreshSendQ().then(() => sendQueued()); // 上次离线时点了「AI」排着的（阶段 3）
    setInterval(() => { if (S.saveTryAt) updateStatus(); }, 3000); // 有字一直没存上时，过几秒把提示亮出来（见 troubleText）
    loadCards();
    loadOffers(false); // 以前就有、还没处理的新文件：只进抽屉那一组、☰ 上带小圆点，不在屏幕上方出那一条
    if (!store.get('guideSeen', false)) openGuide(); // 这台设备上第一次打开：新手引导
    else showAwayTips();
    askPersist();
    carryLater(null); // 不再带着的删掉
  }

  // 方便自动化测试
  window.__ink = { wrapText, S, check, send, sendAll, computeGroups, openPage, openNotebook, replay, processPending, loadCards, tapAiItem, inkStrokes, flowStrip, toggleFlow, setVerdict, undo, renderAI,
    openCard, closeCard, neighborOnScreen, loadNotebooks, cardItem, isDot, noteTextBox, roomObstacles, writeOnZones,
    ago, whenText, startText, formatBytes, toast, readLabels, setReads, openGuide, closeGuide, loadOffers, showStraight, isOpen, openBox, openRowBoxes,
    apiBase: () => API_BASE, figImage, carryOn, CARRY, replayOps, addPageAfter, sendQueued, SENDQ, syncOrder };

  // 走完启动（或在等电脑），告诉离线副本这一版起得来（index.html 开头那段）；启动当中抛了错，告诉它起不来
  function booted() { if (window.__inkBooted) window.__inkBooted(); }
  init().then(booted, (e) => { if (window.__inkBootFailed) window.__inkBootFailed(); throw e; });
})();
