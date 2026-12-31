// 跑 tests/browser 下所有浏览器测试，几个同时跑；每个的输出存到 <临时目录>/logs/<名字>.log。
// 用法：node tests/run_browser.mjs <临时目录> [--only 名字里的词] [--files a.mjs,b.mjs] [--jobs N] [--timeout 秒]
//   --only 词         只跑文件名里带这个词的
//   --files a,b       只跑这几个（写全文件名，逗号隔开）；列了却没有的，报错、以 2 退出
//   --jobs N          同时跑几个；也可以用环境变量 INK_BROWSER_JOBS（两个都给时听参数的）；
//                     都没给时按电脑的逻辑核数定：min(6, max(1, floor(核数 / 3)))
//   --timeout 秒      每个测试最多跑多久，缺省 300 秒；超时的连同它起的服务、浏览器一起停掉，记成没过
//   --dir 文件夹      从哪个文件夹取测试脚本，缺省 tests/browser（只给 tests/test_run_browser.py 用）
// 整台电脑上同时在跑的浏览器测试共用一份名额（做法和 tests/slots.py 一样，这里是 browser 池）：每个测试拿到一个名额才起，
// 跑完放回；真正同时跑几个是 --jobs 和池子里还空着的名额里小的那个，拿不到就隔一会儿再试、一直等（超时从拿到名额开始算）。
//   名额池在系统临时目录下 inkthink-test-slots/browser；环境变量 INK_TEST_SLOTS_DIR 给了时在 <那里>/browser（给测试用）；
//   池子多大：环境变量 INK_TEST_SLOTS，没给时 min(6, max(1, floor(核数 / 3)))；同时跑的几份要设成一样（见 tests/slots.py）。
// 一个临时目录一次只给一次跑用：开始时在里面建锁文件 run_browser.lock（写着进程号），跑完删掉；
// 锁还在、写锁的进程也还在时，另一次跑以 2 退出（写锁的进程已经不在了的旧锁，直接接管）。
// 一个测试算过：以 0 退出、打出了结果、结果里 fail 是空的（只看退出码不够）；结果里带 skipped 的也算过，那一行写「跳过：原因」，
// 汇总行前另打一行「其中 N 个跳过」。有任何一个没过，退出码是 1。标着「已知不过」的项单独列出来，不算失败。
import { spawn, execFileSync } from 'node:child_process';
import { readdirSync, writeFileSync, readFileSync, mkdirSync, existsSync, rmSync, unlinkSync, openSync, writeSync, closeSync,
  renameSync, linkSync, statSync } from 'node:fs';
import { availableParallelism, cpus, tmpdir } from 'node:os';
import { randomBytes } from 'node:crypto';
import { join, dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const APP = join(dirname(fileURLToPath(import.meta.url)), '..');
const USAGE = '用法：node tests/run_browser.mjs <临时目录> [--only 名字里的词] [--files a.mjs,b.mjs] [--jobs N] [--timeout 秒]';
const die = (msg) => { console.error(msg); console.error(USAGE); process.exit(2); };

const opt = {}, pos = [], argv = process.argv.slice(2);
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  if (['--only', '--files', '--jobs', '--timeout', '--dir'].includes(a)) {
    if (i + 1 >= argv.length) die(`${a} 后面要跟一个值`);
    opt[a.slice(2)] = argv[++i];
  } else if (a.startsWith('--')) die(`不认识的参数：${a}`);
  else pos.push(a);
}
const SP = pos[0];
if (!SP) die('要给一个临时目录');
const posNum = (v, what, int) => {
  const n = Number(v);
  if (!(n > 0) || (int && !Number.isInteger(n))) die(`${what}要是正${int ? '整' : ''}数，给的是：${v}`);
  return n;
};
const cores = typeof availableParallelism === 'function' ? availableParallelism() : cpus().length;
const JOBS = opt.jobs !== undefined ? posNum(opt.jobs, '--jobs ', true)
  : process.env.INK_BROWSER_JOBS ? posNum(process.env.INK_BROWSER_JOBS, '环境变量 INK_BROWSER_JOBS ', true)
    : Math.min(6, Math.max(1, Math.floor(cores / 3)));
const TIMEOUT = opt.timeout !== undefined ? posNum(opt.timeout, '--timeout ', false) : 300;
const SLOTS = process.env.INK_TEST_SLOTS && process.env.INK_TEST_SLOTS.trim()
  ? posNum(process.env.INK_TEST_SLOTS.trim(), '环境变量 INK_TEST_SLOTS ', true) : Math.min(6, Math.max(1, Math.floor(cores / 3)));
const SLOT_DIR = join(process.env.INK_TEST_SLOTS_DIR && process.env.INK_TEST_SLOTS_DIR.trim()
  ? resolve(process.env.INK_TEST_SLOTS_DIR.trim()) : join(tmpdir(), 'inkthink-test-slots'), 'browser');
