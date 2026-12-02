from dataclasses import dataclass
from hashlib import sha256

from ..contracts import Rejected, encode, identifier, integer, object_value, words


@dataclass(frozen=True)
class PersonalAudioKitAmendment:
    kit_version: int
    operation_id: str
    upserts: tuple[dict, ...]
    withdrawals: tuple[str, ...]
    revocations: tuple[str, ...]
    kit_rules: dict

    @classmethod
    def from_body(cls, kit_request_body):
        kit_request_body = object_value(kit_request_body, 'publication')
        unknown = kit_request_body.keys() - {'base', 'operation_id', 'upsert', 'remove', 'ban', 'settings'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported publication fields: ' + ', '.join(sorted(unknown)))
        personal_audio_kit_records = kit_request_body.get('upsert', [])
        if not isinstance(personal_audio_kit_records, list) or len(personal_audio_kit_records) > 3000:
            raise Rejected('invalid-rows', 'upsert must be a list of at most 3000 records')
        if any(not isinstance(personal_audio_kit, dict) for personal_audio_kit in personal_audio_kit_records):
            raise Rejected('invalid-rows', 'each row must be an object')
        kit_options = tuple(identifier(personal_audio_kit.get('id'), 'id') for personal_audio_kit in personal_audio_kit_records)
        withdrawn = tuple(identifier(key, 'remove') for key in words(kit_request_body.get('remove', []), 'remove'))
        banned = tuple(identifier(key, 'ban') for key in words(kit_request_body.get('ban', []), 'ban'))
        all_ids = (*kit_options, *withdrawn, *banned)
        if len(all_ids) != len(set(all_ids)):
            raise Rejected('overlapping-publication', 'an identifier may appear only once in an amendment')
        kit_rules = object_value(kit_request_body.get('settings', {}), 'settings')
        if not all_ids and not kit_rules:
            raise Rejected('empty-publication', 'an amendment requires at least one change')
        if any(key.startswith('_') for key in kit_rules):
            raise Rejected('invalid-settings', 'internal settings are reserved')
        for personal_audio_kit in personal_audio_kit_records:
            if any(key.startswith('_') for key in personal_audio_kit):
                raise Rejected('invalid-rows', 'internal row fields are reserved')
        return cls(integer(kit_request_body.get('base'), 'base'), identifier(kit_request_body.get('operation_id'), 'operation_id'),
                   tuple(personal_audio_kit_records), withdrawn, banned, kit_rules)


def kit_fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()
