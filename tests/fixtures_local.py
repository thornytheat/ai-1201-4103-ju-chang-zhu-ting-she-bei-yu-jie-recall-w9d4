from tempfile import TemporaryDirectory
import json
from pathlib import Path
from unittest import TestCase

from loop_lending.contracts import PersonalAudioKitReader, ReceiverPickupNeed
from loop_lending.portal import PersonalAudioKitDesk
from loop_lending.pickup_intake.service import parse_kit_query

SAMPLE = Path(__file__).resolve().parents[1] / 'sample_data' / 'field_catalog.json'


class CatalogCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'catalog.state'
        self.portal = PersonalAudioKitDesk(self.path)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.request = self.sample['request']
        self.kit_as_of = self.request['at']
        self.reader = PersonalAudioKitReader('default-reader', ('public',))
        self.portal.seed(SAMPLE)
        self.kit_edition = self.portal.kit_registry.kit_snapshot()
        self.first = self.sample['initial']['upsert'][0]

    def kit_request_body(self, **kit_changes):
        original = dict(self.request)
        for external, internal in (('query', 'kit_query_value'), ('at', 'kit_as_of'), ('revision', 'kit_edition_id')):
            if internal in kit_changes:
                kit_changes[external] = kit_changes.pop(internal)
        if 'options' in kit_changes:
            kit_changes['options'] = original['options'] | kit_changes['options']
        return original | kit_changes

    def parse_kit_query(self, **kit_changes):
        return parse_kit_query(ReceiverPickupNeed.from_body(self.kit_request_body(**kit_changes), self.reader), self.kit_edition.kit_rules)

    def perform(self, **kit_changes):
        return self.portal.search(self.kit_request_body(**kit_changes), self.reader)

    def amend_kit(self, kit_edition_id=1, **kit_changes):
        if 'kit_rules' in kit_changes:
            kit_changes['settings'] = kit_changes.pop('kit_rules')
        return self.portal.kit_registry.publish({'base': kit_edition_id, 'operation_id': f'change-{kit_edition_id}'} | kit_changes)

    def kit_record(self, kit_position=0):
        key = self.sample['initial']['upsert'][kit_position]['id']
        return next(personal_audio_kit for personal_audio_kit in self.kit_edition.personal_audio_kit_records if personal_audio_kit['id'] == key)
