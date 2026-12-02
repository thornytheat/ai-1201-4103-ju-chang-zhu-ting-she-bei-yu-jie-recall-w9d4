"""词典换版探测与续查结果裁定（纯函数，不触碰持久化）。

业务约定（来自续查演练）：

* 原单写了型号时，型号是硬约束：词典俗称改义也不能让原单的型号要求失效。
  续查按原回执发布时的词典解释检索，并在当前台账上逐条核对型号标记。
* 原单没写型号且俗称在两个词典版之间改指另一种配件时，不能盲目沿用旧义
  （会漏掉新上架的件），也不能照新义整体替换（会让观众取错配件）。
  裁定以旧回执的具体行锚定血缘，再用眼下可借台账重验，最后合并新义 cohort。
* 已从目录撤下（remove/ban）的行任何情况下都不得进入新回执。
"""

from ..pickup_intake.formulation import dictionary, lex

MODEL_FIELDS = ('id', 'receiver_model', 'model', 'model_code', 'receiver_standard')
MARKER_LIST_FIELDS = ('receiver_title',)
MARKER_TERM_FIELDS = ('personal_audio_kit_terms', 'personal_audio_kit_facets')


def model_terms(text):
    """提取原文里携带数字的型号词元（与 ``exact_limits`` 同一套词法）。"""
    if not isinstance(text, str):
        return ()
    return tuple(dict.fromkeys(token.text for token in lex(text)
                               if any(char.isdigit() for char in token.text)))


def row_model_markers(record):
    """收集一行器材所有可用于型号核对的规范化标记。"""
    markers = set()
    for field in MODEL_FIELDS:
        value = record.get(field)
        if isinstance(value, str):
            markers.update(model_terms(value))
    for field in MARKER_LIST_FIELDS:
        value = record.get(field)
        if isinstance(value, str):
            markers.update(model_terms(value))
    for field in MARKER_TERM_FIELDS:
        value = record.get(field)
        if isinstance(value, list):
            for phrase in value:
                if isinstance(phrase, str):
                    markers.update(model_terms(phrase))
    return frozenset(markers)


def row_has_model(record, wanted_models):
    if not wanted_models:
        return True
    markers = row_model_markers(record)
    return bool(markers & set(wanted_models))


def row_vocabulary(record):
    """行的全部索引词（含分组），用于判断新旧义 cohort 是否同一配件血缘。"""
    from ..kit_channels.contracts import kit_terms
    words = set()
    for field in ('receiver_title', 'personal_audio_kit_group', 'text', 'channel'):
        value = record.get(field, '')
        if isinstance(value, str):
            words.update(kit_terms(value))
    for field in ('personal_audio_kit_terms', 'personal_audio_kit_facets'):
        value = record.get(field, [])
        if isinstance(value, list):
            for phrase in value:
                if isinstance(phrase, str):
                    words.update(kit_terms(phrase))
    return frozenset(words)


def _phrase_map(rules):
    """把发布规则里的别名表转成 ``(规范化词元...) -> (扩展词元...)``。"""
    return dictionary(rules)


def detect_dictionary_drift(text, old_rules, new_rules):
    """对比同一句话在旧、新两版词典下对每个俗称短语的展开。

    返回每条发生映射变化的短语记录；``changed=True`` 表示俗称改指了别的词。
    """
    if not isinstance(text, str):
        return []
    old_map = _phrase_map(old_rules or {})
    new_map = _phrase_map(new_rules or {})
    tokens = tuple(token.text for token in lex(text))
    spans = lex(text)
    maximum_width = max((len(phrase) for phrase in (*old_map, *new_map)), default=0)
    findings = []
    offset = 0
    while offset < len(tokens):
        matched = None
        for width in range(min(maximum_width, len(tokens) - offset), 0, -1):
            phrase = tokens[offset:offset + width]
            if phrase in old_map or phrase in new_map:
                matched = (width, phrase)
                break
        if matched is None:
            offset += 1
            continue
        width, phrase = matched
        old_meaning = list(old_map.get(phrase, ()))
        new_meaning = list(new_map.get(phrase, ()))
        if old_meaning != new_meaning:
            left, right = spans[offset].start, spans[offset + width - 1].end
            findings.append({
                'phrase': ' '.join(phrase),
                'span': [left, right],
                'before': text[left:right],
                'old_meaning': old_meaning,
                'new_meaning': new_meaning,
                'changed': True,
            })
        offset += width
    return findings


