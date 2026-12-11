'use strict';
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {execFileSync} = require('node:child_process');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');

test('common hygiene preview and server preserve the same evidence and never copy checks to new lesson', () => {
  const result = JSON.parse(execFileSync('python3', ['-c', `
import copy,json,onboarding as o
cases=[]
for ident,move in o._HYGIENE_SPLIT_20261211_MOVES.items():
 marker,n,order,policy=move
 for status in ('ready','practice','review','done'):
  for length in (n,n-1,0):
   r=dict(status=status,teacher=[i%2==0 for i in range(length)],self=[True]*length,
          teacherAt=['2020-01-01']*length,teacherBy=['former-trainer']*length,
          teacherBranch=['old-branch']*length,checkBasis='legacy-basis',
          completedBy='former-trainer',completedBranch='old-branch',
          done='2020-01-14' if status=='done' else None,request=None,
          memo='keep',history=[dict(event='old-attempt')],
          kpMoves=[m[0] for m in o._check_moves(ident) if m[0]!=marker])
   room=dict(join='2020-01-01',records={ident:r})
   before=copy.deepcopy(room)
   o.fit(room)
   cases.append(dict(id=ident,added=next(iter(policy['addedSteps'])),before=before,expected=room['records'][ident]))
print(json.dumps(dict(all=o.KP_MOVES,cases=cases)))
`], {cwd:__dirname,encoding:'utf8',maxBuffer:32*1024*1024}));
  const source = readFileSync(join(__dirname,'v1_preview.py'),'utf8');
  const helper = source.split('// >>> preview-kp-moves')[1].split('// <<< preview-kp-moves')[0];
  const ctx = vm.createContext({KP_MOVES:result.all});
  vm.runInContext(helper+';globalThis.fit=fitMovedChecks;',ctx);
  const clean = value => JSON.parse(JSON.stringify(value, (key,item) => key==='splitAt' ? undefined : item));
  for (const {id,added,before,expected} of result.cases) {
    assert.equal(ctx.fit(before),true);
    assert.deepEqual(clean(before.records[id]),clean(expected));
    const newRecord=before.records[added];
    assert.equal(newRecord.status,'ready');
    assert.ok(newRecord.teacher.every(x=>x===false));
    assert.ok(newRecord.self.every(x=>x===false));
    assert.equal(newRecord.done,null);
    assert.deepEqual(Array.from(newRecord.history),[]);
    const once=JSON.stringify(before);assert.equal(ctx.fit(before),false);assert.equal(JSON.stringify(before),once);
    newRecord.teacher[0]=true;newRecord.teacherBy[0]='new-trainer';
    assert.equal(ctx.fit(before),false);assert.equal(newRecord.teacher[0],true);assert.equal(newRecord.teacherBy[0],'new-trainer');
  }
});

test('unassigned hygiene dates do not cause legacy schedule errors or overdue warnings', () => {
  const source=readFileSync(join(__dirname,'onboarding.js'),'utf8');
  const dates={planDates:{newHygiene:{start:null,end:null,edited:false},existing:{start:'2020-01-01',end:'2020-01-14',edited:true}}};
  const ctx=vm.createContext({person:()=>dates,TEST_DEFS:[],dayNumber:d=>Date.parse(d+'T00:00:00Z')/864e5,
    addDay:(d,n)=>new Date(Date.parse(d+'T00:00:00Z')+n*864e5).toISOString().slice(0,10),event:()=>{},
    trainingStart:()=> '2020-01-01',planOf:()=>dates.planDates.newHygiene});
  vm.runInContext(source.slice(source.indexOf('function rebasePlans('),source.indexOf('function unitPlan('))+
    source.slice(source.indexOf('function scheduleDelay('),source.indexOf('function delayLabel('))+
    ';globalThis.rebase=rebasePlans;globalThis.delay=scheduleDelay;',ctx);
  ctx.rebase('2020-01-01','2020-01-02');
  assert.deepEqual(dates.planDates.newHygiene,{start:null,end:null,edited:false});
  assert.equal(dates.planDates.existing.start,'2020-01-02');
  assert.deepEqual(JSON.parse(JSON.stringify(ctx.delay('newHygiene'))),{startDays:0,endDays:0,late:false});
});
