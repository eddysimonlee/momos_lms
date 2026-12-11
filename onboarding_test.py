"""Independent employee fixtures only; no production accounts, polls or network."""
import time
import os
import copy
import http.client
import json
from urllib.parse import quote
import tempfile
import threading
import unittest
import uuid
from collections import OrderedDict, Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import onboarding as ob
import functools
from unittest import mock


def historical_before_december4(test):
    """과거 이관 자체의 단위 검증. 최신 이관은 별도의 전체 체인 회귀 테스트에서 검증한다."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        names = [name for name in vars(ob) if name == 'KP_MOVES' or name == '_DEDUP_CHECK_REMOVALS'
                 or name.startswith('_') and name.endswith('_MOVES') and name != '_DRIVE_SOURCE_20261204_MOVES']
        state = copy.deepcopy({name: getattr(ob, name) for name in [*names, 'STEPS']})
        for name in names:
            for move in state[name].values():
                if len(move) > 3 and move[3].get('next'):
                    move[3]['next'] = [m for m in move[3]['next'] if not m[0].startswith(
                        ('kp-2026-12-04-drive-', 'kp-2026-12-08-common-machine-qr-', 'kp-2026-12-08-firstday-prep-', 'kp-2026-12-08-open-121-123-', 'kp-2026-12-11-common-hygiene-'))]
        for ident, move in ob._HYGIENE_SPLIT_20261211_MOVES.items():
            state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
        for ident, move in ob._OPEN_SYNC_20261208_MOVES.items():
            state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
        for ident, move in ob._FIRSTDAY_PREP_20261208_MOVES.items():
            state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
        for ident, move in ob._DRIVE_SOURCE_20261204_MOVES.items():
            state['STEPS'][ident]['checks'] = list(move[3]['previousChecks'])
        with mock.patch.multiple(ob, **state):
            return test(*args, **kwargs)
    return run
import server
import access
import lms_store as projects


class EducationTests(unittest.TestCase):
    @historical_before_december4
    def test_duplicate_check_removal_preserves_completion_and_every_checkers_evidence_once(self):
        entry = next(e for e in json.loads(Path(__file__).with_name('source_log.json').read_text(encoding='utf-8'))['entries']
                     if e['id']=='2026-12-01-alpha-deduplicate-checks')
        keeps = {l['id']: {c['kept']['id'] for c in l['changes']} for l in entry['lessons']}
        arrays = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
                  'teacherName', 'teacherWhen', 'teacherBranch')
        self.assertEqual(len(ob._DEDUP_CHECK_REMOVALS), 33)
        self.assertEqual(sum(move[1]-len(move[2]) for move in ob._DEDUP_CHECK_REMOVALS.values()), 39)
        for ident, (marker, n, order, policy) in ob._DEDUP_CHECK_REMOVALS.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    learner = ob.fit(ob.blank('2026-11-01'))
                    representatives = {k: copy.deepcopy(learner['records'][k]) for k in keeps[ident]}
                    old = dict(status=status, checkBasis=ob.CHECK_BASIS, self=[i%2==0 for i in range(n)],
                               teacher=[status in ('done','review') or status=='practice' and i%2==0 for i in range(n)],
                               start='2026-11-01', done='2026-11-30' if status=='done' else None,
                               request='2026-11-30' if status=='review' else None, attempt=2,
                               memo='보존할 메모', feedback='보존할 의견', history=[dict(event='previous')])
                    for key in arrays[2:]: old[key] = [f'{key}-{i}' for i in range(n)]
                    if status=='done':
                        old.update(completedBy='retired-checker', completedByName='퇴사한 확인자',
                                   completedBranch='oncheon', trainedBy={'id':'retired-checker'})
                    before = copy.deepcopy(old)
                    learner['records'][ident] = old
                    ob.fit(learner)
                    final_order = list(order)
                    for later in ob._check_moves(ident)[1:]:
                        final_order = [None if i is None else final_order[i] for i in later[2]]
                    for key in arrays: self.assertEqual(old[key], [before[key][i] for i in final_order])
                    for key in ('status','start','done','request','attempt','memo','feedback','completedBy',
                                'completedByName','completedBranch','trainedBy'):
                        self.assertEqual(old.get(key), before.get(key))
                    archived = next(x for x in old['history'] if x.get('splitMigration') == marker)
                    for key, value in before.items():
                        if key!='history': self.assertEqual(archived[key], value)
                    self.assertEqual(archived['checkTexts'], policy['previousChecks'])
                    self.assertEqual(archived['splitMigration'], marker)
                    self.assertEqual(old['history'][:len(before['history'])], before['history'])
                    for k, record in representatives.items(): self.assertEqual(learner['records'][k], record)
                    saved = copy.deepcopy(learner)
                    self.assertEqual(ob.fit(json.loads(json.dumps(learner))), saved)

    @historical_before_december4
    def test_duplicate_removal_never_completes_practice_and_does_not_reset_new_completions(self):
        learner = ob.fit(ob.blank('2026-12-01'))
        for ident, (marker, n, order, policy) in ob._DEDUP_CHECK_REMOVALS.items():
            # 삭제 문항만 미체크여도 남은 체크가 모두 참이라는 이유로 완료를 추정하지 않는다.
            old = dict(status='practice', teacher=[i in order for i in range(n)],
                       checkBasis=ob.CHECK_BASIS, done=None, history=[])
            learner['records'][ident] = old
        ob.fit(learner)
        for ident, move in ob._DEDUP_CHECK_REMOVALS.items():
            r = learner['records'][ident]
            self.assertEqual(r['teacher'], [True]*len(ob.STEPS[ident]['checks']))
            self.assertEqual(r['status'], 'practice')
            self.assertIsNone(r['done'])
            r.update(status='done', done='2026-12-01', completedBy='new-checker', completedBranch='marine')
        saved = copy.deepcopy(learner)
        self.assertEqual(ob.fit(learner), saved)
        fresh = ob.fit(ob.blank('2026-12-01'))
        for ident, move in ob._DEDUP_CHECK_REMOVALS.items():
            r = fresh['records'][ident]
            self.assertEqual(r['teacher'], [False]*len(ob.STEPS[ident]['checks']))
            self.assertEqual(r['history'], [])
            self.assertIn(move[0], r['kpMoves'])

    @historical_before_december4
    def test_common_hygiene_and_order_revision_preserves_evidence_without_completing_new_tasks(self):
        orders = {'welcome-hygiene': [0, 1, 2, 3, None],
                  'marine-welcome-hygiene': [0, 1, 2, None],
                  'yeongdo-welcome-hygiene': [0, 1, 2, None, None],
                  'domoheon-welcome-hygiene': [0, 1, None, 3, None],
                  'marine-ordering': [0, None, 2]}
        arrays = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
                  'teacherName', 'teacherWhen', 'teacherBranch')
        for ident, order in orders.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    n = ob.KP_MOVES[ident][1]
                    old = dict(status=status, self=[True]*n, teacher=[True]*n,
                               checkBasis=ob.CHECK_BASIS, done='2026-11-30', request='2026-11-30',
                               completedBy='retired-checker', completedByName='퇴사한 확인자',
                               completedBranch='yeongdo', history=[{'event': 'preserve'}])
                    for key in arrays[2:]: old[key] = [f'{key}-{i}' for i in range(n)]
                    before = copy.deepcopy(old)
                    learner = dict(join='2026-11-30', records={ident: old}, planDates={})
                    ob.fit(learner)
                    for key in arrays:
                        empty = False if key in ('self', 'teacher') else None
                        self.assertEqual(old[key], [empty if i is None else before[key][i] for i in order])
                    archived = old['history'][-1]
                    for key, value in before.items():
                        if key != 'history': self.assertEqual(archived[key], value)
                    self.assertEqual(old['history'][:-1], before['history'])
                    self.assertEqual(old['status'], 'practice' if status in ('done', 'review') else status)
                    for added, count in [('autocomb-clean', 5), ('yeongdo-cl1-close', 8),
                                         ('yeongdo-cl2-close', 2), ('yeongdo-cl34-close', 7)]:
                        self.assertEqual(learner['records'][added]['teacher'], [False]*count)
                    # 재확인 후 완료 기록은 fit 재실행으로 되돌리지 않는다.
                    old.update(status='done', teacher=[True]*len(order), done='2026-12-01', completedBy='new-checker')
                    saved = copy.deepcopy(learner)
                    self.assertEqual(ob.fit(learner), saved)

    def test_branch_transfer_preserves_common_credit_and_local_history(self):
        common='welcome-culture'
        local='welcome-prep'
        marine='marine-fixture-local'
        new_step=copy.deepcopy(ob.STEPS[local])
        new_step.update(id=marine,title='마린 전용 검증 교육')
        scopes={'oncheon':tuple(ob.STEPS),'marine':(common,marine)}
        with patch.dict(ob.STEPS,{marine:new_step}), patch.dict(ob.BRANCHES,{'marine':'마린시티점'}), patch.object(ob,'_branch_step_ids',scopes):
            for ident in (common,local):
                for i in range(len(ob.STEPS[ident]['checks'])):
                    self.act(self.trainer,'step.mark',dict(step=ident,index=i,on=True),self.learner['id'])
                self.act(self.trainer,'step.close',dict(step=ident),self.learner['id'])
            before=copy.deepcopy(self.service.get(self.learner)['learner']['records'])
            c=self.act(self.learner,'profile.set',dict(branch='marine',role='learner'))
            self.assertEqual(c['targetBranch'],'marine')
            for ident in (common,local):
                self.assertEqual(c['learner']['records'][ident],before[ident])
            self.assertEqual(c['learner']['records'][marine]['status'],'ready')
            self.assertFalse(any(c['learner']['records'][marine]['teacher']))
            summary=next(r for r in c['educationSummary'] if r['id']==self.learner['id'])
            self.assertEqual((summary['total'],summary['done']),(2,1))
            with self.assertRaises(PermissionError):
                self.act(self.learner,'step.mark',dict(step=marine,index=0,on=True))
            self.act(self.trainer,'step.mark',dict(step=marine,index=0,on=True),self.learner['id'])
            c=ob.Service(self.store).get(self.learner)
            self.assertTrue(c['learner']['records'][marine]['teacher'][0])
            self.assertEqual(c['learner']['records'][common],before[common])
            c=self.act(self.learner,'profile.set',dict(branch='oncheon',role='learner'))
            self.assertEqual(c['targetBranch'],'oncheon')
            self.assertEqual(c['learner']['records'][local],before[local])
            self.assertTrue(c['learner']['records'][marine]['teacher'][0])
            # 11/26 교육생이 본점을 골라도 마린 LMS 의 담당자가 마린 교육을 이어서 체크할 수 있다(지점 이동·겸직)
            # 나의 교육생(지점별) = 어느 지점 LMS 에서 체크했는지. 다른 직원이 마린 화면에서 체크하면 그 사람의 마린 교육생이 된다
            self.act(self.other,'step.mark',dict(step=marine,index=0,on=False,branch='marine'),self.learner['id'])
            self.act(self.other,'step.mark',dict(step=marine,index=0,on=True,branch='marine'),self.learner['id'])
            mine=lambda u:next(r for r in self.service.get(u)['educationSummary'] if r['id']==self.learner['id'])
            self.assertEqual(mine(self.other)['trainedIn'],['marine'])
            self.assertEqual(mine(self.trainer)['trainedIn'],['oncheon'])  # 트레이너의 마린 체크는 다른 직원이 다시 체크해 넘어갔다
            self.assertIn(marine,mine(self.trainer)['states'])
            with self.assertRaises(PermissionError):
                self.act(self.trainer,'step.mark',dict(step='nowhere-step',index=0,on=True),self.learner['id'])

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.store=server.Store(self.root/'data',self.root)
        self.auth=access.Access(self.store);self.service=ob.Service(self.store)
        self.admin=self.auth.create(dict(name='고성운',email='admin@example.test',password='TestOnlyPassword1!'),setup=True)
        self.learner=self.add('교육생');self.other=self.add('다른 직원');self.trainer=self.add('교육자');self.tech=self.add('기술 담당','viewcs');self.content=self.add('내용 담당')
        with self.store.connect() as db:
            projects.Rooms.write(db,1,{'format':'preserved-manifest'});projects.Rooms.write(db,2,{'format':'preserved-directory','rooms':[]})
        self.erp_before=self.erp_snapshot()
        self.enrol(self.learner)

    def tearDown(self):self.tmp.cleanup()

    def test_scoped_home_defers_admin_payload_and_keeps_original_records_read_only(self):
        with self.store.connect() as db:
            root = self.service.root(db)
            root['lmsAdmins'] = [dict(email=self.admin['email'], level='admin')]
            root['contentRequests'] = [dict(id='pending', no='REQ-TEST', status='진행중', target=dict(kind='item', id='safety'),
                                            edit=dict(part='kp', index=0, checks=['private detail']), asis='private source', history=[dict(status='진행중', note='private history')])]
            root['contentRequests'].append(dict(id='drive', no='REQ-DRIVE', status='진행중', target=dict(kind='doc', id='source'),
                                                drive=dict(cited=[dict(asis='private source', lessons=[dict(id='safety'), dict(id='safety')])]), history=[]))
            projects.Rooms.write(db, ob.ROOT, root)
            before = list(db.execute('SELECT id,body FROM metadata ORDER BY id'))
        moves = copy.deepcopy(ob.KP_MOVES)
        full = self.service.get(self.admin)
        with mock.patch.object(self.service, 'lms_admin_view', side_effect=AssertionError('관리 자료 지연 조회')):
            home = self.service.get(self.admin, screen='home')
        self.assertEqual(home['learner'], full['learner'])
        self.assertEqual(home['educationSummary'], full['educationSummary'])
        for field in ('sourceLog', 'feedback', 'contentRequests', 'configuration', 'myFeedback'):
            self.assertNotIn(field, home)
        self.assertEqual(home['pendingRequests'], [dict(id='pending', no='REQ-TEST', status='진행중', target=dict(kind='item', id='safety'), edit=dict(part='kp', index=0)),
                                                   dict(id='drive', no='REQ-DRIVE', status='진행중', target=dict(kind='doc', id='source'), relatedSteps=['safety'])])
        with self.store.connect() as db:
            self.assertEqual([tuple(r) for r in before], [tuple(r) for r in db.execute('SELECT id,body FROM metadata ORDER BY id')])
        self.assertEqual(moves, ob.KP_MOVES)

    def test_new_work_hygiene_is_unchecked_and_unscheduled_in_home_and_detail_reads(self):
        with self.store.connect() as db:
            key = self.service.root(db)['learners'][self.learner['id']]['key']
            room = projects.Rooms.read(db, key)
            for move in ob._HYGIENE_SPLIT_20261211_MOVES.values():
                for added in move[3]['addedSteps']:
                    room['records'].pop(added, None)
                    room['planDates'].pop(added, None)
            projects.Rooms.write(db, key, room)
            stored = copy.deepcopy(room)
        for screen in ('full', 'home', 'learner'):
            context = self.service.get(self.trainer, self.learner['id'], screen=screen)
            fitted = context['learner']
            for move in ob._HYGIENE_SPLIT_20261211_MOVES.values():
                for added in move[3]['addedSteps']:
                    self.assertFalse(any(fitted['records'][added]['teacher']))
                    self.assertEqual(fitted['planDates'][added], dict(start=None, end=None, edited=False))
            for ident, plan in stored['planDates'].items():
                self.assertEqual(fitted['planDates'][ident], plan)
        with self.store.connect() as db:
            self.assertEqual(projects.Rooms.read(db, key), stored)

    def test_scoped_learner_reads_only_selected_record_and_preserves_every_record_field(self):
        full = self.service.get(self.trainer, self.learner['id'])
        with self.store.connect() as db:
            key = self.service.root(db)['learners'][self.learner['id']]['key']
        with mock.patch.object(ob, 'fitted_many', wraps=ob.fitted_many) as batches, \
             mock.patch.object(self.service, 'notices', side_effect=AssertionError('전체 알림 재계산 금지')), \
             mock.patch.object(self.service, 'lms_admin_view', side_effect=AssertionError('관리 자료 재계산 금지')):
            detail = self.service.get(self.trainer, self.learner['id'], screen='learner')
        self.assertEqual(batches.call_count, 1)
        self.assertEqual(batches.call_args.args[1], [key])
        for field in ('learner', 'permissions', 'assignments', 'myDates', 'targetBranch'):
            self.assertEqual(detail[field], full[field])
        for field in ('educationSummary', 'roster', 'sourceLog', 'feedback', 'orgChart', 'notifications'):
            self.assertNotIn(field, detail)

    def test_deferred_admin_reuses_records_and_preserves_retired_checkers_history(self):
        ident = next(iter(ob.STEPS))
        with self.store.connect() as db:
            root = self.service.root(db); root['lmsAdmins'] = [dict(email=self.admin['email'], level='admin')]
            root['feedback'] = [dict(id='f1', user=self.learner['id'], mentee=self.learner['id'], name='작성자', step=ident, text='질문', at='2026-12-01', comments=[])]
            key = root['learners'][self.learner['id']]['key']
            learner = projects.Rooms.read(db, key)
            learner['records'][ident]['history'] = [dict(teacherBy=['retired-checker'], teacherName=['퇴사한 확인자'])]
            projects.Rooms.write(db, key, learner); projects.Rooms.write(db, ob.ROOT, root)
        with mock.patch.object(projects.Rooms, 'read', wraps=projects.Rooms.read) as reads:
            admin = self.service.get(self.admin, screen='admin')
        self.assertEqual(admin['feedback'][0]['mentors'], ['퇴사한 확인자'])
        self.assertNotIn(key, [call.args[1] for call in reads.call_args_list])
        self.assertIn('sourceLog', admin)
        self.assertNotIn('educationSummary', admin)
        opinions = self.service.get(self.admin, screen='opinions')
        self.assertNotIn('sourceLog', opinions)
        self.assertEqual(opinions['feedback'], admin['feedback'])

    def test_scoped_reads_recheck_identity_and_admin_access_even_with_warm_cache(self):
        self.service.get(self.trainer, self.learner['id'], screen='learner')
        with self.assertRaises(PermissionError):
            self.service.get(self.tech, self.learner['id'], screen='learner')
        with self.assertRaises(PermissionError):
            self.service.get(self.trainer, screen='admin')
        with self.store.connect() as db:
            db.execute("UPDATE access_users SET status='revoked' WHERE id=?", (self.trainer['id'],))
        for screen in ('home', 'learner', 'opinions'):
            with self.subTest(screen=screen), self.assertRaises(PermissionError):
                self.service.get(self.trainer, self.learner['id'], screen=screen)

    def test_scoped_reads_show_another_checkers_latest_save_without_touching_schedule_or_evaluation(self):
        ident = next(iter(ob.STEPS))
        before = self.service.get(self.trainer, self.learner['id'], screen='learner')
        value = dict(action='step.mark', target=self.learner['id'], revision=before['learner']['revision'], rootRevision=before['rootRevision'],
                     requestId=str(uuid.uuid4()), data=dict(step=ident, index=0, on=True), reply='learner')
        saved = self.service.update(self.other, value)
        latest = self.service.get(self.trainer, self.learner['id'], screen='learner')
        record = latest['learner']['records'][ident]
        self.assertTrue(record['teacher'][0]); self.assertEqual(record['teacherBy'][0], self.other['id'])
        self.assertEqual(saved['learner'], latest['learner'])
        self.assertEqual(self.service.update(self.other, value)['learner'], latest['learner'])
        for field in ('planDates', 'tests', 'exam', 'examArchive'):
            self.assertEqual(before['learner'][field], latest['learner'][field])
        self.assertNotEqual(before['stamps']['learner'], latest['stamps']['learner'])
        home = self.service.get(self.trainer, screen='home')
        summary = next(r for r in home['educationSummary'] if r['id'] == self.learner['id'])
        self.assertEqual(summary['states'][ident], 'practice')

    def test_first_directory_refresh_can_run_after_the_home_response_without_changing_records(self):
        import works_auth
        jobs = []
        snap = dict(kind='works-org', at=1, units=[], members=[], positions=[])
        def background_thread(*, target, daemon):
            return mock.Mock(start=lambda: jobs.append(target))
        with self.store.connect() as db:
            before = copy.deepcopy(self.service.root(db))
        with mock.patch.object(works_auth, 'enabled', return_value=True), \
             mock.patch.dict(works_auth._TOKENS, {self.admin['id']: {}}), \
             mock.patch.object(works_auth, '_token_for', return_value='fixture'), \
             mock.patch.object(works_auth, 'config', return_value=dict(allowed=['example.test'])), \
             mock.patch.object(works_auth, 'fetch_org', return_value=snap) as fetch, \
             mock.patch('threading.Thread', side_effect=background_thread):
            works_auth.refresh_org(self.store, self.admin['id'], background=True)
            fetch.assert_not_called(); self.assertEqual(len(jobs), 1)
            jobs[0](); fetch.assert_called_once()
        with self.store.connect() as db:
            self.assertEqual(projects.Rooms.read(db, works_auth.ORG_KEY), snap)
            self.assertEqual(self.service.root(db), before)

    def add(self,name,company='momos'):
        u=self.auth.create(dict(name=name,email=uuid.uuid4().hex+'@example.test',password='TestOnlyPassword1!',company=company))
        with self.store.connect() as db:db.execute("UPDATE access_users SET status='active' WHERE id=?",(u['id'],))
        import works_auth;works_auth.save_hired(self.store,u['id'],'2026-03-02','사원','온천 본점')
        return dict(u,status='active')

    def erp_snapshot(self):
        with self.store.connect() as db:
            return {t:[tuple(r) for r in db.execute('SELECT * FROM '+t).fetchall()] for t in ('files','access_users','access_sessions','access_audit')}|{'metadata':[(i,projects.Rooms.read(db,i)) for i in (1,2)]}

    def payload(self,user,action,data=None,target=None):
        c=self.service.get(user,target)
        return dict(action=action,data=data or {},target=c['target'],revision=c['learner']['revision'],rootRevision=c['rootRevision'],requestId=str(uuid.uuid4()))

    def act(self,user,action,data=None,target=None):return self.service.update(user,self.payload(user,action,data,target))

    def enrol(self,u):self.act(self.admin,'config.enrol',dict(learner=u['id'],trainer=self.trainer['id'],assessor=self.trainer['id'],join=ob.plus(ob.today(),-4)))

    def ready_review(self):
        ident=next(iter(ob.STEPS))
        for i in range(len(ob.STEPS[ident]['checks'])):self.act(self.learner,'step.self',dict(step=ident,index=i,on=True))
        self.act(self.learner,'step.request',dict(step=ident));return ident

    def test_assignment_is_not_actual_practice_and_unset_date_gates_start(self):
        ident=next(iter(ob.STEPS))
        data=dict(learner=self.learner['id'],trainer=self.trainer['id'],assessor=self.trainer['id'],join=ob.plus(ob.today(),-4),startDate=None)
        self.act(self.admin,'config.enrol',data)
        for start_date in (None,):
            data['startDate']=start_date
            self.act(self.admin,'config.enrol',data)
            c=self.service.get(self.learner)
            self.assertEqual(c['learner']['startDate'],start_date)
            self.assertTrue(all(r['status']=='ready' and not r['start'] and not r['done'] for r in c['learner']['records'].values()))
            with self.assertRaises(ValueError):self.act(self.learner,'step.start',dict(step=ident))
        data['startDate']=ob.today()
        self.act(self.admin,'config.enrol',data)
        with self.assertRaises(PermissionError):self.act(self.admin,'step.start',dict(step=ident),self.learner['id'])
        c=self.act(self.learner,'step.start',dict(step=ident))
        self.assertEqual(c['learner']['records'][ident]['status'],'practice')
        self.assertEqual(c['learner']['records'][ident]['start'],ob.today())
        self.assertFalse(c['learner']['records'][ident]['done'])
        data['assessor']=self.content['id']
        self.act(self.admin,'config.enrol',data)
        self.assertEqual(self.service.get(self.learner)['learner']['records'][ident]['start'],ob.today())
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_early_start_keeps_plan_and_allows_actual_checks_confirmation_and_position_logs(self):
        scheduled=ob.plus(ob.today(),3)
        self.act(self.admin,'config.enrol',dict(learner=self.learner['id'],trainer=self.trainer['id'],assessor=self.trainer['id'],join=ob.plus(ob.today(),-4),startDate=scheduled))
        before=self.service.get(self.learner)['learner']
        ident='position-making'
        with self.assertRaises(PermissionError):self.act(self.admin,'step.start',dict(step=ident),self.learner['id'])
        c=self.act(self.learner,'step.start',dict(step=ident))
        self.assertEqual(c['learner']['records'][ident]['start'],ob.today())
        self.assertEqual(c['learner']['startDate'],scheduled)
        self.assertEqual(c['learner']['planDates'],before['planDates'])
        self.assertEqual(c['assignments']['status'],'active')
        self.assertEqual(c['assignments']['next'],ident)
        self.assertTrue(c['assignments']['nextAvailable'])
        for i in range(len(ob.STEPS[ident]['checks'])):self.act(self.learner,'step.self',dict(step=ident,index=i,on=True))
        self.act(self.learner,'step.memo',dict(step=ident,memo='조기 교육 검증'))
        self.act(self.learner,'step.request',dict(step=ident))
        for i in range(len(ob.STEPS[ident]['checks'])):self.act(self.trainer,'step.teacher',dict(step=ident,index=i,on=True),self.learner['id'])
        c=self.act(self.trainer,'step.complete',dict(step=ident),self.learner['id'])
        self.assertEqual(c['learner']['records'][ident]['done'],ob.today())
        self.assertEqual(c['learner']['records'][ident]['status'],'done')
        self.assertEqual(c['learner']['startDate'],scheduled)
        self.assertEqual(c['learner']['planDates'],before['planDates'])
        self.act(self.learner,'practice.add',dict(step=ident,date=ob.today(),condition='격리 조건',observation='격리 관찰'))
        self.act(self.trainer,'test.record',dict(test='making',date=ob.today(),result='deferred',criteria='격리 기준',feedback='격리 피드백',confirmed=True),self.learner['id'])
        for bad_date in (ob.plus(ob.today(),-5),ob.plus(ob.today(),1)):
            with self.assertRaises(ValueError):self.act(self.learner,'practice.add',dict(step=ident,date=bad_date,condition='격리',observation='거절 확인'))
            with self.assertRaises(ValueError):self.act(self.trainer,'test.record',dict(test='making',date=bad_date,result='deferred',criteria='격리 기준',feedback='거절 확인',confirmed=True),self.learner['id'])
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_own_checks_teacher_confirmation_and_retries_are_separate(self):
        ident=self.ready_review()
        with self.assertRaises(PermissionError):self.act(self.learner,'step.teacher',dict(step=ident,index=0,on=True))
        with self.assertRaises(PermissionError):self.act(self.learner,'step.complete',dict(step=ident))  # 자기 승인 불가
        c=self.act(self.trainer,'step.complete',dict(step=ident),self.learner['id'])  # v1: 항목별 체크 없이 확인 요청을 한 번에 승인
        r=c['learner']['records'][ident]
        self.assertEqual(r['status'],'done');self.assertEqual(r['completedBy'],self.trainer['id']);self.assertTrue(all(r['teacher']));self.assertEqual(set(r['teacherBy']),{self.trainer['id']})
        with self.assertRaises(ValueError):self.act(self.trainer,'step.complete',dict(step=ident),self.learner['id'])  # 이미 완료
        c=self.act(self.learner,'step.retry',dict(step=ident,reason='다시 연습'))
        r=c['learner']['records'][ident];self.assertEqual(r['attempt'],2);self.assertEqual(r['history'][0]['status'],'done');self.assertFalse(any(r['self']))
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_cross_employee_admin_self_and_revoked_educator_are_blocked(self):
        self.service.get(self.other,self.learner['id'])  # 11/02: 모모스 직원은 다른 사람의 교육을 본다
        with self.assertRaises(PermissionError):self.service.get(self.tech,self.learner['id'])  # 모모스 계정이 아니면 못 본다
        # 1차: 관리자는 배정 없이도 확인 담당이다. 권한은 통과하고 단계 상태 검사(ValueError)만 남는다. 자기 기록은 확인 못 한다.
        with self.assertRaises(ValueError):self.act(self.admin,'step.teacher',dict(step=next(iter(ob.STEPS)),index=0,on=True),self.learner['id'])
        self.act(self.admin,'config.selfEnrol',{})
        with self.assertRaises(PermissionError):self.act(self.admin,'step.teacher',dict(step=next(iter(ob.STEPS)),index=0,on=True))
        d=dict(learner=self.learner['id'],trainer=self.learner['id'],assessor=self.trainer['id'],join=ob.today())
        with self.assertRaises(ValueError):self.act(self.admin,'config.enrol',d)
        with self.store.connect() as db:db.execute("UPDATE access_users SET status='revoked' WHERE id=?",(self.trainer['id'],))
        with self.assertRaises(PermissionError):self.service.get(self.trainer,self.learner['id'])
        with self.assertRaises(PermissionError):self.service.get(self.tech)

    def test_revision_conflicts_duplicate_retry_and_invalid_payload_rollback(self):
        ident=next(iter(ob.STEPS));v=self.payload(self.learner,'step.self',dict(step=ident,index=0,on=True));stale=copy.deepcopy(v);stale['requestId']=str(uuid.uuid4())
        c=self.service.update(self.learner,v);rev=c['learner']['revision']
        self.assertEqual(self.service.update(self.learner,v)['learner']['revision'],rev)
        # 체크는 예전 판본으로 보내도 최신 기록에 얹는다(같은 자리에서 교육생·관리자가 함께 쓰는 현장)
        stale['data']['index']=1;c=self.service.update(self.learner,stale);rev+=1;self.assertEqual(c['learner']['revision'],rev)
        self.assertTrue(c['learner']['records'][ident]['self'][0] and c['learner']['records'][ident]['self'][1])
        v['data']['on']=False
        with self.assertRaises(ValueError):self.service.update(self.learner,v)
        for i in (-1,999,True):
            with self.assertRaises(ValueError):self.act(self.learner,'step.self',dict(step=ident,index=i,on=True))
        self.assertEqual(self.service.get(self.learner)['learner']['revision'],rev)

    def test_quiz_assignment_answers_hidden_randomized_saved_and_not_certification(self):
        self.enrol(self.other)
        c=self.act(self.learner,'quiz.assign');t=c['learner']['exam'];ids=[q['id'] for q in t['questions']]
        self.assertEqual([q['type'] for q in t['questions']],['choice','photo','match','order'])
        for q in t['questions']:
            self.assertNotIn('answer',q);self.assertNotIn('explain',q)
            for p in q.get('pairs',[]):self.assertNotIn('right',p)
        other=self.act(self.other,'quiz.assign')['learner']['exam']
        self.assertTrue(all(q['id']!=ids[i] for i,q in enumerate(other['questions'])))
        answers={}
        for q in t['questions']:
            canonical=ob.QUESTIONS[q['id']]
            answers[q['id']]=dict(order=q['display'][:],reason='품질 변화·동시 진행을 설명') if q['type']=='order' else [p['right'] for p in canonical['pairs']] if q['type']=='match' else canonical['answer']
        self.act(self.learner,'quiz.answers',dict(answers=answers))
        self.assertEqual(ob.Service(self.store).get(self.learner)['learner']['exam']['answers'],answers)
        c=self.act(self.learner,'quiz.submit',dict(answers=answers));t=c['learner']['exam']
        self.assertEqual(sum(x['status']=='correct' for x in t['results'].values()),3)
        q=next(q for q in t['questions'] if q['type']=='order')
        self.act(self.trainer,'quiz.grade',dict(question=q['id'],result='adequate',feedback='순서 근거 확인'),self.learner['id'])
        c=self.act(self.learner,'quiz.retry');self.assertEqual(len(c['learner']['examArchive']),1)
        self.assertTrue(all(not t['attempts'] for t in c['learner']['tests'].values()))
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_position_tests_and_plans_have_real_actor_and_daily_history(self):
        data=dict(test='espresso',date=ob.today(),result='pass',criteria='현장 평가 근거 문서',feedback='현장 확인',confirmed=True)
        with self.assertRaises(PermissionError):self.act(self.learner,'test.record',data)
        with self.assertRaises(ValueError):self.act(self.trainer,'test.record',dict(data,date=ob.plus(ob.today(),1)),self.learner['id'])
        with self.assertRaises(ValueError):self.act(self.trainer,'test.record',dict(data,confirmed=False),self.learner['id'])
        c=self.act(self.trainer,'test.record',data,self.learner['id']);a=c['learner']['tests']['espresso']['attempts'][0]
        self.assertEqual(a['assessorId'],self.trainer['id']);self.assertNotIn('demo',a)
        date=ob.plus(ob.today(),10);c=self.act(self.trainer,'plan.test',dict(test='espresso',date=date),self.learner['id'])
        self.assertEqual(c['learner']['planDates']['test-espresso']['start'],date)
        self.assertEqual(len(c['learner']['tests']['espresso']['planHistory']),1)
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_private_inquiries_are_visible_only_to_author_and_type_assignee(self):
        self.act(self.admin,'config.support',dict(technical=[self.tech['id']],content=[self.content['id']]))
        data=dict(type='technical',category=ob.CATEGORIES['technical'][0],title='저장 문제',body='체크할 때 오류',expected='저장',proposal='',step='',ref='')
        c=self.act(self.learner,'ticket.create',data);t=c['tickets'][0]
        for u in (self.other,self.trainer,self.content,self.admin):self.assertEqual(self.service.get(u)['tickets'],[])
        self.assertEqual(len(self.service.get(self.tech)['tickets']),1)
        with self.assertRaises(PermissionError):self.act(self.trainer,'ticket.reply',dict(ticket=t['id'],text='다른 직원 문의'))
        self.act(self.tech,'ticket.reply',dict(ticket=t['id'],text='기술 확인 답변'))
        c=self.act(self.tech,'ticket.status',dict(ticket=t['id'],operation='answer',reason='답변 기록'))
        self.assertEqual(c['tickets'][0]['status'],'answered')
        c=self.act(self.learner,'ticket.create',dict(data,type='content',category=ob.CATEGORIES['content'][0],title='내용 충돌',proposal='수정 제안'))
        t=c['tickets'][-1]
        self.act(self.content,'ticket.status',dict(ticket=t['id'],operation='work',reason='정본 대조'))
        self.act(self.content,'ticket.status',dict(ticket=t['id'],operation='approve',reason='매장 검토'))
        self.assertEqual(self.service.get(self.learner)['tickets'][-1]['decision']['status'],'정본 반영 미실행')
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_http_page_api_csrf_and_private_files(self):
        httpd=server.make_server(self.store,0);thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
        session,token=self.auth.new_session(self.learner)
        def req(method,path,value=None,cookie=True,csrf=True,extra=None):
            headers={'Origin':f'http://127.0.0.1:{httpd.server_port}',**(extra or {})}
            if cookie:headers['Cookie']='erp_session='+token
            if csrf:headers['X-CSRF-Token']=session['csrfToken']
            if value is not None:headers['Content-Type']='application/json'
            conn=http.client.HTTPConnection('127.0.0.1',httpd.server_port,timeout=10)
            try:
                conn.request(method,path,json.dumps(value).encode() if value is not None else None,headers)
                r=conn.getresponse();return r.status,dict(r.getheaders()),r.read()
            finally:conn.close()
        try:
            code,headers,body=req('GET','/onboarding',cookie=False)
            self.assertEqual(code,200);self.assertIn(b'authGate',body);self.assertNotIn(b'source-data',body)
            for cookie in (False,True):
                for suffix in ('','?view=timeline&target=test'):
                    code,h,b=req('GET','/onboarding/'+suffix,cookie=cookie)
                    self.assertEqual(code,302)
                    self.assertEqual(h['Location'],'/v1'+suffix)
                    self.assertEqual(h['Cache-Control'],'no-store')
                    self.assertEqual(b,b'');self.assertNotIn('Set-Cookie',h)
            self.assertEqual(req('POST','/onboarding/',{})[0],404)
            self.assertEqual(req('GET','/api/onboarding',cookie=False)[0],401)
            self.assertEqual(req('GET','/onboarding.js',cookie=False)[0],401)
            for path in ('/onboarding.py','/onboarding_course.json','/onboarding.html','/onboarding_login.html'):
                self.assertEqual(req('GET',path)[0],404,path)
            code,headers,body=req('GET','/onboarding');self.assertEqual(code,200);self.assertEqual(headers['Cache-Control'],'no-store');self.assertIn(b'source-data',body)
            data=self.payload(self.learner,'step.self',dict(step=next(iter(ob.STEPS)),index=0,on=True))
            self.assertEqual(req('POST','/api/onboarding',data,csrf=False)[0],403)
            self.assertEqual(req('POST','/api/onboarding',data)[0],200)
            self.assertEqual(req('GET','/api/onboarding')[0],200)
            code,h,b=req('GET','/',cookie=False);self.assertEqual(code,302);self.assertEqual(h['Location'],'/v1')
            # v1: the page and its script are public shells; the course slice needs a login.
            code,h,b=req('GET','/v1',cookie=False);self.assertEqual(code,200);self.assertIn(b'authGate',b);self.assertNotIn('출근 준비'.encode(),b)
            self.assertEqual(req('GET','/v1.js',cookie=False)[0],200)
            code,h,b=req('GET','/v1/graph',cookie=False);self.assertEqual(code,200);self.assertIn('원본 문서 연결도'.encode(),b)  # 연결도 껍데기, 데이터는 로그인 후
            self.assertEqual(req('GET','/v1_content.json',cookie=False)[0],401)
            # 교육생은 자기 교육을 체크·완료할 수 없고(관리자만), 의견은 보낼 수 있다
            ident='welcome-orientation'
            self.assertEqual(req('POST','/api/onboarding',self.payload(self.learner,'step.mark',dict(step=ident,index=0,on=True)))[0],403)
            code,h,b=req('POST','/api/onboarding',self.payload(self.learner,'feedback.send',dict(step=ident,text='통합 스케줄 위치를 모르겠어요')));self.assertEqual(code,200)
            self.assertNotIn('feedback',json.loads(b))  # 의견 목록은 LMS관리자에게만
            # 멘토가 HTTP 로 체크: 정상 · 다른 창에서 다시 로그인해 토큰이 바뀐 경우(code=csrf → 새 토큰으로 재시도) · Origin 없는 WebView
            with patch.object(ob,'LMS_ADMIN_SEED',[self.other['email'].lower()]):
                ms,mt=self.auth.new_session(self.other)
                def mreq(value,csrf,headers=None):
                    h={'Origin':f'http://127.0.0.1:{httpd.server_port}','Cookie':'erp_session='+mt,'X-CSRF-Token':csrf,'Content-Type':'application/json'}
                    h.update(headers or {});h={k:v for k,v in h.items() if v is not None}
                    conn=http.client.HTTPConnection('127.0.0.1',httpd.server_port,timeout=10)
                    try:conn.request('POST','/api/onboarding',json.dumps(value).encode(),h);r=conn.getresponse();return r.status,json.loads(r.read() or b'{}')
                    finally:conn.close()
                mark=lambda i:self.payload(self.other,'step.mark',dict(step='welcome-prep',index=i,on=True),self.learner['id'])
                self.assertEqual(mreq(mark(0),ms['csrfToken'])[0],200)
                code,body=mreq(mark(1),'stale-token');self.assertEqual((code,body.get('code')),(403,'csrf'))
                self.assertEqual(mreq(mark(1),ms['csrfToken'])[0],200)  # 화면은 /api/auth/status 로 새 토큰을 받아 다시 보낸다
                self.assertEqual(mreq(mark(2),ms['csrfToken'],{'Origin':None,'Sec-Fetch-Site':'same-origin'})[0],200)
                self.assertEqual(mreq(mark(3),ms['csrfToken'],{'Origin':None,'Referer':f'http://127.0.0.1:{httpd.server_port}/v1'})[0],200)
                code,body=mreq(mark(4),ms['csrfToken'],{'Origin':None});self.assertEqual((code,body.get('code')),(403,'origin'))
                code,body=mreq(mark(4),ms['csrfToken'],{'Origin':'https://evil.example','Sec-Fetch-Site':'cross-site'});self.assertEqual(code,403)
                cs,ct=self.auth.new_session(self.tech)  # 모모스 계정이 아닌 구성원
                code,body=mreq(mark(4),cs['csrfToken'],{'Cookie':'erp_session='+ct})
                self.assertEqual((code,body.get('code')),(403,'permission'));self.assertIn('모모스 구성원',body.get('error'))  # 권한 문제는 원인 문구로
                t=self.service.get(self.learner)['learner']['records']['welcome-prep']['teacher'];self.assertEqual(t[:5],[True,True,True,True,False])
            self.assertEqual(req('GET','/api/works/members?q=x')[0],403)  # 구성원 검색은 LMS관리자 admin 만
            with patch.object(ob,'LMS_ADMIN_SEED',[self.learner['email'].lower()]):
                code,h,b=req('GET','/api/works/members?q='+quote('교육자'));self.assertEqual(code,200)
                self.assertEqual([m['name'] for m in json.loads(b)['members']],['교육자'])
                self.assertNotIn(self.learner['email'],[m['email'] for m in json.loads(req('GET','/api/works/members')[2])['members']])  # 본인 제외
            # 항목 PDF: 주소 발급은 로그인 필요, 발급한 주소는 쿠키 없이 5분·그 항목만
            self.assertEqual(req('GET','/api/v1/pdf-link?step=menu-glass',cookie=False)[0],401)
            self.assertEqual(req('GET','/v1/pdf/menu-glass',cookie=False)[0],401)
            code,h,b=req('GET','/api/v1/pdf-link?step=menu-glass');self.assertEqual(code,200);url=json.loads(b)['url']
            code,h,b=req('GET',url,cookie=False);self.assertEqual(code,200);self.assertTrue(b.startswith(b'%PDF-'))
            self.assertRegex(h['Content-Disposition'],r"filename\*=UTF-8''\d+_")
            self.assertEqual(req('GET',url.replace('/menu-glass?','/pickup-cup?'),cookie=False)[0],401)  # 다른 항목엔 못 씀
            self.assertEqual(req('GET',url[:-4]+'0000',cookie=False)[0],401)
            self.assertEqual(req('GET','/v1/pdf/no-such-step')[0],404)
            # NAVER WORKS 로그인: 설정(WORKS_CLIENT_ID 등) 전에는 안내만 하고, status 에 works=false
            self.assertEqual(req('GET','/auth/works/login',cookie=False)[0],503)
            self.assertFalse(json.loads(req('GET','/api/auth/status',cookie=False)[2])['works'])
            code,h,b=req('GET','/auth/works/callback?code=x&state=y',cookie=False);self.assertEqual(code,503);self.assertNotIn('erp_session=',h.get('Set-Cookie',''))  # 세션은 만들지 않는다
            code,h,b=req('GET','/v1_content.json');self.assertEqual(code,200)
            # 11/26 첫 접속 속도: 교육 내용·화면 파일은 같으면 304(본문 없음), 글꼴은 30일 캐시
            self.assertEqual(h['Cache-Control'],'private, no-cache');self.assertEqual(req('GET','/v1_content.json',extra={'If-None-Match':h['ETag']})[0],304)
            c2,h2,_=req('GET','/v1.js',cookie=False);self.assertEqual(req('GET','/v1.js',cookie=False,extra={'If-None-Match':h2['ETag']})[0],304)
            self.assertEqual(req('GET','/assets/PretendardVariable.woff2',cookie=False)[1]['Cache-Control'],'public, max-age=2592000')
            slice_=json.loads(b);self.assertEqual(len(slice_['units']),33)  # 서비스 4항목 이동 후 빈 4.5 단원 제거
            steps=[s for u in slice_['units'] for s in u['steps']];self.assertEqual(len(steps),106)  # 보류 교육 제외·신규 근무 위생 1개 추가
            # 홈 필터(근무조·포지션): 분류표의 값만 쓰고, 공통 교육은 비어 있다
            fl=slice_['filters'];self.assertEqual(fl['shift'],['OP','MD','CL']);self.assertEqual(len(fl['position']),10)
            for s in steps:
                self.assertTrue(set(s['shift'])<=set(fl['shift']) and set(s['position'])<=set(fl['position']),s['id'])
            by={s['id']:s for s in steps};self.assertEqual(by['floor-tools']['position'],['정리','라운딩']);self.assertEqual(by['supplies-op2']['position'],[])
            self.assertTrue(by['bar-supply']['title'].startswith('정리 포지션 ②'))
            course_ids=[s['id'] for u in ob.COURSE['units'] if u['id'] in ('welcome','space','safety','pickup','supplies','daily','menu','floor','orders','materials','stock','customer') for s in u['steps']]
            course_ids=[i for i in course_ids if i not in ('materials-product-6','supplies-location','supplies-shortage')]  # 10/26 재료 SOP 에서 후르츠봉봉 삭제 → 교육과정에서 뺌 · 11/05 REQ-14 26·27 → OP2/OP3 비품 채우기로 교체
            self.assertEqual(sorted(s['id'] for s in steps if s['id'] in course_ids),sorted(course_ids))  # 기존 항목이 한 번씩
            planned=[s for s in steps if s['lessonStatus']=='planned'];live=[s for s in steps if s['lessonStatus']!='planned']
            self.assertEqual(len(planned),0)  # 86개 세션 모두 교육안이 있다(6단계 교육과정 기준)
            self.assertFalse(any(s.get('reworkPending') for s in steps))
            self.assertTrue(all(s['purpose'] and (s['keyPoints'] or s['contentOmitted']) and s['sources'] for s in live))
            self.assertEqual([s['id'] for s in live if s['contentOmitted']],['welcome-ojt'])  # 수행 확인만 두는 세션(모모스 피드백)
            self.assertTrue(all(len(s['checkCites'])==len(s['checks']) and all(s['checkCites']) for s in live))
            self.assertTrue(set(c for s in live for cs in s['checkCites'] for c in cs)<=set(slice_['sections']))
            self.assertFalse(any(s['refDocs'] for s in steps))
            # 사진은 원본 docx 절에서 꺼낸 것만: 모든 사진에 근거 절이 있고, 그 절이 항목의 원본 보기에 있다
            shots=[(s,slice_['photos'][p]) for s in live for p in s['photos']]
            self.assertTrue(shots and all(ph['cite'] in slice_['sections'] and ph['cite'] in s['sources'] and ph['src'].startswith('v1_photos/') and (Path(__file__).parent/ph['src']).exists() for s,ph in shots))
            self.assertEqual(set(slice_['photos']),{p for s in live for p in s['photos']})
            one=next(iter(slice_['photos'].values()))['src']
            self.assertEqual(req('GET','/'+one,cookie=False)[0],401)  # 사진도 교육 내용과 같은 로그인 기준
            code,h,b=req('GET','/'+one);self.assertEqual(code,200)
            if one.endswith('.webp'):
                self.assertEqual(h['Content-Type'],'image/webp');self.assertEqual(b[:4],b'RIFF');self.assertEqual(b[8:12],b'WEBP')
            else:
                self.assertTrue(b.startswith(b'\xff\xd8'))
            self.assertEqual(req('GET','/v1_photos/000000000000.jpg')[0],404)
            steps=live
            cited=set(c for s in steps for k in s['keyPoints'] for c in k['cites'])|set(c for s in steps for c in s['sources'])
            self.assertTrue(cited<=set(slice_['sections']));self.assertTrue(set(sec['doc'] for sec in slice_['sections'].values())<=set(slice_['documents']))
            self.assertNotIn('guides',slice_)  # 매뉴얼 전문은 더 이상 싣지 않는다
            self.assertEqual(req('GET','/v1_lessons.json')[0],404);self.assertEqual(req('GET','/source_index.json')[0],404)
            self.assertEqual(req('GET','/v1_build.py')[0],404)
            for removed in ('/api/state','/api/projects','/index.html','/app.js'):
                self.assertEqual(req('GET',removed)[0],404,removed)
        finally:httpd.shutdown();httpd.server_close();thread.join()

    def test_branch_courses_are_separate(self):
        # 11/26 영도점·도모헌점: 지점마다 교육 범위가 따로 있고, 지점 전용 교육은 다른 지점·본점 범위에 섞이지 않는다
        self.assertEqual((ob.BRANCHES['yeongdo'],ob.BRANCHES['domoheon'],ob.BRANCHES['marine']),('영도점','도모헌점','마린시티점'))
        home=set(ob.branch_steps('oncheon'))
        for b in ('marine','yeongdo','domoheon'):
            scope=ob.branch_steps(b)
            self.assertTrue(scope);self.assertEqual(len(scope),len(set(scope)))
            own={i for i in scope if i.startswith(b+'-')}
            self.assertTrue(own);self.assertFalse(own&home)
            for other in set(ob.BRANCHES)-{b,'oncheon'}:
                self.assertFalse(own&set(ob.branch_steps(other)),(b,other))
            for i in scope:
                self.assertTrue(ob.STEPS[i]['checks'],i)
            self.assertIn('grinder-blade',scope)  # 공통 EK43 날 분해·청소

    def test_profile_branch_role_saved_and_staff_can_confirm_but_not_configure(self):
        c=self.service.get(self.other);self.assertIsNone(c['profile'])
        self.assertTrue(self.service.get(self.other,self.learner['id'])['permissions']['trainer'])  # 11/02: 고르기 전에도 모모스 직원은 보고 체크한다
        for bad in (dict(branch='nowhere',role='staff'),dict(branch='oncheon',role='admin'),dict(branch='oncheon')):
            with self.assertRaises(ValueError): self.act(self.other,'profile.set',bad)
        with self.assertRaises(PermissionError): self.act(self.other,'profile.set',dict(branch='oncheon',role='staff'))  # 지정되지 않으면 관리자 불가
        self._seed=patch.object(ob,'LMS_ADMIN_SEED',[self.other['email'].lower()]);self._seed.start();self.addCleanup(self._seed.stop)
        c=self.act(self.other,'profile.set',dict(branch='oncheon',role='staff'))
        self.assertEqual((c['profile']['branch'],c['profile']['role']),('oncheon','staff'));self.assertTrue(c['workspaceRoles']['staff'])
        self.assertEqual(self.service.get(self.other)['profile']['role'],'staff')  # 다시 들어와도 유지
        c=self.service.get(self.other,self.learner['id']);self.assertTrue(c['permissions']['trainer']);self.assertFalse(c['permissions']['admin'])
        ident=self.ready_review()
        self.act(self.other,'step.teacher',dict(step=ident,index=0,on=True),target=self.learner['id'])  # 관리자를 고른 구성원은 확인할 수 있다
        with self.assertRaises(PermissionError):  # 교육 배정은 모모스 관리자만
            self.act(self.other,'config.enrol',dict(learner=self.content['id'],trainer=self.other['id'],assessor=self.other['id'],join=ob.today()))
        with self.assertRaises(PermissionError): self.act(self.other,'profile.set',dict(branch='oncheon',role='learner'),target=self.learner['id'])  # 남의 것은 못 바꿈
        c=self.act(self.other,'profile.set',dict(branch='oncheon',role='learner'));self.assertTrue(c['workspaceRoles']['staff'])  # 10/30: 관리자 여부는 LMS관리자 지정으로만 정해진다

    def test_works_on_purges_trial_accounts_and_their_records(self):
        import works_auth, os
        t=self.auth.update_user(self.admin,self.auth.create(dict(name='체험 교육생',email='learner@local.test',password='TestOnlyPassword1!',company='momos'))['id'],dict(status='active',role='member'))
        self.enrol(t);self.act(t,'profile.set',dict(branch='oncheon',role='learner'))
        key=self.service.get(self.admin)['configuration']['learners'][t['id']]['key']
        with patch.dict(os.environ,{'WORKS_CLIENT_ID':'c','WORKS_CLIENT_SECRET':'s','WORKS_DOMAIN':'momos.co.kr'}):
            self.assertTrue(works_auth.allowed_email('a@momos.co.kr'));self.assertFalse(works_auth.allowed_email('learner@local.test'))
            self.assertEqual(works_auth.purge_trial_accounts(self.store),1);self.assertEqual(works_auth.purge_trial_accounts(self.store),0)
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM access_users WHERE email='learner@local.test'").fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM metadata WHERE id=?',(key,)).fetchone())
        c=self.service.get(self.admin);self.assertNotIn(t['id'],c['configuration']['learners'])
        self.assertIn(self.learner['id'],c['configuration']['learners'])  # 다른 교육생 기록은 그대로

    def test_works_avatar_saved_small_and_removed(self):
        import works_auth, io
        from PIL import Image
        b=io.BytesIO();Image.new('RGB',(600,400),(10,20,30)).save(b,'PNG')
        works_auth.save_avatar(self.store,self.learner['id'],b.getvalue())
        raw=works_auth.read_avatar(self.store,self.learner['id']);self.assertTrue(raw.startswith(b'\xff\xd8'))
        self.assertEqual(Image.open(io.BytesIO(raw)).size,(works_auth.AVATAR_PX,works_auth.AVATAR_PX))
        self.assertIsNone(works_auth.read_avatar(self.store,self.other['id']))
        works_auth.save_avatar(self.store,self.learner['id'],None);self.assertIsNone(works_auth.read_avatar(self.store,self.learner['id']))

    def test_hired_date_start_and_target(self):
        import works_auth
        self.assertEqual(ob.target_date('2026-11-01'),'2027-05-01')
        self.assertEqual(ob.target_date('2024-08-31'),'2025-02-28')  # 그 달에 없는 날은 말일
        self.assertIsNone(ob.target_date(None))
        self.assertIsNone(works_auth.valid_date('2026-13-01'));self.assertIsNone(works_auth.valid_date(''))
        works_auth.save_hired(self.store,self.learner['id'],'2026-11-01','사원')
        works_auth.save_hired(self.store,self.other['id'],None)  # WORKS 에 입사일이 비어 있음
        c=self.service.get(self.learner)
        self.assertEqual(c['myDates'],dict(hiredDate='2026-11-01',targetDate='2027-05-01'))
        with self.store.connect() as db:
            self.assertIsNone(works_auth.read_hired(db,self.other['id']))
            self.assertIsNone(works_auth.read_hired(db,'nobody'))
        for x in self.service.get(self.admin)['educationSummary']:
            self.assertIn('hiredDate',x);self.assertIn('targetDate',x)
            if x['id']==self.learner['id']:self.assertEqual(x['targetDate'],'2027-05-01')

    def test_works_login_creates_member_once_and_blocks_inactive(self):
        import works_auth
        a=works_auth.find_or_create(self.store,'new@momos.co.kr','새직원','sub-1')
        self.assertEqual((a['role'],a['status'],a['company']),('member','active','momos'))
        self.assertEqual(works_auth.find_or_create(self.store,'new@momos.co.kr','새직원','sub-1')['id'],a['id'])
        b=works_auth.find_or_create(self.store,'other@momos.co.kr','새직원','sub-2');self.assertEqual(b['name'],'새직원 (2)')  # 동명이인
        with self.assertRaises(access.LoginRequired): self.auth.login(dict(email='new@momos.co.kr',password='works:'))  # 비밀번호 로그인 불가
        self.assertEqual(works_auth.find_or_create(self.store,'new@momos.co.kr','김새직원','sub-1')['name'],'김새직원')  # WORKS 이름이 바뀌면 따른다
        self.assertEqual(works_auth.display_name(dict(name='재현 이',family_name='이',given_name='재현')),'이재현')
        self.assertEqual(works_auth.display_name(dict(name='재현 이')),'이재현')
        with self.store.connect() as db: db.execute("UPDATE access_users SET status='disabled' WHERE id=?",(a['id'],))
        with self.assertRaises(PermissionError): works_auth.find_or_create(self.store,'new@momos.co.kr','새직원','sub-1')

    def test_first_entry_enrols_the_learner_with_today_as_start(self):
        c=self.service.get(self.other);self.assertFalse(c['enrolled'])
        c=self.act(self.other,'config.selfEnrol',{})
        self.assertTrue(c['enrolled']);self.assertEqual(c['learner']['startDate'],ob.today());self.assertEqual(c['learner']['join'],ob.today())
        ident=next(iter(ob.STEPS))
        c=self.act(self.other,'step.self',dict(step=ident,index=0,on=True));self.assertEqual(c['learner']['records'][ident]['status'],'practice')
        self.act(self.other,'config.selfEnrol',{})  # 두 번 불러도 그대로
        self.assertEqual(self.service.get(self.other)['learner']['startDate'],ob.today())
        with self.assertRaises(PermissionError):self.act(self.tech,'config.selfEnrol',{})  # 모모스 계정만

    def test_new_curriculum_session_records_and_confirmation(self):
        # 6단계 교육과정의 새 세션(교육과정 파일에 없음)도 기록 칸이 생기고, 체크·요청·담당자 확인이 된다.
        self.enrol(self.learner);ident='ice-machine';self.assertIn(ident,ob.STEPS)
        c=self.service.get(self.learner);self.assertIn(ident,c['learner']['records']);self.assertIn(ident,c['learner']['planDates'])
        for i in range(len(ob.STEPS[ident]['checks'])):self.act(self.learner,'step.self',dict(step=ident,index=i,on=True))
        self.act(self.learner,'step.request',dict(step=ident))
        for i in range(len(ob.STEPS[ident]['checks'])):self.act(self.admin,'step.teacher',dict(step=ident,index=i,on=True),self.learner['id'])
        c=self.act(self.admin,'step.complete',dict(step=ident),self.learner['id']);self.assertEqual(c['learner']['records'][ident]['status'],'done')
        old=dict(records={},planDates={},join=ob.today());ob.fit(old);self.assertEqual(set(old['records']),set(ob.STEPS))  # 예전 기록에 새 세션 칸을 더한다

    def test_works_position_and_org_from_primary_org_unit(self):
        # 11/02: 직책(positionName)·부서(orgUnitName)는 주 소속 조직의 주 부서 기준
        import works_auth
        u=dict(organizations=[dict(primary=False,levelName='사원',orgUnits=[dict(primary=True,positionName='매니저',orgUnitName='영도점')]),
                              dict(primary=True,levelName='대리',orgUnits=[dict(primary=False,positionName='팀장',orgUnitName='본사'),dict(primary=True,positionName=' 사원 ',orgUnitName=' 온천 본점 ')])])
        self.assertEqual((works_auth.position_of(u),works_auth.org_of(u)),('사원','온천 본점'))
        u['organizations'][1]['orgUnits'][1].pop('positionName');self.assertEqual(works_auth.position_of(u),'팀장')  # 주 부서에 직책이 없으면 다른 부서
        u['organizations'][1]['orgUnits'][1]['primary']=False;self.assertEqual(works_auth.org_of(u),'본사')  # 주 부서 표시가 없으면 첫 부서
        self.assertIsNone(works_auth.position_of(dict(organizations=[dict(primary=True,levelName='사원',orgUnits=[])])))  # 직급만 있으면 없음
        self.assertIsNone(works_auth.position_of({}));self.assertIsNone(works_auth.org_of({}))
        works_auth.save_hired(self.store,self.learner['id'],'2026-03-02','사원','온천 본점')
        with self.store.connect() as db:
            self.assertEqual(works_auth.read_profile(db,self.learner['id']),dict(hiredDate='2026-03-02',position='사원',org='온천 본점'))
            self.assertTrue(works_auth.profile_saved(db,self.learner['id']))
            projects.Rooms.write(db,works_auth.hired_key(self.learner['id']),dict(kind='hired',user=self.learner['id'],hiredDate='2026-03-02',position='사원'))
            self.assertFalse(works_auth.profile_saved(db,self.learner['id']))  # 부서를 읽기 전 저장값 → 다시 로그인해서 채운다
            self.assertIsNone(works_auth.read_profile(db,self.learner['id'])['org'])

    def test_added_key_points_keep_done_steps_done(self):
        # 11/02 교육 내용 추가(맨 뒤): 완료한 교육은 새 칸도 체크된 것으로, 진행 중인 교육은 빈 칸
        n=len(ob.STEPS['orders-cake']['checks']);self.assertEqual(n,6)
        mk=lambda st,t:dict(status=st,self=[False]*4,teacher=t,teacherAt=[None]*4,checkBasis=ob.CHECK_BASIS)
        L=dict(join='2026-11-01',planDates={},records={'orders-cake':mk('done',[True]*4)})
        self.assertEqual(ob.fit(L)['records']['orders-cake']['teacher'],[True]*6)
        L=dict(join='2026-11-01',planDates={},records={'orders-cake':mk('practice',[True,False,True,False])})
        self.assertEqual(ob.fit(L)['records']['orders-cake']['teacher'],[True,False,True,False,False,False])

    def test_removed_key_point_keeps_later_checks_in_place(self):
        # 11/02 stock-beans 3번(1kg 예외) 삭제: 예전 4칸 기록의 4번 체크가 새 3번으로 옮겨지고, 한 번만 옮긴다
        self.assertEqual(len(ob.STEPS['stock-beans']['checks']),3)
        L=dict(join='2026-11-01',planDates={},records={'stock-beans':dict(status='practice',self=[False]*4,teacher=[True,False,True,False],teacherAt=['d1',None,'d3',None],
              teacherBy=['a',None,'c',None],teacherName=['A',None,'C',None],teacherWhen=[1,None,3,None],checkBasis=ob.CHECK_BASIS)})
        r=ob.fit(L)['records']['stock-beans'];self.assertEqual((r['teacher'],r['teacherBy']),([True,False,False],['a',None,None]))
        r['teacher'][2]=True;self.assertEqual(ob.fit(L)['records']['stock-beans']['teacher'],[True,False,True])  # 다시 옮기지 않는다
        fresh=ob.fit(dict(join='2026-11-01',planDates={},records={}))['records']['stock-beans'];self.assertEqual(len(fresh['teacher']),3)

    def test_inserted_greeting_topic_preserves_checks_and_completion(self):
        ident = 'safety-greet'
        self.assertEqual(len(ob.STEPS[ident]['checks']), 6)
        for status in ('practice', 'done'):
            record = dict(status=status, self=[True, False, True, False, True],
                          teacher=[True, True, False, True, False], checkBasis=ob.CHECK_BASIS,
                          done='2026-11-01' if status == 'done' else None,
                          memo='유지할 메모', history=[dict(event='preserved')])
            for key in ('selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                record[key] = [f'{key}-{i}' for i in range(5)]
            before = copy.deepcopy(record)
            learner = dict(join='2026-11-01', planDates={}, records={ident: record})
            migrated = ob.fit(learner)['records'][ident]
            for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                empty = (status == 'done' if key == 'teacher' else False) if key in ('self', 'teacher') else None
                self.assertEqual(migrated[key], before[key][:3] + [empty] + before[key][3:])
            for key in ('status', 'done', 'memo', 'history'):
                self.assertEqual(migrated[key], before[key])
            once = copy.deepcopy(migrated)
            self.assertEqual(ob.fit(learner)['records'][ident], once)
        fresh = ob.fit(dict(join='2026-11-01', planDates={}, records={}))['records'][ident]
        self.assertEqual(fresh['teacher'], [False] * 6)

    def test_weekly_tasks_and_weekday_completion_are_independent(self):
        target = self.learner['id']
        monday, tuesday = 'floor-weekly', 'floor-weekly-tue'
        before = copy.deepcopy(self.service.get(self.other, target)['learner']['records'])
        result = self.act(self.other, 'step.mark', dict(step=tuesday, index=0, on=True), target)
        records = result['learner']['records']
        self.assertEqual(records[tuesday]['teacher'], [True] + [False] * 7)
        self.assertEqual(records[monday], before[monday])
        with self.assertRaises(ValueError):
            self.act(self.other, 'step.close', dict(step=tuesday), target)
        for i in range(1, 8):
            self.act(self.other, 'step.mark', dict(step=tuesday, index=i, on=True), target)
        result = self.act(self.other, 'step.close', dict(step=tuesday), target)
        self.assertEqual(result['learner']['records'][tuesday]['status'], 'done')
        self.assertEqual(result['learner']['records'][monday], before[monday])
        self.assertEqual(result['learner']['records']['floor-cleaning'], before['floor-cleaning'])

    def test_records_of_removed_sessions_do_not_break_loading(self):
        # 11/27 지점 교육과정 재구성으로 빠진 교육(예: marine-grinder-kold-s)의 기록이 남아 있어도 화면을 불러온다
        with self.store.connect() as db:
            root=projects.Rooms.read(db,ob.ROOT)
            entry=root['learners'][self.learner['id']]
            doc=projects.Rooms.read(db,entry['key'])
            doc['records']['removed-session-fixture']=dict(status='review',self=[True],teacher=[False],attempt=1,request='2026-11-27',feedback='',history=[],start=None,done=None)
            projects.Rooms.write(db,entry['key'],doc)
        for user in (self.learner,self.trainer):
            self.service.get(user)
        self.service.get(self.trainer,self.learner['id'])

    @historical_before_december4
    def test_open_roles_merge_original_checks_and_keep_retired_history(self):
        ident='marine-open-overview'
        retired=['marine-op3','marine-op4','marine-op5','marine-op6']
        for status in ('ready','practice','review','done'):
            with self.subTest(status=status):
                old=dict(status=status,teacher=[True,True],teacherBy=['old-role','safety-checker'],teacherWhen=['t1','t2'],
                         checkBasis=ob.CHECK_BASIS,done='2026-11-25' if status=='done' else None,
                         completedBy='original-completer',memo='이전 역할 확인',history=[])
                sources={k:dict(status='done',teacher=[i!=1],teacherBy=[f'checker-{i}'],teacherWhen=[f'time-{i}'],
                    checkBasis=ob.CHECK_BASIS,done='2026-11-24',completedBy=f'person-{i}',history=[dict(event='keep')]) for i,k in enumerate(retired)}
                original=copy.deepcopy(sources)
                learner=dict(join='2026-11-23',records={ident:old,**sources},planDates={})
                ob.fit(learner); r=learner['records'][ident]
                self.assertEqual(r['teacher'],[False,False,True,False,True,True,False,False,True])
                self.assertEqual(r['teacherBy'],[None,None,'checker-0','checker-1','checker-2','checker-3',None,None,'safety-checker'])
                self.assertEqual(r['teacherWhen'][2:6],['time-0','time-1','time-2','time-3'])
                archived = next(x for x in r['history'] if x.get('splitMigration') == 'kp-2026-11-26-marine-open-roles')
                self.assertEqual(archived['teacher'],[True,True])
                self.assertEqual(r['status'],'practice');self.assertIsNone(r.get('done'))
                for k in retired:self.assertEqual(learner['records'][k],original[k])
                r['teacher'][0]=True
                once=copy.deepcopy(learner)
                self.assertEqual(ob.fit(json.loads(json.dumps(learner))),once)
        for ident in ('marine-op1','marine-op2'):
            old=dict(status='done',teacher=[True],teacherBy=['checker'],done='2026-11-25',completedBy='checker',checkBasis=ob.CHECK_BASIS,history=[])
            learner=dict(join='2026-11-23',records={ident:old},planDates={});ob.fit(learner)
            r=learner['records'][ident]
            self.assertEqual(r['teacher'],[False]*len(ob.STEPS[ident]['checks']));self.assertEqual(r['status'],'practice')
            self.assertEqual(r['history'][0]['completedBy'],'checker')
            self.assertEqual(r['history'][0]['done'],'2026-11-25')
        fresh=ob.fit(ob.blank('2026-11-26'))
        for ident in ('marine-open-overview','marine-op1','marine-op2'):
            fresh['records'][ident].update(status='done',teacher=[True]*len(ob.STEPS[ident]['checks']),done='2026-11-26')
        once=copy.deepcopy(fresh);self.assertEqual(ob.fit(fresh),once)
        for ident in retired:
            self.assertIn(ident,ob.STEPS)
            self.assertNotIn(ident,ob.branch_steps('marine'))
        self.act(self.learner,'profile.set',dict(branch='marine',role='learner'))
        with self.assertRaises(PermissionError):
            self.act(self.other,'step.mark',dict(step='marine-op3',index=0,on=True),self.learner['id'])

    @historical_before_december4
    def test_facility_sessions_transfer_each_checker_completion_and_schedule_once(self):
        source='marine-facilities'
        targets=[source,'marine-automatic-door','marine-folding-door','marine-flood-barrier']
        arrays=('self','teacher','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen')
        for status in ('ready','practice','review','done'):
            with self.subTest(status=status):
                old=dict(status=status,teacher=[True]*4 if status=='done' else [False,True,False,True],self=[True,False,True,False],
                    checkBasis=ob.CHECK_BASIS,start='2026-11-24',done='2026-11-25' if status=='done' else None,
                    request='2026-11-25' if status=='review' else None,attempt=2,memo='기존 통합 메모',history=[dict(event='previous')])
                if status=='done':old.update(completedBy='old-checker',completedByName='원래 완료자')
                for key in arrays[2:]:old[key]=[key+str(i) for i in range(4)]
                before=copy.deepcopy(old)
                plan=dict(start='2026-12-01',end='2026-12-04',edited=True)
                learner=dict(join='2026-11-23',records={source:old},planDates={source:plan})
                ob.fit(learner)
                for i,target in enumerate(targets):
                    r=learner['records'][target]
                    changed = i < 2  # 후속 승인: 조명 복귀·자동문 조작 기준은 재확인한다.
                    for key in arrays:
                        empty = False if key in ('self', 'teacher') else None
                        self.assertEqual(r[key],[empty if changed else before[key][i]])
                    for key in ('status','start','done','request','attempt'):
                        expected = ('practice' if key == 'status' else None) if changed and status in ('done','review') and key in ('status','done','request') else before[key]
                        self.assertEqual(r[key],expected)
                    if status=='done' and not changed:self.assertEqual(r['completedBy'],before['completedBy'])
                    archived=next(h for h in r['history'] if len(h.get('teacher', [])) == 4)
                    for key in ('teacher','teacherBy','teacherWhen','done','memo'):
                        self.assertEqual(archived[key],before[key])
                    if changed:
                        self.assertEqual(r['history'][-1]['teacherBy'], [before['teacherBy'][i]])
                    self.assertEqual(learner['planDates'][target],plan)
                once=copy.deepcopy(learner)
                self.assertEqual(ob.fit(json.loads(json.dumps(learner))),once)
        fresh=ob.blank('2026-11-26')
        before=copy.deepcopy(fresh)
        ob.fit(fresh)
        for target in targets:self.assertEqual(fresh['records'][target],before['records'][target])
        existing=ob.blank('2026-11-26')['records'][targets[1]]
        existing.update(status='practice',teacher=[True],memo='새 세션에서 이미 기록함')
        saved=copy.deepcopy(existing)
        learner=dict(join='2026-11-26',records={source:dict(status='done',teacher=[True]*4,done='2026-11-25',checkBasis=ob.CHECK_BASIS),targets[1]:existing},planDates={})
        ob.fit(learner)
        self.assertEqual(learner['records'][targets[1]],saved)
        self.assertEqual(existing['status'],'practice')
        self.assertEqual(existing['memo'],'새 세션에서 이미 기록함')

    @historical_before_december4
    def test_marine_op2_revision_preserves_selected_checks_and_branch_history_once(self):
        expected = {'marine-op2-restock': [None, 1, 2],
                    'marine-open-leave': [None, 1, None, None, None]}
        arrays = ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy',
                  'teacherName', 'teacherWhen', 'teacherBranch')
        for ident, order in expected.items():
            for status in ('ready', 'practice', 'review', 'done'):
                with self.subTest(ident=ident, status=status):
                    n = len(order)
                    learner = ob.blank('2026-11-27')
                    other = copy.deepcopy(learner['records']['welcome-prep'])
                    old = dict(status=status, self=[True]*n, teacher=[status!='ready']*n,
                               checkBasis=ob.CHECK_BASIS, done='2026-11-29' if status=='done' else None,
                               request='2026-11-29' if status=='review' else None,
                               start='2026-11-27', attempt=2, memo='이전 교육 메모',
                               history=[dict(event='keep')])
                    for key in arrays[2:]: old[key] = [key+str(i) for i in range(n)]
                    if status in ('done', 'review'):
                        old.update(completedBy='old-checker', completedByName='기존 확인자',
                                   completedBranch='marine', trainedBy={'id': 'old-checker'})
                    before = copy.deepcopy(old)
                    learner['records'][ident] = old
                    r = ob.fit(learner)['records'][ident]
                    for key in arrays:
                        empty = False if key in ('self', 'teacher') else None
                        self.assertEqual(r[key], [empty if i is None else before[key][i] for i in order])
                    archived = r['history'][-1]
                    for key, value in before.items():
                        if key != 'history': self.assertEqual(archived[key], value)
                    self.assertEqual(r['history'][:-1], before['history'])
                    self.assertEqual(archived['checkTexts'], ob.KP_MOVES[ident][3]['previousChecks'])
                    self.assertEqual(r['status'], 'practice' if status in ('done', 'review') else status)
                    if status in ('done', 'review'):
                        for key in ('completedBy', 'completedByName', 'completedBranch', 'trainedBy'):
                            self.assertNotIn(key, r)
                        self.assertIsNone(r['done']); self.assertIsNone(r['request'])
                    self.assertEqual(learner['records']['welcome-prep'], other)
                    # 새로 확인한 체크와 완료는 재실행으로 지우지 않는다.
                    r.update(status='done', teacher=[True]*n, done='2026-11-30',
                             completedBy='new-checker', completedBranch='marine')
                    once = copy.deepcopy(learner)
                    self.assertEqual(ob.fit(json.loads(json.dumps(learner))), once)

    @historical_before_december4
    def test_marine_op2_revision_keeps_new_completion_and_handles_older_metadata(self):
        learner = ob.fit(ob.blank('2026-11-30'))
        for ident, n in [('marine-op2-restock', 3), ('marine-open-leave', 5)]:
            learner['records'][ident].update(status='done', teacher=[True]*n,
                done='2026-11-30', completedBy='new-checker', completedBranch='marine')
        before = copy.deepcopy(learner)
        self.assertEqual(ob.fit(learner), before)
        for ident, n in [('marine-op2-restock', 3), ('marine-open-leave', 5)]:
            old = dict(status='done', teacher=[True]*n, checkBasis=ob.CHECK_BASIS,
                       done='2026-11-29', history=[])
            r = ob.fit(dict(join='2026-11-27', records={ident: old}, planDates={}))['records'][ident]
            self.assertEqual(r['status'], 'practice')
            self.assertNotIn('teacherBranch', r)
            self.assertEqual(r['history'][-1]['done'], '2026-11-29')

    def test_marine_sound_split_preserves_first_check_and_archives_completion_once(self):
        ident='marine-sound'
        self.assertEqual(len(ob.STEPS[ident]['checks']),8)
        for status in ('ready','practice','review','done'):
            with self.subTest(status=status):
                old=dict(status=status,teacher=[status!='ready',True,True],self=[True]*3,
                         checkBasis=ob.CHECK_BASIS,done='2026-11-25' if status=='done' else None,
                         request='2026-11-25' if status=='review' else None,
                         completedBy='previous-checker',completedByName='기존 확인자',
                         history=[dict(event='keep')],memo='기존 메모')
                for key in ('selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen'):
                    old[key]=[key+str(i) for i in range(3)]
                before=copy.deepcopy(old)
                learner=dict(join='2026-11-25',records={ident:old},planDates={})
                r=ob.fit(learner)['records'][ident]
                for key in ('teacher','self','selfAt','teacherAt','selfBy','teacherBy','teacherName','teacherWhen'):
                    empty=False if key in ('teacher','self') else None
                    self.assertEqual(r[key],[before[key][0]]+[empty]*7)
                archived=r['history'][-1]
                for key in ('teacher','teacherBy','teacherWhen','done','completedBy','completedByName'):
                    self.assertEqual(archived[key],before[key])
                self.assertEqual(archived['checkTexts'],ob.KP_MOVES[ident][3]['previousChecks'])
                self.assertEqual(r['status'],'practice' if status in ('review','done') else status)
                if status in ('review','done'):
                    self.assertIsNone(r['done']);self.assertNotIn('completedBy',r)
                self.assertEqual(r['memo'],before['memo'])
                r['teacher'][4]=True
                once=copy.deepcopy(r)
                self.assertEqual(ob.fit(learner)['records'][ident],once)
        fresh=ob.fit(dict(join='2026-11-25',records={},planDates={}))
        r=fresh['records'][ident]
        self.assertEqual(r['teacher'],[False]*8)
        r.update(status='done',teacher=[True]*8,done='2026-11-26')
        self.assertEqual(ob.fit(fresh)['records'][ident]['status'],'done')

    @historical_before_december4
    def test_split_op1_keeps_original_record_history_and_requires_new_checks(self):
        ident = 'esp-shift'
        move = ob.KP_MOVES[ident]
        self.assertEqual(len(ob.STEPS[ident]['checks']), 6)
        for status in ('ready', 'practice', 'review', 'done'):
            for basis in (ob.CHECK_BASIS, 'older-check-basis'):
                marks = [False] * 3 if status == 'ready' else [True] * 3 if status == 'done' else [True, False, True]
                original = dict(status=status, teacher=marks, self=[True, False, True], checkBasis=basis,
                                done='2026-11-01' if status == 'done' else None,
                                request='2026-10-31' if status == 'review' else None,
                                history=[dict(event='keep')], memo='이전 메모', start='2026-10-30',
                                lessonVersion='previous-version')
                if status == 'done':
                    original.update(completedBy='admin-before', completedByName='이전 확인자', trainedBy=dict(name='교육자'))
                for key in ('selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                    original[key] = [f'{key}-{i}' for i in range(3)]
                before = copy.deepcopy(original)
                learner = dict(join='2026-10-30', planDates={}, records={ident: original})
                result = ob.fit(learner)['records'][ident]
                for key in ('self', 'teacher', 'selfAt', 'teacherAt', 'selfBy', 'teacherBy', 'teacherName', 'teacherWhen'):
                    empty = False if key in ('self', 'teacher') else None
                    self.assertEqual(result[key], [empty] * 4 + before[key][1:])
                self.assertEqual(result['history'][:-1], before['history'])
                archived = result['history'][-1]
                for key, value in before.items():
                    if key != 'history': self.assertEqual(archived[key], value)
                self.assertEqual(archived['checkTexts'], move[3]['previousChecks'])
                self.assertEqual(archived['splitMigration'], move[0])
                self.assertTrue(archived['splitAt'])
                self.assertEqual(result['status'], 'practice' if status in ('review', 'done') else status)
                self.assertEqual(result['checkBasis'], ob.CHECK_BASIS)
                self.assertEqual((result['start'], result['memo']), (before['start'], before['memo']))
                if status in ('review', 'done'):
                    self.assertIsNone(result['done']); self.assertIsNone(result['request'])
                    self.assertNotIn('completedBy', result)
                once = copy.deepcopy(result)
                self.assertEqual(ob.fit(learner)['records'][ident], once)
        fresh = ob.fit(dict(join='2026-11-12', planDates={}, records={}))['records'][ident]
        self.assertEqual(fresh['teacher'], [False] * 6)
        self.assertEqual(fresh['history'], [])
        # 새 기준으로 실제 완료한 기록에는 이관 표시가 없어도 과거 기준 이력을 만들지 않는다.
        new_done = dict(status='done', teacher=[True] * 6, teacherAt=['2026-11-12'] * 6,
                        checkBasis=ob.CHECK_BASIS, done='2026-11-12', history=[])
        self.assertEqual(ob.fit(dict(join='2026-11-12', planDates={}, records={ident: new_done}))['records'][ident]['status'], 'done')
        self.assertEqual(new_done['history'], [])

    def test_org_chart_links_works_directory_to_education(self):
        # 11/02 주소록: WORKS 부서·구성원 저장본 + LMS 교육 기록. 교육을 시작하지 않은 사람은 id 없음(미접속)
        import works_auth
        self.assertIsNone(self.service.get(self.other)['orgChart'])  # 저장본이 없으면(로컬·WORKS 꺼짐) 이름별 묶음
        units=[dict(id='a',name='매장사업부',parent=None,order=1),dict(id='b',name='온천 본점',parent='a',order=1)]
        members=[dict(email=self.learner['email'].lower(),name='교육생',org='b',position='사원'),
                 dict(email=self.other['email'].lower(),name='다른 직원',org='b',position='매니저'),
                 dict(email='nobody@example.test',name='미접속자',org='a',position=None)]
        with self.store.connect() as db:projects.Rooms.write(db,works_auth.ORG_KEY,dict(kind='works-org',at=0,units=units,members=members))
        self.act(self.content,'config.selfEnrol',{})  # 주소록에 없는 LMS 계정 → 저장된 부서 이름으로
        c=self.service.get(self.other)['orgChart']
        self.assertEqual((c['units'],c['mine'],c['positions']),(units,'b',ob.POSITION_ORDER))  # 11/03 직책 순서는 고정(WORKS 직책 목록이 없어도)
        got={m['name']:(m['id'],m['org']) for m in c['members']}
        self.assertEqual(got['교육생'],(self.learner['id'],'b'))
        self.assertEqual(got['다른 직원'],(None,'b'))  # 교육을 시작하지 않았으면 미접속
        self.assertEqual(got['미접속자'],(None,'a'))
        self.assertEqual(got[self.content['name']],(self.content['id'],'b'))  # 저장된 부서 이름 '온천 본점'으로 찾는다
        self.assertNotIn('email',c['members'][0])
        with patch.object(works_auth,'enabled',lambda:False):works_auth.refresh_org(self.store,self.other['id'])  # 꺼져 있으면 아무것도 안 한다
        snap={'orgUnits':[{'orgUnitId':'a','orgUnitName':'매장사업부','displayOrder':2},{'orgUnitId':'z','orgUnitName':'숨김','visible':False}]}
        users={'users':[{'userId':'1','email':'x@momos.co.kr','userName':{'lastName':'김','firstName':'철수'},'organizations':[{'primary':True,'orgUnits':[{'primary':True,'orgUnitId':'a','positionName':'사원'}]}]}]}
        pos={'positions':[{'positionName':'사원','displayOrder':3},{'positionName':'점장','displayOrder':1}]}
        with patch.object(works_auth,'_get_json',side_effect=[snap,users,pos]):r=works_auth.fetch_org('t',['momos.co.kr'])
        self.assertEqual(r['units'],[dict(id='a',name='매장사업부',parent=None,order=2)]);self.assertEqual(r['positions'],['점장','사원'])
        import urllib.error
        with patch.object(works_auth,'_get_json',side_effect=[snap,users,urllib.error.HTTPError('u',403,'x',{},None)]):
            self.assertIsNone(works_auth.fetch_org('t',['momos.co.kr'])['positions'])  # 직책 목록 권한이 없으면 없음
        self.assertEqual([(m['email'],m['org'],m['position']) for m in r['members']],[('x@momos.co.kr','a','사원')])

    def test_org_table_everyone_marks_others_and_one_time_reset(self):
        # 11/02: 첫 화면 = 부서별 구성원 표(교육을 시작한 사람). 모모스 직원이면 누구나 다른 사람을 체크, 본인은 못 한다
        import works_auth
        adm,a,b=self.admin,self.other,self.content;ident='welcome-prep'
        works_auth.save_hired(self.store,b['id'],'2025-05-01','매니저',None)
        for u in (a,b):self.act(u,'config.selfEnrol',{})
        rows={x['id']:x for x in self.service.get(a)['educationSummary']}
        self.assertEqual(set(rows),{self.learner['id'],a['id'],b['id']})  # 본인도 표에 있다(화면은 '내 교육' 줄로 뺀다)
        self.assertEqual((rows[a['id']]['org'],rows[a['id']]['position']),('온천 본점','사원'))
        self.assertEqual((rows[b['id']]['org'],rows[b['id']]['position'],rows[b['id']]['hiredDate']),(None,'매니저','2025-05-01'))
        self.assertTrue(rows[b['id']]['canConfirm']);self.assertFalse(rows[a['id']]['canConfirm'])
        self.assertFalse(rows[b['id']]['trainedByMe'])
        self.act(a,'step.mark',dict(step=ident,index=0,on=True),b['id'])  # 직책·입사일 조건 없이 체크
        self.act(b,'step.mark',dict(step=ident,index=0,on=True),a['id'])  # 서로 체크해도 된다
        rows={x['id']:x for x in self.service.get(a)['educationSummary']}
        self.assertTrue(rows[b['id']]['trainedByMe']);self.assertFalse(rows[self.learner['id']]['trainedByMe'])  # 내가 체크한 사람 = 나의 교육생
        self.act(a,'step.mark',dict(step=ident,index=0,on=False),b['id'])
        self.assertFalse({x['id']:x for x in self.service.get(a)['educationSummary']}[b['id']]['trainedByMe'])  # 체크를 풀면 빠진다
        self.act(a,'step.mark',dict(step=ident,index=0,on=True),b['id'])
        with self.assertRaises(PermissionError):self.act(a,'step.mark',dict(step=ident,index=1,on=True))  # 본인 기록은 못 한다
        self.assertFalse(self.service.get(a)['profileMissing'])  # WORKS 로그인이 꺼져 있으면 다시 로그인하지 않는다
        # 배포 뒤 처음 한 번: 모든 체크·완료 기록 초기화(표시 없는 예전 저장소)
        with self.store.connect() as db:
            root=projects.Rooms.read(db,ob.ROOT);root.pop('menteeReset');projects.Rooms.write(db,ob.ROOT,root)
        rec=self.service.get(b)['learner']['records'][ident];self.assertFalse(any(rec['teacher']));self.assertEqual(rec['status'],'ready')
        self.assertIn(b['id'],self.service.get(adm)['configuration']['learners'])  # 교육 등록은 남는다
        self.act(a,'step.mark',dict(step=ident,index=0,on=True),b['id'])
        self.assertTrue(self.service.get(b)['learner']['records'][ident]['teacher'][0])  # 한 번만 비운다

    def test_peek_stamps_move_only_for_what_was_saved(self):
        # 11/25 18:49 장애: 화면이 5초마다 전체 기록을 받아 DB 연결을 다 썼다 → 20초마다 변경 표시(peek)만, 바뀐 것만 다시
        c=self.service.get(self.trainer,self.learner['id']);key=c['learnerKey']
        first=self.service.peek(self.trainer,key)['stamps']
        self.assertEqual(first,c['stamps'])  # 전체 기록의 표시 = peek 표시
        self.assertEqual(self.service.peek(self.trainer,key)['stamps'],first)  # 읽기만 하면 그대로
        ident=next(iter(ob.STEPS));rev=c['rootRevision']
        after=self.act(self.trainer,'step.mark',dict(step=ident,index=0,on=True),self.learner['id'])
        now=self.service.peek(self.trainer,key)['stamps']
        self.assertNotEqual(now['learner'],first['learner']);self.assertNotEqual(now['all'],first['all'])
        self.assertEqual(now['root'],first['root'])  # 체크는 교육생 기록만 바꾼다(전체 설정은 그대로)
        self.assertEqual(after['rootRevision'],rev)
        self.assertEqual(after['stamps'],now)  # 저장 응답의 표시 = 지금 표시(다음 확인에서 다시 받지 않는다)

    def test_same_request_saved_once_and_root_untouched_by_checks(self):
        # 11/25 교육생 잠금: 체크 저장은 root 를 쓰지 않고, 같은 요청(같은 requestId)은 교육생 기록에 남겨 한 번만 저장
        ident=next(iter(ob.STEPS));p=self.payload(self.trainer,'step.mark',dict(step=ident,index=0,on=True),self.learner['id'])
        with self.store.connect() as db:root_before=projects.Rooms.read(db,ob.ROOT)
        a=self.service.update(self.trainer,p);b=self.service.update(self.trainer,p)
        self.assertEqual(a['learner']['revision'],b['learner']['revision'])
        with self.store.connect() as db:self.assertEqual(projects.Rooms.read(db,ob.ROOT),root_before)
        with self.assertRaises(ValueError):self.service.update(self.trainer,dict(p,data=dict(step=ident,index=0,on=False)))  # 같은 id 에 다른 내용

    def test_light_reply_for_checks(self):
        # 11/26 체크 저장의 가벼운 응답: 그 교육생 기록·변경 표시만(화면 전체를 만들지 않는다), 같은 요청 다시 보내도 같은 결과
        ident=next(iter(ob.STEPS));p=dict(self.payload(self.trainer,'step.mark',dict(step=ident,index=0,on=True),self.learner['id']),reply='light')
        server._REQ.queries=0;r=self.service.update(self.trainer,p);n=server._REQ.queries
        self.assertTrue(r['light']);self.assertTrue(r['learner']['records'][ident]['teacher'][0]);self.assertNotIn('requests',r['learner'])
        self.assertNotIn('educationSummary',r);self.assertEqual(set(r['stamps']),{'root','learner'})
        self.assertEqual(r['stamps']['learner'],self.service.peek(self.trainer,r['learnerKey'])['stamps']['learner'])
        self.assertLess(n,15,n)
        self.assertEqual(self.service.update(self.trainer,p)['learner']['revision'],r['learner']['revision'])
        full=self.service.update(self.trainer,self.payload(self.trainer,'step.mark',dict(step=ident,index=0,on=False),self.learner['id']))
        self.assertIn('educationSummary',full)  # reply 가 없으면 예전처럼 화면 전체

    def test_works_login_fetches_profile_in_background_after_first_time(self):
        # 11/26 첫 접속 속도: 처음 로그인만 구성원 정보를 기다렸다 받고, 그다음부터는 화면을 먼저 열고 뒤에서 받는다(사진은 언제나 뒤에서)
        import threading as th, works_auth as wa
        gate,calls,workers=th.Event(),[],[]
        thread_type=th.Thread
        def background(*args,**kwargs):
            worker=thread_type(*args,**kwargs);workers.append(worker);return worker
        def profile(token,sub):
            calls.append('profile')
            if len(calls)>1:gate.wait(5)
            return dict(hired='2024-03-02',position='사원',org='온천 본점')
        class H:
            def __init__(s):s.headers={'Cookie':wa.STATE_COOKIE+'=st.nn.'};s.server=type('S',(),dict(store=self.store,access=self.auth))()
        env=dict(WORKS_CLIENT_ID='cid',WORKS_CLIENT_SECRET='sec',WORKS_DOMAIN='momos.co.kr')
        with patch.dict(os.environ,env),patch.object(th,'Thread',side_effect=background),patch.object(wa,'_post_form',return_value=dict(access_token='at',id_token='x')),\
             patch.object(wa,'id_token_claims',return_value=dict(sub='w-1',email='kim@momos.co.kr',name='김모모')),\
             patch.object(wa,'fetch_profile',side_effect=profile),patch.object(wa,'fetch_photo',return_value=None),\
             patch.object(wa,'_redirect_url',return_value='https://x/cb'),patch.object(wa,'_page',return_value='page'),\
             patch.object(wa,'_secure',return_value=''),patch.object(wa,'remember_token'),patch.object(wa,'keep_refresh'):
            self.assertEqual(wa.callback(H(),{'code':['c'],'state':['st']}),'page')
            with self.store.connect() as db:
                row=db.execute("SELECT id FROM access_users WHERE email='kim@momos.co.kr'").fetchone();uid=row['id']
                self.assertTrue(wa.profile_saved(db,uid))  # 처음: 화면을 열기 전에 저장돼 있다
            t0=time.monotonic();self.assertEqual(wa.callback(H(),{'code':['c'],'state':['st']}),'page')
            self.assertLess(time.monotonic()-t0,2)  # 두 번째: 구성원 정보를 기다리지 않는다(뒤에서 받는 중)
            gate.set()
            for _ in range(50):
                if len(calls)>=2:break
                time.sleep(0.05)
            self.assertEqual(calls,['profile','profile'])
            # 호출 시작과 DB 저장 완료는 다르다. Windows에서 임시 DB를 지우기 전에 작업을 끝낸다.
            for worker in workers:
                worker.join(5)
                self.assertFalse(worker.is_alive())
        s,_=self.auth.new_session(self.learner);sess=self.auth.session('erp_session='+_)
        self.assertLess(abs(sess['createdAt']-time.time()),5)  # WORKS 로 확인한 시각 = 세션을 만든 시각(다시 열 때 8시간 안이면 WORKS 생략)

    def test_first_screen_reads_a_fixed_number_of_rows(self):
        # 11/25 200명 대응: 첫 화면 조회 수가 교육생 수에 따라 늘지 않는다(예전: 교육생 한 명당 3~4번)
        for i in range(30):self.enrol(self.add(f'교육생{i}'))
        server._REQ.queries=0;self.service.get(self.admin);n=server._REQ.queries
        self.assertLess(n,25,n)

    def test_marking_scenarios(self):
        # LMS 의 핵심: 구성원이 다른 사람의 교육 내용을 체크한다. 여러 상황에서 막히지 않고, 막혀야 할 때만 막힌다
        a,b,mentee=self.other,self.content,self.trainer
        # 스스로 교육을 시작한 사람(배정된 교육자 없음)
        self.act(mentee,'config.selfEnrol',{})
        ident='welcome-prep';n=len(ob.STEPS[ident]['checks'])
        c=self.service.get(a,mentee['id']);self.assertTrue(c['permissions']['trainer'])
        # 화면이 같은 판본(revision)으로 연달아 보내도(빠른 연속 체크) 모두 저장된다
        base=self.payload(a,'step.mark',dict(step=ident,index=0,on=True),mentee['id'])
        for i in range(n):
            v=dict(base,data=dict(step=ident,index=i,on=True),requestId=str(uuid.uuid4()))
            self.service.update(a,v)
        r=self.service.get(mentee)['learner']['records'][ident]
        self.assertTrue(all(r['teacher']));self.assertEqual(set(r['teacherName']),{a['name']});self.assertTrue(all(r['teacherWhen']))
        # 같은 요청을 두 번 보내도(재시도) 한 번만 반영된다
        v=self.payload(a,'step.mark',dict(step=ident,index=0,on=False),mentee['id']);self.service.update(a,v);self.service.update(a,v)
        self.assertFalse(self.service.get(mentee)['learner']['records'][ident]['teacher'][0])
        # 다른 구성원이 이어서 체크하고 완료
        self.act(b,'step.mark',dict(step=ident,index=0,on=True),mentee['id'])
        r=self.act(b,'step.close',dict(step=ident),mentee['id'])['learner']['records'][ident]
        self.assertEqual((r['status'],r['teacherName'][0],r['teacherName'][1]),('done',b['name'],a['name']))
        # 완료 후 체크 변경은 막히고, 완료 취소 뒤에는 다시 된다
        with self.assertRaises(ValueError):self.act(a,'step.mark',dict(step=ident,index=1,on=False),mentee['id'])
        self.act(a,'step.reopen',dict(step=ident),mentee['id'])
        self.act(a,'step.mark',dict(step=ident,index=1,on=False),mentee['id'])
        # 첫날 OJT(교육 내용 대신 체크 목록 17개)도 마지막 칸까지 체크된다
        self.act(a,'step.mark',dict(step='welcome-ojt',index=16,on=True),mentee['id'])
        # 잘못된 입력
        with self.assertRaises(ValueError):self.act(a,'step.mark',dict(step=ident,index=n,on=True),mentee['id'])
        with self.assertRaises(ValueError):self.act(a,'step.mark',dict(step=ident,index=0,on='yes'),mentee['id'])
        # 막혀야 할 때: 본인 기록, 모모스 계정이 아닌 구성원
        with self.assertRaises(PermissionError):self.act(mentee,'step.mark',dict(step=ident,index=0,on=True))
        with self.assertRaises(PermissionError):self.service.update(self.tech,dict(base,data=dict(step=ident,index=0,on=True),requestId=str(uuid.uuid4())))
        # admin 도 '내 교육'을 듣는다(교육 시작이 된다) — 본인 것은 체크 못 한다
        with patch.object(ob,'LMS_ADMIN_SEED',[a['email'].lower()]):
            self.act(a,'config.selfEnrol',{})
            self.assertTrue(self.service.get(a)['enrolled'])
            with self.assertRaises(PermissionError):self.act(a,'step.mark',dict(step=ident,index=0,on=True))
            self.act(b,'step.mark',dict(step=ident,index=0,on=True),a['id'])
            self.assertIn(a['id'],[x['id'] for x in self.service.get(b)['educationSummary']])

    def test_lms_admin_marks_closes_reopens_and_manages_admins(self):
        # 11/02: LMS관리자 = admin 지정·해제와 보낸 의견 보기. 체크·완료는 모든 모모스 직원(본인 것 제외)
        ident='welcome-prep';n=len(ob.STEPS[ident]['checks'])
        # 승인된 첫 출근 5문항 표준화 후에도 동일한 권한·체크·완료 흐름을 검증한다.
        self.assertTrue(ob.STEPS[ident]['checks'][0].startswith('[첫 출근·집결]'))
        self.assertIn('9:00',ob.STEPS[ident]['checks'][0])
        self.assertIn('jaehyun.eddy.lee@momos.co.kr',ob.LMS_ADMIN_SEED)
        a,b=self.other,self.content
        with patch.object(ob,'LMS_ADMIN_SEED',[a['email'].lower()]):
            self.assertTrue(self.service.get(a)['lmsAdmin']);self.assertFalse(self.service.get(b)['lmsAdmin'])
            self.assertNotIn('feedback',self.service.get(b))  # 보낸 의견은 admin 만
            with self.assertRaises(PermissionError):self.act(self.learner,'step.mark',dict(step=ident,index=0,on=True))  # 본인 체크 불가
            r=self.act(a,'step.mark',dict(step=ident,index=0,on=True),self.learner['id'])['learner']['records'][ident]
            self.assertEqual((r['status'],r['teacherName'][0],r['teacherAt'][0]),('practice',a['name'],ob.today()))
            with self.assertRaises(ValueError):self.act(a,'step.close',dict(step=ident),self.learner['id'])  # 다 체크하지 않음
            for i in range(1,n):self.act(b,'step.mark',dict(step=ident,index=i,on=True),self.learner['id'])  # admin 이 아닌 직원이 이어서
            r=self.act(b,'step.close',dict(step=ident),self.learner['id'])['learner']['records'][ident]
            self.assertEqual((r['status'],r['completedByName'],r['teacherName'][0],r['teacherName'][1]),('done',b['name'],a['name'],b['name']))
            with self.assertRaises(ValueError):self.act(a,'step.mark',dict(step=ident,index=0,on=False),self.learner['id'])  # 완료 후 잠금
            with self.assertRaises(PermissionError):self.act(self.learner,'step.reopen',dict(step=ident))  # 본인은 완료 취소 못 함
            r=self.act(a,'step.reopen',dict(step=ident),self.learner['id'])['learner']['records'][ident]
            self.assertEqual(r['status'],'practice');self.assertTrue(all(r['teacher']));self.assertEqual(r['history'][-1]['completedByName'],b['name'])
            # admin 지정·해제
            with self.assertRaises(PermissionError):self.act(b,'lms.admin',dict(email=b['email'],level='admin'))  # admin 만 지정
            with self.assertRaises(ValueError):self.act(a,'lms.admin',dict(email=b['email'],level='mentor'))  # 권한은 admin 하나
            with self.assertRaises(ValueError):self.act(a,'lms.admin',dict(email=a['email'],level=None))  # 기본 admin·본인은 못 바꿈
            c=self.act(a,'lms.admin',dict(email=b['email'].upper(),level='admin'));self.assertIn((b['email'].lower(),'admin'),[(x['email'],x['level']) for x in c['lmsAdmins']])
            self.assertEqual(self.service.get(b)['lmsLevel'],'admin')
            self.act(b,'lms.admin',dict(email=self.trainer['email'],level='admin'));self.assertTrue(self.service.get(self.trainer)['lmsAdmin'])
            self.act(a,'lms.admin',dict(email=b['email'],level=None));self.assertFalse(self.service.get(b)['lmsAdmin'])
            with self.store.connect() as db:  # 예전 'mentor' 지정은 권한 없음으로 본다
                root=projects.Rooms.read(db,ob.ROOT);root['lmsAdmins'].append(dict(email=b['email'].lower(),level='mentor'));projects.Rooms.write(db,ob.ROOT,root)
            self.assertFalse(self.service.get(b)['lmsAdmin'])
            # 보낸 의견
            self.act(self.learner,'feedback.send',dict(step=ident,text='라벨 위치가 헷갈려요'))
            fb=self.service.get(a)['feedback'][0];self.assertEqual((fb['name'],fb['text'],fb['step']),(self.learner['name'],'라벨 위치가 헷갈려요',ident))
            self.assertEqual((fb['menteeName'],fb['mentors']),(self.learner['name'],[a['name'],b['name']]))  # 교육 주인 = 본인, 체크한 사람
            self.act(b,'feedback.send',dict(step=ident,text='5번 문장 확인 필요'),self.learner['id'])  # 다른 사람 교육 화면에서도 보낸다
            fb=self.service.get(a)['feedback'][0];self.assertEqual((fb['name'],fb['menteeName'],fb['text']),(b['name'],self.learner['name'],'5번 문장 확인 필요'))
            with self.assertRaises(PermissionError):self.act(self.tech,'feedback.send',dict(step=ident,text='x'),self.learner['id'])  # 모모스 계정이 아니면 못 보냄

    def test_ticket_seen_dot(self):
        # 11/16 안 본 티켓(빨간 점): 열면 그 사람만 꺼진다. 다른 관리자에겐 그대로, 판이 바뀐 원본 변경 티켓은 다시 켜진다
        a,b=self.other,self.content;ident='welcome-prep'
        with patch.object(ob,'LMS_ADMIN_SEED',[a['email'].lower(),b['email'].lower()]):
            c=self.act(a,'content.request',dict(target=dict(kind='item',id=ident,title='1. 첫 출근 준비'),type='기타',tobe='사진이 흐려요'))
            r=c['contentRequests'][0];self.assertEqual((c['ticketSeen'],c['ticketSeenSince']),({},ob.TICKET_SEEN_SINCE))
            rev=self.service.get(b)['rootRevision']
            c=self.act(b,'notification.ticket',dict(id=r['id']))
            self.assertEqual((c['ticketSeen'],c['rootRevision']),({r['id']:'v1'},rev))  # 판본은 그대로(다른 사람 저장과 부딪치지 않게)
            self.assertEqual(self.service.get(a)['ticketSeen'],{})
            with self.assertRaises(ValueError):self.act(b,'notification.ticket',dict(id='nope'))
            with self.assertRaises(PermissionError):self.act(self.tech,'notification.ticket',dict(id=r['id']))

    def test_content_requests_from_graph(self):
        # 11/03 /v1/graph 콘텐츠 수정 요청: admin 만 보내고 처리 상태를 바꾼다
        a,b=self.other,self.content;ident='welcome-prep'
        with patch.object(ob,'LMS_ADMIN_SEED',[a['email'].lower()]):
            req=dict(target=dict(kind='item',id=ident,title='1. 첫 출근 준비'),type='문구 수정',field='교육 내용 1',asis='옛 문장',tobe='새 문장',note='SOP 5.2 기준')
            with self.assertRaises(PermissionError):self.act(b,'content.request',req)  # admin 이 아니면 못 보냄
            with self.assertRaises(ValueError):self.act(a,'content.request',dict(req,type='화면 바꾸기'))  # 종류 제한
            with self.assertRaises(ValueError):self.act(a,'content.request',dict(req,target=dict(kind='item',id='nope',title='x')))
            c=self.act(a,'content.request',req);r=c['contentRequests'][0]
            self.assertEqual((r['status'],r['tobe'],r['target']['id'],r['name']),('진행중','새 문장',ident,a['name']))
            self.assertEqual(r['no'],'REQ-1');self.assertEqual(self.act(a,'content.request',req)['contentRequests'][0]['no'],'REQ-2')  # 티켓 번호는 차례로
            with self.assertRaises(ValueError):self.act(a,'content.status',dict(id=r['id'],status='반려'))  # 반려는 사유 필요
            with self.assertRaises(ValueError):self.act(a,'content.status',dict(id=r['id'],status='반영됨',commit='xyz'))
            c=self.act(a,'content.status',dict(id=r['id'],status='반영됨',commit='aa54099',note='5번 문장 수정'));r=next(x for x in c['contentRequests'] if x['no']=='REQ-1')
            self.assertEqual(r['assignee'],a['name'])
            self.assertEqual((r['status'],r['commit'],r['reply'],[h['status'] for h in r['history']]),('반영됨','aa54099','5번 문장 수정',['진행중','반영됨']))
            # 11/06 예전 '요청'·'처리 중' 기록은 '진행중'으로 보이고, 예전 이름으로 바꿔도 '진행중'으로 저장된다
            with self.store.connect() as db:
                root=self.service.root(db);root['contentRequests'][-1]['status']='처리 중';projects.Rooms.write(db,ob.ROOT,root)
            self.assertEqual(self.service.get(a)['contentRequests'][0]['status'],'진행중')
            r2=self.service.get(a)['contentRequests'][0];self.assertEqual(r2['no'],'REQ-2')
            self.act(a,'content.status',dict(id=r2['id'],status='요청'))
            self.assertEqual(self.service.get(a)['contentRequests'][0]['status'],'진행중')
            self.assertNotIn('contentRequests',self.service.get(b))
            # 티켓 ↔ 반영 기록(화면에서 고름)
            lid=ob.source_log()[0]['id'];r1=next(x for x in self.service.get(a)['contentRequests'] if x['no']=='REQ-1')
            with self.assertRaises(ValueError):self.act(a,'content.log',dict(id=r1['id'],log='nope',on=True))
            self.assertEqual(next(x for x in self.act(a,'content.log',dict(id=r1['id'],log=lid,on=True))['contentRequests'] if x['no']=='REQ-1')['logs'],[lid])
            self.assertEqual(next(x for x in self.act(a,'content.log',dict(id=r1['id'],log=lid,on=False))['contentRequests'] if x['no']=='REQ-1')['logs'],[])
            # 처리 메모 수정·삭제: 이력의 같은 메모도 지우고 '처리 메모 삭제'만 남긴다
            r1=next(x for x in self.service.get(a)['contentRequests'] if x['no']=='REQ-1')
            with self.assertRaises(PermissionError):self.act(b,'content.reply',dict(id=r1['id'],text=''))
            r1=next(x for x in self.act(a,'content.reply',dict(id=r1['id'],text='고친 메모'))['contentRequests'] if x['no']=='REQ-1')
            self.assertEqual(r1['reply'],'고친 메모');self.assertNotIn('5번 문장 수정',json.dumps(r1['history'],ensure_ascii=False))
            r1=next(x for x in self.act(a,'content.reply',dict(id=r1['id'],text=''))['contentRequests'] if x['no']=='REQ-1')
            self.assertNotIn('reply',r1);self.assertEqual(r1['history'][-1]['edit'],'처리 메모 삭제');self.assertEqual(r1['status'],'반영됨')
            r2=next(x for x in self.service.get(a)['contentRequests'] if x['no']=='REQ-2')
            with self.assertRaises(ValueError):self.act(a,'content.delete',dict(id=r2['id']))  # 반려한 것만 지움
            self.act(a,'content.status',dict(id=r2['id'],status='반려',note='중복'))
            c=self.act(a,'content.delete',dict(id=r2['id']));self.assertEqual([x['no'] for x in c['contentRequests']],['REQ-1'])
            self.assertEqual(self.act(a,'content.request',req)['contentRequests'][0]['no'],'REQ-3')  # 번호는 다시 쓰지 않음
            # 보낸 의견: admin 댓글·티켓 연결
            self.act(self.learner,'feedback.send',dict(step=ident,text='라벨 위치가 헷갈려요'))
            fid=self.service.get(a)['feedback'][0]['id']
            with self.assertRaises(PermissionError):self.act(b,'feedback.comment',dict(id=fid,text='확인할게요'))
            c=self.act(a,'feedback.comment',dict(id=fid,text='REQ-1 로 반영 중이에요'));f=c['feedback'][0]
            self.assertEqual((f['comments'][0]['text'],f['comments'][0]['name']),('REQ-1 로 반영 중이에요',a['name']))
            with self.assertRaises(ValueError):self.act(a,'feedback.link',dict(id=fid,ticket='REQ-99',on=True))
            self.assertEqual(self.act(a,'feedback.link',dict(id=fid,ticket='REQ-1',on=True))['feedback'][0]['tickets'],['REQ-1'])
            self.assertEqual(self.act(a,'feedback.link',dict(id=fid,ticket='REQ-1',on=False))['feedback'][0]['tickets'],[])

    def test_old_check_records_are_reset_once_for_trainer_checks(self):
        ident='welcome-prep'
        with self.store.connect() as db:
            key=projects.Rooms.read(db,ob.ROOT)['learners'][self.learner['id']]['key'];l=projects.Rooms.read(db,key)
            for k,r in l['records'].items():r.pop('checkBasis',None)
            l['records'][ident].update(status='practice',self=[True]*7);l['records']['welcome-orientation'].update(status='done',done='2026-10-20',self=[True]*8)
            projects.Rooms.write(db,key,l)
        rec=self.service.get(self.learner)['learner']['records']
        self.assertEqual(rec[ident]['status'],'ready');self.assertFalse(any(rec[ident]['self']) or any(rec[ident]['teacher']))
        self.assertEqual(rec['welcome-orientation']['status'],'done');self.assertTrue(all(rec['welcome-orientation']['teacher']))
        self.act(self.trainer,'step.mark',dict(step=ident,index=0,on=True),self.learner['id'])  # 배정된 교육자도 체크할 수 있다(예전 배정)
        self.assertTrue(self.service.get(self.learner)['learner']['records'][ident]['teacher'][0])  # 한 번만 비우고 이후 체크는 남는다

    def test_works_directory_pages_filters_and_searches(self):
        import works_auth
        pages={'':dict(users=[dict(userId='a1',email='Kim@momos.co.kr',userName=dict(lastName='김',firstName='모모'),organizations=[dict(primary=True,orgUnits=[dict(primary=True,orgUnitName='바리스타팀',positionName='매니저')])]),
                             dict(userId='a2',email='gone@momos.co.kr',userName=dict(lastName='박',firstName='퇴사'),isDeleted=True)],responseMetaData=dict(nextCursor='p2')),
               'p2':dict(users=[dict(userId='a3',email='lee@momos.co.kr',userName=dict(lastName='이',firstName='재현')),dict(userId='a4',email='out@other.com',userName=dict(lastName='최',firstName='외부'))],responseMetaData={})}
        calls=[]
        def fake(url,token):
            calls.append(token);from urllib.parse import urlsplit,parse_qs
            return pages[(parse_qs(urlsplit(url).query).get('cursor') or [''])[0]]
        old=(works_auth._get_json,dict(works_auth._TOKENS),dict(works_auth._DIRECTORY))
        try:
            works_auth._get_json=fake;works_auth._TOKENS.clear();works_auth._DIRECTORY.clear()
            with patch.dict(__import__('os').environ,{'WORKS_CLIENT_ID':'x','WORKS_CLIENT_SECRET':'y','WORKS_DOMAIN':'momos.co.kr'}):
                with self.assertRaises(works_auth.DirectoryUnavailable):works_auth.directory('u1')  # 토큰 없음 → 다시 로그인 안내
                works_auth.remember_token('u1',dict(access_token='tok',expires_in=3600))
                people=works_auth.directory('u1')
                self.assertEqual([(m['name'],m['email'],m['org']) for m in people],[('김모모','kim@momos.co.kr','바리스타팀 · 매니저'),('이재현','lee@momos.co.kr','')])
                works_auth.directory('u1');self.assertEqual(len(calls),2)  # 10분 캐시
                self.assertEqual([m['id'] for m in works_auth.search(people,'매니저')],['a1'])
                self.assertEqual([m['id'] for m in works_auth.search(people,'',exclude_email='lee@momos.co.kr')],['a1'])
                from urllib.error import HTTPError
                def denied(url,token):raise HTTPError(url,403,'Forbidden',{},None)
                works_auth._get_json=denied;works_auth._DIRECTORY.clear()
                with self.assertRaises(works_auth.DirectoryUnavailable) as e:works_auth.directory('u1')
                self.assertIn('directory.read',str(e.exception));self.assertIn('u1',works_auth._TOKENS)  # 권한 없음(403)은 토큰을 지우지 않는다
        finally:
            works_auth._get_json=old[0];works_auth._TOKENS.clear();works_auth._TOKENS.update(old[1]);works_auth._DIRECTORY.clear();works_auth._DIRECTORY.update(old[2])

    def test_records_saved_before_new_sessions_still_load(self):
        # 배포 전에 저장된 기록(새 세션 칸 없음)도 교육생·담당자 화면과 요약에서 그대로 읽혀야 한다.
        self.enrol(self.learner);self.service.get(self.learner)
        new=[k for k,s in ob.STEPS.items() if str(s.get('unit','')).startswith('curriculum-')];self.assertTrue(new)
        with self.store.connect() as db:
            key=projects.Rooms.read(db,ob.ROOT)['learners'][self.learner['id']]['key'];l=projects.Rooms.read(db,key)
            for k in new:l['records'].pop(k,None);l['planDates'].pop(k,None)
            projects.Rooms.write(db,key,l)
        for u,target in ((self.learner,None),(self.admin,None),(self.admin,self.learner['id']),(self.trainer,self.learner['id'])):
            c=self.service.get(u,target) if target else self.service.get(u)
            self.assertTrue(c['roster'])
        c=self.service.get(self.learner);self.assertTrue(set(new)<=set(c['learner']['records']))

    def test_calendar_end_of_month_and_course_preservation(self):
        self.assertEqual(ob.month('2026-08-31',6),'2027-02-28')
        self.assertEqual(len(ob.branch_steps('oncheon')),136)  # 내 고객 만들기만 현재 배정에서 제외; 과거 기록 보존.
        before=self.erp_snapshot();self.service.get(self.learner)
        self.assertEqual(self.erp_snapshot(),before)


    def test_onboarding_access_override_enforced_and_history_preserved(self):
        before=self.service.get(self.learner)['learner']
        with self.assertRaises(PermissionError):
            self.act(self.learner,'config.access',dict(user=self.other['id'],allowed=False,reason='권한 없음'))
        self.act(self.admin,'config.access',dict(user=self.learner['id'],allowed=False,reason='교육 접근 보류'))
        with self.assertRaises(PermissionError):self.service.get(self.learner)
        with self.assertRaises(PermissionError):self.service.upload_asset(self.learner,dict(requestId=str(uuid.uuid4()),name='test.txt',contentBase64='dGVzdA=='))
        self.assertEqual(self.service.get(self.admin,self.learner['id'])['learner'],before)
        self.act(self.admin,'config.access',dict(user=self.learner['id'],allowed=True,reason='접근 재개'))
        self.assertEqual(self.service.get(self.learner)['learner'],before)
        with self.assertRaises(ValueError):self.act(self.admin,'config.access',dict(user=self.admin['id'],allowed=False,reason='관리자 차단'))
        self.assertEqual(self.erp_snapshot(),self.erp_before)

    def test_role_overview_uses_only_visible_learner_records(self):
        u=self.add('별도 교육생');trainer2=self.add('별도 교육자')
        self.act(self.admin,'config.enrol',dict(learner=u['id'],trainer=trainer2['id'],assessor=trainer2['id'],join=ob.today()))
        everyone={self.learner['id'],u['id']}  # 11/02: 교육을 시작한 모든 사람이 부서별 표에 보인다
        self.assertEqual({r['id'] for r in self.service.get(self.trainer)['educationSummary']},everyone)
        self.assertEqual({r['id'] for r in self.service.get(self.learner)['educationSummary']},everyone)
        c=self.service.get(self.admin)
        self.assertEqual(len(c['educationSummary']),2)
        self.assertFalse(c['workspaceRoles']['learner']);self.assertTrue(c['workspaceRoles']['admin'])
        self.assertTrue(self.service.get(self.trainer)['workspaceRoles']['trainer'])

    def test_system_review_guards_resolution_and_persists_images_and_history(self):
        review=ob.SYSTEM_REVIEWS[0]['id']
        learner_view=self.service.get(self.learner)
        self.assertEqual(learner_view['systemReviews'],[])
        self.assertEqual(len(learner_view['lessonReviewNotes']),3)
        for note in learner_view['lessonReviewNotes']:
            self.assertTrue(set(note.get('relatedSteps',[note['step']])).issubset(ob.STEPS))
            self.assertFalse({'image','comment','source','attachments','history','status'} & set(note))
        self.assertTrue(self.service.get(self.trainer)['reviewAccess'])
        d=dict(id=review,status='working',comment='매장 기준 확인 중',source='',attachments=[])
        with self.assertRaises(PermissionError):self.act(self.trainer,'system.review',d)
        with self.assertRaises(ValueError):self.act(self.admin,'system.review',dict(d,status='resolved'))
        self.act(self.admin,'config.support',dict(technical=[self.tech['id']],content=[self.content['id']]))
        with self.assertRaises(PermissionError):self.act(self.tech,'system.review',d)
        asset=self.service.upload_asset(self.content,dict(requestId=str(uuid.uuid4()),name='evidence.txt',contentBase64='dGVzdA=='))['asset']
        review_before=self.erp_snapshot()
        c=self.act(self.content,'system.review',dict(d,attachments=[asset['id']]))
        r=next(r for r in c['systemReviews'] if r['id']==review)
        self.assertEqual(r['status'],'working');self.assertEqual(len(r['history']),1)
        self.service.get_asset(self.trainer,asset['id'])
        with self.assertRaises(PermissionError):self.service.get_asset(self.learner,asset['id'])
        c=self.act(self.admin,'system.review',dict(d,status='resolved',source='W:/검증용 기준 v1 · 테스트',attachments=[asset['id']]))
        r=next(r for r in ob.Service(self.store).get(self.admin)['systemReviews'] if r['id']==review)
        self.assertEqual(len(r['history']),2);self.assertEqual(r['status'],'resolved')
        self.assertEqual(r['attachments'],[asset['id']])
        learner_view=self.service.get(self.learner)
        self.assertNotIn('W:/검증용 기준',json.dumps(learner_view['lessonReviewNotes'],ensure_ascii=False))
        self.assertEqual(learner_view['systemReviews'],[])
        self.assertIn(review,[n['id'] for n in learner_view['lessonReviewNotes']], '자료 확인만으로 교재 반영 완료가 되지 않음')
        with self.assertRaises(ValueError):self.act(self.admin,'system.review',dict(d,status='applied'))
        with self.assertRaises(PermissionError):self.act(self.trainer,'system.review',dict(d,status='applied',source='검증용 반영 판본'))
        c=self.act(self.content,'system.review',dict(d,status='applied',comment='격리 교재 반영 확인',source='검증용 교재 반영 v2',attachments=[asset['id']]))
        r=next(r for r in ob.Service(self.store).get(self.admin)['systemReviews'] if r['id']==review)
        self.assertEqual(r['status'],'applied');self.assertEqual(len(r['history']),3)
        self.assertEqual(r['history'][-1]['actor'],self.content['name'])
        self.assertTrue(r['history'][-1]['at']);self.assertEqual(r['attachments'],[asset['id']])
        learner_view=self.service.get(self.learner)
        self.assertNotIn(review,[n['id'] for n in learner_view['lessonReviewNotes']])
        self.assertEqual(learner_view['systemReviews'],[])
        c=self.act(self.admin,'system.review',dict(d,comment='재검토 사유 · 격리 시험',attachments=[asset['id']]))
        r=next(r for r in c['systemReviews'] if r['id']==review)
        self.assertEqual(r['status'],'working');self.assertEqual(len(r['history']),4)
        self.assertEqual(r['history'][-2]['status'],'applied')
        self.assertIn(review,[n['id'] for n in self.service.get(self.learner)['lessonReviewNotes']])
        self.assertEqual(self.erp_snapshot(),review_before)


    def test_home_projection_matches_full_records_for_four_branch_legacy_history(self):
        people = [self.learner]
        for branch in ('marine', 'yeongdo', 'domoheon'):
            person = self.add(branch); self.enrol(person); people.append(person)
        sentinel = 'PRIVATE-HISTORY-AND-ANSWERS-' * 4000
        with self.store.connect() as db:
            root = self.service.root(db)
            for branch, person, ident in zip(('oncheon', 'marine', 'yeongdo', 'domoheon'), people,
                    ('welcome-prep', 'marine-welcome-hygiene', 'yeongdo-welcome-hygiene', 'domoheon-welcome-hygiene')):
                root.setdefault('profiles', {})[person['id']] = dict(branch=branch, role='learner')
                key = root['learners'][person['id']]['key']
                doc = ob.fit(projects.Rooms.read(db, key))
                r = doc['records'][ident]
                move = ob._check_moves(ident)[-1]
                r.update(status='done', teacher=[True] * move[1], teacherBy=[self.trainer['id']] * move[1],
                         teacherName=['기존 확인자'] * move[1], teacherBranch=[branch] * move[1],
                         completedBy=self.trainer['id'], completedBranch=branch, done=ob.today(), feedback='보존된 재확인',
                         history=[dict(archived='2026-01-01', proof=sentinel)], unknownEvidence=sentinel)
                r['kpMoves'] = [m for m in r.get('kpMoves', []) if m != move[0]]
                doc['planHistory'] = [dict(proof=sentinel)]
                doc['events'] = [dict(text='교육 배정·담당·입사일 확인', at='2026-01-01T00:00:00', date='2026-01-01'),
                                 dict(text='교육 배정·담당·입사일 확인', at='2026-02-01T00:00:00', date='2026-02-01', proof=sentinel),
                                 dict(text='다른 이벤트', proof=sentinel)]
                doc['tests']['espresso'].update(planHistory=[dict(proof=sentinel)],
                    attempts=[dict(result='retry', date='2026-02-01', attempt=1, proof=sentinel)])
                doc['exam'] = dict(status='submitted', attempt=2, submitted='2026-02-01', questions=[dict(answer=sentinel)],
                    results={'essay': dict(status='pending', reviewerId=self.trainer['id'], at='2026-02-01', date='2026-02-01', answer=sentinel)})
                projects.Rooms.write(db, key, doc)
            projects.Rooms.write(db, ob.ROOT, root)
            before = [tuple(r) for r in db.execute('SELECT id,body FROM metadata ORDER BY id')]

        def full_rows(db, keys):
            for key in list(keys):
                yield key, projects.Rooms.read(db, key)
        with mock.patch.object(projects.Rooms, 'iter_home_rows', side_effect=full_rows):
            reference = self.service.get(self.trainer, screen='home')
        original = projects.Rooms.iter_home_rows
        projected_payloads = []
        def projected_rows(db, keys):
            for key, doc in original(db, keys):
                projected_payloads.append(json.dumps(doc, ensure_ascii=False))
                yield key, doc
        with mock.patch.object(ob, '_FITTED', OrderedDict()), \
             mock.patch.object(projects.Rooms, 'iter_home_rows', side_effect=projected_rows), \
             mock.patch.object(ob, 'fitted_many', side_effect=AssertionError('홈 전체 기록 캐시 적재 금지')):
            home = self.service.get(self.trainer, screen='home')
            self.assertEqual(ob._FITTED, {})
        self.assertEqual(home, reference)
        self.assertEqual(len(projected_payloads), 4)
        for payload in projected_payloads:
            self.assertNotIn('PRIVATE-HISTORY-AND-ANSWERS-', payload)
            self.assertNotIn('planHistory', payload)
            self.assertNotIn('questions', payload)
        with self.store.connect() as db:
            self.assertEqual(before, [tuple(r) for r in db.execute('SELECT id,body FROM metadata ORDER BY id')])

    def test_home_reads_only_target_in_full_and_keeps_all_history_fields(self):
        self.enrol(self.other)
        with self.store.connect() as db:
            root = self.service.root(db)
            target_key = root['learners'][self.learner['id']]['key']
            doc = projects.Rooms.read(db, target_key)
            doc['planHistory'] = [dict(proof='unchanged')]
            doc['events'].append(dict(proof='unchanged'))
            doc['records']['welcome-prep']['history'] = [dict(proof='unchanged')]
            projects.Rooms.write(db, target_key, doc)
            before = [tuple(r) for r in db.execute('SELECT id,body FROM metadata ORDER BY id')]
        with mock.patch.object(ob, '_FITTED', OrderedDict()), mock.patch.object(ob, 'fitted_many', wraps=ob.fitted_many) as batches:
            got = self.service.get(self.trainer, self.learner['id'], screen='home')
            self.assertEqual([call.args[1] for call in batches.call_args_list], [[target_key]])
            self.assertEqual(list(ob._FITTED), [target_key])
        self.assertEqual(got['learner']['planHistory'], doc['planHistory'])
        self.assertEqual(got['learner']['events'], doc['events'])
        self.assertEqual(got['learner']['records']['welcome-prep']['history'], doc['records']['welcome-prep']['history'])
        with self.store.connect() as db:
            self.assertEqual(before, [tuple(r) for r in db.execute('SELECT id,body FROM metadata ORDER BY id')])

    def test_home_storage_streams_small_batches_and_closes_cursor_without_closing_connection(self):
        with self.store.connect() as db:
            keys = list(range(900001, 900021))
            for key in keys:
                projects.Rooms.write(db, key, dict(join='2026-01-01', records={}, planDates={}, tests={}, exam=None, events=[], planHistory=['private']))
            cursors = []
            class Cursor:
                def __init__(self, raw): self.raw, self.closed = raw, False
                def __iter__(self): return iter(self.raw)
                def close(self): self.closed = True; self.raw.close()
            class DB:
                def execute(self, sql, params):
                    self_outer.assertLessEqual(len(params), 16)
                    cursor = Cursor(db.execute(sql, params)); cursors.append(cursor); return cursor
            self_outer = self
            rows = projects.Rooms.iter_home_rows(DB(), keys)
            self.assertIn(next(rows)[0], keys)
            rows.close()
            self.assertTrue(cursors[0].closed)
            self.assertEqual(len(list(projects.Rooms.iter_home_rows(DB(), keys))), 20)
            self.assertTrue(all(c.closed for c in cursors))
            self.assertEqual(db.execute('SELECT 1').fetchone()[0], 1)


class FittedCacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = mock.patch.multiple(ob, _FITTED=OrderedDict(), _FITTED_INFLIGHT={}, _FITTED_MAX_ITEMS=2, _FITTED_TTL=10)
        self.cache.start(); self.addCleanup(self.cache.stop)
        self.record = ob.fit(ob.blank('2026-01-01'))
        self.record['planHistory'] = [dict(proof='saved schedule')]
        self.record['events'] = [dict(proof='saved event')]
        self.record['records']['welcome-prep']['history'] = [dict(proof='saved completion')]

    def load(self, db, keys):
        return {k: copy.deepcopy(self.record) for k in keys}

    def test_lru_eviction_ttl_and_batches_larger_than_cache_preserve_records(self):
        clock = [1]
        with mock.patch.object(ob.time, 'monotonic', side_effect=lambda: clock[0]), \
             mock.patch.object(projects.Rooms, 'stamps', side_effect=lambda db, keys: {k:'v1' for k in keys}), \
             mock.patch.object(projects.Rooms, 'read_many', side_effect=self.load) as read:
            first = ob.fitted_many(None, [1, 2])
            ob.fitted_many(None, [1]); ob.fitted_many(None, [3])
            self.assertEqual(list(ob._FITTED), [1, 3]); self.assertEqual(read.call_count, 2)
            clock[0] = 12
            latest = ob.fitted_many(None, [1])
            self.assertEqual(read.call_count, 3); self.assertIsNot(latest[1], first[1])
            batch = ob.fitted_many(None, [1, 2, 3, 4])
            self.assertEqual(set(batch), {1, 2, 3, 4}); self.assertLessEqual(len(ob._FITTED), 2)
            for doc in batch.values(): self.assertEqual(doc, self.record)

    def test_same_record_concurrent_misses_share_one_load_and_fit(self):
        barrier, entered, release = threading.Barrier(4), threading.Event(), threading.Event()
        def stamps(db, keys): barrier.wait(5); return {k:'v1' for k in keys}
        def load(db, keys): entered.set(); self.assertTrue(release.wait(5)); return self.load(db, keys)
        with mock.patch.object(projects.Rooms, 'stamps', side_effect=stamps), \
             mock.patch.object(projects.Rooms, 'read_many', side_effect=load) as read, \
             mock.patch.object(ob, 'fit', wraps=ob.fit) as fit:
            with ThreadPoolExecutor(max_workers=4) as pool:
                jobs = [pool.submit(ob.fitted_many, None, [1]) for _ in range(4)]
                try: self.assertTrue(entered.wait(5))
                finally: release.set()
                values = [job.result(5)[1] for job in jobs]
            self.assertEqual(read.call_count, 1); self.assertEqual(fit.call_count, 1)
            self.assertTrue(all(v is values[0] for v in values)); self.assertEqual(values[0], self.record)
            self.assertFalse(ob._FITTED_INFLIGHT)

    def test_failed_shared_load_releases_waiters_and_can_retry(self):
        barrier, release = threading.Barrier(3), threading.Event()
        def stamps(db, keys): barrier.wait(5); return {k:'v1' for k in keys}
        def fail(db, keys): release.wait(5); raise OSError('temporary DB failure')
        with mock.patch.object(projects.Rooms, 'stamps', side_effect=stamps), \
             mock.patch.object(projects.Rooms, 'read_many', side_effect=fail) as read:
            with ThreadPoolExecutor(max_workers=3) as pool:
                jobs = [pool.submit(ob.fitted_many, None, [1]) for _ in range(3)]
                release.set()
                for job in jobs:
                    with self.assertRaises(OSError): job.result(5)
            self.assertFalse(ob._FITTED_INFLIGHT); self.assertFalse(ob._FITTED)
        with mock.patch.object(projects.Rooms, 'stamps', return_value={1:'v1'}), mock.patch.object(projects.Rooms, 'read_many', side_effect=self.load):
            self.assertEqual(ob.fitted_many(None, [1])[1], self.record)

    def test_overlapping_batches_do_not_deadlock_or_lose_evicted_flight_results(self):
        barrier, first = threading.Barrier(2), threading.Event()
        counts = Counter()
        def load(db, keys):
            keys = list(keys); counts.update(keys)
            if 1 in keys: first.set()
            barrier.wait(5)
            return self.load(db, keys)
        with mock.patch.object(ob, '_FITTED_MAX_ITEMS', 1), \
             mock.patch.object(projects.Rooms, 'stamps', side_effect=lambda db, keys: {k:'v1' for k in keys}), \
             mock.patch.object(projects.Rooms, 'read_many', side_effect=load):
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(ob.fitted_many, None, [1, 2]); self.assertTrue(first.wait(5))
                b = pool.submit(ob.fitted_many, None, [2, 3])
                self.assertEqual(set(a.result(5)), {1, 2}); self.assertEqual(set(b.result(5)), {2, 3})
            self.assertEqual(counts, {1:1, 2:1, 3:1}); self.assertLessEqual(len(ob._FITTED), 1)

    def test_changed_stamp_during_flight_reloads_without_serving_old_record(self):
        version, entered, new_waiter, release = ['old'], threading.Event(), threading.Event(), threading.Event()
        def stamps(db, keys):
            if version[0] == 'new': new_waiter.set()
            return {k:version[0] for k in keys}
        def load(db, keys):
            value = version[0]
            if value == 'old': entered.set(); self.assertTrue(release.wait(5))
            docs = self.load(db, keys)
            for doc in docs.values(): doc['generation'] = value
            return docs
        with mock.patch.object(projects.Rooms, 'stamps', side_effect=stamps), mock.patch.object(projects.Rooms, 'read_many', side_effect=load) as read:
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(ob.fitted_many, None, [1]); self.assertTrue(entered.wait(5))
                version[0] = 'new'; b = pool.submit(ob.fitted_many, None, [1])
                try: self.assertTrue(new_waiter.wait(5))
                finally: release.set()
                self.assertEqual(a.result(5)[1]['generation'], 'old')
                self.assertEqual(b.result(5)[1]['generation'], 'new')
            self.assertEqual(read.call_count, 2); self.assertEqual(ob._FITTED[1][0], 'new')

    def test_missing_stamps_and_disabled_cache_do_not_retain_records(self):
        with mock.patch.object(projects.Rooms, 'stamps', return_value={1:None}), mock.patch.object(projects.Rooms, 'read_many', side_effect=self.load) as read:
            ob.fitted_many(None, [1]); ob.fitted_many(None, [1])
            self.assertEqual(read.call_count, 2); self.assertFalse(ob._FITTED)
        with mock.patch.object(ob, '_FITTED_MAX_ITEMS', 0), mock.patch.object(projects.Rooms, 'stamps', return_value={1:'v1'}), mock.patch.object(projects.Rooms, 'read_many', side_effect=self.load):
            self.assertEqual(ob.fitted_many(None, [1])[1], self.record); self.assertFalse(ob._FITTED)
        with patch.dict(os.environ, {'CACHE_TEST':'invalid'}): self.assertEqual(ob._cache_limit('CACHE_TEST',32,256),32)
        with patch.dict(os.environ, {'CACHE_TEST':'9999'}): self.assertEqual(ob._cache_limit('CACHE_TEST',32,256),256)


class NewDailyCleaningTests(unittest.TestCase):
    def test_new_cleaning_starts_unchecked_without_changing_existing_completion_evidence(self):
        ident = 'black-eagle-daily'
        learner = ob.blank('2026-11-01')
        ob.fit(learner)  # 기존 기록 이관은 먼저 마친 상태로 검증한다.
        learner['records'].pop(ident)
        learner['planDates'].pop(ident)
        for record in learner['records'].values():
            record.update(status='done', teacher=[True] * len(record['teacher']), done='2026-11-24',
                          completedBy='former-trainer', completedByName='이전 교육자',
                          history=[{'event': '기존 완료 이력'}])
            record['teacherBy'] = ['former-trainer'] * len(record['teacher'])
            record['teacherAt'] = ['2026-11-24T09:00:00+09:00'] * len(record['teacher'])
        previous_records = copy.deepcopy(learner['records'])
        previous_plans = copy.deepcopy(learner['planDates'])
        ob.fit(learner)
        self.assertEqual({k: v for k, v in learner['records'].items() if k != ident}, previous_records)
        self.assertEqual({k: v for k, v in learner['planDates'].items() if k != ident}, previous_plans)
        new = learner['records'][ident]
        self.assertEqual(new['status'], 'ready')
        self.assertEqual(new['teacher'], [False] * 8)
        self.assertEqual(new['self'], [False] * 8)
        self.assertEqual(new['teacherAt'], [None] * 8)
        self.assertIsNone(new['done'])
        self.assertEqual(new['history'], [])
        once = copy.deepcopy(learner)
        self.assertEqual(ob.fit(learner), once)


if __name__=='__main__':unittest.main(verbosity=2)
