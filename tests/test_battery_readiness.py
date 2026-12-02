from tests.fixtures_local import CatalogCase
from dataclasses import replace
from loop_lending.contracts import PersonalAudioKitMatch, Rejected
from loop_lending.battery_readiness.observations import lend_feature, verify_kit_provenance, bind_lend_observation


class TestOperationalSignals(CatalogCase):

    def run_feature(self, personal_audio_kit=None, kit_signals=None, **options):
        original = self.kit_record() if personal_audio_kit is None else personal_audio_kit
        return lend_feature(PersonalAudioKitMatch(original, 1.0, ('text',), kit_signals or {}), self.parse_kit_query(**options), self.kit_edition,
                       {'variant': original.get('variant', 'control'), 'reason': 'assigned'})

    def test_invalid_source_clock_is_excluded(self):
        # TRAP-42: An arrival or observation after the request cannot affect serving.
        kit_stamp = {'publisher': 'local-steward', 'recorded_at': self.kit_as_of+1, 'batch': 2}
        item = PersonalAudioKitMatch(self.kit_record() | {'lend_published_signal': kit_stamp}, 1.0)
        kit_record, kit_blocked = verify_kit_provenance(item, self.kit_edition, self.parse_kit_query())
        self.assertIsNone(kit_record)
        self.assertEqual(kit_blocked, 'signal-provenance-from-future')

    def test_future_business_reading_cannot_inflate_current_measurement(self):
        raw = self.kit_record() | {'plan_borrowing_updated_at': self.kit_as_of + 50}
        kit_selection = bind_lend_observation(PersonalAudioKitMatch(raw, 1.0), self.parse_kit_query(), self.kit_edition)
        self.assertIsNone(kit_selection.kit_signals['usable_minutes'])

    def test_operational_observation_binds_row_and_rule_versions(self):
        measured = bind_lend_observation(PersonalAudioKitMatch(self.kit_record(), 1.0), self.parse_kit_query(), self.kit_edition)
        self.assertEqual(measured.kit_signals['personal_audio_kit_evidence'][0]['release'], 1)
        self.assertEqual(measured.kit_signals['personal_audio_kit_evidence'][0]['batch'], 'readings-1')
        self.assertIsNotNone(measured.kit_signals['usable_minutes'])

    def test_optional_publisher_policy_fails_closed(self):
        policy = replace(self.kit_edition, kit_rules=self.kit_edition.kit_rules | {'require_provenance': True})
        _, kit_reason = verify_kit_provenance(PersonalAudioKitMatch(self.kit_record(), 1.0), policy, self.parse_kit_query())
        self.assertEqual(kit_reason, 'signal-provenance-missing')

    def test_invalid_numeric_observation_is_rejected(self):
        malformed = self.kit_record() | {'battery_charge_pct': 'broken units'}
        with self.assertRaises(Rejected):
            bind_lend_observation(PersonalAudioKitMatch(malformed, 1.0), self.parse_kit_query(), self.kit_edition)

    def test_only_ready_samples_at_the_request_time_are_read(self):
        reading = self.run_feature()
        self.assertEqual(reading.kit_signals['sample_at'], self.kit_as_of-240)
        self.assertGreater(reading.kit_signals['measured_value'], 3)
