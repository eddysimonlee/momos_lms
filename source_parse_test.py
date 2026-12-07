"""원본 절과 절 안의 번호 예시를 구분한다. 실제 업무문서 없이 만든 DOCX로 확인한다."""
import tempfile
import unittest
import contextlib
import io
import json
import sys
from pathlib import Path
from unittest import mock

from docx import Document
import source_parse


class PictureAssetTests(unittest.TestCase):
    def blob(self, size=(12, 8)):
        from PIL import Image
        im = Image.new('RGB', size, 'white')
        for y in range(size[1]):
            for x in range(size[0]):
                im.putpixel((x,y), (240,0,0) if x < size[0]//2 else (0,0,240))
        out=io.BytesIO(); im.save(out,'PNG'); return out.getvalue(), im

    def test_word_rotations_match_clockwise_pixels_and_never_upscale(self):
        from PIL import Image
        blob, im = self.blob()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(source_parse,'IMAGES_DIR',tmp):
            for rotation, transpose in [(90,Image.Transpose.ROTATE_270),(180,Image.Transpose.ROTATE_180),(270,Image.Transpose.ROTATE_90)]:
                result=source_parse.picture_assets(blob,dict(rotation=rotation,flipH=False,flipV=False,crop={}))
                actual=Image.open(Path(tmp)/result['zoom']['file']).convert('RGB')
                expected=im.transpose(transpose)
                self.assertEqual(actual.size,expected.size); self.assertEqual(actual.tobytes(),expected.tobytes())
                self.assertEqual(len(result['variants']),1)
                self.assertEqual(actual.size,(result['width'],result['height']))

    def test_per_use_crop_and_full_view_are_distinct_and_negative_crop_is_white(self):
        from PIL import Image
        blob,im=self.blob()
        transform=dict(rotation=0,flipH=False,flipV=False,crop={'l':50000})
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(source_parse,'IMAGES_DIR',tmp):
            cropped=source_parse.picture_assets(blob,transform)
            full=source_parse.picture_assets(blob,transform,crop=False)
            self.assertNotEqual(cropped['id'],full['id']);self.assertEqual(cropped['width'],6);self.assertEqual(full['width'],12)
            self.assertEqual(Image.open(Path(tmp)/cropped['zoom']['file']).getpixel((0,0)),(0,0,240))
            transform['crop']={'l':-50000}
            padded=source_parse.picture_assets(blob,transform)
            actual=Image.open(Path(tmp)/padded['zoom']['file'])
            self.assertEqual(actual.size,(18,8));self.assertEqual(actual.getpixel((0,0)),(255,255,255))

    def test_policy_change_invalidates_existing_assets_and_png_is_lossless(self):
        from PIL import Image
        blob,im=self.blob();transform=dict(rotation=0,flipH=False,flipV=False,crop={})
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(source_parse,'IMAGES_DIR',tmp):
            first=source_parse.picture_assets(blob,transform)
            self.assertTrue(first['lossless'])
            self.assertEqual(Image.open(Path(tmp)/first['zoom']['file']).convert('RGB').tobytes(),im.tobytes())
            self.assertEqual(source_parse.picture_assets(blob,transform),first)
            with mock.patch.object(source_parse,'IMAGE_POLICY','test-new-policy'):
                self.assertNotEqual(first['id'],source_parse.picture_assets(blob,transform)['id'])

    def test_photographic_png_does_not_use_expensive_lossless_encoding(self):
        from PIL import Image
        import random
        rng=random.Random(42);im=Image.new('RGB',(128,128));im.putdata([tuple(rng.randrange(256) for _ in range(3)) for _ in range(128*128)])
        blob=io.BytesIO();im.save(blob,'PNG')
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(source_parse,'IMAGES_DIR',tmp):
            result=source_parse.picture_assets(blob.getvalue(),dict(rotation=0,flipH=False,flipV=False,crop={}))
            self.assertFalse(result['lossless']);self.assertLess(result['variants'][0]['bytes'],200*1024)

    def test_approved_full_towel_photo_and_marine_pos_readability_are_published(self):
        content=json.loads(Path('v1_content.json').read_text(encoding='utf-8'))
        domo=content['branches']['domoheon'];lesson=next(s for u in domo['units'] for s in u['steps'] if s['id']=='domoheon-floor-round')
        towel=next(domo['photos'][k] for k in lesson['photos'] if domo['photos'][k]['caption']=='용도별 행주·린넨 종합 사진')
        self.assertEqual((towel['width'],towel['height']),(1212,910))
        marine=content['branches']['marine'];lesson=next(s for u in marine['units'] for s in u['steps'] if s['id']=='marine-bakery-showcase')
        self.assertTrue(marine['photos'][lesson['photos'][0]]['readable'])

    def test_parser_preserves_raw_id_and_reads_word_transform_per_occurrence(self):
        from docx.oxml import OxmlElement
        doc=Document();doc.add_paragraph('5. 사진','Heading 1');blob,_=self.blob()
        shape=doc.add_picture(io.BytesIO(blob));shape._inline.graphic.graphicData.pic.spPr.xfrm.set('rot','5400000')
        crop=OxmlElement('a:srcRect');crop.set('l','25000');shape._inline.graphic.graphicData.pic.blipFill.append(crop)
        with tempfile.TemporaryDirectory() as tmp,mock.patch.object(source_parse,'IMAGES_DIR',tmp):
            path=Path(tmp)/'사진.docx';doc.save(path);photo=source_parse.parse(path)['sections'][0]['photos'][0]
        import hashlib
        self.assertEqual(photo['id'],hashlib.sha1(blob).hexdigest()[:12]);self.assertEqual(photo['image']['transform']['rotation'],90)
        self.assertEqual(photo['image']['transform']['crop'],{'l':25000});self.assertIn('fullImage',photo)

    def test_build_refreshes_stale_file_and_retains_history_asset(self):
        import v1_build as vb
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'source';dest=root/'out';source.mkdir();dest.mkdir()
            name='a'*20+'-960.webp';history='b'*12+'.jpg';old='c'*12+'.jpg'
            (source/name).write_bytes(b'new');(dest/name).write_bytes(b'old');(source/history).write_bytes(b'history');(dest/history).write_bytes(b'history');(dest/old).write_bytes(b'unused')
            vb.write_photo_assets({name,history},source,dest)
            self.assertEqual((dest/name).read_bytes(),b'new');self.assertEqual((dest/history).read_bytes(),b'history');self.assertFalse((dest/old).exists())


class SectionNumberTests(unittest.TestCase):
    def test_wrapped_manufacturing_instructions_stay_inside_their_recipe(self):
        from docx.enum.style import WD_STYLE_TYPE
        doc=Document()
        for name in ['SOP 본문','SOP STEP']:
            doc.styles.add_style(name,WD_STYLE_TYPE.PARAGRAPH)
        doc.add_paragraph('6.1 바닐라 연유','SOP STEP')
        doc.add_paragraph('제조 순서','SOP STEP')
        doc.add_paragraph('4. 얼음물에 냄비째 담근 후 저어주며 식힌다.','SOP 본문')
        doc.add_paragraph('5. 식힌 연유가 차가워지면, 한 병당 연유와 바닐라빈','SOP 본문')
        doc.add_paragraph('을 담아 휘핑한다.','SOP 본문')
        doc.add_paragraph('6. 완성된 연유를 숙성한 뒤 사용한다.','SOP 본문')
        doc.add_paragraph('6.2 말차 베이스','SOP STEP')
        doc.add_paragraph('제조 순서','SOP 본문')
        doc.add_paragraph('1. 재료를 넣는다.','SOP 본문')
        doc.add_paragraph('2. 속도 3, 30초 혼합','SOP 본문')
        doc.add_paragraph('7. 안전 및 주의사항','Heading 1')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'제조_SOP.docx';doc.save(path);parsed=source_parse.parse(path)
        self.assertEqual([(s['no'],s['title']) for s in parsed['sections']],
                         [('6.1','바닐라 연유'),('','제조 순서'),('6.2','말차 베이스'),('7','안전 및 주의사항')])
        self.assertEqual(len(parsed['sections'][1]['paragraphs']),4)
        self.assertIn('2. 속도 3, 30초 혼합',parsed['sections'][2]['paragraphs'])

    def test_common_file_preserves_every_manifest_document_id(self):
        # 지점 원본 여러 편이 공통 파일 하나로 이동해도 과거 인용/티켓 ID는 그대로다.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / '공통'
            folder.mkdir()
            doc = Document()
            doc.add_paragraph('1. 목적', 'Heading 1')
            doc.add_paragraph('공통 준비 기준을 확인한다.')
            doc.save(folder / '준비_GUI.docx')
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps(dict(updated='2026-12-01', documents=[
                dict(id=ident, folder='공통', file='준비_GUI.docx')
                for ident in ['original-root', 'original-marine', 'original-yeongdo', 'original-domo']
            ])), encoding='utf-8')
            out = root / 'index.json'
            with mock.patch.object(sys, 'argv', ['source_parse.py', '--base', str(root),
                                   '--manifest', str(manifest), '-o', str(out)]), contextlib.redirect_stdout(io.StringIO()):
                source_parse.main()
            index = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual([d['id'] for d in index['documents']],
                         ['original-root', 'original-marine', 'original-yeongdo', 'original-domo'])
        self.assertEqual(len({d['file_sha1'] for d in index['documents']}), 1)
        self.assertTrue(all(d['sections'][0]['paragraphs'] == ['공통 준비 기준을 확인한다.']
                            for d in index['documents']))

    def test_toc_placeholders_do_not_start_the_body(self):
        doc = Document()
        doc.add_paragraph('목차')
        doc.add_paragraph('1. 목적')
        doc.add_paragraph('4.3 보관 기준')
        doc.add_paragraph('[이미지 확인 필요: 현장 위치 사진]')
        doc.add_paragraph('5. 시설')
        doc.add_paragraph('목차 내 보충 안내입니다.')
        doc.add_paragraph('1. 목적', 'Heading 1')
        doc.add_paragraph('실제 업무 목적을 확인한다.')
        doc.add_paragraph('4.3 보관 기준', 'Heading 2')
        doc.add_paragraph('실제 보관 기준을 확인한다.')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '공간_안내_GUI.docx'
            doc.save(path)
            sections = source_parse.parse(path)['sections']
        self.assertEqual([s['no'] for s in sections], ['1', '4.3'])
        self.assertEqual(sections[1]['paragraphs'], ['실제 보관 기준을 확인한다.'])

    def test_numbered_examples_stay_under_their_toc_section(self):
        doc = Document()
        doc.add_paragraph('MOMOS COFFEE')
        doc.add_paragraph('고객 응대 기준')
        doc.add_paragraph('목차')
        headings = ['1. 목적', '4. 공통 행동 기준', '4.9 표현 비교 예시', '5. 컴플레인 응대 기준']
        for heading in headings:
            doc.add_paragraph(heading)
        doc.add_paragraph(headings[0], 'Heading 2')
        doc.add_paragraph('고객을 응대하는 업무의 기준을 안내한다.')
        doc.add_paragraph(headings[1], 'Heading 2')
        doc.add_paragraph(headings[2], 'Heading 2')
        doc.add_paragraph('상황에 맞는 표현을 비교한다.')
        for i in range(1, 11):
            doc.add_paragraph(f'{i}. 상황 {i}')
            table = doc.add_table(rows=3, cols=2)
            for row, values in zip(table.rows, [('기본 응대', f'기본 {i}'), ('디테일 응대', f'세심한 표현 {i}'), ('개선 포인트', f'배려 {i}')]):
                for cell, value in zip(row.cells, values):
                    cell.text = value
        doc.add_paragraph(headings[3])  # 목차에 있는 일반 서식 제목도 정상적인 장이다.
        doc.add_paragraph('불편을 경청하고 안내한다.')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '고객_응대_기준_GUI_261111.docx'
            doc.save(path)
            parsed = source_parse.parse(path)
        sections = {s['no']: s for s in parsed['sections']}
        self.assertEqual(len(sections), len(parsed['sections']))
        self.assertEqual(sections['1']['title'], '목적')
        self.assertEqual(sections['4']['title'], '공통 행동 기준')
        self.assertEqual(sections['5']['title'], '컴플레인 응대 기준')
        self.assertEqual(sections['4.9']['paragraphs'], ['상황에 맞는 표현을 비교한다.'])
        for i in range(1, 11):
            example = sections[f'4.9.{i}']
            self.assertEqual(example['title'], f'상황 {i}')
            self.assertEqual(example['tables'], [{'header': ['기본 응대', f'기본 {i}'], 'rows': [['디테일 응대', f'세심한 표현 {i}'], ['개선 포인트', f'배려 {i}']]}])

    def test_normal_headings_without_toc_keep_their_original_numbers(self):
        doc = Document()
        for heading, body in [('1. 목적', '목적을 안내한다.'), ('4.9 예시', '예시를 안내한다.'), ('5. 후속 절', '후속 내용을 안내한다.')]:
            doc.add_paragraph(heading)
            doc.add_paragraph(body)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '서식_GUI_261111.docx'
            doc.save(path)
            self.assertEqual([s['no'] for s in source_parse.parse(path)['sections']], ['1', '4.9', '5'])


