'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const source = readFileSync(join(__dirname, 'v1.js'), 'utf8').replace(/\r\n/g, '\n');
const auth = readFileSync(join(__dirname, 'auth.js'), 'utf8').replace(/\r\n/g, '\n');
function between(text, start, end) {
  const a = text.indexOf(start), b = text.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a, start); return text.slice(a, b);
}
const plain = value => JSON.parse(JSON.stringify(value));
const tick = async () => { await new Promise(setImmediate); await new Promise(setImmediate); };
function room(target = 'self', revision = 1) {
  return {revision, records: {lesson: {status: 'ready', teacher: [false, false], teacherAt: [null, null], teacherName: [null, null], teacherWhen: [null, null]}}};
}
function state() {
  return {screen: 'home', user: {id: 'self', name: '교사'}, target: 'self', name: '교사', profile: {branch: 'yeongdo'},
    targetBranch: 'yeongdo', lmsAdmin: true, lmsLevel: 'admin', rootRevision: 1, today: '2026-12-07',
    stamps: {root: 'root1', learner: 'self1', all: 'all1'}, learnerKey: 10,
    learner: room(), permissions: {trainer: false}, educationSummary: [{id: 'A', name: '가'}, {id: 'B', name: '나'}]};
}
function detail(id, revision = 2) {
  return {...state(), screen: 'learner', target: id, name: id, learner: room(id, revision), permissions: {trainer: id !== 'self'},
    stamps: {root: 'root1', learner: id + revision}};
}
function harness() {
  const requests = [], renders = [], nodes = new Map(), classes = new Set();
  const node = id => {
    if (!nodes.has(id)) nodes.set(id, {innerHTML: '', textContent: '', hidden: false, dataset: {}, attributes: {},
      setAttribute(key, value) { this.attributes[key] = value; }, querySelector: () => null,
      querySelectorAll: () => [], contains: () => false});
    return nodes.get(id);
  };
  const fetch = (url, options = {}) => new Promise(resolve => {
    // 취소된 연결도 늦게 응답할 수 있게 한다. Abort만으로 경쟁 상태를 가렸다고 착각하지 않도록 검증한다.
    requests.push({url, options, resolve: (data, status = 200) => resolve({status, ok: status >= 200 && status < 300, json: async () => data})});
  });
  const ctx = vm.createContext({requests, renders, nodes, fetch, AbortController, DOMException, URLSearchParams, performance, console,
    setTimeout, clearTimeout, location: {search: ''}, window: {scrollTo() {}},
    document: {visibilityState: 'visible', activeElement: null, getElementById: node, body: {style: {}, classList: {
      toggle(key, active) { if (active) classes.add(key); else classes.delete(key); },
      contains: key => classes.has(key)}}},
    $: node, toast() {}, esc: value => String(value), ERPAuth: {csrfToken: 'test'}, refreshCsrf: async () => false,
    seed: state(), structuredClone, Map});
  vm.runInContext(`let cloud=seed, view='home', content={}, contentRoot={}, busy=false, selfPending=0, selfQueue=Promise.resolve(), pop=false;
    const feedbackDrafts=new Map(), selectedBranch=()=>cloud.profile.branch, profile=()=>cloud.profile;
    const record=id=>cloud.learner.records[id], checkItems=s=>s.keyPoints; let nonce=0; const uid=()=>String(++nonce);`, ctx);
  vm.runInContext(between(source, '// >>> scoped-loading', '// <<< scoped-loading') +
    between(source, '// >>> view-reads', '// <<< view-reads') +
    between(source, '  const screenReply =', '  // 11/25 저장 재시도') +
    between(source, '  const transient =', '  async function load(') +
    between(source, '  function toggleMark(', '  async function act(') +
    between(source, '  let lastFull =', '  setInterval(refreshVisible'), ctx);
  vm.runInContext(`function render(){renders.push({view,target:cloud?.target,loading:!!routeLoading,title:routeLoading?.name});}
    rememberHome(cloud);
    globalThis.h={open:openLearner,home:showHome,poll:refreshVisible,mark:toggleMark,
      cloud:()=>cloud,view:()=>view,homeCache:()=>homeCloud,merge:mergeScreen,
      extra:scope=>loadExtra(scope,extraKey(scope)),
      setCloud:x=>cloud=x,setView:x=>view=x,queue:p=>selfQueue=p,queueDone:()=>selfQueue,loading:()=>routeLoading};`, ctx);
  return {h: ctx.h, requests, renders, nodes, ctx};
}

