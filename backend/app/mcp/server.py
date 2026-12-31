"""Modular MCP Server implementing JSON-RPC 2.0 over stdio.

Supports:
- initialize
- notifications/initialized
- tools/list
- tools/call

Can be launched directly by the FastAPI MCPClient or any external MCP host:
    python -m app.mcp.server
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import date
from typing import Any

from app.core.exceptions import AppError
from app.db.session import session_scope
from app.mcp.protocol import (
    MCP_PROTOCOL_VERSION,
    CalculatorToolArgs,
    ChatHistoryToolArgs,
    DateTimeToolArgs,
    DocumentMgmtToolArgs,
    DocumentRetrievalArgs,
    TaskToolArgs,
    WeatherToolArgs,
    get_tool_specs,
    validate_tool_args,
)
from app.models.task import TaskPriority, TaskStatus
from app.schemas.task import TaskCreate, TaskUpdate
from app.services import chat_history_service, task_service
from app.services.calculator_service import CalculationError, safe_calculate
from app.services.datetime_service import get_datetime_info
from app.services.rag_service import rag_service
from app.services.weather_service import weather_service

logger = logging.getLogger(__name__)


async def _handle_weather(args: WeatherToolArgs) -> dict[str, Any]:
    weather = await weather_service.get_weather(args.city, forecast_days=args.forecast_days)
    loc = weather.location
    place = ", ".join(part for part in [loc.name, loc.admin1, loc.country] if part)
    summary = (
        f"Weather in {place}: {weather.current_temperature_c}°C, {weather.condition}, "
        f"humidity {weather.humidity_percent}%, wind {weather.wind_speed_kmh} km/h."
    )
    if weather.ambiguous_matches:
        alts = ", ".join(
            ", ".join(p for p in [m.name, m.admin1, m.country] if p) for m in weather.ambiguous_matches
        )
        summary += f" (Other matches: {alts})"
    return {
        "summary": summary,
        "data": weather.model_dump(),
    }


async def _handle_calculator(args: CalculatorToolArgs) -> dict[str, Any]:
    res = safe_calculate(args.expression)
    return {
        "summary": res["formatted"],
        "data": res,
    }


async def _handle_datetime(args: DateTimeToolArgs) -> dict[str, Any]:
    info = get_datetime_info(args.timezone)
    return {
        "summary": f"Current date and time: {info['formatted']}",
        "data": info,
    }


async def _handle_document_retrieval(args: DocumentRetrievalArgs) -> dict[str, Any]:
    def _run() -> dict[str, Any]:
        with session_scope() as db:
            sources, chunk_texts, backend = rag_service.retrieve(
                db,
                question=args.question,
                document_ids=args.document_ids,
                version_id=args.version_id,
                version_number=args.version_number,
                top_k=args.top_k,
                similarity_threshold=args.similarity_threshold,
            )
            return {
                "sources": [s.model_dump() for s in sources],
                "chunk_texts": chunk_texts,
                "retrieval_backend": backend,
            }

    payload = await asyncio.to_thread(_run)
    count = len(payload["sources"])
    summary = (
        f"Found {count} relevant detail(s) in your documents."
        if count
        else "I couldn't find matching information in your documents."
    )
    return {"summary": summary, "data": payload}


async def _handle_task(args: TaskToolArgs) -> dict[str, Any]:
    def _run() -> dict[str, Any]:
        with session_scope() as db:
            if args.action == "today":
                tasks = task_service.get_todays_tasks(db)
                return {
                    "summary": f"You have {len(tasks)} task(s) due today.",
                    "data": {"action": "today", "tasks": [task_service.serialize_task(t) for t in tasks]},
                }

            if args.action == "overdue":
                tasks = task_service.get_overdue_tasks(db)
                return {
                    "summary": f"You have {len(tasks)} overdue task(s).",
                    "data": {"action": "overdue", "tasks": [task_service.serialize_task(t) for t in tasks]},
                }

            if args.action == "recommend_first":
                first = task_service.get_recommended_first_task(db)
                if not first:
                    return {
                        "summary": "You have no active tasks right now.",
                        "data": {"action": "recommend_first", "task": None},
                    }
                due = f", due {first.due_date.isoformat()}" if first.due_date else ""
                est = f", est. {first.estimated_minutes} min" if first.estimated_minutes else ""
                return {
                    "summary": f"Start with '{first.title}' ({first.priority.value} priority, {first.status.value}{due}{est}).",
                    "data": {"action": "recommend_first", "task": task_service.serialize_task(first)},
                }

            if args.action == "weekly_summary":
                summary = task_service.get_weekly_summary(db)
                return {
                    "summary": (
                        f"Weekly summary: {summary['completed_last_7_days']} completed in the last 7 days, "
                        f"{len(summary['due_next_7_days'])} due in the next 7 days, "
                        f"{summary['overdue_count']} overdue, {summary['high_priority_open_count']} high/critical open."
                    ),
                    "data": {"action": "weekly_summary", **summary},
                }

            if args.action == "list":
                status_filter = TaskStatus(args.status) if args.status else None
                priority_filter = TaskPriority(args.priority) if args.priority else None
                tasks, pending, completed = task_service.list_tasks(
                    db, status=status_filter, priority=priority_filter
                )
                return {
                    "summary": f"Found {len(tasks)} task(s) ({pending} pending, {completed} completed).",
                    "data": {
                        "action": "list",
                        "tasks": [task_service.serialize_task(t) for t in tasks],
                        "pending_count": pending,
                        "completed_count": completed,
                    },
                }

            if args.action == "create":
                if not args.title:
                    raise AppError("Task title is required to create a task.", status_code=422)
                parsed_due: date | None = None
                if args.due_date:
                    try:
                        parsed_due = date.fromisoformat(args.due_date)
                    except ValueError as exc:
                        raise AppError(
                            f"Invalid due_date '{args.due_date}'. Use YYYY-MM-DD format.", status_code=422
                        ) from exc
                created = task_service.create_task(
                    db,
                    TaskCreate(
                        title=args.title,
                        description=args.description,
                        priority=TaskPriority(args.priority or "medium"),
                        due_date=parsed_due,
                        estimated_minutes=args.estimated_minutes,
                    ),
                )
                due_note = f" (due {created.due_date.isoformat()})" if created.due_date else ""
                return {
                    "summary": f"Created task '{created.title}' with {created.priority.value} priority{due_note}.",
                    "data": {"action": "create", "task": task_service.serialize_task(created)},
                }

            target = None
            if args.task_id:
                target = task_service.get_task(db, args.task_id)
            elif args.query == "__latest__":
                target = task_service.get_latest_task(db)
                if target is None:
                    return {
                        "summary": "You don't have any tasks yet.",
                        "data": {"action": "list", "tasks": []},
                    }
            elif args.query:
                matches = task_service.find_matching_tasks_by_query(db, args.query)
                if len(matches) > 1:
                    return {
                        "summary": f"Found {len(matches)} tasks matching '{args.query}'. Please pick which task you mean.",
                        "data": {
                            "action": "disambiguate",
                            "requested_action": args.action,
                            "matches": [task_service.serialize_task(t) for t in matches],
                        },
                    }
                target = matches[0] if matches else None

            if target is None:
                # For vague delete requests like "delete task", list real DB tasks instead of refusing harshly
                if args.action == "delete":
                    all_tasks, _, _ = task_service.list_tasks(db)
                    if not all_tasks:
                        return {
                            "summary": "You don't have any tasks to delete yet.",
                            "data": {"action": "list", "tasks": []},
                        }
                    return {
                        "summary": "Here are your current tasks. Which one would you like to delete?",
                        "data": {
                            "action": "disambiguate",
                            "requested_action": "delete",
                            "tasks": [task_service.serialize_task(t) for t in all_tasks],
                        },
                    }
                raise AppError(
                    "Could not find a matching task. Please specify the task title or select from your task list.",
                    status_code=404,
                    code="task_not_found",
                )

            if args.action == "complete":
                updated = task_service.complete_task(db, target.id)
                return {
                    "summary": f"Marked task '{updated.title}' as completed.",
                    "data": {"action": "complete", "task": task_service.serialize_task(updated)},
                }

            if args.action == "update":
                update_fields: dict[str, Any] = {}
                if args.title is not None:
                    update_fields["title"] = args.title
                if args.description is not None:
                    update_fields["description"] = args.description
                if args.priority is not None:
                    update_fields["priority"] = TaskPriority(args.priority)
                if args.status is not None:
                    update_fields["status"] = TaskStatus(args.status)
                if args.due_date is not None:
                    update_fields["due_date"] = date.fromisoformat(args.due_date)
                update_payload = TaskUpdate(**update_fields)
                updated = task_service.update_task(db, target.id, update_payload)
                return {
                    "summary": f"Updated task '{updated.title}'.",
                    "data": {"action": "update", "task": task_service.serialize_task(updated)},
                }

            if args.action == "delete":
                if not args.confirm_destructive:
                    return {
                        "summary": f"Confirmation required to delete task '{target.title}'.",
                        "data": {
                            "action": "delete",
                            "requires_confirmation": True,
                            "task": task_service.serialize_task(target),
                        },
                    }
                title = target.title
                task_id = target.id
                task_service.delete_task(db, task_id)
                return {
                    "summary": f"Deleted task '{title}'.",
                    "data": {"action": "delete", "deleted_task_id": task_id, "title": title},
                }

            raise AppError(f"Unsupported task action: {args.action}", status_code=422)

    return await asyncio.to_thread(_run)


async def _handle_chat_history(args: ChatHistoryToolArgs) -> dict[str, Any]:
    def _run() -> dict[str, Any]:
        with session_scope() as db:
            if args.action == "rename_previous":
                if not args.new_title:
                    raise AppError("A new title is required to rename a conversation.", status_code=422)
                conv = chat_history_service.rename_previous_conversation(db, args.new_title, args.chat_type)
                return {
                    "summary": f"Renamed conversation to '{conv.title}'.",
                    "data": {"action": "rename_previous", "conversation": conv.model_dump(mode="json")},
                }
            convs = chat_history_service.list_conversations_with_meta(
                db, chat_type=args.chat_type, search=args.query
            )
            return {
                "summary": f"Found {len(convs)} conversation(s).",
                "data": {"action": args.action, "conversations": [c.model_dump(mode="json") for c in convs[:15]]},
            }

    return await asyncio.to_thread(_run)


async def _handle_document_mgmt(_args: DocumentMgmtToolArgs) -> dict[str, Any]:
    def _run() -> dict[str, Any]:
        with session_scope() as db:
            docs = rag_service.list_documents(db)
            return {
                "summary": f"You have {len(docs)} uploaded document(s).",
                "data": {
                    "action": "list",
                    "documents": [
                        {
                            "id": d.id,
                            "filename": d.document_name or d.filename,
                            "file_type": d.file_type,
                            "status": d.status,
                            "total_pages": d.total_pages or 0,
                            "latest_version_id": d.latest_version_id,
                            "latest_version_number": d.latest_version_number or 1,
                            "processing_method": d.processing_method or "text",
                            "ocr_pages": d.ocr_pages or 0,
                        }
                        for d in docs
                    ],
                },
            }

    return await asyncio.to_thread(_run)


async def dispatch_mcp_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate arguments (schema + security guard) and execute the requested modular MCP tool."""
    from app.services.security_guard import validate_tool_arguments_safe

    is_safe, safety_err = validate_tool_arguments_safe(tool_name, arguments)
    if not is_safe:
        raise ValueError(safety_err or "Unsafe tool arguments blocked.")
    validated = validate_tool_args(tool_name, arguments)

    if tool_name == "weather_lookup":
        return await _handle_weather(validated)  # type: ignore[arg-type]
    if tool_name == "calculator":
        return await _handle_calculator(validated)  # type: ignore[arg-type]
    if tool_name == "datetime_info":
        return await _handle_datetime(validated)  # type: ignore[arg-type]
    if tool_name == "task_management":
        return await _handle_task(validated)  # type: ignore[arg-type]
    if tool_name == "document_retrieval":
        return await _handle_document_retrieval(validated)  # type: ignore[arg-type]
    if tool_name == "chat_history":
        return await _handle_chat_history(validated)  # type: ignore[arg-type]
    if tool_name == "document_management":
        return await _handle_document_mgmt(validated)  # type: ignore[arg-type]

    raise ValueError(f"Unknown MCP tool: '{tool_name}'.")


