"""Build v1_content.json: the first-release slice of the course.

Inputs
  onboarding_course.json  항목(제목·체크·사진·일정)과 단원 — 교육과정 구조
  source_images/          원본 docx 에서 꺼낸 절별 사진(source_parse.py --images). 교육안이 [문서, 절, n번째] 로
                          고른 사진만 v1_photos/ 로 복사하고 v1_content.json 에는 경로·근거 절만 싣는다
                          — 원본에 없는 사진은 실을 수 없다.
  v1_lessons.json         항목별 교육 목적·교육 내용·원본 인용 (초안, 사람이 검토)
  source_index.json       원본 매뉴얼(docx) 색인 — source_parse.py 의 출력. 저장소에 없으면
                          LMS_SOURCE_INDEX 환경변수로 경로를 준다.

Output: v1_content.json — 화면이 그대로 읽는 파일. 인용된 절만 담는다(문서 전문 없음).

    python3 v1_build.py
"""
import base64
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

APP = Path(__file__).parent
STAGES = [1, 2]  # 교육과정 journey 순서: 1 입사·현장 적응, 2 기본 운영·고객 응대·POS (55개 항목). 넓히려면 번호 추가.


SEP = ' › '


def branch_contents(content):
    """기존 최상위 본점 데이터는 그대로 두고 추가 지점만 별도 데이터로 읽는다."""
    return [('oncheon', content), *list((content.get('branches') or {}).items())]


def write_photo_assets(names, images_dir, out_dir):
    """생성 정책/내용이 달라지면 기존 파일도 갱신하고, 승인된 이력 파일은 names에 포함해 보존한다."""
    out_dir.mkdir(exist_ok=True)
    for old in out_dir.iterdir():
        if re.fullmatch(r'[0-9a-f]{12,40}(?:-(?:480|960|1440|zoom))?\.(?:jpg|webp)', old.name) and old.name not in names:
            old.unlink()
    for name in names:
        dest, source = out_dir / name, images_dir / name
        data = source.read_bytes()
        if not dest.exists() or dest.read_bytes() != data:
            dest.write_bytes(data)


def merged_content(content):
    """근거 검색·동기화용 전체 지점 보기. 화면에는 각 지점 데이터를 따로 보낸다."""
    out = dict(content, units=[], documents={}, sections={}, photos={})
    for _, course in branch_contents(content):
        out['units'] += course.get('units') or []
        for field in ('documents', 'sections', 'photos'):
            for key, value in (course.get(field) or {}).items():
                out[field].setdefault(key, value)
    return out


def section_key(doc, ref, part=None):
    """part: 표의 일부만 인용할 때 — 'r1', 'r1-3,5'(행), 'c2'(열), 표가 여럿이면 앞에 't2:'. 행·열 번호는 1부터, 머리행 제외.
    문단 일부는 'p6-10'(6~10번째 문단, 1부터)."""
    return f'{doc}|{ref}' + (f'#{part}' if part else '')


def _nums(spec):
    out = []
    for chunk in spec.split(','):
        a, _, b = chunk.partition('-')
        out += list(range(int(a), int(b or a) + 1))
    return out


def table_part(sec, part):
    """절의 표 하나에서 지정한 행(또는 열)만 남긴 본문과 표시용 이름('1행', '1~3·5행', '3열', 표가 여럿이면 '표2 2·4행')."""
    table_no, _, spec = part.rpartition(':')
    t = int(table_no[1:]) if table_no else 1
    if not 1 <= t <= len(sec['tables']):
        raise KeyError(f'{sec["no"]} {sec["title"]}: 표 {t}번째가 없음')
    tab = sec['tables'][t - 1]
    kind, nums = spec[0], _nums(spec[1:])
    size = len(tab['rows']) if kind == 'r' else len(tab['header'])
    if kind not in 'rc' or not nums or not all(1 <= n <= size for n in nums):
        raise KeyError(f'{sec["no"]} {sec["title"]}: "{part}" — 표 {t}의 {"행" if kind == "r" else "열"}은 1~{size}')
    if kind == 'r':
        tab = dict(header=tab['header'], rows=[tab['rows'][n - 1] for n in nums])
    else:
        tab = dict(header=[tab['header'][n - 1] for n in nums], rows=[[r[n - 1] if n - 1 < len(r) else '' for n in nums] for r in tab['rows']])
    runs, i = [], 0
    while i < len(nums):  # 1,2,3,5 → 1~3·5
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        runs.append(str(nums[i]) if i == j else f'{nums[i]}~{nums[j]}')
        i = j + 1
    label = ('' if len(sec['tables']) == 1 else f'표{t} ') + '·'.join(runs) + ('행' if kind == 'r' else '열')
    return tab, label


