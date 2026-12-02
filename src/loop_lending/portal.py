from dataclasses import replace
from pathlib import Path

from .contracts import ReceiverPickupNeed, Rejected, decode
from .receiver_movements.service import PersonalAudioKitRegister
from .pickup_intake.service import parse_kit_query, review_lend_dictionary
from .kit_channels.service import index_personal_audio_kit, retrieve_personal_audio_kits
from .borrowing_limits.service import screen_personal_audio_kits, visible_personal_audio_kits
from .battery_readiness.service import context_for_personal_audio_kits
from .foyer_queue.service import order_kit_matches
from .loan_ticket.service import write_loan_ticket
from .renewal_ticket.contracts import normalize_renewal_body
from .renewal_ticket.service import build_renewal_response

TITLE = '剧场助听设备预借召回'
PACKAGE = 'loop_lending'
KIT_LOOKUP = '/api/receivers/reservable'
KIT_RENEW = '/api/receipts/renew'
KIT_RENEW_ALIASES = ('/api/renewals', '/api/receivers/renew')
KIT_EXPOSURE_ENABLED = False


class PersonalAudioKitDesk:
    def __init__(self, path):
        self.kit_registry = PersonalAudioKitRegister(path, index_personal_audio_kit, retire_personal_audio_kit_withdrawals=False, validate=check_kit_publication)

    def health(self):
        kit_edition_id = self.kit_registry.current_kit()
        return {'service': PACKAGE, 'status': 'ready' if kit_edition_id else 'waiting-for-catalog', 'release': kit_edition_id}

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.kit_registry.publish(bundle['initial'])

    def search(self, kit_request_body, actor):
        # 允许原入口用 previous 或同义回执引用字段发起续查；归一化后再做严格校验。
        normalized_body = normalize_renewal_body(kit_request_body)
        receiver_pickup_need = ReceiverPickupNeed.from_body(normalized_body, actor)
        # 观众持预借回执查同一句话：原入口（同一检索端点/CLI）识别引用后
        # 改走续查裁定与续查台账；不带引用的请求保持原有决策语义。
        if receiver_pickup_need.previous is not None:
            return self.renew(normalized_body, actor)

        def evaluate_kit(kit_edition, traffic, prior_kit_receipt):
            kit_query = parse_kit_query(receiver_pickup_need, kit_edition.kit_rules)

            kit_visible, kit_exclusions = visible_personal_audio_kits(kit_edition, kit_query)
            pool = retrieve_personal_audio_kits(kit_query, kit_edition, kit_visible)
            kit_eligible_pool = screen_personal_audio_kits(pool.kit_matches, kit_query, kit_edition.kit_rules)
            if kit_exclusions:
                kit_eligible_pool = replace(kit_eligible_pool, kit_rejections=kit_eligible_pool.kit_rejections | kit_exclusions)
            contextual = context_for_personal_audio_kits(kit_eligible_pool.kit_eligible, kit_query, kit_edition, traffic)
            selected = order_kit_matches(contextual, kit_query, kit_edition.kit_rules)
            return write_loan_ticket(kit_edition, kit_query, pool, kit_eligible_pool, contextual, selected)

        return self.kit_registry.decide(receiver_pickup_need, normalized_body, evaluate_kit)

    def renew(self, kit_request_body, actor):
        """出续查回执：引用原预借回执、沿原流水线裁定，跨版本幂等。"""
        body = normalize_renewal_body(kit_request_body)
        if body.get('previous') is None:
            raise Rejected('renewal-reference-required',
                           'a renewal must reference the original preloan receipt')
        if not isinstance(body.get('query'), str) or not body['query'].strip():
            located = self.kit_registry.locate_receipt(body['previous'])
            if located is None:
                raise Rejected('original-receipt-not-found',
                               'The referenced preloan receipt is not on file', 404)
            original_text = located.get('result', {}).get('query_text')
            if not isinstance(original_text, str) or not original_text.strip():
                raise Rejected('renewal-query-required',
                               'The renewal request must repeat the original sentence', 422)
            body = {**body, 'query': original_text}
        receiver_pickup_need = ReceiverPickupNeed.from_body(body, actor)

        def evaluate_renewal(book, original_token, original_entry):
            return build_renewal_response(
                need=receiver_pickup_need,
                book=book,
                original_token=original_token,
                original_receipt=original_entry.get('result', {}),
                extractor=self.kit_registry.kit_term_extractor,
            )

        return self.kit_registry.decide_renewal(receiver_pickup_need, body, evaluate_renewal)

    # 同一续查能力的惯用别名，便于不同调用方按业务命名接入。
    renew_receipt = renew
    recheck = renew
    renewal = renew


def check_kit_publication(kit_rules):
    review_lend_dictionary(kit_rules)