def compact_item(item):
    """从回执条目里取对账用的紧凑引用。"""
    return {
        'receiver_locker': item.get('receiver_locker'),
        'receiver_title': item.get('receiver_title'),
        'row_version': item.get('row_version'),
        'pickup_area': item.get('pickup_area'),
    }


def guard_current_records(items, records_by_id, retired):
    """硬保证：续查条目必须仍在当前发布台账中且未被永久撤回。

    返回 ``(kept, excluded)``；被剔除的条目带原因，绝不进入新回执。
    """
    kept, excluded = [], []
    forbidden = set(retired or ())
    for item in items:
        key = item.get('receiver_locker')
        if key in forbidden:
            excluded.append({'receiver_locker': key, 'reason': 'permanently-retired'})
        elif key not in records_by_id:
            excluded.append({'receiver_locker': key, 'reason': 'withdrawn-or-not-in-release'})
        else:
            kept.append(item)
    return kept, excluded


def compose_drift_items(*, anchor_ids, original_items, legacy_items, new_items,
                        records_by_id, retired, limit, policy):
    """无型号 + 词典改义时的裁定组合。

    裁定以旧回执的具体行为锚点（观众原单指向的配件血缘），再用眼下台账重验：

    * ``anchor``（默认，安全裁定）：主回执条目 = 仍在当前台账且可选中的
      锚点行（按原回执顺序）+ 旧义检索到的同血缘在借件。新义 cohort 只进入
      ``audit['drift_candidates']`` 供前台确认，不自动替换原单配件，避免取错。
    * ``merge``（前台显式要求合并）：把新义 cohort 也按序并入主条目。

    任何已撤下/撤回的锚点都进入 ``unavailable_original``，绝不进主条目。
    返回 ``(primary_items, audit)``。
    """
    legacy_by_id = {item['receiver_locker']: item for item in legacy_items}
    new_by_id = {item['receiver_locker']: item for item in new_items}
    retired_set = set(retired or ())

    primary, seen = [], set()
    carried, unavailable = [], []

    def tag(item, lineage, **extra):
        tagged = dict(item)
        tagged['renewal_lineage'] = lineage
        tagged.update(extra)
        return tagged

    for anchor_id in anchor_ids:
        record = records_by_id.get(anchor_id)
        if anchor_id in retired_set:
            unavailable.append({'receiver_locker': anchor_id, 'reason': 'permanently-retired'})
            continue
        if record is None:
            unavailable.append({'receiver_locker': anchor_id,
                                'reason': 'withdrawn-or-not-in-current-release'})
            continue
        source = legacy_by_id.get(anchor_id) or new_by_id.get(anchor_id)
        if source is None:
            unavailable.append({'receiver_locker': anchor_id,
                                'reason': 'not-currently-selectable'})
            continue
        primary.append(tag(source, 'carried-original', renewal_anchor=True))
        seen.add(anchor_id)
        carried.append(anchor_id)

    legacy_cohort = []
    for item in legacy_items:
        key = item['receiver_locker']
        if key in seen:
            continue
        primary.append(tag(item, 'legacy-meaning', renewal_anchor=False))
        seen.add(key)
        legacy_cohort.append(key)

    new_cohort = []
    new_tagged = []
    for item in new_items:
        key = item['receiver_locker']
        if key in seen:
            continue
        record = records_by_id.get(key, {})
        tagged = tag(item, 'new-meaning', renewal_anchor=False,
                     renewal_newly_listed=int(record.get('_revision', 0)) > 0)
        new_tagged.append(tagged)
        new_cohort.append(key)
        if policy == 'merge':
            primary.append(tagged)
            seen.add(key)

    if limit:
        primary = primary[:max(1, limit)]

    drift_candidates = [dict(item) for item in new_items
                        if item['receiver_locker'] not in set(carried)
                        and item['receiver_locker'] not in legacy_cohort]

    audit = {
        'carried': carried,
        'legacy_cohort': legacy_cohort,
        'new_meaning_cohort': new_cohort,
        'new_meaning_items': new_tagged,
        'unavailable_original': unavailable,
        'drift_candidates': drift_candidates,
        'original_refs': [compact_item(item) for item in original_items],
    }
    return primary, audit
