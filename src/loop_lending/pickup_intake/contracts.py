from dataclasses import dataclass, field

from ..contracts import ReceiverPickupNeed, Rejected, finite, words

AREA = 'venue'


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class ReceiverPickupNeedQuery:
    receiver_pickup_need: ReceiverPickupNeed
    kit_terms: tuple[str, ...]
    kit_area: str
    kit_minimum: float
    required: frozenset[str]
    kit_changes: tuple[dict, ...] = ()
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_loan_ticket: str | None = None
    kit_constraints: dict[str, float] = field(default_factory=dict)


@dataclass
class ReceiverPickupNeedDraft:
    text: str
    kit_area: str
    kit_minimum: float
    kit_terms: tuple[str, ...] = ()
    kit_changes: list[dict] = field(default_factory=list)
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_loan_ticket: str | None = None


def start(receiver_pickup_need, rules):
    kit_chosen = receiver_pickup_need.options.get(AREA, rules.get('venue_default', ''))
    if not isinstance(kit_chosen, str) or len(kit_chosen.strip()) > 64:
        raise Rejected('invalid-area', f'{AREA} must be a short string')
    kit_minimum = finite(receiver_pickup_need.options.get('minimum', 0), 'minimum', maximum=100_000)
    required = words(receiver_pickup_need.options.get('receiver_pickup_need_requires', []), 'receiver_pickup_need_requires')
    return ReceiverPickupNeedDraft(receiver_pickup_need.text, kit_chosen.strip().casefold(), kit_minimum), frozenset(tag.casefold() for tag in required)


def review_areas(kit_rules):
    areas = kit_rules.get('venue_coverage', [])
    if not isinstance(areas, list) or len(areas) > 100:
        raise Rejected('invalid-areas', 'areas must be a bounded list')
    normal = [value.strip().casefold() for value in words(areas, 'venue_coverage')]
    if len(set(normal)) != len(normal) or any(len(value) > 64 for value in normal):
        raise Rejected('invalid-areas', 'area names must be distinct after normalization')
    if areas != normal:
        raise Rejected('invalid-areas', 'published areas must use their canonical lowercase names')
    default = kit_rules.get('venue_default', '')
    if normal and default not in normal:
        raise Rejected('invalid-default-area', 'default_area must belong to published coverage')
    return normal


def allow_required_terms(required, kit_rules):
    if 'receiver_pickup_need_allowed_facets' not in kit_rules:
        return
    allowed = {tag.casefold() for tag in words(kit_rules['receiver_pickup_need_allowed_facets'], 'receiver_pickup_need_allowed_facets')}
    if not required <= allowed:
        raise Rejected('invalid-required-tag', 'one or more constraints are outside this catalog')


RECEIVER_PICKUP_NEED = {'battery_charge_pct': (100.0, 'min'), 'duration_charge_minutes': (500.0, 'min'), 'assistive_channel_count': (24.0, 'min'), 'collection_walk_seconds': (1800.0, 'max')}


def read_receiver_pickup_need(options):
    kit_payload = options.get('receiver_pickup_need', {})
    if not isinstance(kit_payload, dict):
        raise Rejected('invalid-kit-requirements', 'supply requirements as named measurements')
    unknown = kit_payload.keys() - RECEIVER_PICKUP_NEED.keys()
    if unknown:
        raise Rejected('unsupported-kit-measurement', 'unrecognized measures: ' + ', '.join(sorted(unknown)))
    return {name: finite(value, name, maximum=RECEIVER_PICKUP_NEED[name][0])
            for name, value in kit_payload.items()}