class ExecutionTimingTests(unittest.TestCase):
    def test_confirmed_quantities_are_display_only_and_reject_stale_source_or_text(self):
        import copy
        import v1_build as vb
        doc=dict(id='d',file_sha1='raw-sha',sections=[dict(no='6',title='배합',paragraphs=['계량한다.'],tables=[dict(header=['재료','용량'],rows=[['소금','2g']])])])
        approval=dict(sourceSha1='raw-sha',approvedBy='확인자',approvedAt='2026-12-03',reason='사용자 확정',changes=[dict(kind='cell',section='6',table=1,row=1,column=2,asis='2g',tobe='3g')])
        manifest={'d':dict(sha1='raw-sha',confirmedSourceCorrections=approval)}
        before=copy.deepcopy(doc)
        shown=vb.confirmed_source_display({'d':doc},manifest)
        self.assertEqual(shown['d']['sections'][0]['tables'][0]['rows'][0][1],'3g')
        self.assertEqual(doc,before)
        approval['sourceSha1']='new-edition'
        with self.assertRaisesRegex(ValueError,'원본 판'):vb.confirmed_source_display({'d':doc},manifest)
        approval['sourceSha1']='raw-sha';approval['changes'][0]['asis']='1g'
        with self.assertRaisesRegex(ValueError,'AS-IS'):vb.confirmed_source_display({'d':doc},manifest)

    def setUp(self):
        import v1_build as vb
        self.vb = vb
        self.doc = dict(id='timing-fixture', sections=[dict(no='5', title='업무 절차', level=1,
            paragraphs=[], tables=[dict(header=['시점', '담당', '업무'], rows=[
                ['출근 직후', 'OP2', '장비 상태를 확인한다.'],
                ['퇴근 전', 'OP2', '부족 품목을 인계한다.']])])])
        self.docs = {self.doc['id']: self.doc}
        self.policy = dict(version=1, approvedLegacyLessons={})

    def test_draft_splits_source_rows_and_preserves_exact_anchors(self):
        import copy
        before = copy.deepcopy(self.doc)
        draft = self.vb.execution_timing_draft(self.doc)
        self.assertEqual([p['cites'] for p in draft['items']], [
            [['timing-fixture', '5', 't1:r1']], [['timing-fixture', '5', 't1:r2']]])
        self.assertEqual([p['signals']['phases'] for p in draft['items']], [['출근 직후'], ['퇴근 전']])
        self.assertEqual(draft['mixed'], 0)
        self.assertEqual(self.doc, before)
        lesson = dict(keyPoints=[dict(text=p['text'], cites=p['cites']) for p in draft['items']])
        self.vb.validate_execution_timing('new', lesson, self.docs, self.policy)

    def test_role_only_source_never_invents_a_clock_or_after_closing(self):
        doc = dict(id='water', sections=[dict(no='6.2', title='CL 관리', level=2,
                                             paragraphs=['물받침대를 씻고 완전히 말린다.'], tables=[])])
        draft = self.vb.execution_timing_draft(doc)
        point = draft['items'][0]
        self.assertEqual(point['signals'], dict(phases=[], clocks=[], roles=['CL']))
        self.assertTrue(point['text'].startswith('[CL]'))
        self.vb.validate_execution_timing('water', dict(keyPoints=[dict(text=point['text'], cites=point['cites'])]), {'water':doc}, self.policy)
        with self.assertRaisesRegex(ValueError, '원문에 없는'):
            self.vb.validate_execution_timing('water', dict(keyPoints=[dict(text='[영업 종료 후·CL] 물받침대를 씻는다.', cites=point['cites'])]), {'water':doc}, self.policy)

    def test_mixed_paragraph_requires_review_not_automatic_sentence_cutting(self):
        text = '출근 직후 장비를 점검하고 퇴근 전 부족 품목을 인계한다.'
        doc = dict(id='mixed', sections=[dict(no='5.1', title='OP2 업무', level=2, paragraphs=[text], tables=[])])
        draft = self.vb.execution_timing_draft(doc)
        self.assertEqual(len(draft['items']), 1)
        self.assertEqual(draft['items'][0]['sourceText'], text)
        self.assertTrue(draft['items'][0]['needsReview'])
        lesson = dict(keyPoints=[dict(text=draft['items'][0]['text'], cites=draft['items'][0]['cites'])])
        with self.assertRaisesRegex(ValueError, '시점 혼재'):
            self.vb.validate_execution_timing('mixed', lesson, {'mixed':doc}, self.policy)
        lesson['keyPoints'][0]['timing'] = dict(kind='overview', reason='OP2 전체 역할 개요', approvedBy='승인자')
        self.vb.validate_execution_timing('mixed', lesson, {'mixed':doc}, self.policy)

    def test_new_or_changed_questions_cannot_omit_labels_or_invent_timing(self):
        for text, cite, expected in [
            ('장비 상태를 확인한다.', ['timing-fixture','5','t1:r1'], '문항 앞'),
            ('[출근 직후·OP2] 18:00에 장비를 확인한다.', ['timing-fixture','5','t1:r1'], '원문에 없는'),
            ('[출근 직후·OP2] 장비를 확인한다.', ['timing-fixture','5'], '시점 혼재')]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, expected):
                self.vb.validate_execution_timing('new', dict(keyPoints=[dict(text=text,cites=[cite])]), self.docs, self.policy)

    def test_frozen_approval_stops_matching_when_cited_body_changes(self):
        lesson = dict(keyPoints=[dict(text='기존 승인 문구', cites=[['timing-fixture','5','t1:r1']])])
        policy = dict(version=1, approvedLegacyLessons={'old':self.vb.execution_fingerprint(lesson,self.docs)})
        self.vb.validate_execution_timing('old', lesson, self.docs, policy)
        self.doc['sections'][0]['tables'][0]['rows'][0][2] = '안전 상태도 확인한다.'
        with self.assertRaisesRegex(ValueError, '문항 앞'):
            self.vb.validate_execution_timing('old', lesson, self.docs, policy)
        with self.assertRaisesRegex(ValueError, '정책'):
            self.vb.validate_execution_timing('new', lesson, self.docs, None)

    def test_single_time_window_is_not_two_independent_tasks(self):
        self.assertEqual(self.vb.execution_signals('17:00 ~ 17:30 재고 조사')['clocks'], ['17:00~17:30'])
        doc = dict(id='range', sections=[dict(no='5', title='재고', paragraphs=['17:00~17:30 재고를 조사한다.'], tables=[])])
        draft = self.vb.execution_timing_draft(doc)
        self.assertEqual(draft['mixed'], 0)
        self.vb.validate_execution_timing('range', dict(keyPoints=[dict(text=draft['items'][0]['text'], cites=draft['items'][0]['cites'])]), {'range':doc}, self.policy)

    def test_unclear_source_is_flagged_and_parent_timing_is_inherited(self):
        doc = dict(id='unclear', sections=[dict(no='5',title='관리 절차',level=1,paragraphs=['기기 상태를 점검한다.'],tables=[]),
            dict(no='6',title='퇴근 전',level=1,paragraphs=[],tables=[]),
            dict(no='6.1',title='기기',level=2,paragraphs=['기기 상태를 점검한다.'],tables=[])])
        draft = self.vb.execution_timing_draft(doc)
        self.assertTrue(draft['items'][0]['unresolved'])
        self.assertEqual(draft['items'][0]['signals']['phases'], [])
        self.assertEqual(draft['items'][1]['signals']['phases'], ['퇴근 전'])
        lesson = dict(keyPoints=[dict(text=draft['items'][1]['text'],cites=draft['items'][1]['cites'])])
        self.vb.validate_execution_timing('parent',lesson,{'unclear':doc},self.policy)

    def test_index_drafts_use_stable_manifest_ids_after_common_source_remap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); folder=root/'공통';folder.mkdir()
            doc=Document();doc.add_paragraph('5. OP 점검','Heading 1');doc.add_paragraph('출근 직후 기기를 점검한다.');doc.save(folder/'점검_GUI.docx')
            mf=root/'manifest.json';mf.write_text(json.dumps(dict(updated='2026-12-03',documents=[dict(id=i,folder='공통',file='점검_GUI.docx') for i in ['old-a','old-b']])),encoding='utf-8')
            out=root/'index.json'
            with mock.patch.object(sys,'argv',['source_parse.py','--base',str(root),'--manifest',str(mf),'-o',str(out)]),contextlib.redirect_stdout(io.StringIO()):
                source_parse.main()
            documents=json.loads(out.read_text(encoding='utf-8'))['documents']
            self.assertEqual([d['timingReview']['items'][0]['cites'][0][0] for d in documents],['old-a','old-b'])

    def test_build_gate_blocks_a_new_unlabelled_question_before_writing_outputs(self):
        app=Path(__file__).parent
        real_read=Path.read_text
        before={f:(app/f).read_bytes() for f in ['v1_content.json','source_sections.json']}
        lessons=json.loads(real_read(app/'v1_lessons.json',encoding='utf-8'))
        lessons['lessons']['welcome-prep']['keyPoints'][0]['text']='수정된 출근 준비를 수행한다.'
        def read(path,*args,**kwargs):
            return json.dumps(lessons,ensure_ascii=False) if path==app/'v1_lessons.json' else real_read(path,*args,**kwargs)
        with mock.patch.object(Path,'read_text',read),self.assertRaisesRegex(ValueError,'실행 시점 검사 실패'):
            self.vb.main()
        for f,old in before.items():self.assertEqual((app/f).read_bytes(),old)


