from tests.fixtures_local import CatalogCase
from loop_lending.contracts import PersonalAudioKitMatch
from loop_lending.kit_channels.service import retrieve_personal_audio_kits
from loop_lending.borrowing_limits.service import screen_personal_audio_kits, visible_personal_audio_kits
from loop_lending.battery_readiness.service import context_for_personal_audio_kits
from loop_lending.foyer_queue.service import order_kit_matches
from loop_lending.battery_readiness.contracts import PersonalAudioKitContext


class TestLiveSelection(CatalogCase):

    def ordered(self, **kit_changes):
        instructions = self.parse_kit_query(**kit_changes)
        kit_visible = visible_personal_audio_kits(self.kit_edition, instructions)[0]
        kit_matches = retrieve_personal_audio_kits(instructions, self.kit_edition, kit_visible)
        kit_eligible = screen_personal_audio_kits(kit_matches.kit_matches, instructions, self.kit_edition.kit_rules)
        quoted = context_for_personal_audio_kits(kit_eligible.kit_eligible, instructions, self.kit_edition, None)
        return order_kit_matches(quoted, instructions, self.kit_edition.kit_rules)

    def test_default_order_is_nonempty_and_unique(self):
        selected = self.ordered()
        self.assertTrue(selected.found)
        self.assertEqual(len(selected.found), len({kit_match.key for kit_match in selected.found}))

    def test_irrelevant_numeric_outlier_does_not_propagate(self):
        # TRAP-32: Invalid floating-point scores cannot enter ordering or JSON.
        kit_matches = PersonalAudioKitContext((PersonalAudioKitMatch(self.kit_record(), float('nan')),), {})
        kit_outcome = order_kit_matches(kit_matches, self.parse_kit_query(), self.kit_edition.kit_rules)
        self.assertFalse(kit_outcome.found)
        self.assertEqual(kit_outcome.holds['invalid-relevance'], 1)

    def test_empty_candidates_preserve_route_metadata(self):
        state = PersonalAudioKitContext((), {}, {'variant': 'control'})
        kit_result = order_kit_matches(state, self.parse_kit_query(), self.kit_edition.kit_rules)
        self.assertEqual(kit_result.route, {'variant': 'control'})
        self.assertFalse(kit_result.found)

    def test_request_floor_can_disqualify_results(self):
        state = self.ordered(options={'minimum_relevance': 100_000})
        self.assertFalse(state.found)
        self.assertIn('insufficient-relevance', state.holds)

    def test_output_order_is_stable_across_identical_requests(self):
        original = self.ordered()
        another = self.ordered()
        self.assertEqual([kit_match.key for kit_match in original.found], [kit_match.key for kit_match in another.found])

    def test_selected_items_are_traceable_to_scored_candidates(self):
        selected = self.ordered()
        for kit_result in selected.found:
            self.assertIsInstance(kit_result.kit_signals['lend_priority_score'], float)
            self.assertGreater(kit_result.personal_audio_kit['_revision'], 0)

    def test_preference_changes_actual_business_selection(self):
        kit_changes = {'priority_desk': 'support-desk'}
        self.assertEqual(self.ordered(options=kit_changes).found[0].personal_audio_kit['desk'], 'support-desk')
