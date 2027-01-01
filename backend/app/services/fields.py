"""Field definition validation and dynamic entry data validation.

Field definitions are validated at schema-write time (types, options, defaults,
relation targets). Entry data is validated against a Pydantic model compiled
from the field definitions and cached by schema hash.
"""
import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from typing import Annotated, Any, Callable

from fastapi import HTTPException, status
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    ValidationError,
    create_model,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.sanitize import sanitize_html
from app.models import Collection, CollectionEntry, Media
from app.schemas.collection import FieldDefinition, FieldType

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_ALLOWED_OPTIONS: dict[str, set[str]] = {
    "text": {"max_length"},
    "textarea": {"max_length"},
    "richtext": {"max_length"},
    "number": {"integer", "min", "max"},
    "boolean": set(),
    "date": set(),
    "datetime": set(),
    "select": {"choices"},
    "multiselect": {"choices", "min_items", "max_items"},
    "media": set(),
    "relation": {"collection_id", "multiple"},
}

_STRING_TYPES = {"text", "textarea", "richtext"}

#: PostgreSQL ``integer`` (int4) range; larger IDs would raise DataError.
_MAX_DB_ID = 2_147_483_647

_MODEL_CACHE: dict[str, type[BaseModel]] = {}

# Field keys become attributes of a compiled Pydantic model. Names that clash
# with BaseModel attributes/methods (model_dump, model_config, ...) would break
# validation or raise at model creation time, so they are rejected.
_RESERVED_FIELD_KEYS: frozenset[str] = frozenset(dir(BaseModel))


def _is_reserved_key(key: str) -> bool:
    return key.startswith("model_") or key in _RESERVED_FIELD_KEYS


def _error(message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> None:
    raise HTTPException(status_code=status_code, detail=message)


def safe_field_definitions(raw_fields: Any) -> list[dict]:
    """Return stored field definitions as a list of dicts (legacy-tolerant)."""
    if not isinstance(raw_fields, list):
        return []
    return [field for field in raw_fields if isinstance(field, dict)]


def field_options(field: dict) -> dict:
    """Return field options only if stored as a dict (legacy-tolerant)."""
    options = field.get("options")
    return options if isinstance(options, dict) else {}


def field_choices(field: dict) -> list[dict]:
    """Return valid choice dicts (``value``/``label`` strings) from options."""
    choices = field_options(field).get("choices")
    if not isinstance(choices, list):
        return []
    return [
        choice
        for choice in choices
        if isinstance(choice, dict)
        and isinstance(choice.get("value"), str)
        and isinstance(choice.get("label"), str)
    ]


def _german_pydantic_message(error: dict) -> str:
    """Translate the common Pydantic error types into German messages."""
    kind = error.get("type")
    ctx = error.get("ctx") or {}
    if kind == "missing":
        return "ist ein Pflichtfeld."
    if kind == "extra_forbidden":
        return "ist nicht erlaubt."
    if kind == "string_too_long":
        return f"darf höchstens {ctx.get('max_length')} Zeichen lang sein."
    if kind == "string_too_short":
        return f"muss mindestens {ctx.get('min_length')} Zeichen lang sein."
    if kind == "string_pattern_mismatch":
        return "hat ein ungültiges Format."
    if kind == "enum":
        return f"muss einer der erlaubten Werte sein ({ctx.get('expected', '')})."
    if kind == "bool_parsing":
        return "muss ein Wahrheitswert (true/false) sein."
    if kind == "int_parsing":
        return "muss eine Ganzzahl sein."
    if kind == "int_type":
        return "muss eine Ganzzahl sein."
    if kind == "dict_type":
        return "muss ein JSON-Objekt sein."
    if kind == "list_type":
        return "muss eine Liste sein."
    if kind == "string_type":
        return "muss ein Text sein."
    if kind == "too_long":
        limit = ctx.get("max_length")
        unit = "Eintrag" if limit == 1 else "Einträge"
        return f"darf höchstens {limit} {unit} enthalten."
    if kind == "too_short":
        limit = ctx.get("min_length")
        unit = "Eintrag" if limit == 1 else "Einträge"
        return f"muss mindestens {limit} {unit} enthalten."
    if kind == "value_error":
        message = error.get("msg", "")
        prefix = "Value error, "
        if message.startswith(prefix):
            message = message[len(prefix) :]
        if message.startswith("value is not a valid email address"):
            return "ist keine gültige E-Mail-Adresse."
        return message or "ist ungültig."
    if kind in ("greater_than_equal", "greater_than"):
        return f"muss mindestens {ctx.get('ge', ctx.get('gt'))} sein."
    if kind in ("less_than_equal", "less_than"):
        return f"darf höchstens {ctx.get('le', ctx.get('lt'))} sein."
    if kind == "json_invalid":
        return "ist kein gültiges JSON."
    return "ist ungültig."


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normalize_field(raw: FieldDefinition | dict) -> dict:
    if isinstance(raw, FieldDefinition):
        field = raw.model_dump()
    elif isinstance(raw, dict):
        try:
            field = FieldDefinition.model_validate(raw).model_dump()
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(part) for part in first["loc"])
            if loc.endswith("key"):
                message = "Der Feld-Key muss mit einem Kleinbuchstaben beginnen und darf nur Kleinbuchstaben, Ziffern und Unterstriche enthalten."
            elif loc.endswith("label"):
                message = "Das Label ist ein Pflichtfeld (1–255 Zeichen)."
            elif loc.endswith("type"):
                message = "Unbekannter Feldtyp."
            else:
                message = _german_pydantic_message(first)
            _error(f"Ungültige Felddefinition ({loc or 'Feld'}): {message}")
    else:
        _error("Ungültige Felddefinition.")
    ftype = getattr(field["type"], "value", field["type"])
    if _is_reserved_key(field["key"]):
        _error(
            f"Der Feld-Key '{field['key']}' ist reserviert und kann nicht verwendet werden."
        )
    return {
        "key": field["key"],
        "label": field["label"],
        "type": ftype,
        "required": bool(field.get("required", False)),
        "help_text": field.get("help_text"),
        "default": field.get("default"),
        "options": field.get("options") or {},
    }


