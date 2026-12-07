import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import room from '../static/label_room.js';

const cases = JSON.parse(readFileSync(new URL('./fixtures/label_room.json', import.meta.url)));
for (const c of cases) assert.deepEqual(room.layout(c.groups,c.strokes,c.blue,c.crop),c.expected,c.name);
if (process.argv.includes('--bench')) {
  const args = JSON.parse(readFileSync(0,'utf8')), times = [];
  let placed;
  for (let i=0; i<5; i++) {
    const start = performance.now();
    placed = room.layout(...args);
    times.push(performance.now()-start);
  }
  console.log(JSON.stringify({placed, ms:times.sort((a,b)=>a-b)[2]}));
} else {
  console.log(cases.length + ' shared label fixtures passed');
}
