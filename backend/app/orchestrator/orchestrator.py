from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError
from app.mcp.client import mcp_client
from app.models.tool_log import ToolExecutionLog
from app.orchestrator.router import decide_route
from app.schemas.chat import SourceReference, ToolExecutionSummary
from app.schemas.tool import PlannedToolCall, RouteDecision
from app.services.llm_service import llm_service
from app.services.prompt_builder import (
    build_general_messages,
    build_rag_messages,
    build_tool_synthesis_messages,
)
from app.services.rag_service import NO_CONTEXT_MESSAGE, rag_service

logger = logging.getLogger(__name__)


def _log_tool_execution(
    db: Session,
    conversation_id: str | None,
    summary: ToolExecutionSummary,
) -> None:
    try:
        record = ToolExecutionLog(
            conversation_id=conversation_id,
            tool_name=summary.tool_name,
            transport=summary.transport,
            arguments_json=summary.arguments,
            result_summary=summary.summary[:1000] if summary.summary else None,
            success=summary.success,
            error_message=summary.error[:1000] if summary.error else None,
            duration_ms=summary.duration_ms,
        )
        db.add(record)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Failed to persist tool execution log: %s", exc)


def _format_deterministic_tool_response(tool_results: list[ToolExecutionSummary]) -> str:
    """Fallback clean Markdown formatting if Ollama is offline during tool calls."""
    lines: list[str] = []
    for res in tool_results:
        if not res.success:
            lines.append(f"**{res.tool_name} error:** {res.error or res.summary}")
            continue
        if res.tool_name == "calculator" and res.data:
            lines.append(f"**Result:** `{res.data.get('expression')}` = **{res.data.get('result')}**")
        elif res.tool_name == "weather_lookup" and res.data:
            loc = res.data.get("location", {})
            place = ", ".join(p for p in [loc.get("name"), loc.get("admin1"), loc.get("country")] if p)
            lines.append(
                f"### Weather in {place}\n"
                f"- **Condition:** {res.data.get('condition')}\n"
                f"- **Temperature:** {res.data.get('current_temperature_c')}°C "
                f"(feels like {res.data.get('apparent_temperature_c')}°C)\n"
                f"- **Humidity:** {res.data.get('humidity_percent')}%\n"
                f"- **Wind:** {res.data.get('wind_speed_kmh')} km/h"
            )
            if res.data.get("ambiguous_matches"):
                alts = ", ".join(
                    ", ".join(p for p in [m.get("name"), m.get("admin1"), m.get("country")] if p)
                    for m in res.data["ambiguous_matches"]
                )
                lines.append(f"\n*Other matching locations:* {alts}")
        elif res.tool_name == "datetime_info" and res.data:
            lines.append(f"**Current date & time:** {res.data.get('formatted')}")
        elif res.tool_name == "task_management" and res.data:
            action = res.data.get("action")
            if action in ("list", "today", "overdue"):
                tasks = res.data.get("tasks", [])
                if not tasks:
                    label = {"today": "due today", "overdue": "overdue", "list": "matching that filter"}[action]
                    lines.append(f"You have no tasks {label}.")
                else:
                    heading = {"today": "Today's Tasks", "overdue": "Overdue Tasks", "list": "Tasks"}[action]
                    header = f"**{heading} ({len(tasks)}):**"
                    items = []
                    for t in tasks:
                        check = "x" if t.get("status") == "completed" else " "
                        due = f" • due {t['due_date']}" if t.get("due_date") else ""
                        est = f" • est. {t['estimated_minutes']}m" if t.get("estimated_minutes") else ""
                        desc = f"\n  _{t['description']}_" if t.get("description") else ""
                        items.append(
                            f"- [{check}] **{t.get('title')}** (`{t.get('priority')}` • `{t.get('status')}`{due}{est}){desc}"
                        )
                    lines.append(header + "\n" + "\n".join(items))
            elif action == "weekly_summary":
                due_list = res.data.get("due_next_7_days", [])
                lines.append(
                    f"### Weekly Task Summary\n"
                    f"- **Completed (last 7 days):** {res.data.get('completed_last_7_days', 0)}\n"
                    f"- **Due next 7 days:** {len(due_list)}\n"
                    f"- **Overdue:** {res.data.get('overdue_count', 0)}\n"
                    f"- **In Progress:** {res.data.get('in_progress_count', 0)}\n"
                    f"- **High / Critical Open:** {res.data.get('high_priority_open_count', 0)}"
                )
            else:
                lines.append(res.summary)
        elif res.tool_name == "document_management" and res.data:
            docs = res.data.get("documents", [])
            if not docs:
                lines.append("You have no uploaded documents yet.")
            else:
                items = [
                    f"- **{d['filename']}** (`{d['file_type'].upper()}` · Ready)"
                    for d in docs
                ]
                lines.append(f"**Your Documents ({len(docs)}):**\n" + "\n".join(items))
        elif res.tool_name == "chat_history":
            lines.append(res.summary)
        else:
            lines.append(res.summary)
    return "\n\n".join(lines)