class ApprovedBranchViewTests(unittest.TestCase):
    def test_projection_is_copy_only_and_rejects_changed_source(self):
        import copy
        import v1_build as vb
        doc = dict(id='d', file_sha1='sha', sections=[dict(no='3', title='역할', hash='section-sha',
            paragraphs=['공통 원문'], tables=[])])
        rule = dict(sourceSha1='sha', approvedBy='채수민', approvedAt='2026-12-04', reason='지점별 발췌 승인',
            sections=[dict(ref='3', sourceHash='section-sha', paragraphs=['승인된 지점 발췌'])])
        before = copy.deepcopy(doc)
        shown = vb.approved_branch_views({'d': doc}, {'d': dict(sha1='sha', approvedBranchView=rule)})
        self.assertEqual(doc, before)
        self.assertEqual(shown['d']['sections'][0]['paragraphs'], ['승인된 지점 발췌'])
        self.assertEqual(shown['d']['sections'][0]['hash'], 'section-sha')
        bad = copy.deepcopy(rule); bad['sourceSha1'] = 'different'
        with self.assertRaisesRegex(ValueError, '원본 판'):
            vb.approved_branch_views({'d': doc}, {'d': dict(sha1='sha', approvedBranchView=bad)})
        bad = copy.deepcopy(rule); bad['sections'][0]['sourceHash'] = 'different'
        with self.assertRaisesRegex(ValueError, 'AS-IS'):
            vb.approved_branch_views({'d': doc}, {'d': dict(sha1='sha', approvedBranchView=bad)})

    def test_precise_context_preserves_legacy_fingerprint_input_and_finds_numeric_parent(self):
        import v1_build as vb
        doc = dict(id='d', sections=[
            dict(no='5', title='오픈 준비 업무', level=1, paragraphs=[], tables=[]),
            dict(no='5.4', title='OP1 오픈 업무', level=2, paragraphs=[], tables=[]),
            dict(no='5.4.3', title='바 세팅', level=3, paragraphs=[], tables=[]),
            dict(no='', title='① 패드 배치', level=1, paragraphs=[], tables=[]),
            dict(no='5.4.4', title='수질 측정', level=3, paragraphs=['MD에게 결과 전달'], tables=[]),
        ])
        legacy = vb.execution_source(doc, ['d', '5.4.4'])
        precise = vb.execution_source(doc, ['d', '5.4.4'], precise_context=True)
        self.assertNotIn('OP1', legacy['context'])
        self.assertIn('OP1', precise['context'])
        self.assertEqual(precise['body'], legacy['body'])
        self.assertEqual(vb.execution_signals('배정된 출근 시간과 출근 시각을 확인')['phases'], [])
        self.assertEqual(vb.execution_signals('07:00에 출근하여 준비')['phases'], ['출근 직후'])
        self.assertEqual(vb.execution_signals('고객이 모두 퇴실하면 정리')['phases'], ['고객 퇴실 후'])


if __name__ == '__main__':
    unittest.main()
