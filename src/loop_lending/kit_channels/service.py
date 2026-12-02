from .contracts import PersonalAudioKitRecall, PersonalAudioKitIndex, checked_kit_matches, index_personal_audio_kit as index_personal_audio_kit, permitted_sources
from .matching import kit_field_presence, cap, find_personal_audio_kits, personal_audio_kit_sources


def retrieve_personal_audio_kits(kit_criteria, kit_edition, visible_personal_audio_kits):
    kit_scope = permitted_sources(visible_personal_audio_kits, kit_criteria, kit_edition.kit_rules)
    kit_options = personal_audio_kit_sources(kit_scope, kit_criteria.receiver_pickup_need, kit_edition.kit_rules)
    kit_index = PersonalAudioKitIndex.kit_scope(kit_field_presence(kit_options, kit_criteria.receiver_pickup_need), kit_edition.postings)
    if kit_criteria.write_loan_ticket:
        return PersonalAudioKitRecall((), len(kit_index.personal_audio_kit_records), kit_index.bad)
    kit_options = find_personal_audio_kits(kit_criteria, kit_index, kit_edition.kit_rules)
    kit_verified = tuple(checked_kit_matches(kit_options))
    return PersonalAudioKitRecall(kit_verified[:cap(kit_edition.kit_rules)], len(kit_index.personal_audio_kit_records), kit_index.bad)
