// 用笔圈一组里的第一笔，核对两个按钮、实际发出的请求，以及假对话从队列里收到的内容。
import { boot } from '../browser_lib.mjs';

const T = await boot({ name: 'lasso-send', pages: 2, sessions: [{ sid: 'A', label: 'notes' }] });
const js = T.evalJS;
const buttons = "[document.querySelector('#check'), document.querySelector('#barCheck')]";
const labels = (label) => T.waitFor(`${buttons}.every(b => b.textContent === ${JSON.stringify(label)})`);
const width = (selector) => js(`document.querySelector('${selector}').getBoundingClientRect().width`);
const round = "window.__ink.S.rounds.get('scratch')";
const selected = '只发选中的';
const notice = '已把选中的发给「Claude notes」';

await T.pen(T.line(150, 200, 80), 100);
await T.pen(T.line(250, 200, 80));
await T.tool('red');
await T.pen(T.line(170, 460, 160));
T.ok('第一页两笔黑字和一笔红字已保存', await T.strokes() === 3 && await T.saved());
const ids = await js('window.__ink.S.page.strokes.map(s => s.id)');

async function circle() {
  await T.tool('lasso');
  // 从框外落笔，抬笔自动闭合。第二笔黑字从 x=250 起，在圈外但和第一笔同组。
  await T.pen([[130, 175], [240, 175], [240, 225], [130, 225], [130, 175]]);
  T.ok('套索只选中第一笔黑字', await js(`window.__ink.S.sel?.ids.join() === ${JSON.stringify(ids[0])}`));
}

async function cancel() {
  await T.pen([[350, 320]]);
  T.ok('点空白处后取消选中', await js('window.__ink.S.sel === null'));
}

async function compareWidth(selector) {
  T.ok('选中前两个按钮都写 AI', await labels('AI'));
  const before = await width(selector);
  await circle();
  T.ok('圈住后两个按钮都写「只发选中的」', await labels(selected));
  const after = await width(selector);
  T.ok(`${selector} 可见且换字前后等宽`, before > 0 && before === after, [before, after]);
  await cancel();
  T.ok('点空白处后两个按钮都回到 AI', await labels('AI'));
}

await compareWidth('#check');
await T.tap('#toolsBars');
await compareWidth('#barCheck');
await T.tap('#fsBtn');

// 只记录路径和请求体中要核对的字段，仍让页面向临时服务完成真实投递。
await js(`(() => {
  const original = window.fetch;
  window.lassoRequests = [];
  window.fetch = (url, opts) => {
    const path = new URL(url, location.href).pathname;
    if (['/api/new-pages', '/api/send', '/api/send-all'].includes(path)) {
      const { only, groups, sel, page } = JSON.parse(opts?.body || '{}');
      window.lassoRequests.push({ path, only, groups, sel, page });
    }
    return original(url, opts);
  };
})()`);

async function submit(only) {
  await js('window.lassoRequests.length = 0');
  const old = await js(`${round}?.id || ''`);
  await T.tap('#check', 50);
  const message = only ? notice : '已发给「Claude notes」';
  T.ok('屏幕提示' + message, await T.waitFor(`!document.querySelector('#toast').hidden &&
    document.querySelector('#toast').textContent.startsWith(${JSON.stringify(message)})`));
  T.ok('页面收到了这一笔的新编号', await T.waitFor(`${round}?.id && ${round}.id !== ${JSON.stringify(old)}`));
  const requests = await js('window.lassoRequests');
  const paths = requests.map(r => r.path);
  const expected = only ? ['/api/send'] : ['/api/new-pages', '/api/send'];
  T.ok('只走本次应走的接口', paths.join() === expected.join(), paths);
  const req = requests.find(r => r.path === '/api/send');
  T.ok('请求体里的圈选标记正确', req && (only ? req.only === true : !req.only), req?.only);
  if (only && req) {
    const groups = req.groups || [], chosen = groups.filter(g => g.inSel);
    T.ok('圈中一笔就交它所在的整组，圈外的红笔只作背景', req.page === 0 && groups.length === 2 &&
      chosen.length === 1 && chosen[0].ids.join() === ids.slice(0, 2).join() &&
      groups.some(g => !g.inSel && g.red && g.ids.includes(ids[2])), groups);
    T.ok('整页截图范围同时包含黑字和红字', groups.length === 2 && groups.every(({ bbox }) =>
      req.sel.x0 <= bbox[0] && req.sel.y0 <= bbox[1] && req.sel.x1 >= bbox[2] && req.sel.y1 >= bbox[3]));
  }
  const sub = await T.waitSub('A');
  T.ok('收件对话取到了页面刚交的单页', sub && sub.id === await js(`${round}.id`) &&
    T.metaOf(sub).page === 0 && T.metaOf(sub).kind !== 'scan');
  T.ok('交完选中消失，两个按钮恢复显示进度', await js('window.__ink.S.sel === null') && await labels('已发送'));
  return sub;
}

await circle();
const first = await submit(true);
await T.post('/bridge/progress', { sid: 'A', id: first.id, stage: 'reading' });
T.ok('上一轮在看，两个按钮都显示进度', await labels('Claude 在看'));
await circle();
T.ok('选中字样盖住进度，两个按钮仍是进行中的样子', await labels(selected) &&
  await js(`${buttons}.every(b => b.classList.contains('busy'))`));
await cancel();
T.ok('取消后回到上一轮的进度', await labels('Claude 在看'));
await submit(false);

await T.openPage(1);
await T.tool('pen');
await T.pen(T.line(150, 220, 130));
T.ok('第二页有一笔已保存的新字', await T.strokes() === 1 && await T.saved());
await T.openPage(0);
const newPages = () => T.apiJson('/api/new-pages?nb=scratch');
T.ok('圈选前服务确认第二页有新字', (await newPages()).pages.includes(1));
await circle();
await submit(true);
T.ok('圈选交完第二页仍有新字', (await newPages()).pages.includes(1));

await T.go('&lang=en');
await T.openPage(0);
await circle();
T.ok('英文界面的两个按钮都写 Send selected', await labels('Send selected'));
await T.finish();
