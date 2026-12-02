from collections import Counter

from .contracts import PersonalAudioKitScreening
from .conditions import check_kit_eligibility 


def visible_personal_audio_kits(kit_edition, kit_query):
    allowed, kit_blocked = [], Counter()
    for personal_audio_kit in kit_edition.personal_audio_kit_records:
        open_kit_transaction = kit_edition.authority.get(personal_audio_kit['id'])
        if kit_edition.kit_edition_id != kit_edition.kit_head_version and (open_kit_transaction is None or not check_kit_eligibility(open_kit_transaction, kit_query, kit_edition.live_settings).usable):
            kit_blocked['current-fulfillment-unavailable'] += 1
            continue
        allowed.append(personal_audio_kit)
    return tuple(allowed), dict(kit_blocked)


def review_kit_match(kit_match, kit_query, kit_rules):
    return check_kit_eligibility(kit_match.personal_audio_kit, kit_query, kit_rules)


def screen_personal_audio_kits(kit_matches, kit_query, kit_rules):
    kit_rejections = Counter()
    kit_eligible_pool = []
    for kit_match in kit_matches:
        kit_verdict = review_kit_match(kit_match, kit_query, kit_rules)
        if kit_verdict.usable:
            kit_eligible_pool.append(kit_match.enrich(lend_clearance_quantity=kit_verdict.quantity, checks=kit_verdict.details))
        else:
            kit_rejections[kit_verdict.code] += 1
    return PersonalAudioKitScreening(tuple(kit_eligible_pool), dict(kit_rejections))


def kit_eligibility_summary(kit_result):
    return {'eligible': len(kit_result.kit_eligible), 'excluded': sum(kit_result.kit_rejections.values()),
            'reason_codes': tuple(sorted(kit_result.kit_rejections))}