def _validate_options(field: dict, db: Session, self_collection_id: int | None) -> dict:
    key = field["key"]
    ftype = field["type"]
    options = field["options"]
    allowed = _ALLOWED_OPTIONS[ftype]
    unknown = sorted(set(options) - allowed)
    if unknown:
        _error(
            f"Unbekannte Option '{unknown[0]}' für Feld '{key}' (Typ '{ftype}')."
        )

    normalized: dict[str, Any] = {}

    if ftype in _STRING_TYPES:
        if "max_length" in options:
            value = options["max_length"]
            if not _is_int(value) or value <= 0:
                _error(
                    f"Option 'max_length' von Feld '{key}' muss eine positive "
                    "Ganzzahl sein."
                )
            normalized["max_length"] = value
    elif ftype == "number":
        if "integer" in options:
            if not isinstance(options["integer"], bool):
                _error(
                    f"Option 'integer' von Feld '{key}' muss ein Wahrheitswert sein."
                )
            normalized["integer"] = options["integer"]
        for name in ("min", "max"):
            if name in options and options[name] is not None:
                if not _is_number(options[name]):
                    _error(
                        f"Option '{name}' von Feld '{key}' muss eine Zahl sein."
                    )
                if isinstance(options[name], float) and not math.isfinite(options[name]):
                    _error(
                        f"Option '{name}' von Feld '{key}' muss eine endliche Zahl sein."
                    )
                normalized[name] = options[name]
        if (
            "min" in normalized
            and "max" in normalized
            and normalized["min"] > normalized["max"]
        ):
            _error(
                f"Option 'min' von Feld '{key}' darf nicht größer als 'max' sein."
            )
    elif ftype in ("select", "multiselect"):
        choices = options.get("choices")
        if not isinstance(choices, list) or not choices:
            _error(
                f"Feld '{key}' benötigt eine nicht-leere Liste 'choices'."
            )
        seen: set[str] = set()
        normalized_choices: list[dict[str, str]] = []
        for choice in choices:
            if not isinstance(choice, dict):
                _error(f"Ungültige Auswahl in Feld '{key}'.")
            extra = sorted(set(choice) - {"value", "label"})
            if extra:
                _error(
                    f"Unbekannte Eigenschaft '{extra[0]}' in Auswahl von Feld '{key}'."
                )
            value = choice.get("value")
            label = choice.get("label")
            if not isinstance(value, str) or not value.strip():
                _error(
                    f"Auswahlwert in Feld '{key}' muss ein nicht-leerer Text sein."
                )
            if not isinstance(label, str) or not label.strip():
                _error(
                    f"Auswahl-Label in Feld '{key}' muss ein nicht-leerer Text sein."
                )
            if value in seen:
                _error(
                    f"Auswahlwert '{value}' ist in Feld '{key}' doppelt vorhanden."
                )
            seen.add(value)
            normalized_choices.append({"value": value, "label": label})
        normalized["choices"] = normalized_choices
        if ftype == "multiselect":
            for name in ("min_items", "max_items"):
                if name in options and options[name] is not None:
                    value = options[name]
                    if not _is_int(value) or value < 0:
                        _error(
                            f"Option '{name}' von Feld '{key}' muss eine "
                            "nicht-negative Ganzzahl sein."
                        )
                    normalized[name] = value
            if (
                "min_items" in normalized
                and "max_items" in normalized
                and normalized["min_items"] > normalized["max_items"]
            ):
                _error(
                    f"Option 'min_items' von Feld '{key}' darf nicht größer als "
                    "'max_items' sein."
                )
    elif ftype == "relation":
        collection_id = options.get("collection_id")
        if not _is_int(collection_id) or not 1 <= collection_id <= _MAX_DB_ID:
            _error(
                f"Feld '{key}' benötigt die Option 'collection_id' (Ganzzahl)."
            )
        if collection_id != self_collection_id:
            if db.get(Collection, collection_id) is None:
                _error(
                    f"Zielsammlung mit der ID {collection_id} existiert nicht "
                    f"(Feld '{key}')."
                )
        multiple = options.get("multiple", False)
        if not isinstance(multiple, bool):
            _error(
                f"Option 'multiple' von Feld '{key}' muss ein Wahrheitswert sein."
            )
        normalized["collection_id"] = collection_id
        normalized["multiple"] = multiple

    return normalized


