"""v1 화면 미리보기 HTML 만들기 — 로그인·VPN 없이, 실제 화면 그대로.

    python3 v1_preview.py            → v1_preview.html + 기존 v1_photos/ 사용 (웹 미리보기)
    python3 v1_preview.py --embed-images → 사진을 포함한 단일 HTML (오프라인용, 큰 파일)

실제 v1.html·v1.js·CSS 를 그대로 쓰고, 서버(/api/onboarding, 로그인)만 브라우저 안의 가짜 서버로 바꾼다.
지점·역할 선택, 체크, 확인 요청, 관리자 확인 완료·재교육까지 서버 배포본과 같게 동작한다.
WORKS 로그인 대신 상단 띠에서 체험 계정(담당자·교육생·신입)을 고른다. 기록은 이 브라우저(localStorage)에만 남고,
탭끼리 공유되어 탭 두 개로 교육생·관리자 화면을 나란히 볼 수 있다. '기록 초기화'로 지운다.

v1_lessons.json 을 고친 뒤 다시 돌리면 바로 반영된다.
"""
import base64
import json
import re
from pathlib import Path

APP = Path(__file__).parent


def inline_file(path):
    return path.read_text(encoding='utf-8') if path.exists() else ''


def main(external_images=True):
    # 서버와 똑같은 내용: 빌드 산출물(v1_content.json) 위에 v1_lessons.json 을 덮는 것은 server.v1_content() 하나로만 한다.
    import server
    import onboarding
    content = server.v1_content()
    from v1_build import branch_contents
    assets = {}
    for _, local in ([] if external_images else branch_contents(content)):
        for ph in local.get('photos', {}).values():
            # 같은 파일은 HTML에 한 번만 저장한다. 확대본은 확대 UI를 열 때에만 img에 연결한다.
            for image in [ph, *ph.get('variants', []), *([ph['zoom']] if ph.get('zoom') else [])]:
                src = image['src']; f = APP / src
                if f.exists() and src not in assets:
                    mime = 'image/webp' if f.suffix == '.webp' else 'image/jpeg'
                    assets[src] = 'data:' + mime + ';base64,' + base64.b64encode(f.read_bytes()).decode()
    page = (APP / 'v1.html').read_text(encoding='utf-8')
    # 외부 파일을 전부 안에 넣는다
    font = APP / 'assets/PretendardVariable.woff2'  # v1.html 의 @font-face 주소를 data URI 로(ERP styles.css 는 v1 에서 쓰지 않는다)
    if font.exists():
        page = page.replace("url('/assets/PretendardVariable.woff2')", "url(data:font/woff2;base64,%s)" % base64.b64encode(font.read_bytes()).decode())
    page = page.replace('<link rel="stylesheet" href="/wds/web/variables.css">', '<style>' + inline_file(APP / 'wds/web/variables.css') + '</style>')
    page = re.sub(r'<link rel="icon"[^>]*>\s*', '', page)
    page = re.sub(r'<link rel="apple-touch-icon"[^>]*>\s*', '', page)
    data = json.dumps(content, ensure_ascii=False).replace('</', '<\\/')
    entries = json.loads((APP / 'source_log.json').read_text(encoding='utf-8')).get('entries', []) if (APP / 'source_log.json').exists() else []
    # 미리보기 전용 예시: 수정 요청 REQ-1 을 반영한 기록(티켓 연결 모습을 보이려고). 실제 source_log.json 에는 없다
    entries = [dict(id='preview-req-1', at='2026-11-04 10:00', approvedBy='이재현', title='[예시] 수정 요청 REQ-1 반영', tickets=['REQ-1'],
                    basis=dict(kind='수정 요청', origin='LMS관리자 › 수정 요청', range='REQ-1'), docs=[], removed=[], rules=[], checks=[], skipped=['미리보기 예시 기록이에요.'],
                    lessons=[dict(no=86, id='stock-ecount', title='재고 전산 처리', changes=[dict(item='교육 제목 (REQ-1)', cite='', asis='재고 전산 처리', tobe='(요청한 TO-BE)', note='예시')])])] + entries
    log = json.dumps(entries, ensure_ascii=False).replace('</', '<\\/')
    moves = json.dumps(onboarding.KP_MOVES, ensure_ascii=False)
    image_data = json.dumps(assets).replace('</', '<\\/')
    image_mock = 'const PHOTO_ASSETS=' + image_data + ';for(const c of [CONTENT,...Object.values(CONTENT.branches||{})])for(const p of Object.values(c.photos||{}))for(const v of [p,...(p.variants||[]),...(p.zoom?[p.zoom]:[])])v.src=PHOTO_ASSETS[v.src]||v.src;'
    mock = MOCK.replace('/*CONTENT*/', 'const CONTENT=' + data + ';const SOURCE_LOG=' + log + ';const KP_MOVES=' + moves + ';' + image_mock)
    page = page.replace('<script src="/auth.js"></script>', '<script>' + mock + '</script>')
    page = page.replace('<script src="/v1.js"></script>', '<script>' + (APP / 'v1.js').read_text(encoding='utf-8').replace('</script', '<\\/script') + '</script>')
    page = page.replace('<body class="auth-pending v1-booting">', '<body class="auth-pending v1-booting">' + BANNER, 1)
    page = page.replace('</head>', '<style>' + BANNER_CSS + '</style></head>', 1)
    (APP / 'v1_preview.html').write_text(page, encoding='utf-8')
    # 11/03 연결도(/v1/graph) 미리보기: 같은 가짜 서버를 넣고 '체험 담당자(admin)'로 연다. 수정 요청은 v1_preview 와 같은 기록(localStorage)에 쌓인다
    g = (APP / 'v1_graph.html').read_text(encoding='utf-8')
    g = g.replace('<link rel="stylesheet" href="/wds/web/variables.css">', '<style>' + inline_file(APP / 'wds/web/variables.css') + '</style>')
    g = re.sub(r'<link rel="icon"[^>]*>\s*', '', g)
    if font.exists():
        g = g.replace("url('/assets/PretendardVariable.woff2')", "url(data:font/woff2;base64,%s)" % base64.b64encode(font.read_bytes()).decode())
    who = "<script>try{sessionStorage.setItem('" + re.search(r"const KEY = '([^']+)'", MOCK).group(1) + "-who','u-staff')}catch(e){}</script>"
    g = g.replace('<script>', who + '<script>' + mock + '</script><script>', 1)
    g = g.replace('href="/v1"', 'href="v1_preview.html"')
    (APP / 'v1_graph_preview.html').write_text(g, encoding='utf-8')
    print('v1_preview.html:', sum(len(u['steps']) for u in content['units']), 'steps —', (APP / 'v1_preview.html').resolve())


