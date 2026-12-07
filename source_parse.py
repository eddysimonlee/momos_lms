"""원본 매뉴얼(docx)을 문서·절 단위로 읽어 JSON 색인을 만든다.

사용법:  python3 source_parse.py <docx 폴더 또는 파일>... [-o source_index.json] [--summary]
        python3 source_parse.py --base <드라이브 ST_매장사업부 폴더> [--images source_images]
          → source_manifest.json 에 적힌 문서(폴더/파일)만 읽어 색인을 다시 만든다. 사람마다 같은 색인이 나온다.
            파일이 없거나 내용(sha1)이 기준과 다르면 알려 준다(원본이 바뀌었다는 뜻 — 업무문서 반영 절차).

모모스 본점 매뉴얼은 공통 템플릿(표지 → 개정 이력 → 메타데이터 → 목차 → 번호 절)을 따른다.
이 스크립트는 그 뼈대를 그대로 읽어 다음을 뽑는다.
  document : 파일명·제목·문서 유형(SOP/GUI/FRM)·판본·개정일·상태 등 메타데이터, 개정 이력
  section  : 절 번호·제목·형태(기준표/단계표/서술/기록양식)·단락·표·사진 수·본문 해시·개체 후보
해시는 절 본문(단락 + 표 셀 글자)으로 계산하므로, 다음에 다시 돌렸을 때 해시가 바뀐 절만
"내용이 바뀐 절"이다. LLM은 쓰지 않는다. python-docx 만 필요하다.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

try:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
except ImportError:  # pragma: no cover
    sys.exit('python-docx 가 필요합니다:  pip install python-docx')

HEADING_STYLES = {'SOP 주제목', 'SOP 하위절', 'SOP STEP',
                  'Heading 1', 'Heading 2', 'Heading 3', 'GUI 장 제목', 'GUI 소제목'}  # 261021~ 문서는 워드 기본 제목·GUI 서식을 쓴다
NUMBERED = re.compile(r'^(\d+(?:\.\d+)*)\.?\s+(.+)$')
BLIP = './/{http://schemas.openxmlformats.org/drawingml/2006/main}blip'
EMBED = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed'
DOCPR = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr'
IMAGES_DIR = None  # --images 로 지정하면 절마다 사진을 꺼내 <id>.jpg 로 저장한다(교육 화면의 사진 출처)
IMAGE_POLICY = 'image-v3-webp-20261207'  # 설정 변경도 자산 지문에 포함: 과거 960px JPEG를 재사용하지 않는다.
_PICTURE_ASSETS = {}  # 공통 문서·같은 그림의 반복 인용은 한 번만 인코딩한다.
TYPE_WORDS = {'SOP': '작업 절차서', 'GUI': '업무 가이드', 'FRM': '기록 양식'}


def nfc(s):
    return unicodedata.normalize('NFC', s or '')


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def _text(el):
    return nfc(''.join(t.text or '' for t in el.iter(W + 't'))).strip()


def picture_transform(blip):
    """같은 media 파일도 Word의 사용 위치마다 회전·자르기가 다르다."""
    a = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    pic = next((p for p in blip.iterancestors() if p.tag.endswith('}pic')), None)
    if pic is None:
        return dict(rotation=0, flipH=False, flipV=False, crop={})
    xf, rect = pic.find('.//' + a + 'xfrm'), pic.find('.//' + a + 'srcRect')
    return dict(rotation=(float(xf.get('rot', '0')) / 60000) % 360 if xf is not None else 0,
                flipH=xf is not None and xf.get('flipH') in ('1', 'true'),
                flipV=xf is not None and xf.get('flipV') in ('1', 'true'),
                crop={k: int(v) for k, v in (rect.attrib if rect is not None else {}).items() if int(v)})


def picture_assets(blob, transform, crop=True):
    """원본보다 키우지 않는 반응형 화면본과 클릭 시에만 받는 확대본. 기존 이력 JPG는 별도 유지."""
    from PIL import Image, ImageOps
    from pathlib import Path
    import io
    policy = dict(transform, crop=transform['crop'] if crop else {})
    ident = hashlib.sha1(blob + json.dumps([IMAGE_POLICY, policy], sort_keys=True).encode()).hexdigest()[:20]
    cache_key = (str(IMAGES_DIR), ident)
    cached = _PICTURE_ASSETS.get(cache_key)
    if cached and all((Path(IMAGES_DIR) / v['file']).exists() for v in [*cached['variants'], cached['zoom']]):
        return cached
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(blob))).convert('RGBA')
    rect = policy['crop']
    if rect:
        w, h = im.size
        box = (round(w * rect.get('l', 0) / 100000), round(h * rect.get('t', 0) / 100000),
               round(w * (1 - rect.get('r', 0) / 100000)), round(h * (1 - rect.get('b', 0) / 100000)))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError('원본 사진의 자르기 범위를 확인하세요.')
        # 음수 자르기는 Word의 바깥 여백이다. 검은 영역을 만들지 않는다.
        cut = Image.new('RGBA', (box[2] - box[0], box[3] - box[1]), 'white')
        cut.alpha_composite(im, (-box[0], -box[1]))
        im = cut
    if policy['flipH']:
        im = ImageOps.mirror(im)
    if policy['flipV']:
        im = ImageOps.flip(im)
    if policy['rotation']:
        im = im.rotate(-policy['rotation'], expand=True, resample=Image.Resampling.BICUBIC, fillcolor='white')
    bg = Image.new('RGB', im.size, 'white'); bg.paste(im, mask=im.getchannel('A')); im = bg
    # PNG 컨테이너에 들어 있는 현장 사진까지 무손실로 저장하면 수 MB로 커진다.
    # 문자/도표의 넓은 흰 배경·적은 색을 구분하고, 사진은 고품질 WebP로 제공한다.
    from collections import Counter
    sample = im.copy(); sample.thumbnail((128, 128))
    samples = sample.tobytes()
    pixels = list(zip(samples[::3], samples[1::3], samples[2::3]))
    white = sum(min(p) >= 242 for p in pixels) / len(pixels)
    lossless = Image.open(io.BytesIO(blob)).format == 'PNG' and (white >= .4 or len(Counter(pixels)) <= 512 or sample.entropy() < 5.5)
    directory = Path(IMAGES_DIR)
    def save(label, size, budget):
        dest = directory / f'{ident}-{label}.webp'
        view = im.copy(); view.thumbnail(size, Image.Resampling.LANCZOS)
        if not dest.exists() or dest.stat().st_size > budget and dest.read_bytes()[12:16] == b'VP8L':
            out = io.BytesIO()
            view.save(out, 'WEBP', lossless=lossless, quality=90 if label == 'zoom' else 86, method=4)
            # 사진이 섞인 안내 그림은 무손실 파일이 수 MB일 수 있다.
            # 이때 해상도를 낮추는 대신 품질94로 저장한다. 단순 문자/도표는 무손실 유지.
            if out.tell() > budget:
                out = io.BytesIO(); view.save(out, 'WEBP', quality=94 if lossless else 80, method=4)
            dest.write_bytes(out.getvalue())
        return dict(file=dest.name, width=view.width, height=view.height, bytes=dest.stat().st_size,
                    lossless=dest.read_bytes()[12:16] == b'VP8L')
    variants = []
    for width in (480, 960, 1440):
        size = (min(width, im.width), min(round(im.height * min(1, width / im.width)), 2560))
        # 작은 원본의 같은 크기 파일을 여러 개 만들지 않는다.
        if variants and (variants[-1]['width'], variants[-1]['height']) == size:
            continue
        variants.append(save(str(width), size, 200 * 1024))
    zoom = save('zoom', (2560, 2560), 500 * 1024)
    result = dict(policy=IMAGE_POLICY, id=ident, width=im.width, height=im.height,
                  variants=variants, zoom=zoom, lossless=all(v['lossless'] for v in [*variants, zoom]), transform=policy)
    _PICTURE_ASSETS[cache_key] = result
    return result


def photos_in(element, document, near=''):
    """요소 안의 사진을 문서 순서대로 꺼낸다. id = 원본 이미지 바이트의 sha1 앞 12자리(같은 사진이면 같은 id).
    near = 사진 설명 후보: 사진이 든 표 행의 글자 → 사진이 든 단락의 글자 → 바로 앞 단락(near 인자) 순."""
    out = []
    for blip in element.findall(BLIP):
        part = document.part.related_parts.get(blip.get(EMBED))
        if part is None:
            continue
        blob = part.blob
        pid = hashlib.sha1(blob).hexdigest()[:12]
        anc, alt = blip.getparent(), ''
        while anc is not None and not alt:
            pr = anc.find(DOCPR)
            if pr is not None:
                alt = nfc(pr.get('descr') or pr.get('title') or '').strip()
                break
            anc = anc.getparent()
        w = h = None
        try:
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(blob))
            w, h = im.size
            if IMAGES_DIR:
                dest = os.path.join(IMAGES_DIR, pid + '.jpg')
                if not os.path.exists(dest):
                    if im.mode in ('RGBA', 'LA', 'P'):
                        im = im.convert('RGBA')
                        bg = Image.new('RGB', im.size, 'white')
                        bg.paste(im, mask=im.split()[-1])
                        im = bg
                    im = im.convert('RGB')
                    im.thumbnail((960, 960))
                    im.save(dest, 'JPEG', quality=80, optimize=True)
        except Exception:  # 그림이 아닌 개체(EMF 등)는 크기 없이 기록만
            pass
        # 사진 설명 후보: 사진이 표 안에 있으면 그 행(예: '킨토 (흰색·다크그레이) / 제과류 1~2개'),
        # 아니면 사진이 든 단락의 글자, 그것도 없으면 바로 앞 단락(near 인자).
        # (예전에는 셀 안의 빈 단락을 먼저 집어 표 사진의 설명이 비고 절 제목으로 채워졌다)
        item = {'id': pid, 'w': w, 'h': h, 'alt': alt}
        transform = picture_transform(blip)
        if w and h and IMAGES_DIR:
            item['image'] = picture_assets(blob, transform)
            if transform['crop']:
                item['fullImage'] = picture_assets(blob, transform, crop=False)
        tr = next((a for a in blip.iterancestors() if a.tag == W + 'tr'), None)
        para = next((a for a in blip.iterancestors() if a.tag == W + 'p'), None)
        if tr is not None:
            tcs = tr.findall(W + 'tc')
            cells = [_text(tc) for tc in tcs]
            tc = next((a for a in blip.iterancestors() if a.tag == W + 'tc'), None)
            tbl = tr.getparent()
            head = tbl.find(W + 'tr') if tbl is not None else None
            item['row'] = {'header': [_text(h) for h in head.findall(W + 'tc')] if head is not None and head is not tr else [],
                           'cells': cells, 'col': tcs.index(tc) if tc in tcs else None}
            text = ' / '.join(t for t in cells if t)
        else:
            text = _text(para) if para is not None else ''
        item['near'] = (text or near)[:120]
        out.append(item)
    return out


def blocks(document):
    for child in document.element.body.iterchildren():
        if child.tag.endswith('}p'):
            yield 'p', Paragraph(child, document)
        elif child.tag.endswith('}tbl'):
            yield 't', Table(child, document)


def table_rows(table):
    rows = []
    for r in table.rows:
        cells, prev = [], object()
        for c in r.cells:  # 병합 셀은 같은 객체가 반복되므로 한 번만
            if c._tc is prev:
                continue
            prev = c._tc
            cells.append(nfc(c.text).strip())
        rows.append(cells)
    return rows


def layout_parts(table):
    """칸 안에 표가 있거나(중첩 표), 한 줄짜리 표에 사진이 든 경우 = 배치용 표. 그 밖에는 None."""
    tc_tag = W + 'tc'
    cells, seen = [], set()
    for r in table.rows:
        for c in r.cells:
            if id(c._tc) in seen:
                continue
            seen.add(id(c._tc)); cells.append(c)
    nested = any(c._tc.find(W + 'tbl') is not None for c in cells)
    pictures = len(table._tbl.findall(BLIP))
    if not nested and not (len(table.rows) == 1 and pictures):
        return None
    out = {'paragraphs': [], 'tables': []}
    for c in cells:
        has_pic = c._tc.find(BLIP) is not None
        for child in c._tc.iterchildren():
            if child.tag == W + 'p':
                t = _text(child)
                if t and (not has_pic or re.search(r'다[.)」]?$', t) or re.match(r'[①-⑳㉑-㉟]', t)):  # 사진 칸의 짧은 설명은 빼고, 절차 단계(①…)·문장(…한다.)은 남긴다
                    out['paragraphs'].append(t)
            elif child.tag == W + 'tbl':
                inner = Table(child, c)
                rows = table_rows(inner)
                if rows:
                    out['tables'].append({'header': rows[0], 'rows': rows[1:]})
    return out


def kv_table(rows):
    """'메타 항목 | 값 | 메타 항목 | 값' 꼴을 dict 로."""
    out = {}
    for r in rows[1:] if rows and rows[0] and rows[0][0] == '메타 항목' else rows:
        for i in range(0, len(r) - 1, 2):
            if r[i]:
                out[r[i]] = r[i + 1]
    return out


def classify(doc_type, title, paragraphs, tables):
    if doc_type == 'FRM':
        return '기록양식'
    if tables:
        header = ' '.join(tables[0]['header'])
        if '단계' in header or '순서' in header:
            return '단계표'
        if sum(len(p) for p in paragraphs) < 200:
            return '기준표'
        return '서술+표'
    return '서술'


def parse(path):
    document = docx.Document(path)
    fn = nfc(os.path.basename(path))
    if not fn.lower().endswith('.docx'):
        fn += '.docx'  # 확장자 없이 받은 원본(내용은 docx)
    doc = {'file': fn, 'folder': nfc(os.path.basename(os.path.dirname(os.path.abspath(path)))),  # 원본 폴더(업무 분류)
           'title': None, 'type': None, 'cover': {}, 'metadata': {}, 'revisions': [], 'sections': []}
    m = re.search(r'_(SOP|GUI|FRM)', fn)
    doc['type'] = m.group(1) if m else None

    sections, cur = [], None

    def new_section(no, title, level):
        return {'no': no, 'title': title, 'level': level, 'paragraphs': [], 'tables': [], 'images': 0, 'photos': []}

    # 본문 시작점: '목차' 뒤에는 목차 항목(번호 줄)이 이어지고, 그 다음에 문서명과 본문 절이 다시 나온다.
    # 첫 '문장'(번호 없고 마침표/'~다'로 끝나는 줄) 바로 앞의 마지막 '1. 목적' 줄부터가 본문이다.
    paras = [nfc(p.text).strip() for p in document.paragraphs]
    toc_at = next((i for i, t in enumerate(paras) if t == '목차'), -1)
    body_start = toc_at + 1
    if toc_at >= 0:
        first_sentence = next((i for i in range(toc_at + 1, len(paras))
                               if paras[i] and not NUMBERED.match(paras[i]) and (paras[i].endswith(('.', '다', '요', ')')) or len(paras[i]) > 40)), len(paras))
        ones = [i for i in range(toc_at + 1, first_sentence) if NUMBERED.match(paras[i]) and NUMBERED.match(paras[i]).group(1) == '1']
        if ones:
            body_start = ones[-1]
        # 목차 사이에 사진 자리표시자·설명 문장이 끼어 있어도 본문으로 오인하지 않는다.
        # 같은 '1. …' 제목이 일반 문단 목차 뒤에 정식 제목 스타일로 반복되면 그곳이 본문이다.
        for i in range(toc_at + 1, len(paras)):
            match = NUMBERED.match(paras[i])
            style = document.paragraphs[i].style.name
            if (match and match.group(1) == '1'
                    and (style in HEADING_STYLES or style.startswith('GUI 소제목'))
                    and paras[i] in paras[toc_at + 1:i]):
                body_start = i
                break
    toc_titles = set(paras[toc_at + 1:body_start]) if toc_at >= 0 else set()
    toc_parent = ''
    phase = 'front'
    pidx = -1
    last_text = ''  # 사진 바로 앞의 본문 단락(사진 설명 후보)
    manufacturing_steps = False

    for kind, b in blocks(document):
        if kind == 'p':
            pidx += 1
            if pidx >= body_start:
                phase = 'body'
        if kind == 't':
            rows = table_rows(b)
            if not rows:
                continue
            first = rows[0][0] if rows[0] else ''
            if phase != 'body':
                if first == '문서번호':
                    for r in rows:
                        for i in range(0, len(r) - 1, 2):
                            if r[i]:
                                doc['cover'][r[i]] = r[i + 1]
                elif first == '차수':
                    for r in rows[1:]:
                        if any(r):
                            doc['revisions'].append(dict(zip(['rev', 'date', 'note', 'author', 'approver'], r + [''] * 5)))
                elif first == '메타 항목':
                    doc['metadata'] = kv_table(rows)
                elif len(rows) == 1 and len(rows[0]) == 1 and not doc['title']:
                    doc['title'] = rows[0][0]
                continue
            if cur is None:
                cur = new_section('0', '(머리말)', 0)
                sections.append(cur)
            layout = layout_parts(b)
            if layout is not None:
                # 배치용 표(칸 안에 표·사진을 넣어 나란히 놓은 것, 예: '기준표+배합표 | 제조 완료 모습'):
                # 바깥 표는 버리고, 칸 안의 표는 표로, 글은 단락으로 싣는다. 사진 칸의 글(사진 설명)은 단락에서 뺀다.
                cur['paragraphs'] += layout['paragraphs']
                cur['tables'] += layout['tables']
            else:
                cur['tables'].append({'header': rows[0], 'rows': rows[1:]})
            cur['images'] += len(b._tbl.findall(BLIP))
            cur['photos'] += photos_in(b._tbl, document, last_text)
            continue

        text = nfc(b.text).strip()
        style = b.style.name if b.style is not None else ''
        imgs = len(b._p.findall(BLIP))
        if phase != 'body':
            continue
        if text == doc['title'] and cur is None:
            continue  # 본문 앞의 문서명 반복
        mnum = NUMBERED.match(text)
        is_heading = bool(text) and (style in HEADING_STYLES or style.startswith('GUI 소제목') or (mnum and len(text) < 70 and style in ('Normal', 'SOP 본문')
                                                                      and not text.endswith(('.', '다', '요'))))
        # 제조 순서 안의 '5. 식힌 연유 …'처럼 줄이 이어지거나 마침표 없는 지시문도 본문이다.
        # SOP 본문 스타일의 단일 작업 번호만 제한하며, 정식 제목·목차 제목·6.2 같은 절은 유지한다.
        if manufacturing_steps and style == 'SOP 본문' and mnum and mnum.group(1).isdigit() and text not in toc_titles:
            is_heading = False
        if is_heading:
            manufacturing_steps = text.replace(' ', '') == '제조순서'
            if mnum:
                no, title = mnum.group(1), mnum.group(2).strip()
            else:
                no, title = '', text
            # 목차 절 안의 일반 서식 예시 번호(1~10)는 문서의 1~10장과 구분한다.
            # 원본 제목·표는 그대로 두고, 색인의 주소만 4.9.1 같은 하위 번호로 만든다.
            if (toc_titles and text not in toc_titles and style in ('Normal', 'SOP 본문')
                    and no.isdigit() and '.' in toc_parent):
                no = toc_parent + '.' + no
            else:
                toc_parent = no
            cur = new_section(no, title, no.count('.') + 1 if no else 1)
            sections.append(cur)
            last_text = text
            continue
        if cur is None:
            cur = new_section('0', '(머리말)', 0)
            sections.append(cur)
        if text:
            cur['paragraphs'].append(text)
            if text.replace(' ', '') == '제조순서':
                manufacturing_steps = True
        cur['images'] += imgs
        cur['photos'] += photos_in(b._p, document, last_text)
        if text:
            last_text = text

    md = doc['metadata']
    if not doc['title']:
        # 261020~ 표지: 'MOMOS COFFEE' 브랜드 줄 바로 다음 줄이 문서명이다.
        brand = next((i for i, t in enumerate(paras[:body_start]) if t.upper() == 'MOMOS COFFEE'), None)
        if brand is not None:
            doc['title'] = next((t for t in paras[brand + 1:body_start] if t), '')
    doc['title'] = doc['title'] or fn
    tw = md.get('문서 유형', '')
    for k, v in TYPE_WORDS.items():
        if k in tw or v in tw:
            doc['type'] = k
    doc['status'] = md.get('문서 상태')
    doc['site'] = md.get('적용 사업장')
    doc['audience'] = md.get('대상자')
    doc['doc_no'] = doc['cover'].get('문서번호') or None
    doc['enacted_at'] = doc['cover'].get('제정일') or None
    doc['effective_at'] = md.get('시행일')
    doc['related_sop'] = md.get('관련 SOP') or None
    doc['equipment'] = md.get('관련 설비') or None
    doc['keywords'] = [k.strip() for k in re.split(r'[·,]', md.get('키워드', '')) if k.strip()]
    if doc['revisions']:
        last = doc['revisions'][-1]
        doc['version'] = last['rev'].replace('편집본 ', '')
        doc['revised_at'] = last['date']
    else:
        doc['version'] = doc['revised_at'] = None
    doc['file_sha1'] = hashlib.sha1(open(path, 'rb').read()).hexdigest()

    for s in sections:
        body = '\n'.join(s['paragraphs'] + ['\t'.join(c for r in [t['header']] + t['rows'] for c in r) for t in s['tables']])
        s['chars'] = len(body.replace('\n', '').replace('\t', ''))
        s['hash'] = hashlib.sha1(body.encode('utf-8')).hexdigest()[:12]
        s['kind'] = classify(doc['type'], s['title'], s['paragraphs'], s['tables'])
        ents = []
        for t in s['tables']:
            if s['kind'] in ('기준표', '단계표') or (t['header'] and t['header'][0] in ('용어', '항목', '시설', '공간', '포지션명', '창고명', '비품·설비')):
                ents += [r[0] for r in t['rows'] if r and r[0] and len(r[0]) <= 20 and not r[0].isdigit()]
        s['entities'] = sorted(set(ents))
    doc['sections'] = sections
    doc['id'] = re.sub(r'[^0-9A-Za-z가-힣]+', '-', re.sub(r'_\d{6}|_(SOP|GUI|FRM).*$|\.docx$', '', fn)).strip('-')
    return doc


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('paths', nargs='*')
    ap.add_argument('--base', help='드라이브 ST_매장사업부 폴더(로컬 사본). source_manifest.json 의 문서만 읽는다')
    ap.add_argument('--manifest', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'source_manifest.json'))
    ap.add_argument('-o', '--out', default='source_index.json')
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--images', help='절별 사진을 <id>.jpg 로 꺼낼 폴더 (v1_build.py 가 교육 화면에 싣는다)')
    a = ap.parse_args()
    if not a.paths and not a.base:
        ap.error('docx 폴더·파일 또는 --base 를 주세요')
    global IMAGES_DIR
    if a.images:
        os.makedirs(a.images, exist_ok=True)
        IMAGES_DIR = a.images
    files, folders, ids, notes, manifest_updated = [], {}, {}, [], ''
    if a.base:
        # 맥은 한글 파일 이름을 NFD 로 준다: NFC 로 맞춰 찾는다
        found = {}
        for r, _, fs in os.walk(a.base):
            for f in fs:
                found[nfc(os.path.relpath(os.path.join(r, f), a.base)).replace(os.sep, '/')] = os.path.join(r, f)
        with open(a.manifest, encoding='utf-8') as fh:
            mf = json.load(fh)
        manifest, manifest_updated = mf['documents'], mf.get('updated', '')
        for m in manifest:
            rel = nfc(f"{m['folder']}/{m['file']}")
            if rel not in found:
                notes.append(f"없음: {rel}"); continue
            with open(found[rel], 'rb') as fh:
                if m.get('sha1') and hashlib.sha1(fh.read()).hexdigest() != m['sha1']:
                    notes.append(f"기준과 내용이 다름(원본이 바뀜): {rel}")
            files.append(found[rel]); folders[found[rel]] = nfc(m['folder'])
            # 공통 원본으로 합쳐져 같은 파일을 인용해도 각 기존 문서 ID를 보존한다.
            # 파일 경로를 키로 쓰면 마지막 지점의 ID가 앞 지점까지 덮어쓴다.
            if m.get('id'): ids[len(files) - 1] = m['id']
        if notes:
            print('\n'.join(notes), file=sys.stderr)
        if any(n.startswith('없음') for n in notes):
            sys.exit('source_manifest.json 의 문서가 폴더에 없습니다. 드라이브 폴더를 다시 받거나 이재현에게 알리세요.')
    for p in a.paths:
        if os.path.isdir(p):
            import zipfile  # 확장자가 빠진 docx 도 읽는다
            files += sorted(os.path.join(p, f) for f in os.listdir(p) if not f.startswith(('~$', '.')) and os.path.isfile(os.path.join(p, f))
                            and (f.lower().endswith('.docx') or ('.' not in f and zipfile.is_zipfile(os.path.join(p, f)))))
        else:
            files.append(p)
    docs = []
    for f in files:
        docs.append(parse(f))
        if a.images:
            print(f'색인 {len(docs)}/{len(files)}: {os.path.basename(f)}', flush=True)
    from v1_build import execution_timing_draft
    for i, (f, d) in enumerate(zip(files, docs)):
        if f in folders:
            d['folder'] = folders[f]  # 기준 폴더 아래 경로(source_manifest 의 folder)
        if i in ids:
            d['id'] = ids[i]
        d['timingReview'] = execution_timing_draft(d)
    out = {'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'documents': docs}
    if a.base:
        # 사람마다 같은 색인: 문서 순서 = source_manifest.json 순서, 색인 시각 = manifest 의 updated(기준 폴더를 맞춘 날)
        out['generated_at'] = manifest_updated
    with open(a.out, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    if a.summary:
        for d in docs:
            print(f"{d['id']} | {d['type']} | {d['title']} | {d['version']} {d['revised_at']} | 상태 {d['status']} | 절 {len(d['sections'])}")
            for s in d['sections']:
                print(f"   {s['no']:7s} {s['title'][:34]:36s} {s['kind']:5s} {s['chars']:5d}자 표{len(s['tables'])} 사진{s['images']} {s['hash']}  {('·'.join(s['entities']))[:60]}")
    print(f"→ {a.out}: 문서 {len(docs)}편, 절 {sum(len(d['sections']) for d in docs)}개")


if __name__ == '__main__':
    main()
