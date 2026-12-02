"""续查回执（renewal re-check）回归。

覆盖演练叙述中的六条业务约定：

1. 观众持原预借回执查同一句话，前台走原入口出续查回执；
2. 词典规则换版不能让原单的型号要求失效；
3. 目录已撤下的设备不得进入新回执；
4. 续查出单后超时、换版重试仍取回原回执且不重复出单；
5. 俗称改指另一种配件时的换版探测；
6. 原单无型号时，依据旧回执与眼下可借器材裁定续查结果。
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

from tests.fixtures_local import CatalogCase
from loop_lending.contracts import Rejected
from loop_lending.portal import PersonalAudioKitDesk
from loop_lending.renewal_ticket import detect_dictionary_drift, model_terms
from loop_lending.server import Credentials, make_server


CLOCK = 1796100000


def renewal_row(row_id, *, title, terms, group='renewal-line', facets=None,
                desk='main-desk', counter='field-log', standard='loop_lending-office',
                on_hand=10, reserved=0, quarantined=0, stop_sale=False):
    return {
        'area': 'studio',
        'assistive_channel_count': 4.0,
        'battery_charge_pct': 82.0,
        'collection_walk_seconds': 150.0,
        'default_walk_m': 145,
        'desk': desk,
        'dispatch_priority': 0.8,
        'duration_charge_minutes': 210.0,
        'fulfillment': 'enabled',
        'id': row_id,
        'kit_life': 'open',
        'location': [125, 35],
        'on_hand': on_hand,
        'personal_audio_kit_facets': facets or ['induction receiver', 'accessible', 'walk-up'],
        'personal_audio_kit_group': group,
        'personal_audio_kit_live_from': 1796013600,
        'personal_audio_kit_live_until': 1796121600,
        'personal_audio_kit_publisher': 'operations',
        'personal_audio_kit_terms': terms,
        'pickup_counter': counter,
        'pickup_modes': ['staffed', 'locker'],
        'plan_borrowing_batch': 'readings-1',
        'plan_borrowing_updated_at': 1796099930,
        'quarantined': quarantined,
        'receiver_standard': standard,
        'receiver_title': title,
        'reserved': reserved,
        'safe_until': 1796103600,
        'samples': [
            {'at': 1796099760, 'received_at': 1796099768, 'schema': 1, 'value': 36},
            {'at': 1796100070, 'received_at': 1796100072, 'schema': 2, 'value': 3},
        ],
        'stop_sale': stop_sale,
    }


CLIP_ROW = renewal_row(
    'new-clip-earpiece',
    title='Clip Earpiece · 新磁吸耳机 Pro',
    terms=['clip earphone', 'neckloop'],
    group='clip-line',
    facets=['clip earphone', 'magnetic', 'walk-up'],
    desk='support-desk',
    counter='publisher-register',
    standard='loop_lending-satellite',
)


class TestRenewalReceipt(CatalogCase):

    def setup_drift_world(self):
        """种子目录（D1：neckloop→induction receiver）下先出原回执，
        再发布 D2（neckloop 改指 clip earphone）与新义器材。"""
        original = self.perform(request_id='drift-orig')
        self.assertEqual(original['state'], 'preloan-offered')
        anchor_ids = [item['receiver_locker'] for item in original['items']]
        self.amend_kit(1, operation_id='dict-drift-clip',
                       settings={'receiver_pickup_need_aliases': {'neckloop': 'clip earphone'}},
                       upsert=[CLIP_ROW])
        return original, 'new-clip-earpiece', anchor_ids

    # ---- 约定 1：原入口 + 原回执引用 → 续查回执 -------------------------

    def test_renewal_uses_original_entry_and_links_original_receipt(self):
        original = self.perform(request_id='orig-neckloop')
        self.assertEqual(original['query_text'], 'neckloop')
        body = self.kit_request_body(request_id='renew-neckloop', previous='orig-neckloop')
        renewed = self.portal.search(body, self.reader)

        self.assertEqual(renewed['request_id'], 'renew-neckloop')
        self.assertEqual(renewed['receipt_kind'], 'renewal-recheck')
        self.assertEqual(renewed['receipt_type'], 'renewal')
        self.assertTrue(renewed['is_renewal'])
        self.assertTrue(renewed['followup'])
        self.assertEqual(renewed['renewal']['kind'], 'renewal-recheck')
        self.assertEqual(renewed['renewal']['original']['request_id'], 'orig-neckloop')
        self.assertEqual(renewed['renewal_of']['request_id'], 'orig-neckloop')
        self.assertEqual(renewed['renewal_of']['receipt'], original['receipt'])
        self.assertNotEqual(renewed['receipt'], original['receipt'])
        self.assertEqual(renewed['renewal']['ruling'], 'same-dictionary-continuation')
        self.assertTrue(renewed['items'])
        self.assertTrue(all(item['renewal_lineage'] == 'rechecked' for item in renewed['items']))
        # 续查回执自身可封印且与原回执不同。
        self.assertEqual(len(renewed['receipt']), 24)

    def test_dedicated_renew_call_accepts_receipt_fingerprint_without_query(self):
        original = self.perform(request_id='hash-orig')
        body = {
            'at': self.kit_as_of,
            'request_id': 'hash-renew',
            'original': {'receipt': original['receipt']},
            'options': {'minimum': 2, 'pickup_mode': 'staffed', 'venue': 'studio'},
        }
        renewed = self.portal.renew(body, self.reader)
        self.assertEqual(renewed['renewal_of']['receipt'], original['receipt'])
        self.assertEqual(renewed['renewal']['original']['request_id'], 'hash-orig')
        # 别名方法名同样可用。
        again = self.portal.renew_receipt(
            dict(body, request_id='hash-renew-2', original_request_id='hash-orig'), self.reader)
        self.assertEqual(again['renewal']['original']['request_id'], 'hash-orig')

    def test_unknown_original_receipt_is_a_structured_404(self):
        with self.assertRaises(Rejected) as fault:
            self.perform(request_id='renew-missing', previous='ghost-receipt')
        self.assertEqual(fault.exception.code, 'original-receipt-not-found')
        self.assertEqual(fault.exception.status, 404)

    def test_original_entry_accepts_alternate_receipt_reference_fields(self):
        original = self.perform(request_id='alt-orig')
        # 经原入口 /api/receivers/reservable 形状，用 renewal_of 直接带回执指纹。
        body = self.kit_request_body(request_id='alt-renew', renewal_of=original['receipt'])
        renewed = self.portal.search(body, self.reader)
        self.assertEqual(renewed['receipt_kind'], 'renewal-recheck')
        self.assertEqual(renewed['renewal']['original']['request_id'], 'alt-orig')
        # 用 renewal 对象引用也可以。
        body2 = self.kit_request_body(request_id='alt-renew-2',
                                      renewal={'request_id': 'alt-orig'})
        renewed2 = self.portal.search(body2, self.reader)
        self.assertEqual(renewed2['renewal_of']['receipt'], original['receipt'])

    # ---- 约定 2：型号要求跨词典换版保持有效 -----------------------------

    def test_model_requirement_survives_dictionary_meaning_change(self):
        model_row = renewal_row(
            'model-loop-420',
            title='Induction Receiver · 型号 420 颈环套件',
            terms=['induction receiver', 'neckloop', 'model 420'],
            group='model-line',
        )
        self.amend_kit(1, operation_id='add-model-420', upsert=[model_row])
        original = self.perform(query='neckloop 420', request_id='model-orig')
        self.assertIn('model-loop-420', [i['receiver_locker'] for i in original['items']])

        clip_pro = renewal_row(
            'new-clip-pro',
            title='Clip Earpiece · 新磁吸耳机 Pro',
            terms=['clip earphone', 'neckloop'],
            group='clip-line',
            facets=['clip earphone', 'magnetic', 'walk-up'],
            desk='support-desk',
            counter='publisher-register',
            standard='loop_lending-satellite',
        )
        self.amend_kit(2, operation_id='dict-drift-model',
                       settings={'receiver_pickup_need_aliases': {'neckloop': 'clip earphone'}},
                       upsert=[clip_pro])

        renewed = self.perform(query='neckloop 420', request_id='model-renew',
                               previous='model-orig')
        block = renewed['renewal']
        self.assertEqual(block['ruling'], 'model-requirement-preserved')
        self.assertEqual(block['model_terms'], ['420'])
        self.assertEqual(block['interpretation_release'], original['release'])
        ids = [item['receiver_locker'] for item in renewed['items']]
        self.assertEqual(ids, ['model-loop-420'])
        self.assertTrue(all('420' in ' '.join(
            [item['receiver_locker'], item['receiver_title'], *item.get('recall_channels', [])]
        ) or item['receiver_locker'] == 'model-loop-420' for item in renewed['items']))
        self.assertNotIn('new-clip-pro', ids)
        self.assertNotIn('loop-desk-a', ids)
        self.assertTrue(any(d['phrase'] == 'neckloop' and d['changed']
                            for d in block['dictionary']['drift']))

        # 对照：换版后若按新词典直接查同一句，旧型号件会漏掉、新义件会被召回。
        naive = self.perform(query='neckloop 420', request_id='naive-current')
        naive_ids = [i['receiver_locker'] for i in naive['items']]
        self.assertNotIn('model-loop-420', naive_ids)
        self.assertIn('new-clip-pro', naive_ids)

    # ---- 约定 3：撤下设备不得进入新回执 ---------------------------------

    def test_banned_anchor_is_never_listed_in_renewal(self):
        original = self.perform(request_id='ban-orig')
        banned = self.first['id']
        self.assertIn(banned, [i['receiver_locker'] for i in original['items']])
        self.amend_kit(1, operation_id='ban-first-row', ban=[banned])

        renewed = self.perform(request_id='ban-renew', previous='ban-orig')
        ids = [item['receiver_locker'] for item in renewed['items']]
        self.assertNotIn(banned, ids)
        entry = next(e for e in renewed['renewal']['excluded_original']
                     if e['receiver_locker'] == banned)
        self.assertEqual(entry['reason'], 'permanently-retired')
        self.assertIn('renewal-anchor-withdrawn', renewed['reasons'])
        self.assertTrue(all(item['receiver_locker'] != banned for item in renewed['items']))

    def test_removed_anchor_is_never_listed_in_renewal(self):
        original = self.perform(request_id='remove-orig')
        withdrawn = self.first['id']
        self.assertIn(withdrawn, [i['receiver_locker'] for i in original['items']])
        self.amend_kit(1, operation_id='remove-first-row', remove=[withdrawn])

        renewed = self.perform(request_id='remove-renew', previous='remove-orig')
        ids = [item['receiver_locker'] for item in renewed['items']]
        self.assertNotIn(withdrawn, ids)
        entry = next(e for e in renewed['renewal']['excluded_original']
                     if e['receiver_locker'] == withdrawn)
        self.assertEqual(entry['reason'], 'withdrawn-or-not-in-current-release')

    # ---- 约定 4：跨版本重试取回原续查回执且不重复出单 --------------------

    def test_timeout_retry_after_version_switch_returns_same_receipt(self):
        self.perform(request_id='timeout-orig')
        body = self.kit_request_body(request_id='timeout-renew', previous='timeout-orig')
        first = self.portal.search(body, self.reader)

        self.amend_kit(1, operation_id='version-bump',
                       kit_rules={'review_note': 'dictionary-team-update'})
        retry = self.portal.search(dict(body), self.reader)
        self.assertEqual(first, retry)
        self.assertEqual(first['receipt'], retry['receipt'])

        with self.portal.kit_registry.document.locked() as book:
            self.assertEqual(set(book['renewals']), {'timeout-renew'})
            self.assertEqual(book['renewals']['timeout-renew']['against'], 1)
            self.assertEqual(book['renewals']['timeout-renew']['original'], 'timeout-orig')

        # 同一续查标识携带不同内容 → 409，而不是覆盖或重复出单。
        changed = self.kit_request_body(request_id='timeout-renew',
                                        previous='timeout-orig', limit=3)
        with self.assertRaises(Rejected) as fault:
            self.portal.search(changed, self.reader)
        self.assertEqual(fault.exception.code, 'renewal-id-in-use')

        # 新进程打开同一数据目录，重试仍取回原续查回执。
        reopened = PersonalAudioKitDesk(self.path).search(dict(body), self.reader)
        self.assertEqual(first, reopened)

    def test_concurrent_renewal_retries_share_one_persisted_receipt(self):
        self.perform(request_id='concurrent-orig')
        body = self.kit_request_body(request_id='concurrent-renew', previous='concurrent-orig')
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: self.portal.search(dict(body), self.reader),
                                       range(3)))
        self.assertEqual(replies[0], replies[1])
        self.assertEqual(replies[0], replies[2])
        with self.portal.kit_registry.document.locked() as book:
            self.assertEqual(len(book['renewals']), 1)

    # ---- 约定 5/6：词典改义与无型号裁定 ----------------------------------

    def test_dictionary_drift_is_detected_between_releases(self):
        old_rules = {'receiver_pickup_need_aliases': {'neckloop': 'induction receiver'}}
        new_rules = {'receiver_pickup_need_aliases': {'neckloop': 'clip earphone'}}
        drift = detect_dictionary_drift('neckloop', old_rules, new_rules)
        self.assertEqual(len(drift), 1)
        self.assertEqual(drift[0]['phrase'], 'neckloop')
        self.assertEqual(drift[0]['old_meaning'], ['induction', 'receiver'])
        self.assertEqual(drift[0]['new_meaning'], ['clip', 'earphone'])
        self.assertTrue(drift[0]['changed'])
        self.assertEqual(model_terms('neckloop 420'), ('420',))
        self.assertEqual(model_terms('MX-200 颈环'), ('mx-200',))

    def test_drift_without_model_anchors_original_lineage(self):
        original, clip_id, anchor_ids = self.setup_drift_world()
        renewed = self.perform(request_id='drift-renew', previous='drift-orig')
        block = renewed['renewal']

        self.assertEqual(block['ruling'], 'dictionary-drift-adjudicated')
        self.assertTrue(block['dictionary']['meaning_changed'])
        self.assertEqual(block['dictionary']['original_release'], original['release'])
        self.assertEqual(block['dictionary']['current_release'], 2)
        # 默认安全裁定：主回执只延续旧回执锚定的同血缘器材，顺序与原回执一致。
        self.assertEqual([item['receiver_locker'] for item in renewed['items']], anchor_ids)
        self.assertTrue(all(item['renewal_lineage'] == 'carried-original'
                            and item['renewal_anchor'] for item in renewed['items']))
        self.assertEqual(block['carried'], anchor_ids)
        # 新义（改指的另一种配件）不被自动塞进原单，而是作为裁定候选留痕。
        self.assertEqual(block['new_meaning_cohort'], [clip_id])
        self.assertEqual([c['receiver_locker'] for c in block['drift_candidates']], [clip_id])
        self.assertTrue(block['new_meaning_items'][0]['renewal_newly_listed'])
        self.assertEqual(renewed['state'], 'preloan-offered')
        self.assertEqual(block['attention'], 'dictionary-meaning-changed-confirm-lineage')
        self.assertTrue(any('clip' in note for note in renewed['notes']))

        # 前台显式选择 merge 策略时，新义 cohort 按锚点之后并入。
        merged = self.perform(request_id='drift-renew-merge', previous='drift-orig',
                              options={'renewal_policy': 'merge'})
        self.assertEqual(merged['renewal']['policy'], 'merge')
        self.assertEqual([item['receiver_locker'] for item in merged['items']],
                         anchor_ids + [clip_id])
        self.assertEqual(merged['items'][-1]['renewal_lineage'], 'new-meaning')

    def test_drift_when_anchors_gone_escalates_with_both_cohorts(self):
        original, clip_id, anchor_ids = self.setup_drift_world()
        self.amend_kit(2, operation_id='ban-all-anchors', ban=anchor_ids)
        renewed = self.perform(request_id='drift-gone-renew', previous='drift-orig')

        self.assertEqual(renewed['state'], 'contact-front-desk')
        self.assertEqual(renewed['items'], [])
        self.assertIn('handoff', renewed)
        excluded = {entry['receiver_locker']: entry['reason']
                    for entry in renewed['renewal']['excluded_original']}
        for anchor_id in anchor_ids:
            self.assertEqual(excluded[anchor_id], 'permanently-retired')
        self.assertEqual(renewed['renewal']['new_meaning_cohort'], [clip_id])
        self.assertTrue(renewed['renewal']['drift_candidates'])

    def test_renewal_response_is_json_serializable_and_sealed(self):
        self.setup_drift_world()
        renewed = self.perform(request_id='drift-seal', previous='drift-orig')
        encoded = json.dumps(renewed, ensure_ascii=False, allow_nan=False)
        self.assertIn('renewal-recheck', encoded)
        # 落盘再读回（模拟新进程/持久化）不改变回执。
        reopened = PersonalAudioKitDesk(self.path).search(
            self.kit_request_body(request_id='drift-seal', previous='drift-orig'), self.reader)
        self.assertEqual(reopened, renewed)


class TestRenewalHttp(CatalogCase):
    def setUp(self):
        super().setUp()
        authority = Credentials('renew-proof-key', ())
        self.http = make_server(self.portal, credentials=authority)
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def call(self, path, data=None, credential=None):
        headers = {'Content-Type': 'application/json'} if data is not None else {}
        if credential:
            headers['Authorization'] = 'Bearer ' + credential
        payload = None if data is None else json.dumps(data).encode()
        request = Request(self.origin + path, data=payload, headers=headers)
        try:
            result = urlopen(request, timeout=3)
        except HTTPError as error:
            result = error
        with result:
            return result.status, json.load(result)

    def test_renewal_over_original_route_survives_version_switch_over_http(self):
        original = self.call('/api/receivers/reservable',
                             self.kit_request_body(request_id='http-orig'))[1]
        body = self.kit_request_body(request_id='http-renew', previous='http-orig')
        status, renewed = self.call('/api/receivers/reservable', body)
        self.assertEqual(status, 200)
        self.assertEqual(renewed['receipt_kind'], 'renewal-recheck')

        bump = {'base': 1, 'operation_id': 'http-version-bump',
                'settings': {'review_note': 'between-timeout-and-retry'}}
        self.assertEqual(200, self.call('/api/releases', bump, 'renew-proof-key')[0])

        status, retry = self.call('/api/receivers/reservable', body)
        self.assertEqual(status, 200)
        self.assertEqual(retry, renewed)

    def test_dedicated_renew_routes_and_structured_errors(self):
        original = self.call('/api/receivers/reservable',
                             self.kit_request_body(request_id='http-hash-orig'))[1]
        dedicated = {
            'at': self.kit_as_of,
            'request_id': 'http-renew-dedicated',
            'original': {'receipt': original['receipt']},
            'options': {'minimum': 2, 'pickup_mode': 'staffed', 'venue': 'studio'},
        }
        status, via_route = self.call('/api/receipts/renew', dedicated)
        self.assertEqual(status, 200)
        self.assertEqual(via_route['renewal_of']['receipt'], original['receipt'])

        alias_body = dict(dedicated, request_id='http-renew-alias',
                          original_request_id='http-hash-orig')
        status, via_alias = self.call('/api/renewals', alias_body)
        self.assertEqual(status, 200)
        self.assertEqual(via_alias['renewal']['original']['request_id'], 'http-hash-orig')

        status, missing = self.call('/api/receipts/renew', {
            'at': self.kit_as_of, 'request_id': 'http-renew-missing', 'previous': 'ghost'})
        self.assertEqual((status, missing['error']), (404, 'original-receipt-not-found'))

    def test_routes_list_advertises_renewal_endpoints(self):
        _, routes = self.call('/routes')
        for path in ('/api/receipts/renew', '/api/renewals', '/api/receivers/renew'):
            self.assertIn(path, routes['routes']['POST'])
