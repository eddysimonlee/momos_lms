"""Eight-stage curriculum and history migration use isolated learners, never a live DB."""
import copy
import functools
import json
import re
import unittest
from unittest import mock
from pathlib import Path
from unittest.mock import patch

import onboarding as ob

ROOT = Path(__file__).parent
ARRAYS = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
          'teacherName', 'teacherWhen', 'teacherBranch')


def before_material_restructure(test):
    """Keep prior migration assertions at their original date; latest chain has its own tests."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        moves, steps = copy.deepcopy(ob.KP_MOVES), copy.deepcopy(ob.STEPS)
        for ident, new in ob._MATERIAL_MANUFACTURE_20261207_MOVES.items():
            if moves[ident][0] == new[0]:
                moves.pop(ident)
            elif len(moves[ident]) > 3:
                moves[ident][3]['next'] = [m for m in moves[ident][3].get('next', []) if m[0] != new[0]]
            steps[ident]['checks'] = list(new[3]['previousChecks'])
        with patch.object(ob, 'KP_MOVES', moves), patch.object(ob, 'STEPS', steps):
            return test(*args, **kwargs)
    return run


def before_firstday_standardization(test):
    """A past migration is checked at its own schema; latest chain has separate coverage."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        moves, steps = copy.deepcopy(ob.KP_MOVES), copy.deepcopy(ob.STEPS)
        for ident, new in {**ob._HYGIENE_SPLIT_20261211_MOVES, **ob._OPEN_SYNC_20261208_MOVES, **ob._FIRSTDAY_PREP_20261208_MOVES}.items():
            if moves[ident][0] == new[0]:
                moves.pop(ident)
            elif len(moves[ident]) > 3:
                moves[ident][3]['next'] = [m for m in moves[ident][3].get('next', []) if m[0] != new[0]]
            steps[ident]['checks'] = list(new[3]['previousChecks'])
        with patch.object(ob, 'KP_MOVES', moves), patch.object(ob, 'STEPS', steps):
            return test(*args, **kwargs)
    return run


class CommonSourceTransitionTests(unittest.TestCase):
    @before_firstday_standardization
    def test_changed_criteria_and_deletion_archive_evidence_without_touching_other_records_or_plans(self):
        for status in ('ready', 'practice', 'review', 'done'):
            learner = ob.fit(ob.blank('2026-01-01'))
            for ident, (marker, n, order, policy) in ob._COMMON_SOURCE_20261203_MOVES.items():
                r = learner['records'][ident]
                r.update(status=status, teacher=[True] * n, self=[False] * n,
                         done='2026-12-02' if status == 'done' else None,
                         completedBy='retired-checker', completedBranch='old-branch',
                         history=[dict(event='old-reconfirmation')],
                         kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
                for key in ARRAYS[2:]:
                    r[key] = [f'{key}-{i}' for i in range(n)]
            learner['tests'] = {'esp-test': dict(result='pass', at='2026-12-01')}
            before = copy.deepcopy(learner)
            ob.fit(learner)
            for ident, old in before['records'].items():
                r = learner['records'][ident]
                if ident not in ob._COMMON_SOURCE_20261203_MOVES:
                    self.assertEqual(r, old, ident)
                    continue
                marker, n, order, policy = ob._COMMON_SOURCE_20261203_MOVES[ident]
                archive = r['history'][-1]
                self.assertEqual(r['history'][:-1], old['history'])
                self.assertEqual(archive['sourceSnapshot'], policy['previousSources'])
                self.assertEqual(archive['checkTexts'], policy['previousChecks'])
                self.assertEqual(archive['done'], old['done'])
                self.assertEqual(archive['completedBy'], 'retired-checker')
                for key in ARRAYS:
                    self.assertEqual(archive[key], old[key])
                    empty = False if key in ('self', 'teacher') else None
                    self.assertEqual(r[key], [empty if i is None else old[key][i] for i in order])
                expected = status if policy.get('preserveCompletion') or status not in ('done', 'review') else 'practice'
                self.assertEqual(r['status'], expected)
            self.assertEqual(learner['planDates'], before['planDates'])
            self.assertEqual(learner['tests'], before['tests'])
            self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)

    def test_active_sources_are_common_and_domoheon_phone_is_removed(self):
        mf = json.loads((ROOT / 'source_manifest.json').read_text(encoding='utf-8'))
        docs = {d['id']: d for d in mf['documents']}
        for ident in ('마노-자동-탬핑기-데일리-청소-절차', 'marine-doc-tamper', 'yeongdo-doc-puqpress'):
            self.assertEqual(docs[ident]['folder'], '매장사업부 공통/장비 기기 관리')
            self.assertEqual(docs[ident]['file'], '마노_자동_탬핑기_데일리_청소_절차_261118_SOP.docx')
        self.assertNotIn('domoheon-doc-phone', docs)
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        self.assertEqual(len(lessons['domoheon-floor-facility']['keyPoints']), 2)
        self.assertEqual(len(lessons['yeongdo-puqpress']['keyPoints']), 4)
        self.assertEqual(lessons['yeongdo-puqpress']['photos'], [])
        self.assertFalse(any(c[0] == 'domoheon-doc-phone' for p in lessons['domoheon-floor-facility']['keyPoints'] for c in p['cites']))
        assets = ob._COMMON_SOURCE_20261203_MOVES['yeongdo-puqpress'][3]['previousSources'][0]['photoAssets']
        self.assertEqual(len(assets), 5)
        self.assertTrue(all((ROOT / p['src']).is_file() for p in assets))


class EightStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        cls.config = json.loads((ROOT / 'curriculum.json').read_text(encoding='utf-8'))
        cls.log = next(x for x in json.loads((ROOT / 'source_log.json').read_text(encoding='utf-8'))['entries']
                       if x['id'] == '2026-12-01-alpha-eight-stage-curriculum')

    def test_every_branch_has_eight_stages_and_preserves_every_previous_lesson_id(self):
        for branch, course in [('oncheon', self.content), *self.content['branches'].items()]:
            with self.subTest(branch=branch):
                stages = {u['stage']['order'] for u in course['units']}
                self.assertEqual(stages, set(range(1, 9)))
                steps = [s for u in course['units'] for s in u['steps']]
                ids = [s['id'] for s in steps]
                self.assertEqual(len(ids), len(set(ids)))
                old_ids = {x['id'] for x in self.log['curriculum'] if x['branch'] == branch and x['asis']}
                # 운영 종료를 승인한 교육은 활성 목록에서 제외해도 같은 ID의 이력을 보존한다.
                self.assertTrue(old_ids <= set(ids) | set(course.get('retiredSteps', {})))
                self.assertTrue(all(s['lessonStatus'] != 'planned' for s in steps))
                position = {s['id']: u['stage']['order'] for u in course['units'] for s in u['steps']}
                for ident, stage in [('making-test', 5), ('brewing-test', 6), ('esp-test', 7)]:
                    self.assertEqual(position[ident], stage)
                    stage_ids = [s['id'] for u in course['units'] if u['stage']['order'] == stage for s in u['steps']]
                    self.assertEqual(stage_ids[-1], ident)
                self.assertTrue(all('에스프레소 테스트 합격' in u['stage']['summary'] for u in course['units'] if u['stage']['order'] == 8))
                cfg = self.config if branch == 'oncheon' else self.config['branches'][branch]
                self.assertEqual([s['targetMonth'] for s in cfg['stages']], [2, 2, 2, 2, 3, 4, 5, 6])

    @before_material_restructure
    def test_marine_recipe_replacement_keeps_retired_history_and_starts_new_lessons_unchecked(self):
        retired=['marine-material-1','marine-material-2','marine-material-4','marine-material-6','marine-materials-other']
        new=['marine-material-iced-tea-syrup','marine-material-iced-tea-base','marine-material-marron-cream',
             'marine-material-hazelnut','marine-material-thyme','marine-material-cacao-nibs','marine-material-pumpkin-tea']
        course=self.content['branches']['marine']
        unit=next(u for u in course['units'] if u['no']=='M3.2')
        self.assertEqual(len(unit['steps']),11)
        self.assertEqual(len({s['id'] for s in unit['steps']}),11)
        self.assertTrue(set(retired)<=set(course['retiredSteps']))
        self.assertTrue(all(ob.STEPS[i]['archived'] for i in retired))
        learner=ob.fit(ob.blank('2026-01-01'))
        for ident in new:learner['records'].pop(ident);learner['planDates'].pop(ident)
        for ident in retired:
            record=learner['records'][ident];n=len(record['teacher'])
            record.update(status='done',teacher=[True]*n,teacherBy=['former-checker']*n,teacherAt=['2026-12-01']*n,
                          teacherBranch=['marine']*n,done='2026-12-01',completedBy='former-checker',history=[dict(event='old-reconfirmation')])
        before=copy.deepcopy(learner)
        ob.fit(learner)
        for ident in retired:self.assertEqual(learner['records'][ident],before['records'][ident])
        for ident,dates in before['planDates'].items():self.assertEqual(learner['planDates'][ident],dates)
        for ident in new:
            self.assertEqual(learner['records'][ident]['teacher'],[False])
            self.assertEqual(learner['records'][ident]['history'],[])
        self.assertEqual(learner['tests'],before['tests'])
        self.assertEqual(ob.fit(copy.deepcopy(learner)),learner)

    @before_material_restructure
    def test_marine_confirmed_quantities_and_reconfirmation_preserve_old_evidence(self):
        course=self.content['branches']['marine'];sections=course['sections'];doc='marine-doc-materials|'
        self.assertEqual(sections[doc+'5.1.2']['tables'][0]['rows'][1][1].splitlines()[-1],'락토프리 우유 900g')
        self.assertEqual(sections[doc+'6.5']['tables'][0]['rows'][5][1],'1,800g')
        self.assertEqual(sections[doc+'6.5']['tables'][0]['rows'][6][1],'660g')
        self.assertEqual(sections[doc+'6.6']['tables'][0]['rows'][7][1],'3g')
        for ident,(marker,n,order,policy) in ob._MARINE_MATERIALS_20261203_MOVES.items():
            learner=ob.fit(ob.blank('2026-01-01'));r=learner['records'][ident]
            r.update(status='done',teacher=[True]*n,teacherAt=['2026-12-01']*n,teacherBy=['former-checker']*n,
                     teacherBranch=['marine']*n,done='2026-12-01',completedBy='former-checker',history=[dict(event='old')],
                     kpMoves=[m[0] for m in ob._check_moves(ident) if m[0]!=marker])
            old=copy.deepcopy(learner);ob.fit(learner)
            self.assertEqual(r['teacher'],[False]*len(order));self.assertEqual(r['status'],'practice')
            archive=r['history'][-1]
            self.assertEqual(archive['teacher'],old['records'][ident]['teacher'])
            self.assertEqual(archive['teacherBy'],old['records'][ident]['teacherBy'])
            self.assertEqual(archive['done'],'2026-12-01')
            self.assertEqual(learner['planDates'],old['planDates'])
            self.assertEqual(learner['tests'],old['tests'])
            self.assertEqual(ob.fit(copy.deepcopy(learner)),learner)

    def test_early_service_topics_are_in_first_stage_once_in_every_branch(self):
        targets = {
            'oncheon': ['welcome-hygiene', 'floor-round', 'customer-complaint'],
            'marine': ['marine-welcome-hygiene', 'marine-round-check', 'customer-complaint'],
            'yeongdo': ['yeongdo-welcome-hygiene', 'yeongdo-floor-round', 'customer-complaint'],
            'domoheon': ['domoheon-welcome-hygiene', 'domoheon-floor-round', 'customer-complaint'],
        }
        for branch, ids in targets.items():
            course = self.content if branch == 'oncheon' else self.content['branches'][branch]
            destination = next(u for u in course['units'] if u['stage']['order'] == 1 and u['no'].endswith('1.3'))
            self.assertEqual(destination['title'], '서비스 기본·안전')
            self.assertEqual([s['id'] for s in destination['steps'] if not s['id'].endswith('work-hygiene')][-3:], ids)
            self.assertTrue(all(u['steps'] for u in course['units']))
            for ident in ids:
                places = [u for u in course['units'] for s in u['steps'] if s['id'] == ident]
                self.assertEqual([u['no'] for u in places], [destination['no']])

    def test_service_relocation_does_not_reset_check_completion_review_or_saved_dates(self):
        ids = ['welcome-hygiene', 'floor-round', 'customer-complaint', 'customer-story',
               'marine-welcome-hygiene', 'marine-round-check', 'marine-customer-story',
               'yeongdo-welcome-hygiene', 'yeongdo-floor-round', 'yeongdo-customer-story',
               'domoheon-welcome-hygiene', 'domoheon-floor-round', 'domoheon-customer-story']
        for status in ('ready', 'practice', 'review', 'done'):
            learner = ob.fit(ob.blank('2026-01-01'))
            for ident in ids:
                record = learner['records'][ident]
                n = len(record['teacher'])
                record.update(status=status, teacher=[True]*n, self=[False]*n,
                              teacherBy=['retired-checker']*n, teacherAt=['2026-01-10']*n,
                              teacherName=['퇴사한 확인자']*n, teacherBranch=['marine']*n,
                              completedBy='retired-checker', completedBranch='marine', done='2026-01-11',
                              request='2026-01-10', attempt=3, memo='유지', feedback='재확인 기록',
                              history=[dict(event='previous-reconfirmation', done='2026-01-05', by='retired-checker')])
                learner['planDates'][ident] = dict(start='2026-01-01', end='2026-03-01', edited=True)
            learner['tests']['espresso']['attempts'] = [dict(result='pass', date='2026-06-01')]
            before = copy.deepcopy(learner)
            self.assertEqual(ob.fit(learner), before)
            self.assertEqual(ob.fit(json.loads(json.dumps(learner))), before)

    def test_user_role_decisions_and_removed_yeongdo_stocktake(self):
        for branch, actor in [('oncheon', 'MD7'), ('marine', 'MD3'), ('yeongdo', 'MD2'), ('domoheon', '토요일 CL3')]:
            course = self.content if branch == 'oncheon' else self.content['branches'][branch]
            steps = {s['id']: s for u in course['units'] for s in u['steps']}
            ident = 'stock-ecount' if branch == 'oncheon' else ('marine-ecount' if branch == 'marine' else branch + '-stock-ecount')
            overview = next(u for u in course['units'] if u['no'].endswith('2.1'))
            self.assertIn(actor, overview['summary'])
            unit = next(u for u in course['units'] if any(s['id'] == ident for s in u['steps']))
            self.assertEqual(unit['stage']['order'], 8)
            for label in ('수행자', '확인자', '관리자'):
                self.assertIn(label, unit['summary'])
        y = self.content['branches']['yeongdo']
        self.assertNotIn('yeongdo-doc-md|5.3.2', y['sections'])
        self.assertFalse(any('전수조사' in p['text'] for u in y['units'] for s in u['steps'] for p in s['keyPoints']))
        stage2 = [s for u in y['units'] if u['stage']['order'] == 2 for s in u['steps']]
        cl2 = next(s for s in stage2 if s['id'] == 'yeongdo-cl2-close')
        self.assertTrue(any('모아이' in p['text'] for p in cl2['keyPoints']))
        self.assertFalse(any('발주' in p['text'] for p in cl2['keyPoints']))
        d = self.content['branches']['domoheon']
        final = next(s for u in d['units'] for s in u['steps'] if s['id'] == 'domoheon-cl-final')
        self.assertIn('일반일 CL1·토요일 CL4', final['keyPoints'][0]['text'])
        weekdays = [s['id'] for u in d['units'] for s in u['steps'] if 'floor-weekly' in s['id']]
        self.assertEqual(len(weekdays), 6)

    def test_reorder_migrations_preserve_old_evidence_and_do_not_complete_split_questions(self):
        for ident, (marker, n, order, policy) in ob._EIGHT_STAGE_MOVES.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    learner = ob.fit(ob.blank('2026-10-01'))
                    original_plans = copy.deepcopy(learner['planDates'])
                    original_tests = copy.deepcopy(learner['tests'])
                    prior = [m[0] for m in ob._check_moves(ident)
                             if m[0] != marker and not m[0].startswith('kp-2026-12-03-shift-timing-')]
                    old = dict(status=status, teacher=[status in ('done', 'review') or i % 2 == 0 for i in range(n)],
                               self=[False] * n, done='2026-11-30' if status == 'done' else None,
                               request='2026-11-30' if status == 'review' else None, start='2026-10-01',
                               history=[dict(event='older')], kpMoves=prior, checkBasis=ob.CHECK_BASIS,
                               completedBy='retired-checker', completedBranch='marine', memo='keep', feedback='keep')
                    for key in ARRAYS[2:]: old[key] = [f'{key}-{i}' for i in range(n)]
                    before = copy.deepcopy(old)
                    learner['records'][ident] = old
                    ob.fit(learner)
                    for key in ARRAYS:
                        empty = False if key in ('self', 'teacher') else None
                        expected = [empty if i is None else before[key][i] for i in order]
                        if ident in ob._SHIFT_TIMING_20261203_MOVES:
                            expected = [expected[i] for i in ob._SHIFT_TIMING_20261203_MOVES[ident][2]]
                        self.assertEqual(old[key], expected)
                    archived = next(h for h in old['history'] if h.get('splitMigration') == marker)
                    self.assertEqual(archived['teacherBy'], before['teacherBy'])
                    self.assertEqual(archived['completedBy'], 'retired-checker')
                    self.assertEqual(archived['checkTexts'], policy['previousChecks'])
                    if status in ('done', 'review') and not policy['preserveCompletion']:
                        self.assertEqual(old['status'], 'practice')
                        self.assertIsNone(old['done'])
                    else:
                        self.assertEqual(old['status'], status)
                        self.assertEqual(old['done'], before['done'])
                    self.assertEqual(learner['planDates'], original_plans)
                    self.assertEqual(learner['tests'], original_tests)
                    once = copy.deepcopy(learner)
                    self.assertEqual(ob.fit(json.loads(json.dumps(learner))), once)

    def test_exact_transfers_keep_checker_branch_and_do_not_overwrite_existing_targets(self):
        for ident, (marker, n, order, policy) in ob._EIGHT_STAGE_MOVES.items():
            for target, indices in policy.get('transferSteps', {}).items():
                learner = ob.fit(ob.blank('2026-10-01'))
                learner['records'].pop(target)
                learner['planDates'].pop(target)
                old = learner['records'][ident]
                old.update(status='done', teacher=[True]*n, self=[False]*n, done='2026-11-20',
                           teacherBy=['retired-user']*n, teacherAt=['2026-11-19']*n, teacherBranch=['marine']*n,
                           completedBy='retired-user', completedBranch='marine', memo='source memo')
                old['kpMoves'] = [m[0] for m in ob._check_moves(ident) if m[0] != marker]
                ob.fit(learner)
                dest = learner['records'][target]
                self.assertEqual(dest['teacher'], [True]*len(indices))
                self.assertEqual(dest['teacherBranch'], ['marine']*len(indices))
                self.assertEqual(dest['completedBranch'], 'marine')
                self.assertEqual(dest['done'], '2026-11-20')
                self.assertEqual(learner['planDates'][target], learner['planDates'][ident])
                once = copy.deepcopy(learner)
                self.assertEqual(ob.fit(learner), once)
                # A destination checked independently is never replaced with a source's evidence.
                learner = ob.fit(ob.blank('2026-10-01'))
                saved = copy.deepcopy(learner['records'][target])
                learner['records'][ident].update(teacher=[True]*n, kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
                ob.fit(learner)
                self.assertEqual(learner['records'][target], saved)

    def test_new_learner_never_inherits_split_completions(self):
        learner = ob.fit(ob.blank('2026-12-01'))
        for ident, move in ob._EIGHT_STAGE_MOVES.items():
            record = learner['records'][ident]
            self.assertEqual(record['teacher'], [False]*len(ob.STEPS[ident]['checks']))
            self.assertEqual(record['history'], [])
            self.assertEqual(record['status'], 'ready')

    def test_main_final_checks_and_ordering_have_actionable_sources_without_auto_completion(self):
        learner = ob.fit(ob.blank('2026-12-01'))
        course = self.content
        by = {s['id']: s for u in course['units'] for s in u['steps']}
        final = by['main-final-check']
        self.assertEqual(len(final['keyPoints']), 5)
        self.assertTrue(any('최종 확인' in p['text'] for p in final['keyPoints']))
        self.assertEqual(learner['records']['main-final-check']['teacher'], [False]*5)
        for branch, local in [('oncheon', self.content), *self.content['branches'].items()]:
            ident = 'main-ordering' if branch == 'oncheon' else branch + '-main-ordering'
            step = next(s for u in local['units'] for s in u['steps'] if s['id'] == ident)
            sections = [local['sections'][c] for c in step['keyPoints'][0]['cites']]
            self.assertTrue(any(s['tables'] for s in sections))  # 품목별 판단 기준 표까지 연결
            self.assertFalse(any(learner['records'][ident]['teacher']))

    def test_new_default_dates_follow_targets_while_existing_dates_and_results_survive(self):
        fresh = ob.fit(ob.blank('2026-01-31'))
        for ident, months in [('making', 3), ('brewing', 4), ('espresso', 5)]:
            self.assertEqual(fresh['planDates']['test-'+ident]['start'], ob.month('2026-01-31', months))
        for branch, cfg in [('oncheon', self.config), *self.config['branches'].items()]:
            for stage in cfg['stages']:
                for unit in stage['units']:
                    if stage['no'] >= 5:
                        self.assertEqual(unit['plan'], [(stage['no']-3)*30+1, (stage['no']-2)*30])
        old = copy.deepcopy(fresh)
        for ident, months in [('making', 2), ('brewing', 4), ('espresso', 6)]:
            old['planDates']['test-'+ident] = dict(start=ob.month('2026-01-31', months), end=ob.month('2026-01-31', months), edited=False)
            old['tests'][ident]['attempts'] = [dict(result='pass', date='2026-09-01', by='retired-user')]
        saved = copy.deepcopy(old)
        self.assertEqual(ob.fit(old), saved)

    @before_material_restructure
    def test_drive_sync_changes_only_approved_checks_and_keeps_history_and_saved_plans(self):
        expected = {
            'marine-pos': [0, None, 2],
            'yeongdo-op-parttime': [None, 1, 2, None],
            'yeongdo-materials-common': [None, None, 2, 3],
            'yeongdo-materials-label': [None, 1],
            'yeongdo-material-cooltime': [None, None],
            'yeongdo-material-matcha': [None],
            'domoheon-stock-count': [None, None, None, 3],
        }
        for status in ('ready', 'practice', 'review', 'done'):
            learner = ob.fit(ob.blank('2026-01-01'))
            learner['tests']['espresso']['attempts'] = [dict(result='pass', date='2026-06-01', by='retired-checker')]
            for ident, order in expected.items():
                record = learner['records'][ident]
                marker = 'kp-2026-12-02-drive-sync-' + ident
                record['kpMoves'] = [m[0] for m in ob._check_moves(ident)
                                     if m[0] != marker and not m[0].startswith('kp-2026-12-03-shift-timing-')]
                n = len(order)
                record.update(status=status, teacher=[True]*n, self=[False]*n,
                              teacherBy=['retired-checker']*n, teacherName=['퇴사한 교육자']*n,
                              teacherAt=['2026-11-30']*n, teacherBranch=['yeongdo']*n,
                              teacherWhen=['2026-11-30T09:00:00+09:00']*n,
                              done='2026-11-30', completedBy='retired-checker', completedBranch='yeongdo',
                              request='2026-11-29', memo='보존 메모', feedback='보존 피드백',
                              history=[dict(event='previous-reconfirmation', done='2026-11-01')])
                learner['planDates'][ident] = dict(start='2026-01-01', end='2026-02-01', edited=True)
            before = copy.deepcopy(learner)
            ob.fit(learner)
            for ident, order in expected.items():
                current, old = learner['records'][ident], before['records'][ident]
                mapped_order = order
                if ident in ob._SHIFT_TIMING_20261203_MOVES:
                    mapped_order = [order[i] for i in ob._SHIFT_TIMING_20261203_MOVES[ident][2]]
                self.assertEqual(current['teacher'], [i is not None for i in mapped_order])
                for field in ('teacherBy', 'teacherName', 'teacherAt', 'teacherWhen', 'teacherBranch'):
                    self.assertEqual(current[field], [old[field][i] if i is not None else None for i in mapped_order])
                self.assertEqual(current['status'], 'practice' if status in ('review', 'done') else status)
                archive = next(h for h in current['history'] if h.get('splitMigration') == 'kp-2026-12-02-drive-sync-' + ident)
                for field in ('teacher', 'teacherBy', 'teacherName', 'teacherAt', 'teacherWhen', 'teacherBranch',
                              'completedBy', 'completedBranch', 'done', 'memo', 'feedback'):
                    self.assertEqual(archive[field], old[field])
                self.assertEqual(current['history'][:len(old['history'])], old['history'])
                self.assertEqual(current['memo'], old['memo'])
                self.assertEqual(current['feedback'], old['feedback'])
            self.assertEqual(learner['planDates'], before['planDates'])
            self.assertEqual(learner['tests'], before['tests'])
            for ident in set(before['records']) - set(expected):
                self.assertEqual(learner['records'][ident], before['records'][ident])
            once = copy.deepcopy(learner)
            self.assertEqual(ob.fit(json.loads(json.dumps(learner))), once)
        fresh = ob.fit(ob.blank('2026-12-02'))
        for ident in expected:
            self.assertFalse(any(fresh['records'][ident]['teacher']))
            self.assertEqual(fresh['records'][ident]['history'], [])

    def test_retired_yeongdo_tea_keeps_original_id_record_and_schedule_outside_active_scope(self):
        ident = 'yeongdo-material-tea'
        local = self.content['branches']['yeongdo']
        self.assertNotIn(ident, [s['id'] for u in local['units'] for s in u['steps']])
        self.assertNotIn(ident, ob.branch_steps('yeongdo'))
        self.assertEqual(local['retiredSteps'][ident]['title'], '냉침티 3종 제조')
        self.assertNotIn(ident, local.get('redirects', {}))
        self.assertTrue(ob.STEPS[ident]['archived'])
        learner = ob.fit(ob.blank('2026-01-01'))
        learner['records'][ident].update(status='done', teacher=[True], teacherBy=['retired-checker'],
            teacherName=['퇴사한 교육자'], teacherAt=['2026-11-30'], teacherBranch=['yeongdo'],
            done='2026-11-30', completedBy='retired-checker', completedBranch='yeongdo',
            history=[dict(event='previous-reconfirmation', done='2026-11-01')])
        learner['planDates'][ident] = dict(start='2026-01-01', end='2026-02-01', edited=True)
        before = copy.deepcopy(learner)
        self.assertEqual(ob.fit(learner), before)
        self.assertEqual(ob.fit(json.loads(json.dumps(learner))), before)

    def test_synced_source_ranges_photos_and_common_breakage_keep_branch_boundaries(self):
        y, d = self.content['branches']['yeongdo'], self.content['branches']['domoheon']
        steps = {s['id']: s for u in y['units'] for s in u['steps']}
        opening = steps['yeongdo-op-parttime']
        self.assertNotIn('베이스', opening['keyPoints'][0]['text'])
        self.assertIn('베이스 제조', opening['keyPoints'][3]['text'])
        self.assertEqual(len(opening['photos']), 8)
        self.assertTrue(all(y['photos'][p]['cite'].startswith('yeongdo-doc-open|') for p in opening['photos']))
        self.assertEqual(len(steps['yeongdo-space-walk']['photos']), 7)  # 공간 1 + 정수기 1 + 조명 5
        self.assertNotIn('yeongdo-doc-round|바 내부 반납 수납장 층별 용도', y['sections'])
        self.assertIn('NIIMBOT', ob._DRIVE_SYNC_20261202_MOVES['yeongdo-materials-label'][3]['previousChecks'][0])
        self.assertNotIn('NIIMBOT', steps['yeongdo-materials-label']['keyPoints'][0]['text'])
        self.assertNotIn('템플릿', steps['yeongdo-materials-label']['purpose'])
        self.assertIn('라벨 스티커', steps['yeongdo-materials-label']['purpose'])
        syrup = y['sections'][steps['yeongdo-materials-label']['keyPoints'][1]['cites'][0]]
        self.assertEqual(syrup['title'], '일반 설탕시럽 소분')
        self.assertEqual(syrup['no'], '6.5')
        for no, amount in [('6.2', '9배치'), ('6.3', '3배치'), ('6.4', '2배치')]:
            table = y['sections']['yeongdo-doc-materials|' + no]['tables'][0]
            self.assertIn(amount, table['rows'][1][1])
        common = d['documents']['domoheon-doc-breakage']
        self.assertEqual(common['folder'], '매장사업부 공통/근무조별 운영')
        self.assertEqual(common['file'], '잔·접시_파손_기록_절차_SOP_261201_공통.docx')
        domo = next(s for u in d['units'] for s in u['steps'] if s['id'] == 'domoheon-stock-count')
        self.assertEqual(len(domo['keyPoints']), 4)
        self.assertFalse(any('2주' in p['text'] or '이카운트' in p['text'] for p in domo['keyPoints']))
        self.assertIn('잔깨짐', domo['keyPoints'][1]['text'])

    def test_new_common_documents_have_one_shared_lesson_per_branch_in_approved_stages(self):
        expected = {'workly-attendance': 1, 'brewing-practice-log': 6, 'espresso-practice-log': 7}
        counts = {'oncheon': 106, 'marine': 103, 'yeongdo': 105, 'domoheon': 95}
        for branch, course in [('oncheon', self.content), *self.content['branches'].items()]:
            steps = [s for u in course['units'] for s in u['steps']]
            self.assertEqual(len(steps), counts[branch])
            for ident, stage in expected.items():
                places = [u for u in course['units'] if any(s['id'] == ident for s in u['steps'])]
                self.assertEqual(len(places), 1)
                unit = places[0]
                self.assertEqual(unit['stage']['order'], stage)
                suffix = {'workly-attendance': '1.4', 'brewing-practice-log': '6.2',
                          'espresso-practice-log': '7.1' if branch == 'domoheon' else '7.2'}[ident]
                self.assertTrue(unit['no'].endswith(suffix))
                if ident == 'workly-attendance':
                    unit_ids = [s['id'] for s in unit['steps']]
                    self.assertEqual(unit_ids[unit_ids.index(ident) + 1], 'welcome-manual')
                step = next(s for s in steps if s['id'] == ident)
                self.assertEqual(len(step['keyPoints']), 7 if ident == 'workly-attendance' else 6)
                self.assertNotEqual(step['lessonStatus'], 'planned')
                self.assertIn(ident, ob.branch_steps(branch))

    def test_new_common_lessons_leave_every_old_record_and_evaluation_unchanged(self):
        new_ids = ['workly-attendance', 'brewing-practice-log', 'espresso-practice-log']
        learner = ob.fit(ob.blank('2026-01-01'))
        for ident in new_ids:
            learner['records'].pop(ident)
            learner['planDates'].pop(ident)
        for record in learner['records'].values():
            n = len(record['teacher'])
            record.update(status='done', teacher=[True]*n, teacherBy=['retired-checker']*n,
                          teacherName=['퇴사한 교육자']*n, teacherAt=['2026-11-30']*n, teacherBranch=['marine']*n,
                          completedBy='retired-checker', completedBranch='marine', done='2026-11-30',
                          history=[dict(event='previous-reconfirmation', done='2026-11-01')])
        learner['tests']['espresso']['attempts'] = [dict(result='pass', date='2026-05-31', by='retired-checker')]
        before = copy.deepcopy(learner)
        ob.fit(learner)
        for ident, record in before['records'].items():
            self.assertEqual(learner['records'][ident], record)
            self.assertEqual(learner['planDates'][ident], before['planDates'][ident])
        self.assertEqual(learner['tests'], before['tests'])
        for ident, start, end in [('workly-attendance', '2026-01-01', '2026-01-14'),
                                  ('brewing-practice-log', '2026-04-01', '2026-04-30'),
                                  ('espresso-practice-log', '2026-05-01', '2026-05-30')]:
            self.assertEqual(learner['records'][ident]['status'], 'ready')
            self.assertEqual(learner['records'][ident]['teacher'], [False]*(7 if ident == 'workly-attendance' else 6))
            self.assertEqual(learner['records'][ident]['history'], [])
            self.assertEqual(learner['planDates'][ident]['start'], start)
            self.assertEqual(learner['planDates'][ident]['end'], end)
        once = copy.deepcopy(learner)
        self.assertEqual(ob.fit(json.loads(json.dumps(learner))), once)

    def test_practice_forms_and_approved_onboarding_targets_are_preserved(self):
        required = ['근무-일정-및-근태-관리-절차-Workly', '브루잉-연습-운영', '에스프레소-연습-운영',
                    '브루잉-커피-실험-일지', '에스프레소-실험-일지']
        for branch, course in [('oncheon', self.content), *self.content['branches'].items()]:
            for doc in required:
                self.assertIn(doc, course['documents'])
            for ident, form in [('brewing-practice-log', '브루잉-커피-실험-일지'),
                                ('espresso-practice-log', '에스프레소-실험-일지')]:
                step = next(s for u in course['units'] for s in u['steps'] if s['id'] == ident)
                self.assertNotIn('note', step)
                cfg = self.config if branch == 'oncheon' else self.config['branches'][branch]
                self.assertEqual([s['targetMonth'] for s in cfg['stages']], [2, 2, 2, 2, 3, 4, 5, 6])
                self.assertTrue(any(c.startswith(form + '|') for p in step['keyPoints'] for c in p['cites']))
            workly = next(s for u in course['units'] for s in u['steps'] if s['id'] == 'workly-attendance')
            self.assertEqual(len(workly['photos']), 9)

    def test_yeongdo_hygiene_details_use_yj505_without_uncertain_dose_in_work_instructions(self):
        y = self.content['branches']['yeongdo']
        steps = {s['id']: s for u in y['units'] for s in u['steps']}
        grease = '영도점-유지방-분해제-사용-절차'
        for ident, index in [('yeongdo-floor-weekly-tue', 5), ('yeongdo-floor-weekly-thu', 3), ('yeongdo-floor-weekly-sat', 2)]:
            step = steps[ident]
            self.assertEqual(step['photos'], [])
            self.assertTrue(all(c.startswith('yeongdo-doc-weekly|') for c in step['keyPoints'][index]['cites']))
            self.assertNotIn('note', step)
        step = steps['yeongdo-grease-treatment']
        self.assertEqual(len(step['photos']), 4)
        self.assertNotIn('note', step)
        self.assertIn('YJ-505', step['keyPoints'][0]['text'])
        sections = [y['sections'][c] for kp in step['keyPoints'] for c in kp['cites']]
        text = json.dumps(sections, ensure_ascii=False)
        self.assertIn('YJ-505', text)
        self.assertNotIn('유한락스', text)
        self.assertNotIn('약 80%', text)
        self.assertNotIn('2~4L', text)
        self.assertEqual(steps['yeongdo-floor-weekly-wed']['photos'], [])
        self.assertEqual(len(steps['yeongdo-septic-cleaning']['photos']), 12)
        self.assertTrue(all(y['photos'][p]['cite'].startswith('영도점-정화조-청소-작업-절차|')
                            for p in steps['yeongdo-septic-cleaning']['photos']))
        for branch, course in [('oncheon', self.content), ('marine', self.content['branches']['marine']),
                               ('domoheon', self.content['branches']['domoheon'])]:
            self.assertNotIn(grease, course['documents'])

    def test_shift_timing_splits_inherit_only_original_checks_and_keep_completion(self):
        for ident, (marker, n, order, policy) in ob._SHIFT_TIMING_20261203_MOVES.items():
            for status in ('ready', 'practice', 'review', 'done'):
                for pattern in ('none', 'some', 'all'):
                    with self.subTest(ident=ident, status=status, pattern=pattern):
                        learner = ob.fit(ob.blank('2026-01-01'))
                        record = learner['records'][ident]
                        record.update(status=status, teacher=[pattern == 'all' or (pattern == 'some' and i % 2 == 0) for i in range(n)],
                                      self=[False]*n, start='2026-01-02', done='2026-01-03' if status == 'done' else None,
                                      request='2026-01-02' if status == 'review' else None,
                                      completedBy='retired-checker', completedBranch='marine', memo='keep', feedback='keep',
                                      checkBasis=ob.CHECK_BASIS,
                                      kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker],
                                      history=[dict(event='old-reconfirmation')])
                        for key in ARRAYS[2:]:
                            record[key] = [f'{key}-{i}' for i in range(n)]
                        before = copy.deepcopy(learner)
                        ob.fit(learner)
                        old = before['records'][ident]
                        for key in ARRAYS:
                            self.assertEqual(record[key], [old[key][i] for i in order])
                        for key in ('status', 'start', 'done', 'request', 'completedBy', 'completedBranch', 'memo', 'feedback'):
                            self.assertEqual(record[key], old[key])
                        self.assertEqual(record['history'][:-1], old['history'])
                        archive = record['history'][-1]
                        self.assertEqual(archive['teacher'], old['teacher'])
                        self.assertEqual(archive['teacherBy'], old['teacherBy'])
                        self.assertEqual(archive['teacherAt'], old['teacherAt'])
                        self.assertEqual(archive['checkTexts'], policy['previousChecks'])
                        self.assertEqual(learner['planDates'], before['planDates'])
                        self.assertEqual(learner['tests'], before['tests'])
                        self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)
        fresh = ob.fit(ob.blank('2026-01-01'))
        for ident, (_, _, order, _) in ob._SHIFT_TIMING_20261203_MOVES.items():
            self.assertEqual(fresh['records'][ident]['teacher'], [False]*len(order))
            self.assertEqual(fresh['records'][ident]['history'], [])

    def test_shift_timing_sources_separate_actual_times_and_beginner_main_boundaries(self):
        def step(branch, ident):
            course = self.content if branch == 'oncheon' else self.content['branches'][branch]
            return next(s for u in course['units'] for s in u['steps'] if s['id'] == ident)

        for branch in ('oncheon', 'marine', 'yeongdo', 'domoheon'):
            workly = step(branch, 'workly-attendance')
            self.assertEqual(workly['keyPoints'][2]['cites'], ['근무-일정-및-근태-관리-절차-Workly|5.4'])
            self.assertEqual(workly['keyPoints'][3]['cites'], ['근무-일정-및-근태-관리-절차-Workly|5.5'])
            water = step(branch, 'water-filter')
            self.assertIn('정수기-관리-및-필터-교체-절차|6.1', water['keyPoints'][0]['cites'])
            self.assertEqual(water['keyPoints'][1]['cites'], ['정수기-관리-및-필터-교체-절차|6.2'])
            self.assertNotRegex(water['keyPoints'][0]['text'] + water['keyPoints'][1]['text'], r'\d{1,2}:\d{2}|영업 종료 후')
        y = step('yeongdo', 'yeongdo-cl34-close')
        self.assertIn('17:30', y['keyPoints'][2]['text'])
        self.assertIn('18:00 이후', y['keyPoints'][3]['text'])
        self.assertIn('18:00 전에는 세제를 사용하지 않는다', y['keyPoints'][3]['text'])
        self.assertIn('t1:r1', y['keyPoints'][2]['cites'][1])
        self.assertIn('t1:r2-5', y['keyPoints'][3]['cites'][0])
        marine = step('marine', 'marine-close-shift')
        self.assertEqual(marine['keyPoints'][2]['cites'], ['marine-doc-close|6.2#r2-4'])
        d = step('domoheon', 'domoheon-cl4-close')
        self.assertIn('15:00', d['keyPoints'][0]['text'])
        self.assertEqual(d['keyPoints'][0]['cites'], ['domoheon-doc-close|6.3'])
        self.assertEqual(d['keyPoints'][2]['cites'], ['domoheon-doc-close|6.2#t1:r1-6,8-12'])
        for branch, ident in [('oncheon', 'esp-calibration'), ('marine', 'marine-esp-calibration'), ('yeongdo', 'yeongdo-esp-calibration')]:
            course = self.content if branch == 'oncheon' else self.content['branches'][branch]
            location = next(u for u in course['units'] if any(s['id'] == ident for s in u['steps']))
            self.assertEqual(location['stage']['order'], 7)
            refs = [c for kp in step(branch, ident)['keyPoints'] for c in kp['cites'] if '|8.4' in c]
            self.assertTrue(refs and all(c.endswith('#r2-3') for c in refs))

    def test_weekly_filters_include_explicit_op_and_md_tasks_without_changing_weekdays(self):
        for branch, course in [('oncheon', self.content), *self.content['branches'].items()]:
            for unit in course['units']:
                for step in unit['steps']:
                    if 'weekly' not in step['id']:
                        continue
                    texts = [p['text'] for p in step['keyPoints']]
                    if any(t.startswith('[OP·') for t in texts):
                        self.assertIn('OP', step['shift'])
                    if any('MD6/부재 시 MD5' in t or 'MD1 담당' in t for t in texts):
                        self.assertIn('MD', step['shift'])
                    self.assertIn('요일', step['title'])

    def test_supplementary_notes_are_absent_from_all_lesson_and_published_step_data(self):
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        self.assertTrue(all('note' not in lesson for lesson in lessons.values()))
        for course in [self.content, *self.content['branches'].values()]:
            for unit in course['units']:
                for step in unit['steps']:
                    self.assertNotIn('note', step)
            for step in course.get('retiredSteps', {}).values():
                self.assertNotIn('note', step)

    def test_mobile_pdf_ignores_stale_supplementary_note_but_keeps_lesson_text(self):
        import v1_pdf
        course = copy.deepcopy(self.content)
        step = next(s for u in course['units'] for s in u['steps'] if s['id'] == 'workly-attendance')
        step.update(note='REMOVED-SUPPLEMENTARY-NOTE', photos=[])
        written = []
        original = v1_pdf._Doc.multi_cell

        def capture(pdf, *args, **kwargs):
            written.append(str(args[2] if len(args) > 2 else kwargs.get('text', '')))
            return original(pdf, *args, **kwargs)

        with patch.object(v1_pdf._Doc, 'multi_cell', new=capture):
            data, filename = v1_pdf.build(course, step['id'])
        self.assertTrue(data.startswith(b'%PDF'))
        self.assertTrue(filename.endswith('.pdf'))
        self.assertNotIn(step['note'], '\n'.join(written))
        self.assertIn(step['purpose'], written)
        self.assertTrue(all(k['text'] in written for k in step['keyPoints']))

    def test_yeongdo_facility_hygiene_has_independent_procedure_checks(self):
        ids = ['yeongdo-septic-cleaning', 'yeongdo-grease-treatment']
        counts = dict(zip(ids, [5, 4]))
        docs = dict(zip(ids, ['영도점-정화조-청소-작업-절차', '영도점-유지방-분해제-사용-절차']))
        for branch, course in [('oncheon', self.content), *self.content['branches'].items()]:
            for ident in ids:
                places = [u for u in course['units'] if any(s['id'] == ident for s in u['steps'])]
                if branch != 'yeongdo':
                    self.assertEqual(places, [])
                    continue
                self.assertEqual([u['no'] for u in places], ['Y3.6'])
                self.assertEqual(places[0]['title'], '시설·장비 관리·이상 보고')
                step = next(s for s in places[0]['steps'] if s['id'] == ident)
                self.assertEqual(len(step['keyPoints']), counts[ident])
                self.assertEqual(len(ob.STEPS[ident]['checks']), counts[ident])
                for index, kp in enumerate(step['keyPoints'], 1):
                    self.assertTrue(all(c.startswith(docs[ident] + '|') for c in kp['cites']))
                    procedure_sections = [c.split('|')[1].split('#')[0] for c in kp['cites']
                                          if c.split('|')[1].startswith('5.')]
                    self.assertEqual(procedure_sections, [f'5.{index}'])
                covered = {c.split('|')[1].split('#')[0] for kp in step['keyPoints'] for c in kp['cites']}
                self.assertTrue({'3', '4', '6'} <= covered)
                if ident == 'yeongdo-septic-cleaning':
                    self.assertIn('5', covered)  # 부품 분리·재조립 순서 개요 보존
                self.assertNotIn(ident, ob.KP_MOVES)

    def test_new_yeongdo_facility_lessons_preserve_old_completion_and_saved_history(self):
        ids = ['yeongdo-septic-cleaning', 'yeongdo-grease-treatment']
        learner = ob.fit(ob.blank('2026-01-01'))
        for ident in ids:
            learner['records'].pop(ident)
            learner['planDates'].pop(ident)
        for record in learner['records'].values():
            n = len(record['teacher'])
            record.update(status='done', teacher=[True]*n, teacherBy=['retired-checker']*n,
                          teacherName=['퇴사한 확인자']*n, teacherAt=['2026-12-01']*n,
                          teacherBranch=['yeongdo']*n, done='2026-12-01', completedBy='retired-checker',
                          completedBranch='yeongdo', history=[dict(event='previous-reconfirmation')])
        learner['tests']['espresso']['attempts'] = [dict(result='pass', date='2026-05-31')]
        before = copy.deepcopy(learner)
        ob.fit(learner)
        for ident, record in before['records'].items():
            self.assertEqual(learner['records'][ident], record)
        for ident, dates in before['planDates'].items():
            self.assertEqual(learner['planDates'][ident], dates)
        self.assertEqual(learner['tests'], before['tests'])
        for ident in ids:
            self.assertEqual(learner['records'][ident]['status'], 'ready')
            expected_count = 5 if ident == 'yeongdo-septic-cleaning' else 4
            self.assertEqual(learner['records'][ident]['teacher'], [False]*expected_count)
            self.assertEqual(learner['records'][ident]['history'], [])
        self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)


