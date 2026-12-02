
from ..contracts import Rejected, finite, identifier, integer
from .contracts import PersonalAudioKitHold


def setting_int(kit_rules, key, default, maximum=4_102_444_800):
    return integer(kit_rules.get(key, default), key, maximum=maximum)


def with_kit_facts(kit_match, value, marker, **values):
    return kit_match.enrich(lend_observed_value=value, lend_observation_mode=marker, **values)


def time_value(personal_audio_kit, key):
    return integer(personal_audio_kit.get(key), key)


def verify_kit_provenance(kit_match, kit_edition, kit_query):
    origin = kit_match.personal_audio_kit.get('lend_published_signal')
    if origin is None and kit_edition.kit_rules.get('require_provenance') is not True:
        return None, None
    if not isinstance(origin, dict):
        return None, 'signal-provenance-missing'
    source = identifier(origin.get('publisher'), 'signal publisher')
    channels = kit_edition.kit_rules.get('lend_signal_publishers', [])
    if not isinstance(channels, list) or any(not isinstance(value, str) for value in channels):
        raise Rejected('invalid-signal-sources', 'allowed signal publishers must be a list')
    if channels and source not in channels:
        return None, 'signal-publisher-untrusted'
    time = integer(origin.get('recorded_at'), 'signal recorded time')
    if time > kit_query.receiver_pickup_need.kit_as_of:
        return None, 'signal-provenance-from-future'
    kit_version = integer(origin.get('batch'), 'signal batch', kit_minimum=1)
    return {'publisher': source, 'observed_at': time, 'batch': kit_version, 'release': kit_edition.kit_edition_id}, None


def latest_checks(samples, kit_as_of, max_age):
    latest = None
    for personal_audio_kit in samples:
        if not isinstance(personal_audio_kit, dict):
            continue
        try:
            kit_recorded = time_value(personal_audio_kit, 'at')
            kit_verified = time_value(personal_audio_kit, 'received_at')
            measure = finite(personal_audio_kit.get('value'), 'value')
        except Rejected:
            continue
        if not kit_recorded <= kit_verified <= kit_as_of or kit_as_of - kit_recorded > max_age:
            continue
        if latest is None or (kit_recorded, kit_verified) > latest[:2]:
            latest = (kit_recorded, kit_verified, measure)
        elif (kit_recorded, kit_verified) == latest[:2]:
            latest = (kit_recorded, kit_verified, min(measure, latest[2]))
    return latest


def lend_feature(kit_match, kit_query, kit_edition, kit_routing):
    age = setting_int(kit_edition.kit_rules, 'inspection_age', 1800, 604800)
    source = kit_match.personal_audio_kit.get('samples', [])
    if not isinstance(source, list) or len(source) > 256:
        return PersonalAudioKitHold('invalid-readiness-series')
    reading = latest_checks(source, kit_query.receiver_pickup_need.kit_as_of, age)
    if reading is None:
        return PersonalAudioKitHold('readiness-unverified')
    kit_minimum = finite(kit_edition.kit_rules.get('readiness_min', 0), 'readiness_min')
    maximum = finite(kit_edition.kit_rules.get('readiness_max', 100), 'readiness_max', kit_minimum)
    if not kit_minimum <= reading[2] <= maximum:
        return PersonalAudioKitHold('readiness-out-of-range')
    if kit_edition.kit_rules.get('require_calibration_bounds') is True:
        variances = certified_variance(reading[2], kit_match.personal_audio_kit.get('calibration_bounds'))
        if variances is None:
            return PersonalAudioKitHold('readiness-uncalibrated')
        kit_match = kit_match.enrich(calibration_error=max(variances))
    efficiency = 1.0 if maximum == kit_minimum else (reading[2] - kit_minimum) / (maximum - kit_minimum)
    if kit_edition.kit_rules.get('prefer_low_reading') is True:
        efficiency = 1 - efficiency
    return with_kit_facts(kit_match, efficiency, 'readiness-observed', measured_value=reading[2], sample_at=reading[0])


def certified_variance(reading, supplied):
    if not isinstance(supplied, list) or len(supplied) != 2:
        return None
    lower = finite(supplied[0], 'calibrated lower bound')
    upper = finite(supplied[1], 'calibrated upper bound', lower)
    if not lower <= reading <= upper:
        return None
    return (reading - lower, upper - reading)


def calculate_run_time(personal_audio_kit, kit_requested):
    first = finite(personal_audio_kit.get('battery_charge_pct'), 'battery_charge_pct', 0, 100.0)
    second = finite(personal_audio_kit.get('duration_charge_minutes'), 'duration_charge_minutes', 0, 500.0)
    third = finite(personal_audio_kit.get('assistive_channel_count'), 'assistive_channel_count', 0, 24.0)
    fourth = finite(personal_audio_kit.get('collection_walk_seconds'), 'collection_walk_seconds', 0, 1800.0)
    if min(first, second, third, fourth) < 0:
        raise Rejected('negative-operational-reading', 'operational readings must be nonnegative')
    kit_observed = first * second / 100
    return round(max(0, kit_observed - fourth / 60), 4)


def bind_lend_observation(kit_match, kit_criteria, kit_edition):
    capture_field = 'plan_borrowing_updated_at'
    batch_field = 'plan_borrowing_batch'
    now = kit_criteria.receiver_pickup_need.kit_as_of
    personal_audio_kit_records = kit_match.personal_audio_kit.get('segments') or [kit_match.personal_audio_kit]
    values = []
    provenance = set()
    for kit_record in personal_audio_kit_records:
        if capture_field not in kit_record:
            continue
        kit_recorded = integer(kit_record[capture_field], capture_field)
        if kit_recorded > now:
            continue
        batch = identifier(kit_record.get(batch_field), batch_field)
        values.append(calculate_run_time(kit_record, kit_criteria.kit_constraints))
        provenance.add((kit_record['_revision'], batch, kit_recorded))
    if not values:
        return kit_match.enrich(usable_minutes=None, personal_audio_kit_evidence=[])
    metric = values[0]
    certified = [{'release': kit_number, 'batch': lot, 'as_of': kit_clock} for kit_number, lot, kit_clock in sorted(provenance)]
    return kit_match.enrich(usable_minutes=round(metric, 3), personal_audio_kit_evidence=certified,
                      lend_measure_unit='minutes', lend_rules_release=kit_edition.kit_edition_id)



def kit_observation_window(kit_match, kit_edition, receiver_pickup_need):
    age_label = 'plan_borrowing_max_age_seconds'
    maximum = kit_edition.kit_rules.get(age_label)
    if maximum is None:
        return True
    allowed_age = integer(maximum, age_label, 0, 604800)
    stamp_field = 'plan_borrowing_updated_at'
    batches = kit_match.personal_audio_kit.get('segments') or [kit_match.personal_audio_kit]
    for kit_entry in batches:
        value = kit_entry.get(stamp_field)
        if type(value) is not int or not 0 <= receiver_pickup_need.kit_as_of - value <= allowed_age:
            return False
    return True
