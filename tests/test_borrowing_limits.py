from tests.fixtures_local import CatalogCase
from loop_lending.borrowing_limits.conditions import check_kit_eligibility


class TestEligibility(CatalogCase):

    def evaluate_kit(self, kit_record=None, **kit_changes):
        return check_kit_eligibility(self.kit_record() if kit_record is None else kit_record, self.parse_kit_query(**kit_changes), self.kit_edition.kit_rules)

    def test_effective_window_uses_exclusive_end(self):
        end = self.kit_record()['personal_audio_kit_live_until']
        self.assertEqual(self.evaluate_kit(kit_as_of=end).code, 'outside-effective-window')

    def test_missing_operational_state_never_defaults_open(self):
        broken = dict(self.kit_record())
        del broken['kit_life']
        self.assertEqual(self.evaluate_kit(broken).code, 'malformed-state')

    def test_malformed_dates_are_masked_independently(self):
        # TRAP-44: The broken record cannot poison or pass the eligible set.
        kit_match = self.kit_record() | {'personal_audio_kit_live_from': 'late'}
        self.assertEqual(self.evaluate_kit(kit_match).code, 'malformed-integer')
        self.assertTrue(self.evaluate_kit().usable)

    def test_unexpected_area_does_not_pass(self):
        notice = self.kit_record() | {'area': 'unserved'}
        self.assertEqual(self.evaluate_kit(notice).code, 'out-of-area')

    def test_operator_hold_expires_at_upper_boundary(self):
        kit_active = {'code': 'close-for-review', 'from': self.kit_as_of-1, 'until': self.kit_as_of+50}
        item = self.kit_record() | {'personal_audio_kit_holds': [kit_active]}
        self.assertEqual(self.evaluate_kit(item).code, 'operator-hold')
        self.assertTrue(self.evaluate_kit(item, kit_as_of=self.kit_as_of+50).usable)

    def test_missing_required_clearance_is_visible_as_a_hold(self):
        kit_query_value = self.parse_kit_query()
        rule = self.kit_edition.kit_rules | {'clearance_version': 8}
        self.assertEqual(check_kit_eligibility(self.kit_record(), kit_query_value, rule).code, 'clearance-version-unavailable')

    def test_domain_operational_rule(self):
        self.assertEqual(self.evaluate_kit(self.kit_record() | {'stop_sale': True}).code, 'stop-sale')