class ApprovedDriveDecember4Tests(unittest.TestCase):
    def test_original_op1_record_runs_old_and_new_moves_without_rechecking_new_topics(self):
        original = dict(status='done', teacher=[True,True,True], self=[False]*3,
            teacherBy=['original-checker']*3, teacherWhen=['2026-11-01']*3,
            done='2026-11-01', completedBy='original-checker', checkBasis='older-check-basis', history=[])
        learner = dict(join='2026-01-01', records={'esp-shift':original}, planDates={})
        ob.fit(learner)
        record = learner['records']['esp-shift']
        self.assertEqual(record['teacher'], [False]*5+[True,True])
        self.assertEqual(record['teacherBy'][-2:], ['original-checker']*2)
        self.assertEqual(record['status'], 'practice')
        self.assertTrue(any(h.get('teacher')==[True]*3 and h.get('completedBy')=='original-checker' for h in record['history']))
        self.assertIn('sourceSnapshot', record['history'][-1])
        once=copy.deepcopy(learner)
        self.assertEqual(ob.fit(learner), once)

    @before_firstday_standardization
    @before_material_restructure
    def test_explicit_moves_preserve_evidence_plans_and_tests_and_do_not_repeat(self):
        for ident, (marker, n, order, policy) in ob._DRIVE_SOURCE_20261204_MOVES.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(id=ident, status=status):
                    learner = ob.fit(ob.blank('2026-01-01'))
                    record = learner['records'][ident]
                    record.update(status=status, teacher=[status == 'done' or i % 2 == 0 for i in range(n)],
                        self=[False]*n, done='2026-12-01' if status == 'done' else None,
                        request='2026-12-01' if status == 'review' else None,
                        completedBy='former-checker', completedBranch='marine', memo='유지', feedback='유지',
                        history=[dict(event='previous-reconfirmation')], checkBasis=ob.CHECK_BASIS,
                        kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
                    for key in ARRAYS[2:]: record[key] = [f'{key}-{i}' for i in range(n)]
                    before = copy.deepcopy(learner)
                    ob.fit(learner)
                    for key in ARRAYS:
                        empty = False if key in ('self', 'teacher') else None
                        self.assertEqual(record[key], [empty if i is None else before['records'][ident][key][i] for i in order])
                    archived = record['history'][-1]
                    self.assertEqual(archived['teacher'], before['records'][ident]['teacher'])
                    self.assertEqual(archived['teacherBy'], before['records'][ident]['teacherBy'])
                    self.assertEqual(archived['completedBy'], 'former-checker')
                    self.assertEqual(archived['sourceSnapshot'], policy['previousSources'])
                    self.assertEqual(learner['planDates'], before['planDates'])
                    self.assertEqual(learner['tests'], before['tests'])
                    if not policy['preserveCompletion'] and status in ('done', 'review'):
                        self.assertEqual(record['status'], 'practice')
                        self.assertIsNone(record['done'])
                    else:
                        self.assertEqual(record['status'], status)
                    once = copy.deepcopy(learner)
                    self.assertEqual(ob.fit(learner), once)

    def test_approved_counts_branch_exceptions_and_source_projections(self):
        import v1_build as vb
        root = json.loads((ROOT/'v1_content.json').read_text(encoding='utf8'))
        self.assertEqual([len([s for u in c['units'] for s in u['steps']]) for _,c in vb.branch_contents(root)], [106,103,105,95])
        self.assertEqual(len(ob.STEPS['esp-shift']['checks']), 7)
        self.assertEqual(len(ob.STEPS['yeongdo-open-rain']['checks']), 4)
        marine = root['branches']['marine']
        self.assertEqual(marine['sections']['marine-doc-materials|6.9']['title'], '타임')
        self.assertEqual(marine['sections']['marine-doc-materials|6.10']['title'], '카카오닙스')
        self.assertEqual(marine['sections']['marine-doc-materials|6.11']['title'], '호박차')
        domo = root['branches']['domoheon']
        body = json.dumps({k:v for k,v in domo['sections'].items() if k.startswith('domoheon-doc-cleaning|')}, ensure_ascii=False)
        self.assertIn('회색행주', body)
        self.assertIn('스퀴지는 사용하지 않는다', body)
        self.assertIn('공용 화장실은 청소 대상에서 제외', body)
        self.assertIn('마감 청소', body)
        for branch, course in vb.branch_contents(root):
            self.assertEqual({u['stage']['order'] for u in course['units']}, set(range(1,9)))
            for unit in course['units']:
                for step in unit['steps']:
                    if step['title'].startswith('고객 관점의 라운딩'):
                        self.assertEqual(unit['stage']['order'], 1)
                        self.assertTrue(unit['no'].endswith('1.3'))
        self.assertEqual(marine['sections']['marine-doc-materials|6.5']['tables'][0]['rows'][5][1], '1,800g')
        self.assertIn('900g', json.dumps(marine['sections']['marine-doc-materials|5.1.2'], ensure_ascii=False))


class MaterialManufactureUnitsTests(unittest.TestCase):
    """Approved December 7 units: one full recipe, explicit record migration, no live DB."""

    def test_counts_and_exact_retained_check_mapping(self):
        content = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        expected = {'oncheon': (7, 15, 6), 'marine': (11, 17, 6),
                    'yeongdo': (4, 10, 3), 'domoheon': (6, 20, 6)}
        for branch, course in [('oncheon', content), *content['branches'].items()]:
            unit = next(u for u in course['units'] if u['id'].endswith('3.2'))
            changed = [s for s in unit['steps'] if s['id'] in ob._MATERIAL_MANUFACTURE_20261207_MOVES]
            self.assertEqual((len(unit['steps']), sum(len(s['keyPoints']) for s in unit['steps']), len(changed)), expected[branch])
        moves = ob._MATERIAL_MANUFACTURE_20261207_MOVES
        self.assertEqual(len(moves), 21)
        self.assertEqual(sum(sum(i is None for i in m[2]) for m in moves.values()), 44)
        retained = {ident: m[2] for ident, m in moves.items() if any(i is not None for i in m[2])}
        self.assertEqual(retained, {
            'materials-product-0': [None, 3], 'materials-product-1': [None, 4],
            'materials-product-2': [None, 4], 'materials-product-3': [None, 2],
            'materials-product-4': [None, 3], 'materials-product-5': [None, 3],
            'domoheon-materials-label': [0, 1, None, None]})
        self.assertEqual(moves['yeongdo-material-candy'][1:3], (2, [None, None]))

    def test_new_criteria_remain_unchecked_and_old_evidence_is_archived_once(self):
        for ident, (marker, n, order, policy) in ob._MATERIAL_MANUFACTURE_20261207_MOVES.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    learner = ob.fit(ob.blank('2026-01-01'))
                    r = learner['records'][ident]
                    r.update(status=status, self=[i % 2 == 0 for i in range(n)],
                        teacher=[status == 'done' or i % 2 == 0 for i in range(n)],
                        teacherBy=['retired-checker'] * n, teacherName=['퇴사한 교육자'] * n,
                        teacherAt=['2026-12-01T09:00:00+09:00'] * n,
                        teacherWhen=['2026-12-01T09:00:00+09:00'] * n, teacherBranch=['old-branch'] * n,
                        selfAt=['2026-12-01'] * n, selfBy=['learner'] * n,
                        completedBy='retired-checker', completedByName='퇴사한 교육자', completedBranch='old-branch',
                        done='2026-12-01', request='2026-11-30', memo='keep memo', feedback='keep feedback',
                        history=[{'event': 'old-reconfirmation', 'done': '2026-11-01'}],
                        kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
                    learner['planDates'][ident] = dict(start='2026-01-01', end='2026-02-15', edited=True)
                    learner['tests']['espresso']['attempts'] = [dict(result='pass', by='retired-checker')]
                    before = copy.deepcopy(learner)
                    ob.fit(learner)
                    now = learner['records'][ident]
                    for field in ARRAYS:
                        if field not in before['records'][ident]:
                            continue
                        empty = False if field in ('self', 'teacher') else None
                        self.assertEqual(now[field], [empty if i is None else before['records'][ident][field][i] for i in order])
                    archived = now['history'][-1]
                    for field, value in before['records'][ident].items():
                        if field != 'history':
                            self.assertEqual(archived[field], value, field)
                    self.assertEqual(now['history'][:-1], before['records'][ident]['history'])
                    self.assertEqual(archived['checkTexts'], policy['previousChecks'])
                    self.assertEqual(archived['sourceSnapshot'], policy['previousSources'])
                    self.assertEqual(now['status'], 'practice' if status in ('review', 'done') else status)
                    if status in ('review', 'done'):
                        self.assertIsNone(now['done'])
                        self.assertIsNone(now['request'])
                        for field in ('completedBy', 'completedByName', 'completedBranch'):
                            self.assertNotIn(field, now)
                    self.assertEqual(learner['planDates'], before['planDates'])
                    self.assertEqual(learner['tests'], before['tests'])
                    self.assertEqual({k:v for k,v in learner['records'].items() if k != ident},
                                     {k:v for k,v in before['records'].items() if k != ident})
                    self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)
                    # Finishing new checks later is never undone by a repeat fit.
                    now.update(status='done', teacher=[True] * len(order), done='2026-12-07', completedBy='new-checker')
                    self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)

    def test_fresh_learners_skip_old_migrations_and_old_chain_keeps_evidence(self):
        fresh = ob.fit(ob.blank('2026-12-07'))
        for ident, (marker, _, order, _) in ob._MATERIAL_MANUFACTURE_20261207_MOVES.items():
            r = fresh['records'][ident]
            self.assertEqual(r['teacher'], [False] * len(order))
            self.assertEqual(r['history'], [])
            self.assertIn(marker, r['kpMoves'])
        for ident, n in [('marine-material-3', 1), ('yeongdo-material-cooltime', 2)]:
            learner = ob.fit(ob.blank('2026-01-01'))
            learner['records'][ident].update(status='done', teacher=[True] * n,
                teacherBy=['retired-checker'] * n, teacherAt=['2026-11-30'] * n,
                checkBasis=ob.CHECK_BASIS, kpMoves=[], done='2026-11-30', history=[])
            ob.fit(learner)
            r = learner['records'][ident]
            self.assertFalse(any(r['teacher']))
            self.assertEqual(r['history'][0]['teacherBy'], ['retired-checker'] * n)
            self.assertEqual(r['history'][0]['done'], '2026-11-30')
            self.assertTrue(r['history'][-1]['splitMigration'].startswith('kp-2026-12-07-material-manufacture-'))
            self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)

    def test_complete_recipe_is_one_question_and_other_product_procedure_is_excluded(self):
        c = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        def course(branch): return c if branch == 'oncheon' else c['branches'][branch]
        def point(branch, ident, index):
            local = course(branch)
            s = next(s for u in local['units'] for s in u['steps'] if s['id'] == ident)
            return s['keyPoints'][index], [local['sections'][k] for k in s['keyPoints'][index]['cites']]
        p, secs = point('oncheon', 'materials-product-2', 0)
        self.assertEqual([s['title'] for s in secs], ['바닐라 연유', '제조 순서', '① 재료 계량·혼합',
            '② 가열·바닐라빈 손질', '③ 냉각', '④ 바닐라빈 투입·휘핑', '⑤ 소분·냉장 보관', '완료 기준', '추가 소분 조건'])
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        self.assertEqual(lessons['materials-product-2']['keyPoints'][0]['timing']['kind'], 'linked')
        _, marine = point('marine', 'marine-material-3', 0)
        self.assertTrue(any('24시간 숙성' in text for s in marine for text in s['paragraphs']))
        _, syrup = point('domoheon', 'domoheon-material-icetea', 0)
        _, base = point('domoheon', 'domoheon-material-icetea', 2)
        self.assertIn('시럽 제조 순서', [s['title'] for s in syrup])
        self.assertNotIn('베이스 제조 순서', [s['title'] for s in syrup])
        self.assertIn('베이스 제조 순서', [s['title'] for s in base])
        self.assertNotIn('시럽 제조 순서', [s['title'] for s in base])


