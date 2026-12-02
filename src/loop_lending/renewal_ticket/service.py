"""续查回执出单服务。

续查复用原入口的 M1–M7 流水线（检索、资格、电池、排序、回执封印），
在其上叠加三件事：

1. 沿 ``previous`` 找回原预借回执及其发布版词典（不可变章节）；
2. 按原单是否写型号选择「型号锁定」或「词典漂移裁定」；
3. 用独立的续查台账做跨版本幂等——超时后换版重试仍取回原续查回执。
"""

from dataclasses import replace
from hashlib import sha256

from ..contracts import Rejected, encode
from ..foyer_queue.service import order_kit_matches
from ..borrowing_limits.service import screen_personal_audio_kits
from ..battery_readiness.service import context_for_personal_audio_kits
from ..kit_channels.service import retrieve_personal_audio_kits
from ..loan_ticket.contracts import READY, FALLBACK
from ..loan_ticket.service import write_loan_ticket
from ..pickup_intake.service import parse_kit_query
from ..receiver_movements.index_storage import lookup_kit_release, read_kit_release
from ..borrowing_limits.service import visible_personal_audio_kits
from .adjudication import (
    compose_drift_items, detect_dictionary_drift, guard_current_records,
    model_terms, row_has_model,
)
from .contracts import (
    LINEAGE_MODEL, LINEAGE_RECHECK, POLICY_MERGE, RENEWAL_KIND,
    RENEWAL_TYPE, RULING_DRIFT, RULING_MODEL, RULING_PLAIN, renewal_policy,
)


def run_pipeline_ticket(edition, query):
    """按原入口同一条流水线产出标准预借回执。"""
    kit_visible, kit_exclusions = visible_personal_audio_kits(edition, query)
    pool = retrieve_personal_audio_kits(query, edition, kit_visible)
    screened = screen_personal_audio_kits(pool.kit_matches, query, edition.kit_rules)
    if kit_exclusions:
        screened = replace(screened, kit_rejections=screened.kit_rejections | kit_exclusions)
    contextual = context_for_personal_audio_kits(screened.kit_eligible, query, edition, None)
    selected = order_kit_matches(contextual, query, edition.kit_rules)
    return write_loan_ticket(edition, query, pool, screened, contextual, selected)


def renew_receipt(desk, kit_request_body, actor):
    """模块级续查出单入口，等价于 ``PersonalAudioKitDesk.renew``。"""
    return desk.renew(kit_request_body, actor)


def renew(desk, kit_request_body, actor):
    """``renew_receipt`` 的短名别名。"""
    return desk.renew(kit_request_body, actor)


def seal_renewal(response):
    """按预借回执同一算法封印续查回执（哈希不含 request_id 与旧 receipt）。"""
    body = {key: value for key, value in response.items()
            if key not in ('request_id', 'receipt')}
    response['receipt'] = sha256(encode(body).encode('utf-8')).hexdigest()[:24]
    return response['receipt']


def _reason_counts(exclusions):
    counts = {}
    for entry in exclusions:
        reason = entry.get('reason', 'excluded')
        if reason in ('permanently-retired', 'withdrawn-or-not-in-current-release',
                       'withdrawn-or-not-in-release'):
            code = 'renewal-anchor-withdrawn'
        elif reason == 'model-requirement-unmatched':
            code = 'model-requirement-unmatched'
        elif reason == 'not-currently-selectable' or reason == 'not-selected':
            code = 'renewal-anchor-unavailable'
        else:
            code = 'renewal-excluded'
        counts[code] = counts.get(code, 0) + 1
    return counts


def finalize_renewal(base, items, renewal_block, *, notes_extra=(), reason_counts=None):
    response = dict(base)
    response['items'] = items
    counts = dict(base.get('kit_processing_counts', {}))
    counts['selected'] = len(items)
    response['kit_processing_counts'] = counts
    reasons = dict(base.get('reasons', {}))
    for code, number in (reason_counts or {}).items():
        reasons[code] = reasons.get(code, 0) + number
    response['reasons'] = dict(sorted(reasons.items()))
    notes = list(base.get('notes', ()))
    notes.extend(notes_extra)
    response['notes'] = list(dict.fromkeys(note for note in notes if note))
    response['state'] = READY if items else FALLBACK
    response['receipt_kind'] = RENEWAL_KIND
    response['receipt_type'] = RENEWAL_TYPE
    response['is_renewal'] = True
    response['followup'] = True
    response['renewal'] = renewal_block
    response['renewal_of'] = dict(renewal_block['original'])
    if not items and 'handoff' not in response:
        response['handoff'] = {
            'team': 'Accessibility Desk',
            'action': 'The referenced preloan receipt cannot be renewed automatically; '
                      'verify the recorded model and the currently borrowable equipment.',
        }
    seal_renewal(response)
    return response