// Exercise the actual render path through its DOM update, before layout/focus bookkeeping.
function loadingScreen() {
  const env = harness();
  vm.runInContext(`let shownView=null,keepFocus=null,lastStep=null,homeScroll=null,rqe=null,filt=null,returnView='home';
    const BRANCHES=[{id:'yeongdo',name:'영도점'}];
    const steps=()=>[],stepIndex=()=>-1,stepRedirect=()=>null,drawNotices=()=>{},closeMenu=()=>{},avatarInner=()=>'';
    const progressView=()=>'<article>loaded learner</article>',homeView=()=>'<article>loaded home</article>',
      adminView=()=>'<article>loaded admin</article>',opinionsView=()=>'<article>loaded opinions</article>';`, env.ctx);
  vm.runInContext(between(source, '  function render() {', '    if (!waiting && !readError && !materialProblem) bind(step);') + '\n}', env.ctx);
  return env;
}

function savingHarness() {
  const env = harness(), timers = new Map(); let clock = 0, serial = 0;
  env.ctx.setTimeout = (fn, ms = 0) => { const id = ++serial; timers.set(id, {fn, at: clock + ms}); return id; };
  env.ctx.clearTimeout = id => timers.delete(id);
  vm.runInContext(between(source, '  async function act(', '  // --- helpers') +
    `let pickBranch=null,stageSel=null,homeScroll=null,lastStep=null,filt=null;
    const BRANCHES=[{id:'yeongdo',name:'영도점'},{id:'marine',name:'마린시티점'}],chart=()=>false;` +
    between(source, '  async function chooseRole(', '  // WORKS 프로필 사진') +
    between(source, '  function navigateMenu(', "  $('v1Nav').addEventListener") +
    between(source, '  function navigateBack(', "  $('v1Back').onclick") +
    'h.act=act;h.choose=chooseRole;h.menu=navigateMenu;h.back=navigateBack;', env.ctx);
  env.h.setCloud({...state(), enrolled: true, profile: {branch: 'yeongdo', role: 'staff'}});
  env.advance = async ms => {
    clock += ms;
    for (;;) {
      const due = [...timers].find(([, t]) => t.at <= clock); if (!due) break;
      timers.delete(due[0]); due[1].fn(); await tick();
    }
  };
  return env;
}
const savedHome = (extra = {}) => ({...state(), screen: 'home', enrolled: true, profile: {branch: 'yeongdo', role: 'staff'}, ...extra});

test('same branch and role skip profile writes, while first enrolment and real changes still save', async () => {
  for (const kind of ['unchanged', 'enrol', 'branch', 'role']) {
    const {h, requests, advance} = savingHarness();
    if (kind === 'enrol') h.setCloud(savedHome({enrolled: false}));
    const branch = kind === 'branch' ? 'marine' : 'yeongdo', role = kind === 'role' ? 'learner' : 'staff';
    const choosing = h.choose(role, branch); await tick();
    if (kind === 'unchanged') assert.equal(requests.length, 0);
    else {
      assert.equal(requests.length, 1);
      const payload = JSON.parse(requests[0].options.body);
      assert.equal(payload.action, kind === 'enrol' ? 'config.selfEnrol' : 'profile.set');
      if (kind !== 'enrol') assert.deepEqual(payload.data, {branch, role});
      requests[0].resolve(savedHome({profile: {branch, role}}));
    }
    await choosing; await advance(0); assert.equal(h.view(), 'home');
  }
});

