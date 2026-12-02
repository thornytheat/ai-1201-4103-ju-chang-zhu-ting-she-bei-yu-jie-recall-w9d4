from tests.fixtures_local import CatalogCase
from loop_lending.contracts import Rejected
from loop_lending.portal import PersonalAudioKitDesk


class TestReleaseLedger(CatalogCase):

    def test_publications_advance_and_retry_is_idempotent(self):
        options = {'settings': {'review_note': 'verified by steward'}}
        once = self.amend_kit(**options)
        repeated = self.amend_kit(**options)
        self.assertEqual(once, repeated)
        self.assertEqual(self.portal.kit_registry.current_kit(), 2)

    def test_operation_key_cannot_describe_two_amendments(self):
        self.amend_kit(kit_rules={'review_note': 'first'})
        with self.assertRaisesRegex(Rejected, r'[Oo]peration|identifier|token'):
            self.amend_kit(kit_rules={'review_note': 'changed'})

    def test_release_restores_previous_postings(self):
        # TRAP-54: A historical edition must pair records with its own index.
        key = self.first['id']
        cue = 'backdated-phrase'
        self.amend_kit(upsert=[self.first | {'personal_audio_kit_terms': [cue]}])
        self.assertIn(key, self.portal.kit_registry.kit_snapshot().postings[cue])
        self.assertNotIn(cue, self.portal.kit_registry.kit_snapshot(1).postings)
        restore = self.portal.kit_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-postings'})
        self.assertEqual(restore['revision'], 3)
        self.assertNotIn(cue, self.portal.kit_registry.kit_snapshot().postings)

    def test_permanent_withdrawal_survives_rollback(self):
        key = self.first['id']
        self.amend_kit(ban=[key])
        self.portal.kit_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-others'})
        self.assertNotIn(key, {personal_audio_kit['id'] for personal_audio_kit in self.portal.kit_registry.kit_snapshot().personal_audio_kit_records})
        self.assertNotIn(key, {personal_audio_kit['id'] for personal_audio_kit in self.portal.kit_registry.kit_snapshot(1).personal_audio_kit_records})

    def test_two_writers_cannot_both_advance_same_base(self):
        from concurrent.futures import ThreadPoolExecutor

        def write(name):
            try:
                return self.amend_kit(operation_id=name, kit_rules={'revision_writer': name})['revision']
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            kit_observed = set(pool.map(write, ('publisher-a', 'publisher-b')))
        self.assertEqual(kit_observed, {2, 'stale-base'})

    def test_new_process_recovers_same_release_data(self):
        self.amend_kit(kit_rules={'verified': True})
        kit_window = PersonalAudioKitDesk(self.path).kit_registry.kit_snapshot()
        self.assertEqual(kit_window.kit_edition_id, 2)
        self.assertIs(kit_window.kit_rules['verified'], True)

    def test_bad_amendment_rolls_back_atomically(self):
        item = self.first | {'personal_audio_kit_terms': ['removed marker']}
        with self.assertRaises(Rejected):
            self.amend_kit(upsert=[item], kit_rules={'receiver_pickup_need_aliases': {'part 420': 'no-model'}})
        self.assertEqual(self.portal.kit_registry.current_kit(), 1)
        self.assertNotIn('removed', self.portal.kit_registry.kit_snapshot().postings)
