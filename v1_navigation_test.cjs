'use strict';
// 2026-12-04: server and local preview must apply the same approved source migrations.
// Exercise the actual v1 navigation helpers and click handler with isolated course/record fixtures.
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const source = readFileSync(join(__dirname, 'v1.js'), 'utf8');

// Historical fixtures exclude later reconfirmation policies, which have separate parity tests.
function historicalMovesBeforeDecember4(moves) {
  for (const move of Object.values(moves)) if (move[3]?.next)
    move[3].next = move[3].next.filter(next => !next[0].startsWith('kp-2026-12-04-drive-') &&
      !next[0].startsWith('kp-2026-12-08-common-machine-qr-') &&
      !next[0].startsWith('kp-2026-12-08-firstday-prep-') &&
      !next[0].startsWith('kp-2026-12-08-open-121-123-'));
  return moves;
}


test('preview common-source migrations preserve deleted evidence and reset only changed criteria', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const {all, changes} = JSON.parse(execFileSync('python3', ['-c',
    'import json,onboarding as o;print(json.dumps(dict(all=o.KP_MOVES,changes=o._COMMON_SOURCE_20261203_MOVES)))'],
    {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const ctx = vm.createContext({KP_MOVES: all});
  vm.runInContext(helper + ';globalThis.fit=fitMovedChecks;', ctx);
  for (const [id, [marker, n, order, policy]] of Object.entries(changes)) {
    for (const status of ['ready', 'practice', 'review', 'done']) {
      const record = {status, teacher: Array(n).fill(true), self: Array(n).fill(false),
        teacherBy: Array(n).fill('retired-checker'), teacherBranch: Array(n).fill('old-branch'),
        done: status === 'done' ? '2026-12-02' : null, completedBy: 'retired-checker', completedBranch: 'old-branch',
        checkBasis: 'trainer-2026-10-30', history: [{event: 'old-reconfirmation'}],
        kpMoves: [all[id], ...(all[id][3]?.next || [])].map(m => m[0]).filter(m => m !== marker)};
      const before = structuredClone(record), room = {records: {[id]: record}};
      assert.equal(ctx.fit(room), true);
      assert.deepEqual(Array.from(record.teacher), order.map(i => i === null ? false : before.teacher[i]));
      assert.deepEqual(Array.from(record.teacherBy), order.map(i => i === null ? null : before.teacherBy[i]));
      assert.deepEqual(JSON.parse(JSON.stringify(record.history.at(-1).sourceSnapshot)), policy.previousSources);
      assert.equal(record.history.at(-1).done, before.done);
      assert.equal(record.history.at(-1).completedBy, 'retired-checker');
      assert.equal(record.status, policy.preserveCompletion || !['done', 'review'].includes(status) ? status : 'practice');
      const once = JSON.stringify(room); assert.equal(ctx.fit(room), false); assert.equal(JSON.stringify(room), once);
    }
  }
});

test('preview Marine material reconfirmation keeps historical completion and clears only changed criteria', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const {all,changes}=JSON.parse(execFileSync('python3',['-c','import json,onboarding as o;print(json.dumps(dict(all=o.KP_MOVES,changes=o._MARINE_MATERIALS_20261203_MOVES)))'],{cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:all});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  for(const [id,[marker,n,order]] of Object.entries(changes)){
    const prior=[all[id],...(all[id][3]?.next||[])].map(m=>m[0]).filter(m=>m!==marker);
    const r={status:'done',teacher:Array(n).fill(true),self:Array(n).fill(false),teacherBy:Array(n).fill('former-checker'),teacherAt:Array(n).fill('2026-12-01'),teacherBranch:Array(n).fill('marine'),
      done:'2026-12-01',completedBy:'former-checker',completedBranch:'marine',checkBasis:'trainer-2026-10-30',kpMoves:prior,history:[{event:'old-reconfirmation'}]};
    const room={records:{[id]:r}},before=structuredClone(r);ctx.fit(room);
    assert.deepEqual(Array.from(r.teacher),Array(order.length).fill(false));assert.equal(r.status,'practice');
    const archive=r.history.at(-1);assert.equal(archive.done,before.done);assert.deepEqual(Array.from(archive.teacherBy),before.teacherBy);
    assert.equal(archive.completedBy,before.completedBy);assert.equal(r.history[0].event,'old-reconfirmation');
    const once=JSON.stringify(room);assert.equal(ctx.fit(room),false);assert.equal(JSON.stringify(room),once);
  }
});

test('preview timing splits inherit each original check and its evidence without changing completion', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const {all, timing} = JSON.parse(execFileSync('python3', ['-c',
    'import json,onboarding as o;print(json.dumps(dict(all=o.KP_MOVES,timing=o._SHIFT_TIMING_20261203_MOVES)))'],
    {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const ctx = vm.createContext({KP_MOVES: all});
  vm.runInContext(helper + ';globalThis.fit=fitMovedChecks;', ctx);
  const arrays = ['self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen', 'teacherBranch'];
  for (const [id, [marker, n, order, policy]] of Object.entries(timing)) {
    const earlier = [all[id], ...(all[id][3]?.next || [])].map(m => m[0]).filter(m => m !== marker);
    for (const status of ['ready', 'practice', 'review', 'done']) for (const pattern of ['none', 'some', 'all']) {
      const record = {status, teacher: Array.from({length: n}, (_, i) => pattern === 'all' || (pattern === 'some' && i % 2 === 0)),
        self: Array(n).fill(false), checkBasis: 'trainer-2026-10-30', kpMoves: earlier,
        done: status === 'done' ? '2026-12-01' : null, request: status === 'review' ? '2026-12-01' : null,
        completedBy: 'retired-checker', completedBranch: 'marine', memo: 'keep', history: [{event: 'old-reconfirmation'}]};
      for (const key of arrays.slice(2)) record[key] = Array.from({length: n}, (_, i) => `${key}-${i}`);
      const before = structuredClone(record), room = {records: {[id]: record}};
      assert.equal(ctx.fit(room), true);
      for (const key of arrays) assert.deepEqual(Array.from(record[key]), order.map(i => before[key][i]), `${id}/${status}/${pattern}/${key}`);
      for (const key of ['status', 'done', 'request', 'completedBy', 'completedBranch', 'memo']) assert.equal(record[key], before[key]);
      assert.equal(record.history.length, 2);
      assert.deepEqual(record.history[0], before.history[0]);
      const archive = record.history[1];
      assert.equal(archive.splitMigration, marker);
      assert.deepEqual(Array.from(archive.checkTexts), policy.previousChecks);
      for (const key of arrays) assert.deepEqual(Array.from(archive[key]), before[key]);
      const once = JSON.stringify(room);
      assert.equal(ctx.fit(room), false);
      assert.equal(JSON.stringify(room), once);
    }
  }
});

function alignmentCaptionHarness() {
  const helper = source.split('// >>> photo-alignment-caption')[1].split('// <<< photo-alignment-caption')[0];
  const escapeLine = source.split('\n').find(line => line.trimStart().startsWith('const esc ='));
  const context = vm.createContext({});
  vm.runInContext(escapeLine + '\n' + helper + ';globalThis.caption=photoCaptionHTML;', context);
  return context.caption;
}

test('rounding photos show their area and original alignment criteria inline without a heading', () => {
  const caption = alignmentCaptionHarness();
  const content = JSON.parse(readFileSync(join(__dirname, 'v1_content.json'), 'utf8'));
  const steps = content.units.flatMap(u => u.steps), step = steps.find(s => s.id === 'floor-round');
  assert.ok(content.units.some(u => u.stage.order === 1 && u.no === 'O1.3' && u.steps.some(s => s.id === step.id)));
  const rows = content.sections['라운딩-점검-기준|6'].tables[0].rows;
  const before = JSON.stringify(content);
  const escape = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  step.photos.slice(0, 5).forEach((pid, i) => {
    const p = content.photos[pid], html = caption(p, step.id);
    assert.equal(p.row.cells[0], rows[i][0]);
    assert.equal(html, `<figcaption>${escape(p.caption)} · ${escape(rows[i][1])}</figcaption>`);
  });
  for (const s of steps) for (const pid of s.photos) {
    const p = content.photos[pid];
    if (s.id === step.id && step.photos.slice(0, 5).includes(pid)) continue;
    assert.equal(caption(p, s.id), p.hideCaption ? '' : `<figcaption>${escape(p.caption)}</figcaption>`);
  }
  assert.equal(JSON.stringify(content), before);
});

test('alignment captions preserve original line breaks and escape text without affecting other lessons', () => {
  const caption = alignmentCaptionHarness();
  const p = {caption:'구역 <a>', row:{header:['정렬 기준','구역'], cells:['첫째\n둘째 <script>\r\n셋째 & 마지막','구역']}};
  assert.equal(caption(p,'floor-round'), '<figcaption>구역 &lt;a&gt; · 첫째<br>둘째 &lt;script&gt;<br>셋째 &amp; 마지막</figcaption>');
  assert.equal(caption(p,'other-step'), '<figcaption>구역 &lt;a&gt;</figcaption>');
  assert.equal(caption({...p,hideCaption:true},'floor-round'), '');
  assert.equal(caption({caption:'기존 사진'},'floor-round'), '<figcaption>기존 사진</figcaption>');
});

test('preview removes duplicate checks without losing completion, checkers or changing representative records', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  historicalMovesBeforeDecember4(moves);
  const content = JSON.parse(readFileSync(join(__dirname,'v1_content.json'),'utf8'));
  const steps = Object.fromEntries([content,...Object.values(content.branches)].flatMap(c=>c.units.flatMap(u=>u.steps)).map(s=>[s.id,s]));
  const entry = JSON.parse(readFileSync(join(__dirname,'source_log.json'),'utf8')).entries.find(e=>e.id==='2026-12-01-alpha-deduplicate-checks');
  const ctx = vm.createContext({KP_MOVES:moves}); vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  let removed = 0;
  for (const l of entry.lessons) {
    const [marker,n,order] = moves[l.id]; removed += n-order.length;
    for (const status of ['ready','practice','review','done']) {
      const r = {status,teacher:Array.from({length:n},(_,i)=>status==='done'||status==='review'||i%2===0),
        self:Array(n).fill(false),done:status==='done'?'2026-11-30':null,request:status==='review'?'2026-11-30':null,
        completedBy:'retired-checker',completedByName:'이전 확인자',completedBranch:'yeongdo',memo:'keep',history:[{event:'previous'}]};
      for (const key of ['selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen','teacherBranch']) r[key]=Array.from({length:n},(_,i)=>`${key}-${i}`);
      const room={records:{[l.id]:r}}, representatives={};
      for(const id of new Set(l.changes.map(c=>c.kept.id))){
        const plan=moves[id], markers=plan?[plan,...(plan[3]?.next||[])].map(m=>m[0]):[];
        room.records[id]={status:'ready',teacher:Array(steps[id].keyPoints.length).fill(false),kpMoves:markers,history:[]};
        representatives[id]=structuredClone(room.records[id]);
      }
      const before=structuredClone(r);ctx.fit(room);
      let finalOrder = [...order];
      for (const later of moves[l.id][3]?.next || []) finalOrder = later[2].map(i=>i === null ? null : finalOrder[i]);
      for(const key of ['self','teacher','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen','teacherBranch']) assert.deepEqual(Array.from(r[key]),finalOrder.map(i=>i === null ? (['self','teacher'].includes(key)?false:null) : before[key][i]));
      for(const key of ['status','done','request','completedBy','completedByName','completedBranch','memo']) assert.equal(r[key],before[key]);
      assert.deepEqual(Array.from(r.history[1].teacher),before.teacher);
      assert.equal(r.history[1].splitMigration,marker);
      for(const [id,saved] of Object.entries(representatives)) assert.deepEqual(room.records[id],saved);
      const once=JSON.stringify(room);ctx.fit(room);assert.equal(JSON.stringify(room),once);
    }
  }
  assert.equal(removed,39);
});

test('preview uses server check moves and preserves inserted-topic records once', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const context = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit = fitMovedChecks;', context);
  for (const status of ['practice', 'done']) {
    const r = {status, self: [true, false, true, false, true], teacher: [true, true, false, true, false],
      done: status === 'done' ? '2026-11-01' : null, memo: 'keep', history: [{event: 'keep'}]};
    for (const key of ['selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen']) r[key] = Array.from({length: 5}, (_, i) => `${key}-${i}`);
    const before = structuredClone(r), room = {records: {'safety-greet': r}};
    assert.equal(context.fit(room), true);
    for (const key of ['self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen']) {
      const empty = key === 'teacher' ? status === 'done' : key === 'self' ? false : null;
      assert.deepEqual(Array.from(r[key]), [...before[key].slice(0, 3), empty, ...before[key].slice(3)]);
    }
    for (const key of ['status', 'done', 'memo', 'history']) assert.deepEqual(r[key], before[key]);
    const once = JSON.stringify(r);
    assert.equal(context.fit(room), false);
    assert.equal(JSON.stringify(r), once);
  }
  const fresh = {records: {'safety-greet': {status: 'ready', teacher: Array(6).fill(false)}}};
  context.fit(fresh);
  assert.deepEqual(fresh.records['safety-greet'].teacher, Array(6).fill(false));
});

test('eight-stage preview preserves evidence while leaving split or changed-role topics unchecked', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const {all,moves}=JSON.parse(execFileSync('python3',['-c','import json,onboarding as o;print(json.dumps(dict(all=o.KP_MOVES,moves=o._EIGHT_STAGE_MOVES)))'],{cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:all});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  const fields=['self','teacher','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen','teacherBranch'];
  for(const [id,[marker,n,order,policy]] of Object.entries(moves)){
    const prior=[all[id],...(all[id][3]?.next||[])].map(m=>m[0]).filter(m=>m!==marker);
    const r={status:'done',self:Array(n).fill(false),teacher:Array(n).fill(true),done:'2026-11-30',
      completedBy:'retired-checker',completedBranch:'marine',checkBasis:policy.checkBasis,kpMoves:prior,history:[]};
    for(const key of fields.slice(2))r[key]=Array.from({length:n},(_,i)=>`${key}-${i}`);
    const before=structuredClone(r),room={records:{[id]:r}};ctx.fit(room);
    for(const key of fields)assert.deepEqual(Array.from(r[key]),order.map(i=>i===null?(['self','teacher'].includes(key)?false:null):before[key][i]));
    assert.equal(r.status,policy.preserveCompletion?'done':'practice');
    assert.equal(r.done,policy.preserveCompletion?'2026-11-30':null);
    assert.equal(r.history.at(-1).completedBy,'retired-checker');
    for(const [target,indices] of Object.entries(policy.transferSteps||{})){
      const dest=room.records[target];
      assert.deepEqual(Array.from(dest.teacherBranch),indices.map(i=>before.teacherBranch[i]));
      assert.equal(dest.completedBranch,'marine');assert.equal(dest.done,'2026-11-30');
    }
    const once=JSON.stringify(room);ctx.fit(room);assert.equal(JSON.stringify(room),once);
  }
});
test('merged lesson links target the correct role without restoring retired sessions to the list', () => {
  const helper=source.split('// >>> merged-lesson-links')[1].split('// <<< merged-lesson-links')[0];
  const ctx=vm.createContext({});vm.runInContext(helper+';globalThis.redirect=stepRedirect;',ctx);
  const content=JSON.parse(readFileSync(join(__dirname,'v1_content.json'),'utf8'));
  const marine=content.branches.marine,steps=marine.units.flatMap(u=>u.steps);
  for(let n=3;n<=6;n++){
    const id='marine-op'+n,link=ctx.redirect(content,id);
    assert.equal(link.step,'marine-open-overview');assert.equal(link.keyPoint,n-1);
    assert.equal(steps.some(s=>s.id===id),false);
    assert.match(steps.find(s=>s.id===link.step).keyPoints[link.keyPoint].text,new RegExp('OP'+n));
    assert.ok(marine.retiredSteps[id]);
  }
  assert.equal(ctx.redirect(content,'marine-op1'),undefined);
  assert.equal(ctx.redirect(content,'unknown'),undefined);
});

test('Drive revision preview matches server reconfirmation and preserves retired-checker evidence', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const script=`import copy,json,onboarding as o
samples=[]
for ident,move in o._DRIVE_SYNC_20261202_MOVES.items():
 l=o.fit(o.blank('2026-01-01')); r=l['records'][ident]; n=len(r['teacher'])
 r.update(status='done',teacher=[True]*n,teacherBy=['retired-checker']*n,teacherName=['former teacher']*n,teacherAt=['2026-11-30']*n,teacherBranch=['yeongdo']*n,teacherWhen=['2026-11-30T09:00:00+09:00']*n,done='2026-11-30',completedBy='retired-checker',completedBranch='yeongdo',memo='keep',feedback='keep',history=[dict(event='older')])
 r['kpMoves']=[m[0] for m in o._check_moves(ident) if m[0]!=move[0]]
 before=copy.deepcopy(r); o.fit(l); samples.append(dict(id=ident,before=before,after=l['records'][ident]))
print(json.dumps(dict(moves=o.KP_MOVES,samples=samples)))`;
  const {moves,samples}=JSON.parse(execFileSync('python3',['-c',script],{cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  const normalized=x=>JSON.parse(JSON.stringify(x,(key,value)=>key==='splitAt'?undefined:value));
  assert.equal(samples.length,7);
  for(const {id,before,after} of samples){
    const room={records:{[id]:structuredClone(before)}};ctx.fit(room);
    assert.deepEqual(normalized(room.records[id]),normalized(after));
    const once=JSON.stringify(room.records[id]);ctx.fit(room);assert.equal(JSON.stringify(room.records[id]),once);
  }
});

test('retired Yeongdo tea keeps evidence metadata without a false redirect or active lesson', () => {
  const content=JSON.parse(readFileSync(join(__dirname,'v1_content.json'),'utf8')).branches.yeongdo;
  const id='yeongdo-material-tea';
  assert.equal(content.units.flatMap(u=>u.steps).some(s=>s.id===id),false);
  assert.equal(content.retiredSteps[id].checks.length,1);
  assert.match(content.retiredSteps[id].checks[0],/12시간/);
  assert.equal(content.redirects?.[id],undefined);
});

test('preview merges only original OP3 to OP6 checks and does not copy aggregate completion', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves=JSON.parse(execFileSync('python3',['-c','import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'],{cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  historicalMovesBeforeDecember4(moves);
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  const r={status:'done',teacher:[true,true],teacherBy:['old','safety'],done:'2026-11-25',completedBy:'old',history:[]},room={records:{'marine-open-overview':r}};
  for(let n=3;n<=6;n++)room.records['marine-op'+n]={status:'done',teacher:[true],teacherBy:['checker'+n],checkBasis:moves['marine-open-overview'][3].checkBasis,history:[]};
  const original=JSON.stringify(room.records['marine-op3']);ctx.fit(room);
  assert.deepEqual(Array.from(r.teacher),[false,false,true,true,true,true,false,false,true]);
  assert.deepEqual(Array.from(r.teacherBy),[null,null,'checker3','checker4','checker5','checker6',null,null,'safety']);
  assert.equal(r.status,'practice');assert.equal(r.done,null);assert.equal(r.history[0].done,'2026-11-25');
  assert.equal(JSON.stringify(room.records['marine-op3']),original);
  r.teacher[0]=true;const once=JSON.stringify(room);ctx.fit(room);assert.equal(JSON.stringify(room),once);
});

test('preview transfers facility checks then reconfirms changed procedures without overwriting saved targets', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves=JSON.parse(execFileSync('python3',['-c','import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'],{cwd:__dirname,encoding:'utf8',maxBuffer:16*1024*1024}));
  historicalMovesBeforeDecember4(moves);
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  const ids=['marine-facilities','marine-automatic-door','marine-folding-door','marine-flood-barrier'];
  for(const status of ['ready','practice','review','done']){
    const r={status,teacher:status==='done'?[true,true,true,true]:[false,true,false,true],teacherBy:['a','b','c','d'],teacherWhen:['t1','t2','t3','t4'],done:status==='done'?'2026-11-25':null,history:[]};
    const before=structuredClone(r),room={records:{[ids[0]]:r}};ctx.fit(room);
    ids.forEach((id,i)=>{const out=room.records[id],changed=i<2;
      assert.deepEqual(Array.from(out.teacher),[changed?false:before.teacher[i]]);
      assert.deepEqual(Array.from(out.teacherBy),[changed?null:before.teacherBy[i]]);
      assert.equal(out.status,changed&&['done','review'].includes(status)?'practice':status);
      assert.equal(out.done,changed&&['done','review'].includes(status)?null:before.done);
      assert.deepEqual(Array.from(out.history[0].teacher),before.teacher);
      if(changed)assert.equal(out.history.at(-1).teacherBy[0],before.teacherBy[i]);
    });
    const once=JSON.stringify(room);ctx.fit(room);assert.equal(JSON.stringify(room),once);
  }
  const saved={status:'practice',teacher:[false],memo:'keep'},room={records:{[ids[0]]:{status:'done',teacher:Array(4).fill(true),history:[]},[ids[1]]:saved}};
  ctx.fit(room);assert.equal(room.records[ids[1]],saved);assert.equal(saved.status,'practice');assert.equal(saved.memo,'keep');
});

test('preview splits Marine sound tasks without copying completion and preserves the first checker', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const ctx = vm.createContext({KP_MOVES:moves});
  vm.runInContext(helper + ';globalThis.fit=fitMovedChecks;',ctx);
  const r={status:'done',teacher:[true,true,true],teacherBy:['a','b','c'],teacherWhen:['t1','t2','t3'],done:'2026-11-25',completedBy:'c',history:[]};
  const before=structuredClone(r),room={records:{'marine-sound':r}};
  ctx.fit(room);
  assert.deepEqual(Array.from(r.teacher),[true,...Array(7).fill(false)]);
  assert.deepEqual(Array.from(r.teacherBy),['a',...Array(7).fill(null)]);
  assert.deepEqual(Array.from(r.teacherWhen),['t1',...Array(7).fill(null)]);
  assert.equal(r.status,'practice');assert.equal(r.done,null);
  assert.deepEqual(Array.from(r.history[0].teacher),before.teacher);
  assert.equal(r.history[0].completedBy,'c');
  r.teacher[3]=true;
  const once=JSON.stringify(r);ctx.fit(room);assert.equal(JSON.stringify(r),once);
  const fresh={records:{'marine-sound':{status:'done',teacher:Array(8).fill(true),done:'2026-11-26',history:[]}}};
  ctx.fit(fresh);assert.equal(fresh.records['marine-sound'].status,'done');assert.deepEqual(fresh.records['marine-sound'].teacher,Array(8).fill(true));
});

test('preview OP2 revision retains approved checks and branch metadata without losing completion history', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  historicalMovesBeforeDecember4(moves);
  const ctx = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit = fitMovedChecks;', ctx);
  const expected = {'marine-op2-restock': [null, 1, 2], 'marine-open-leave': [null, 1, null, null, null]};
  const arrays = ['self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen', 'teacherBranch'];
  for (const [id, order] of Object.entries(expected)) for (const status of ['ready', 'practice', 'review', 'done']) {
    const n = order.length, r = {status, teacher: Array(n).fill(status !== 'ready'), self: Array(n).fill(true),
      checkBasis: moves[id][3].checkBasis, start: '2026-11-27', done: status === 'done' ? '2026-11-29' : null,
      request: status === 'review' ? '2026-11-29' : null, history: [{event: 'keep'}], memo: 'keep'};
    for (const key of arrays.slice(2)) r[key] = Array.from({length: n}, (_, i) => key + i);
    if (['done', 'review'].includes(status)) Object.assign(r, {completedBy: 'old-checker', completedByName: '기존 확인자', completedBranch: 'marine', trainedBy: {id: 'old-checker'}});
    const before = structuredClone(r), other = {status: 'done', teacher: [true], history: []}, room = {records: {[id]: r, other}};
    ctx.fit(room);
    for (const key of arrays) assert.deepEqual(Array.from(r[key]), order.map(i => i === null ? (['self', 'teacher'].includes(key) ? false : null) : before[key][i]));
    const archived = JSON.parse(JSON.stringify(r.history.at(-1)));
    for (const [key, value] of Object.entries(before)) if (key !== 'history') assert.deepEqual(archived[key], value);
    assert.deepEqual(JSON.parse(JSON.stringify(r.history.slice(0, -1))), before.history);
    assert.equal(r.status, ['done', 'review'].includes(status) ? 'practice' : status);
    if (['done', 'review'].includes(status)) for (const key of ['completedBy', 'completedByName', 'completedBranch', 'trainedBy']) assert.equal(r[key], undefined);
    assert.equal(room.records.other, other);
    Object.assign(r, {status: 'done', teacher: Array(n).fill(true), done: '2026-11-30', completedBy: 'new-checker', completedBranch: 'marine'});
    const once = JSON.stringify(room); ctx.fit(room); assert.equal(JSON.stringify(room), once);
  }
  const fresh = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.blank("2026-11-30")))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  ctx.fit(fresh);  // 다른 교육의 기존 이관 표식도 적용한 뒤 새 OP2 완료의 재실행을 검증한다.
  for (const [id, order] of Object.entries(expected)) Object.assign(fresh.records[id], {status: 'done', teacher: Array(order.length).fill(true), done: '2026-11-30', completedBy: 'new-checker', completedBranch: 'marine'});
  const once = JSON.stringify(fresh); ctx.fit(fresh); assert.equal(JSON.stringify(fresh), once);
});

test('preview archives split OP1 checks and completion without copying them into four new topics', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  historicalMovesBeforeDecember4(moves);
  const context = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit = fitMovedChecks;', context);
  for (const status of ['ready', 'practice', 'review', 'done']) {
    const r = {status, teacher: status === 'ready' ? [false, false, false] : status === 'done' ? [true, true, true] : [true, false, true],
      self: [true, false, true], checkBasis: 'older-check-basis', done: status === 'done' ? '2026-11-01' : null,
      request: status === 'review' ? '2026-10-31' : null, history: [{event: 'keep'}], memo: 'keep', start: '2026-10-30'};
    if (status === 'done') Object.assign(r, {completedBy: 'before', completedByName: '이전 확인자', trainedBy: {name: '교육자'}});
    for (const key of ['selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen']) r[key] = Array.from({length: 3}, (_, i) => `${key}-${i}`);
    const before = structuredClone(r), room = {records: {'esp-shift': r}};
    assert.equal(context.fit(room), true);
    for (const key of ['self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen']) {
      const empty = ['self', 'teacher'].includes(key) ? false : null;
      assert.deepEqual(Array.from(r[key]), [empty, empty, empty, empty, ...before[key].slice(1)]);
    }
    const archived = JSON.parse(JSON.stringify(r.history.at(-1)));
    for (const [key, value] of Object.entries(before)) if (key !== 'history') assert.deepEqual(archived[key], value);
    assert.deepEqual(JSON.parse(JSON.stringify(r.history.slice(0, -1))), before.history);
    assert.deepEqual(archived.checkTexts, moves['esp-shift'][3].previousChecks);
    assert.equal(archived.splitMigration, moves['esp-shift'][0]);
    assert.ok(archived.splitAt);
    assert.equal(r.status, ['review', 'done'].includes(status) ? 'practice' : status);
    if (['review', 'done'].includes(status)) { assert.equal(r.done, null); assert.equal(r.request, null); assert.equal(r.completedBy, undefined); }
    const once = JSON.stringify(r);
    assert.equal(context.fit(room), false);
    assert.equal(JSON.stringify(r), once);
  }
  for (const status of ['ready', 'done']) {
    const r = {status, teacher: Array(6).fill(status === 'done'), history: []}, room = {records: {'esp-shift': r}};
    context.fit(room);
    assert.equal(r.status, status); assert.equal(r.history.length, 0);
    assert.deepEqual(r.teacher, Array(6).fill(status === 'done'));
  }
});

