"""Approved common hygiene split; synthetic learners only, no production storage."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import onboarding as ob
from v1_build import branch_contents, validate_shared_hygiene

ROOT = Path(__file__).parent
ARRAYS = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
          'teacherName', 'teacherWhen', 'teacherBranch')


class CommonHygieneSplitTests(unittest.TestCase):
    def fixture(self, ident, status='done', basis=None):
        marker, count, order, policy = ob._HYGIENE_SPLIT_20261211_MOVES[ident]
        room = ob.fit(ob.blank('2020-01-01'))
        added = next(iter(policy['addedSteps']))
        room['records'].pop(added)
        room['planDates'].pop(added)
        r = dict(status=status, teacher=[True] * count, self=[i % 2 == 0 for i in range(count)],
                 checkBasis=basis or ob.CHECK_BASIS, start='2020-01-01',
                 done='2020-01-14' if status == 'done' else None,
                 request='2020-01-13' if status == 'review' else None,
                 completedBy='former-trainer', completedByName='이전 확인자', completedBranch='marine',
                 trainedBy=['former-trainer'], memo='기존 메모', feedback='기존 피드백', attempt=3,
                 history=[dict(event='previous-attempt', done='2019-12-31')],
                 kpMoves=[m[0] for m in ob._check_moves(ident) if m[0] != marker])
        for key in ARRAYS[2:]:
            r[key] = [f'{key}-{i}' for i in range(count)]
        room['records'][ident] = r
        room['events'] = [dict(date='2020-01-03', id=ident, action='old-save')]
        room['planHistory'] = [dict(event='saved-schedule')]
        room['planDates'][ident] = dict(start='2020-02-02', end='2020-03-03', edited=True)
        room['tests']['espresso']['attempts'] = [dict(date='2020-06-01', result='pass')]
        return room, added

    def test_all_statuses_and_bases_archive_once_and_map_exact_evidence(self):
        for ident, (marker, count, order, policy) in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            for status in ('ready', 'practice', 'review', 'done'):
                for basis in (ob.CHECK_BASIS, 'legacy-basis'):
                    with self.subTest(id=ident, status=status, basis=basis):
                        room, added = self.fixture(ident, status, basis)
                        before = copy.deepcopy(room)
                        ob.fit(room)
                        r, old = room['records'][ident], before['records'][ident]
                        archive = r['history'][-1]
                        self.assertEqual(r['history'][:-1], old['history'])
                        for key, value in old.items():
                            if key != 'history': self.assertEqual(archive[key], value)
                        self.assertEqual(archive['checkTexts'], policy['previousChecks'])
                        self.assertEqual(archive['sourceSnapshot'], policy['previousSources'])
                        self.assertEqual(archive['splitMigration'], marker)
                        for key in ARRAYS:
                            empty = False if key in ('self', 'teacher') else None
                            self.assertEqual(r[key], [empty if i is None else old[key][i] for i in order])
                        expected_status = 'practice' if status in ('done', 'review') and not policy['preserveCompletion'] else status
                        self.assertEqual(r['status'], expected_status)
                        self.assertEqual(r['memo'], old['memo'])
                        self.assertEqual(r['feedback'], old['feedback'])
                        self.assertEqual(room['planDates'][ident], before['planDates'][ident])
                        new = room['records'][added]
                        self.assertEqual(new['status'], 'ready')
                        self.assertEqual(new['self'], [False] * policy['addedSteps'][added])
                        self.assertEqual(new['teacher'], [False] * policy['addedSteps'][added])
                        self.assertFalse(any(new['teacherAt']))
                        self.assertIsNone(new['done'])
                        self.assertEqual(new['history'], [])
                        self.assertEqual(room['planDates'][added], dict(start=None, end=None, edited=False))
                        for key in ('events', 'planHistory', 'tests', 'practiceLogs', 'exam', 'examArchive'):
                            self.assertEqual(room[key], before[key])
                        for key, record in before['records'].items():
                            if key != ident: self.assertEqual(room['records'][key], record)
                        for key, plan in before['planDates'].items():
                            self.assertEqual(room['planDates'][key], plan)
                        once = json.loads(json.dumps(room))
                        self.assertEqual(ob.fit(once), room)

    def test_partial_checks_are_not_promoted_and_missing_metadata_is_not_invented(self):
        for ident, (_, n, order, _) in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            room, _ = self.fixture(ident, 'practice')
            r = room['records'][ident]
            r['teacher'] = [i % 2 == 0 for i in range(n)]
            for key in ARRAYS[2:]: r.pop(key)
            before = copy.deepcopy(r)
            ob.fit(room)
            self.assertEqual(r['teacher'], [False if i is None else before['teacher'][i] for i in order])
            for key in ARRAYS[2:]: self.assertNotIn(key, r)

    def test_existing_new_lesson_checks_and_saved_schedule_are_not_overwritten(self):
        for ident in ob._HYGIENE_SPLIT_20261211_MOVES:
            room, added = self.fixture(ident)
            fresh = ob.blank('2026-12-11')
            room['records'][added] = fresh['records'][added]
            new = room['records'][added]
            new.update(status='done', teacher=[True] * len(new['teacher']), done='2026-12-11')
            room['planDates'][added] = dict(start='2026-12-12', end='2026-12-20', edited=True)
            before = copy.deepcopy((new, room['planDates'][added]))
            ob.fit(room)
            self.assertEqual((room['records'][added], room['planDates'][added]), before)

    @patch.object(ob, 'stamp', return_value='2026-12-11T00:00:00+00:00')
    def test_old_migration_chain_runs_before_the_split_without_losing_original_history(self, _stamp):
        prior_moves, prior_steps = copy.deepcopy(ob.KP_MOVES), copy.deepcopy(ob.STEPS)
        for ident, move in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            first = prior_moves[ident]
            if first[0] == move[0]: prior_moves.pop(ident)
            else: first[3]['next'] = [m for m in first[3].get('next', []) if m[0] != move[0]]
            prior_steps[ident]['checks'] = list(move[3]['previousChecks'])
            for added in move[3]['addedSteps']: prior_steps.pop(added)
        for ident, (_, _, order, policy) in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            n = ob.KP_MOVES[ident][1]
            original = dict(join='2020-01-01', records={ident:dict(status='done', teacher=[True]*n,
                            teacherBy=['original-trainer']*n, teacherBranch=['original-branch']*n,
                            checkBasis=ob.CHECK_BASIS, done='2020-02-01', history=[dict(event='original-history')])})
            with patch.object(ob, 'KP_MOVES', prior_moves), patch.object(ob, 'STEPS', prior_steps):
                reference = ob.fit(copy.deepcopy(original))['records'][ident]
            latest = ob.fit(original)['records'][ident]
            self.assertEqual(latest['history'][:-1], reference['history'])
            self.assertEqual(latest['history'][-1]['teacher'], reference['teacher'])
            self.assertEqual(latest['teacher'], [False if i is None else reference['teacher'][i] for i in order])
            self.assertEqual(latest['teacherBy'], [None if i is None else reference['teacherBy'][i] for i in order])
            for added in policy['addedSteps']:
                self.assertFalse(any(original['records'][added]['teacher']))

    def test_new_hires_and_post_split_completions_are_not_reset(self):
        room = ob.fit(ob.blank('2026-12-11'))
        for ident in ob._HYGIENE_SPLIT_20261211_MOVES:
            r = room['records'][ident]
            r.update(status='done', teacher=[True] * 3, done='2026-12-11')
        before = copy.deepcopy(room)
        self.assertEqual(ob.fit(room), before)
        for profile in self.data()['sharedHygiene']['branches'].values():
            new = room['records'][profile['workId']]
            self.assertFalse(any(new['teacher']))
            self.assertEqual(room['planDates'][profile['workId']]['start'], '2026-12-11')

    def test_unassigned_dates_survive_assignment_and_date_rebasing(self):
        service = ob.Service.__new__(ob.Service)
        room, added = self.fixture('welcome-hygiene')
        ob.fit(room)
        self.assertIn(added, service.assignments(room, True)['upcoming'])
        self.assertNotIn(added, service.assignments(room, True)['available'])
        service.join_change(room, '2019-01-01', {'name': 'test'})
        service.start_change(room, '2019-01-02', {'name': 'test'})
        self.assertEqual(room['planDates'][added], dict(start=None, end=None, edited=False))

    @staticmethod
    def data():
        return json.loads((ROOT / 'v1_lessons.json').read_text('utf-8'))

    def test_common_definitions_and_only_source_backed_branch_exceptions(self):
        data = self.data()
        validate_shared_hygiene(data)
        normalized = []
        for branch, p in data['sharedHygiene']['branches'].items():
            cup, work = (data['lessons'][p[k]] for k in ('cupId', 'workId'))
            self.assertEqual(len(cup['keyPoints']), 3)
            self.assertEqual(len(work['keyPoints']), 11 if branch == 'yeongdo' else 13)
            self.assertEqual(work['photos'], [])
            normalized.append(json.dumps(work['keyPoints'][:9], ensure_ascii=False).replace(p['document'], '@hygiene'))
            self.assertEqual({c[1] for point in cup['keyPoints'] for c in point['cites']},
                             {'4.3', '테이크아웃(TAKE OUT) 전용 컵 리드 장착 기준'})
            if branch == 'yeongdo':
                self.assertNotIn('앞치마', json.dumps(work['keyPoints'], ensure_ascii=False))
            else:
                self.assertIn(p['place'], work['keyPoints'][10]['text'])
        self.assertEqual(len(set(normalized)), 1)
        bad = copy.deepcopy(data)
        bad['lessons']['marine-work-hygiene']['keyPoints'][0]['text'] += ' 임의 차이'
        with self.assertRaisesRegex(ValueError, '공통 위생 정의'): validate_shared_hygiene(bad)

    def test_built_numbering_photos_and_complete_original_conditions(self):
        content = json.loads((ROOT / 'v1_content.json').read_text('utf-8'))
        expected = dict(oncheon=106, marine=103, yeongdo=105, domoheon=95)
        for branch, local in branch_contents(content):
            steps = [s for u in local['units'] for s in u['steps']]
            p = self.data()['sharedHygiene']['branches'][branch]
            self.assertEqual(len(steps), expected[branch])
            self.assertEqual([s['id'] for s in steps[6:8]], [p['cupId'], p['workId']])
            self.assertEqual(len(steps[6]['photos']), 3)
            self.assertTrue(all(local['photos'][pid]['cite'].split('|')[1] in
                                ('4.3', '테이크아웃(TAKE OUT) 전용 컵 리드 장착 기준') for pid in steps[6]['photos']))
            work = steps[7]
            hair = local['sections'][work['keyPoints'][0]['cites'][0]]
            self.assertEqual(len(hair['tables'][0]['rows']), 6)
            self.assertIn('타투 노출은 제한하지 않습니다.', str(hair))
            jewelry = local['sections'][work['keyPoints'][7]['cites'][0]]
            self.assertIn('스마트워치', str(jewelry))
            for point in work['keyPoints']:
                self.assertTrue(all(c in local['sections'] for c in point['cites']))


if __name__ == '__main__': unittest.main()