class ApprovedDriveDecember8Tests(unittest.TestCase):
    """Only approved changed criteria reset; prior evidence and unrelated state survive."""
    moves = ob._DRIVE_REQUESTS_20261208_MOVES

    def setUp(self):
        # 12/08 이관은 승인 당시의 7번 구성으로 검사한다. 12/11 전체 체인은 hygiene_split_test에서 검증한다.
        state = copy.deepcopy(dict(KP_MOVES=ob.KP_MOVES, STEPS=ob.STEPS))
        for ident, move in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            first = state['KP_MOVES'][ident]
            if first[0] == move[0]:
                state['KP_MOVES'].pop(ident)
            else:
                first[3]['next'] = [m for m in first[3].get('next', []) if m[0] != move[0]]
            state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
        patcher = mock.patch.multiple(ob, **state)
        patcher.start()
        self.addCleanup(patcher.stop)
        # Freeze this historical phase before the separately approved first-day rebuild.
        # The latest first-day subclass runs against the complete production chain.
        if self.moves is ob._DRIVE_REQUESTS_20261208_MOVES:
            state = copy.deepcopy(dict(KP_MOVES=ob.KP_MOVES, STEPS=ob.STEPS))
            for move in state['KP_MOVES'].values():
                if len(move) > 3 and move[3].get('next'):
                    move[3]['next'] = [m for m in move[3]['next']
                        if not m[0].startswith(('kp-2026-12-08-firstday-prep-', 'kp-2026-12-08-open-121-123-'))]
            for ident, move in ob._OPEN_SYNC_20261208_MOVES.items():
                state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
            for ident, move in ob._FIRSTDAY_PREP_20261208_MOVES.items():
                state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
            patcher = mock.patch.multiple(ob, **state)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_exact_reconfirmation_scope(self):
        expected = {
            'welcome-prep': [None, None, 2, 3, 4, 5, 6],
            'yeongdo-welcome-prep': [None, None, 2, 3],
            'domoheon-welcome-prep': [None, None, 2],
            'welcome-orientation': [None, None, 2, 3, 4, 5, 6, 7],
            'marine-orientation': [0, None, 2, 3],
            'yeongdo-welcome-orientation': [0, 1, None, 3],
            'domoheon-welcome-orientation': [0, 1, 2, None, 4],
            'marine-md-ecount': [0, 1, None, 3, 4],
            'marine-ecount': [None, None, None],
        }
        self.assertEqual({k: m[2] for k, m in ob._DRIVE_REQUESTS_20261208_MOVES.items()}, expected)
        self.assertEqual(sum(i is None for order in expected.values() for i in order), 15)
        for ident, order in expected.items():
            self.assertEqual(len(ob.STEPS[ident]['checks']), len(order))

    def test_partial_and_complete_records_keep_evidence_and_only_changed_checks_clear_once(self):
        for ident, (marker, n, order, policy) in self.moves.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    learner = ob.fit(ob.blank('2026-01-01'))
                    record = learner['records'][ident]
                    record.update(status=status, self=[i % 2 == 0 for i in range(n)],
                        teacher=[status == 'done' or i % 2 == 0 for i in range(n)],
                        checkBasis=ob.CHECK_BASIS, done='2026-12-07', request='2026-12-06',
                        completedBy='retired-checker', completedByName='퇴사한 교육자', completedBranch='marine',
                        memo='keep memo', feedback='keep feedback',
                        history=[dict(event='prior-reconfirmation', done='2026-11-30')],
                        kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
                    for key in ARRAYS[2:]:
                        record[key] = [f'{key}-{i}' for i in range(n)]
                    learner['planDates'][ident] = dict(start='2026-01-01', end='2026-02-15', edited=True)
                    learner['tests']['espresso']['attempts'] = [dict(result='pass', by='retired-checker')]
                    before = copy.deepcopy(learner)
                    ob.fit(learner)
                    record = learner['records'][ident]
                    old = before['records'][ident]
                    for field in ARRAYS:
                        empty = False if field in ('self', 'teacher') else None
                        self.assertEqual(record[field], [empty if i is None else old[field][i] for i in order])
                    archive = record['history'][-1]
                    for field, value in old.items():
                        if field != 'history':
                            self.assertEqual(archive[field], value, field)
                    self.assertEqual(record['history'][:-1], old['history'])
                    self.assertEqual(archive['checkTexts'], policy['previousChecks'])
                    self.assertEqual(archive['sourceSnapshot'], policy['previousSources'])
                    self.assertEqual(record['status'], 'practice' if status in ('done', 'review') else status)
                    if status in ('done', 'review'):
                        self.assertIsNone(record['done'])
                        self.assertIsNone(record['request'])
                        self.assertNotIn('completedBy', record)
                    self.assertEqual(learner['planDates'], before['planDates'])
                    self.assertEqual(learner['tests'], before['tests'])
                    self.assertEqual({k: v for k, v in learner['records'].items() if k != ident},
                                     {k: v for k, v in before['records'].items() if k != ident})
                    self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)
                    record.update(status='done', teacher=[True] * len(order), done='2026-12-08')
                    self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)

    def test_new_learners_do_not_inherit_old_checks_or_history(self):
        learner = ob.fit(ob.blank('2026-12-08'))
        for ident, (marker, _, order, _) in self.moves.items():
            self.assertEqual(learner['records'][ident]['teacher'], [False] * len(order))
            self.assertEqual(learner['records'][ident]['history'], [])
            self.assertIn(marker, learner['records'][ident]['kpMoves'])

    def test_common_intro_aliases_and_qr_photo_heading_are_current(self):
        mf = json.loads((ROOT / 'source_manifest.json').read_text(encoding='utf-8'))
        docs = {d['id']: d for d in mf['documents']}
        for ident in ('본점-신입-교육-안내', 'marine-doc-intro', 'yeongdo-doc-intro', 'domoheon-doc-intro'):
            self.assertEqual(docs[ident]['file'], '신입_교육_안내_261208_GUI.docx')
            self.assertEqual(docs[ident]['folder'], '매장사업부 공통/입사·근무 준비')
            self.assertTrue(docs[ident]['approvedBranchView'])
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        hall = lessons['marine-hall-round']
        self.assertEqual(len(hall['photos']), 3)
        self.assertNotIn('스마트오더', json.dumps(hall, ensure_ascii=False))
        self.assertIn('QR오더', json.dumps(hall, ensure_ascii=False))


