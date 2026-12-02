"""``renewal`` 兼容包：续查能力的短名入口，实现位于 ``renewal_ticket``。"""

from ..renewal_ticket import (
    RENEWAL_KIND,
    RENEWAL_TYPE,
    RULING_DRIFT,
    RULING_MODEL,
    RULING_PLAIN,
    build_renewal_response,
    detect_dictionary_drift,
    model_terms,
    normalize_renewal_body,
)
from ..renewal_ticket.service import renew, renew_receipt

__all__ = [
    'RENEWAL_KIND', 'RENEWAL_TYPE',
    'RULING_PLAIN', 'RULING_MODEL', 'RULING_DRIFT',
    'build_renewal_response', 'renew_receipt', 'renew',
    'detect_dictionary_drift', 'model_terms', 'normalize_renewal_body',
]
