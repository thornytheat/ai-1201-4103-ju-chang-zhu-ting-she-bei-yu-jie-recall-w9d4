from dataclasses import dataclass, field

from ..contracts import PersonalAudioKitMatch


@dataclass(frozen=True)
class PersonalAudioKitContext:
    kit_matches: tuple[PersonalAudioKitMatch, ...]
    held: dict[str, int]
    kit_decision: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PersonalAudioKitReading:
    value: float
    observed_at: int
    kit_version: int
    marker: str


@dataclass(frozen=True)
class PersonalAudioKitHold:
    code: str