def find_section(doc, ref):
    """절 번호·제목·'A › B'. '6.*'는 6절과 다음 동급 절 전까지의 하위·계속 부분 전체."""
    secs = doc['sections']
    if ref.endswith('.*'):
        base = ref[:-2]
        starts = [i for i, s in enumerate(secs) if s['no'] == base]
        if len(starts) != 1:
            raise KeyError(f'{doc["id"]}: "{base}" 가 {len(starts)}곳')
        start = starts[0]
        parent, selected = secs[start], [secs[start]]
        for sec in secs[start + 1:]:
            if sec['level'] <= parent['level']:
                break
            selected.append(sec)
        paragraphs = list(parent['paragraphs'])
        for sec in selected[1:]:
            paragraphs += [f'{sec["no"]} {sec["title"]}'.strip(), *sec['paragraphs']]
        return dict(parent, paragraphs=paragraphs,
                    tables=[t for sec in selected for t in sec['tables']],
                    photos=[p for sec in selected for p in sec.get('photos', [])],
                    images=sum(sec['images'] for sec in selected), chars=sum(sec['chars'] for sec in selected),
                    hash=hashlib.sha1('|'.join(sec['hash'] for sec in selected).encode()).hexdigest()[:12])
    # 원본에서 절 번호가 중복되면 '3 매장 공간 구성'처럼 번호와 제목을 함께 지정한다.
    # 기존 번호만의 모호한 인용은 계속 실패시켜 다른 절로 조용히 연결되지 않게 한다.
    match = lambda s, r: (r and s['no'] == r) or (not s['no'] and s['title'] == r) or (s['no'] and f"{s['no']} {s['title']}" == r)
    if SEP in ref:
        a, b = ref.split(SEP, 1)
        hits = [i for i, s in enumerate(secs) if match(s, a)]
        if len(hits) != 1:
            raise KeyError(f'{doc["id"]}: "{a}" 가 {len(hits)}곳')
        for s in secs[hits[0] + 1:]:
            if match(s, b):
                return s
        raise KeyError(f'{doc["id"]}: "{a}" 뒤에 "{b}" 없음')
    hits = [s for s in secs if match(s, ref)]
    if len(hits) != 1:
        raise KeyError(f'{doc["id"]}: "{ref}" 가 {len(hits)}곳 — "상위 절 › {ref}" 로 적으세요')
    return hits[0]


def validate_tool_guide(guide, docs):
    if len(guide['numbers']) != len(guide['names']):
        raise ValueError('도구 번호와 이름 수가 다름')
    if guide.get('cite'):
        doc, no, part = guide['cite']
        tab, _ = table_part(find_section(docs[doc], no), part)
        if guide.get('sourceFormat') == 'grouped':
            # 영도 원본은 원문자 번호와 용도별 묶음 이름을 쓴다. 원본 행을 그대로
            # 검증하고, 화면의 번호별 이름은 같은 표와 도구 안내 사진을 대조한다.
            menus = guide['menu'] if isinstance(guide['menu'], list) else [guide['menu']]
            valid = tab['header'] == ['메뉴', '사용 도구 번호', '사용 도구 및 용도']
            valid = valid and [row[0] for row in tab['rows']] == menus
            for row in tab['rows']:
                if len(row) != 3:
                    valid = False
                    continue
                numbered = unicodedata.normalize('NFKC', row[1])
                valid = valid and bool(re.fullmatch(r'\d+(?:\s*·\s*\d+)*', numbered))
                valid = valid and [int(n) for n in re.findall(r'\d+', numbered)] == guide['numbers']
                names = re.sub(r'\s+', '', row[2])
                valid = valid and all(re.sub(r'\s+', '', name) in names for name in guide['names'])
            if not valid:
                raise ValueError('사용 도구가 원본 표의 해당 메뉴 행과 다름')
            return
        expected = [guide['menu'], ', '.join(map(str, guide['numbers'])), ', '.join(guide['names'])]
        if tab['rows'] != [expected]:
            raise ValueError('사용 도구가 원본 표의 해당 메뉴 행과 다름')


# 실행 시점은 원문에서 찾은 단서만 쓴다. CL이라는 이유로 영업 종료 후라고 추정하지 않는다.
TIMING_RULES = (
    ('출근 직후', r'출근\s*(?:직후|후|시(?!간|각)|하면|하자마자|하여)|출근\s*준비'),
    ('영업 전', r'영업\s*(?:개시\s*)?(?:전|시작\s*전)|오픈\s*(?:전|준비)'),
    ('영업 중', r'영업\s*중'),
    ('식사 전', r'식사\s*전'),
    ('식사 후', r'식사\s*(?:후|복귀\s*후)|식후'),
    ('교대 시', r'교대\s*(?:시|때|투입|준비)|포지션\s*인계\s*(?:시|때)'),
    ('퇴근 전', r'퇴근\s*(?:전|준비)'),
    ('퇴근 처리 시', r'퇴근\s*(?:시각|기록|처리|OFF)'),
    ('주문 마감 후', r'주문\s*마감\s*(?:후|시|시점|부터)'),
    ('고객 퇴실 후', r'고객\s*(?:전원|모두|이\s*모두)?\s*퇴실\s*(?:후|하면)'),
    ('영업 종료 후', r'영업\s*(?:종료|마감)\s*후'),
    ('제공 종료 시', r'시음\s*종료|제공\s*종료'),
)
TIMING_ROLE = re.compile(r'(?<![A-Za-z0-9])(?:OP|MD|CL)(?:\s*[1-9](?!\d))?(?![A-Za-z0-9])|메인\s*바리스타', re.I)
TIMING_CLOCK = re.compile(r'(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[~〜～–—-]\s*(?:[01]?\d|2[0-3]):[0-5]\d)?(?!\d)')


def execution_signals(text):
    """명시된 시점·시각·역할만 추출한다. 판단이나 시간 배정은 하지 않는다."""
    text = str(text or '')
    phases = [(m.start(), label) for label, pattern in TIMING_RULES if (m := re.search(pattern, text))]
    return dict(phases=[label for _, label in sorted(phases)],
                clocks=list(dict.fromkeys(re.sub(r'\s*[~〜～–—-]\s*', '~', t) for t in TIMING_CLOCK.findall(text))),
                roles=list(dict.fromkeys(re.sub(r'\s+', '', m.group()).upper() for m in TIMING_ROLE.finditer(text))))


