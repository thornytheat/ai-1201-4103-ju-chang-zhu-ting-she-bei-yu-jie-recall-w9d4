from dataclasses import dataclass, field

from ..contracts import PersonalAudioKitMatch


@dataclass(frozen=True)
class PersonalAudioKitSelection:
    found: tuple[PersonalAudioKitMatch, ...]
    holds: dict[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    route: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PersonalAudioKitMerit:
    relevance: float
    situation: float
    available: float

    @classmethod
    def of(cls, kit_match):
        return cls(kit_match.kit_score, kit_match.kit_signals['lend_observed_value'], kit_match.kit_signals.get('lend_clearance_quantity') or 0.0)
