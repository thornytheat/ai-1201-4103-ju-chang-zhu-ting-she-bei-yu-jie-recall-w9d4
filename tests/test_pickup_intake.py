from tests.fixtures_local import CatalogCase
from loop_lending.contracts import Rejected
from loop_lending.pickup_intake.service import review_lend_dictionary
from loop_lending.pickup_intake.formulation import lex


class TestQueryIntake(CatalogCase):

    def test_query_normalizes_to_search_terms(self):
        packet = self.parse_kit_query()
        self.assertIn('induction', packet.kit_terms)
        self.assertEqual(packet.kit_area, 'studio')

    def test_request_limits_reject_boolean_values(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_kit_query(limit=True)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_area_scope_is_validated(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_kit_query(options={'venue': 'outside-registry'})
        self.assertIn(fault.exception.code, ('unknown-area', 'conflicting-area'))

    def test_measurement_request_contract(self):
        packet = self.parse_kit_query(options={'receiver_pickup_need': {'battery_charge_pct': 10}})
        self.assertEqual(packet.kit_constraints, {'battery_charge_pct': 10.0})
        with self.assertRaises(Rejected):
            self.parse_kit_query(options={'receiver_pickup_need': {'unpublished_dimension': 10}})

    def test_offsets_point_back_to_original_input(self):
        # TRAP-45: Unicode normalization may change glyphs without moving the original span.
        raw = '🔥 Ｂirch cáfe ﬁttings'
        parsed = lex(raw)
        self.assertEqual(parsed[0].text, 'birch')
        self.assertEqual(raw[parsed[0].start:parsed[0].end], 'Ｂirch')
        self.assertEqual(parsed[-1].text, 'fittings')

    def test_numeric_identifier_cannot_be_normalized_away(self):
        with self.assertRaises(Rejected) as fault:
            review_lend_dictionary(self.kit_edition.kit_rules | {'receiver_pickup_need_aliases': {'case 110': 'case'}})
        self.assertEqual(fault.exception.code, 'protected-model-code')

    def test_inline_and_explicit_quantities_are_consistent(self):
        raw = 'induction receiver' + ' minimum:1' + self.kit_edition.kit_rules['measurement_units'][0]
        with self.assertRaises(Rejected) as fault:
            self.parse_kit_query(kit_query_value=raw, options={'minimum': 95})
        self.assertEqual(fault.exception.code, 'conflicting-measure')
