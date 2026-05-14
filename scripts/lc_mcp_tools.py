"""Build LangChain StructuredTools from MCP tool specs (JSON Schema -> Pydantic)."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, create_model


def json_schema_to_pydantic_model(tool_name: str, schema: dict) -> type[BaseModel]:
    """Map a simple JSON Schema object to a Pydantic model for tool args."""
    props = (schema or {}).get("properties") or {}
    required = set((schema or {}).get("required") or [])
    safe = "".join(c if c.isalnum() or c == "_" else "_" for c in tool_name) or "Tool"
    safe = (safe[:56] + "Input") if len(safe) > 56 else (safe + "Input")

    fields: dict[str, tuple[Any, Any]] = {}
    for pname, pdef in props.items():
        if not isinstance(pdef, dict):
            continue
        desc = (pdef.get("description") or "")[:2000]
        jt = pdef.get("type")
        if jt == "string" or jt is None:
            py_t: Any = str
        elif jt == "integer":
            py_t = int
        elif jt == "number":
            py_t = float
        elif jt == "boolean":
            py_t = bool
        elif jt == "array":
            py_t = list[Any]
        elif jt == "object":
            py_t = dict[str, Any]
        else:
            py_t = str
        if pname in required:
            fields[pname] = (py_t, Field(..., description=desc))
        else:
            fields[pname] = (py_t | None, Field(default=None, description=desc))

    if not fields:
        return type(safe, (BaseModel,), {"model_config": ConfigDict(extra="forbid")})

    return create_model(safe, __config__=ConfigDict(extra="forbid"), **fields)


def mcp_tools_to_langchain(
    mcp_client: Any,
    tool_specs: list[dict[str, Any]],
    max_tool_chars: int,
) -> list[StructuredTool]:
    tools: list[StructuredTool] = []
    for spec in tool_specs:
        name = spec["name"]
        description = (spec.get("description") or "")[:8000]
        args_model = json_schema_to_pydantic_model(name, spec.get("inputSchema") or {})

        def _make_invoker(tool_name: str):
            def _invoke(**kwargs: Any) -> str:
                clean = {k: v for k, v in kwargs.items() if v is not None}
                raw = mcp_client.call_tool(tool_name, clean)
                if len(raw) > max_tool_chars:
                    return raw[:max_tool_chars] + "\n[TRUNCATED]"
                return raw

            return _invoke

        invoker = _make_invoker(name)
        tools.append(
            StructuredTool.from_function(
                name=name,
                description=description,
                func=invoker,
                args_schema=args_model,
            )
        )
    return tools
