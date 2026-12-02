from collections import defaultdict
from math import log1p

from ..contracts import PersonalAudioKitMatch, Rejected, finite, words
from .contracts import kit_terms


def cap(rules):
    value = rules.get('recall_limit', 100)
    if type(value) is not int or not 1 <= value <= 300:
        raise Rejected('invalid-recall-limit', 'recall_limit must be between 1 and 300')
    return value


def ordered(values):
    return sorted(values, key=lambda kit_option: (-kit_option.kit_score, kit_option.key))


def minimum_coverage(size, rules):
    ratio = finite(rules.get('minimum_coverage', 0.45), 'minimum_coverage', 0.01, 1.0)
    return max(1, int(size * ratio + 0.99999999))


def kit_phrase_exclusions(kit_query, candidate_words):
    raw = kit_query.receiver_pickup_need.options.get('exclude_terms', [])
    kit_blocked = {word for phrase in words(raw, 'exclude_terms') for word in kit_terms(phrase)}
    return bool(kit_blocked & set(candidate_words))


def lexical_scores(kit_query_value, kit_index, kit_rules):
    if not kit_index.personal_audio_kit_records:
        return {}
    total = len(kit_index.personal_audio_kit_records)
    mean = max(1, sum(kit_index.lengths.values()) / total)
    kit_matches = defaultdict(dict)
    for word in kit_query_value:
        occurrences = kit_index.kit_terms.get(word, {})
        if not occurrences:
            continue
        idf = log1p((total - len(occurrences) + 0.5) / (len(occurrences) + 0.5))
        for key, count in occurrences.items():
            normalization = 1.2 * (0.25 + 0.75 * kit_index.lengths[key] / mean)
            kit_matches[key][word] = idf * count * 2.2 / (count + normalization)
    needed = minimum_coverage(len(kit_query_value), kit_rules)
    return {key: sum(values.values()) for key, values in kit_matches.items() if len(values) >= needed}


def reciprocal(lanes, smoothing):
    combined = defaultdict(list)
    for name, kit_matches in lanes.items():
        for select_kit_matches, kit_match in enumerate(ordered(kit_matches), 1):
            combined[kit_match.key].append((name, 1 / (smoothing + select_kit_matches)))
    return combined


def find_personal_audio_kits(kit_query, kit_index, kit_rules):
    lexical = lexical_scores(kit_query.kit_terms, kit_index, kit_rules)
    intent = set(kit_query.kit_terms) | set(kit_query.required)
    channels = []
    for key, personal_audio_kit in kit_index.personal_audio_kit_records.items():
        facets = personal_audio_kit.get('personal_audio_kit_facets', [])
        if not isinstance(facets, list) or not all(isinstance(tag, str) for tag in facets):
            continue
        labels = set(word for tag in facets for word in kit_terms(tag))
        intersection = labels & intent
        if intersection:
            channels.append(PersonalAudioKitMatch(personal_audio_kit, 1000 * len(intersection) / len(labels | intent), ('facet',)))
    keyword = [PersonalAudioKitMatch(kit_index.personal_audio_kit_records[key], kit_score, ('text',)) for key, kit_score in lexical.items()]
    smoothing = finite(kit_rules.get('fusion_smoothing', 12), 'fusion_smoothing', 1, 60)
    votes = reciprocal({'text': keyword, 'facet': channels}, smoothing)
    return ordered(PersonalAudioKitMatch(kit_index.personal_audio_kit_records[key], sum(weight for _, weight in sources),
                       tuple(name for name, _ in sources)) for key, sources in votes.items())


def personal_audio_kit_sources(personal_audio_kit_records, request, rules):
    choices = request.options.get('receiver_standard_filter', [])
    if not isinstance(choices, list) or any(not isinstance(value, str) for value in choices):
        raise Rejected('invalid-kit-origin', 'origin selection must be a list of codes')
    stations = rules.get('plan_borrowing_stations', [])
    permitted = rules.get('plan_borrowing_sources', [])
    if not isinstance(stations, list) or not isinstance(permitted, list):
        raise Rejected('invalid-kit-provenance', 'publication must register its sources')
    if choices and not set(choices) <= set(stations):
        raise Rejected('unregistered-kit-origin', 'the selected origin is outside current coverage')
    if not choices and not permitted:
        return personal_audio_kit_records
    return tuple(item for item in personal_audio_kit_records
                 if (not choices or item.get('receiver_standard') in choices)
                 and (not permitted or item.get('pickup_counter') in permitted))



def kit_field_presence(records, input):
    kit_requested = input.options.get('kit_required_fields', [])
    if not isinstance(kit_requested, list) or len(kit_requested) > 8 or any(not isinstance(key, str) for key in kit_requested):
        raise Rejected('invalid-required-fields', 'required_fields needs up to eight names')
    required = frozenset(kit_requested)
    if not required:
        return records
    supported = frozenset(('battery_charge_pct', 'duration_charge_minutes', 'assistive_channel_count', 'collection_walk_seconds'))
    if not required <= supported:
        raise Rejected('invalid-required-fields', 'only known operational fields can be required')
    return tuple(personal_audio_kit for personal_audio_kit in records if all(personal_audio_kit.get(key) is not None for key in required))