class CommonMachineQrTransitionTests(ApprovedDriveDecember8Tests):
    """Reuse evidence-preservation checks for the separately approved REQ-116~120 scope."""
    moves = ob._COMMON_MACHINE_QR_20261208_MOVES

    def test_exact_reconfirmation_scope(self):
        expected = {
            'black-eagle-daily': [0, 1, 2, 3, None, 5, None, 7],
            'marine-linea': [0, 1, 2, 3, None, 5, None, 7],
            'yeongdo-moai': [0, None, None, None, 4],
            'orders-smart': [None, None, 2, None, 4],
            'marine-orders-smart': [None, None, 2, 3, 4],
            'yeongdo-orders-smart': [None, None, 2],
            'pickup-bakery': [0, 1, 2, None], 'menu-sequence': [0, 1, None, None]}
        self.assertEqual({k: m[2] for k, m in self.moves.items()}, expected)
        self.assertEqual(sum(i is None for order in expected.values() for i in order), 17)
        for ident, order in expected.items():
            self.assertEqual(len(ob.STEPS[ident]['checks']), len(order))

    def test_common_intro_aliases_and_qr_photo_heading_are_current(self):
        # REQ-114's Linea location was superseded by approved common-source consolidation.
        mf = json.loads((ROOT / 'source_manifest.json').read_text(encoding='utf-8'))
        docs = {d['id']: d for d in mf['documents']}
        common = '매장사업부 공통/장비 기기 관리'
        peer = docs['마노-자동-탬핑기-데일리-청소-절차']
        for ident in ('블랙이글-데일리-청소-절차', 'marine-doc-linea', 'yeongdo-doc-moai'):
            self.assertEqual(docs[ident]['folder'], common)
            self.assertEqual(docs[ident]['folderKey'], peer['folderKey'])
            self.assertEqual(docs[ident]['file'], '공통_에스프레소_머신_데일리_청소_절차_261208_SOP.docx')
        self.assertEqual(docs['스마트오더-접수-전달']['file'], 'QR오더_접수_전달_261208_SOP.docx')

    def test_all_common_procedures_and_only_own_machine_controls_and_images_are_connected(self):
        content = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        for branch, ident, doc, own, control in [
            ('oncheon', 'black-eagle-daily', '블랙이글-데일리-청소-절차', '4.2.2', '회전 다이얼'),
            ('marine', 'marine-linea', 'marine-doc-linea', '4.2.1', 'T1·T3'),
            ('yeongdo', 'yeongdo-moai', 'yeongdo-doc-moai', '4.2.3', '3초간')]:
            local = content if branch == 'oncheon' else content['branches'][branch]
            step = next(s for u in local['units'] for s in u['steps'] if s['id'] == ident)
            keys = {k for p in step['keyPoints'] for k in p['cites']}
            body = json.dumps([local['sections'][k] for k in keys], ensure_ascii=False)
            for ref in ('4.1', '4.3', '4.4', '4.5', '4.6', '4.7', '4.8', '4.9', '5', '6'):
                self.assertIn(doc + '|' + ref, keys)
            self.assertIn(control, body)
            for term in ('80%', '10분 이상', '제조사가 허용', '압력 해소', '임의로 사용을 재개하지'):
                self.assertIn(term, body)
            for other in {'4.2.1', '4.2.2', '4.2.3'} - {own}:
                self.assertFalse(any(k.startswith(doc + '|' + other) for k in keys))
            self.assertEqual(len(step['photos']), 2)
            self.assertEqual([local['photos'][p]['cite'] for p in step['photos']], [doc+'|4', doc+'|'+own])
            for photo in step['photos']:
                p = local['photos'][photo]
                self.assertTrue(p['readable'])
                self.assertTrue(p['wide'])
                self.assertTrue((ROOT / p['src']).is_file())
                self.assertTrue((ROOT / p['zoom']['src']).is_file())
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        for ident in ('orders-smart', 'marine-orders-smart', 'yeongdo-orders-smart'):
            lesson = lessons[ident]
            self.assertTrue(lesson['title'].startswith('QR오더'))
            published = next(s for course in [content, *content['branches'].values()]
                             for unit in course['units'] for s in unit['steps'] if s['id'] == ident)
            self.assertEqual(published['title'], 'QR오더 접수·확인·제조 전달')
            self.assertIn('스마트오더', lesson['purpose'])  # Old search term remains accessible.
            self.assertIn('자동 수락', lesson['keyPoints'][0]['text'])
            self.assertFalse(any('「거절」' in p['text'] for p in lesson['keyPoints']))
            self.assertIn(['스마트오더-접수-전달', '5.5'], lesson['keyPoints'][4 if ident == 'orders-smart' else 2]['cites'])
        self.assertNotIn('더블 클릭', json.dumps(lessons['yeongdo-moai'], ensure_ascii=False))

    def test_previous_source_images_survive_and_historical_chain_runs_once(self):
        log = json.loads((ROOT / 'source_log.json').read_text(encoding='utf-8'))['entries']
        entry = next(e for e in log if e['id'] == '2026-12-08-common-machine-qr-req116-120')
        self.assertEqual(len(entry['retainedPhotos']), 2)
        for asset in entry['retainedPhotos']:
            self.assertTrue((ROOT / asset['src']).is_file())
        for ident, newest in self.moves.items():
            n = ob._check_moves(ident)[0][1]
            learner = ob.fit(ob.blank('2026-01-01'))
            learner['records'][ident].update(status='done', teacher=[True]*n, self=[False]*n,
                teacherBy=['retired-checker']*n, teacherAt=['2026-11-30']*n, done='2026-11-30',
                completedBy='retired-checker', history=[], kpMoves=[], checkBasis=ob.CHECK_BASIS)
            ob.fit(learner)
            record = learner['records'][ident]
            self.assertEqual(record['history'][0]['teacherBy'], ['retired-checker']*n)
            self.assertEqual(record['history'][0]['done'], '2026-11-30')
            self.assertEqual(record['history'][-1]['splitMigration'], newest[0])
            self.assertTrue(all(not record['teacher'][i] for i, old in enumerate(newest[2]) if old is None))
            self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)