const DIR = opt.dir ? resolve(opt.dir) : join(APP, 'tests', 'browser');

const only = opt.only || '';
let files = readdirSync(DIR).filter((f) => f.endsWith('.mjs') && (!only || f.includes(only))).sort();
if (opt.files !== undefined) {
  const want = opt.files.split(',').map((s) => s.trim()).filter(Boolean);
  const all = readdirSync(DIR), missing = want.filter((f) => !all.includes(f) || !f.endsWith('.mjs'));
  if (!want.length) die('--files 后面要写测试的文件名，逗号隔开');
  if (missing.length) die(`没有这几个测试：${missing.join('、')}（在 ${DIR} 里找的）`);
  files = files.filter((f) => want.includes(f));
}

// 锁：一个临时目录一次只给一次跑用（几次跑共用一个目录时，末尾扫浏览器配置目录会删到别人还在用的，日志也会互相盖掉）
mkdirSync(SP, { recursive: true });
const LOCK = join(SP, 'run_browser.lock');
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } };
for (let k = 0; ; k++) {
  try { writeFileSync(LOCK, String(process.pid), { flag: 'wx' }); break; } catch (e) { if (e.code !== 'EEXIST') throw e; }
  let pid = 0;
  try { pid = Number(readFileSync(LOCK, 'utf8').trim()); } catch (e) { /* 正好被删了：再试 */ }
  if (Number.isInteger(pid) && pid > 0 && pid !== process.pid && alive(pid)) {
    console.error(`这个临时目录正由另一次浏览器测试用着（进程 ${pid}），换一个空文件夹：${SP}`);
    process.exit(2);
  }
  if (k >= 5) die(`建不了锁文件：${LOCK}`);
  try { unlinkSync(LOCK); } catch (e) { /* 别人先接管了 */ } // 旧锁：写它的进程已经不在了
}
process.on('exit', () => { try { if (readFileSync(LOCK, 'utf8').trim() === String(process.pid)) unlinkSync(LOCK); } catch (e) { /* 已经没了 */ } });

