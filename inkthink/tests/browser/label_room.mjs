import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {boot} from '../browser_lib.mjs';

const T = await boot({name:'label_room', pages:2});
if (await T.evalJS('window.__ink.S.flow')) await T.evalJS('window.__ink.toggleFlow()');

// 白纸上看不出白底。本测试只给合成截图的纸染色，并保留画编号前的纸和真笔迹作像素基准。
await T.evalJS(`(() => {
  const fill = CanvasRenderingContext2D.prototype.fillRect;
  CanvasRenderingContext2D.prototype.fillRect = function(x,y,w,h) {
    const paper = !this.canvas.isConnected && w >= 200 && h >= 100 && this.fillStyle === '#ffffff';
    if (!paper) return fill.call(this,x,y,w,h);
    this.save(); this.fillStyle = '#508660'; fill.call(this,x,y,w,h); this.restore();
    window.testPaper = this.canvas;
  };
  const layout = LabelRoom.layout;
  LabelRoom.layout = (...args) => {
    const [groups,,,crop] = args, placed = layout(...args), c = document.createElement('canvas');
    c.width = crop.w; c.height = crop.h;
    const ctx = c.getContext('2d');
    ctx.drawImage(window.testPaper,0,0);
    ctx.strokeStyle='#c8c8c8'; ctx.lineWidth=1; ctx.lineCap='round';
    for (const {line} of placed) if (line) {
      ctx.beginPath(); ctx.moveTo(line[0],line[1]); ctx.lineTo(line[2],line[3]); ctx.stroke();
    }
    ctx.font='600 13px -apple-system, "PingFang SC", sans-serif';
    ctx.lineJoin='round'; ctx.lineWidth=2; ctx.strokeStyle='#fff'; ctx.fillStyle='#8a8a8a';
    for (const {id,box:[l,t,r]} of placed) {
      ctx.strokeText(id,l+2,t+12,r-l-2); ctx.fillText(id,l+2,t+12,r-l-2);
    }
    window.labelReference = { jpeg:c.toDataURL('image/jpeg',.92), placed, groups };
    return placed;
  };
})()`);

// 交替换笔，紧挨着的各笔也各自成组。末端再写一笔固定截图的比例。
async function writeAndSend(dense) {
  const n = dense ? 56 : 4;
  for (let i=0; i<n; i++) {
    const x = 180 + (i%(dense ? 8 : 2))*(dense ? 9 : 280);
    const y = 230 + Math.floor(i/(dense ? 8 : 2))*(dense ? 9 : 170);
    await T.tool(i%2 ? 'red' : 'pen');
    await T.pen([[x,y],[x+3,y+7],[x+6,y+2]],20);
  }
  await T.tool('pen');
  await T.pen([[765,730],[770,740]]);
  assert.ok(await T.saved());
  await T.tap('#check');
  const sub = await T.waitSub('S1',100);
  assert.ok(sub?.id);
  const meta = T.metaOf(sub), dir = join(T.DATA,'submissions',sub.id);
  const jpeg = 'data:image/jpeg;base64,' + readFileSync(join(dir,'crop.jpg')).toString('base64');
  const result = await T.evalJS(`(async () => {
    const ref = window.labelReference, crop = ${JSON.stringify(meta.crop)};
    async function decode(url) {
      const img=new Image(); img.src=url; await img.decode();
      const c=document.createElement('canvas'); c.width=img.width; c.height=img.height;
      const ctx=c.getContext('2d'); ctx.drawImage(img,0,0);
      return ctx.getImageData(0,0,c.width,c.height).data;
    }
    const actual=await decode(${JSON.stringify(jpeg)}), expected=await decode(ref.jpeg);
    let errors=0, probes=0;
    function sample(x,y) {
      x=Math.round(x); y=Math.round(y);
      if (x<0 || y<0 || x>=crop.w || y>=crop.h) return;
      const k=4*(y*crop.w+x);
      if ([0,1,2].some(i => Math.abs(actual[k+i]-expected[k+i])>18)) errors++;
      probes++;
    }
    for (const p of ref.placed) {
      const [l,t,r,b]=p.box;
      for (let y=t;y<=b;y++) for (let x=l;x<=r;x++) sample(x,y);
    }
    for (const g of ref.groups) {
      const x=(g.bbox[0]-crop.x0)*crop.scale, y=(g.bbox[1]-crop.y0)*crop.scale;
      for (const dx of [2,6,12,16]) for (const dy of [-12,-8,-3]) sample(x+dx,y+dy);
    }
    return {errors,probes,shown:ref.placed.map(p=>p.id)};
  })()`);
  assert.ok(result.probes > n*10);
  assert.equal(result.errors,0,'JPEG differs from the paper, ink and outlined glyphs');
  const ids = meta.groups.map(g=>g.id);
  assert.ok(ids.length>=n);
  const missing = ids.filter(id=>!result.shown.includes(id));
  assert.deepEqual(meta.label_missing,missing);
  const message = readFileSync(join(dir,'message.txt'),'utf8');
  if (dense) {
    assert.ok(missing.length>0 && result.shown.length>0);
    // 平板放不下号的组进对号条（2026-12-10 乙）：对号条里的、排不进的、窗口图上标上了的，合起来正好是平板没标上的组
    const win = meta.window || {}, winMissing = win.label_missing || [];
    const onWindow = (win.groups || []).filter(id=>!winMissing.includes(id));
    const stripped = (meta.label_strips || []).flatMap(s=>s.groups), overflow = meta.label_strip_overflow || [];
    assert.ok(stripped.length>0);
    assert.deepEqual([...stripped, ...overflow, ...missing.filter(id=>onWindow.includes(id))].sort(), [...missing].sort());
    // 只比 submissions\<交稿号>\<文件名> 这一截：服务把数据目录 resolve 成长路径，临时目录给的可能是带 ~1 的 8.3 短名
    for (const s of meta.label_strips) assert.ok(message.includes(join('submissions',sub.id,s.file)), s.file);
    // 「没标编号」里只剩不在对号条里的组（组号连着的写成 g3–g5；组多时中间省掉，那时不逐个查）
    const listed = message.split('\n').filter(l=>l.includes('没标编号的组')).join('\n');
    const rest = [...missing, ...winMissing].filter(id=>!stripped.includes(id));
    assert.equal(Boolean(listed), rest.length>0, listed);
    if (!listed.includes('……')) {
      const ids = new Set();
      for (const [, a, b] of listed.matchAll(/g(\d+)(?:–g(\d+))?/g)) for (let k=+a; k<=+(b||a); k++) ids.add('g'+k);
      assert.deepEqual(stripped.filter(id=>ids.has(id)),[]);
    }
  } else {
    assert.deepEqual(missing,[]);
    assert.ok(!message.includes('没标编号的组'));
    assert.ok(!meta.label_strips);
  }
  T.ok(dense ? 'Dense crop preserves ink and reports missing IDs' : 'Sparse crop labels every group',true);
}
await writeAndSend(true);
await T.openPage(1);
await writeAndSend(false);
await T.finish();