if __name__ == '__main__':
    unittest.main()


class FirstDayStandardizationTests(ApprovedDriveDecember8Tests):
    """New criteria start unchecked; unchanged checks and historic evidence survive."""
    moves = ob._FIRSTDAY_PREP_20261208_MOVES

    def test_exact_reconfirmation_scope(self):
        expected = {'welcome-prep': [None, None, None, None, 6],
            'marine-hygiene': [None] * 5, 'yeongdo-welcome-prep': [None] * 5,
            'domoheon-welcome-prep': [None] * 5,
            'marine-welcome-hygiene': [0, 1, 2, 3, None, None, None, None],
            'marine-space': [0, 1, 2, None]}
        self.assertEqual({k: m[2] for k, m in self.moves.items()}, expected)
        self.assertEqual(sum(i is None for order in expected.values() for i in order), 24)
        self.assertEqual(sum(i is not None for order in expected.values() for i in order), 8)
        for ident, order in expected.items():
            self.assertEqual(len(ob.STEPS[ident]['checks']), len(order))

    def test_common_intro_aliases_and_qr_photo_heading_are_current(self):
        content = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        lessons = json.loads((ROOT / 'v1_lessons.json').read_text(encoding='utf-8'))['lessons']
        for branch, ident in [('oncheon','welcome-prep'), ('marine','marine-hygiene'),
                ('yeongdo','yeongdo-welcome-prep'), ('domoheon','domoheon-welcome-prep')]:
            local = content if branch == 'oncheon' else content['branches'][branch]
            unit, step = next((u,s) for u in local['units'] for s in u['steps'] if s['id']==ident)
            self.assertEqual(step['title'], '첫 출근 준비')
            self.assertTrue(str(unit.get('id','')).startswith(('O1.1','M1.1','Y1.1','D1.1')) or
                '입사' in unit['title'] or '첫' in unit['title'])
            self.assertEqual(len(step['keyPoints']), 5)
            text = ' '.join(p['text'] for p in step['keyPoints'])
            self.assertIn('9:00', text)
            self.assertIn('매장 1층', text)
            self.assertIn('본명(한글·영문)', text)
            self.assertIn('닉네임(한글·영문)', text)
            for p in step['keyPoints']:
                for key in p['cites']:
                    self.assertIn(key, local['sections'])
            self.assertEqual(len(step['photos']), 2)
            self.assertNotIn('note', lessons[ident])
        marine = lessons['marine-hygiene']['keyPoints'][4]['text']
        self.assertLess(marine.index('매장 1층'), marine.index('관리자와 직원 휴게공간'))
        self.assertLess(marine.index('개인 물품·의류'), marine.index('매장 안내가 필요할 때'))
        self.assertLess(marine.index('매장 안내가 필요할 때'), marine.index('앞치마를 착용'))
        self.assertIn('락커룸', lessons['yeongdo-welcome-prep']['keyPoints'][4]['text'])
        self.assertIn('백바 옷 보관창고', lessons['domoheon-welcome-prep']['keyPoints'][4]['text'])
        # First-day work contains no manufacture/shift setup or bean quantities.
        self.assertNotIn('원두', marine)
        self.assertEqual(len(lessons['marine-welcome-hygiene']['keyPoints']), 3)  # 12/11 잔 위생 3개로 분리 승인
        self.assertEqual(len(lessons['marine-space']['keyPoints']), 4)

    def test_previous_drive_criteria_then_standardization_chain(self):
        for ident in ('welcome-prep','yeongdo-welcome-prep','domoheon-welcome-prep'):
            first = ob._DRIVE_REQUESTS_20261208_MOVES[ident]
            latest = self.moves[ident]
            learner = ob.fit(ob.blank('2026-01-01'))
            record = learner['records'][ident]
            record.update(status='done', teacher=[True] * first[1], self=[False] * first[1],
                teacherBy=['retired-checker'] * first[1], done='2026-12-01',
                completedBy='retired-checker', checkBasis=ob.CHECK_BASIS, history=[],
                kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] not in (first[0],latest[0])])
            ob.fit(learner)
            self.assertEqual(record['teacher'], [i is not None for i in latest[2]])
            self.assertEqual(len(record['history']), 2)
            self.assertEqual(record['history'][0]['completedBy'], 'retired-checker')
            self.assertEqual(record['history'][0]['done'], '2026-12-01')
            self.assertEqual(record['history'][0]['sourceSnapshot'], first[3]['previousSources'])
            self.assertEqual(record['history'][1]['sourceSnapshot'], latest[3]['previousSources'])
            self.assertEqual(record['status'], 'practice')
            self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)


    def test_marine_previous_hygiene_and_space_chain_does_not_restore_old_checks(self):
        for ident, expected in [('marine-welcome-hygiene', [True, True, True, False, False, False, False, False]),
                                ('marine-space', [True, True, False, False])]:
            first = ob.KP_MOVES[ident] if ident == 'marine-welcome-hygiene' else ob._DRIVE_SOURCE_20261204_MOVES[ident]
            latest = self.moves[ident]
            learner = ob.fit(ob.blank('2026-01-01'))
            record = learner['records'][ident]
            record.update(status='done', teacher=[True] * first[1], self=[False] * first[1],
                teacherBy=['former-checker'] * first[1], done='2026-11-30', completedBy='former-checker',
                checkBasis=ob.CHECK_BASIS, history=[],
                kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] not in (first[0], latest[0])])
            ob.fit(learner)
            self.assertEqual(record['teacher'], expected)
            self.assertEqual(len(record['history']), 2)
            self.assertEqual(record['history'][0]['done'], '2026-11-30')
            self.assertEqual(record['history'][0]['completedBy'], 'former-checker')
            self.assertEqual(record['history'][-1]['sourceSnapshot'], latest[3]['previousSources'])
            self.assertEqual(record['status'], 'practice')
            self.assertEqual(ob.fit(copy.deepcopy(learner)), learner)