def _anchor_audit(anchor_ids, records_by_id, retired, current_items):
    current_ids = {item['receiver_locker'] for item in current_items}
    forbidden = set(retired or ())
    audit = []
    for anchor_id in anchor_ids:
        if anchor_id in forbidden:
            audit.append({'receiver_locker': anchor_id, 'reason': 'permanently-retired'})
        elif anchor_id not in records_by_id:
            audit.append({'receiver_locker': anchor_id,
                         'reason': 'withdrawn-or-not-in-current-release'})
        elif anchor_id in current_ids:
            audit.append({'receiver_locker': anchor_id, 'reason': 'carried'})
        else:
            audit.append({'receiver_locker': anchor_id, 'reason': 'not-currently-selectable'})
    return audit


def build_renewal_response(*, need, book, original_token, original_receipt, extractor):
    """在已持有的变更簿锁内完成一次续查裁定并返回续查回执响应。"""
    head_id = book['head']
    if not head_id:
        raise Rejected('catalog-empty', 'Initial catalog publication required', 503)
    current_edition = read_kit_release(book, head_id, extractor)
    records_by_id = {record['id']: record for record in current_edition.personal_audio_kit_records}
    retired = tuple(book.get('retired', ()))

    if not isinstance(original_receipt, dict):
        raise Rejected('original-receipt-unreadable', 'The referenced receipt is malformed', 500)
    try:
        original_release = int(original_receipt.get('release') or head_id)
    except (TypeError, ValueError):
        original_release = head_id
    old_chapter = lookup_kit_release(book, original_release)
    old_rules = old_chapter.get('rules', {})
    current_rules = current_edition.kit_rules

    original_text = original_receipt.get('query_text')
    if not isinstance(original_text, str) or not original_text.strip():
        # 旧回执没有留存原句时，演练约定观众查的是同一句话，以本次续查文本为准。
        original_text = need.text

    models = model_terms(original_text)
    drift = detect_dictionary_drift(original_text, old_rules, current_rules)
    drifted = any(entry['changed'] for entry in drift)
    policy = renewal_policy(need.options)
    # 裁定需要看到完整候选池；内部把选择上限放宽到合同最大值，最后再按调用方 limit 收口。
    wide_need = replace(need, limit=30) if need.limit < 30 else need

    original_items = original_receipt.get('items', [])
    anchor_ids = list(dict.fromkeys(
        item.get('receiver_locker') for item in original_items
        if isinstance(item, dict) and item.get('receiver_locker')
    ))

    renewal_block = {
        'kind': RENEWAL_KIND,
        'policy': policy,
        'original': {
            'request_id': original_token,
            'receipt': original_receipt.get('receipt'),
            'release': original_release,
        },
        'dictionary': {
            'original_release': original_release,
            'current_release': head_id,
            'drift': drift,
            'meaning_changed': drifted,
        },
        'model_terms': list(models),
        'ruling': None,
        'carried': [],
        'legacy_cohort': [],
        'new_meaning_cohort': [],
        'drift_candidates': [],
        'excluded_original': [],
        'lineage_summary': {},
    }

    # 情形一：原单写了型号 —— 型号要求跨词典换版保持有效。
    if models:
        locked_query = parse_kit_query(replace(wide_need, text=original_text), old_rules)
        base = run_pipeline_ticket(current_edition, locked_query)
        matched, unmatched = [], []
        for item in base['items']:
            key = item['receiver_locker']
            record = records_by_id.get(key)
            if key in set(retired) or record is None:
                unmatched.append({'receiver_locker': key,
                                  'reason': 'withdrawn-or-not-in-release'})
            elif row_has_model(record, models):
                tagged = dict(item)
                tagged['renewal_lineage'] = LINEAGE_MODEL
                tagged['renewal_model_terms'] = list(models)
                matched.append(tagged)
            else:
                unmatched.append({'receiver_locker': key,
                                  'reason': 'model-requirement-unmatched'})
        items, guard_excluded = guard_current_records(matched, records_by_id, retired)
        exclusions = unmatched + guard_excluded
        renewal_block['ruling'] = RULING_MODEL
        renewal_block['interpretation_release'] = original_release
        renewal_block['model_matched'] = [item['receiver_locker'] for item in items]
        renewal_block['excluded_original'] = exclusions
        renewal_block['lineage_summary'] = {LINEAGE_MODEL: len(items)}
        notes = [
            f'Original model requirement {", ".join(models)} remains binding under '
            f'dictionary release {original_release}; interpreted with the original rules.'
        ]
        return finalize_renewal(base, items, renewal_block,
                                notes_extra=notes, reason_counts=_reason_counts(exclusions))

    # 情形二：无型号且俗称改义 —— 用旧回执锚定 + 眼下可借台账裁定。
    if drifted:
        legacy_query = parse_kit_query(replace(wide_need, text=original_text), old_rules)
        current_query = parse_kit_query(wide_need, current_rules)
        legacy_ticket = run_pipeline_ticket(current_edition, legacy_query)
        current_ticket = run_pipeline_ticket(current_edition, current_query)
        items, audit = compose_drift_items(
            anchor_ids=anchor_ids,
            original_items=original_items,
            legacy_items=legacy_ticket['items'],
            new_items=current_ticket['items'],
            records_by_id=records_by_id,
            retired=retired,
            limit=need.limit,
            policy=policy,
        )
        for cohort in (items, audit['new_meaning_items']):
            for item in cohort:
                if item.get('renewal_lineage') == 'new-meaning':
                    record = records_by_id.get(item['receiver_locker'], {})
                    item['renewal_newly_listed'] = int(record.get('_revision', 0)) > original_release
        items, guard_excluded = guard_current_records(items, records_by_id, retired)
        exclusions = audit['unavailable_original'] + guard_excluded
        renewal_block['ruling'] = RULING_DRIFT
        renewal_block['policy'] = policy
        renewal_block['carried'] = audit['carried']
        renewal_block['legacy_cohort'] = audit['legacy_cohort']
        renewal_block['new_meaning_cohort'] = audit['new_meaning_cohort']
        renewal_block['drift_candidates'] = audit['drift_candidates']
        renewal_block['new_meaning_items'] = audit['new_meaning_items']
        renewal_block['excluded_original'] = exclusions
        summary = {}
        for item in items:
            lineage = item.get('renewal_lineage', 'unknown')
            summary[lineage] = summary.get(lineage, 0) + 1
        renewal_block['lineage_summary'] = dict(sorted(summary.items()))
        changed_phrases = ', '.join(
            f'{entry["phrase"]} ({"/".join(entry["old_meaning"])} -> {"/".join(entry["new_meaning"])})'
            for entry in drift if entry['changed'])
        if policy == POLICY_MERGE:
            notes = [
                f'Dictionary drift detected: {changed_phrases}; anchor lineage kept first; '
                f'new-meaning listings merged by explicit renewal_policy=merge.'
            ]
        else:
            notes = [
                f'Dictionary drift detected: {changed_phrases} now points to another accessory; '
                f'the renewal issues the original receipt lineage that is still borrowable. '
                f'New-meaning listings ({len(audit["new_meaning_cohort"])}) are held in '
                f'renewal.drift_candidates for front-desk confirmation.'
            ]
        renewal_block['attention'] = 'dictionary-meaning-changed-confirm-lineage'
        return finalize_renewal(current_ticket, items, renewal_block,
                                notes_extra=notes, reason_counts=_reason_counts(exclusions))

    # 情形三：词典未改义 —— 沿原入口正常续查，同时核对原单锚点的眼下状态。
    query = parse_kit_query(need, current_rules)
    base = run_pipeline_ticket(current_edition, query)
    tagged = []
    for item in base['items']:
        copy = dict(item)
        copy['renewal_lineage'] = LINEAGE_RECHECK
        tagged.append(copy)
    items, guard_excluded = guard_current_records(tagged, records_by_id, retired)
    audit = _anchor_audit(anchor_ids, records_by_id, retired, items)
    exclusions = [entry for entry in audit if entry['reason'] != 'carried'] + guard_excluded
    carried = [entry['receiver_locker'] for entry in audit if entry['reason'] == 'carried']
    renewal_block['ruling'] = RULING_PLAIN
    renewal_block['carried'] = carried
    renewal_block['excluded_original'] = exclusions
    renewal_block['lineage_summary'] = {LINEAGE_RECHECK: len(items)}
    return finalize_renewal(base, items, renewal_block, reason_counts=_reason_counts(exclusions))