def execution_source(doc, cite, precise_context=False):
    """빌드와 같은 절·문단·표 행 선택. 시점 검사는 인용 밖의 업무를 끌어오지 않는다."""
    sec = find_section(doc, cite[1])
    part = cite[2] if len(cite) > 2 else None
    paragraphs, tables = sec.get('paragraphs', []), sec.get('tables', [])
    if part and part.startswith('p'):
        paragraphs, tables = [paragraphs[n-1] for n in _nums(part[1:])], []
    elif part:
        paragraphs, tables = [], [table_part(sec, part)[0]]
    body = '\n'.join([*paragraphs, *[' | '.join(row) for t in tables for row in [t.get('header', []), *t.get('rows', [])]]])
    parents = []
    for item in doc.get('sections', []):
        level = item.get('level', str(item.get('no', '')).count('.') + 1)
        while parents and parents[-1][0] >= level:
            parents.pop()
        parents.append((level, item.get('title', '')))
        if item.get('no') == sec.get('no') and item.get('title') == sec.get('title'):
            break
    # 번호 없는 소제목이 level=1로 파싱되어도 5.4(OP1) 같은 실제 상위 절을 잃지 않는다.
    # 명시 인용의 상위 절 또는 숫자 절의 조상 제목만 사용하며 다른 절의 본문은 끌어오지 않는다.
    parent_ref = cite[1].split(SEP, 1)[0] if SEP in cite[1] else sec.get('no', '')
    anchor = (find_section(doc, parent_ref) if SEP in cite[1] else
              next((item for item in doc['sections'] if item.get('no') == sec.get('no')
                    and item.get('title') == sec.get('title')), sec))
    number = anchor.get('no', '')
    if precise_context and number:
        upto = next(i for i, item in enumerate(doc['sections']) if item is anchor)
        numbers = ['.'.join(number.split('.')[:n]) for n in range(1, len(number.split('.')) + 1)]
        ancestors = []
        for no in numbers:
            found = [item for item in doc['sections'][:upto + 1] if item.get('no') == no]
            if found:
                ancestors.append(found[-1].get('title', ''))
        if sec is not anchor:
            ancestors.append(sec.get('title', ''))
        parents = list(enumerate(ancestors))
    return dict(title=sec.get('title', ''), context=' '.join(title for _, title in parents), body=body)


def execution_timing_draft(doc):
    """문단/표 행 단위의 근거 있는 초안. 한 블록 자체가 혼재하면 자동 분리하지 않고 검토 표시.
    최종 교육 ID·순서·체크는 건드리지 않는다. 에이전트가 핵심 한 문장으로 다듬어 승인받는다.
    """
    items, parents = [], []
    for sec in doc.get('sections', []):
        level = sec.get('level', str(sec.get('no', '')).count('.') + 1)
        while parents and parents[-1][0] >= level:
            parents.pop()
        parents.append((level, sec.get('title', '')))
        context = execution_signals(' '.join(title for _, title in parents))
        chunks = [(f'p{i}', text, '') for i, text in enumerate(sec.get('paragraphs', []), 1)]
        chunks += [(f't{ti}:r{ri}', ' | '.join(row), ' | '.join(tab.get('header', []))) for ti, tab in enumerate(sec.get('tables', []), 1)
                   for ri, row in enumerate(tab.get('rows', []), 1)]
        for part, text, header in chunks:
            direct = execution_signals(text)
            table_context = execution_signals(header)
            signals = {key: direct[key] or table_context[key] or context[key] for key in ('phases', 'clocks', 'roles')}
            unresolved = not any(signals.values()) and bool(re.search(r'업무|절차|관리|점검|수행|준비|인계|마감|보충', sec.get('title', ''))) and bool(re.search(r'확인|수행|점검|청소|세척|기록|인계|보충', text))
            if not any(signals.values()) and not unresolved:
                continue
            mixed = len(signals['phases']) > 1 or len(signals['clocks']) > 1 or len({r[:2] for r in signals['roles'] if r[:2] in ('OP','MD','CL')}) > 1
            label = '·'.join(signals['phases'] + signals['clocks'] + signals['roles']) or '실행 시점 확인 필요'
            items.append(dict(text=f'[{label}] {text}', sourceText=text, cites=[[doc['id'], sec['no'] or sec['title'], part]],
                              signals=signals, needsReview=mixed or unresolved, unresolved=unresolved,
                              reviewReason='원문의 실행 시점·담당 확인 필요 — 임의 시간 배정 금지' if unresolved else
                              '한 문단/표 행 안의 시점·역할 혼재 — 임의로 나누거나 시간을 배정하지 말고 분리안 확인' if mixed else ''))
    return dict(version=1, status='승인 전 초안', items=items, mixed=sum(i['needsReview'] and not i['unresolved'] for i in items),
                unresolved=sum(i['unresolved'] for i in items),
                rules=['시점·역할별 독립 문항, 원문 절·문단·표 행 연결', '원본에 없는 시간 추정 금지',
                       '8단계·역할 경계·ID·이력 유지, 분리 시 체크 승계안 확인', '문구·배치 AS-IS/TO-BE 승인 후 반영'])


