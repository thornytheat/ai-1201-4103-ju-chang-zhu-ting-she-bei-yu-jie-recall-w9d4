from dataclasses import dataclass

from ..contracts import PersonalAudioKitMatch


@dataclass(frozen=True)
class PersonalAudioKitScreening:
    kit_eligible: tuple[PersonalAudioKitMatch, ...]
    kit_rejections: dict[str, int]


@dataclass(frozen=True)
class PersonalAudioKitClearance:
    code: str | None = None
    quantity: float | None = None
    details: tuple[str, ...] = ()

    @property
    def usable(self):
        return self.code is None
