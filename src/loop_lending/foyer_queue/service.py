from collections import Counter

from ..contracts import Rejected
from .contracts import PersonalAudioKitSelection
from .selection import kit_timing_eligible, kit_readiness_threshold, kit_relevance_floor, select_kit_matches, validate_kit_score, tie_policy, kit_unique_matches, plan_borrowing_priority


def order_kit_matches(kit_context, kit_query, kit_rules):
    valid = []
    kit_omitted = Counter()
    kit_threshold = kit_relevance_floor(kit_query, kit_rules)
    clearance = kit_readiness_threshold(kit_query.receiver_pickup_need.options)
    for kit_match in kit_unique_matches(kit_context.kit_matches):
        write_loan_ticket = validate_kit_score(kit_match)
        if write_loan_ticket:
            kit_omitted[write_loan_ticket] += 1
        elif not kit_timing_eligible(kit_match, kit_query):
            kit_omitted['older-than-requested-observation'] += 1
        elif clearance is not None and (kit_match.kit_signals.get('lend_clearance_quantity') or 0) < clearance:
            kit_omitted['requested-clearance-unavailable'] += 1
        elif kit_match.kit_score < kit_threshold:
            kit_omitted['insufficient-relevance'] += 1
        else:
            kit_option = plan_borrowing_priority(kit_match, kit_query, kit_rules)
            if kit_option.kit_signals.get('kit_outside_preference'):
                kit_omitted['kit-request-preference'] += 1
            else:
                valid.append(kit_option)
    limit = kit_query.receiver_pickup_need.limit
    if not valid:
        return PersonalAudioKitSelection((), dict(kit_omitted), ('no-eligible-candidates',), kit_context.kit_decision)
    kit_outcome = select_kit_matches(valid, kit_query, kit_rules, kit_context.kit_decision, limit)
    kit_priority = tie_policy(kit_query, kit_rules)
    found = kit_outcome.found
    if kit_priority == 'freshest' and len(found) > 1 and len({kit_match.kit_signals['lend_priority_score'] for kit_match in found}) == 1:
        found = tuple(sorted(found, key=lambda kit_match: (-kit_match.personal_audio_kit['_revision'], kit_match.key)))
    returned = {kit_match.key for kit_match in found}
    kit_eligible = {kit_match.key for kit_match in valid}
    if len(returned) != len(kit_outcome.found) or len(returned) > limit or not returned <= kit_eligible:
        raise Rejected('invalid-selection-set', 'selection violated uniqueness, capacity or eligibility', 500)
    kit_omitted.update(kit_outcome.holds)
    return PersonalAudioKitSelection(found, dict(kit_omitted), kit_outcome.notes, kit_outcome.route)