def execution_fingerprint(lesson, docs):
    points = lesson.get('keyPoints') or lesson.get('checks') or []
    selected = [[c, execution_source(docs[c[0]], c)] for p in points for c in p.get('cites', [])]
    return hashlib.sha1(json.dumps([points, selected], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def confirmed_source_display(docs, manifest):
    """확정된 수치만 LMS 본문에 표시. 드라이브 원본·색인·비교 지문은 바꾸지 않는다.
    원본 판이나 지정 셀/문단이 달라지면 멈춰 다음 동기화에서 다시 검토하도록 한다.
    """
    import copy
    out = dict(docs)
    for ident, basis in manifest.items():
        approval = basis.get('confirmedSourceCorrections')
        if not approval:
            continue
        doc = docs[ident]
        if (not approval.get('approvedBy') or not approval.get('approvedAt')
                or not approval.get('reason') or approval.get('sourceSha1') != doc.get('file_sha1')
                or basis.get('sha1') != doc.get('file_sha1')):
            raise ValueError(f'{ident}: 사용자 확정 수치의 원본 판·승인 근거를 다시 확인하세요.')
        doc = copy.deepcopy(doc)
        for correction in approval['changes']:
            section = find_section(doc, correction['section'])
            if correction['kind'] == 'paragraph':
                values, index = section['paragraphs'], correction['paragraph'] - 1
            elif correction['kind'] == 'cell':
                values = section['tables'][correction['table'] - 1]['rows'][correction['row'] - 1]
                index = correction['column'] - 1
            else:
                raise ValueError(f'{ident}: 지원하지 않는 원문 확인 위치')
            if not 0 <= index < len(values) or values[index] != correction['asis']:
                raise ValueError(f'{ident} {correction["section"]}: 확정 수치의 AS-IS가 달라졌습니다. 재검토하세요.')
            values[index] = correction['tobe']
        out[ident] = doc
    return out


def approved_branch_views(docs, manifest):
    """승인된 지점별 공통 원본 발췌·현장 예외만 표시한다. 원본 색인·해시는 유지한다."""
    import copy
    out = dict(docs)
    for ident, basis in manifest.items():
        view = basis.get('approvedBranchView')
        if not view:
            continue
        original = docs[ident]
        if (not view.get('approvedBy') or not view.get('approvedAt') or not view.get('reason')
                or view.get('sourceSha1') != original.get('file_sha1')
                or basis.get('sha1') != original.get('file_sha1')):
            raise ValueError(f'{ident}: 지점별 발췌·현장 예외의 원본 판과 승인을 다시 확인하세요.')
        doc = copy.deepcopy(original)
        for item in view['sections']:
            section = find_section(doc, item['ref'])
            if section['hash'] != item['sourceHash']:
                raise ValueError(f'{ident} {item["ref"]}: 지점별 발췌의 AS-IS가 달라졌습니다.')
            for field in ('paragraphs', 'tables'):
                if field in item:
                    section[field] = copy.deepcopy(item[field])
        out[ident] = doc
    return out


def validate_execution_timing(ident, lesson, docs, policy):
    """승인된 기존 교육과 원문은 유지. 새/변경 문항 및 인용 본문 변경에는 동일 검사를 강제한다."""
    if not policy or policy.get('version') != 1:
        raise ValueError('실행 시점 정책(version 1)이 없습니다. AGENTS.md의 실행 시점 원칙을 확인하세요.')
    if policy.get('approvedLegacyLessons', {}).get(ident) == execution_fingerprint(lesson, docs):
        return
    for index, point in enumerate(lesson.get('keyPoints') or lesson.get('checks') or [], 1):
        sources = [execution_source(docs[c[0]], c, precise_context=True) for c in point.get('cites', [])]
        body = '\n'.join(s['body'] for s in sources)
        signals = execution_signals(body)
        context = execution_signals(' '.join(s['context'] for s in sources))
        signals = {k: list(dict.fromkeys([*signals[k], *context[k]])) for k in signals}
        prefix = re.match(r'^\[([^\]]+)\]', point.get('text', ''))
        label = execution_signals(prefix[1] if prefix else '')
        written = execution_signals(point.get('text', ''))
        exceptions = point.get('timing') or {}
        reviewed = exceptions.get('kind') in ('overview', 'linked') and exceptions.get('reason') and exceptions.get('approvedBy')
        problems = []
        if (any(signals.values()) or any(written.values())) and not prefix:
            problems.append('원문의 실행 시점/역할을 문항 앞 [ ]에 표시')
        for key in ('phases', 'clocks', 'roles'):
            if (set(label[key]) | set(written[key])) - set(signals[key]):
                problems.append('원문에 없는 시점·시각·역할 표기')
            shown = label[key] or (label['clocks'] if key == 'phases' else written[key])
            if signals[key] and not shown and not reviewed:
                problems.append('실행 시점·시각·역할 누락')
        if (len(signals['phases']) > 1 or len(signals['clocks']) > 1
                or len({r[:2] for r in signals['roles'] if r[:2] in ('OP','MD','CL')}) > 1) and not reviewed:
            problems.append('시점 혼재: 독립 문항·본문 범위로 분리하거나 개요/연속 절차의 유지 사유·승인자 기록')
        if problems:
            raise ValueError(f'실행 시점 검사 실패: {ident} 교육 내용 {index} — ' + '; '.join(dict.fromkeys(problems)))


def write_source_sections(index, manifest):
    """11/16 원본 변경 확인(drive_sync.py)의 기준: LMS 를 만든 원본의 문서별 sha1 과 절 목록(번호·제목·본문 해시).
    source_index.json 은 저장소에 없으므로, 비교에 필요한 지문만 따로 커밋한다(본문 글자는 넣지 않는다)."""
    lines = []
    for d in index['documents']:
        if d['id'] not in manifest:
            continue
        secs = [[s['no'], s['title'], s['hash']] for s in d['sections']]
        lines.append('  ' + json.dumps(d['id'], ensure_ascii=False) + ': ' + json.dumps(dict(file=d['file'], sha1=d.get('file_sha1'), sections=secs), ensure_ascii=False))
    head = '{\n "format": "momos-lms-source-sections",\n "note": "v1_build.py 가 만든다. drive_sync.py 가 드라이브 원본과 비교하는 기준(문서 sha1·절 해시)",\n "documents": {\n'
    (APP / 'source_sections.json').write_text(head + ',\n'.join(lines) + '\n }\n}\n', encoding='utf-8')


def validate_shared_hygiene(data):
    """공통 문항의 지점별 복사본이 다시 갈라지면 빌드를 중단한다.

    교육안의 일반 형식은 유지하여 기존 동기화·조회 도구와 호환한다.
    공통 기준은 sharedHygiene, 지점 차이는 branches의 복장·장소만 관리한다.
    """
    shared = data.get('sharedHygiene')
    if not shared:
        return
    for branch, profile in shared['branches'].items():
        for kind, ident in (('cup', profile['cupId']), ('work', profile['workId'])):
            points = shared[kind] + (shared['exceptions'][profile['clothing']] if kind == 'work' else [])
            encoded = json.dumps(points, ensure_ascii=False).replace('@hygiene', profile['document'])
            expected = json.loads(encoded.replace('{place}', profile['place']).replace('{placeRow}', profile['placeRow']))
            lesson = data['lessons'][ident]
            if lesson['keyPoints'] != expected or lesson['checks'] != expected:
                raise ValueError(f'{branch} {ident}: 공통 위생 정의와 교육안이 다릅니다. sharedHygiene 기준으로 함께 갱신하세요.')


def validate_common_credits(data, docs, manifest):
    policy = data.get('commonCredits')
    if not policy:
        return
    if not policy.get('version') or not policy.get('approvedBy'):
        raise ValueError('공통 이수 연결의 승인·버전이 없습니다.')
    slots, keys = set(), set()
    for group in policy['groups']:
        if group['id'] in keys or len(group['members']) < 2:
            raise ValueError('공통 이수 기준이 중복되거나 대응 지점이 없습니다.')
        keys.add(group['id'])
        branches = set()
        for member in group['members']:
            slot = (member['lesson'], member['index'])
            if slot in slots or member['branch'] in branches:
                raise ValueError('공통 이수의 체크 위치·지점이 중복됩니다.')
            slots.add(slot); branches.add(member['branch'])
            point = data['lessons'][member['lesson']]['keyPoints'][member['index']]
            if (point['text'] != member['text']
                    or execution_fingerprint(dict(keyPoints=[point]), docs) != member['fingerprint']
                    or not all(manifest[c[0]]['folder'].startswith('매장사업부 공통') for c in point['cites'])):
                raise ValueError(f'{member["lesson"]} 교육 내용 {member["index"] + 1}: 공통 승계 기준·근거가 바뀌었습니다. 대응 관계를 재검토하세요.')


def main(curriculum_override=None, *, write=True):
    course = json.loads((APP / 'onboarding_course.json').read_text(encoding='utf-8'))
    lesson_data = json.loads((APP / 'v1_lessons.json').read_text(encoding='utf-8'))
    validate_shared_hygiene(lesson_data)
    lessons = lesson_data['lessons']
    index_path = Path(os.environ.get('LMS_SOURCE_INDEX', APP / 'source_index.json'))
    if not index_path.exists():
        sys.exit(f'원본 색인이 없습니다: {index_path}\n  python3 source_parse.py <원본 docx 폴더> -o source_index.json  로 먼저 만드세요.')
    index = json.loads(index_path.read_text(encoding='utf-8'))
    docs = {d['id']: d for d in index['documents']}  # 문서 키 = source_parse.py 의 id (파일명에서 날짜·유형을 뺀 이름)
    manifest = {x['id']: x for x in json.loads((APP / 'source_manifest.json').read_text(encoding='utf-8'))['documents']}
    shared = lesson_data.get('sharedHygiene')
    if shared and (docs[shared['document']]['file_sha1'] != shared['sourceSha1']
                   or manifest[shared['document']]['sha1'] != shared['sourceSha1']):
        raise ValueError('공통 위생 원본 판이 달라졌습니다. 문항·지점 예외·이력 영향을 재검토하세요.')
    docs = approved_branch_views(confirmed_source_display(docs, manifest), manifest)

    photos, used_sections, used_docs = {}, {}, set()
    images_dir = Path(os.environ.get('LMS_SOURCE_IMAGES', APP / 'source_images'))

    def lesson_photos(l, lesson_id=None):
        """교육안의 photos: [{cite: [문서, 절], n: 절 안의 몇 번째 사진(1부터), caption}] → 사진 키 목록.
        사진은 원본 절에서만 가져오고, 키는 원본 이미지의 sha1 이라 같은 사진은 한 번만 싣는다."""
        keys = []
        for ph in l.get('photos', []):
            doc, no = ph['cite']
            sec = find_section(docs[doc], no)
            items = sec.get('photos') or []
            if not 1 <= ph['n'] <= len(items):
                raise KeyError(f'{doc} {no}: 사진 {ph["n"]}번째가 없음 (이 절의 사진 {len(items)}장)')
            pid = items[ph['n'] - 1]['id']
            f = images_dir / f'{pid}.jpg'
            if not f.exists():
                sys.exit(f'사진 파일이 없습니다: {f}\n  python3 source_parse.py <원본 폴더> --images source_images  로 먼저 꺼내세요.')
            item = items[ph['n'] - 1]
            # 도모헌 8번은 개별 행주 crop 대신 승인된 종합 사진을 유지한다.
            full = (lesson_id or l.get('id'), pid) == ('domoheon-floor-round', '8e31db986172') or ph.get('imageView') == 'full'
            image = item.get('fullImage' if full else 'image')
            caption = ph.get('caption') or sec['title']
            # 원본 표의 '사진' 열에 든 사진(예: 베이커리 접시 매칭표): 그 행이 곧 사진의 설명이다.
            # 자동 캡션(절 제목 그대로)이면 행의 첫 칸(접시 이름 등)으로 바꾸고, 본문 펼치기에는 머리글+그 행만 싣는다.
            row = item.get('row') or {}
            data_row = bool(row.get('header')) and row.get('col') is not None and row['col'] < len(row['header']) \
                and '사진' in row['header'][row['col']] and any(c for c in row['cells'])
            if data_row and (not ph.get('caption') or ph['caption'].startswith(sec['title']) or ph['caption'].startswith(f"{sec['no']} {sec['title']}")):
                name = next(c for c in row['cells'] if c)
                # 11/05 captionCols: 같은 행의 다른 열도 설명에 붙인다(예: 접시 이름-제공 베이커리). 붙이면 (n/전체) 표시는 뺀다
                extra = [row['cells'][row['header'].index(h)] for h in ph.get('captionCols') or [] if h in row['header'] and row['cells'][row['header'].index(h)]]
                caption = f"{name}-{' · '.join(extra)}" if extra else (f"{name} ({ph['n']}/{len(items)})" if len(items) > 1 else name)
            item_key = pid
            if curriculum_override and curriculum_override.get('branch'):
                # 같은 사진을 서로 다른 절·표 행에서 써도 각 설명과 근거를 유지한다.
                identity = json.dumps([doc, no, ph['n'], caption, row], ensure_ascii=False, sort_keys=True)
                item_key += '-' + hashlib.sha1(identity.encode()).hexdigest()[:8]
            photos[item_key] = dict(src=f'v1_photos/{pid}.jpg',  # 화면 데이터에는 경로만(사진 88장을 JSON 에 넣으면 수 MB)
                               caption=caption, cite=section_key(doc, no), n=ph['n'], hideCaption=ph.get('showCaption') is False,  # 그림 안에 제목이 있으면 설명을 숨긴다(대체 글로만)
                               row=dict(header=row['header'], cells=row['cells']) if data_row else None,
                               wide=ph.get('wide', bool(item.get('w') and item['w'] > 1.2 * item['h'])))  # 기본은 가로 그림 전체 폭. 절차 사진은 wide:false로 기존 반응형 그리드 사용
            if image:
                variants = [dict(v, src='v1_photos/' + v['file']) for v in image['variants']]
                screen = next((v for v in variants if v['width'] >= min(960, image['width'])), variants[-1])
                readable = bool(ph.get('readable') or pid in {'115b07b38171', 'af02068a2931'} or re.search(
                    r'Workly|제조 도구|제조도구|배치도|동선 요약도|스프레드|라벨 작성|스티커|크린콜|'
                    r'잔 상태 확인|잔을 잡는|메이킹 실습|리드 장착|세척 절차 안내|페이히어|포스키|포스의 전달', caption))
                photos[item_key].update(src=screen['src'], width=image['width'], height=image['height'],
                    variants=variants, zoom=dict(image['zoom'], src='v1_photos/' + image['zoom']['file']),
                    imagePolicy=image['policy'], readable=readable,
                    wide=ph.get('wide', image['width'] > 1.2 * image['height']))
            keys.append(item_key)
        return keys
    course_steps = {s['id']: (u, s) for u in course['units'] for s in u['steps']}

    def lesson_step(s):
        """교육과정의 항목 1개 + v1_lessons.json 의 교육안 → 화면용 항목."""
        l = lessons.get(s['id'], {})
        validate_execution_timing(s['id'], l, docs, lesson_data.get('executionTiming'))
        guide = l.get('toolGuide')
        guide_cites = []
        if guide:
            guide_cites = [tuple(guide['photo']['cite'])]
            if guide.get('cite'):
                guide_cites.append(tuple(guide['cite']))
        checks = l.get('checks')  # [{text, cites}] — 없으면 교육과정의 체크 문구
        cites = [tuple(c) for kp in l.get('keyPoints', []) + (checks or []) for c in kp['cites']] + [tuple(c) for c in l.get('sources', [])] \
            + [tuple(ph['cite']) for ph in l.get('photos', [])] + guide_cites
        sources = [list(c) for c in l['sources']] if l.get('sources') else list(dict.fromkeys(cites))
        for c in cites:
            doc, no, part = (list(c) + [None])[:3]
            key = section_key(doc, no, part)
            if key not in used_sections:
                sec = find_section(docs[doc], no)
                entry = dict(doc=doc, no=sec['no'], title=sec['title'], kind=sec['kind'], chars=sec['chars'],
                             images=sec['images'], paragraphs=sec['paragraphs'], tables=sec['tables'], hash=sec['hash'])
                if part and part.startswith('p'):  # 11/04 문단 일부만 인용(표 대신 번호 문단으로 바뀐 절): 'p6-10' = 6~10번째 문단
                    nums = _nums(part[1:])
                    if not nums or not all(1 <= n <= len(sec['paragraphs']) for n in nums):
                        raise KeyError(f'{sec["no"]} {sec["title"]}: "{part}" — 문단은 1~{len(sec["paragraphs"])}')
                    paras = [sec['paragraphs'][n - 1] for n in nums]
                    entry.update(paragraphs=paras[1:] if len(paras) > 1 else paras, tables=[], part=part, partLabel=paras[0][:40], base=section_key(doc, no))  # 첫 문단(① 소제목)은 제목 옆에만
                elif part:  # 표의 몇 행(열)만 인용: 본문 펼치기에도 머리행 + 그 행(열)만
                    tab, label = table_part(sec, part)
                    entry.update(paragraphs=[], tables=[tab], part=part, partLabel=label, base=section_key(doc, no))
                used_sections[key] = entry
                used_docs.add(doc)
        step = dict(id=s['id'], title=l.get('title') or s['title'], copy=s['copy'],
                    checks=[c['text'] for c in checks] if checks else s['checks'],
                    checkCites=[[section_key(*c) for c in k['cites']] for k in checks] if checks else [],
                    photos=lesson_photos(l, s['id']),  # 원본 docx 의 사진만(예전 원고 사진은 쓰지 않음). 교육별 보충 안내는 발행하지 않음.
                    purpose=l.get('purpose', ''),
                    keyPoints=[dict(text=kp['text'], cites=[section_key(*c) for c in kp['cites']]) for kp in l.get('keyPoints', [])],
                    sources=[section_key(*c) for c in sources],
                    # 원본 절 인용이 하나도 없는 항목만: 기존 교육과정의 U코드 원고 문서 이름을 싣는다(전문 없음).
                    refDocs=[] if sources else [dict(ref=r, title=course['refs'][r]['title'], file=course['refs'][r]['file'])
                                                   for r in (s.get('refs') or [s.get('ref')]) if r in course['refs']],
                    lessonStatus=l.get('status', 'none'),
                    # 교육안이 keyPoints 를 일부러 비워 둔 세션(예: 첫날 OJT 체크 — 수행 확인만): 화면에서 '교육 내용' 카드를 숨긴다
                    contentOmitted='keyPoints' in l and not l['keyPoints'])
        if guide:
            validate_tool_guide(guide, docs)
            photo = lesson_photos(dict(photos=[guide['photo']]))[0]
            step['toolGuide'] = dict(photo=photo, numbers=guide['numbers'], names=guide['names'])
        return step

    def planned_step(sess):
        """교육안이 아직 없는 세션(추가·교체): 제목·다룰 내용·근거 문서 예정만 싣는다. 수행 확인 없음."""
        return dict(id=sess['id'], title=sess['title'], copy=[], checks=[], checkCites=[], photos=[], purpose='',
                    keyPoints=[], sources=[], refDocs=[], lessonStatus='planned',
                    topics=sess.get('topics', []), plannedSources=sess.get('sources', ''))

    units = []
    curriculum_path = APP / 'curriculum.json'
    if curriculum_override is not None or curriculum_path.exists():
        # 모모스 확정 교육과정: 단계 → 단원 → 세션. 기존 항목은 id 로 그대로 잇고, 추가·교체 세션은 '준비 중'으로 싣는다.
        curriculum = curriculum_override if curriculum_override is not None else json.loads(curriculum_path.read_text(encoding='utf-8'))
        for st in curriculum['stages']:
            stage = dict(order=st['no'], title=st['title'], summary=st.get('summary', ''), note=st.get('note', ''))
            for u in st['units']:
                steps = []
                for sess in u['sessions']:
                    l = lessons.get(sess['id'], {})
                    fresh = l.get('curriculum') == curriculum['version']  # 이 교육과정 기준으로 다시 쓴 교육안
                    if sess['id'] in course_steps and (sess['kind'] != '교체' or fresh):
                        step = lesson_step(course_steps[sess['id']][1])
                    elif fresh and l.get('checks'):
                        # 새 세션: 교육과정(onboarding_course.json)에는 없고 교육안만 있다
                        step = lesson_step(dict(id=sess['id'], title=sess['title'], copy=[], checks=[], photos=[], refs=[], ref=''))
                    else:
                        step = planned_step(sess)
                    if sess.get('title'):
                        step['title'] = sess['title']
                        step['curriculumTitle'] = True  # 교육과정의 세션 제목이 교육안 제목보다 우선
                    step.update(kind=sess['kind'], sessionNote=sess.get('note', ''), fromItems=sess.get('from', []),
                                reworkPending=sess['kind'] in ('보완', '교체') and not fresh,
                                shift=sess.get('shift', []), position=sess.get('position', []))  # 홈 목록 '필터'(근무조·포지션). 공통 교육은 비어 있다
                    steps.append(step)
                plans = [course_steps[x['id']][0]['plan'] for x in steps if x['id'] in course_steps]
                units.append(dict(id=u['no'], no=u['no'], title=u['title'], summary=u.get('note', ''),
                                  plan=u.get('plan') or ([min(p[0] for p in plans), max(p[1] for p in plans)] if plans else None),  # 교육과정이 정한 단원 일정이 있으면 그것
                                  stage=stage, steps=steps))
        extra = [dict(title=e['title'], note=e.get('note', ''), sessions=[dict(id=x['id'], title=x['title']) for x in e['sessions']])
                 for e in curriculum.get('extra', [])]
    else:
        stage_of = {uid: dict(order=j['order'], title=j['title']) for j in course['journey'] if j['order'] in STAGES for uid in j['units']}
        order = [uid for j in sorted(course['journey'], key=lambda j: j['order']) if j['order'] in STAGES for uid in j['units']]
        for unit in sorted((u for u in course['units'] if u['id'] in stage_of), key=lambda u: order.index(u['id'])):
            units.append(dict(id=unit['id'], title=unit['title'], summary=unit['summary'], plan=unit['plan'], stage=stage_of[unit['id']],
                              steps=[lesson_step(s) for s in unit['steps']]))
        extra, curriculum = [], None
    # 11/03 드라이브 링크: source_manifest.json 의 folderKey(= 문서가 있는 폴더의 드라이브 fileId = 웹 주소 resourceKey). 그 폴더를 드라이브에서 연다
    # 빠지거나 어긋나면 빌드를 멈춘다: 근거 문서마다 manifest 항목·folderKey 가 있고, 폴더·파일 이름이 index 와 같고, 같은 폴더는 같은 키
    manifest = {x['id']: x for x in json.loads((APP / 'source_manifest.json').read_text(encoding='utf-8'))['documents']}
    problems, folder_key = [], {}
    for k in sorted(used_docs):
        d, m = docs[k], manifest.get(k)
        if not m:
            problems.append(f'{k}: source_manifest.json 에 없음'); continue
        if not m.get('folderKey'):
            problems.append(f'{k}: folderKey(드라이브 폴더 링크) 없음 — docs-check 결과로 채울 것')
        if m.get('folder') != d.get('folder', '') or m.get('file') != d['file']:
            problems.append(f"{k}: manifest {m.get('folder')}/{m.get('file')} ≠ index {d.get('folder', '')}/{d['file']}")
        if m.get('folderKey') and folder_key.setdefault(m['folder'], m['folderKey']) != m['folderKey']:
            problems.append(f"{k}: 같은 폴더 '{m['folder']}' 인데 folderKey 가 다름")
    if problems:
        raise SystemExit('드라이브 링크 검사 실패:\n  ' + '\n  '.join(problems))
    drive_keys = {k: manifest[k]['folderKey'] for k in used_docs}
    out = dict(
        format='momos-lms-v1-content',
        courseVersion=course['version'], sourceIndexedAt=index['generated_at'],
        units=units, extra=extra, curriculumVersion=curriculum['version'] if curriculum else None,
        filters={k: v for k, v in ((curriculum or {}).get('filters') or {}).items() if k in ('shift', 'position')},
        documents={k: dict(title=d['title'], type=d['type'], version=d['version'], revised=d['revised_at'], status=d['status'], file=d['file'], folder=d.get('folder', ''), **({'drive': drive_keys[k]} if k in drive_keys else {}))
                   for k, d in docs.items() if k in used_docs},
        sections=used_sections,
        photos=dict(sorted(photos.items())),
    )
    if (curriculum or {}).get('retiredSessions'):
        out['redirects'] = {s['id']: dict(step=s['redirect'], keyPoint=s['keyPoint'])
                            for s in curriculum['retiredSessions'] if s.get('redirect')}
        out['retiredSteps'] = {s['id']: dict(id=s['id'], title=lessons[s['id']]['title'],
            checks=[c['text'] for c in (lessons[s['id']].get('keyPoints') or lessons[s['id']]['checks'])])
            for s in curriculum['retiredSessions']}
    if not write:
        return out
    # 지점별 사진 메타데이터도 분리한다. 같은 사진의 마린 캡션이 본점 캡션을 덮지 않는다.
    branches = {}
    for ident, spec in ((curriculum or {}).get('branches') or {}).items():
        local = {**curriculum, **spec, 'branch': ident, 'branches': {}, 'extra': spec.get('extra', [])}
        branches[ident] = main(local, write=False)
        branches[ident].update(branch=ident, branchName=spec['name'])
    if branches:
        out['branches'] = branches
    photo_files = set()
    for _, c in branch_contents(out):
        for p in (c.get('photos') or {}).values():
            photo_files.add(Path(p['src']).name)
            photo_files.update(v['file'] for v in p.get('variants', []))
            if p.get('zoom'):
                photo_files.add(p['zoom']['file'])
    # 현재 교육과 승인된 이전 이력의 근거 사진을 보존한다. 이력용 사진은 교육 화면에는 추가하지 않는다.
    history_log = APP / 'source_log.json'
    if history_log.exists():
        for entry in json.loads(history_log.read_text(encoding='utf-8')).get('entries', []):
            for photo in entry.get('retainedPhotos', []):
                src = photo.get('src', '')
                if not re.fullmatch(r'v1_photos/[0-9a-f]{12,40}\.jpg', src):
                    raise ValueError(f'이력 보존 사진 경로가 올바르지 않습니다: {src}')
                photo_files.add(Path(src).name)
    # 공통 이수 연결 검사는 교육별 실행 시점 검사 뒤, 결과를 쓰기 전에 한 번 한다.
    validate_common_credits(lesson_data, docs, manifest)
    out_dir = APP / 'v1_photos'
    write_photo_assets(photo_files, images_dir, out_dir)
    (APP / 'v1_content.json').write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    write_source_sections(index, manifest)
    print('v1_content.json:', sum(len(u['steps']) for u in units), 'steps,', len(out['documents']), 'documents,', len(out['sections']), 'sections,', len(out['photos']), 'photos')


if __name__ == '__main__':
    main()
