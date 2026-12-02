from collections import Counter
import math

from ..contracts import Rejected, finite, integer
from .contracts import PersonalAudioKitSelection, PersonalAudioKitMerit


def top(kit_scored):
    return sorted(kit_scored, key=lambda kit_entry: (-kit_entry[0], kit_entry[1].key))


def kit_unique_matches(kit_matches):
    lookup = {}
    for kit_match in kit_matches:
        previous = lookup.get(kit_match.key)
        if previous is None or kit_match.kit_score > previous.kit_score:
            lookup[kit_match.key] = kit_match
    return list(lookup.values())


def quality(kit_match):
    relevant = PersonalAudioKitMerit.of(kit_match)
    return (relevant.relevance / (1 + relevant.relevance), relevant.situation,
            math.log1p(relevant.available) / 7)


def scaled(kit_score, kit_match):
    return kit_match.enrich(lend_priority_score=round(kit_score, 8))


def label(personal_audio_kit, key, default):
    raw = personal_audio_kit.get(key, default)
    return raw if isinstance(raw, str) and raw.strip() else default


def validate_kit_score(kit_match):
    if isinstance(kit_match.kit_score, bool) or not isinstance(kit_match.kit_score, (int, float)) or not math.isfinite(kit_match.kit_score) or kit_match.kit_score < 0:
        return 'invalid-relevance'
    strength = kit_match.kit_signals.get('lend_observed_value')
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
        return 'unusable-context-value'
    return None


def tie_policy(kit_query, kit_rules):
    preference = kit_query.receiver_pickup_need.options.get('tie_priority', 'stable-id')
    if preference not in ('stable-id', 'freshest'):
        raise Rejected('invalid-tie-priority', 'tie_priority must specify stable-id or freshest')
    return preference


def kit_relevance_floor(kit_query, kit_rules):
    if 'minimum_relevance' not in kit_query.receiver_pickup_need.options:
        return 0.0
    return finite(kit_query.receiver_pickup_need.options['minimum_relevance'], 'minimum_relevance', 0, 1_000_000)


def select_kit_matches(kit_matches, kit_query, kit_rules, kit_routing, limit):
    kit_counts = Counter()
    collection = []
    needed = integer(kit_query.receiver_pickup_need.options.get('duration_seconds', 0), 'listening duration', maximum=86400)
    direct_pickup = kit_query.receiver_pickup_need.options.get('priority_desk', 'main-desk')
    for receiver in kit_matches:
        actual = receiver.kit_signals.get('usable_minutes')
        if actual is not None and actual * 60 < needed:
            kit_counts['unconfirmed-playtime'] += 1
            continue
        if receiver.personal_audio_kit.get('desk') != direct_pickup and receiver.personal_audio_kit.get('staff_only') is True:
            kit_counts['special-collection-only'] += 1
            continue
        walk = finite(receiver.personal_audio_kit.get('collection_walk_seconds', 0), 'collection_walk_seconds', 0, 1800)
        urgency = 1 / (1 + walk / 120)
        stock = receiver.kit_signals.get('lend_clearance_quantity') or 0
        weight = receiver.kit_score + receiver.kit_signals['lend_observed_value'] * 0.3 + urgency * 0.18 + min(stock, 6) / 80
        if receiver.personal_audio_kit.get('desk') == direct_pickup:
            weight += 0.16
        collection.append((weight, receiver.enrich(collection_walk=round(walk))))
    grouped = tuple(scaled(kit_score, kit) for kit_score, kit in top(collection)[:limit])
    return PersonalAudioKitSelection(grouped, dict(kit_counts), ('usable-playtime-and-collection',), kit_routing)


def plan_borrowing_priority(kit_match, kit_query, kit_rules):
    kit_recorded = kit_match.kit_signals.get('usable_minutes')
    if kit_recorded is None:
        return kit_match
    preference = kit_query.receiver_pickup_need.options.get('plan_borrowing_preference')
    if preference is None:
        return kit_match
    wanted = finite(preference, 'plan_borrowing_preference', 0, 1_000_000)
    direction = -1
    deviation = direction * (kit_recorded - wanted)
    if deviation > 0:
        return kit_match.enrich(kit_outside_preference=True)
    relative = min(1.0, -deviation / max(1, wanted))
    return kit_match.enrich(kit_outside_preference=False,
                      kit_relative_preference=round(relative, 4))



def kit_timing_eligible(kit_record, kit_criteria):
    latest = kit_criteria.receiver_pickup_need.options.get('kit_computed_after')
    if latest is None:
        return True
    kit_threshold = integer(latest, 'kit_computed_after', kit_minimum=1)
    if kit_threshold > kit_criteria.receiver_pickup_need.kit_as_of:
        raise Rejected('future-ranking-cutoff', 'ranking freshness cutoff cannot be after the request')
    kit_stamp = kit_record.personal_audio_kit.get('plan_borrowing_updated_at')
    if not isinstance(kit_stamp, int):
        return False
    kit_observed = integer(kit_stamp, 'plan_borrowing_updated_at')
    return kit_threshold <= kit_observed <= kit_criteria.receiver_pickup_need.kit_as_of


def kit_readiness_threshold(options):
    value = options.get('kit_minimum_clearance')
    if value is None:
        return None
    return finite(value, 'kit_minimum_clearance', 0, 100_000)