// 整台电脑共用的名额（和 tests/slots.py 一样的做法）：slot-0、slot-1……独占新建，里面一行 JSON（进程号、什么时候拿的、每项超时、随机记号）；
// 用完只删内容是自己的那个。号里的进程不在了、或比「它写的超时 + 120 秒」还旧的，当没人用、可以拿走（先改名到只有自己知道的名字，
// 确认还是刚才看到的那份才删）；读出来不是 JSON 的（刚建还没写进去）10 秒以内当有人用。
// 等名额时放一个 wait-<进程号>（每次重试刷新）；有别人在等时，手里已经有一份（池子大小 ÷ 在用和在等的进程数，向上取整）的不再拿
const mySlots = new Map(); // 路径 → 写进去的内容
const slotPath = (k) => join(SLOT_DIR, `slot-${k}`);
const waitPath = join(SLOT_DIR, `wait-${process.pid}`);
const readText = (p) => { try { return readFileSync(p, 'utf8'); } catch (e) { return null; } };
const ageOf = (p) => { try { return Date.now() / 1000 - statSync(p).mtimeMs / 1000; } catch (e) { return 0; } };
const holderOf = (text) => {
  try {
    const d = JSON.parse(text);
    if (d && Number.isInteger(d.pid) && d.pid > 0 && typeof d.at === 'number') return d;
  } catch (e) { /* 不是 JSON */ }
  return null;
};
const staleSlot = (p, text) => {
  const d = holderOf(text);
  if (!d) return ageOf(p) > 10;
  const limit = typeof d.timeout === 'number' ? d.timeout : TIMEOUT;
  return !alive(d.pid) || Date.now() / 1000 - d.at > limit + 120;
};
const createSlot = (p) => {
  const text = JSON.stringify({ pid: process.pid, at: Date.now() / 1000, timeout: TIMEOUT, token: randomBytes(8).toString('hex') }) + '\n';
  let fd;
  try { fd = openSync(p, 'wx'); } catch (e) { return false; }
  try { writeSync(fd, text); } finally { closeSync(fd); }
  mySlots.set(p, text);
  return true;
};
const clearSlot = (p, text) => {
  const aside = `${p}.${process.pid}.${randomBytes(4).toString('hex')}.old`;
  try { renameSync(p, aside); } catch (e) { return false; }
  if (readText(aside) === text) { try { unlinkSync(aside); } catch (e) { /* */ } return true; }
  try { linkSync(aside, p); } catch (e) { /* 那里又有了：它的主人用完时认得出不是自己的 */ } // 拿到的是别人刚建的：放回去
  try { unlinkSync(aside); } catch (e) { /* */ }
  return false;
};
const otherWaiters = () => {
  const found = new Set();
  let names = [];
  try { names = readdirSync(SLOT_DIR); } catch (e) { return found; }
  for (const n of names) {
    const m = /^wait-(\d+)$/.exec(n);
    if (!m) continue;
    const pid = Number(m[1]);
    if (pid !== process.pid && ageOf(join(SLOT_DIR, n)) <= 5 && alive(pid)) found.add(pid);
  }
  return found;
};
let fullByOthers = false;
const tryAcquire = () => {
  mkdirSync(SLOT_DIR, { recursive: true });
  const free = [], stale = [], others = new Set();
  for (let k = 0; k < SLOTS; k++) {
    const p = slotPath(k), text = readText(p);
    if (text === null) free.push(p);
    else if (mySlots.has(p)) continue;
    else if (staleSlot(p, text)) stale.push([p, text]);
    else { const d = holderOf(text); if (d && d.pid !== process.pid) others.add(d.pid); }
  }
  const waiters = otherWaiters();
  fullByOthers = !free.length && !stale.length && others.size > 0;
  if (waiters.size) { // 有别人在等：手里已经够一份的，不再拿
    const share = Math.ceil(SLOTS / (1 + new Set([...others, ...waiters]).size));
    if (mySlots.size >= share) return null;
  }
  for (const p of free) if (createSlot(p)) return p;
  for (const [p, text] of stale) if (clearSlot(p, text) && createSlot(p)) return p;
  return null;
};
const releaseSlot = (p) => {
  const text = mySlots.get(p);
  mySlots.delete(p);
  if (text !== undefined && readText(p) === text) { try { unlinkSync(p); } catch (e) { /* */ } } // 只删内容是自己的那个
};
let waitingWorkers = 0, waitStamp = 0, noted = 0;
const setWaiting = (on) => {
  if (on) {
    if (Date.now() - waitStamp < 1000) return; // 一秒最多刷新一次
    try { mkdirSync(SLOT_DIR, { recursive: true }); writeFileSync(waitPath, JSON.stringify({ pid: process.pid, at: Date.now() / 1000 }) + '\n'); } catch (e) { /* */ }
    waitStamp = Date.now();
  } else if (waitStamp) {
    waitStamp = 0;
    try { unlinkSync(waitPath); } catch (e) { /* */ }
  }
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function acquire() {
  let p = tryAcquire();
  if (p) return p;
  waitingWorkers++;
  try {
    for (;;) {
      setWaiting(true);
      if (fullByOthers && (!noted || Date.now() - noted >= 60000)) { // 一分钟最多打一次
        console.log(`电脑上别的测试占着名额（${SLOTS} 个都在用），等一会儿`);
        noted = Date.now();
      }
      await sleep(500 + Math.random() * 500); // 隔 0.5–1 秒再试
      p = tryAcquire();
      if (p) return p;
    }
  } finally {
    if (--waitingWorkers === 0) setWaiting(false);
  }
}
// 退出时（跑完、出错、Ctrl+C）拿着的名额、等名额的记号都删掉
process.on('exit', () => {
  for (const p of [...mySlots.keys()]) releaseSlot(p);
  try { unlinkSync(waitPath); } catch (e) { /* 没在等 */ }
});
for (const [sig, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]]) process.on(sig, () => process.exit(code));

