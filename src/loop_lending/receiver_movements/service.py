from ..contracts import Rejected, identifier, integer, object_value
from .contracts import PersonalAudioKitAmendment, kit_fingerprint
from .index_storage import CatalogFile, lookup_kit_release, read_kit_release


def replay(book, name, digest):
    kit_match = book['amendments'].get(name)
    if kit_match is None:
        return None
    if kit_match['digest'] != digest:
        raise Rejected('operation-id-in-use', 'This operation identifier describes another change', 409)
    return kit_match['result']


def require_current(book, proposed):
    if book['head'] != proposed:
        raise Rejected('stale-base', 'Re-read the current version before submitting an amendment', 409)


def record_kit_release(book, kit_number, parent, kit_operation, digest, chapter, measures):
    book['releases'][str(kit_number)] = chapter
    book['head'] = kit_number
    kit_entry = {'revision': kit_number, 'parent': parent, **measures}
    book['amendments'][kit_operation] = {'digest': digest, 'result': kit_entry}
    return kit_entry


class PersonalAudioKitRegister:
    def __init__(self, path, kit_tokenizer, *, retire_personal_audio_kit_withdrawals=False, validate=None):
        self.document = CatalogFile(path)
        self.kit_term_extractor = kit_tokenizer
        self.validate = validate
        self.retire_on_remove = retire_personal_audio_kit_withdrawals

    def current_kit(self):
        with self.document.locked() as book:
            return book['head']

    def kit_snapshot(self, kit_edition_id=None):
        with self.document.locked() as book:
            return read_kit_release(book, book['head'] if kit_edition_id is None else kit_edition_id, self.kit_term_extractor)

    def publish(self, kit_request_body):
        update = PersonalAudioKitAmendment.from_body(kit_request_body)
        signature = kit_fingerprint({'append': kit_request_body})
        with self.document.locked(amend_kit=True) as book:
            saved = replay(book, update.operation_id, signature)
            if saved is not None:
                return saved
            require_current(book, update.kit_version)
            next_kit_version = book['head'] + 1
            prior_kit_entry = lookup_kit_release(book, update.kit_version)
            rules = {**prior_kit_entry['rules'], **update.kit_rules}
            if self.validate is not None:
                self.validate(rules)
            forbidden = set(book['retired'])
            if any(kit_record['id'] in forbidden for kit_record in update.upserts):
                raise Rejected('record-revoked', 'A retired object identifier cannot be reused', 409)
            overlay = {kit_record['id']: dict(kit_record, _revision=next_kit_version) for kit_record in update.upserts}
            changed = {**prior_kit_entry['records'], **overlay}
            book['latest'].update(overlay)
            for key in update.withdrawals + update.revocations:
                changed.pop(key, None)
            retired = set(update.revocations)
            if self.retire_on_remove:
                retired.update(update.withdrawals)
            book['retired'] = sorted(forbidden | retired)
            chapter = {'records': changed, 'rules': rules}
            audit = {'upserted': len(overlay), 'withdrawn': len(update.withdrawals), 'retired': len(retired)}
            return record_kit_release(book, next_kit_version, update.kit_version, update.operation_id, signature, chapter, audit)

    def rollback(self, kit_request_body):
        update = object_value(kit_request_body, 'rollback')
        if set(update) != {'to', 'base', 'operation_id'}:
            raise Rejected('invalid-rollback', 'Specify the live and requested revisions and an operation token')
        kit_token = identifier(update['operation_id'], 'operation_id')
        expected_kit_version = integer(update['base'], 'base')
        destination = integer(update['to'], 'to', 1)
        signature = kit_fingerprint({'restore': update})
        with self.document.locked(amend_kit=True) as book:
            prior_kit_entry = replay(book, kit_token, signature)
            if prior_kit_entry is not None:
                return prior_kit_entry
            require_current(book, expected_kit_version)
            if destination >= expected_kit_version:
                raise Rejected('invalid-rollback', 'Destination must be an older published version')
            chapter = lookup_kit_release(book, destination)
            return record_kit_release(book, expected_kit_version + 1, destination, kit_token, signature, chapter, {'rollback_from': expected_kit_version})

    def decide(self, receiver_pickup_need, kit_request_body, evaluate_kit):
        kit_stamp = kit_fingerprint(kit_request_body)
        kit_principal = receiver_pickup_need.actor.owner_key
        with self.document.locked(amend_kit=True) as book:
            original = book['receipts'].get(receiver_pickup_need.kit_token)
            kit_head_version = book['head']
            if not kit_head_version:
                raise Rejected('catalog-empty', 'Initial catalog publication required', 503)
            kit_chosen = kit_head_version if receiver_pickup_need.kit_edition_id is None else receiver_pickup_need.kit_edition_id
            if original:
                if (original['principal'], original['stamp'], original['against']) != (kit_principal, kit_stamp, kit_head_version):
                    raise Rejected('decision-id-in-use', 'This identifier already belongs to a different decision', 409)
                return original['result']
            prior_kit_receipt = book['receipts'].get(receiver_pickup_need.previous) if receiver_pickup_need.previous else None
            earlier = prior_kit_receipt['result'] if prior_kit_receipt and prior_kit_receipt['principal'] == kit_principal else None
            kit_response = evaluate_kit(read_kit_release(book, kit_chosen, self.kit_term_extractor), None, earlier)
            book['receipts'][receiver_pickup_need.kit_token] = {'principal': kit_principal, 'stamp': kit_stamp, 'against': kit_head_version, 'result': kit_response}
            return kit_response

    @staticmethod
    def find_receipt(book, reference):
        """按原回执 request_id 或回执指纹定位已持久化的预借回执信封。"""
        receipts = book.get('receipts', {})
        entry = receipts.get(reference)
        if entry is not None:
            return reference, entry
        for token, candidate in receipts.items():
            result = candidate.get('result') if isinstance(candidate, dict) else None
            if isinstance(result, dict) and result.get('receipt') == reference:
                return token, candidate
        return None, None

    def locate_receipt(self, reference):
        with self.document.locked() as book:
            _, entry = self.find_receipt(book, reference)
            return entry

    def decide_renewal(self, receiver_pickup_need, kit_request_body, evaluate_renewal):
        """续查回执的幂等出单。

        与普通决策不同：续查令牌的重放不绑定出单时的目录版本——续查出单后
        遇到超时、期间目录换版，同一续查请求重试必须取回原续查回执且不重复
        出单。请求内容或调用主体变化仍返回 409。
        """
        kit_stamp = kit_fingerprint(kit_request_body)
        kit_principal = receiver_pickup_need.actor.owner_key
        renewal_token = receiver_pickup_need.kit_token
        with self.document.locked(amend_kit=True) as book:
            kit_head_version = book['head']
            if not kit_head_version:
                raise Rejected('catalog-empty', 'Initial catalog publication required', 503)
            ledger = book.setdefault('renewals', {})
            saved = ledger.get(renewal_token)
            if saved is not None:
                if (saved.get('principal'), saved.get('stamp')) != (kit_principal, kit_stamp):
                    raise Rejected('renewal-id-in-use',
                                   'This renewal identifier describes another request', 409)
                return saved['result']
            original_token, original_entry = self.find_receipt(book, receiver_pickup_need.previous)
            if original_entry is None:
                raise Rejected('original-receipt-not-found',
                               'The referenced preloan receipt is not on file', 404)
            kit_response = evaluate_renewal(book, original_token, original_entry)
            ledger[renewal_token] = {
                'principal': kit_principal,
                'stamp': kit_stamp,
                'against': kit_head_version,
                'original': original_token,
                'result': kit_response,
            }
            return kit_response
