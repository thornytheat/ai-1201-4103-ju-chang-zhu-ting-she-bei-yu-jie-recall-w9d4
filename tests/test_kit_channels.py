from tests.fixtures_local import CatalogCase
from dataclasses import replace
from loop_lending.contracts import PersonalAudioKitMatch, Rejected
from loop_lending.kit_channels.service import index_personal_audio_kit, retrieve_personal_audio_kits
from loop_lending.borrowing_limits.service import visible_personal_audio_kits
from loop_lending.kit_channels.matching import reciprocal


class TestRetrieval(CatalogCase):

    def gathered(self, **kit_changes):
        plan = self.parse_kit_query(**kit_changes)
        return retrieve_personal_audio_kits(plan, self.kit_edition, visible_personal_audio_kits(self.kit_edition, plan)[0]).kit_matches

    def test_query_returns_candidates_with_recall_channels(self):
        kit_matches = self.gathered()
        self.assertTrue(kit_matches)
        self.assertTrue(all(kit_option.kit_channels for kit_option in kit_matches))

    def test_permuting_visible_records_keeps_same_order(self):
        # TRAP-53: Result order must be invariant to source batch order.
        plan = self.parse_kit_query()
        kit_visible = visible_personal_audio_kits(self.kit_edition, plan)[0]
        normal = retrieve_personal_audio_kits(plan, self.kit_edition, kit_visible)
        permuted = retrieve_personal_audio_kits(plan, self.kit_edition, kit_visible[::-1])
        self.assertEqual([(kit_match.key, kit_match.kit_score) for kit_match in normal.kit_matches], [(kit_match.key, kit_match.kit_score) for kit_match in permuted.kit_matches])

    def test_index_drops_invalid_index_fields_but_keeps_other_terms(self):
        source = self.first | {'personal_audio_kit_terms': ['Abert', None, 13], 'text': 'Abert'}
        self.assertEqual(index_personal_audio_kit(source)['abert'], 2)

    def test_out_of_catalog_supply_source_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.gathered(options={'receiver_standard_filter': ['not-on-register']})
        self.assertEqual(fault.exception.code, 'unregistered-kit-origin')

    def test_invalid_recall_capacity_cannot_silently_hide_candidates(self):
        instructions = self.parse_kit_query()
        invalid = replace(self.kit_edition, kit_rules=self.kit_edition.kit_rules | {'recall_limit': 0})
        with self.assertRaises(Rejected):
            retrieve_personal_audio_kits(instructions, invalid, visible_personal_audio_kits(self.kit_edition, instructions)[0])

    def test_query_with_no_hits_has_no_arbitrary_fallback_candidate(self):
        self.assertFalse(self.gathered(kit_query_value='cobaltbramble'))

    def test_rank_fusion_invariant_to_monotone_channel_rescale(self):
        left = PersonalAudioKitMatch(self.kit_record(0), 90)
        right = PersonalAudioKitMatch(self.kit_record(1), 2)
        forward = reciprocal({'keyword': [left, right]}, 12)
        magnified = reciprocal({'keyword': [replace(left, kit_score=9000), replace(right, kit_score=200)]}, 12)
        self.assertEqual(forward, magnified)
