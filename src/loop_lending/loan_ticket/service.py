from hashlib import sha256

from ..contracts import encode
from .contracts import LoanTicketCounts, FALLBACK, READY, SUBJECT_FIELD, verify_kit_items
from .receipt import kit_release_consistency, format_loan_ticket, plan_borrowing_report, document_kit_evidence, handoff_note, reconcile_reasons


def write_loan_ticket(kit_edition, kit_query, kit_options, screened, kit_context, kit_selection):
    kit_docket = format_loan_ticket(kit_selection, kit_query, kit_edition)
    verify_kit_items(kit_docket.items, SUBJECT_FIELD)
    document_kit_evidence(kit_docket.items, kit_selection.found)
    kit_counts = LoanTicketCounts(kit_options.indexed, len(kit_options.kit_matches), len(screened.kit_eligible),
                      len(kit_context.kit_matches), len(kit_docket.items))
    kit_response = {'state': READY if kit_docket.items else FALLBACK, 'items': kit_docket.items,
                'release': kit_edition.kit_edition_id, 'live_release': kit_edition.kit_head_version, 'at': kit_query.receiver_pickup_need.kit_as_of,
                'request_id': kit_query.receiver_pickup_need.kit_token,
                'query_text': kit_query.receiver_pickup_need.text,
                'matched_terms': list(kit_query.kit_terms), 'rewrites': list(kit_query.kit_changes),
                'kit_processing_counts': kit_counts.as_dict(), 'reasons': reconcile_reasons(kit_options, screened, kit_context, kit_selection),
                'notes': list(kit_selection.notes)} | kit_docket.extra | plan_borrowing_report(kit_docket, kit_selection, kit_query, kit_edition)
    if kit_query.write_loan_ticket:
        kit_response['notes'].append(kit_query.write_loan_ticket)
    if not kit_docket.items and not kit_response['reasons'] and not kit_query.write_loan_ticket:
        kit_response['reasons']['no-match'] = 1
    action = handoff_note(kit_edition, kit_query, kit_docket.items, kit_response['reasons'])
    if action:
        kit_response['handoff'] = action
    kit_response.update(kit_release_consistency(kit_docket.items, kit_edition.kit_edition_id))
    kit_receipt_body = {field: value for field, value in kit_response.items() if field != 'request_id'}
    kit_response['receipt'] = sha256(encode(kit_receipt_body).encode()).hexdigest()[:24]
    return kit_response
