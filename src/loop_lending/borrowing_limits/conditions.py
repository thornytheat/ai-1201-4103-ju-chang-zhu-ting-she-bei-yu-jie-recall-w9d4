from ..contracts import Rejected, finite, identifier, integer, words
from .contracts import PersonalAudioKitClearance


def row_status(personal_audio_kit, kit_query):
    if personal_audio_kit.get('kit_life') != 'open':
        return 'closed-record' if personal_audio_kit.get('kit_life') in ('closed', 'paused', 'withdrawn') else 'malformed-state'
    kit_begin = integer(personal_audio_kit.get('personal_audio_kit_live_from'), 'personal_audio_kit_live_from')
    end = integer(personal_audio_kit.get('personal_audio_kit_live_until'), 'personal_audio_kit_live_until')
    if kit_begin >= end:
        return 'invalid-effective-window'
    if not kit_begin <= kit_query.receiver_pickup_need.kit_as_of < end:
        return 'outside-effective-window'
    if personal_audio_kit.get('area') != kit_query.kit_area and personal_audio_kit.get('area') != '*':
        return 'out-of-area'
    if kit_query.required:
        kit_recorded = {value.casefold() for value in words(personal_audio_kit.get('personal_audio_kit_facets'), 'personal_audio_kit_facets')}
        if not kit_query.required <= kit_recorded:
            return 'missing-requested-tag'
    flags = words(personal_audio_kit.get('personal_audio_kit_restrictions', []), 'personal_audio_kit_restrictions')
    if 'suspended' in flags:
        return 'suspended-record'
    if 'administrative-hold' in flags:
        return 'administrative-hold'
    return None


def check_kit_eligibility(personal_audio_kit, kit_query, kit_rules):
    try:
        failure = row_status(personal_audio_kit, kit_query)
        if failure:
            return PersonalAudioKitClearance(failure)
        holds = review_holds(personal_audio_kit, kit_query, kit_rules)
        if holds:
            return PersonalAudioKitClearance('operator-hold', details=holds)
        protection = clearance_record(personal_audio_kit, kit_query, kit_rules)
        if protection:
            return PersonalAudioKitClearance(protection)
        kit_constraints = inspect_kit_requirements(personal_audio_kit, kit_query.kit_constraints)
        if kit_constraints:
            return PersonalAudioKitClearance('outside-kit-measurements', details=kit_constraints)
        needed = kit_query.receiver_pickup_need.options.get('duration_seconds', 0)
        if needed:
            needed = integer(needed, 'duration_seconds', 1, 86400)
            battery = finite(personal_audio_kit.get('battery_charge_pct'), 'battery_charge_pct', 0, 100)
            capacity = finite(personal_audio_kit.get('duration_charge_minutes'), 'duration_charge_minutes', 0, 500)
            if capacity * battery * 0.60 < needed:
                return PersonalAudioKitClearance('battery-duration-shortfall')
        return kit_conditions(personal_audio_kit, kit_query, kit_rules)
    except Rejected as error:
        return PersonalAudioKitClearance('malformed-' + error.code.removeprefix('invalid-'))


def request_flag(options, name):
    value = options.get(name, False)
    if type(value) is not bool:
        raise Rejected('invalid-boolean', f'{name} must be boolean')
    return value


def served_capacity(personal_audio_kit, total_label, deduction_labels):
    stock = integer(personal_audio_kit.get(total_label), total_label, maximum=100_000)
    deductions = tuple(integer(personal_audio_kit.get(label, 0), label, maximum=100_000) for label in deduction_labels)
    if sum(deductions) > stock:
        return None
    return stock - sum(deductions)


