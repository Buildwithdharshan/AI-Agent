from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.core.config import BACKEND_DIR, get_settings
from app.core.exceptions import AppError
from app.mcp.protocol import MCP_PROTOCOL_VERSION, get_tool_specs
from app.mcp.server import dispatch_mcp_tool
from app.schemas.chat import ToolExecutionSummary
from app.schemas.tool import ToolSpec
from app.services.calculator_service import CalculationError

logger = logging.getLogger(__name__)


class MCPClient:
    """Client for the custom MCP server supporting both stdio and in-process transports."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._req_id = 0
        self._lock = asyncio.Lock()

    @property
    def transport(self) -> str:
        return self.settings.mcp_transport

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    async def list_tools(self) -> list[ToolSpec]:
        """Discover available tools exposed by the MCP server."""
        if self.transport == "stdio":
            try:
                resp = await self._send_stdio_request("tools/list", {})
                tools = resp.get("result", {}).get("tools", [])
                return [
                    ToolSpec(
                        name=t["name"],
                        description=t.get("description", ""),
                        input_schema=t.get("inputSchema", {}),
                    )
                    for t in tools
                ]
            except Exception as exc:
                logger.warning("MCP stdio list_tools failed (%s); falling back to static registry.", exc)
        return get_tool_specs()

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
    ) -> ToolExecutionSummary:
        """Invoke an MCP tool with validated arguments and server-trusted tenant context.

        NOTE: `context` (`organization_id`, `user_id`, `is_admin`, `assigned_document_id`)
        is passed out-of-band in JSON-RPC params, never inside user/model `arguments`, so
        neither prompts nor the LLM can spoof identity or tenant scope.
        """
        start = time.perf_counter()
        # Run document_retrieval and weather_lookup in-process so they reuse warm
        # embedding models and geocoding/weather TTL caches without subprocess startup overhead.
        effective_transport = (
            "inprocess" if tool_name in ("document_retrieval", "weather_lookup") else self.transport
        )
        used_transport = f"mcp:{effective_transport}"

        if effective_transport == "stdio":
            try:
                rpc_params: dict[str, Any] = {"name": tool_name, "arguments": arguments}
                if context is not None:
                    rpc_params["_context"] = context
                resp = await self._send_stdio_request("tools/call", rpc_params)
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                if "error" in resp:
                    err_msg = resp["error"].get("message", "MCP protocol error")
                    return ToolExecutionSummary(
                        tool_name=tool_name,
                        arguments=arguments,
                        success=False,
                        summary=err_msg,
                        error=err_msg,
                        duration_ms=duration_ms,
                        transport=used_transport,
                    )
                result_block = resp.get("result", {})
                is_error = bool(result_block.get("isError", False))
                content_list = result_block.get("content") or []
                text_payload = content_list[0].get("text", "{}") if content_list else "{}"
                parsed = json.loads(text_payload)
                if is_error:
                    err_msg = parsed.get("error", "Tool execution failed.")
                    return ToolExecutionSummary(
                        tool_name=tool_name,
                        arguments=arguments,
                        success=False,
                        summary=err_msg,
                        error=err_msg,
                        duration_ms=duration_ms,
                        transport=used_transport,
                    )
                return ToolExecutionSummary(
                    tool_name=tool_name,
                    arguments=arguments,
                    success=True,
                    summary=parsed.get("summary", "Tool completed."),
                    data=parsed.get("data"),
                    duration_ms=duration_ms,
                    transport=used_transport,
                )
            except Exception as exc:
                err_detail = f"{type(exc).__name__}: {exc}".strip(": ")
                logger.warning("MCP stdio call failed for %s (%s); falling back to in-process MCP dispatch.", tool_name, err_detail)
                # Fall through cleanly to the exact same validated in-process MCP dispatcher
                used_transport = "mcp:inprocess"

        # In-process MCP dispatch (uses the exact same validation & handlers as stdio server)
        try:
            outcome = await dispatch_mcp_tool(tool_name, arguments, context=context)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            return ToolExecutionSummary(
                tool_name=tool_name,
                arguments=arguments,
                success=True,
                summary=outcome.get("summary", "Tool completed."),
                data=outcome.get("data"),
                duration_ms=duration_ms,
                transport=used_transport,
            )
        except ValidationError as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            err = f"Invalid tool arguments for '{tool_name}': {exc.errors()[0]['msg']}"
            return ToolExecutionSummary(
                tool_name=tool_name,
                arguments=arguments,
                success=False,
                summary=err,
                error=err,
                duration_ms=duration_ms,
                transport=used_transport,
            )
        except (CalculationError, AppError, ValueError) as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            err = exc.message if isinstance(exc, AppError) else str(exc)
            return ToolExecutionSummary(
                tool_name=tool_name,
                arguments=arguments,
                success=False,
                summary=err,
                error=err,
                duration_ms=duration_ms,
                transport=used_transport,
            )
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.exception("In-process MCP tool '%s' error", tool_name)
            return ToolExecutionSummary(
                tool_name=tool_name,
                arguments=arguments,
                success=False,
                summary=f"Tool execution failed: {exc}",
                error=str(exc),
                duration_ms=duration_ms,
                transport=used_transport,
            )

    async def _send_stdio_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Run an isolated JSON-RPC 2.0 handshake + single request against app.mcp.server.

        Uses subprocess.run inside asyncio.to_thread so it works reliably on Windows
        even when uvicorn --reload runs under SelectorEventLoop (where
        asyncio.create_subprocess_exec raises NotImplementedError).
        """
        async with self._lock:
            init_msg = {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "fastapi-orchestrator", "version": "1.0.0"},
                },
            }
            notif_msg = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            req_id = self._next_id()
            req_msg = {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": method,
                "params": params,
            }

            stdin_data = (
                json.dumps(init_msg)
                + "\n"
                + json.dumps(notif_msg)
                + "\n"
                + json.dumps(req_msg)
                + "\n"
            ).encode("utf-8")

            def _run_subprocess() -> subprocess.CompletedProcess[bytes]:
                return subprocess.run(
                    [sys.executable, "-m", "app.mcp.server"],
                    input=stdin_data,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=self.settings.mcp_timeout_seconds,
                    cwd=str(Path(BACKEND_DIR)),
                    check=False,
                )

            try:
                completed = await asyncio.to_thread(_run_subprocess)
            except subprocess.TimeoutExpired as exc:
                raise TimeoutError(f"MCP server timed out after {self.settings.mcp_timeout_seconds}s") from exc

            lines = [
                ln.strip()
                for ln in (completed.stdout or b"").decode("utf-8", errors="replace").splitlines()
                if ln.strip()
            ]
            for line in reversed(lines):
                try:
                    payload = json.loads(line)
                    if payload.get("id") == req_id:
                        return payload
                except json.JSONDecodeError:
                    continue

            err_text = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"No valid MCP response received. stderr: {err_text[:300]}")


mcp_client = MCPClient()
