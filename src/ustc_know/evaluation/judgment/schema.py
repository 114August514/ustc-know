"""JSON Schema 2020-12 validation for trusted judgment artifacts."""
from functools import lru_cache
from importlib.resources import files
import json

from jsonschema import Draft202012Validator, FormatChecker


def _load_schema(name):
    return json.loads(files(__package__).joinpath(name).read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def validator(name="judgment-event-v1.schema.json"):
    schema = _load_schema(name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate_object(value, *, schema_name="judgment-event-v1.schema.json"):
    errors = sorted(validator(schema_name).iter_errors(value), key=lambda error: (list(error.absolute_path), error.message))
    if errors:
        error = errors[0]
        location = "/" + "/".join(str(part) for part in error.absolute_path)
        raise ValueError(f"{schema_name} validation failed at {location}: {error.message}")
    return value
