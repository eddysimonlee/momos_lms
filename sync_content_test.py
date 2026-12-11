"""REQ-124~127: verify displayed source content, role mapping and record preservation."""
import copy
import hashlib
import json
import unittest
from pathlib import Path

import onboarding


APP = Path(__file__).parent


class ApprovedDecemberSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = json.loads((APP / 'v1_content.json').read_text(encoding='utf-8'))
        cls.locals = {'oncheon': cls.content, **cls.content['branches']}
        cls.marine = cls.locals['marine']
        cls.steps = {s['id']: s for u in cls.marine['units'] for s in u['steps']}

    def body(self, local, point):
        return json.dumps([local['sections'][key] for key in point['cites']], ensure_ascii=False)

    def test_branch_ids_order_and_check_counts_remain_at_the_approved_baseline(self):
        # Frozen before this sync; content updates must not silently reindex saved check arrays.
        expected = {
            'oncheon': 'f2d3074bc4aab3be0ab654557f7dfe4a711cafae6d94a3c0de2481d5410aff83',
            'marine': 'bc69e5ad957b22cf98b7a96d7874a46079e5d99a5a11bbcfba652876582f4d4d',
            'yeongdo': 'dcfcb617c5313c2dc2be2e064865a6ef42ce1ec621209a9ed72d0a20378e052e',
            'domoheon': 'f1de671c445233e42f74686a39d22c04553be7f2a716231dc445f1b495a7455e',
        }
        for branch, local in self.locals.items():
            # 승인된 12/11 위생 분리만 역투영한다. 기존 고정 지문과 나머지 모든 ID·순서·칸 수는 유지한다.
            profiles = json.loads((APP / 'v1_lessons.json').read_text(encoding='utf-8'))['sharedHygiene']['branches']
            p = profiles[branch]
            old = onboarding._HYGIENE_SPLIT_20261211_MOVES[p['cupId']]
            shape = [(u['id'], [(s['id'], old[1] if s['id'] == p['cupId'] else len(s['checks']))
                                for s in u['steps'] if s['id'] != p['workId']]) for u in local['units']]
            digest = hashlib.sha256(json.dumps(shape, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            self.assertEqual(digest, expected[branch], branch)

    def test_shared_winter_clothing_preserves_yeongdo_exception_and_alias_ids(self):
        manifest = json.loads((APP / 'source_manifest.json').read_text(encoding='utf-8'))
        docs = {d['id']: d for d in manifest['documents']}
        shared = '본점-근무-준비-및-위생-정돈-기준'
        for alias in [shared, 'marine-doc-hygiene', 'yeongdo-doc-hygiene', 'domoheon-doc-hygiene']:
            self.assertEqual(docs[alias]['sha1'], '44e6d31d45f0a4d042501defc5862734823e79be')
            self.assertEqual(docs[alias]['folderKey'], docs[shared]['folderKey'])
        for branch, ident in [('oncheon', 'welcome-prep'), ('marine', 'marine-hygiene'),
                              ('yeongdo', 'yeongdo-welcome-prep'), ('domoheon', 'domoheon-welcome-prep')]:
            local = self.locals[branch]
            step = next(s for u in local['units'] for s in u['steps'] if s['id'] == ident)
            body = self.body(local, step['keyPoints'][2])
            self.assertEqual('셔츠 단독' in body, branch != 'yeongdo')
            self.assertEqual('무채색 니트 단독' in body, branch != 'yeongdo')
            if branch == 'yeongdo':
                self.assertFalse(any(local['sections'][k]['no'] == '3.2.2' for k in step['sources']))

    def test_opening_sources_follow_roles_instead_of_old_section_numbers(self):
        for ident, no in [('marine-op1', '5.2.1'), ('marine-op2', '5.3.1')]:
            point = self.steps[ident]['keyPoints'][0]
            self.assertIn('marine-doc-open|' + no, point['cites'])
        self.assertIn('약 2분간 배수', self.body(self.marine, self.steps['marine-op1']['keyPoints'][0]))
        self.assertIn('KT 와이파이', self.body(self.marine, self.steps['marine-op2']['keyPoints'][0]))
        self.assertEqual(self.steps['marine-op3-role']['keyPoints'][1]['cites'], ['marine-doc-open|5.5#r1'])
        self.assertEqual(self.steps['marine-op3-role']['keyPoints'][2]['cites'], ['marine-doc-open|5.5#r2'])
        self.assertEqual(self.steps['marine-open-overview']['keyPoints'][7]['cites'], ['marine-doc-open|2#p2'])
        rain = self.steps['marine-open-rain']['keyPoints']
        self.assertEqual(rain[0]['cites'], ['marine-doc-open|5.9#t1:r1-4'])
        self.assertEqual(rain[2]['cites'], ['marine-doc-open|5.10'])

    def test_qr_water_and_restock_points_only_include_their_own_work(self):
        qr = self.steps['marine-orders-smart']['keyPoints'][3]
        self.assertEqual(qr['cites'], ['marine-doc-open|5.2.2#t1:r8'])
        self.assertNotIn('KH/GH', self.body(self.marine, qr))
        water = self.steps['marine-esp-shift']['keyPoints'][1]
        self.assertIn('marine-doc-open|5.2.2#t1:r4', water['cites'])
        self.assertNotIn('QR오더 메뉴', self.body(self.marine, water))
        restock = self.steps['marine-op2-restock']['keyPoints'][2]
        self.assertIn('발주 담당자를 태그', self.body(self.marine, restock))
        self.assertNotIn('OP3 오전 식사 전', self.body(self.marine, restock))

    def test_op1_includes_all_seven_original_guides_with_readable_zoom_assets(self):
        step = self.steps['marine-op1']
        expected_ids = ['a8263b5e7578', 'aa3fb7780260', '8c2f8c01af73',
                        'fcfae583993a', '9a0c658eb4e0', '994d439343bc', '3b0437286952']
        self.assertEqual(len(step['photos']), 7)
        self.assertEqual([key.split('-')[0] for key in step['photos']], expected_ids)
        photos = [self.marine['photos'][key] for key in step['photos']]
        self.assertEqual([p['cite'] for p in photos],
                         ['marine-doc-open|5.2.1'] * 3 + ['marine-doc-open|5.2.2'] * 4)
        self.assertEqual(len(step['checks']), 3)
        for photo in photos:
            self.assertTrue(photo['readable'])
            self.assertTrue((APP / photo['src']).is_file())
            self.assertTrue((APP / photo['zoom']['src']).is_file())
            self.assertGreater(photo['zoom']['width'], 960)
            for variant in photo['variants']:
                self.assertTrue((APP / variant['src']).is_file())

    def test_pos_keeps_distinct_order_situations_and_uses_the_actual_new_photo(self):
        section = self.marine['sections']['marine-doc-pos|6.1.2']
        rows = dict(section['tables'][0]['rows'])
        self.assertIn('포스의 전달사항 키', rows['베이커리 재고 확인'])
        self.assertIn('베이커리실에 가서', rows['진열 상품 없음 · 추가 준비 가능'])
        step = self.steps['marine-pos']
        photo = self.marine['photos'][step['photos'][0]]
        self.assertTrue(step['photos'][0].startswith('621f2a63e2ad-'))
        self.assertEqual(photo['caption'], '사진. 포스의 전달사항 키')
        self.assertTrue(photo['readable'])
        self.assertTrue((APP / photo['src']).is_file())
        self.assertTrue((APP / photo['zoom']['src']).is_file())

    def test_bakery_related_lessons_use_the_current_pos_request_rule_and_same_photo(self):
        current_photo = self.marine['photos'][self.steps['marine-pos']['photos'][0]]
        for ident, point_index, photo_index in [('marine-bread', 3, -1),
                                                ('marine-bakery-showcase', 0, 0)]:
            step = self.steps[ident]
            point = step['keyPoints'][point_index]
            self.assertIn('포스의 전달사항 키', point['text'])
            self.assertIn('marine-doc-pos|6.1.2#r2,8', point['cites'])
            self.assertNotIn('「담당자」 포스키', self.body(self.marine, point))
            photo = self.marine['photos'][step['photos'][photo_index]]
            self.assertEqual(photo['src'], current_photo['src'])
            self.assertEqual(photo['zoom'], current_photo['zoom'])
            self.assertTrue(photo['readable'])
            self.assertFalse(any(key.startswith('115b07b38171-') for key in step['photos']))
        body = self.body(self.marine, self.steps['marine-bread']['keyPoints'][3])
        for text in ['바 재고 3개 미만', '재고 없음', '안티포그', '사워도우 플레이트용 치즈']:
            self.assertIn(text, body)

    def test_bakery_request_change_preserves_other_points_and_storage_photos(self):
        lessons = json.loads((APP / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        # The snapshots cover only the unrelated criteria and photographs, not the new request method.
        for ident, expected in [
                ('marine-bread', 'd2b256885863e6cf057c00c615d42dddcc041d3630aa7c6b253c51cc3dfc93f7'),
                ('marine-bakery-showcase', '6482a7dd9743b824afd96bde63c663fe84aee85f4d130afc5a8525fb137b7544')]:
            lesson = lessons[ident]
            kept = ([lesson['keyPoints'][:3], lesson['checks'][:3], lesson['photos'][:-1]]
                    if ident == 'marine-bread' else
                    [lesson['keyPoints'][1:], lesson['checks'][1:], lesson['photos'][1:]])
            digest = hashlib.sha256(json.dumps(kept, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            self.assertEqual(digest, expected, ident)
        self.assertEqual(len(self.steps['marine-bread']['checks']), 4)
        self.assertEqual(len(self.steps['marine-bakery-showcase']['checks']), 2)
        self.assertEqual(len(self.steps['marine-bread']['photos']), 12)
        self.assertEqual(len(self.steps['marine-bakery-showcase']['photos']), 6)

    def test_retail_preserves_receipt_handoff_and_updated_storage_rules(self):
        body = self.body(self.marine, self.steps['marine-retail']['keyPoints'][0])
        for text in ['선입선출', '고정 비치 수량은 정하지', '포세이돈 지하 1층', '못난이 창고', '콜드브루', 'MD 전산 담당자', '품절 상태']:
            self.assertIn(text, body)
        self.assertEqual(len(self.steps['marine-retail']['checks']), 1)

    def test_furniture_photos_are_attached_to_their_actual_product_and_area(self):
        step = self.steps['marine-furniture']
        photos = [self.marine['photos'][key] for key in step['photos']]
        lounge2 = [key for key in step['photos'] if self.marine['photos'][key]['cite'].endswith('|4.2')]
        self.assertEqual(len(lounge2), 2)
        self.assertTrue(lounge2[1].startswith('cfa673a4e573-'))  # Fire Ghost, not the old Muuto table.
        lounge3 = [p for p in photos if p['cite'].endswith('|4.3')]
        self.assertEqual(len(lounge3), 3)
        self.assertEqual(step['keyPoints'][2]['cites'], ['marine-doc-furniture|4.6'])
        self.assertNotIn('백바', step['checks'][1])
        outdoor = self.marine['sections']['marine-doc-furniture|4.5']
        self.assertIn('보유 수량: 1세트', json.dumps(outdoor, ensure_ascii=False))
        for photo in photos:
            self.assertTrue((APP / photo['src']).is_file())

    def test_existing_completion_metadata_and_saved_schedules_survive_fit(self):
        learner = onboarding.fit(onboarding.blank('2026-01-01'))
        for branch in self.locals:
            for ident in onboarding.branch_steps(branch):
                record = learner['records'][ident]
                n = len(record['self'])
                record.update(status='done', self=[True]*n, teacher=[True]*n,
                              selfAt=['2026-12-01T08:00:00+09:00']*n,
                              teacherAt=['2026-12-01T09:00:00+09:00']*n,
                              teacherBy=['trainer']*n, teacherName=['교육자']*n,
                              teacherBranch=[branch]*n, done='2026-12-01', completedBy='trainer',
                              history=[{'memo': '이전 이수 근거', 'status': 'done'}])
                learner['planDates'][ident] = {'start': '2026-12-01', 'end': '2026-12-31', 'edited': True}
        learner['events'] = [{'action': 'step.complete', 'at': '2026-12-01'}]
        learner['planHistory'] = [{'reason': '개인 저장 일정'}]
        learner['tests']['espresso']['planHistory'] = [{'reason': '평가 일정'}]
        expected = copy.deepcopy(learner)
        self.assertEqual(onboarding.fit(json.loads(json.dumps(learner))), expected)

    def test_execution_timing_legacy_policy_has_not_been_rewritten(self):
        lessons = json.loads((APP / 'v1_lessons.json').read_text(encoding='utf-8'))
        digest = hashlib.sha256(json.dumps(lessons['executionTiming'], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        self.assertEqual(digest, 'f07284332b4d3b44ee54b9add05fefff58aa7cda2aa2b2027f67c7787b69a5bc')


if __name__ == '__main__':
    unittest.main()
