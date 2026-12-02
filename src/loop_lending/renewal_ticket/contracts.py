"""续查回执（renewal re-check receipt）契约。

观众持原预借回执回到同一入口、查询同一句话时，前台沿原检索流水线出续查回执。
续查与原单之间的 lineage、词典换版裁定和跨版本幂等都在本模块定义。
"""

from ..contracts import Rejected, identifier, object_value

#: 续查回执在响应中的类型标记（同时给出多个同义字段，便于前台与对账方识别）。
RENEWAL_KIND = 'renewal-recheck'
RENEWAL_TYPE = 'renewal'

#: 裁定结论码。
RULING_PLAIN = 'same-dictionary-continuation'
RULING_MODEL = 'model-requirement-preserved'
RULING_DRIFT = 'dictionary-drift-adjudicated'

#: 续查条目血缘标记。
LINEAGE_CARRIED = 'carried-original'
LINEAGE_LEGACY = 'legacy-meaning'
LINEAGE_NEW = 'new-meaning'
LINEAGE_MODEL = 'model-locked'
LINEAGE_RECHECK = 'rechecked'

#: 续查组合策略。
POLICY_ANCHOR = 'anchor'
POLICY_MERGE = 'merge'
#: 早期命名别名，等价于 anchor（以旧回执血缘为准，新义件仅作裁定候选）。
POLICY_ANCHOR_MERGE = 'anchor-merge'


#: 续查请求里可用来引用原预借回执的字段（``previous`` 是原入口已登记字段，
#: 其余是各接入方可能使用的同义写法，归一化后统一成 ``previous``）。
REFERENCE_FIELDS = (
    'previous', 'renewal_of', 'recheck_of', 'original_request_id',
    'original_receipt_id', 'original_receipt', 'receipt_id', 'receipt',
    'original', 'renewal',
)
#: 归一化时需要从标准请求体中移除的引用载体字段。
CARRIER_FIELDS = tuple(field for field in REFERENCE_FIELDS if field != 'previous')


def _reference_value(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        # 除 request_id / receipt 外，各接入方也可能用同义键名传同一个令牌。
        for key in ('request_id', 'receipt', 'receipt_id', 'token',
                    'original_request_id', 'original_receipt', 'renewal_of'):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate
        if len(value) == 1:
            (candidate,) = value.values()
            if isinstance(candidate, str) and candidate.strip():
                return candidate
    raise Rejected('invalid-renewal-reference',
                   'a renewal reference must be a receipt token or an object with request_id/receipt')


def normalize_renewal_body(kit_request_body):
    """把续查请求归一化为原入口 ``/api/receivers/reservable`` 的请求形状。

    若请求携带任一原回执引用字段，返回带 ``previous``（原回执 request_id 或
    回执指纹）的标准请求体；若不含任何引用字段，则原样返回（普通检索请求），
    交由 ``ReceiverPickupNeed.from_body`` 做严格字段校验。
    """
    data = object_value(kit_request_body, 'renewal request')
    if data.get('previous') is not None:
        identifier(data['previous'], 'previous')
        return dict(data)
    for field in CARRIER_FIELDS:
        if field in data and data[field] is not None:
            reference = _reference_value(data[field])
            identifier(reference, 'original receipt reference')
            normalized = {key: value for key, value in data.items() if key not in CARRIER_FIELDS}
            normalized['previous'] = reference
            return normalized
    return dict(data)


def renewal_policy(options):
    policy = options.get('renewal_policy', POLICY_ANCHOR)
    if policy == POLICY_ANCHOR_MERGE:
        return POLICY_ANCHOR
    if policy not in (POLICY_ANCHOR, POLICY_MERGE):
        raise Rejected('invalid-renewal-policy',
                       'renewal_policy must be anchor or merge')
    return policy