test('preview splits weekly hygiene without copying old checks or overwriting new weekday records', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const context = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit = fitMovedChecks;', context);
  for (const status of ['ready', 'practice', 'review', 'done']) {
    const old = {status, teacher: Array(9).fill(true), self: Array(9).fill(false), teacherAt: Array(9).fill('2026-11-12'),
      teacherBy: Array(9).fill('old-trainer'), teacherName: Array(9).fill('이전 교육자'), teacherWhen: Array(9).fill('2026-11-12T10:00:00Z'),
      done: status === 'done' ? '2026-11-12' : null, request: status === 'review' ? '2026-11-12' : null,
      completedBy: 'old-trainer', memo: 'keep memo', history: [{event: 'keep'}]};
    const before = structuredClone(old), existing = {status: 'done', teacher: Array(8).fill(true), history: []};
    const room = {records: {'floor-weekly': old, 'floor-weekly-tue': existing}};
    assert.equal(context.fit(room), true);
    assert.deepEqual(Array.from(old.teacher), Array(6).fill(false));
    assert.deepEqual(Array.from(old.teacherWhen), Array(6).fill(null));
    assert.equal(old.status, ['done', 'review'].includes(status) ? 'practice' : status);
    const archived = old.history.at(-1);
    assert.equal(archived.lessonTitle, '요일별 주간 위생 업무');
    assert.equal(archived.checkTexts.length, 9);
    for (const key of Object.keys(before).filter(k => k !== 'history')) assert.deepEqual(JSON.parse(JSON.stringify(archived[key])), before[key]);
    assert.equal(room.records['floor-weekly-tue'], existing);
    for (const [id, n] of Object.entries(moves['floor-weekly'][3].addedSteps)) {
      if (id === 'floor-weekly-tue') continue;
      assert.equal(room.records[id].status, 'ready');
      assert.deepEqual(Array.from(room.records[id].teacher), Array(n).fill(false));
    }
    const once = JSON.stringify(room);
    assert.equal(context.fit(room), false);
    assert.equal(JSON.stringify(room), once);
  }
});

