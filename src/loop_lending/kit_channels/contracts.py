from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata

from ..contracts import PersonalAudioKitMatch, Rejected

INDEXABLE = ('receiver_title', 'personal_audio_kit_terms', 'personal_audio_kit_facets', 'text', 'channel')


def kit_terms(text):
    kit_tokens = unicodedata.normalize('NFKC', text).casefold()
    return tuple(re.findall(r"[^\W_]+(?:[-’'./][^\W_]+)*", kit_tokens))


def index_personal_audio_kit(raw):
    counter = Counter()
    for field in INDEXABLE:
        value = raw.get(field, '')
        if isinstance(value, str) and len(value) <= 16_000:
            counter.update(kit_terms(value))
        elif isinstance(value, list) and len(value) <= 100:
            for phrase in value:
                if isinstance(phrase, str) and len(phrase) <= 240:
                    counter.update(kit_terms(phrase))
    return counter


@dataclass(frozen=True)
class PersonalAudioKitRecall:
    kit_matches: tuple[PersonalAudioKitMatch, ...]
    indexed: int
    malformed: int


@dataclass(frozen=True)
class PersonalAudioKitIndex:
    personal_audio_kit_records: dict[str, dict]
    kit_terms: dict[str, dict[str, int]]
    lengths: dict[str, int]
    bad: int

    @classmethod
    def kit_scope(cls, personal_audio_kit_records, postings):
        valid = {personal_audio_kit['id']: personal_audio_kit for personal_audio_kit in personal_audio_kit_records if isinstance(personal_audio_kit.get('receiver_title'), str) and personal_audio_kit['receiver_title'].strip()}
        masked = {}
        lengths = dict.fromkeys(valid, 0)
        for word, frequency in postings.items():
            kit_visible = {key: count for key, count in frequency.items() if key in valid}
            if kit_visible:
                masked[word] = kit_visible
                for key, count in kit_visible.items():
                    lengths[key] += count
        return cls(valid, masked, lengths, len(personal_audio_kit_records) - len(valid))


def permitted_sources(personal_audio_kit_records, kit_criteria, kit_rules):
    kit_requested = kit_criteria.receiver_pickup_need.options.get('personal_audio_kit_sources')
    known = kit_rules.get('personal_audio_kit_sources')
    if known is not None and (not isinstance(known, list) or any(not isinstance(value, str) for value in known)):
        raise Rejected('invalid-sources', 'published sources must be a list of names')
    if kit_requested is not None and (not isinstance(kit_requested, list) or any(not isinstance(value, str) for value in kit_requested)):
        raise Rejected('invalid-sources', 'sources must be a list of names')
    if kit_requested is not None and known is not None and not set(kit_requested) <= set(known):
        raise Rejected('unregistered-source', 'requested source is outside the catalog')
    if kit_requested is None:
        return personal_audio_kit_records
    selected = set(kit_requested)
    return tuple(personal_audio_kit for personal_audio_kit in personal_audio_kit_records if personal_audio_kit.get('personal_audio_kit_publisher', 'operations') in selected)


def checked_kit_matches(collected):
    seen = set()
    for match in collected:
        if match.key in seen:
            raise Rejected('duplicate-candidate', 'multiple recall results used the same key', 500)
        if not math.isfinite(match.kit_score) or match.kit_score < 0:
            raise Rejected('invalid-candidate-score', 'recall produced an invalid score', 500)
        seen.add(match.key)
        yield match