async def handle_jsonrpc_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """Process one MCP JSON-RPC 2.0 request and return the response envelope."""
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    # Notifications have no id and expect no reply
    if msg_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "agentic-assistant-mcp-server",
                    "version": "1.0.0",
                },
            },
        }

    if method == "tools/list":
        specs = get_tool_specs()
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "tools": [
                    {
                        "name": spec.name,
                        "description": spec.description,
                        "inputSchema": spec.input_schema,
                    }
                    for spec in specs
                ]
            },
        }

    if method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        try:
            outcome = await dispatch_mcp_tool(name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(outcome, default=str)}],
                    "isError": False,
                },
            }
        except (CalculationError, AppError, ValueError) as exc:
            msg = exc.message if isinstance(exc, AppError) else str(exc)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": msg})}],
                    "isError": True,
                },
            }
        except Exception as exc:
            logger.exception("MCP tool '%s' failed", name)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


async def run_stdio_server() -> None:
    """Run the MCP JSON-RPC 2.0 server over stdin/stdout."""
    # Ensure logs go to stderr so stdout stays strictly JSON-RPC messages
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    loop = asyncio.get_running_loop()

    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        raw = line.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except json.JSONDecodeError:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        response = await handle_jsonrpc_message(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, default=str) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(run_stdio_server())