test('preview preserves combined grinder evidence and never resets new same-length completions', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const context = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit = fitMovedChecks;', context);
  const old = {status: 'done', teacher: [true, true, true, true], teacherBy: ['retired', 'retired', 'retired', 'retired'],
    teacherWhen: ['t1', 't2', 't3', 't4'], completedBy: 'retired', completedByName: '이전 확인자', done: '2026-11-20', history: []};
  const before = structuredClone(old), existing = {status: 'done', teacher: [true, true, true, true], history: []};
  const room = {records: {'grinder-blade': old, 'grinder-blade-robur-s': existing}};
  context.fit(room);
  const archive = JSON.parse(JSON.stringify(old.history.at(-1)));
  for (const [key, value] of Object.entries(before)) if (key !== 'history') assert.deepEqual(archive[key], value);
  assert.equal(archive.lessonTitle, '그라인더 날 분해·청소');
  assert.deepEqual(Array.from(old.teacher), [false, false, false]);
  assert.equal(old.status, 'practice');
  assert.equal(room.records['grinder-blade-robur-s'], existing);
  assert.deepEqual(Array.from(room.records['grinder-blade-major-vp'].teacher), [false, false, false]);
  Object.assign(old, {status: 'done', teacher: [true, true, true], done: '2026-11-24'});
  const once = JSON.stringify(room);
  assert.equal(context.fit(room), false);
  assert.equal(JSON.stringify(room), once);
  const blank = preview.split('  function blank(join) {')[1].split('  function fresh()')[0];
  vm.runInContext('const STEPS={"grinder-blade":{keyPoints:[1,2,3]}}; const N=s=>s.keyPoints.map(()=>null); function blank(join){' + blank + ';globalThis.blank=blank;', context);
  const fresh = context.blank('2026-11-24');
  fresh.records['grinder-blade'].status = 'done';
  context.fit(fresh);
  assert.equal(fresh.records['grinder-blade'].status, 'done');
  assert.equal(fresh.records['grinder-blade'].history.length, 0);
});