class AIOrchestrator:
    """Central orchestration layer routing queries to Qwen3, RAG, and MCP tools."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def execute_tool_call(
        self,
        db: Session,
        tool_call: PlannedToolCall,
        conversation_id: str | None = None,
        document_ids: list[str] | None = None,
    ) -> ToolExecutionSummary:
        args = dict(tool_call.arguments)
        if tool_call.tool_name == "document_retrieval" and document_ids:
            args["document_ids"] = document_ids
        summary = await mcp_client.call_tool(tool_call.tool_name, args)
        _log_tool_execution(db, conversation_id, summary)
        return summary

    def _extract_rag_sources(
        self,
        tool_results: list[ToolExecutionSummary],
    ) -> tuple[list[SourceReference], list[str]]:
        sources: list[SourceReference] = []
        chunk_texts: list[str] = []
        for res in tool_results:
            if res.tool_name == "document_retrieval" and res.success and res.data:
                for raw_src in res.data.get("sources", []):
                    sources.append(SourceReference.model_validate(raw_src))
                chunk_texts.extend(res.data.get("chunk_texts", []))
        return sources, chunk_texts

    async def plan(
        self,
        db: Session,
        user_query: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
    ) -> RouteDecision:
        if force_rag:
            args: dict[str, Any] = {"question": user_query}
            if document_ids:
                args["document_ids"] = document_ids
            return RouteDecision(
                intent="rag",
                confidence=1.0,
                router_source="deterministic",
                tool_calls=[
                    PlannedToolCall(
                        tool_name="document_retrieval",
                        arguments=args,
                        reason="RAG Document Chat mode enforces grounded document retrieval",
                    )
                ],
                reasoning="RAG Document Chat mode",
            )
        has_docs = bool(document_ids) if document_ids else rag_service.get_document_count(db) > 0
        return await decide_route(
            user_query,
            has_documents=has_docs,
            use_rag=use_rag,
            confirm_action=confirm_action,
        )

    async def run_stream(
        self,
        db: Session,
        user_query: str,
        history: list[dict[str, str]],
        conversation_id: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        confirm_action: bool = False,
        force_rag: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """Execute orchestration pipeline yielding structured SSE event dicts."""
        yield {"type": "status", "data": {"stage": "routing", "message": "Thinking..."}}
        decision = await self.plan(
            db,
            user_query,
            use_rag=use_rag,
            document_ids=document_ids,
            confirm_action=confirm_action,
            force_rag=force_rag,
        )
        yield {
            "type": "meta",
            "data": {
                "conversation_id": conversation_id,
                "intent": decision.intent,
                "router_source": decision.router_source,
                "reasoning": decision.reasoning,
                "requires_confirmation": decision.requires_confirmation,
            },
        }

        # Guardrail: destructive actions require explicit user confirmation
        if decision.requires_confirmation:
            prompt_text = decision.confirmation_message or "Please confirm this destructive action before I proceed."
            yield {"type": "token", "data": {"token": prompt_text}}
            yield {
                "type": "done",
                "data": {
                    "content": prompt_text,
                    "intent": decision.intent,
                    "model": None,
                    "sources": [],
                    "tools": [],
                    "metadata": {
                        "requires_confirmation": True,
                        "pending_query": user_query,
                        "router_source": decision.router_source,
                    },
                },
            }
            return

        tool_results: list[ToolExecutionSummary] = []
        for tc in decision.tool_calls:
            yield {
                "type": "tool_start",
                "data": {"tool_name": tc.tool_name, "arguments": tc.arguments, "reason": tc.reason},
            }
            summary = await self.execute_tool_call(
                db,
                tc,
                conversation_id=conversation_id,
                document_ids=document_ids,
            )
            tool_results.append(summary)
            yield {"type": "tool_result", "data": summary.model_dump()}

        sources, chunk_texts = self._extract_rag_sources(tool_results)
        if sources:
            yield {"type": "sources", "data": {"sources": [s.model_dump() for s in sources]}}

        # Pure RAG with zero relevant chunks -> answer honestly without hallucinating
        if decision.intent == "rag" and not sources:
            yield {"type": "token", "data": {"token": NO_CONTEXT_MESSAGE}}
            yield {
                "type": "done",
                "data": {
                    "content": NO_CONTEXT_MESSAGE,
                    "intent": "rag",
                    "model": None,
                    "sources": [],
                    "tools": [t.model_dump() for t in tool_results],
                    "metadata": {"router_source": decision.router_source, "found_relevant_context": False},
                },
            }
            return

        # Build the right prompt for Qwen3
        if decision.intent == "rag" and sources:
            messages = build_rag_messages(user_query, sources, chunk_texts, history=history)
            yield {"type": "status", "data": {"stage": "generating", "message": "Writing your answer..."}}
        elif tool_results:
            # For instant deterministic tools (calc, weather, datetime, task) we can still
            # return crisp verified results without slowing down on CPU if it's pure single-tool.
            # If any tool has data, produce clean verified markdown directly (fast, zero hallucination!)
            # and keep LLM synthesis for multi-tool+RAG combos.
            if decision.intent == "multi_tool" and sources:
                messages = build_rag_messages(user_query, sources, chunk_texts, history=history)
            else:
                direct_text = _format_deterministic_tool_response(tool_results)
                yield {"type": "token", "data": {"token": direct_text}}
                yield {
                    "type": "done",
                    "data": {
                        "content": direct_text,
                        "intent": decision.intent,
                        "model": f"mcp:{mcp_client.transport}",
                        "sources": [s.model_dump() for s in sources],
                        "tools": [t.model_dump() for t in tool_results],
                        "metadata": {"router_source": decision.router_source},
                    },
                }
                return
        else:
            messages = build_general_messages(user_query, history=history)
            yield {"type": "status", "data": {"stage": "generating", "message": "Writing your answer..."}}

        full_text_parts: list[str] = []
        try:
            async for token in llm_service.stream_chat(messages):
                full_text_parts.append(token)
                yield {"type": "token", "data": {"token": token}}
        except ServiceUnavailableError as exc:
            if tool_results:
                fallback = _format_deterministic_tool_response(tool_results)
                full_text_parts.append(fallback)
                yield {"type": "token", "data": {"token": fallback}}
            else:
                yield {"type": "error", "data": {"code": exc.code, "message": exc.message}}
                return

        final_content = "".join(full_text_parts).strip()
        yield {
            "type": "done",
            "data": {
                "content": final_content,
                "intent": decision.intent,
                "model": llm_service.model,
                "sources": [s.model_dump() for s in sources],
                "tools": [t.model_dump() for t in tool_results],
                "metadata": {"router_source": decision.router_source},
            },
        }

    async def run_sync(
        self,
        db: Session,
        user_query: str,
        history: list[dict[str, str]],
        conversation_id: str,
        use_rag: bool = True,
        document_ids: list[str] | None = None,
        confirm_action: bool = False,
    ) -> dict[str, Any]:
        """Non-streaming orchestration returning the complete structured result."""
        decision = await self.plan(
            db,
            user_query,
            use_rag=use_rag,
            document_ids=document_ids,
            confirm_action=confirm_action,
        )
        if decision.requires_confirmation:
            return {
                "content": decision.confirmation_message or "Please confirm this action.",
                "intent": decision.intent,
                "model": None,
                "sources": [],
                "tools": [],
                "metadata": {"requires_confirmation": True, "router_source": decision.router_source},
            }

        tool_results: list[ToolExecutionSummary] = []
        for tc in decision.tool_calls:
            summary = await self.execute_tool_call(
                db, tc, conversation_id=conversation_id, document_ids=document_ids
            )
            tool_results.append(summary)

        sources, chunk_texts = self._extract_rag_sources(tool_results)
        if decision.intent == "rag" and not sources:
            return {
                "content": NO_CONTEXT_MESSAGE,
                "intent": "rag",
                "model": None,
                "sources": [],
                "tools": tool_results,
                "metadata": {"router_source": decision.router_source, "found_relevant_context": False},
            }

        if decision.intent == "rag" and sources:
            messages = build_rag_messages(user_query, sources, chunk_texts, history=history)
            answer = await llm_service.chat(messages, temperature=0.2)
            model_used = llm_service.model
        elif tool_results:
            if decision.intent == "multi_tool" and sources:
                messages = build_tool_synthesis_messages(
                    user_query, [t.model_dump() for t in tool_results]
                )
                try:
                    answer = await llm_service.chat(messages, temperature=0.2)
                    model_used = llm_service.model
                except ServiceUnavailableError:
                    answer = _format_deterministic_tool_response(tool_results)
                    model_used = f"mcp:{mcp_client.transport}"
            else:
                answer = _format_deterministic_tool_response(tool_results)
                model_used = f"mcp:{mcp_client.transport}"
        else:
            messages = build_general_messages(user_query, history=history)
            answer = await llm_service.chat(messages)
            model_used = llm_service.model

        return {
            "content": answer,
            "intent": decision.intent,
            "model": model_used,
            "sources": sources,
            "tools": tool_results,
            "metadata": {"router_source": decision.router_source},
        }


orchestrator = AIOrchestrator()
