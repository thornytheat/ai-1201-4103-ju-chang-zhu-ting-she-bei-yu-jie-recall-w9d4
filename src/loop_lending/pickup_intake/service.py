from ..contracts import Rejected
from .contracts import ReceiverPickupNeedQuery, allow_required_terms, read_receiver_pickup_need, review_areas, start
from .formulation import apply, dictionary


def review_lend_dictionary(kit_rules):
    dictionary(kit_rules)
    review_areas(kit_rules)
    allow_required_terms(frozenset(), kit_rules)


def parse_kit_query(receiver_pickup_need, kit_rules):
    kit_draft, required = start(receiver_pickup_need, kit_rules)
    apply(kit_draft, receiver_pickup_need, kit_rules)
    allowed = review_areas(kit_rules)
    allow_required_terms(required, kit_rules)
    if kit_draft.kit_area and allowed and kit_draft.kit_area not in allowed:
        raise Rejected('unknown-area', f'{kit_draft.kit_area} is outside published coverage')
    if not kit_draft.kit_terms and not kit_draft.write_loan_ticket:
        raise Rejected('empty-terms', 'query contains no searchable terms')
    unique_terms = tuple(dict.fromkeys(kit_draft.kit_terms))
    if len(unique_terms) > 48:
        raise Rejected('too-many-terms', 'at most 48 distinct search terms are allowed')
    return ReceiverPickupNeedQuery(receiver_pickup_need, unique_terms, kit_draft.kit_area, kit_draft.kit_minimum, required,
                       tuple(kit_draft.kit_changes), kit_draft.endpoints, kit_draft.followup, kit_draft.write_loan_ticket, read_receiver_pickup_need(receiver_pickup_need.options))