test('preview removes only first model topic and preserves the other checkers and completion', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const moves = JSON.parse(execFileSync('python3', ['-c', 'import json,onboarding;print(json.dumps(onboarding.KP_MOVES))'], {cwd: __dirname, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024}));
  const context = vm.createContext({KP_MOVES: moves});
  vm.runInContext(helper + ';globalThis.fit=fitMovedChecks;', context);
  for (const id of ['grinder-blade', 'grinder-blade-robur-s', 'grinder-blade-major-vp']) {
    const r = {status:'done', teacher:[true,true,true,true], self:[false,true,false,true],
      teacherName:['a','b','c','d'], teacherWhen:['t0','t1','t2','t3'], completedBy:'retired',
      done:'2026-11-20', history:[], kpMoves:id==='grinder-blade'?[moves[id][0]]:[]};
    const before=structuredClone(r), room={records:{[id]:r}};
    context.fit(room);
    assert.deepEqual(Array.from(r.teacher),before.teacher.slice(1));
    assert.deepEqual(Array.from(r.teacherName),before.teacherName.slice(1));
    assert.deepEqual(Array.from(r.teacherWhen),before.teacherWhen.slice(1));
    assert.equal(r.status,'done'); assert.equal(r.done,before.done); assert.equal(r.completedBy,'retired');
    const archive=JSON.parse(JSON.stringify(r.history.at(-1)));
    for (const [key,value] of Object.entries(before)) if(key!=='history') assert.deepEqual(archive[key],value);
    const once=JSON.stringify(room); context.fit(room); assert.equal(JSON.stringify(room),once);
  }
});