class ApprovedOpenSyncTests(ApprovedDriveDecember8Tests):
    """Approved REQ-121~123: six lessons, nine changed/split criteria, historic evidence."""
    moves = ob._OPEN_SYNC_20261208_MOVES

    def test_exact_reconfirmation_scope(self):
        expected = {'daily-open-form': [0, 1, None, 3],
            'marine-open-overview': [None, None, 2, 3, 4, 5, None, 7, 8],
            'marine-op-parttime': [None], 'marine-open-rain': [None, None, 1],
            'marine-main-ordering': [None], 'yeongdo-op-parttime': [0, 1, 2, None, 4]}
        self.assertEqual({k: m[2] for k, m in self.moves.items()}, expected)
        self.assertEqual(sum(i is None for order in expected.values() for i in order), 9)
        for ident, order in expected.items():
            self.assertEqual(len(ob.STEPS[ident]['checks']), len(order))
        # Data-only QR name changes never reset already earned criteria.
        for ident in ('op3-role','marine-orders-smart','marine-op1','marine-esp-shift',
                      'yeongdo-daily-role','yeongdo-daily-handover'):
            self.assertNotIn(ident, self.moves)

    def test_common_intro_aliases_and_qr_photo_heading_are_current(self):
        content=json.loads((ROOT/'v1_content.json').read_text(encoding='utf8'))
        lessons=json.loads((ROOT/'v1_lessons.json').read_text(encoding='utf8'))['lessons']
        def step(branch, ident):
            co=content if branch=='oncheon' else content['branches'][branch]
            return co,next(s for u in co['units'] for s in u['steps'] if s['id']==ident)
        co,s=step('oncheon','daily-open-form')
        body=json.dumps([co['sections'][k] for k in s['keyPoints'][2]['cites']],ensure_ascii=False)
        self.assertIn('20%',body);self.assertIn('80%',body)
        self.assertIn('처마등은 우천 시 또는 주변이 어두울 때만',body)
        self.assertNotIn('샹들리에·처마등 밝기',s['keyPoints'][2]['text'])
        co,s=step('marine','marine-open-rain')
        self.assertEqual(len(s['keyPoints']),3)
        self.assertEqual([p['cites'] for p in s['keyPoints']],
            [['marine-doc-open|5.9#t1:r1-4'],['marine-doc-open|5.9#t1:r5-7'],['marine-doc-open|5.10']])
        first,second,third=[json.dumps([co['sections'][k] for k in p['cites']],ensure_ascii=False) for p in s['keyPoints']]
        self.assertIn('OP 파트타이머·OP2·OP7',first)
        self.assertNotIn('비가 그치면',first)
        self.assertIn('비가 그치면',second)
        self.assertIn('건조',second)
        self.assertNotIn('퇴근 전',first+second)
        self.assertIn('오픈조 퇴근 전 확인·인계',third)
        self.assertNotIn('우천 시 대응',third)
        self.assertEqual([co['photos'][k]['cite'] for k in s['photos']],['marine-doc-open|5.9']*4)
        self.assertEqual(len(s['photos']),4)
        for key in s['photos']:
            self.assertTrue((ROOT/co['photos'][key]['src']).is_file())
        co,s=step('marine','marine-main-ordering')
        text=json.dumps([co['sections'][k] for k in s['keyPoints'][0]['cites']],ensure_ascii=False)
        for word in ('[장보기품목]','구매 사이트','관리자의 구매 승인','15:00'):
            self.assertIn(word,text)
        self.assertIn('메인 바리스타',s['keyPoints'][0]['text'])
        self.assertIn('OP2 수행',s['keyPoints'][0]['text'])
        co,s=step('yeongdo','yeongdo-op-parttime')
        text=json.dumps([co['sections'][k] for k in s['keyPoints'][3]['cites']],ensure_ascii=False)
        self.assertIn('다른 색상 행주와 함께',text)
        self.assertIn('흰색 행주 및 흰색 린넨과 섞이지 않도록',text)
        self.assertIn('영도점 재료 제조',text)
        self.assertNotIn('오렌지 맛사탕 제조·건조·보관 기준 (OP 파트타이머 담당)',text)
        self.assertEqual(len(lessons['yeongdo-material-candy']['keyPoints']),2)
        for ident,n in [('welcome-prep',5),('marine-hygiene',5),('yeongdo-welcome-prep',5),
                        ('domoheon-welcome-prep',5),('marine-welcome-hygiene',3),('marine-space',4)]:
            self.assertEqual(len(lessons[ident]['keyPoints']),n)

    def test_qr_names_and_doc_ids_change_without_resetting_other_records(self):
        lessons=json.loads((ROOT/'v1_lessons.json').read_text(encoding='utf8'))['lessons']
        for ident, j in [('op3-role',0),('op3-role',2),('marine-orders-smart',3),
                         ('marine-op1',1),('yeongdo-daily-handover',0)]:
            self.assertIn('QR오더',lessons[ident]['keyPoints'][j]['text'])
            self.assertNotIn('스마트오더',lessons[ident]['keyPoints'][j]['text'])
        mf=json.loads((ROOT/'source_manifest.json').read_text(encoding='utf8'))
        docs={d['id']:d for d in mf['documents']}
        for ident, name in [('오픈조-근무-절차','본점_오픈조_근무_절차_261208_SOP.docx'),
                ('marine-doc-open','마린시티점_오픈조_근무_절차_261210_SOP.docx'),
                ('yeongdo-doc-open','영도점_오픈조_근무_절차_261208_SOP.docx')]:
            self.assertEqual(docs[ident]['file'],name)
            self.assertTrue(docs[ident]['folderKey'])
        learner=ob.fit(ob.blank('2026-01-01'))
        for ident in ('marine-orders-smart','op3-role','marine-op1','marine-esp-shift','yeongdo-daily-handover'):
            r=learner['records'][ident];n=len(ob.STEPS[ident]['checks'])
            r.update(status='done',teacher=[True]*n,done='2026-12-08',completedBy='former-checker')
        before=copy.deepcopy(learner);self.assertEqual(ob.fit(learner),before)

    def test_rain_previous_completion_is_archived_and_departure_check_moves_once(self):
        ident='marine-open-rain';marker,n,order,policy=self.moves[ident]
        learner=ob.fit(ob.blank('2026-01-01'));r=learner['records'][ident]
        r.update(status='done',teacher=[True,True],self=[False,False],done='2026-12-07',
                 completedBy='retired-checker',teacherBy=['installer','departure-checker'],
                 teacherAt=['2026-12-06','2026-12-07'],teacherBranch=['marine','marine'],
                 history=[],checkBasis=ob.CHECK_BASIS,
                 kpMoves=[m[0] for m in ob._check_moves(ident) if m[0]!=marker])
        ob.fit(learner)
        self.assertEqual(r['teacher'],[False,False,True])
        self.assertEqual(r['teacherBy'],[None,None,'departure-checker'])
        self.assertEqual(r['teacherAt'],[None,None,'2026-12-07'])
        self.assertEqual(r['history'][-1]['completedBy'],'retired-checker')
        self.assertEqual(r['history'][-1]['done'],'2026-12-07')
        self.assertEqual(r['status'],'practice')
        self.assertEqual(ob.fit(copy.deepcopy(learner)),learner)


