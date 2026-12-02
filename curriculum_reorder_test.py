"""Eight-stage curriculum and history migration use isolated learners, never a live DB."""
import copy
import json
import unittest
from pathlib import Path

import onboarding as ob

ROOT = Path(__file__).parent
ARRAYS = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
          'teacherName', 'teacherWhen', 'teacherBranch')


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
                self.assertTrue(old_ids <= set(ids))
                self.assertTrue(all(s['lessonStatus'] != 'planned' for s in steps))
                position = {s['id']: u['stage']['order'] for u in course['units'] for s in u['steps']}
                for ident, stage in [('making-test', 5), ('brewing-test', 6), ('esp-test', 7)]:
                    self.assertEqual(position[ident], stage)
                    stage_ids = [s['id'] for u in course['units'] if u['stage']['order'] == stage for s in u['steps']]
                    self.assertEqual(stage_ids[-1], ident)
                self.assertTrue(all('에스프레소 테스트 합격' in u['stage']['summary'] for u in course['units'] if u['stage']['order'] == 8))
                cfg = self.config if branch == 'oncheon' else self.config['branches'][branch]
                self.assertEqual([s['targetMonth'] for s in cfg['stages']], [2, 2, 2, 2, 3, 4, 5, 6])

    def test_early_service_topics_are_in_first_stage_once_in_every_branch(self):
        targets = {
            'oncheon': ['welcome-hygiene', 'floor-round', 'customer-complaint', 'customer-story'],
            'marine': ['marine-welcome-hygiene', 'marine-round-check', 'customer-complaint', 'marine-customer-story'],
            'yeongdo': ['yeongdo-welcome-hygiene', 'yeongdo-floor-round', 'customer-complaint', 'yeongdo-customer-story'],
            'domoheon': ['domoheon-welcome-hygiene', 'domoheon-floor-round', 'customer-complaint', 'domoheon-customer-story'],
        }
        for branch, ids in targets.items():
            course = self.content if branch == 'oncheon' else self.content['branches'][branch]
            destination = next(u for u in course['units'] if u['stage']['order'] == 1 and u['no'].endswith('1.3'))
            self.assertEqual(destination['title'], '서비스 기본·안전')
            self.assertEqual([s['id'] for s in destination['steps']][-4:], ids)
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
            self.assertIn(actor, steps[ident]['note'])
            for label in ('수행자:', '확인자:', '관리자:'):
                self.assertIn(label, steps[ident]['note'])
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
                    prior = [m[0] for m in ob._check_moves(ident) if m[0] != marker]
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
                        self.assertEqual(old[key], [empty if i is None else before[key][i] for i in order])
                    archived = old['history'][-1]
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
            self.assertEqual(record['teacher'], [False]*len(move[2]))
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


if __name__ == '__main__':
    unittest.main()