test('tool guide renders numbered tools as an image caption, including no-tools and escaped content', () => {
  const helper = source.split('// >>> tool-guide')[1].split('// <<< tool-guide')[0];
  const context = vm.createContext({content: {photos: {guide: {src: 'v1_photos/fixture.jpg', caption: '제조 도구 안내'}}}});
  const escapeLine = source.split('\n').find(line => line.trimStart().startsWith('const esc ='));
  const photos = source.split('// >>> responsive-photos')[1].split('// <<< responsive-photos')[0];
  vm.runInContext(escapeLine + '\n' + photos + '\n' + helper + '\nglobalThis.renderGuide = toolGuideHTML;', context);
  const html = context.renderGuide({toolGuide: {photo: 'guide', numbers: [2, 3], names: ['거름망', '스푼']}});
  assert.ok(html.indexOf('<img ') < html.indexOf('[사용 도구 목록]'));
  assert.match(html, /<figcaption>\[사용 도구 목록\] \(2 거름망, 3 스푼\)<\/figcaption>/);
  assert.doesNotMatch(html, /checkbox|data-mark|data-kp|v1-note/);
  const empty = context.renderGuide({toolGuide: {photo: 'guide', numbers: [], names: []}});
  assert.match(empty, /\[사용 도구 목록\] \(사용 도구 없음\)/);
  assert.equal(context.renderGuide({}), '');
  assert.equal(context.renderGuide({toolGuide: {photo: 'missing'}}), '');
  const escaped = context.renderGuide({toolGuide: {photo: 'guide', numbers: [1], names: ['<script>bad</script>']}});
  assert.doesNotMatch(escaped, /<script>/);
  assert.match(escaped, /&lt;script&gt;/);
});

