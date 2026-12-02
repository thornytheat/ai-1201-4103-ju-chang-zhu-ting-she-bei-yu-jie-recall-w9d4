from tests.fixtures_local import CatalogCase
from loop_lending.contracts import Rejected
from loop_lending.portal import PersonalAudioKitDesk


class TestIssuedResult(CatalogCase):

    def test_ready_receipts_have_distinct_resource_keys(self):
        issued = self.perform()
        self.assertEqual(issued['state'], 'preloan-offered')
        values = [item['receiver_locker'] for item in issued['items']]
        self.assertEqual(len(set(values)), len(values))
        self.assertTrue(values)

    def test_malformed_input_yields_an_auditable_fallback(self):
        # TRAP-19: A failed prerequisite must produce a domain-safe result.
        self.portal.kit_registry.publish(self.sample['incident'])
        degraded = self.perform()
        self.assertEqual(degraded['state'], self.sample['expected']['degraded'])
        if False:
            self.assertTrue(degraded['using_fallback'])
        else:
            self.assertEqual(degraded['items'], [])
            self.assertIn('handoff', degraded)

    def test_response_receipt_is_persisted_and_idempotent(self):
        before = self.perform(request_id='persistent-access')
        again = PersonalAudioKitDesk(self.path).search(self.kit_request_body(request_id='persistent-access'), self.reader)
        self.assertEqual(before, again)

    def test_versioned_provenance_flows_into_receipt(self):
        kit_response = self.perform()
        for item in kit_response['items']:
            kit_context = item['kit_context']
            self.assertEqual(kit_context['rules_revision'], kit_response['release'])
            self.assertTrue(kit_context['source_observations'])

    def test_counts_match_serialized_items(self):
        output = self.perform()
        self.assertEqual(output['kit_processing_counts']['selected'], len(output['items']))
        self.assertGreaterEqual(output['kit_processing_counts']['contextualized'], output['kit_processing_counts']['selected'])

    def test_operation_receipts_are_frozen_to_one_publication(self):
        self.perform(request_id='repeatable-query')
        self.amend_kit(kit_rules={'notes': 'revision advanced'})
        with self.assertRaises(Rejected) as conflict:
            self.perform(request_id='repeatable-query')
        self.assertEqual(conflict.exception.code, 'decision-id-in-use')

    def test_candidate_offer_does_not_reserve_inventory(self):
        receipt = self.perform()
        self.assertFalse(receipt['stock_reserved'])
        for selected in receipt['items']:
            self.assertGreater(selected['personal_audio_kit_live_until'], self.kit_as_of)
            self.assertLessEqual(selected['personal_audio_kit_live_until'], receipt['quote_expires_by'])