test('save keeps the latest navigation, preserves the POST, and automatically sends only that read', async () => {
  const {h, requests, nodes, advance} = savingHarness();
  const saving = h.act('profile.set', {branch: 'yeongdo', role: 'staff'}); await tick();
  const originalBody = requests[0].options.body;
  await h.open('A'); await h.open('B');
  assert.equal(requests.length, 1); assert.equal(requests[0].options.signal, undefined);
  assert.equal(nodes.get('v1SaveStatus').hidden, false);
  assert.match(nodes.get('v1SaveStatus').textContent, /완료되면 선택한 화면/);
  requests[0].resolve(savedHome()); await saving;
  assert.equal(requests.length, 1); assert.equal(requests[0].options.body, originalBody);
  await advance(0); assert.equal(requests.length, 2); assert.match(requests[1].url, /target=B/);
  requests[1].resolve(detail('B')); await tick(); assert.equal(h.cloud().target, 'B');
  assert.equal(nodes.get('v1SaveStatus').hidden, true);
});

test('queued navigation waits for both profile saving and first enrolment and cannot be overwritten by the branch home reset', async () => {
  const {h, requests, advance} = savingHarness(); h.setCloud(savedHome({enrolled: false}));
  const choosing = h.choose('staff', 'marine'); await tick(); await h.open('A');
  requests[0].resolve(savedHome({enrolled: false, profile: {branch: 'marine', role: 'staff'}})); await tick();
  assert.equal(JSON.parse(requests[1].options.body).action, 'config.selfEnrol');
  await advance(0); assert.equal(requests.length, 2);
  requests[1].resolve(savedHome({profile: {branch: 'marine', role: 'staff'}})); await choosing;
  await advance(0); assert.equal(requests.length, 3); assert.match(requests[2].url, /target=A/);
  requests[2].resolve({...detail('A'), profile: {branch: 'marine', role: 'staff'}}); await tick();
  assert.equal(h.cloud().target, 'A'); assert.equal(h.cloud().profile.branch, 'marine');
});

test('save failure and permission loss discard queued navigation and remove the saving notice', async () => {
  for (const status of [400, 403]) {
    const {h, requests, nodes, advance} = savingHarness();
    const saving = h.act('profile.set', {branch: 'yeongdo', role: 'staff'}); await tick(); h.menu('mine');
    requests[0].resolve({error: '저장 실패', code: status === 403 ? 'permission' : undefined}, status);
    assert.equal(await saving, false); await advance(9000);
    assert.equal(requests.length, 1); assert.equal(nodes.get('v1SaveStatus').hidden, true);
    if (status === 403) assert.equal(h.cloud(), null);
  }
});

test('long saves show a persistent delay notice without retrying or cancelling the request', async () => {
  const {h, requests, nodes, advance} = savingHarness();
  const saving = h.act('profile.set', {branch: 'yeongdo', role: 'staff'}); await tick();
  assert.match(nodes.get('v1SaveStatus').textContent, /^저장 중/);
  await advance(8000); assert.match(nodes.get('v1SaveStatus').textContent, /평소보다 오래/);
  assert.equal(requests.length, 1); assert.equal(requests[0].options.signal, undefined);
  requests[0].resolve(savedHome()); await saving; await advance(0);
  assert.equal(nodes.get('v1SaveStatus').hidden, true);
});

test('menu, back and caller continuations cannot lose the final requested destination', async () => {
  const {h, requests, advance} = savingHarness();
  const saving = h.act('profile.set', {branch: 'yeongdo', role: 'staff'});
  saving.then(() => h.setView('caller-cleanup')); await tick();
  h.back('home'); h.menu('opinions');
  requests[0].resolve(savedHome()); await saving; await advance(0);
  assert.equal(h.view(), 'opinions');
});

