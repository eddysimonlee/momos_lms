"""Account routes the LMS keeps, exercised over HTTP with isolated fixtures only."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

import server

PASSWORD = 'TestOnlyPassword1!'


class AccountRouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = server.Store(Path(self.tmp.name) / 'data')
        self.httpd = server.make_server(self.store, 0)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.auth = self.httpd.access
        self.admin = self.auth.create(dict(name='고성운', email='admin@example.test', password=PASSWORD), setup=True)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def req(self, method, path, value=None, cookie=None, csrf=None, origin=True):
        headers = {}
        if origin:
            headers['Origin'] = 'http://127.0.0.1:%d' % self.httpd.server_port
        if cookie:
            headers['Cookie'] = 'erp_session=' + cookie
        if csrf:
            headers['X-CSRF-Token'] = csrf
        body = None
        if value is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(value).encode()
        conn = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=10)
        try:
            conn.request(method, path, body, headers)
            r = conn.getresponse()
            raw = r.read()
            return r.status, dict(r.getheaders()), json.loads(raw) if raw and r.getheader('Content-Type', '').startswith('application/json') else raw
        finally:
            conn.close()

    def login(self, email, password=PASSWORD):
        code, headers, body = self.req('POST', '/api/auth/login', dict(email=email, password=password))
        self.assertEqual(code, 200)
        cookie = headers['Set-Cookie'].split(';')[0].split('=', 1)[1]
        return cookie, body['csrfToken']

    def test_health_and_static_are_public_but_apis_are_not(self):
        code, _, body = self.req('GET', '/api/health')
        self.assertEqual((code, body['application']), (200, 'momos-lms'))
        self.assertEqual(self.req('GET', '/styles.css')[0], 200)
        self.assertEqual(self.req('GET', '/api/auth/users')[0], 401)
        self.assertEqual(self.req('GET', '/server.py')[0], 404)

    def test_catalog_is_authenticated_cached_and_preserves_all_search_and_course_metadata(self):
        import copy
        self.assertEqual(self.req('GET', '/v1_content.json?view=catalog')[0], 401)
        cookie, _ = self.login('admin@example.test')
        code, headers, catalog = self.req('GET', '/v1_content.json?view=catalog', cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIn('ETag', headers); self.assertIn('Server-Timing', headers)
        _, _, full = self.req('GET', '/v1_content.json', cookie=cookie)
        original = copy.deepcopy(full)
        self.assertTrue(catalog.pop('catalog'))
        for course in [original, *original.get('branches', {}).values()]:
            for field in ('documents', 'sections', 'photos'): course[field] = {}
        self.assertEqual(catalog, original)
        self.assertLess(len(json.dumps(catalog)), len(json.dumps(full)) * .5)
        conn = http.client.HTTPConnection('127.0.0.1', self.httpd.server_port, timeout=10)
        try:
            conn.request('GET', '/v1_content.json?view=catalog', headers={'Cookie': 'erp_session=' + cookie, 'If-None-Match': headers['ETag']})
            response = conn.getresponse(); self.assertEqual(response.status, 304); self.assertEqual(response.read(), b'')
        finally: conn.close()

    def test_image_variants_and_zoom_require_login_even_when_cached(self):
        content=server.v1_content()
        photo=next(p for p in content['photos'].values() if p.get('variants') and p.get('zoom'))
        paths=['/'+photo['src'],'/'+photo['variants'][0]['src'],'/'+photo['zoom']['src']]
        cookie,csrf=self.login('admin@example.test')
        for path in paths:
            self.assertEqual(self.req('GET',path)[0],401)
            code,headers,body=self.req('GET',path,cookie=cookie)
            self.assertEqual(code,200);self.assertEqual(headers['Content-Type'],'image/webp')
            self.assertEqual(body[:4],b'RIFF');self.assertEqual(body[8:12],b'WEBP')
            self.assertEqual(headers['Cache-Control'],'private, no-cache')
            conn=http.client.HTTPConnection('127.0.0.1',self.httpd.server_port,timeout=10)
            try:
                conn.request('GET',path,headers={'Cookie':'erp_session='+cookie,'If-None-Match':headers['ETag']})
                r=conn.getresponse();self.assertEqual(r.status,304);self.assertEqual(r.read(),b'')
            finally:conn.close()
        self.assertEqual(self.req('POST','/api/auth/logout',{},cookie=cookie,csrf=csrf)[0],200)
        self.assertEqual(self.req('GET',paths[-1],cookie=cookie)[0],401)
        self.assertEqual(self.req('GET','/v1_photos/../server.py',cookie=cookie)[0],404)

    def test_scoped_http_reads_validate_permission_and_expose_numeric_phase_timings(self):
        cookie, _ = self.login('admin@example.test')
        for screen in ('home', 'learner', 'opinions'):
            code, headers, body = self.req('GET', '/api/onboarding?view=' + screen, cookie=cookie)
            self.assertEqual(code, 200, body)
            self.assertEqual(body['screen'], screen)
            self.assertNotIn('sourceLog', body)
            self.assertIn('auth;dur=', headers['Server-Timing'])
            self.assertIn('onboarding;dur=', headers['Server-Timing'])
            self.assertNotIn(self.admin['id'], headers['Server-Timing'])
        self.assertEqual(self.req('GET', '/api/onboarding?view=admin', cookie=cookie)[0], 403)
        self.assertEqual(self.req('GET', '/api/onboarding?view=unknown', cookie=cookie)[0], 400)
        self.assertEqual(self.req('GET', '/api/onboarding?view=learner')[0], 401)

    def test_login_logout_and_wrong_password(self):
        self.assertEqual(self.req('POST', '/api/auth/login', dict(email='admin@example.test', password='wrong'))[0], 401)
        cookie, csrf = self.login('admin@example.test')
        code, _, body = self.req('GET', '/api/auth/status', cookie=cookie)
        self.assertEqual((code, body['user']['name']), (200, '고성운'))
        self.assertEqual(self.req('POST', '/api/auth/logout', {}, cookie=cookie)[0], 403)
        code, headers, _ = self.req('POST', '/api/auth/logout', {}, cookie=cookie, csrf=csrf)
        self.assertEqual(code, 200)
        self.assertIn('Max-Age=0', headers['Set-Cookie'])
        self.assertIsNone(self.req('GET', '/api/auth/status', cookie=cookie)[2]['user'])

    def test_signup_waits_for_admin_approval(self):
        code, _, body = self.req('POST', '/api/auth/signup', dict(name='신규 직원', email='new@example.test', password=PASSWORD, company='momos'))
        self.assertEqual((code, body['status']), (201, 'pending'))
        self.assertEqual(self.req('POST', '/api/auth/signup', dict(name='권한 지정', email='x@example.test', password=PASSWORD, role='admin'))[0], 403)
        self.assertEqual(self.req('POST', '/api/auth/login', dict(email='new@example.test', password=PASSWORD))[0], 401)
        cookie, csrf = self.login('admin@example.test')
        code, _, body = self.req('GET', '/api/auth/users', cookie=cookie)
        self.assertEqual(code, 200)
        pending = next(u for u in body['users'] if u['email'] == 'new@example.test')
        self.assertEqual(pending['status'], 'pending')
        code, _, _ = self.req('POST', '/api/auth/users/' + pending['id'], dict(status='active', role='member'), cookie=cookie, csrf=csrf)
        self.assertEqual(code, 200)
        self.login('new@example.test')

    def test_member_cannot_list_users_or_issue_reset_links(self):
        member = self.auth.create(dict(name='일반 직원', email='member@example.test', password=PASSWORD, company='momos'))
        self.auth.update_user(self.admin, member['id'], dict(status='active', role='member'))
        cookie, csrf = self.login('member@example.test')
        self.assertEqual(self.req('GET', '/api/auth/users', cookie=cookie)[0], 403)
        self.assertEqual(self.req('POST', '/api/auth/reset-link', dict(email='admin@example.test', identityConfirmed=True), cookie=cookie, csrf=csrf)[0], 403)

    def test_invitation_link_creates_active_account_once(self):
        cookie, csrf = self.login('admin@example.test')
        code, _, body = self.req('POST', '/api/auth/invitations', dict(name='초대 직원', email='invite@example.test', company='momos', role='member', sendEmail=False), cookie=cookie, csrf=csrf)
        self.assertEqual(code, 201)
        token = body['link'].split('#invite=')[1]
        accept = dict(token=token, email='invite@example.test', password=PASSWORD)
        code, _, body = self.req('POST', '/api/auth/accept-invite', accept)
        self.assertEqual(code, 201)
        self.assertEqual(self.req('POST', '/api/auth/accept-invite', accept)[0], 400)
        self.login('invite@example.test')

    def test_cross_origin_mutation_is_refused(self):
        self.assertEqual(self.req('POST', '/api/auth/login', dict(email='admin@example.test', password=PASSWORD), origin=False)[0], 403)


if __name__ == '__main__':
    unittest.main()


class DevAccountTests(unittest.TestCase):
    """The local account switcher: only seed accounts, only on a local sqlite store."""
    setUp, tearDown, req = AccountRouteTests.setUp, AccountRouteTests.tearDown, AccountRouteTests.req

    def test_switcher_lists_and_switches_local_test_accounts_only(self):
        self.assertEqual(self.req('GET', '/api/dev/accounts')[2]['accounts'], [])
        trial = self.auth.create(dict(name='체험 교육생', email='learner@local.test', password=PASSWORD, company='momos'))
        with self.store.connect() as db:
            db.execute("UPDATE access_users SET status='active' WHERE id=?", (trial['id'],))
        code, _, body = self.req('GET', '/api/dev/accounts')
        self.assertEqual(code, 200)
        self.assertEqual([a['email'] for a in body['accounts']], ['learner@local.test'])
        self.assertIsNone(body['current'])
        code, headers, body = self.req('POST', '/api/dev/accounts?id=' + trial['id'], {})
        self.assertEqual((code, body['user']['email']), (200, 'learner@local.test'))
        cookie = headers['Set-Cookie'].split(';')[0].split('=', 1)[1]
        self.assertEqual(self.req('GET', '/api/dev/accounts', cookie=cookie)[2]['current'], trial['id'])
        self.assertEqual(self.req('POST', '/api/dev/accounts?id=' + self.admin['id'], {}, cookie=cookie)[0], 404)
        self.assertEqual(self.req('POST', '/api/dev/accounts?id=' + trial['id'], {}, origin=False)[0], 403)

    def test_switcher_is_absent_with_a_database_store(self):
        self.httpd.store.database = 'postgresql://example'
        try:
            self.assertEqual(self.req('GET', '/api/dev/accounts')[0], 404)
        finally:
            self.httpd.store.database = None


class HostedSqliteTests(unittest.TestCase):
    """A container bind (0.0.0.0 + https public URL) works on sqlite; the local switcher stays off there."""

    def test_public_url_allows_wide_bind_and_hides_dev_routes(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            store = server.Store(Path(tmp.name) / 'data')
            with self.assertRaises(ValueError):
                server.make_server(store, 0, host='0.0.0.0')
            # trial staging: wide bind with no public URL, any Host accepted, cross-site writes still refused
            trial = server.make_server(store, 0, host='127.0.0.1', trial=True)
            t = threading.Thread(target=trial.serve_forever, daemon=True); t.start()
            try:
                c = http.client.HTTPConnection('127.0.0.1', trial.server_port, timeout=10)
                c.request('GET', '/v1', headers={'Host': 'momos.internal.test'}); r = c.getresponse(); r.read(); self.assertEqual(r.status, 200)
                c.request('GET', '/api/dev/accounts', headers={'Host': 'momos.internal.test'}); r = c.getresponse(); r.read(); self.assertEqual(r.status, 200)
                c.request('POST', '/api/auth/logout', b'{}', headers={'Host': 'momos.internal.test', 'Origin': 'http://evil.test', 'Content-Type': 'application/json'}); r = c.getresponse(); r.read(); self.assertEqual(r.status, 403)
                c.close()
            finally:
                trial.shutdown(); trial.server_close(); t.join()
            httpd = server.make_server(store, 0, host='127.0.0.1', public_url='https://lms.example.test')
            thread = threading.Thread(target=httpd.serve_forever, daemon=True); thread.start()
            try:
                conn = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=10)
                conn.request('GET', '/api/health', headers={'Host': 'lms.example.test'}); r = conn.getresponse(); r.read()
                self.assertEqual(r.status, 200)
                # platform liveness probes hit the pod directly (Host localhost / pod IP), not through the public host
                for probe_host in ('localhost:8080', '10.0.0.7:8080'):
                    conn.request('GET', '/api/health', headers={'Host': probe_host}); r = conn.getresponse(); r.read()
                    self.assertEqual(r.status, 200, probe_host)
                conn.request('GET', '/v1', headers={'Host': 'localhost:8080'}); r = conn.getresponse(); r.read()
                self.assertEqual(r.status, 403)  # everything else still needs the public host
                conn.request('GET', '/api/dev/accounts', headers={'Host': 'lms.example.test'}); r = conn.getresponse(); r.read()
                self.assertEqual(r.status, 404)
                conn.request('GET', '/v1', headers={'Host': 'lms.example.test'}); r = conn.getresponse(); body = r.read()
                self.assertEqual(r.status, 200); self.assertIn(b'authGate', body)
                httpd.trial = True  # internal staging with LMS_TRIAL=1: the switcher comes back
                conn.request('GET', '/api/dev/accounts', headers={'Host': 'lms.example.test'}); r = conn.getresponse(); r.read()
                self.assertEqual(r.status, 200)
                conn.close()
            finally:
                httpd.shutdown(); httpd.server_close(); thread.join()
        finally:
            tmp.cleanup()
