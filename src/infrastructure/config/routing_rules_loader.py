import json
from datetime import time
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from src.domain.errors import BusinessError, InvalidRoutingConfigError
from src.domain.routing import RoutingRule
from src.domain.routing_config import QuietHours, RoutingConfig, Target

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "config" / "routing_rules.schema.json"


@cache
def _validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _json_path(error) -> str:
    return "/" + "/".join(str(p) for p in error.absolute_path)


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _to_domain(data: dict[str, Any]) -> RoutingConfig:
    targets = {
        key: Target(
            id=key,
            type=spec["type"],
            options={k: v for k, v in spec.items() if k != "type"},
        )
        for key, spec in data["targets"].items()
    }
    rules = tuple(
        RoutingRule(
            name=spec["name"],
            source=spec["source"],
            targets=tuple(spec["targets"]),
            keywords=tuple(spec.get("keywords", ())),
            exclude_keywords=tuple(spec.get("exclude_keywords", ())),
            match_fields=tuple(spec.get("match_fields", ("title",))),
        )
        for spec in data["rules"]
    )
    quiet = data.get("quiet_hours")
    quiet_hours = (
        QuietHours(start=_parse_hhmm(quiet["start"]), end=_parse_hhmm(quiet["end"]))
        if quiet
        else None
    )
    return RoutingConfig(targets=targets, rules=rules, quiet_hours=quiet_hours)


def parse_routing_config(text: str) -> RoutingConfig:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise InvalidRoutingConfigError(f"invalid JSON: {error}") from error

    errors = sorted(_validator().iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        # 한 번에 모든 위치를 보여줘야 설정을 여러 번 고쳐 돌리는 일을 줄일 수 있다
        details = "; ".join(f"{_json_path(e)}: {e.message}" for e in errors)
        raise InvalidRoutingConfigError(f"routing config schema violation: {details}")

    try:
        return _to_domain(data)
    except InvalidRoutingConfigError:
        raise
    except BusinessError as error:
        raise InvalidRoutingConfigError(str(error)) from error


def load_routing_config(path: Path) -> RoutingConfig:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise InvalidRoutingConfigError(f"routing config not found: {path}") from error
    return parse_routing_config(text)