test('a new immediate click supersedes the queued timer and queued navigation never crosses an account switch', async () => {
  for (const kind of ['click', 'account']) {
    const {h, requests, advance} = savingHarness();
    const saving = h.act('profile.set', {branch: 'yeongdo', role: 'staff'}); await tick(); await h.open('A');
    requests[0].resolve(savedHome()); await saving;
    if (kind === 'account') h.setCloud(savedHome({user: {id: 'another-user'}}));
    else { h.open('B'); await tick(); }
    await advance(0);
    if (kind === 'account') assert.equal(requests.length, 1);
    else { assert.equal(requests.length, 2); assert.match(requests[1].url, /target=B/); requests[1].resolve(detail('B')); await tick(); }
  }
});

test('previous and next lesson buttons use the real save gate without changing any education records', async () => {
  const {h, requests, ctx, advance} = savingHarness();
  h.setView('step:old');
  const buttons = ['first', 'last'].map(step => ({dataset: {step}}));
  ctx.app = {querySelectorAll: () => buttons}; ctx.unitOf = () => ({stage: {order: 2}});
  vm.runInContext("let returnView='all';" + source.split('\n').find(line => line.includes("app.querySelectorAll('[data-step]').forEach")), ctx);
  const before = JSON.stringify(h.cloud().learner);
  const saving = h.act('feedback.send', {step: 'lesson', text: '의견'}); await tick();
  buttons.forEach(button => button.onclick());
  assert.equal(h.view(), 'step:old'); assert.equal(requests.length, 1);
  requests[0].resolve(savedHome()); await saving; await advance(0);
  assert.equal(h.view(), 'step:last'); assert.equal(requests.length, 1);
  assert.equal(JSON.stringify(h.cloud().learner), before);
});

