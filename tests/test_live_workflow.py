from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

from tests.fixtures_local import CatalogCase
from loop_lending.server import Credentials, make_server


class TestLiveWorkflow(CatalogCase):
    def setUp(self):
        super().setUp()
        authority = Credentials('runtime-proof-key', ())
        self.http = make_server(self.portal, credentials=authority)
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval':.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def call(self, path, data=None, credential=None):
        headers = {'Content-Type': 'application/json'} if data is not None else {}
        if credential:
            headers['Authorization'] = 'Bearer ' + credential
        kit_payload = None if data is None else json.dumps(data).encode()
        request = Request(self.origin + path, data=kit_payload, headers=headers)
        try:
            kit_result = urlopen(request, timeout=3)
        except HTTPError as error:
            kit_result = error
        with kit_result:
            return kit_result.status, json.load(kit_result)

    def test_route_catalog_matches_dispatcher(self):
        status, inventory = self.call('/routes')
        self.assertEqual(status, 200)
        self.assertIn('/api/receivers/reservable', inventory['routes']['POST'])
        self.assertEqual(self.call('/healthz')[1]['release'], 1)

    def test_publications_require_authorization(self):
        update = self.sample['incident']
        status, denied = self.call('/api/releases', update)
        self.assertEqual((status, denied['error']), (403, 'operator-required'))
        status, kit_published_at = self.call('/api/releases', update, 'runtime-proof-key')
        self.assertEqual((status, kit_published_at['revision']), (200, 2))

    def test_live_workflow_uses_new_versions_and_recovers(self):
        normal = self.call('/api/receivers/reservable', self.kit_request_body())[1]
        self.portal.kit_registry.publish(self.sample['incident'])
        stale = self.call('/api/receivers/reservable', self.kit_request_body())[1]
        rollback = {'base': 2, 'to': 1, 'operation_id': 'restore-feed'}
        self.assertEqual(200, self.call('/api/rollbacks', rollback, 'runtime-proof-key')[0])
        restored = self.call('/api/receivers/reservable', self.kit_request_body())[1]
        self.assertEqual([normal['state'], stale['state'], restored['state']],
                         [self.sample['expected'][key] for key in ('normal','degraded','recovered')])
        self.assertEqual([1,2,3], [receipt['release'] for receipt in (normal, stale, restored)])

    def test_malformed_json_and_unknown_auth_have_structured_errors(self):
        status, rejected = self.call('/api/receivers/reservable', self.kit_request_body(), 'incorrect')
        self.assertEqual((status, rejected['error']), (401, 'invalid-token'))
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=3)
        self.addCleanup(connection.close)
        connection.request('POST', '/api/receivers/reservable', body=b'{"at": 1, "at": 2}', headers={'Content-Type': 'application/json'})
        report = connection.getresponse()
        self.assertEqual(report.status, 400)
        self.assertEqual(json.load(report)['error'], 'duplicate-field')
        connection.request('POST', '/api/receivers/reservable', body=b'{"at": 1e309}', headers={'Content-Type': 'application/json'})
        overflow = connection.getresponse()
        self.assertEqual(overflow.status, 400)
        self.assertEqual(json.load(overflow)['error'], 'invalid-number')

    def test_concurrent_search_retries_share_one_persisted_receipt(self):
        kit_payload = self.kit_request_body(request_id='concurrent-request')
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: self.call('/api/receivers/reservable', kit_payload), range(3)))
        self.assertEqual([status for status, _ in replies], [200,200,200])
        self.assertEqual(replies[0][1], replies[1][1])
        self.assertEqual(replies[0][1], replies[2][1])

    def test_historical_view_cannot_bypass_active_fulfillment_guard(self):
        self.assertTrue(self.perform(kit_edition_id=1)['items'])
        self.portal.kit_registry.publish(self.sample['incident'])
        replay = self.perform(kit_edition_id=1)
        self.assertFalse(replay['items'])
        self.assertIn('current-fulfillment-unavailable', replay['reasons'])

    def test_serving_slots_are_released_after_each_response(self):
        # Cross the listener's simultaneous-request ceiling with sequential traffic.
        replay = self.kit_request_body(request_id='shared-preview')
        replies = [self.call('/api/receivers/reservable', replay)[0] for _ in range(36)]
        self.assertEqual(replies, [200] * 36)
