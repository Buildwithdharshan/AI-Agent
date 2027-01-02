"""Central QueryRouter for Nexora AI.

Maps QueryClassifier outputs strictly onto existing services/agents without
duplicating functionality or sending every query blindly to Qwen.

Routing contract:
- DOCUMENT_QA  -> GlobalDocumentRetriever -> ContextValidator -> Qwen
- GENERAL_QA   -> Qwen General Answer (preserving weather/datetime/help/model_identity tools)
- TASK_QUERY   -> Existing Task Management Agent (MCP)
- CALCULATION  -> Existing Calculator (MCP)
- UNSUPPORTED  -> Clear unsupported-request message
- AMBIGUOUS    -> Clarification question
- UNSAFE       -> Security refusal
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.orchestrator.intent_classifier import (
    INTENT_DOCUMENT_COMPARE,
    INTENT_DOCUMENT_VERSION_QUERY,
)
from app.orchestrator.router import route_deterministic
from app.schemas.tool import PlannedToolCall, RouteDecision
from app.services.query_classifier import QueryClassification, query_classifier

logger = logging.getLogger(__name__)

UNSUPPORTED_MESSAGE = (
    "I can't perform that external action yet. I can help you search and understand your "
    "uploaded documents, answer questions, manage tasks, check live weather, run calculations, "
    "and check the current date and time."
)
CLARIFICATION_MESSAGE = (
    "Could you please clarify what you'd like help with? For example, you can ask about your "
    "uploaded documents, manage a task, perform a calculation, or ask a general question."
)


@dataclass
class QueryRouteResult:
    classification: QueryClassification
    decision: RouteDecision
    source_type: str = "llm"
    direct_message: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class QueryRouter:
    """Central routing coordinator between QueryClassifier and existing MCP/LLM pipelines."""

    async def route(
        self,
        user_query: str,
        *,
        has_documents: bool = False,
        document_titles: list[str] | None = None,
        history: list[dict[str, Any]] | None = None,
        use_rag: bool = True,
        confirm_action: bool = False,
        force_rag: bool = False,
        document_ids: list[str] | None = None,
        selected_version_id: str | None = None,
    ) -> QueryRouteResult:
        # Explicit selected-document mode strictly enforces RAG for document questions,
        # while NEVER trapping assistant identity, educational cybersecurity, or tool queries.
        if force_rag:
            from app.services.query_classifier import _ASSISTANT_IDENTITY_RE, _EDUCATIONAL_CYBER_RE

            if _ASSISTANT_IDENTITY_RE.match(user_query.strip()) or _EDUCATIONAL_CYBER_RE.match(user_query.strip()):
                cls = QueryClassification(
                    intent="GENERAL_QA",
                    category="GENERAL_QUERY",
                    confidence=0.98,
                    requires_rag=False,
                    requires_llm=True,
                    reason="Independent classification prevented sticky RAG on a general question.",
                    sub_intent="general_chat",
                    source_layer="rule",
                )
                return QueryRouteResult(
                    classification=cls,
                    decision=RouteDecision(
                        intent="general_chat",
                        confidence=0.98,
                        router_source="deterministic",
                        reasoning=cls.reason,
                    ),
                    source_type="general_ai",
                )

            det = route_deterministic(
                user_query,
                has_documents=True,
                use_rag=True,
                confirm_action=confirm_action,
            )
            if det and det.intent in ("weather", "calculator", "datetime", "task"):
                cls = QueryClassification(
                    intent="CALCULATION" if det.intent == "calculator" else ("TASK_QUERY" if det.intent == "task" else "GENERAL_QA"),
                    category="TOOL_QUERY",
                    confidence=det.confidence,
                    requires_rag=False,
                    requires_llm=False,
                    requires_tools=True,
                    reason=det.reasoning or f"Independent tool route: {det.intent}",
                    sub_intent=det.intent,
                    source_layer="rule",
                )
                return QueryRouteResult(classification=cls, decision=det, source_type=det.intent)
            if det and det.intent == "version_compare":
                cls = QueryClassification(
                    intent="DOCUMENT_QA",
                    category="DOCUMENT_QUERY",
                    confidence=1.0,
                    requires_rag=True,
                    requires_llm=False,
                    reason="Document version comparison requested.",
                    sub_intent=INTENT_DOCUMENT_COMPARE,
                    source_layer="rule",
                )
                return QueryRouteResult(classification=cls, decision=det, source_type="documents")

            args: dict[str, Any] = {"question": user_query}
            if document_ids:
                args["document_ids"] = document_ids
            if selected_version_id and selected_version_id != "latest":
                args["version_id"] = selected_version_id
            if det and det.tool_calls:
                for tc in det.tool_calls:
                    if tc.tool_name == "document_retrieval" and "version_number" in tc.arguments:
                        args["version_number"] = tc.arguments["version_number"]
                        args.pop("version_id", None)
            cls = QueryClassification(
                intent="DOCUMENT_QA",
                category="DOCUMENT_QUERY",
                confidence=1.0,
                requires_rag=True,
                requires_llm=True,
                reason="Selected document enforces grounded RAG retrieval.",
                sub_intent="selected_rag",
                source_layer="rule",
            )
            decision = RouteDecision(
                intent="rag",
                confidence=1.0,
                router_source="deterministic",
                tool_calls=[
                    PlannedToolCall(
                        tool_name="document_retrieval",
                        arguments=args,
                        reason="Strict RAG retrieval for selected document",
                    )
                ],
                reasoning="Selected document mode",
            )
            return QueryRouteResult(classification=cls, decision=decision, source_type="documents")

        # Run existing deterministic multi-tool / specific MCP router first for precision
        # (weather, multi-tool, chat_history rename, document_management list, version compare, exact task commands)
        det_existing = route_deterministic(
            user_query,
            has_documents=(has_documents and use_rag),
            use_rag=use_rag,
            confirm_action=confirm_action,
        )

        # If existing router detected a multi-tool, weather, datetime, calc, task, chat_history, doc_mgmt, or version_compare
        if det_existing is not None and det_existing.intent in (
            "calculator",
            "weather",
            "datetime",
            "task",
            "chat_history",
            "document_mgmt",
            "version_compare",
            "multi_tool",
            "model_identity",
            "clarification",
        ):
            mapped_intent = {
                "calculator": "CALCULATION",
                "task": "TASK_QUERY",
                "version_compare": "DOCUMENT_QA",
                "document_mgmt": "DOCUMENT_QA",
            }.get(det_existing.intent, "GENERAL_QA")
            src_type = {
                "calculator": "calculator",
                "task": "tasks",
                "weather": "weather",
                "datetime": "datetime",
                "version_compare": "documents",
                "document_mgmt": "documents",
                "multi_tool": "tools",
                "model_identity": "system",
                "clarification": "clarification",
            }.get(det_existing.intent, "llm")
            is_tool_intent = det_existing.intent in ("calculator", "weather", "datetime", "task", "multi_tool")
            mapped_cat = (
                "TOOL_QUERY"
                if is_tool_intent
                else ("DOCUMENT_QUERY" if det_existing.intent in ("version_compare", "document_mgmt") else ("AMBIGUOUS_QUERY" if det_existing.intent == "clarification" else "GENERAL_QUERY"))
            )
            cls = QueryClassification(
                intent=mapped_intent,  # type: ignore[arg-type]
                category=mapped_cat,  # type: ignore[arg-type]
                confidence=det_existing.confidence,
                requires_rag=any(tc.tool_name == "document_retrieval" for tc in det_existing.tool_calls),
                requires_llm=det_existing.intent == "multi_tool",
                requires_tools=is_tool_intent,
                reason=det_existing.reasoning or f"Routed via {det_existing.intent} pipeline.",
                sub_intent=det_existing.intent,
                source_layer="rule",
            )
            return QueryRouteResult(classification=cls, decision=det_existing, source_type=src_type)

        # Run full hybrid QueryClassifier (Layer 1 rules + Layer 2/3 Qwen JSON + Layer 4 confidence)
        cls = await query_classifier.classify(
            user_query,
            has_documents=(has_documents and use_rag),
            document_titles=document_titles,
            history=history,
        )

        if cls.intent == "UNSAFE":
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="security_refusal",
                    confidence=cls.confidence,
                    router_source="deterministic",
                    reasoning=cls.reason,
                ),
                source_type="security_guard",
            )

        if cls.intent == "UNSUPPORTED":
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="clarification",
                    confidence=cls.confidence,
                    router_source="deterministic",
                    confirmation_message=UNSUPPORTED_MESSAGE,
                    reasoning=cls.reason,
                ),
                source_type="unsupported",
                direct_message=UNSUPPORTED_MESSAGE,
            )

        if cls.intent == "AMBIGUOUS":
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="clarification",
                    confidence=cls.confidence,
                    router_source="deterministic" if cls.source_layer == "rule" else "default_fallback",
                    confirmation_message=CLARIFICATION_MESSAGE,
                    reasoning=cls.reason,
                ),
                source_type="clarification",
                direct_message=CLARIFICATION_MESSAGE,
            )

        if cls.intent == "CALCULATION":
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="calculator",
                    confidence=cls.confidence,
                    router_source="deterministic" if cls.source_layer == "rule" else "llm_fallback",
                    tool_calls=[
                        PlannedToolCall(
                            tool_name="calculator",
                            arguments={"expression": user_query},
                            reason="Classified as CALCULATION",
                        )
                    ],
                    reasoning=cls.reason,
                ),
                source_type="calculator",
            )

        if cls.intent == "TASK_QUERY":
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="task",
                    confidence=cls.confidence,
                    router_source="deterministic" if cls.source_layer == "rule" else "llm_fallback",
                    tool_calls=[
                        PlannedToolCall(
                            tool_name="task_management",
                            arguments={"action": "list"},
                            reason="Classified as TASK_QUERY",
                        )
                    ],
                    reasoning=cls.reason,
                ),
                source_type="tasks",
            )

        if cls.intent == "DOCUMENT_QA" and use_rag:
            rag_question = str(cls.entities.get("resolved_query") or user_query)
            rag_args: dict[str, Any] = {"question": rag_question}
            if document_ids:
                rag_args["document_ids"] = document_ids
            if selected_version_id and selected_version_id != "latest":
                rag_args["version_id"] = selected_version_id
            if cls.sub_intent == INTENT_DOCUMENT_VERSION_QUERY and cls.entities.get("version_number"):
                rag_args["version_number"] = cls.entities["version_number"]
                rag_args.pop("version_id", None)
            return QueryRouteResult(
                classification=cls,
                decision=RouteDecision(
                    intent="rag",
                    confidence=cls.confidence,
                    router_source="deterministic" if cls.source_layer == "rule" else "llm_fallback",
                    tool_calls=[
                        PlannedToolCall(
                            tool_name="document_retrieval",
                            arguments=rag_args,
                            reason="Automatic global cross-document RAG retrieval" if not document_ids else "Scoped document RAG retrieval",
                        )
                    ],
                    reasoning=cls.reason,
                ),
                source_type="documents",
            )

        # Default: GENERAL_QA -> Qwen General Answer
        return QueryRouteResult(
            classification=cls,
            decision=RouteDecision(
                intent="general_chat",
                confidence=cls.confidence,
                router_source="deterministic" if cls.source_layer == "rule" else ("llm_fallback" if cls.source_layer == "llm" else "default_fallback"),
                reasoning=cls.reason,
            ),
            source_type="general_ai",
        )


query_router = QueryRouter()