BANNER = '<div class="pv-bar">미리보기 · 로그인 계정(WORKS 대신) <span id="pvWho"></span> · 기록은 이 브라우저에만 남아요 <button id="pvReset" type="button">기록 초기화</button></div>'
BANNER_CSS = '.pv-bar{background:#FFF4CC;color:#5A4A00;font:500 12px/1.4 -apple-system,sans-serif;padding:6px 12px;text-align:center;position:relative;z-index:1000}.pv-bar button.on{background:#5A4A00;color:#fff;border-color:#5A4A00}.pv-bar button{margin-left:8px;font:inherit;border:1px solid #C9B86A;background:#fff;border-radius:6px;padding:1px 8px;cursor:pointer}'

MOCK = r'''
/*CONTENT*/
// ---- 브라우저 안의 가짜 서버: onboarding.py 의 v1 관련 동작만 흉내 낸다 ----
(function(){
  const today = () => new Date().toISOString().slice(0, 10);
  const plus = (d, n) => { const x = new Date(d + 'T00:00:00Z'); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); };
  const COURSES = {oncheon: CONTENT, ...(CONTENT.branches || {})};
  const STEPS = {}; for (const c of Object.values(COURSES)) for (const u of c.units) for (const s of u.steps) STEPS[s.id] = s;
  for (const c of Object.values(COURSES)) Object.assign(STEPS, c.retiredSteps || {});
  const branchOf = id => COURSES[(state.profiles?.[id] || {}).branch] ? state.profiles[id].branch : 'oncheon';
  const courseIds = id => COURSES[branchOf(id)].units.flatMap(u => u.steps.map(s => s.id));
  const ALL_IDS = new Set(Object.values(COURSES).flatMap(c => c.units.flatMap(u => u.steps.map(s => s.id))));
  // 11/26 나의 교육생(지점별) = 내가 지금 체크해 둔 교육을 어느 지점 LMS 에서 했는지(서버 trained_in 과 같게)
  const trainedIn = (id, recs, uid) => { const out = new Set(), fb = branchOf(id);
    for (const x of Object.values(recs)) { (x.teacherBy || []).forEach((w, k) => { if (w === uid) out.add((x.teacherBranch || [])[k] || fb); });
      if (x.status === 'done' && x.completedBy === uid) out.add(x.completedBranch || fb); }
    return [...out].sort(); };
  // 체크 = 교육 내용 항목(없으면 체크 목록) — onboarding.STEPS 와 같은 규칙
  const N = s => (s.keyPoints && s.keyPoints.length ? s.keyPoints : s.checks).map(() => null);
  // >>> preview-kp-moves
  function fitMovedChecks(room) {
    let changed = false;
    for (const [id, first] of Object.entries(typeof KP_MOVES === 'undefined' ? {} : KP_MOVES)) {
      for (const [marker, oldCount, order, split] of [first, ...(first[3]?.next || [])]) {
        for (const [added, n] of Object.entries(split?.addedSteps || {})) {
          if (!room.records || room.records[added]) continue;
          const empty = () => Array(n).fill(null);
          room.records[added] = {status: 'ready', self: Array(n).fill(false), teacher: Array(n).fill(false),
            selfAt: empty(), teacherAt: empty(), teacherBy: empty(), teacherName: empty(), start: null, done: null,
            request: null, attempt: 1, memo: '', feedback: '', history: [], checkBasis: split.checkBasis};
          changed = true;
        }
        const r = room.records?.[id];
        if (!r || (r.kpMoves || []).includes(marker)) continue;
        if ((r.teacher || []).length === oldCount || split?.archiveAnyLength) {
          if (split) {
            const previous = JSON.parse(JSON.stringify(r)); delete previous.history;
            Object.assign(previous, {checkTexts: [...split.previousChecks], splitMigration: marker, splitAt: new Date().toISOString()});
            if (split.previousTitle) previous.lessonTitle = split.previousTitle;
            if (split.previousSources) previous.sourceSnapshot = JSON.parse(JSON.stringify(split.previousSources));
            r.history = [...(r.history || []), previous];
            for (const [target, indices] of Object.entries(split.transferSteps || {})) {
              if (room.records[target]) continue;
              const n = indices.length, empty = () => Array(n).fill(null);
              const dest = {status:'ready',self:Array(n).fill(false),teacher:Array(n).fill(false),selfAt:empty(),teacherAt:empty(),
                start:null,done:null,request:null,attempt:1,memo:'',feedback:'',history:[JSON.parse(JSON.stringify(previous))],checkBasis:split.checkBasis,kpMoves:[marker]};
              for (const key of ['self','teacher','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen', ...(split.checkMetadata || [])])
                if (Array.isArray(r[key]) && r[key].length === oldCount) dest[key] = indices.map(i => r[key][i]);
              for (const key of ['status','start','done','request','attempt','lessonVersion','completedBy','completedByName','trainedBy','memo','feedback', ...(split.completionMetadata || [])])
                if (key in r) dest[key] = JSON.parse(JSON.stringify(r[key]));
              room.records[target] = dest;
            }
          }
          for (const key of ['self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen', ...(split?.checkMetadata || [])]) {
            if (!Array.isArray(r[key]) || (r[key].length !== oldCount && !split?.archiveAnyLength)) continue;
            const empty = key === 'teacher' ? !split && r.status === 'done' : key === 'self' ? false : null;
            r[key] = order.map(i => i === null || i >= r[key].length ? empty : r[key][i]);
          }
          if (split) {
            r.checkBasis = split.checkBasis;
            for (const [position, [source, index]] of Object.entries(split.mergeChecks || {})) {
              const prior = room.records[source]; if (!prior || prior.checkBasis !== split.checkBasis) continue;
              for (const key of ['self','teacher','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen']) {
                if (!Array.isArray(prior[key]) || index >= prior[key].length) continue;
                if (!r[key]) r[key] = Array(order.length).fill(['self','teacher'].includes(key) ? false : null);
                r[key][Number(position)] = prior[key][index];
              }
            }
            if (['done', 'review'].includes(r.status) && !split.preserveCompletion) {
              Object.assign(r, {status: 'practice', done: null, request: null});
              for (const key of ['completedBy', 'completedByName', 'trainedBy', ...(split.completionMetadata || [])]) delete r[key];
            }
            if (split.mergeChecks && r.status === 'ready' && r.teacher?.some(Boolean)) r.status = 'practice';
          }
        }
        r.kpMoves = [...(r.kpMoves || []), marker];
        changed = true;
      }
    }
    return changed;
  }
  // <<< preview-kp-moves
  const ACCOUNTS = [
    {id: 'u-staff', name: '체험 담당자', email: 'staff@local.test', role: 'admin'},
    {id: 'u-learner', name: '체험 교육생', email: 'learner@local.test', role: 'member'},
    {id: 'u-newbie', name: '체험 신입', email: 'newbie@local.test', role: 'member'}];
  // 미리보기용 입사일(WORKS hiredDate 대신). 체험 신입은 비어 있음 → N/A
  const HIRED = {'u-staff': '2024-08-31', 'u-learner': '2026-09-15'};
  const target6 = h => { if (!h) return null; const [y, m, d] = h.split('-').map(Number); const t = m - 1 + 6, Y = y + Math.floor(t / 12), M = t % 12;
    const last = new Date(Date.UTC(Y, M + 1, 0)).getUTCDate(); return `${Y}-${String(M + 1).padStart(2, '0')}-${String(Math.min(d, last)).padStart(2, '0')}`; };
  const dates = id => ({hiredDate: HIRED[id] || null, targetDate: target6(HIRED[id])});
  // 미리보기용 직책·부서(WORKS positionName·orgUnitName 대신). 체험 신입은 부서를 못 읽은 경우 → '부서 미확인'
  const POSITION = {'u-staff': '매니저', 'u-learner': '사원', 'u-newbie': '사원'};
  const ORG = {'u-staff': '온천본점', 'u-learner': '온천본점'};
  // 미리보기용 주소록(WORKS 부서·구성원 대신). 체험 미접속 구성원은 교육을 시작하지 않은 사람
  const UNITS = [['exec', '임원실', null], ['brand', '브랜드전략사업부', null], ['brand-plan', '브랜드기획팀', 'brand'], ['ecom', '이커머스파트', 'brand-plan'],
    ['store', '매장사업부', null], ['bakery', '베이커리팀', 'store'], ['oncheon', '온천본점', 'store'], ['marine', '마린점', 'store'], ['yeongdo', '영도점', 'store'],
    ['bean', '생두사업부', null], ['tech', '기술부', null], ['qa', '품질개발팀', 'tech'], ['ops', '경영지원실', null]].map(([id, name, parent], order) => ({id, name, parent, order}));
  const UNIT_OF = {'u-staff': 'oncheon', 'u-learner': 'oncheon'};
  const OFFLINE = [['체험 바리스타', 'oncheon', '사원'], ['가나 바리스타', 'oncheon', '사원'], ['체험 점장', 'oncheon', '점장'], ['체험 매니저', 'oncheon', '매니저'], ['체험 부점장', 'oncheon', '부점장'], ['체험 베이커', 'bakery', '사원'], ['체험 마린', 'marine', '매니저'], ['체험 본부장', 'store', '본부장']];
  const SEED = ['staff@local.test'];  // 미리보기의 기본 LMS관리자
  // 미리보기 전용 주소록(WORKS 대신). 실제 서비스는 /api/works/members 가 NAVER WORKS 주소록을 검색한다(admin 만)
  const DIRECTORY = [
    {id: 'w-staff', name: '체험 담당자', email: 'staff@local.test', org: '바리스타팀 · 메인바리스타'},
    {id: 'w-manager', name: '체험 매니저', email: 'manager@local.test', org: '바리스타팀 · 매니저'},
    {id: 'w-store', name: '체험 점장', email: 'store@local.test', org: '온천 본점 · 점장'},
    {id: 'w-newbie', name: '체험 신입', email: 'newbie@local.test', org: '바리스타팀'}];
  const KEY = 'momos-v1-preview-25';
  function blank(join) {
    const records = {};
    for (const [id, s] of Object.entries(STEPS)) records[id] = {status: 'ready', self: N(s).map(() => false), teacher: N(s).map(() => false),
      selfAt: N(s), teacherAt: N(s), teacherBy: N(s), teacherName: N(s), start: null, done: null, request: null, attempt: 1, memo: '', feedback: '', history: []};
    for (const [id, move] of Object.entries(typeof KP_MOVES === 'undefined' ? {} : KP_MOVES)) {
      if (records[id]) {
        const markers = [move, ...(move[3]?.next || [])].filter(m => m[3]?.markNew).map(m => m[0]);
        if (markers.length) records[id].kpMoves = markers;
      }
    }
    return {revision: 0, join, startDate: join, records};
  }
  function fresh() {
    const st = {rootRevision: 0, learners: {}, rooms: {}, profiles: {}, lmsAdmins: [], feedback: [], contentRequestSeq: 100,
      // 미리보기 전용 예시 티켓 2건: REQ-1 은 반영 기록 쪽 tickets 로 이어짐, REQ-2 는 화면에서 반영 기록을 골라 이어 볼 수 있다
      contentRequests: [
        {id: 'demo-1', no: 'REQ-1', at: '2026-11-03T10:00:00', user: 'u-staff', name: '체험 담당자', email: 'staff@local.test', target: {kind: 'item', id: 'stock-ecount', title: '6단계 에스프레소 › 6.9 재고 전산 처리 › 86. 재고 전산 처리'}, type: '문구 수정', field: '교육 제목', asis: '재고 전산 처리', tobe: '(예시)', note: '', status: '반영됨', assignee: '체험 담당자', commit: 'abc1234', history: [{at: '2026-11-03T10:00:00', by: '체험 담당자', status: '진행중'}, {at: '2026-11-04T10:00:00', by: '체험 담당자', status: '반영됨', commit: 'abc1234'}]},
        // 11/16 원본 변경 확인이 만든 티켓 예시(드라이브 원본이 바뀜 — '과탄산소다'→'구연산'은 미리보기용 가정)
        {id: 'demo-2', no: 'REQ-2', at: '2026-11-16T09:31:00', user: 'system', name: '체험 담당자', email: '', target: {kind: 'doc', id: '주간-위생-업무', title: 'ST-002_온천본점 › 업무문서 › 근무조별 운영 › 주간 위생 업무'}, type: '원본 문서 변경 확인', field: '새 판', asis: "기준 파일: ST-002_온천본점/업무문서/근무조별 운영/주간_위생_업무_SOP_261020.docx", tobe: "지금 드라이브: ST-002_온천본점/업무문서/근무조별 운영/주간_위생_업무_SOP_261116.docx — 새 판\n교육이 인용한 절 2곳 바뀜: 5.2 월요일 업무, 5.2 월요일 업무\n영향받는 교육: 28. 재고조사·수량 인계·파손 기록, 30. 월요일 주간위생업무", note: '원본 변경 확인이 자동으로 만든 요청', status: '진행중', history: [{at: '2026-11-16T09:31:00', by: '체험 담당자', status: '진행중'}], drive: {"docId": "주간-위생-업무", "version": "3d0af93f201ed3cf6978a853c6c6468272872d0f", "status": "새 판", "sha1": "3d0af93f201ed3cf6978a853c6c6468272872d0f", "title": "주간 위생 업무", "folder": "ST-002_온천본점/업무문서/근무조별 운영", "file": "주간_위생_업무_SOP_261020.docx", "path": "ST-002_온천본점/업무문서/근무조별 운영/주간_위생_업무_SOP_261116.docx", "modified": "2026-11-16T00:30:00Z", "error": null, "cited": [{"key": "주간-위생-업무|5.2", "no": "5.2", "title": "월요일 업무", "part": "", "asis": "월요일 업무\n업무 항목 | 수행 방법\n2층 원두방 냉장고 청소 | 2층 직원실 원두방 재료 냉장고 청소 및 물통 비우기\n에스프레소 머신 위 청소 | 머신 위 컵을 트레이로 전부 치운 뒤 갈색 행주에 크린콜을 뿌려 닦는다\n싱크대 과탄산 청소 | 얼음 피쳐에 과탄산소다 정수컵 반 컵을 붓고 뜨거운 물로 녹인 뒤 싱크대에 붓는다\n바 냉장고 내부 청소 | 물품을 전부 빼서 내부·문·손잡이를 갈색 행주에 크린콜을 뿌려 닦는다\n재고조사 (MD6 · 09:00~18:00) | 상품용 원두·음료용 원두 수량 파악 후 이카운트 근무자에게 전달 (웍스 공유)\n커트러리 기름 자국제거, 재고조사 | 커트러리 기름때를 제거하고 커트러리 수량체크합니다.", "tobe": "월요일 업무\n업무 항목 | 수행 방법\n2층 원두방 냉장고 청소 | 2층 직원실 원두방 재료 냉장고 청소 및 물통 비우기\n에스프레소 머신 위 청소 | 머신 위 컵을 트레이로 전부 치운 뒤 갈색 행주에 크린콜을 뿌려 닦는다\n싱크대 과탄산 청소 | 얼음 피쳐에 구연산 정수컵 반 컵을 붓고 뜨거운 물로 녹인 뒤 싱크대에 붓는다\n바 냉장고 내부 청소 | 물품을 전부 빼서 내부·문·손잡이를 갈색 행주에 크린콜을 뿌려 닦는다\n재고조사 (MD6 · 09:00~18:00) | 상품용 원두·음료용 원두 수량 파악 후 이카운트 근무자에게 전달 (웍스 공유)\n커트러리 기름 자국제거, 재고조사 | 커트러리 기름때를 제거하고 커트러리 수량체크합니다.", "missing": false, "note": "", "lessons": [{"no": 28, "id": "stock-count", "title": "재고조사·수량 인계·파손 기록", "part": "kp", "index": 1}]}, {"key": "주간-위생-업무|5.2#r3", "no": "5.2", "title": "월요일 업무", "part": "3행", "asis": "월요일 업무\n[3행]\n업무 항목 | 수행 방법\n싱크대 과탄산 청소 | 얼음 피쳐에 과탄산소다 정수컵 반 컵을 붓고 뜨거운 물로 녹인 뒤 싱크대에 붓는다", "tobe": "월요일 업무\n[3행]\n업무 항목 | 수행 방법\n싱크대 과탄산 청소 | 얼음 피쳐에 구연산 정수컵 반 컵을 붓고 뜨거운 물로 녹인 뒤 싱크대에 붓는다", "missing": false, "note": "", "lessons": [{"no": 30, "id": "floor-weekly", "title": "월요일 주간위생업무", "part": "kp", "index": 2}]}], "other": [], "added": [], "removed": [], "checkedAt": "2026-11-16T00:31:00+00:00"}},
        // 11/10 교육 문구 직접 수정 예시(검토 중): 얼그레이티 교육 내용 1 에 '반영 대기 · REQ-100'
        {"id": "demo-3", "no": "REQ-100", "at": "2026-11-10T09:30:00", "user": "u-staff", "name": "체험 담당자", "email": "staff@local.test", "target": {"kind": "item", "id": "materials-product-5", "title": "얼그레이티 냉침·거르기 제조 연습"}, "type": "문구 수정", "field": "교육 내용 1", "asis": "상미기한 제조일+2일(냉장), 매일 4~6통 유지(메인 바리스타 확인). 배합: 얼그레이티 15.5g(소수점까지 정확히) · 물 1,550g.", "tobe": "상미기한 제조일+2일(냉장), 매일 4~6통 유지(남은 양은 메인 바리스타가 확인). 배합: 얼그레이티 15.5g(소수점까지 정확히) · 물 1,550g.", "note": "(예시) 누가 확인하는지 더 분명하게", "status": "진행중", "history": [{"at": "2026-11-10T09:30:00", "by": "체험 담당자", "status": "진행중"}], "edit": {"part": "kp", "index": 0, "kind": "단순 수정", "suggest": "단순 수정"}}]};
    // 11/06 미리보기 예시 의견: 체험 교육생이 보낸 의견 4건 · 관리자 댓글이 알림으로 간다(40일 전 댓글은 30일이 지나 알림에 안 보임)
    const ago = (days, h = 10) => new Date(Date.now() - days * 864e5 - h * 36e5).toISOString();
    const cm = (id, days, text) => ({id, at: ago(days), user: 'u-staff', name: '체험 담당자', text, notifyAuthor: true});
    const fb = (id, days, step, text, comments, tickets, done) => ({id, at: ago(days), user: 'u-learner', name: '체험 교육생', email: 'learner@local.test', step, text, mentee: 'u-learner', menteeName: '체험 교육생', comments, ...(tickets ? {tickets} : {}), ...(done ? {answered: {at: ago(done), user: 'u-staff', name: '체험 담당자'}} : {})});
    st.feedback = [
      fb('fb-demo-old', 45, 'welcome-hygiene', '(예시) 위생 교육 사진이 흐려요.', [cm('c-old', 40, '(예시) 사진을 새로 바꿨어요.')], null, 40),
      fb('fb-demo-q', 6, 'welcome-tasting', '(예시) 시음은 매일 하나요?', [cm('c-qa', 5, '(예시) 입사 첫날 한 번 하고, 새 메뉴가 나오면 다시 해요.')], null, 5),
      fb('fb-demo-1', 3, 'space-walk', '(예시) 3동 화장실 위치가 교육에 없어요.', [cm('c-1a', 2, '(예시) 매장 공간 안내 새 판에 맞춰 고칠게요.'), cm('c-1b', 0, '(예시) 3번 교육 내용 2에 3동 여자·남자화장실을 넣었어요. 교육 내용 2를 펼쳐 보세요.')], ['REQ-2']),
      fb('fb-demo-2', 1, 'stock-order', '(예시) 발주 예시가 너무 길어요.', [cm('c-2a', 1, '(예시) 원본 문서 기준이라 그대로 둘게요. 대신 본문 펼치기에서 표를 함께 보여 드려요.')]),
      fb('fb-demo-3', 0.04, 'menu-coffee', '(예시) 라떼 계량표를 따로 보고 싶어요.', [])];
    st.learners['u-learner'] = {join: plus(today(), -4), startDate: plus(today(), -4), trainer: null, assessor: null};
    st.rooms['u-learner'] = blank(plus(today(), -4));
    return st;
  }
  // 기록은 탭끼리 공유(localStorage) — 탭 두 개로 교육생·관리자를 나란히 볼 수 있다. 로그인한 계정은 탭마다(sessionStorage).
  const load = () => { let st; try { st = JSON.parse(localStorage.getItem(KEY)); } catch (e) {} return st && st.rooms ? st : fresh(); };
  let state = load();
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} };
  if (Object.values(state.rooms).map(fitMovedChecks).some(Boolean)) save();
  // 다른 지점 교육을 추가해도 기존 체크·완료는 그대로 두고 없는 교육만 빈 기록으로 더한다.
  for (const room of Object.values(state.rooms)) {
    const empty = blank(room.join || today());
    for (const [id, record] of Object.entries(empty.records)) if (!room.records[id]) room.records[id] = record;
  }
  let current = 'u-learner'; try { current = sessionStorage.getItem(KEY + '-who') || current; } catch (e) {}
  const setCurrent = id => { current = id; try { sessionStorage.setItem(KEY + '-who', id); } catch (e) {} };
  const user = () => ACCOUNTS.find(a => a.id === current);
  function feedbackNotices(u) {
    // onboarding.notices 와 같은 규칙: 내가 보낸 의견에 달린 관리자 댓글
    const reads = (state.noticeReads || {})[u.id] || [], out = [];
    for (const f of state.feedback || []) {
      if (f.user !== u.id) continue;
      for (const c of f.comments || []) if (c.text && !c.auto && (c.notifyAuthor || c.status)) { const id = 'opinion-reply:' + f.id + ':' + c.id;
        out.push({id, title: '보내주신 의견에 댓글이 달렸습니다.', detail: (STEPS[f.step] || {}).title || '교육 항목', date: c.at, kind: 'feedback.reply', by: c.name || '', text: c.text, feedback: f.id, comment: c.id, step: f.step, read: reads.includes(id)}); }
    }
    return out.sort((a, b) => b.date.localeCompare(a.date) || b.id.localeCompare(a.id)).slice(0, 200);
  }
  const levels = () => { const m = {}; for (const x of state.lmsAdmins || []) if (x && x.email && x.level === 'admin') m[x.email] = 'admin'; for (const e of SEED) m[e] = 'admin'; return m; };
  const levelOf = u => levels()[u.email] || null;
  const isLms = u => Boolean(levelOf(u));  // onboarding.lms_staff: 지정된 이메일(admin)만 LMS관리자
  function roles(u, target) {  // 11/02: 모든 직원이 다른 사람 교육을 보고 체크(본인 제외)
    const entry = state.learners[target]; const own = u.id === target && !!entry; const staff = true;
    return {own, trainer: !!entry && !own && staff, assessor: !!entry && !own && staff, admin: false};
  }
  function context(u, target) {
    target = target || u.id;
    const p = roles(u, target);
    if (!(target === u.id || p.trainer)) throw {status: 403, error: '본인 또는 배정된 교육생의 기록만 열 수 있습니다.'};
    const entry = state.learners[target];
    const learner = entry ? state.rooms[target] : blank(today());
    const roster = Object.entries(state.learners).filter(([i]) => i === u.id || roles(u, i).trainer)
      .map(([i, x]) => ({id: i, branch: branchOf(i), name: ACCOUNTS.find(a => a.id === i)?.name || i, join: x.join, startDate: x.startDate}));
    if (!roster.some(r => r.id === u.id)) roster.unshift({id: u.id, name: u.name, join: null, startDate: null});
    const nameOf = id => ACCOUNTS.find(a => a.id === id)?.name || id;
    const mentorsOf = id => { const out = new Map(), take = x => { (x.teacherBy || []).forEach((w, k) => { if (w && !out.has(w)) out.set(w, (x.teacherName || [])[k] || nameOf(w)); }); if (x.completedBy && !out.has(x.completedBy)) out.set(x.completedBy, x.completedByName || nameOf(x.completedBy)); };
      const room = state.rooms[id]; if (room) Object.values(room.records).forEach(x => { take(x); (x.history || []).forEach(h => h && take(h)); }); return [...out.values()]; };
    const educationSummary = roster.filter(r => state.learners[r.id]).map(r => { const recs = state.rooms[r.id].records;
      const states = {}; for (const [k, x] of Object.entries(recs)) if (x.status !== 'ready') states[k] = x.status;
      const ever = Object.values(recs).some(x => (x.teacherBy || []).includes(u.id) || (x.status === 'done' && x.completedBy === u.id));  // 지금 체크·완료한 것만(체크를 풀면 빠진다)
      return {...r, branch: branchOf(r.id), trainedIn: r.id !== u.id ? trainedIn(r.id, recs, u.id) : [], ...dates(r.id), org: ORG[r.id] || null, position: POSITION[r.id] || null, states, trainedByMe: r.id !== u.id && ever}; });
    const lms = isLms(u);
    return {educationSummary, user: {id: u.id, name: u.name, email: u.email}, profile: (state.profiles || {})[u.id] || null, targetBranch: branchOf(target), target, name: ACCOUNTS.find(a => a.id === target)?.name || target, permissions: p,
      workspaceRoles: {admin: false, staff: lms, learner: !!state.learners[u.id]}, roster, myDates: dates(u.id), profileMissing: false, orgChart: {units: UNITS, positions: ['대표이사', '공동대표', '이사', '실장', '팀장', '부팀장', '점장', '부점장', '매니저', '사원'], mine: UNIT_OF[u.id] || null, members: ACCOUNTS.map(a => ({id: state.learners[a.id] ? a.id : null, name: a.name, position: POSITION[a.id] || null, org: UNIT_OF[a.id] || null})).concat(OFFLINE.map(([name, org, position]) => ({id: null, name, org, position})))}, lmsAdmin: lms, lmsLevel: levelOf(u),
      ...(lms ? {ticketSeen: (state.ticketSeen || {})[u.id] || {}, ticketSeenSince: '2026-11-16', contentRequests: (state.contentRequests || []).slice().reverse(), sourceLog: SOURCE_LOG, lmsAdmins: Object.entries(levels()).map(([e, l]) => ({email: e, name: (ACCOUNTS.find(x => x.email === e) || DIRECTORY.find(x => x.email === e) || {}).name || '', level: l, seed: SEED.includes(e)})).sort((a, b) => (a.name || '~').localeCompare(b.name || '~', 'ko') || a.email.localeCompare(b.email)), feedback: (state.feedback || []).slice().reverse().map(f => { const m = 'mentee' in f ? f.mentee : f.user; return {...f, answer: f.answered ? '완료' : '답변중', answeredAt: (f.answered || {}).at || '', mentee: m, menteeName: m ? (f.menteeName || nameOf(m)) : '', mentors: m ? mentorsOf(m) : []}; })} : {}),
      myFeedback: (state.feedback || []).filter(f => f.user === u.id).slice().reverse().map(f => ({...Object.fromEntries(['id', 'at', 'user', 'name', 'step', 'text'].filter(k => k in f).map(k => [k, JSON.parse(JSON.stringify(f[k]))])),
        answer: f.answered ? '완료' : '답변중', comments: (f.comments || []).filter(c => c.text && !c.auto).map(c => ({...c})), stepTitle: (STEPS[f.step] || {}).title || ''})),
      notifications: feedbackNotices(u),
      enrolled: !!entry, scheduled: !!(learner && learner.startDate), today: today(), rootRevision: state.rootRevision, learner: JSON.parse(JSON.stringify(learner))};
  }
  function update(u, v) {
    const target = v.target || u.id, p = roles(u, target), d = v.data || {};
    if (v.action === 'notification.ticket') {  // 11/16 티켓을 열면 빨간 점 끄기(onboarding 'notification.ticket')
      const r = (state.contentRequests || []).find(x => x.id === d.id); if (!r) throw {status: 400, error: '수정 요청을 찾지 못했어요.'};
      ((state.ticketSeen = state.ticketSeen || {})[u.id] = state.ticketSeen[u.id] || {})[r.id] = 'v1'; save(); return context(u, target);
    }
    if (v.action === 'notification.read') {
      const visible = new Set(feedbackNotices(u).map(n => n.id));
      if (!Array.isArray(d.ids) || d.ids.length > 200 || d.ids.some(id => !visible.has(id))) throw {status: 403, error: '본인에게 보이는 알림만 읽음 처리할 수 있습니다.'};
      const reads = state.noticeReads = state.noticeReads || {};
      reads[u.id] = [...new Set((reads[u.id] || []).concat(d.ids))]; save(); return context(u, target);
    }
    if (v.action === 'profile.set') {
      if (target !== u.id) throw {status: 403, error: '본인의 지점·역할만 바꿀 수 있습니다.'};
      if (!COURSES[d.branch]) throw {status: 400, error: '교육 과정이 있는 지점을 선택해 주세요.'};
      if (d.role === 'staff' && !isLms(u)) throw {status: 403, error: '관리자는 LMS관리자로 지정된 구성원만 선택할 수 있습니다.'};
      (state.profiles = state.profiles || {})[u.id] = {branch: d.branch, role: d.role, at: new Date().toISOString()}; state.rootRevision++;
      save(); return context(u, target);
    }
    if (v.action === 'config.selfEnrol') {
      if (!state.learners[u.id]) { const t = today(); state.learners[u.id] = {join: t, startDate: t, trainer: null, assessor: null}; state.rooms[u.id] = blank(t); state.rootRevision++; }
      save(); return context(u, target);
    }
    if (v.action === 'lms.admin') {
      if (levelOf(u) !== 'admin') throw {status: 403, error: 'LMS관리자 권한은 admin 만 바꿀 수 있습니다.'};
      const email = String(d.email || '').trim().toLowerCase(); if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) throw {status: 400, error: '이메일 주소를 확인해 주세요.'};
      if (SEED.includes(email) || email === u.email) throw {status: 400, error: '기본 admin 과 본인의 권한은 바꿀 수 없어요.'};
      state.lmsAdmins = (state.lmsAdmins || []).filter(x => x.email !== email).concat(d.level === 'admin' ? [{email, level: 'admin'}] : []); state.rootRevision++; save(); return context(u, target);
    }
    if (v.action === 'content.log') {
      if (levelOf(u) !== 'admin') throw {status: 403, error: '반영 기록 연결은 LMS관리자 admin 만 할 수 있어요.'};
      const r = (state.contentRequests || []).find(x => x.id === d.id); if (!r) throw {status: 400, error: '수정 요청을 찾지 못했어요.'};
      if (d.on && !SOURCE_LOG.some(e => e.id === d.log)) throw {status: 400, error: '반영 기록을 찾지 못했어요.'};
      r.logs = (r.logs || []).filter(x => x !== d.log).concat(d.on ? [d.log] : []); state.rootRevision++; save(); return context(u, target);
    }
    if (v.action === 'content.reply') {
      if (levelOf(u) !== 'admin') throw {status: 403, error: '처리 메모는 LMS관리자 admin 만 고칠 수 있어요.'};
      const r = (state.contentRequests || []).find(x => x.id === d.id); if (!r) throw {status: 400, error: '수정 요청을 찾지 못했어요.'};
      const text = String(d.text || '').trim(), old = r.reply || '';
      if (!old && !text) throw {status: 400, error: '지울 처리 메모가 없어요.'};
      (r.history || []).forEach(h => { if (old && h.note === old) delete h.note; });
      if (text) r.reply = text; else delete r.reply;
      r.history = (r.history || []).concat([{at: new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 19), by: u.name, status: r.status, edit: '처리 메모 ' + (text ? '수정' : '삭제')}]);
      state.rootRevision++; save(); return context(u, target);
    }
    if (v.action === 'content.request' || v.action === 'content.status' || v.action === 'content.delete') {  // 11/03 수정 요청(onboarding.content_request/status 와 같은 규칙)
      if (levelOf(u) !== 'admin') throw {status: 403, error: '수정 요청은 LMS관리자 admin 만 보낼 수 있어요.'};
      const at = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 19) + '+09:00', list = state.contentRequests = state.contentRequests || [];
      if (v.action === 'content.request') {
        if (!String(d.tobe || '').trim()) throw {status: 400, error: '바꿀 내용을 적어 주세요.'};
        // 11/10 문구 수정(edit) = 반영 대기: 서버는 content_edit.py 로 다시 검사한다. 미리보기는 같은 줄 중복·수정 이유만 본다
        if (d.edit) {
          if (!String(d.note || '').trim()) throw {status: 400, error: '수정 사유를 적어 주세요.'};
          const busy = list.find(x => x.status === '진행중' && x.edit && x.target.id === d.target.id && x.edit.part === d.edit.part && (x.edit.index ?? null) === (d.edit.index ?? null));
          if (busy) throw {status: 400, error: `이 줄은 ${busy.no} 로 이미 반영 대기 중이에요. 배포 뒤 다시 고쳐 주세요.`};
        }
        state.contentRequestSeq = (state.contentRequestSeq || 0) + 1;
        const suggest = d.edit && d.edit.kind;
        list.push({id: String(Date.now()), no: 'REQ-' + state.contentRequestSeq, at, user: u.id, name: u.name, email: u.email, target: d.target, type: d.type, field: d.field || '', asis: d.asis || '', tobe: d.tobe, note: d.note || '', status: '진행중', history: [{at, by: u.name, status: '진행중'}],
          ...(d.edit ? {edit: {part: d.edit.part, index: d.edit.index, kind: d.edit.kind, suggest}} : {})});
      } else if (v.action === 'content.delete') {
        const r = list.find(x => x.id === d.id); if (!r || r.status !== '반려') throw {status: 400, error: '반려한 요청만 지울 수 있어요.'};
        state.contentRequests = list.filter(x => x.id !== d.id);
      } else {
        const r = list.find(x => x.id === d.id); if (!r) throw {status: 400, error: '수정 요청을 찾지 못했어요.'};
        if (d.status === '반려' && !d.note) throw {status: 400, error: '반려 사유를 적어 주세요.'};
        if (d.commit && !/^[0-9a-f]{7,40}$/.test(d.commit)) throw {status: 400, error: '커밋 번호(7자리 이상)를 확인해 주세요.'};
        r.status = d.status; if ((d.status === '진행중' || d.status === '반영됨') && !r.assignee) r.assignee = u.name; if (d.log) r.logs = (r.logs || []).filter(x => x !== d.log).concat([d.log]); if (d.note) r.reply = d.note; if (d.commit) r.commit = d.commit;
        r.history = (r.history || []).concat([{at, by: u.name, status: d.status, ...(d.note ? {note: d.note} : {}), ...(d.commit ? {commit: d.commit} : {})}]);
      }
      state.rootRevision++; save(); return context(u, target);
    }
    if (['feedback.comment', 'feedback.link', 'feedback.answer'].includes(v.action)) {  // 의견 처리(admin): 댓글 · 수정 요청 티켓 연결(의견에는 상태가 없다)
      if (levelOf(u) !== 'admin') throw {status: 403, error: '보낸 의견 관리는 LMS관리자 admin 만 할 수 있어요.'};
      const f = (state.feedback || []).find(x => x.id === d.id); if (!f) throw {status: 400, error: '의견을 찾지 못했어요.'};
      if (v.action === 'feedback.comment') { const text = String(d.text || '').trim(); if (!text) throw {status: 400, error: '댓글을 적어 주세요.'};
        f.comments = (f.comments || []).concat([{id: crypto.randomUUID(), at: new Date().toISOString(), user: u.id, name: u.name, text, notifyAuthor: true}]); }
      else if (v.action === 'feedback.answer') { if (typeof d.on !== 'boolean') throw {status: 400, error: '답변 상태를 확인해 주세요.'};
        if (d.on && !f.answered) f.answered = {at: new Date().toISOString(), user: u.id, name: u.name}; else if (!d.on) delete f.answered; }
      else { if (d.on && !(state.contentRequests || []).some(x => x.no === d.ticket)) throw {status: 400, error: d.ticket + ' 티켓을 찾지 못했어요.'};
        f.tickets = (f.tickets || []).filter(k => k !== d.ticket).concat(d.on ? [d.ticket] : []); }
      state.rootRevision++; save(); return context(u, target);
    }
    if (v.action === 'feedback.send') {
      if (target !== u.id && !p.trainer) throw {status: 403, error: '본인 교육 화면이나 구성원의 교육 화면에서만 의견을 보낼 수 있어요.'};
      const mentee = target;
      const text = String(d.text || '').trim(); if (!text) throw {status: 400, error: '입력 내용의 길이와 필수 항목을 확인해 주세요.'};
      (state.feedback = state.feedback || []).push({id: String(Date.now()), at: new Date(Date.now() + 9 * 3600e3).toISOString(), user: u.id, name: u.name, email: u.email, step: d.step, text: text.slice(0, 2000), mentee, menteeName: mentee ? (ACCOUNTS.find(a => a.id === mentee)?.name || mentee) : ''});
      state.rootRevision++; save(); return context(u, target);
    }
    const l = state.rooms[target]; if (!l) throw {status: 400, error: '교육 시작일을 먼저 지정하세요.'};
    if (d.step && !ALL_IDS.has(d.step)) throw {status: 403, error: '없는 교육입니다.'};
    const teacher = ['step.mark', 'step.close', 'step.reopen'].includes(v.action);
    if (teacher && !p.trainer) throw {status: 403, error: '배정된 교육자·평가자만 확인합니다. 자기 승인은 허용하지 않습니다.'};
    if (!teacher) throw {status: 400, error: '지원하지 않는 작업: ' + v.action};
    const r = l.records[d.step]; if (!r) throw {status: 400, error: '배정된 교육 단계를 선택하세요.'};
    const t = today();
    if (v.action === 'step.mark') {
      if (!['ready', 'practice'].includes(r.status)) throw {status: 400, error: '완료한 교육은 체크를 바꿀 수 없어요. 완료를 취소한 뒤 바꿔 주세요.'};
      for (const k of ['teacherBy', 'teacherName', 'teacherWhen']) if (!r[k]) r[k] = r.teacher.map(() => null);
      r.teacher[d.index] = !!d.on; r.teacherAt[d.index] = d.on ? t : null; r.teacherWhen[d.index] = d.on ? new Date().toISOString() : null; r.teacherBy[d.index] = d.on ? u.id : null; r.teacherName[d.index] = d.on ? u.name : null; (r.teacherBranch = r.teacherBranch || r.teacher.map(() => null))[d.index] = d.on ? (COURSES[d.branch] ? d.branch : branchOf(target)) : null;
      r.status = r.teacher.some(Boolean) ? 'practice' : 'ready'; r.start = r.start || t;
    } else if (v.action === 'step.close') {
      if (!['ready', 'practice'].includes(r.status) || !r.teacher.every(Boolean)) throw {status: 400, error: '교육 내용을 모두 체크한 뒤 완료할 수 있어요.'};
      Object.assign(r, {status: 'done', done: t, completedBy: u.id, completedByName: u.name, completedBranch: COURSES[d.branch] ? d.branch : branchOf(target)});
    } else {
      if (r.status !== 'done') throw {status: 400, error: '완료한 항목만 완료를 취소할 수 있어요.'};
      r.history = (r.history || []).concat([{...r, history: undefined, reopened: t}]); r.status = 'practice'; r.done = null; delete r.completedBy; delete r.completedByName; delete r.completedBranch;
    }
    l.revision++; save(); return context(u, target);
  }
  const json = (obj, status = 200) => new Response(JSON.stringify(obj), {status, headers: {'Content-Type': 'application/json'}});
  const realFetch = window.fetch.bind(window);
  function screenReply(data, screen) {
    if (!['home', 'learner', 'admin', 'opinions'].includes(screen)) return data;
    const pendingRequests = (data.contentRequests || []).filter(r => r.status === '진행중').map(r => ({id: r.id, no: r.no, status: r.status, target: r.target,
      ...(r.drive ? {relatedSteps: [...new Set((r.drive.cited || []).flatMap(c => (c.lessons || []).map(l => l.id)))]} : {}),
      ...(r.edit ? {edit: {part: r.edit.part, index: r.edit.index}} : {})}));
    if (screen === 'home') {
      for (const field of ['feedback', 'sourceLog', 'contentRequests', 'lmsAdmins', 'myFeedback', 'configuration']) delete data[field];
      return {...data, screen, pendingRequests};
    }
    if (screen === 'learner') {
      const fields = ['user', 'target', 'rootRevision', 'lmsAdmin', 'lmsLevel', 'profile', 'targetBranch', 'name', 'permissions', 'myDates', 'profileMissing', 'enrolled', 'scheduled', 'today', 'stamps', 'learnerKey', 'learner', 'assignments'];
      const out = Object.fromEntries(fields.filter(k => k in data).map(k => [k, data[k]]));
      if (out.stamps) { out.stamps = {...out.stamps}; delete out.stamps.all; }
      return {...out, screen, pendingRequests};
    }
    if (screen === 'admin' && !data.lmsAdmin) throw {status: 403, error: 'LMS관리자만 관리 자료를 볼 수 있습니다.'};
    const fields = ['user', 'target', 'rootRevision', 'lmsAdmin', 'lmsLevel', 'profile', 'targetBranch', 'myFeedback', 'ticketSeen', 'ticketSeenSince'];
    if (data.lmsAdmin) fields.push('feedback', 'contentRequests', 'lmsAdmins', ...(screen === 'admin' ? ['sourceLog'] : []));
    return {...Object.fromEntries(fields.filter(k => k in data).map(k => [k, data[k]])), screen, pendingRequests};
  }
  window.fetch = async function (input, init = {}) {
    const url = new URL(typeof input === 'string' ? input : input.url, 'http://preview.local');
    const method = (init.method || 'GET').toUpperCase();
    try {
      state = load();  // 다른 탭의 변경을 반영
      if (init.signal?.aborted) throw new DOMException('취소한 조회', 'AbortError');
      if (url.pathname === '/v1_content.json') {
        if (url.searchParams.get('view') !== 'catalog') return json(CONTENT);
        const out = {...CONTENT, branches: {...CONTENT.branches}, catalog: true};
        for (const [id, c] of Object.entries(CONTENT.branches || {})) out.branches[id] = {...c, documents: {}, sections: {}, photos: {}};
        Object.assign(out, {documents: {}, sections: {}, photos: {}}); return json(out);
      }
      if (url.pathname === '/api/auth/status') return json({user: user(), works: false});
      if (url.pathname === '/api/auth/logout') return json({status: 'signed_out'});
      if (url.pathname === '/api/dev/accounts') {
        if (method === 'POST') { const id = url.searchParams.get('id'); if (ACCOUNTS.some(a => a.id === id)) { setCurrent(id); return json({ok: true}); } return json({error: '없는 계정'}, 404); }
        return json({accounts: ACCOUNTS.map(a => ({id: a.id, name: a.name, email: a.email})), current});
      }
      if (url.pathname === '/api/works/members') {
        if (levelOf(user()) !== 'admin') return json({error: '구성원 검색은 LMS관리자 admin 만 할 수 있습니다.'}, 403);
        const q = (url.searchParams.get('q') || '').trim().toLowerCase();
        await new Promise(r => setTimeout(r, 200));
        return json({members: DIRECTORY.filter(m => m.email !== user().email && (!q || `${m.name} ${m.email} ${m.org}`.toLowerCase().includes(q))).slice(0, 20)});
      }
      if (url.pathname === '/api/drive-sync') {  // 11/16 드라이브 원본 동기화(미리보기: 마지막 동기화 예시 · [동기화]는 3초 흉내, 새 티켓 0개 · LLM 키는 예시 값)
        if (levelOf(user()) !== 'admin') return json({error: '원본 변경 확인은 LMS관리자 admin 만 할 수 있습니다.'}, 403);
        const ds = state.drive = state.drive || {auto: false, lastRun: {at: '2026-11-16T09:31:00+09:00', by: '체험 담당자', ok: true}, llmKeys: []};
        let extra = {};
        if (method === 'POST') { const d = JSON.parse(init.body || '{}'), now = new Date().toISOString();
          if (d.action === 'run') { ds.running = {by: user().name, at: now}; ds.until = Date.now() + 3000; }
          else if (d.action === 'llm-key') { const id = Math.random().toString(16).slice(2, 6); ds.llmKeys.unshift({id, email: user().email, name: user().name, at: now, last: null, active: true}); extra = {newKey: 'mlk_PREVIEW-' + id + '-예시(실제 키 아님)'}; }
          else if (d.action === 'llm-revoke') ds.llmKeys = ds.llmKeys.filter(k => k.id !== d.id);
          save(); }
        if (ds.running && Date.now() > ds.until) { ds.running = null; ds.lastRun = {at: new Date().toISOString(), by: user().name, ok: true, tickets: {created: [], replaced: [], closed: []}}; save(); }
        return json({...ds, keyReady: true, keys: [{email: user().email, name: user().name, at: Date.now() / 1000}], report: null, ...extra});
      }
      if (url.pathname === '/api/onboarding') {
        const target = url.searchParams.get('target') || undefined;
        if (url.searchParams.has('peek')) return json({stamps: context(user(), target).stamps});
        if (method === 'GET') return json(screenReply(context(user(), target), url.searchParams.get('view')));
        const value = JSON.parse(init.body || '{}');
        return json(screenReply(update(user(), value), value.reply));
      }
    } catch (e) { if (e && e.status) return json({error: e.error}, e.status); throw e; }
    return realFetch(input, init);
  };
  window.ERPAuth = {csrfToken: 'preview', openAccount: () => {},
    ensureSession: async () => {  // auth.js 의 activate() 가 하던 일: 게이트를 닫고 화면을 연다
      const u = user(); const gate = document.getElementById('authGate'); if (gate) gate.hidden = true;
      document.body.classList.remove('auth-pending');
      const shell = document.getElementById('appShell'); if (shell) { shell.inert = false; shell.removeAttribute('aria-hidden'); }
      const who = document.getElementById('v1Who'); if (who) who.textContent = u.name;
      const an = document.getElementById('accountName'); if (an) an.textContent = u.name;
      return {user: u};
    }};
  document.addEventListener('DOMContentLoaded', () => {
    const b = document.getElementById('pvReset'); if (b) b.onclick = () => { state = fresh(); save(); location.reload(); };
    // 미리보기 전용: WORKS 로그인 대신 체험 계정을 고른다(실제 서비스에는 없음)
    const box = document.getElementById('pvWho');
    if (box) { box.innerHTML = ACCOUNTS.map(a => `<button type="button" data-pv="${a.id}" class="${a.id === current ? 'on' : ''}">${a.name}</button>`).join('');
      box.querySelectorAll('[data-pv]').forEach(x => x.onclick = () => { setCurrent(x.dataset.pv); location.reload(); }); }
  });
})();
'''


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    images = parser.add_mutually_exclusive_group()
    images.add_argument('--external-images', action='store_true', default=True, help='기본값: v1_photos/를 따로 제공하여 대용량 HTML을 피한다')
    images.add_argument('--embed-images', action='store_false', dest='external_images', help='오프라인용 단일 HTML에 모든 사진 포함')
    main(external_images=parser.parse_args().external_images)
