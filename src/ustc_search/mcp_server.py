"""Zero-dependency line-delimited JSON-RPC 2.0 stdio MCP server wrapping ustc-reach handlers."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, TextIO

from ustc_search.search_engine import HybridSearchEngine

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "ustc-reach", "version": "0.2.0"}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "ustc_search",
        "description": (
            "Search USTC official websites and extracted PDF/Word/Excel attachments across 26+ campus portals. "
            "Uses live HBase + Spark BM25 when running and automatically falls back to local SQLite FTS5."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords in Chinese or English."},
                "site_id": {"type": "string", "description": "Optional comma-separated site IDs (e.g. teach,cs,scc)."},
                "dept_type": {
                    "type": "string",
                    "enum": ["college", "admin", "research_inst", "support"],
                    "description": "Department category filter.",
                },
                "doc_type": {"type": "string", "description": "Format filter (html, pdf, docx, doc, xlsx, xls, zip)."},
                "doc_kind": {
                    "type": "string",
                    "enum": ["form", "policy", "curriculum", "guide", "notice", "general"],
                    "description": "Document purpose category.",
                },
                "year": {"type": "integer", "description": "4-digit publication/document year (e.g. 2026)."},
                "opportunity_only": {"type": "boolean", "description": "Filter out admin noise sites (finance/bwc/zhc/press/zsb)."},
                "attachments_only": {"type": "boolean", "description": "Return only downloadable binary attachments."},
                "sort_by": {"type": "string", "enum": ["relevance", "newest"], "default": "relevance"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "backend": {"type": "string", "enum": ["auto", "hbase", "sqlite"], "default": "auto"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ustc_read",
        "description": (
            "Read clean extracted text, provenance metadata, parent notice, attached forms, and newer versions "
            "for a USTC doc_id/row_key or any public *.ustc.edu.cn webpage/PDF/Office attachment URL."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "16-hex doc_id, row_key, or public *.ustc.edu.cn URL."},
                "max_chars": {"type": "integer", "minimum": 0, "default": 12000},
                "live": {"type": "boolean", "description": "Force live read-only HTTP fetch instead of index cache.", "default": False},
                "backend": {"type": "string", "enum": ["auto", "hbase", "sqlite"], "default": "auto"},
            },
            "required": ["target"],
        },
    },
    {
        "name": "ustc_answer",
        "description": (
            "Answer a USTC campus question grounded in retrieved official documents, returning numbered verbatim "
            "citations [1][2], extracted deadlines/contacts, related forms, and newer-version alerts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Question or topic to answer from USTC corpus."},
                "mode": {"type": "string", "enum": ["extractive", "llm"], "default": "extractive"},
                "doc_ids": {"type": "string", "description": "Optional comma-separated explicit doc_ids to scope synthesis."},
                "site_id": {"type": "string", "description": "Optional site ID filter."},
                "doc_kind": {"type": "string", "enum": ["form", "policy", "curriculum", "guide", "notice", "general"]},
                "opportunity_only": {"type": "boolean", "default": False},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 12, "default": 6},
                "backend": {"type": "string", "enum": ["auto", "hbase", "sqlite"], "default": "auto"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "ustc_sources",
        "description": "List configured USTC websites with document counts, attachment counts, and collection timestamps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "site_id": {"type": "string", "description": "Optional comma-separated site IDs."},
                "dept_type": {"type": "string", "enum": ["college", "admin", "research_inst", "support"]},
                "opportunity_only": {"type": "boolean", "default": False},
                "backend": {"type": "string", "enum": ["auto", "hbase", "sqlite"], "default": "auto"},
            },
        },
    },
    {
        "name": "ustc_doctor",
        "description": "Inspect HBase/SQLite backend health, corpus stats, parse status breakdown, and optional campus reachability.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "check_network": {"type": "boolean", "default": False},
            },
        },
    },
]


def _call_tool(name: str, arguments: dict[str, Any], engine: HybridSearchEngine) -> dict[str, Any]:
    from ustc_search import reach_cli

    args_in = arguments or {}
    if name == "ustc_search":
        q = str(args_in.get("query") or "").strip()
        if not q:
            return {"content": [{"type": "text", "text": json.dumps(reach_cli._err("search", "BAD_INPUT", "Missing required parameter: query"), ensure_ascii=False)}], "isError": True}
        ns = argparse.Namespace(
            query=q,
            site=str(args_in.get("site_id") or ""),
            dept=str(args_in.get("dept_type") or ""),
            doc_type=str(args_in.get("doc_type") or ""),
            doc_kind=str(args_in.get("doc_kind") or ""),
            year=int(args_in["year"]) if args_in.get("year") is not None else None,
            opp_only=bool(args_in.get("opportunity_only", False)),
            attachments=bool(args_in.get("attachments_only", False)),
            sort=str(args_in.get("sort_by") or "relevance"),
            backend=str(args_in.get("backend") or "auto"),
            limit=max(1, min(50, int(args_in.get("limit") or 10))),
        )
        res = reach_cli._cmd_search(ns, engine)
    elif name == "ustc_read":
        target = str(args_in.get("target") or "").strip()
        if not target:
            return {"content": [{"type": "text", "text": json.dumps(reach_cli._err("read", "BAD_INPUT", "Missing required parameter: target"), ensure_ascii=False)}], "isError": True}
        ns = argparse.Namespace(
            target=target,
            max_chars=max(0, int(args_in.get("max_chars", 12000))),
            live=bool(args_in.get("live", False)),
            backend=str(args_in.get("backend") or "auto"),
        )
        res = reach_cli._cmd_read(ns, engine)
    elif name == "ustc_answer":
        q = str(args_in.get("query") or "").strip()
        if not q:
            return {"content": [{"type": "text", "text": json.dumps(reach_cli._err("answer", "BAD_INPUT", "Missing required parameter: query"), ensure_ascii=False)}], "isError": True}
        ns = argparse.Namespace(
            query=q,
            mode=str(args_in.get("mode") or "extractive"),
            doc_ids=str(args_in.get("doc_ids") or ""),
            site=str(args_in.get("site_id") or ""),
            dept=str(args_in.get("dept_type") or ""),
            doc_type=str(args_in.get("doc_type") or ""),
            doc_kind=str(args_in.get("doc_kind") or ""),
            year=int(args_in["year"]) if args_in.get("year") is not None else None,
            opp_only=bool(args_in.get("opportunity_only", False)),
            top_k=max(1, min(12, int(args_in.get("top_k") or 6))),
            backend=str(args_in.get("backend") or "auto"),
        )
        res = reach_cli._cmd_answer(ns, engine)
    elif name == "ustc_sources":
        ns = argparse.Namespace(
            site=str(args_in.get("site_id") or ""),
            dept=str(args_in.get("dept_type") or ""),
            opp_only=bool(args_in.get("opportunity_only", False)),
            backend=str(args_in.get("backend") or "auto"),
        )
        res = reach_cli._cmd_sources(ns, engine)
    elif name == "ustc_doctor":
        ns = argparse.Namespace(check_network=bool(args_in.get("check_network", False)))
        res = reach_cli._cmd_doctor(ns, engine)
    else:
        return {
            "content": [{"type": "text", "text": json.dumps({"ok": False, "error": f"Unknown tool: {name}"}, ensure_ascii=False)}],
            "isError": True,
        }

    return {
        "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
        "isError": not bool(res.get("ok", False)),
    }


def handle_request(msg: dict[str, Any], engine: HybridSearchEngine) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    has_id = "id" in msg and msg["id"] is not None
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if not has_id:
        # Notifications (e.g. notifications/initialized, notifications/cancelled) require no reply
        return None

    if method == "initialize":
        client_proto = params.get("protocolVersion")
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": client_proto if isinstance(client_proto, str) and client_proto else PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Tool arguments must be a JSON object"},
            }
        result = _call_tool(tool_name, arguments, engine)
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(
    engine: HybridSearchEngine | None = None,
    inp: TextIO | None = None,
    out: TextIO | None = None,
) -> int:
    """Run synchronous line-delimited JSON-RPC 2.0 MCP loop over stdio."""
    eng = engine or HybridSearchEngine()
    in_stream = inp or sys.stdin
    out_stream = out or sys.stdout

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Invalid JSON: {exc}"},
            }
            out_stream.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        if not isinstance(msg, dict):
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request object"},
            }
            out_stream.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        resp = handle_request(msg, eng)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
    return 0