test('learner loading uses the shared full-screen spinner and restores the screen on success', async () => {
  const {h, requests, nodes, ctx} = loadingScreen();
  const opening = h.open('A'); await tick();
  assert.equal(ctx.document.body.classList.contains('v1-booting'), true);
  assert.equal(nodes.get('v1Loading').hidden, false);
  assert.equal(nodes.get('appShell').attributes['aria-busy'], 'true');
  assert.equal(nodes.get('app').innerHTML, '');
  requests[0].resolve(detail('A')); await opening;
  assert.equal(ctx.document.body.classList.contains('v1-booting'), false);
  assert.equal(nodes.get('v1Loading').hidden, true);
  assert.equal(nodes.get('appShell').attributes['aria-busy'], 'false');
  assert.match(nodes.get('app').innerHTML, /loaded learner/);
  const page = readFileSync(join(__dirname, 'v1.html'), 'utf8');
  assert.match(page, /\.v1-booting #appShell\{visibility:hidden\}/);
  assert.ok(page.indexOf('id="v1Loading"') < page.indexOf('<div id="appShell"'));
});

test('admin and opinion reads use the same spinner without visible loading cards', async () => {
  for (const scope of ['admin', 'opinions']) {
    const {h, requests, nodes, ctx} = loadingScreen();
    h.setView(scope); vm.runInContext('render()', ctx); await tick();
    assert.equal(ctx.document.body.classList.contains('v1-booting'), true);
    assert.equal(nodes.get('app').innerHTML, '');
    requests[0].resolve({...state(), screen: scope}); await tick();
    assert.equal(ctx.document.body.classList.contains('v1-booting'), false);
    assert.match(nodes.get('app').innerHTML, /loaded (admin|opinions)/);
  }
});

test('read failures and permission revocation stop the spinner and expose recovery instead of a blank screen', async () => {
  for (const status of [503, 403]) {
    const {h, requests, nodes, ctx} = loadingScreen();
    const opening = h.open('A'); await tick();
    requests[0].resolve({error: '일시적인 조회 실패', code: status === 403 ? 'permission' : undefined}, status);
    await opening;
    assert.equal(ctx.document.body.classList.contains('v1-booting'), false);
    assert.equal(nodes.get('v1Loading').hidden, true);
    assert.equal(nodes.get('appShell').attributes['aria-busy'], 'false');
    assert.match(nodes.get('app').innerHTML, /일시적인 조회 실패/);
    assert.match(nodes.get('app').innerHTML, status === 403 ? /다시 확인/ : /data-read-retry/);
  }
});

test('a boot failure clears a pending spinner and keeps retry and WORKS login recovery', () => {
  const {nodes, ctx} = loadingScreen();
  vm.runInContext(between(source, '  function bootFailed(', '  setTimeout(() => { const gate =') +
    `setLoading(true);bootFailed('서버 응답 지연');`, ctx);
  assert.equal(ctx.document.body.classList.contains('v1-booting'), false);
  assert.equal(nodes.get('v1Loading').hidden, true);
  assert.match(nodes.get('app').innerHTML, /다시 시도/);
  assert.match(nodes.get('app').innerHTML, /NAVER WORKS로 다시 로그인/);
});

test('rapid learner selections show loading immediately, deduplicate, and ignore late older responses', async () => {
  const {h, requests, renders} = harness();
  const first = h.open('A');
  assert.equal(renders.at(-1).loading, true);
  await h.open('A'); await tick(); assert.equal(requests.length, 1);
  const second = h.open('B'); await tick(); assert.equal(requests.length, 2);
  assert.equal(requests[0].options.signal.aborted, true);
  assert.match(requests[1].url, /target=B&view=learner/);
  requests[1].resolve(detail('B')); await second;
  requests[0].resolve(detail('A')); await first;
  assert.equal(h.cloud().target, 'B'); assert.equal(h.loading(), null);
  assert.deepEqual(plain(h.cloud().educationSummary), state().educationSummary);
});

test('back while a learner is loading restores the list before network and rejects the obsolete response', async () => {
  const {h, requests} = harness(); const loading = h.open('A'); await tick();
  h.home();
  assert.equal(h.view(), 'home'); assert.equal(h.cloud().target, 'self');
  await tick(); assert.equal(requests.length, 2);
  requests[0].resolve(detail('A')); await loading;
  assert.equal(h.cloud().target, 'self'); assert.equal(h.view(), 'home');
  const fresh = state(); fresh.educationSummary[0].done = 3;
  requests[1].resolve(fresh); await tick(); assert.equal(h.cloud().educationSummary[0].done, 3);
});

test('new learner fetch waits for pending saves while the loading view responds immediately', async () => {
  const {h, requests, renders} = harness(); let saved;
  h.queue(new Promise(resolve => saved = resolve));
  const opening = h.open('B'); await tick();
  assert.equal(renders.at(-1).loading, true); assert.equal(requests.length, 0);
  saved(); await tick(); assert.equal(requests.length, 1);
  requests[0].resolve(detail('B')); await opening; assert.equal(h.cloud().target, 'B');
});

test('back during a queued checkbox save keeps the original learner, branch and request body', async () => {
  const {h, requests} = harness(); h.setCloud({...state(), ...detail('A')});
  h.mark({id: 'lesson', keyPoints: [{}, {}]}, 0, true); h.home(); await tick();
  assert.equal(h.cloud().target, 'A');  // 저장이 끝날 때까지 기존 대상을 유지하고, 완료 후 예약 이동한다.
  const post = requests.find(r => r.options.method === 'POST'); assert.ok(post);
  const payload = JSON.parse(post.options.body);
  assert.equal(payload.target, 'A'); assert.equal(payload.data.branch, 'yeongdo'); assert.equal(payload.reply, 'light');
  assert.equal(requests.filter(r => r.options.method === 'GET').length, 0);
  const saved = room('A', 2); saved.records.lesson.teacher[0] = true;
  post.resolve({light: true, target: 'A', learner: saved, rootRevision: 1, stamps: {learner: 'A2'}});
  await h.queueDone(); await new Promise(resolve => setTimeout(resolve, 5)); await tick();
  assert.equal(h.cloud().target, 'self'); assert.equal(h.cloud().learner.records.lesson.teacher[0], false);
  requests.find(r => r.options.method === 'GET').resolve(state()); await tick();
});

test('permission revocation removes cached private views instead of falling back to stale learner data', async () => {
  const {h, requests, nodes} = harness(); const opening = h.open('A'); await tick();
  requests[0].resolve({error: '권한 회수', code: 'permission'}, 403); await opening;
  assert.equal(h.cloud(), null); assert.equal(h.homeCache(), null);
  assert.match(nodes.get('app').innerHTML, /권한 회수/);
  assert.equal(nodes.get('v1Find').hidden, true);
});

test('a canceled older permission failure cannot erase a newer authorized learner screen', async () => {
  const {h, requests} = harness(); const first = h.open('A'); await tick();
  const second = h.open('B'); await tick(); requests[1].resolve(detail('B')); await second;
  requests[0].resolve({error: '이전 대상 권한 회수', code: 'permission'}, 403); await first;
  assert.equal(h.cloud().target, 'B');
});

test('a response from a previous branch cannot replace the currently selected branch', async () => {
  const {h, requests} = harness(); const opening = h.open('A'); await tick();
  h.setCloud({...state(), profile: {branch: 'marine'}}); requests[0].resolve(detail('A')); await opening;
  assert.equal(h.cloud().profile.branch, 'marine'); assert.equal(h.cloud().target, 'self');
});

test('back during deferred admin loading cannot restore its late private payload', async () => {
  const {h, requests} = harness(); h.setView('admin');
  const opening = h.extra('admin'); await tick(); h.home(); await tick();
  requests[0].resolve({...state(), screen: 'admin', sourceLog: ['late admin payload']}); await opening;
  assert.equal(h.view(), 'home'); assert.equal(h.cloud().sourceLog, undefined);
  requests[1].resolve(state()); await tick();
});

test('polling incorporates another staff members latest check without fetching admin payload', async () => {
  const {h, requests} = harness(); h.setCloud({...state(), ...detail('A', 1)});
  h.setView('person');
  const checking = h.poll(); await tick();
  requests[0].resolve({stamps: {root: 'root1', learner: 'A2', all: 'all2'}}); await tick();
  assert.match(requests[1].url, /view=learner/);
  const fresh = detail('A', 2); fresh.learner.records.lesson.teacher[0] = true;
  fresh.learner.records.lesson.teacherName[0] = '다른 교육자'; requests[1].resolve(fresh); await checking;
  assert.equal(h.cloud().learner.records.lesson.teacher[0], true);
  assert.equal(h.cloud().learner.records.lesson.teacherName[0], '다른 교육자');
});

test('account and LMS admin boundaries cannot be crossed by merged screen data', () => {
  const {h} = harness(); const revoked = detail('A'); revoked.lmsAdmin = false; revoked.lmsLevel = null;
  const old = {...state(), sourceLog: ['secret'], feedback: ['secret'], contentRequests: ['secret']};
  const next = h.merge(old, revoked);
  for (const field of ['sourceLog', 'feedback', 'contentRequests']) assert.equal(field in next, false);
  assert.throws(() => h.merge(old, {...revoked, user: {id: 'different'}}), /계정/);
});

test('authenticated status is reused for activation without a second login-status request', async () => {
  let calls = 0;
  const status = {user: {id: 'self'}, csrfToken: 'token', setupRequired: false, works: false};
  const ctx = vm.createContext({location: {protocol: 'https:', hash: ''},
    request: async () => { calls++; return status; }, setCompanies() {}, layout() {},
    renderForm() {}, renderPasswordSetup() {}, renderInvitation() {},
    sessionStorage: {getItem: () => null}, document: {}, window: {},
    fetch: () => { throw Error('duplicate status fetch'); }});
  vm.runInContext(`let waiting,resolveReady,setupRequired=false;const Auth={user:null};const ERPAuth=Auth;
    Auth.sessionStatus=()=>request('/api/auth/status');function activate(r){Auth.user=r.user;resolveReady(r.user);}`, ctx);
  vm.runInContext(between(auth, '  async function checkStatus(', '  function dialog(') +
    between(source, '  async function devAutoLogin()', '  // 같은 자리에서 함께 보는 현장:') +
    'globalThis.ready=()=>devAutoLogin().then(result=>ensureSession(result));', ctx);
  assert.equal((await ctx.ready()).id, 'self'); assert.equal(calls, 1);
});