def _build_value_validator(field: dict) -> Callable[[Any], Any]:
    """Build the type validator for a single field definition."""
    ftype = field["type"]
    options = field_options(field)
    required = bool(field.get("required", False))

    def check_text(value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("muss ein Text sein.")
        if ftype == "richtext":
            text = sanitize_html(value)
        else:
            text = value.strip()
        if text == "":
            if required:
                raise ValueError("darf nicht leer sein.")
            return None
        max_length = options.get("max_length")
        if ftype == "text" and max_length is None:
            max_length = 255
        if not _is_int(max_length) or max_length <= 0:
            max_length = 255 if ftype == "text" else None
        if max_length is not None and len(text) > max_length:
            raise ValueError(f"darf höchstens {max_length} Zeichen lang sein.")
        return text

    def check_number(value: Any) -> Any:
        if not _is_number(value):
            raise ValueError("muss eine Zahl sein.")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("muss eine Zahl sein.")
        if isinstance(value, int):
            # JSON integers can be arbitrarily large; the DB stores numeric.
            pass
        if options.get("integer") and not _is_int(value):
            raise ValueError("muss eine Ganzzahl sein.")
        minimum = options.get("min")
        maximum = options.get("max")
        if _is_number(minimum) and value < minimum:
            raise ValueError(f"muss mindestens {minimum} sein.")
        if _is_number(maximum) and value > maximum:
            raise ValueError(f"darf höchstens {maximum} sein.")
        return value

    def check_boolean(value: Any) -> Any:
        if not isinstance(value, bool):
            raise ValueError("muss ein Wahrheitswert (true/false) sein.")
        return value

    def check_date(value: Any) -> Any:
        if not isinstance(value, str) or not _DATE_RE.match(value):
            raise ValueError("muss ein Datum im Format YYYY-MM-DD sein.")
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError("ist kein gültiges Datum.") from None
        return value

    def check_datetime(value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("muss ein ISO-8601-Zeitstempel sein.")
        raw = value.strip()
        if raw.endswith(("Z", "z")):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            raise ValueError("muss ein ISO-8601-Zeitstempel sein.") from None
        if parsed.tzinfo is None:
            raise ValueError("muss eine Zeitzone enthalten.")
        utc = parsed.astimezone(timezone.utc)
        return utc.isoformat().replace("+00:00", "Z")

    def check_select(value: Any) -> Any:
        allowed = [choice["value"] for choice in field_choices(field)]
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(
                f"muss einer der erlaubten Werte sein ({', '.join(allowed)})."
            )
        return value

    def check_multiselect(value: Any) -> Any:
        if not isinstance(value, list):
            raise ValueError("muss eine Liste sein.")
        allowed = [choice["value"] for choice in field_choices(field)]
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                raise ValueError(
                    f"enthält einen ungültigen Wert ({', '.join(allowed)} erlaubt)."
                )
            if item in seen:
                raise ValueError(f"enthält den Wert '{item}' doppelt.")
            seen.add(item)
        min_items = options.get("min_items")
        max_items = options.get("max_items")
        if _is_int(min_items) and len(value) < min_items:
            raise ValueError(f"muss mindestens {min_items} Werte enthalten.")
        if _is_int(max_items) and len(value) > max_items:
            raise ValueError(f"darf höchstens {max_items} Werte enthalten.")
        if not value:
            if required:
                raise ValueError("darf nicht leer sein.")
            return None
        return value

    def check_media(value: Any) -> Any:
        if not _is_int(value) or not 1 <= value <= _MAX_DB_ID:
            raise ValueError("muss eine Medien-ID (Ganzzahl) sein.")
        return value

    def check_relation(value: Any) -> Any:
        if options.get("multiple"):
            if not isinstance(value, list):
                raise ValueError("muss eine Liste von Eintrags-IDs sein.")
            seen: set[int] = set()
            for item in value:
                if not _is_int(item) or not 1 <= item <= _MAX_DB_ID:
                    raise ValueError("muss eine Liste von Eintrags-IDs sein.")
                if item in seen:
                    raise ValueError(f"enthält die ID {item} doppelt.")
                seen.add(item)
            if not value:
                if required:
                    raise ValueError("darf nicht leer sein.")
                return None
            return value
        if not _is_int(value) or not 1 <= value <= _MAX_DB_ID:
            raise ValueError("muss eine Eintrags-ID (Ganzzahl) sein.")
        return value

    validators: dict[str, Callable[[Any], Any]] = {
        "text": check_text,
        "textarea": check_text,
        "richtext": check_text,
        "number": check_number,
        "boolean": check_boolean,
        "date": check_date,
        "datetime": check_datetime,
        "select": check_select,
        "multiselect": check_multiselect,
        "media": check_media,
        "relation": check_relation,
    }
    inner = validators[ftype]

    def validate(value: Any) -> Any:
        if value is None:
            if required:
                raise ValueError("ist ein Pflichtfeld.")
            return None
        return inner(value)

    return validate


def _check_db_references(db: Session, field: dict, value: Any) -> None:
    """Verify media/relation targets exist in the database."""
    if value is None:
        return
    key = field["key"]
    ftype = field["type"]
    options = field_options(field)
    if ftype == "media":
        if db.get(Media, value) is None:
            _error(f"Feld '{key}': Medium mit der ID {value} existiert nicht.")
    elif ftype == "relation":
        target = options.get("collection_id")
        if not _is_int(target) or not 1 <= target <= _MAX_DB_ID:
            _error(f"Feld '{key}': Die Zielsammlung ist ungültig konfiguriert.")
        ids = value if options.get("multiple") else [value]
        existing = set(
            db.scalars(
                select(CollectionEntry.id).where(
                    CollectionEntry.collection_id == target,
                    CollectionEntry.id.in_(ids),
                )
            ).all()
        )
        missing = [item for item in ids if item not in existing]
        if missing:
            _error(
                f"Feld '{key}': Eintrag mit der ID {missing[0]} existiert nicht "
                "in der Zielsammlung."
            )


def validate_field_value(db: Session, field: dict, value: Any) -> Any:
    """Validate and normalize a single field value (e.g. collection filters).

    Empty optional values (``None``, blank strings, empty lists) are rejected
    because filters must not be empty. Errors are German 422 responses naming
    the field key.
    """
    raw_key = field.get("key")
    key = raw_key if isinstance(raw_key, str) else ""
    ftype = field.get("type")
    if not isinstance(ftype, str) or ftype not in _ALLOWED_OPTIONS:
        _error(f"Feld '{key}': Unbekannter Feldtyp.")
    if isinstance(value, str) and len(value) > 10_000:
        _error(f"Feld '{key}': darf höchstens 10000 Zeichen lang sein.")
    if isinstance(value, list) and len(value) > 100:
        _error(f"Feld '{key}': darf höchstens 100 Werte enthalten.")
    safe_field = {**field, "key": key, "type": ftype, "required": False}
    validator = _build_value_validator(safe_field)
    try:
        result = validator(value)
    except (ValueError, OverflowError) as exc:
        message = str(exc)
        prefix = "Value error, "
        if message.startswith(prefix):
            message = message[len(prefix) :]
        _error(f"Feld '{key}': {message}")
    if result is None:
        _error(f"Feld '{key}': darf nicht leer sein.")
    _check_db_references(db, safe_field, result)
    return result


def validate_field_definitions(
    fields: list[FieldDefinition | dict],
    db: Session,
    self_collection_id: int | None = None,
) -> list[dict]:
    """Validate field definitions (types, options, defaults) and normalize them."""
    if not isinstance(fields, list):
        _error("Felder müssen eine Liste sein.")
    normalized: list[dict] = []
    seen_keys: set[str] = set()
    for raw in fields:
        field = _normalize_field(raw)
        key = field["key"]
        if key in seen_keys:
            _error(f"Der Feld-Key '{key}' wird mehrfach verwendet.")
        seen_keys.add(key)
        field["options"] = _validate_options(field, db, self_collection_id)
        default = field.get("default")
        if default is not None:
            validator = _build_value_validator({**field, "required": False})
            try:
                normalized_default = validator(default)
            except (ValueError, OverflowError) as exc:
                _error(f"Ungültiger Standardwert für Feld '{key}': {exc}")
            if normalized_default is None:
                _error(f"Ungültiger Standardwert für Feld '{key}': darf nicht leer sein.")
            _check_db_references(db, field, normalized_default)
            field["default"] = normalized_default
        normalized.append(field)
    return normalized


def validate_title_slug_fields(
    fields: list[dict],
    title_field: str | None,
    slug_field: str | None,
    status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT,
) -> None:
    """Validate that title_field/slug_field reference suitable fields."""
    by_key = {
        field["key"]: field
        for field in safe_field_definitions(fields)
        if isinstance(field.get("key"), str)
    }
    if title_field is not None:
        field = by_key.get(title_field)
        if field is None or field.get("type") not in ("text", "textarea"):
            _error(
                "Das Titel-Feld muss auf ein Text- oder Textarea-Feld verweisen.",
                status_code,
            )
    if slug_field is not None:
        field = by_key.get(slug_field)
        if field is None or field.get("type") != "text":
            _error(
                "Das Slug-Feld muss auf ein Text-Feld verweisen.",
                status_code,
            )


def compile_entry_model(fields: list[dict]) -> type[BaseModel]:
    """Compile (and cache by schema hash) a Pydantic model for entry data."""
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    cached = _MODEL_CACHE.get(digest)
    if cached is not None:
        return cached

    model_fields: dict[str, Any] = {}
    for field in fields:
        validator = _build_value_validator(field)
        model_fields[field["key"]] = (
            Annotated[Any, BeforeValidator(validator)],
            None,
        )
    model = create_model(
        "EntryDataModel",
        __config__=ConfigDict(
            extra="forbid", validate_default=True, protected_namespaces=()
        ),
        **model_fields,
    )
    _MODEL_CACHE[digest] = model
    return model


def _format_validation_error(exc: ValidationError) -> str:
    messages: list[str] = []
    for error in exc.errors():
        loc = error.get("loc") or ()
        field_key = str(loc[-1]) if loc else "data"
        message = error.get("msg", "ist ungültig.")
        if message.startswith("Value error, "):
            message = message[len("Value error, ") :]
        messages.append(f"Feld '{field_key}': {message}")
    return "; ".join(messages)


def validate_entry_data_with_fields(
    db: Session, fields: list[dict], data: dict[str, Any]
) -> dict[str, Any]:
    """Validate and normalize entry data against the given field definitions."""
    if not isinstance(data, dict):
        _error("Die Eintragsdaten müssen ein JSON-Objekt sein.")

    all_safe_fields = safe_field_definitions(fields)
    fields = [
        field
        for field in all_safe_fields
        if isinstance(field.get("key"), str)
        and not _is_reserved_key(field["key"])
        and isinstance(field.get("type"), str)
        and field.get("type") in _ALLOWED_OPTIONS
    ]
    field_keys = {field["key"] for field in fields}
    # Legacy rows may still contain keys that are reserved or no longer valid;
    # ignore them instead of blocking every subsequent edit.
    legacy_ignored = {
        field["key"]
        for field in all_safe_fields
        if isinstance(field.get("key"), str)
        and field["key"] not in field_keys
    }
    unknown = [
        key for key in data if key not in field_keys and key not in legacy_ignored
    ]
    if unknown:
        _error(f"Unbekanntes Feld '{unknown[0]}'.")
    data = {key: value for key, value in data.items() if key in field_keys}

    input_data = dict(data)
    for field in fields:
        key = field["key"]
        if key not in input_data:
            default = field.get("default")
            input_data[key] = default if default is not None else None

    model = compile_entry_model(fields)
    try:
        validated = model.model_validate(input_data)
    except ValidationError as exc:
        _error(_format_validation_error(exc))

    result = validated.model_dump()
    for field in fields:
        _check_db_references(db, field, result[field["key"]])
    return result


def validate_entry_data(db: Session, collection: Collection, data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize entry data against a collection's fields."""
    fields = [dict(field) for field in safe_field_definitions(collection.fields)]
    return validate_entry_data_with_fields(db, fields, data)
