"""11/03 드라이브 링크 점검(works_auth.link_report) 테스트 — 네트워크 없이."""
import unittest
import json
from pathlib import Path

import works_auth

DOCS = [dict(folder='재고·전산 관리', file='a.docx', folderKey='K1'),
        dict(folder='재고·전산 관리', file='b.docx', folderKey='K1'),
        dict(folder='교육·평가', file='c.docx', folderKey='K2')]
FOLDERS = [['재고·전산 관리', 'K1'], ['교육·평가', 'K2']]
TREE = [dict(path='재고·전산 관리/a.docx'), dict(path='재고·전산 관리/b.docx'), dict(path='교육·평가/c.docx')]


# 11/27 이재현·채수민 결정: 본점 문서로 만든 교육이지만 지점에서도 같은 교육으로 쓴다(근거 문서가 아직 공통 폴더가 아님)
MAIN_SHARED = {'grinder-blade-robur-s', 'grinder-blade-major-vp'}


class LinkReportTest(unittest.TestCase):
    def test_common_hygiene_keeps_only_the_branch_preparation_row_and_clothing(self):
        app = Path(__file__).parent
        content = json.loads((app/'v1_content.json').read_text(encoding='utf-8'))
        specs = [('oncheon', content, 'welcome-prep', 1, '4동 직원 라운지 2층'),
                 ('marine', content['branches']['marine'], 'marine-hygiene', 2, '라운지 1 앞치마 보관방'),
                 ('yeongdo', content['branches']['yeongdo'], 'yeongdo-welcome-prep', 4, '락커룸'),
                 ('domoheon', content['branches']['domoheon'], 'domoheon-welcome-prep', 3, '백바 옷 보관창고')]
        for branch, local, ident, row, place in specs:
            with self.subTest(branch=branch):
                steps = {s['id']: s for u in local['units'] for s in u['steps']}
                step = steps[ident]
                prep = [local['sections'][key] for key in step['sources']
                        if local['sections'][key]['no']=='3.1']
                self.assertEqual(len(prep), 1)
                self.assertEqual(prep[0]['paragraphs'], [])
                self.assertEqual(prep[0]['tables'][0]['rows'], [[{'oncheon':'본점','marine':'마린시티점','yeongdo':'영도점','domoheon':'도모헌점'}[branch], place]])
                forbidden = '3.2.2' if branch=='yeongdo' else '3.2.3'
                self.assertFalse(any(local['sections'][key]['no']==forbidden for key in step['sources']))
                photo_titles = [local['sections'][local['photos'][p]['cite']]['title'] for p in step['photos']]
                self.assertIn('복장 착용 예시 — 영도점' if branch=='yeongdo' else '복장 착용 예시 — 본점·마린시티점·도모헌점', photo_titles)
                self.assertNotIn('복장 착용 예시 — 본점·마린시티점·도모헌점' if branch=='yeongdo' else '복장 착용 예시 — 영도점', photo_titles)

    def test_new_cleaning_and_yeongdo_cl_courses_keep_role_specific_photos_and_sources(self):
        content = json.loads(Path(__file__).with_name('v1_content.json').read_text(encoding='utf-8'))
        for branch, local in [('oncheon', content), *content['branches'].items()]:
            steps = {s['id']: s for u in local['units'] for s in u['steps']}
            self.assertEqual('autocomb-clean' in steps, branch in ('oncheon', 'marine', 'yeongdo'))
            if 'autocomb-clean' in steps:
                self.assertEqual(len(steps['autocomb-clean']['photos']), 4)
            if branch != 'yeongdo':
                self.assertFalse(any(ident.startswith('yeongdo-cl') for ident in steps))
        local = content['branches']['yeongdo']
        steps = {s['id']: s for u in local['units'] for s in u['steps']}
        photos = []
        for ident, tasks, count, allowed in [('yeongdo-cl1-close', 8, 10, {'5.2.2','5.2.3','6'}),
                                           ('yeongdo-cl2-close', 2, 6, {'5.3.1','5.3.3'}),  # 발주 판단은 8단계로 분리, 사진은 유지
                                           ('yeongdo-cl34-close', 7, 12, {'5.4.1','5.4.2','5.5.2'})]:
            step = steps[ident]
            self.assertEqual(len(step['keyPoints']), tasks)
            self.assertEqual(len(step['photos']), count)
            for key in step['photos']:
                ph = local['photos'][key]
                self.assertIn(local['sections'][ph['cite']]['no'], allowed)
                self.assertFalse(ph['wide'])
                self.assertTrue(ph['caption'])
                photos.append(ph['src'])
            # 보류한 약품 희석량과 다른 담당의 절은 실제 펼친 본문에 노출하지 않는다.
            body_keys = {key for kp in step['keyPoints'] for key in kp['cites']}
            body = json.dumps([local['sections'][key] for key in body_keys], ensure_ascii=False)
            self.assertNotIn('0.5mm', body)
        self.assertEqual(len(set(photos)), 28)

    def test_branch_courses_reuse_only_common_lessons_and_keep_sources_separate(self):
        app=Path(__file__).parent
        content=json.loads((app/'v1_content.json').read_text(encoding='utf-8'))
        manifest={d['id']:d for d in json.loads((app/'source_manifest.json').read_text(encoding='utf-8'))['documents']}
        home={s['id']:s for u in content['units'] for s in u['steps']}
        for branch,course in (content.get('branches') or {}).items():
            local={s['id']:s for u in course['units'] for s in u['steps']}
            self.assertEqual(len(local),sum(len(u['steps']) for u in course['units']))
            for ident,step in local.items():
                if ident in home:
                    for field in ('purpose','keyPoints','checks','sources'):
                        self.assertEqual(step[field],home[ident][field])
                    for key in step['sources'] if ident not in MAIN_SHARED else ():
                        self.assertTrue(manifest[course['sections'][key]['doc']]['folder'].startswith('매장사업부 공통/'))
                else:
                    self.assertTrue(ident.startswith(branch+'-'))
                for key in step['sources']:
                    sec=course['sections'][key]
                    doc=course['documents'][sec['doc']]
                    self.assertEqual((doc['folder'],doc['file'],doc['drive']),
                        tuple(manifest[sec['doc']][f] for f in ('folder','file','folderKey')))
                for key in step['photos']:
                    photo=course['photos'][key]
                    self.assertIn(photo['cite'],course['sections'])
                    self.assertTrue((app/photo['src']).is_file())

    def test_ok(self):
        r = works_auth.link_report(DOCS, FOLDERS, TREE)
        self.assertTrue(r['ok'])
        self.assertEqual(r['folders'], 2)
        self.assertIn('링크 정상 2', r['summary'])

    def test_folder_gone_moved_and_file_missing(self):
        r = works_auth.link_report(DOCS, [['교육·평가 (옛)', 'K2']], [dict(path='교육·평가/c.docx')])
        self.assertFalse(r['ok'])
        self.assertEqual([g['folder'] for g in r['goneFolders']], ['재고·전산 관리'])
        self.assertEqual(r['movedFolders'][0]['now'], '교육·평가 (옛)')
        # 키가 가리키는 폴더('교육·평가 (옛)') 안에 c.docx 가 없다 — 같은 이름의 다른 폴더에 있어도 실패
        self.assertEqual(r['missingDocs'], ['교육·평가/c.docx'])

    def test_file_not_in_linked_folder(self):
        tree = [dict(path='재고·전산 관리/a.docx'), dict(path='교육·평가/c.docx'), dict(path='교육·평가/b.docx')]
        r = works_auth.link_report(DOCS, FOLDERS, tree)
        self.assertFalse(r['ok'])
        self.assertEqual(r['missingDocs'], ['재고·전산 관리/b.docx'])
        self.assertIn('링크 폴더에 없는 파일 1', r['summary'])

    def test_no_key(self):
        r = works_auth.link_report([dict(folder='x', file='y.docx')], FOLDERS, [dict(path='x/y.docx')])
        self.assertEqual(r['noKeyDocs'], ['x/y.docx'])
        self.assertFalse(r['ok'])


if __name__ == '__main__':
    unittest.main()