class CustomerStoryHoldTests(unittest.TestCase):
    """A held course stops affecting current assignments without deleting evidence."""
    expected = {
        'oncheon': ('customer-story', 106, 466),
        'marine': ('marine-customer-story', 103, 388),
        'yeongdo': ('yeongdo-customer-story', 105, 401),
        'domoheon': ('domoheon-customer-story', 95, 327),
    }

    def test_all_four_courses_exclude_story_and_keep_history_ids(self):
        root = json.loads((ROOT / 'v1_content.json').read_text(encoding='utf-8'))
        held = {x[0] for x in self.expected.values()}
        for branch, (ident, count, questions) in self.expected.items():
            course = root if branch == 'oncheon' else root['branches'][branch]
            steps = [s for u in course['units'] for s in u['steps']]
            self.assertEqual(len(steps), count)
            self.assertEqual(sum(len(s.get('keyPoints') or s['checks']) for s in steps), questions)
            self.assertTrue(held.isdisjoint(s['id'] for s in steps))
            self.assertTrue(held.isdisjoint(ob.branch_steps(branch)))
            self.assertIn(ident, course['retiredSteps'])
            self.assertTrue(ob.STEPS[ident]['archived'])
            self.assertEqual(course['retiredSteps'][ident]['checks'], ob.STEPS[ident]['checks'])
            self.assertNotIn(ident, course.get('redirects', {}))
        self.assertTrue(held.isdisjoint(s['id'] for u in ob.COURSE['units'] for s in u['steps']))
        legacy_html = (ROOT / 'onboarding.html').read_text(encoding='utf-8')
        legacy = json.loads(re.search(r'<script id="source-data" type="application/json">(.*?)</script>',
                                      legacy_html, re.S).group(1))
        self.assertTrue(held.isdisjoint(s['id'] for u in legacy['courseData']['units'] for s in u['steps']))
        self.assertTrue(held.isdisjoint(t.get('step') for t in legacy['learningTargets']))

    def test_hold_preserves_records_dates_and_evaluations_on_repeated_reads(self):
        for status in ('ready', 'practice', 'review', 'done'):
            learner = ob.fit(ob.blank('2026-01-01'))
            for branch, (ident, _, _) in self.expected.items():
                r = learner['records'][ident]
                n = len(r['teacher'])
                r.update(status=status, teacher=[status == 'done' or i % 2 == 0 for i in range(n)],
                         self=[False] * n, teacherBy=['former-checker'] * n,
                         teacherAt=['2026-12-01'] * n, teacherName=['퇴사한 확인자'] * n,
                         teacherBranch=[branch] * n, completedBy='former-checker',
                         completedBranch=branch, done='2026-12-01' if status == 'done' else None,
                         request='2026-11-30', attempt=3, memo='보존', feedback='재확인',
                         history=[dict(event='prior-attempt', done='2026-11-01')])
                learner['planDates'][ident] = dict(start='2026-01-01', end='2026-03-01', edited=True)
            learner['tests']['espresso']['attempts'] = [dict(result='pass', date='2026-06-01')]
            before = copy.deepcopy(learner)
            self.assertEqual(ob.fit(learner), before)
            self.assertEqual(ob.fit(json.loads(json.dumps(learner))), before)

    def test_held_completion_never_changes_current_assignment_totals(self):
        service = ob.Service.__new__(ob.Service)
        learner = ob.fit(ob.blank('2026-01-01'))
        held = {x[0] for x in self.expected.values()}
        for branch in self.expected:
            for ident in held:
                learner['records'][ident]['status'] = 'ready'
            before = service.assignments(learner, True, branch)
            for ident in held:
                learner['records'][ident]['status'] = 'done'
            self.assertEqual(service.assignments(learner, True, branch), before)
            self.assertTrue(held.isdisjoint(before['available'] + before['waiting'] +
                                           before['upcoming'] + before['completed']))
