from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from ..contracts import Rejected, finite
from .contracts import LoanTicket, SUBJECT_FIELD


def title_row(item):
    return {SUBJECT_FIELD: item.key, 'receiver_title': item.personal_audio_kit['receiver_title'], 'row_version': item.personal_audio_kit['_revision'],
            'recall_channels': list(item.kit_channels), 'order_score': item.kit_signals['lend_priority_score']}


def cash(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def reconcile_reasons(kit_options, screened, kit_context, kit_selection):
    kit_rejections = Counter(screened.kit_rejections)
    kit_rejections.update(kit_context.held)
    kit_rejections.update(kit_selection.holds)
    if kit_options.malformed:
        kit_rejections['unindexable-label'] += kit_options.malformed
    return dict(sorted(kit_rejections.items()))


def kit_proof_marker(kit_match):
    return { 'context': kit_match.kit_signals['lend_observation_mode'], 'checks': list(kit_match.kit_signals.get('checks', ())) }


def handoff_note(kit_edition, kit_query, items, kit_rejections):
    messages = kit_edition.kit_rules.get('lend_handoff_directory', {})
    if not isinstance(messages, dict):
        raise Rejected('invalid-handoff-rules', 'handoff_messages must be an object')
    if items:
        return None
    action = None
    if kit_query.write_loan_ticket in messages:
        action = messages[kit_query.write_loan_ticket]
    else:
        for code, _ in Counter(kit_rejections).most_common():
            if code in messages:
                action = messages[code]
                break
    if action is None:
        action = messages.get('default')
    if action is None:
        return None
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not 0 < len(value) < 200 for value in action.values()
    ):
        raise Rejected('invalid-handoff-rules', 'a handoff requires a team and action')
    return action


def format_loan_ticket(kit_selection, kit_query, kit_edition):
    packages = []
    kit_quote_window = finite(kit_edition.kit_rules.get('quote_valid_for', 600), 'quote_valid_for', 1, 86400)
    horizon = kit_query.receiver_pickup_need.kit_as_of + int(kit_quote_window)
    for slot, item in enumerate(kit_selection.found, 1):
        kit_valid_to = min(horizon, item.kit_signals.get('expires', item.personal_audio_kit['personal_audio_kit_live_until']))
        due = item.personal_audio_kit.get('safe_until', kit_valid_to)
        if type(due) is int:
            kit_valid_to = min(kit_valid_to, due)
        if kit_valid_to <= kit_query.receiver_pickup_need.kit_as_of:
            continue
        kit_response = title_row(item) | kit_proof_marker(item) | {
            'position': slot, 'available_quantity': item.kit_signals.get('lend_clearance_quantity'),
            'personal_audio_kit_live_until': kit_valid_to, 'pickup_area': item.personal_audio_kit['area']}
        if 'expense' in item.kit_signals:
            kit_response['estimated_fee'] = cash(item.kit_signals['expense'])
        if 'measured_value' in item.kit_signals:
            kit_response['inspection_measure'] = item.kit_signals['measured_value']
        packages.append(kit_response)
    return LoanTicket(packages, {'quote_expires_by': horizon, 'stock_reserved': False})


def document_kit_evidence(records, selected):
    decisions = {kit_match.key: kit_match for kit_match in selected}
    for item in records:
        handle = item[SUBJECT_FIELD]
        kit_verified = decisions.get(handle)
        if kit_verified is None:
            raise Rejected('unknown-kit-decision', 'a receipt refers to a record outside the selected set', 500)
        lineage = kit_verified.kit_signals.get('personal_audio_kit_evidence', [])
        value = kit_verified.kit_signals.get('usable_minutes')
        if value is None:
            continue
        kit_version = kit_verified.kit_signals['lend_rules_release']
        item['kit_context'] = {
            'usable_minutes': value, 'unit': kit_verified.kit_signals['lend_measure_unit'],
            'rules_revision': kit_version, 'source_observations': lineage,
        }


def plan_borrowing_report(kit_docket, kit_selection, kit_query, kit_edition):
    selected = {kit_match.key: kit_match for kit_match in kit_selection.found}
    counter_capacity = {}
    for slip in kit_docket.items:
        kit = selected[slip[SUBJECT_FIELD]]
        pickup = kit.personal_audio_kit['desk']
        total = counter_capacity.setdefault(pickup, {'collection_units': 0, 'wait_seconds': None})
        total['collection_units'] += int(kit.kit_signals['lend_clearance_quantity'])
        delay = kit.kit_signals['collection_walk']
        total['wait_seconds'] = delay if total['wait_seconds'] is None else min(delay, total['wait_seconds'])
    return {'collection_counters': counter_capacity, 'requested_units': max(1, kit_query.kit_minimum), 'venue': kit_query.kit_area}



def kit_release_consistency(items, kit_edition_id):
    superseded = []
    for item in items:
        updated = item['row_version']
        if updated > kit_edition_id:
            raise Rejected('future-receipt-row', 'a result cannot refer to a row from a future publication', 500)
        if updated < kit_edition_id:
            superseded.append(item[SUBJECT_FIELD])
    return {'unchanged_kit_keys': sorted(superseded), 'last_rule_release': kit_edition_id}