const line = start => {
  const found = source.split('\n').find(text => text.trimStart().startsWith(start));
  assert.ok(found, start);
  return found;
};
function harness(returnView = 'all', filt = null) {
  const content = {
    filters: {position: ['bar', 'floor', 'solo']},
    units: [{title: 'Fixture', stage: {order: 1}, steps: [
      {id: 'first', position: ['floor']},
      {id: 'second', position: ['bar']},
      {id: 'third', position: ['floor', 'solo'], lessonStatus: 'planned'},
      {id: 'fourth', position: ['bar']},
      {id: 'last', position: ['floor']},
    ]}],
  };
  const context = vm.createContext({content, returnView, filt, FKIND: {position: '포지션'}});
  vm.runInContext([
    line('const esc ='), line('const steps ='), line('const stepIndex ='), line('const unitOf ='),
    line('const validFilter ='), line('const matches ='),
    source.slice(source.indexOf('  const nextOf ='), source.indexOf('  function setFilter(')),
    'globalThis.api = {steps, prevOf, nextOf, stepActions};',
  ].join('\n'), context);
  return {context, api: context.api};
}
test('unfiltered previous/next follow the course order across every item', () => {
  const {api} = harness('person', {k: 'position', v: 'bar'});
  const steps = api.steps();
  steps.forEach((step, i) => {
    assert.equal(api.prevOf(step)?.id, steps[i - 1]?.id);
    assert.equal(api.nextOf(step)?.id, steps[i + 1]?.id);
  });
});
test('first/last items hide only the unavailable direction', () => {
  const {api} = harness();
  const first = api.stepActions(api.steps()[0]);
  const last = api.stepActions(api.steps().at(-1));
  assert.doesNotMatch(first, /‹ 이전 항목/);
  assert.match(first, /data-step="second">다음 항목 ›/);
  assert.match(last, /data-step="fourth">‹ 이전 항목/);
  assert.doesNotMatch(last, /다음 항목 ›/);
});
test('filtered routes skip excluded items in both directions and hide previous at the route start', () => {
  const {api} = harness('all', {k: 'position', v: 'bar'});
  const second = api.steps()[1], fourth = api.steps()[3];
  assert.equal(api.prevOf(second), undefined);
  assert.equal(api.nextOf(second).id, 'fourth');
  assert.equal(api.prevOf(fourth).id, 'second');
  assert.equal(api.nextOf(fourth), undefined);
  assert.doesNotMatch(api.stepActions(second), /‹ 이전 항목/);
});
test('a route containing one item has no navigation; invalid filters fall back to the full route', () => {
  const {api} = harness('all', {k: 'position', v: 'solo'});
  assert.equal(api.stepActions(api.steps()[2]), '');
  const invalid = harness('all', {k: 'position', v: 'missing'}).api;
  assert.equal(invalid.prevOf(invalid.steps()[2]).id, 'second');
  assert.equal(invalid.nextOf(invalid.steps()[2]).id, 'fourth');
});
test('planned detail pages expose the same adjacent items', () => {
  const {context, api} = harness();
  context.STATUS = {planned: '준비 중'};
  vm.runInContext(source.slice(source.indexOf('  function plannedView('), source.indexOf('  function stepView(')) +
    '\nglobalThis.plannedDetail = plannedView;', context);
  const html = context.plannedDetail(api.steps()[2]);
  assert.match(html, /data-step="second">‹ 이전 항목/);
  assert.match(html, /data-step="fourth">다음 항목 ›/);
});
test('completion controls retain their attributes alongside navigation', () => {
  const {api} = harness();
  for (const action of [
    '<button class="v1-btn primary" data-close disabled>완료</button>',
    '<button class="v1-btn" data-reopen>완료 취소</button>',
  ]) {
    const html = api.stepActions(api.steps()[2], action);
    assert.ok(html.includes(action));
    assert.match(html, /data-step="second">‹ 이전 항목/);
    assert.match(html, /data-step="fourth">다음 항목 ›/);
  }
});
test('previous/next clicks keep route context and do not write check or completion records', () => {
  const {context, api} = harness('all', {k: 'position', v: 'floor'});
  const records = {third: {status: 'done', teacher: [true], done: '2026-11-06', history: []}};
  const before = JSON.stringify(records);
  const buttons = ['first', 'last'].map(id => ({dataset: {step: id}}));
  let renders = 0;
  Object.assign(context, {
    view: 'step:third', stageSel: 1, cloud: {learner: {records}},
    app: {querySelectorAll: selector => {assert.equal(selector, '[data-step]'); return buttons;}},
    render: () => {renders++;}, apiRequest: () => {throw new Error('Navigation must not save records');},
    navigate: run => run(), // 이 검사는 저장이 없는 이전/다음 이동을 검증한다. 저장 대기는 v1_loading_test에서 실제 함수로 검증한다.
  });
  vm.runInContext(line("app.querySelectorAll('[data-step]').forEach"), context);
  buttons.forEach(button => {
    button.onclick();
    assert.equal(context.view, 'step:' + button.dataset.step);
    assert.equal(context.returnView, 'all');
    assert.equal(context.filt.v, 'floor');
    assert.equal(JSON.stringify(records), before);
  });
  assert.equal(renders, 2);
  assert.equal(api.prevOf(api.steps()[2]).id, 'first');
});


test('lesson and print views ignore stale supplementary notes while preserving source text and checks', () => {
  const lesson = {id: 'note-fixture', title: '교육 제목', purpose: '정상 교육 목적',
    note: 'REMOVED-SUPPLEMENTARY-NOTE', copy: [], photos: [], checks: ['정상 체크'],
    keyPoints: [{text: '정상 체크', cites: ['doc|5.1']}], refDocs: []};
  const unit = {no: 'O1.4', title: '업무 자료', stage: {order: 1, title: '입문'}, steps: [lesson]};
  const content = {units: [unit], photos: {}, sections: {'doc|5.1': {
    doc: 'doc', no: '5.1', title: '원본 절', paragraphs: ['정상 원본 본문'],
    tables: [{header: ['구분'], rows: [['정상 원본 표']]}]}}, documents: {doc: {title: '원본 문서', file: '원본.docx'}}};
  const context = vm.createContext({content, STATUS: {ready: '시작 전'},
    cloud: {target: 'learner', user: {id: 'trainer'}}, rqe: null, busy: false,
    planned: () => false, record: () => ({status: 'ready', teacher: [false]}),
    role: () => 'staff', mayConfirm: () => true, checkItems: s => s.keyPoints,
    unitOf: () => unit, stepIndex: () => 0, learnerBar: () => '', toolGuideHTML: () => '',
    enrolNotice: () => '<div class="v1-note warn">교육 기록 연결 안내</div>',
    stepActions: (s, actions) => actions || '', driveText: (drive, text) => text, dateLabel: x => x});
  const escapeLine = source.split('\n').find(line => line.trimStart().startsWith('const esc ='));
  const printStart = source.indexOf('  function printView(');
  vm.runInContext(escapeLine + '\n' +
    source.slice(source.indexOf('  function stepView('), source.indexOf('  function bind(')) +
    source.slice(printStart, source.indexOf('\n  // 모바일:', printStart)) +
    ';globalThis.views={detail:stepView,print:printView};', context);
  const detail = context.views.detail(lesson), printed = context.views.print(lesson);
  for (const html of [detail, printed]) {
    assert.ok(!html.includes(lesson.note));
    assert.ok(html.includes(lesson.purpose));
    assert.ok(html.includes('정상 체크'));
  }
  assert.ok(detail.includes('정상 원본 본문'));
  assert.ok(detail.includes('정상 원본 표'));
  assert.match(detail, /data-mark="0"/);
  assert.ok(detail.includes('교육 기록 연결 안내'));
  assert.ok(!printed.includes('p-note'));
});