const OUT = join(SP, 'logs');
mkdirSync(OUT, { recursive: true });
// 这一次跑的记号：browser_lib.mjs 把它写进每个测试自己的目录（.run），末尾只扫这一次的浏览器配置目录
const RUN = `${process.pid}-${Date.now()}`;
const WIN = process.platform === 'win32';
// 停掉一个测试和它起的全部进程（服务、浏览器）：只停 node 的话，它的退出处理来不及跑，服务和浏览器会留着。
// Windows 上要趁 node 还在的时候按进程树停（node 没了，taskkill /T 就找不到它的子进程了；它的进程号也可能已给了别的程序，不能再停）；
// 别的系统上测试起在自己的进程组里，整组停
const killTree = (p) => {
  if (WIN) { if (p.exitCode === null && p.signalCode === null) try { execFileSync('taskkill', ['/PID', String(p.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (e) { /* 已经没了 */ } }
  else { try { process.kill(-p.pid, 'SIGKILL'); } catch (e) { /* 已经没了 */ } }
  try { p.kill('SIGKILL'); } catch (e) { /* */ }
};

const runOne = (f) => new Promise((res) => {
  const t0 = Date.now();
  const p = spawn(process.execPath, [join(DIR, f), SP], { cwd: APP, env: Object.assign({}, process.env, { INK_BROWSER_RUN: RUN }), detached: !WIN });
  let out = '', err = '', timedOut = false, stuck = null;
  p.stdout.on('data', (d) => { out += d; });
  p.stderr.on('data', (d) => { err += d; });
  const timer = setTimeout(() => {
    timedOut = true;
    killTree(p);
    // 停掉了却迟迟收不到结束（还有进程拿着它的输出管道）：10 秒后不等了
    stuck = setTimeout(() => { p.stdout.destroy(); p.stderr.destroy(); }, 10000);
  }, TIMEOUT * 1000);
  p.on('close', (code) => {
    clearTimeout(timer);
    clearTimeout(stuck);
    writeFileSync(join(OUT, f.replace('.mjs', '.log')), err + '\n' + out + (timedOut ? `\n（超过 ${TIMEOUT} 秒没跑完，已停掉）\n` : ''));
    let r = null;
    try { r = JSON.parse(out.slice(out.indexOf('{'))); } catch (e) { /* 没打出结果：脚本中途死了 */ }
    if (!r || typeof r !== 'object' || !Array.isArray(r.fail)) r = null; // 打出来的不是结果的样子：当没打出结果
    else if (!Array.isArray(r.known)) r.known = [];
    const ok = !timedOut && code === 0 && r !== null && r.fail.length === 0; // 只看退出码不够：以 0 退出却没打出结果、或结果里有不对的，都不算过
    res({ f, code: timedOut ? null : code, s: Math.round((Date.now() - t0) / 1000), r, timedOut, ok });
  });
});

console.log(`同时跑 ${JOBS} 个（一共 ${files.length} 个测试，每个最多 ${TIMEOUT} 秒；整台电脑共用的名额池在 ${SLOT_DIR}，共 ${SLOTS} 个）`);
const queue = files.slice(), results = [];
async function worker() {
  for (let f; (f = queue.shift());) {
    const slot = await acquire();
    try { results.push(await runOne(f)); } finally { releaseSlot(slot); }
  }
}
await Promise.all(Array.from({ length: Math.max(1, Math.min(JOBS, files.length)) }, worker));
results.sort((a, b) => a.f.localeCompare(b.f));
let checks = 0, skipped = 0;
for (const x of results) {
  const n = x.r ? Number(x.r.passed) || 0 : 0, bad = x.r ? x.r.fail.length : '?', known = x.r ? x.r.known.filter((k) => !k.passedNow).length : 0;
  checks += n;
  // 结果里带 skipped（browser_lib.mjs 没装 cryptography 时）：算过，这一行写明跳过和原因
  const skip = x.ok && x.r.skipped ? `；跳过：${x.r.skipped}` : '';
  if (skip) skipped++;
  console.log(`${x.ok ? 'ok  ' : 'FAIL'} ${x.f}（${x.s} 秒；对 ${n} 项，不对 ${bad} 项${known ? `，已知不过 ${known} 项` : ''}${skip}）`);
  if (x.timedOut) console.log(`       超过 ${TIMEOUT} 秒没跑完，已停掉（连同它起的服务和浏览器）`);
  else if (x.code !== 0) console.log(`       进程退出码 ${x.code}`);
  if (x.r) for (const f of x.r.fail) console.log(`       不对：${f.name}`);
  if (x.r) for (const e of x.r.errors || []) console.log(`       页面报错：${String(e).split('\n')[0]}`);
  if (x.r) for (const k of x.r.known) console.log(`       ${k.passedNow ? '原标已知不过，现在过了' : '已知不过'}：${k.name}${k.passedNow ? '' : ' —— ' + k.why}`);
  if (!x.r && !x.timedOut) console.log('       没有打出结果，看日志');
}
const bad = results.filter((x) => !x.ok).length;
// 浏览器的一次性配置目录：每个测试退出时自己删（见 browser_lib.mjs）；超时被停掉的来不及删，这里再扫一遍，还剩的说出来。
// 只扫这一次跑的那些测试的目录（目录里的 .run 是这一次的记号）
const left = [];
for (const d of readdirSync(SP, { withFileTypes: true })) {
  if (!d.isDirectory()) continue;
  let mine = false;
  try { mine = readFileSync(join(SP, d.name, '.run'), 'utf8') === RUN; } catch (e) { /* 不是这一次的 */ }
  const prof = join(SP, d.name, 'browser');
  if (!mine || !existsSync(prof)) continue;
  try { rmSync(prof, { recursive: true, force: true, maxRetries: 10, retryDelay: 150 }); } catch (e) { /* 还被占着 */ }
  if (existsSync(prof)) left.push(prof);
}
for (const p of left) console.log(`       浏览器配置目录没删掉（浏览器可能还开着），请手动删：${p}`);
if (skipped) console.log(`其中 ${skipped} 个跳过`);
console.log(`${results.length - bad}/${results.length} 个测试通过，共检查 ${checks} 项；日志在 ${OUT}`);
process.exit(bad ? 1 : 0);
