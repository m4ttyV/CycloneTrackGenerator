"""Record cards and guarded updates. IDs come from rendered objects."""
from datetime import date, datetime
import math
import hashlib
import json


def _json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def get_record(connection, kind, key, lock=False):
    if kind == "observation":
        query = """
            SELECT cp.id, cp.cic_id, cp.datetime, ST_X(cp.coord::geometry) AS lon,
                   ST_Y(cp.coord::geometry) AS lat, cp.slp, cp.velocity, cp.wind_max,
                   cp.wind_radius_50_1, cp.wind_radius_50_2,
                   cp.wind_radius_30_1, cp.wind_radius_30_2, cp.direction_rumb,
                   cp.cic_stage_type_id, ct.name_rus AS stage_name, cp.info, cp.dti
            FROM ciclones.cic_property cp
            LEFT JOIN ciclones.cic_type ct ON ct.id = cp.cic_stage_type_id
            WHERE cp.id = %s
        """
    elif kind == "cyclone":
        query = """
            SELECT c.id, c.name, c.cic_type_id, ct.name_rus AS type_name,
                   c.cic_sub_type_id, st.name_rus AS subtype_name,
                   c.datasource_id, ds.name_rus AS datasource_name, c.info, c.dti, c.dtu
            FROM ciclones.cic c
            LEFT JOIN ciclones.cic_type ct ON ct.id = c.cic_type_id
            LEFT JOIN ciclones.cic_type st ON st.id = c.cic_sub_type_id
            LEFT JOIN ciclones.cic_type ds ON ds.id = c.datasource_id
            WHERE c.id = %s
        """
    else:
        raise ValueError("Unsupported record kind")
    if lock:
        query += ' FOR UPDATE OF ' + ('cp' if kind == 'observation' else 'c')
    with connection.cursor() as cursor:
        cursor.execute(query, (key,))
        row = cursor.fetchone()
        if row is None:
            raise LookupError("Record no longer exists; rebuild the preview")
        return {column[0]: _json_value(value) for column, value in zip(cursor.description, row)}


def get_dictionaries(connection):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT id, name_rus, dic_part FROM ciclones.cic_type
            WHERE dic_part IN ('Тип', 'Подтип', 'Стадия', 'Источник') AND id <> 16
            ORDER BY dic_part, id
        """)
        return [{"id": row[0], "name": row[1], "category": row[2]}
                for row in cursor.fetchall()]


# SQL identifiers below are static and explicitly allowlisted.
OBSERVATION_NUMERIC = frozenset(("slp", "velocity", "wind_max",
    "wind_radius_50_1", "wind_radius_50_2", "wind_radius_30_1", "wind_radius_30_2"))
OBSERVATION_TEXT = frozenset(("direction_rumb", "info"))
CYCLONE_TEXT = frozenset(("name", "info"))
DICTIONARY_FIELDS = {"cic_type_id": "Тип", "cic_sub_type_id": "Подтип",
                     "datasource_id": "Источник", "cic_stage_type_id": "Стадия"}


class EditConflict(Exception):
    pass


def record_version(record):
    """Opaque digest of the full card. Never rely on observation dti as a version."""
    raw = json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _number(value, key, nullable=False):
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key}: expected a finite number")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError(f"{key}: expected a finite number") from exc
    if not math.isfinite(value):
        raise ValueError(f"{key}: expected a finite number")
    return value


def validate_changes(kind, changes):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Provide at least one changed field")
    if kind not in ("observation", "cyclone"):
        raise ValueError("Unsupported record kind")
    allowed = (OBSERVATION_NUMERIC | OBSERVATION_TEXT |
               {"lat", "lon", "datetime", "cic_stage_type_id"}) if kind == "observation" else (
               CYCLONE_TEXT | {"cic_type_id", "cic_sub_type_id", "datasource_id"})
    if not changes.keys() <= allowed:
        raise ValueError("Unsupported or read-only field")
    normalized = {}
    for key, value in changes.items():
        if key in OBSERVATION_NUMERIC:
            value = _number(value, key, nullable=True)
            if value is not None and (value < 0 or (key == "slp" and value == 0)):
                raise ValueError(f"{key}: invalid negative or zero pressure value")
        elif key in OBSERVATION_TEXT | CYCLONE_TEXT:
            if value is not None and (not isinstance(value, str) or "\x00" in value):
                raise ValueError(f"{key}: expected text or null")
        elif key in ("lat", "lon"):
            value = _number(value, key)
            if key == "lat" and not -90 <= value <= 90:
                raise ValueError("Latitude must be between -90 and 90")
            if key == "lon":
                if not -180 <= value <= 360:
                    raise ValueError("Longitude must be between -180 and 360")
                if value > 180:
                    value -= 360
        elif key == "datetime":
            if not isinstance(value, str) or "T" not in value:
                raise ValueError("datetime must be an ISO local timestamp")
            value = datetime.fromisoformat(value)
            if value.tzinfo is not None:
                raise ValueError("datetime must not contain a timezone offset")
        elif key in DICTIONARY_FIELDS:
            if value is None and key == "cic_stage_type_id":
                pass
            elif isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 2147483647:
                raise ValueError(f"{key}: invalid dictionary ID")
            elif key == "cic_type_id" and value not in (1, 3, 4):
                raise ValueError("Unsupported cyclone type")
        normalized[key] = value
    return normalized


def update_record(connection, kind, key, expected_version, changes):
    """Caller owns connection. Commit only on successful return; rollback on error."""
    if not isinstance(expected_version, str) or len(expected_version) != 64:
        raise ValueError("A record version is required; reopen the card")
    values = validate_changes(kind, changes)
    with connection:
        current = get_record(connection, kind, key, lock=True)
        if record_version(current) != expected_version:
            raise EditConflict("Запись уже изменена. Закройте карточку и откройте её заново.")
        # Skip equivalent values, including canonicalized longitude and timestamps.
        values = {k: v for k, v in values.items() if _json_value(v) != current.get(k)}
        if not values:
            return {"record": current, "version": record_version(current), "changed": False}
        with connection.cursor() as cursor:
            for field, value in values.items():
                if field in DICTIONARY_FIELDS and value is not None:
                    cursor.execute(
                        "SELECT id FROM ciclones.cic_type WHERE id = %s AND dic_part = %s AND id <> 16",
                        (value, DICTIONARY_FIELDS[field]))
                    if cursor.fetchone() is None:
                        raise ValueError(f"{field}: dictionary ID does not belong to its category")
            clauses, params = [], []
            if "lon" in values or "lat" in values:
                lon = values.pop("lon", current["lon"])
                lat = values.pop("lat", current["lat"])
                clauses.append("coord = ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography")
                params.extend((lon, lat))
            for field, value in values.items():
                clauses.append(field + " = %s")
                params.append(value)
            table = "ciclones.cic_property" if kind == "observation" else "ciclones.cic"
            if kind == "cyclone":
                clauses.append("dtu = now()")
            params.append(key)
            cursor.execute("UPDATE " + table + " SET " + ", ".join(clauses)
                           + " WHERE id = %s RETURNING id", tuple(params))
            if cursor.fetchone() != (key,):
                raise EditConflict("Запись не обновлена. Откройте карточку заново.")
        updated = get_record(connection, kind, key)
        return {"record": updated, "version": record_version(updated), "changed": True}
