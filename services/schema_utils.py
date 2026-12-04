"""Turn a Pydantic model into a Groq strict-mode JSON Schema.

Strict mode requires every property to be listed in ``required`` and every
object to set ``additionalProperties`` to false. Nullable unions are written as
``type: ["string", "null"]``. Pydantic remains the validator after the call.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Return a schema that satisfies Groq strict structured output."""

    raw = model.model_json_schema()
    raw.pop("$schema", None)
    return _normalize(raw)


def _normalize(node: Any) -> Any:
    """Walk a Pydantic schema and rewrite it into the shape Groq strict mode accepts."""

    if isinstance(node, list):
        return [_normalize(item) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node:
        kept: dict[str, Any] = {"$ref": node["$ref"]}
        if "description" in node:
            kept["description"] = node["description"]
        return kept

    cleaned = dict(node)
    for drop in ("title", "default", "examples"):
        cleaned.pop(drop, None)

    if "anyOf" in cleaned:
        converted = _collapse_null_union(cleaned["anyOf"])
        if converted is not None:
            cleaned.pop("anyOf")
            cleaned["type"] = converted
        else:
            cleaned["anyOf"] = [_normalize(item) for item in cleaned["anyOf"]]

    if "properties" in cleaned or cleaned.get("type") == "object":
        properties = cleaned.get("properties", {})
        cleaned["type"] = "object"
        cleaned["properties"] = {key: _normalize(value) for key, value in properties.items()}
        cleaned["required"] = list(properties.keys())
        cleaned["additionalProperties"] = False

    if cleaned.get("type") == "array" and "items" in cleaned:
        cleaned["items"] = _normalize(cleaned["items"])

    if "$defs" in cleaned:
        cleaned["$defs"] = {key: _normalize(value) for key, value in cleaned["$defs"].items()}

    return cleaned


def _collapse_null_union(options: list[Any]) -> list[str] | None:
    """Convert a simple ``anyOf`` of primitive types and null into a type array."""

    types: list[str] = []
    for option in options:
        if not isinstance(option, dict):
            return None
        extra = set(option) - {"type", "description"}
        if extra or "type" not in option or not isinstance(option["type"], str):
            return None
        types.append(option["type"])
    if not types:
        return None
    return types
