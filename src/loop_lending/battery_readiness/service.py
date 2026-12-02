from collections import Counter

from ..contracts import Rejected
from .contracts import PersonalAudioKitContext, PersonalAudioKitHold
from .observations import kit_observation_window, lend_feature, verify_kit_provenance, bind_lend_observation 





def context_for_personal_audio_kits(kit_matches, kit_criteria, kit_edition, traffic):
    kit_routing = {}
    screened = []
    holds = Counter()
    for kit_match in kit_matches:
        try:
            if not kit_observation_window(kit_match, kit_edition, kit_criteria.receiver_pickup_need):
                holds['business-reading-too-old'] += 1
                continue
            proved, kit_reason = verify_kit_provenance(kit_match, kit_edition, kit_criteria)
            value = PersonalAudioKitHold(kit_reason) if kit_reason else lend_feature(kit_match, kit_criteria, kit_edition, kit_routing)
            if not isinstance(value, PersonalAudioKitHold):
                value = bind_lend_observation(value, kit_criteria, kit_edition)
            if proved is not None and not isinstance(value, PersonalAudioKitHold):
                value = value.enrich(provenance=proved)
        except Rejected as write_loan_ticket:
            value = PersonalAudioKitHold('malformed-' + write_loan_ticket.code.removeprefix('invalid-'))
        if isinstance(value, PersonalAudioKitHold):
            holds[value.code] += 1
        else:
            screened.append(value)
    return PersonalAudioKitContext(tuple(screened), dict(holds), kit_routing)