test('QR/common-machine reconfirmation matches server for all eight lessons and preserves evidence once', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const fixture=`import copy,json,onboarding as o
samples=[]
for ident,(marker,n,order,policy) in o._COMMON_MACHINE_QR_20261208_MOVES.items():
 for status in ('ready','practice','review','done'):
  learner=o.fit(o.blank('2026-01-01'));r=learner['records'][ident]
  r.update(status=status,teacher=[status=='done' or i%2==0 for i in range(n)],self=[False]*n,
   done='2026-12-01',request='2026-12-01',completedBy='retired-checker',completedBranch='old-branch',
   history=[dict(event='prior-review')],memo='keep',checkBasis=o.CHECK_BASIS,
   kpMoves=[m[0] for m in o._check_moves(ident) if m[0]!=marker])
  for key in ('teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy'):
   r[key]=[key+'-'+str(i) for i in range(n)]
  before=copy.deepcopy(r);o.fit(learner)
  samples.append(dict(id=ident,before=before,after=learner['records'][ident]))
print(json.dumps(dict(moves=o.KP_MOVES,samples=samples)))`;
  const {moves,samples}=JSON.parse(execFileSync('python3',['-B','-c',fixture],{cwd:__dirname,encoding:'utf8',maxBuffer:32*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  assert.equal(samples.length,32);
  for(const {id,before,after} of samples){
    const record=structuredClone(before),room={records:{[id]:record},planDates:{keep:'date'},tests:{keep:'pass'}};
    assert.equal(ctx.fit(room),true);
    for(const field of ['teacher','self','teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy','kpMoves'])
      assert.deepEqual(Array.from(record[field]),after[field],`${id}/${field}`);
    for(const field of ['status','done','request','completedBy','completedBranch','memo'])assert.equal(record[field],after[field]);
    const archived=record.history.at(-1),expected=after.history.at(-1);
    assert.equal(record.history.length,after.history.length);
    for(const field of ['teacher','teacherBy','teacherBranch','checkTexts','sourceSnapshot'])
      assert.deepEqual(JSON.parse(JSON.stringify(archived[field])),expected[field]);
    assert.equal(archived.done,expected.done);assert.equal(archived.completedBy,expected.completedBy);
    assert.deepEqual(room.planDates,{keep:'date'});assert.deepEqual(room.tests,{keep:'pass'});
    const once=JSON.stringify(room);assert.equal(ctx.fit(room),false);assert.equal(JSON.stringify(room),once);
  }
});

test('approved December 4 Drive moves preserve preview evidence and match explicit unchecked mappings', () => {
  const preview = readFileSync(join(__dirname, 'v1_preview.py'), 'utf8');
  const helper = preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const {all, changes} = JSON.parse(execFileSync('python3', ['-c',
    'import json,onboarding as o;print(json.dumps(dict(all=o.KP_MOVES,changes=o._DRIVE_SOURCE_20261204_MOVES)))'],
    {cwd: __dirname, encoding: 'utf8', maxBuffer: 12 * 1024 * 1024}));
  const ctx = vm.createContext({KP_MOVES: all});
  vm.runInContext(helper + ';globalThis.fit=fitMovedChecks;', ctx);
  for (const [id, [marker, n, order, policy]] of Object.entries(changes)) {
    for (const status of ['practice', 'done']) {
      const record = {status, teacher: Array.from({length:n}, (_,i) => status === 'done' || i % 2 === 0),
        self: Array(n).fill(false), teacherBy: Array(n).fill('former-checker'),
        teacherWhen: Array(n).fill('2026-12-01T10:00:00+09:00'), teacherBranch: Array(n).fill('marine'),
        done: status === 'done' ? '2026-12-01' : null, completedBy:'former-checker', completedBranch:'marine',
        checkBasis:'trainer-2026-10-30', history:[{event:'past-reconfirmation'}],
        kpMoves:[all[id], ...(all[id][3]?.next || [])].map(m=>m[0]).filter(m=>m!==marker)};
      const before = structuredClone(record), room = {records:{[id]:record}};
      assert.equal(ctx.fit(room), true);
      assert.deepEqual(Array.from(record.teacher), order.map(i=>i===null?false:before.teacher[i]));
      assert.deepEqual(Array.from(record.teacherBy), order.map(i=>i===null?null:before.teacherBy[i]));
      assert.deepEqual(Array.from(record.teacherBranch), order.map(i=>i===null?null:before.teacherBranch[i]));
      assert.equal(record.history.at(-1).completedBy, 'former-checker');
      assert.deepEqual(JSON.parse(JSON.stringify(record.history.at(-1).sourceSnapshot)), policy.previousSources);
      assert.equal(record.status, status==='done'&&!policy.preserveCompletion?'practice':status);
      const once=JSON.stringify(room); assert.equal(ctx.fit(room),false); assert.equal(JSON.stringify(room),once);
    }
  }
  const original = {status:'done', teacher:[true,true,true], self:[false,false,false],
    teacherBy:['original-checker','original-checker','original-checker'], done:'2026-11-01',
    completedBy:'original-checker', checkBasis:'older-check-basis', history:[]};
  const legacyRoom = {records:{'esp-shift':original}};
  ctx.fit(legacyRoom);
  assert.deepEqual(Array.from(original.teacher), [false,false,false,false,false,true,true]);
  assert.equal(original.status,'practice');
  assert.ok(original.history.some(h=>h.teacher.length===3&&h.completedBy==='original-checker'));
  assert.ok(original.history.at(-1).sourceSnapshot);
  const finished=JSON.stringify(legacyRoom);assert.equal(ctx.fit(legacyRoom),false);assert.equal(JSON.stringify(legacyRoom),finished);

});

test('first-day standardization matches server for all six lessons and preserves evidence once', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const fixture=`import copy,json,onboarding as o
# Freeze the historical 12/08 migration; the 12/11 chain has a separate parity test.
for ident,latest in o._HYGIENE_SPLIT_20261211_MOVES.items():
 first=o.KP_MOVES[ident]
 if first[0]==latest[0]:o.KP_MOVES.pop(ident)
 else:first[3]['next']=[m for m in first[3].get('next',[]) if m[0]!=latest[0]]
 o.STEPS[ident]['checks']=list(latest[3]['previousChecks'])
samples=[]
for ident,(marker,n,order,policy) in o._FIRSTDAY_PREP_20261208_MOVES.items():
 for status in ('ready','practice','review','done'):
  learner=o.fit(o.blank('2026-01-01'));r=learner['records'][ident]
  r.update(status=status,teacher=[status=='done' or i%2==0 for i in range(n)],self=[False]*n,
   done='2026-12-01',request='2026-12-01',completedBy='retired-checker',completedBranch='old-branch',
   history=[dict(event='prior-review')],memo='keep',checkBasis=o.CHECK_BASIS,
   kpMoves=[m[0] for m in o._check_moves(ident) if m[0]!=marker])
  for key in ('teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy'):
   r[key]=[key+'-'+str(i) for i in range(n)]
  before=copy.deepcopy(r);o.fit(learner)
  samples.append(dict(id=ident,before=before,after=learner['records'][ident]))
print(json.dumps(dict(moves=o.KP_MOVES,samples=samples)))`;
  const {moves,samples}=JSON.parse(execFileSync('python3',['-B','-c',fixture],{cwd:__dirname,encoding:'utf8',maxBuffer:32*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  assert.equal(samples.length,24);
  for(const {id,before,after} of samples){
    const record=structuredClone(before),room={records:{[id]:record},planDates:{keep:'date'},tests:{keep:'pass'}};
    assert.equal(ctx.fit(room),true);
    for(const field of ['teacher','self','teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy','kpMoves'])
      assert.deepEqual(Array.from(record[field]),after[field],`${id}/${field}`);
    for(const field of ['status','done','request','completedBy','completedBranch','memo'])assert.equal(record[field],after[field]);
    const archived=record.history.at(-1),expected=after.history.at(-1);
    assert.equal(record.history.length,after.history.length);
    for(const field of ['teacher','teacherBy','teacherBranch','checkTexts','sourceSnapshot'])
      assert.deepEqual(JSON.parse(JSON.stringify(archived[field])),expected[field]);
    assert.equal(archived.done,expected.done);assert.equal(archived.completedBy,expected.completedBy);
    assert.deepEqual(room.planDates,{keep:'date'});assert.deepEqual(room.tests,{keep:'pass'});
    const once=JSON.stringify(room);assert.equal(ctx.fit(room),false);assert.equal(JSON.stringify(room),once);
  }
});

test('REQ121-123 open-source migrations match server for six lessons and preserves evidence once', () => {
  const preview=readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper=preview.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const fixture=`import copy,json,onboarding as o
samples=[]
for ident,(marker,n,order,policy) in o._OPEN_SYNC_20261208_MOVES.items():
 for status in ('ready','practice','review','done'):
  learner=o.fit(o.blank('2026-01-01'));r=learner['records'][ident]
  r.update(status=status,teacher=[status=='done' or i%2==0 for i in range(n)],self=[False]*n,
   done='2026-12-01',request='2026-12-01',completedBy='retired-checker',completedBranch='old-branch',
   history=[dict(event='prior-review')],memo='keep',checkBasis=o.CHECK_BASIS,
   kpMoves=[m[0] for m in o._check_moves(ident) if m[0]!=marker])
  for key in ('teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy'):
   r[key]=[key+'-'+str(i) for i in range(n)]
  before=copy.deepcopy(r);o.fit(learner)
  samples.append(dict(id=ident,before=before,after=learner['records'][ident]))
print(json.dumps(dict(moves=o.KP_MOVES,samples=samples)))`;
  const {moves,samples}=JSON.parse(execFileSync('python3',['-B','-c',fixture],{cwd:__dirname,encoding:'utf8',maxBuffer:32*1024*1024}));
  const ctx=vm.createContext({KP_MOVES:moves});vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  assert.equal(samples.length,24);
  for(const {id,before,after} of samples){
    const record=structuredClone(before),room={records:{[id]:record},planDates:{keep:'date'},tests:{keep:'pass'}};
    assert.equal(ctx.fit(room),true);
    for(const field of ['teacher','self','teacherBy','teacherName','teacherWhen','teacherAt','teacherBranch','selfAt','selfBy','kpMoves'])
      assert.deepEqual(Array.from(record[field]),after[field],`${id}/${field}`);
    for(const field of ['status','done','request','completedBy','completedBranch','memo'])assert.equal(record[field],after[field]);
    const archived=record.history.at(-1),expected=after.history.at(-1);
    assert.equal(record.history.length,after.history.length);
    for(const field of ['teacher','teacherBy','teacherBranch','checkTexts','sourceSnapshot'])
      assert.deepEqual(JSON.parse(JSON.stringify(archived[field])),expected[field]);
    assert.equal(archived.done,expected.done);assert.equal(archived.completedBy,expected.completedBy);
    assert.deepEqual(room.planDates,{keep:'date'});assert.deepEqual(room.tests,{keep:'pass'});
    const once=JSON.stringify(room);assert.equal(ctx.fit(room),false);assert.equal(JSON.stringify(room),once);
  }
});

test('held customer-story history never contributes to current progress in any branch', () => {
  const root = JSON.parse(readFileSync(join(__dirname, 'v1_content.json'), 'utf8'));
  const expected = {oncheon: 106, marine: 103, yeongdo: 105, domoheon: 95};
  const held = ['customer-story', 'marine-customer-story', 'yeongdo-customer-story', 'domoheon-customer-story'];
  const helpers = source.slice(source.indexOf('  const liveSteps ='), source.indexOf('  const ratioBar ='));
  assert.ok(helpers.includes('function countsOf'));
  for (const [branch, total] of Object.entries(expected)) {
    const course = branch === 'oncheon' ? root : root.branches[branch];
    const steps = course.units.flatMap(u => u.steps);
    const records = Object.fromEntries(steps.map(s => [s.id, {status: 'ready'}]));
    for (const id of held) records[id] = {status: 'done'};
    const ctx = vm.createContext({steps: () => steps, planned: s => s.lessonStatus === 'planned', records});
    vm.runInContext(helpers + '\nglobalThis.currentCounts = () => countsOf(s => records[s.id].status);', ctx);
    assert.equal(new Set(steps.map(s => s.id)).size, total);
    assert.ok(steps.every(s => !held.includes(s.id)));
    assert.deepEqual(JSON.parse(JSON.stringify(ctx.currentCounts())), {none: total, prog: 0, done: 0});
    records[steps[0].id].status = 'done';
    assert.deepEqual(JSON.parse(JSON.stringify(ctx.currentCounts())), {none: total - 1, prog: 0, done: 1});
    for (const s of steps) records[s.id].status = 'done';
    assert.deepEqual(JSON.parse(JSON.stringify(ctx.currentCounts())), {none: 0, prog: 0, done: total});
  }
});