def review_holds(personal_audio_kit, kit_query, kit_rules):
    holds = personal_audio_kit.get('personal_audio_kit_holds', [])
    if not isinstance(holds, list) or len(holds) > 64:
        raise Rejected('invalid-review-holds', 'review_holds must list time-bounded holds')
    kit_active = []
    for kit_entry in holds:
        if not isinstance(kit_entry, dict):
            raise Rejected('invalid-review-hold', 'review hold must be an object')
        start = integer(kit_entry.get('from'), 'review hold start')
        until = integer(kit_entry.get('until'), 'review hold end')
        if start >= until:
            raise Rejected('invalid-review-hold', 'invalid review hold interval')
        code = identifier(kit_entry.get('code'), 'review hold code')
        scope = kit_entry.get('audience', 'all')
        if scope not in ('all', 'public', 'operators'):
            raise Rejected('invalid-review-hold', 'unrecognized review hold audience')
        operator = kit_query.receiver_pickup_need.actor.administrator
        applicable = scope == 'all' or (scope == 'operators' and operator) or (scope == 'public' and not operator)
        if applicable and start <= kit_query.receiver_pickup_need.kit_as_of < until:
            kit_active.append(code)
    return tuple(sorted(set(kit_active)))


def clearance_record(personal_audio_kit, kit_query, kit_rules):
    wanted = kit_rules.get('clearance_version')
    if wanted is None:
        return None
    required = integer(wanted, 'clearance_version', kit_minimum=1, maximum=10_000)
    kit_stamp = personal_audio_kit.get('personal_audio_kit_approval')
    if not isinstance(kit_stamp, dict) or kit_stamp.get('schema') != required:
        return 'clearance-version-unavailable'
    write_loan_ticket = integer(kit_stamp.get('issued'), 'clearance issue time')
    expiry = integer(kit_stamp.get('expires'), 'clearance expiry time')
    if not write_loan_ticket <= kit_query.receiver_pickup_need.kit_as_of < expiry:
        return 'clearance-expired'
    issuers = words(kit_rules.get('clearance_issuers', []), 'clearance_issuers')
    if issuers and kit_stamp.get('issuer') not in issuers:
        return 'clearance-issuer-unrecognized'
    return None


def kit_conditions(personal_audio_kit, kit_query, kit_rules):
    if personal_audio_kit.get('fulfillment') != 'enabled':
        return PersonalAudioKitClearance('fulfillment-disabled')
    if personal_audio_kit.get('stop_sale') is not False:
        return PersonalAudioKitClearance('stop-sale')
    cap = served_capacity(personal_audio_kit, 'on_hand', ('reserved', 'quarantined'))
    if cap is None:
        return PersonalAudioKitClearance('inconsistent-inventory')
    if cap < max(1, kit_query.kit_minimum):
        return PersonalAudioKitClearance('insufficient-available-units')
    requirement = kit_query.receiver_pickup_need.options.get('pickup_mode')
    supports = words(personal_audio_kit.get('pickup_modes', []), 'pickup_modes')
    if requirement is not None and (not isinstance(requirement, str) or requirement not in supports):
        return PersonalAudioKitClearance('pickup-mode-unavailable')
    kit_floor = integer(personal_audio_kit.get('safe_until', 0), 'safe_until')
    buffer = integer(kit_rules.get('return_buffer', 0), 'return_buffer', maximum=172_800)
    if kit_floor <= kit_query.receiver_pickup_need.kit_as_of + buffer:
        return PersonalAudioKitClearance('fulfillment-safety-window')
    return PersonalAudioKitClearance(quantity=float(cap), details=('stock-confirmed',))


BATTERY_MEASURES = {'battery_charge_pct': (100.0, 'min'), 'duration_charge_minutes': (500.0, 'min'), 'assistive_channel_count': (24.0, 'min'), 'collection_walk_seconds': (1800.0, 'max')}


def inspect_kit_requirements(kit_option, kit_requirements):
    failed = []
    for field, bound in kit_requirements.items():
        kit_width, direction = BATTERY_MEASURES[field]
        measured = finite(kit_option.get(field), field, 0, kit_width)
        if direction == 'min' and measured < bound:
            failed.append(field)
        if direction == 'max' and measured > bound:
            failed.append(field)
    return tuple(failed)
