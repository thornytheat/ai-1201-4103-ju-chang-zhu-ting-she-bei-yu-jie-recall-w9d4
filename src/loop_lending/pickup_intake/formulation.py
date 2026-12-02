import re
import unicodedata

from ..contracts import Rejected
from .contracts import Token

_WORD = re.compile(r"[^\W_]+(?:[\u0300-\u036f]+|[-’'./][^\W_]+)*", re.UNICODE)


def fold(value):
    return unicodedata.normalize('NFKC', value).casefold()


def lex(text):
    return tuple(Token(fold(match.group()), match.start(), match.end())
                 for match in _WORD.finditer(text))


def kit_tokens(text):
    return tuple(kit_token.text for kit_token in lex(text))


def kit_span(tokens, original, selected, replacement):
    left, right = tokens[0].start, tokens[-1].end
    return {'span': [left, right], 'before': original[left:right],
            'after': ' '.join(replacement), 'rule': selected}


def dictionary(kit_rules):
    entries = kit_rules.get('receiver_pickup_need_aliases', {})
    if not isinstance(entries, dict) or len(entries) > 1000:
        raise Rejected('invalid-dictionary', 'aliases must be a bounded map')
    kit_cleaned_aliases = {}
    for source, kit_target in entries.items():
        if not isinstance(kit_target, str) or len(source) > 120 or len(kit_target) > 120:
            raise Rejected('invalid-dictionary', 'each alias and expansion must be short text')
        original, replacement = kit_tokens(source), kit_tokens(kit_target)
        if not original or not replacement or (original in kit_cleaned_aliases and kit_cleaned_aliases[original] != replacement):
            raise Rejected('invalid-dictionary', 'normalized alias keys must be nonempty and unambiguous')
        if any(any(ch.isdigit() for ch in word) for word in original) and not set(original) <= set(replacement):
            raise Rejected('protected-model-code', 'numeric identifiers must be preserved by alias expansion')
        kit_cleaned_aliases[original] = replacement
    return kit_cleaned_aliases


def expand(text, kit_dictionary):
    tokens = lex(text)
    kit_terms = tuple(kit_token.text for kit_token in tokens)
    kit_maximum_terms = max(map(len, kit_dictionary), default=0)
    kit_result, kit_changes = [], []
    offset = 0
    while offset < len(tokens):
        for kit_width in range(min(kit_maximum_terms, len(tokens) - offset), 0, -1):
            phrase = kit_terms[offset:offset + kit_width]
            if phrase in kit_dictionary:
                expansion = kit_dictionary[phrase]
                kit_result.extend(expansion)
                kit_changes.append(kit_span(tokens[offset:offset + kit_width], text, 'published-alias', expansion))
                offset += kit_width
                break
        else:
            kit_result.append(kit_terms[offset])
            offset += 1
    return tuple(kit_result), kit_changes


def exact_limits(text, kit_terms, markers):
    tokens = lex(text)
    query_model = {kit_token.text for kit_token in tokens if any(char.isdigit() for char in kit_token.text)}
    if not query_model <= set(kit_terms):
        raise Rejected('model-not-preserved', 'query rewriting lost a model identifier')
    groups = {fold(value) for value in markers}
    if groups and len(query_model & groups) > 1:
        raise Rejected('ambiguous-model', 'choose a single requested model')
    return query_model


UNITS = {'mm': 0.1, 'cm': 1.0, 'm': 100.0, 'kwh': 1.0, 'wh': 0.001, 'units': 1.0, 'kg': 1.0}
MEASUREMENT = re.compile(r'(?<!\w)minimum\s*[:=]\s*([0-9]+(?:\.[0-9]{1,3})?)\s*([a-z]+)(?!\w)', re.I)


def apply(kit_draft, receiver_pickup_need, kit_rules):
    text = list(kit_draft.text)
    kit_measurements = list(MEASUREMENT.finditer(kit_draft.text))
    if len(kit_measurements) > 1:
        raise Rejected('conflicting-measure', 'supply a single absolute minimum')
    for match in kit_measurements:
        unit = match[2].casefold()
        expected_kit_version = kit_rules.get('measurement_units', ['units'])
        if not isinstance(expected_kit_version, list) or unit not in expected_kit_version or unit not in UNITS:
            raise Rejected('incompatible-unit', 'minimum uses a different unit family')
        quantity = float(match[1]) * UNITS[unit]
        if not 0 < quantity <= 100_000 or ('minimum' in receiver_pickup_need.options and abs(quantity - kit_draft.kit_minimum) > 1e-8):
            raise Rejected('conflicting-measure', 'explicit and inline measurements disagree or are outside range')
        kit_draft.kit_minimum = quantity
        text[match.start():match.end()] = ' ' * len(match.group())
    if re.search(r'(?<!\w)minimum\s*[:=]', ''.join(text), re.I):
        raise Rejected('invalid-measure', 'minimum must include a positive value and unit')
    kit_draft.kit_terms, kit_draft.kit_changes = expand(''.join(text), dictionary(kit_rules))
