"""Convert our Pydantic tool schemas into the OpenAPI subset Gemini function declarations accept."""
from __future__ import annotations

from typing import Any

from ..agent.tools import REGISTRY

_KEEP = {"type", "description", "enum", "properties", "required", "items", "nullable", "minimum", "maximum", "format"}


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Drop titles/defaults/$defs, turn Optional (anyOf [X, null]) into X + nullable, keep the rest."""
    if "anyOf" in schema:
        options = [s for s in schema["anyOf"] if s.get("type") != "null"]
        merged = {**(options[0] if options else {}), **{k: v for k, v in schema.items() if k != "anyOf"}}
        if len(options) < len(schema["anyOf"]):
            merged["nullable"] = True
        return to_gemini_schema(merged)
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _KEEP:
            continue
        if key == "properties":
            out[key] = {name: to_gemini_schema(prop) for name, prop in value.items()}
        elif key == "items":
            out[key] = to_gemini_schema(value)
        else:
            out[key] = value
    if "exclusiveMinimum" in schema and "minimum" not in out:
        out["minimum"] = schema["exclusiveMinimum"]
    if "enum" in out and "type" not in out:
        out["type"] = "string"
    return out


def function_declarations() -> list[dict[str, Any]]:
    """Every business tool, as Gemini function declarations."""
    decls = []
    for tool in REGISTRY.values():
        params = to_gemini_schema(tool.args_model.model_json_schema())
        decl: dict[str, Any] = {"name": tool.name, "description": tool.description}
        if params.get("properties"):
            decl["parameters"] = params
        decls.append(decl)
    return decls
