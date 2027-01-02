"""Automated test suite for NexoraAI Telegram bot integration.

Uses mocked Telegram updates/messages and mocked orchestrator/LLM calls so no real
Telegram messages or live Ollama requests are made during testing.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.conversation import Conversation
from app.models.telegram import TelegramConversation, TelegramLinkToken
from app.services.auth_service import authentication_service, tenant_isolation_service
from telegram_bot.api_client import (
    AccountNotLinkedError,
    BackendUnavailableError,
    NexoraApiClient,
)
from telegram_bot.bot import run_bot
from telegram_bot.config import TelegramBotSettings
from telegram_bot.dedup import MessageGuard
from telegram_bot.formatter import format_sources_footer, split_telegram_message
from telegram_bot.handlers import WELCOME_TEXT, create_telegram_router, process_user_prompt
from telegram_bot.keyboards import CB_HELP, CB_RESET, CB_START_CHAT, build_welcome_keyboard

BRIDGE_SECRET = "test-bridge-secret-123456"


@pytest.fixture()
def telegram_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ENABLED", "true")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE_TOKEN_FOR_TESTING_ONLY")
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "NexoraOneaibot")
    monkeypatch.setenv("TELEGRAM_BRIDGE_SECRET", BRIDGE_SECRET)
    monkeypatch.setenv("NEXORAAI_FRONTEND_URL", "https://nexora.example.com")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _bridge_headers(secret: str = BRIDGE_SECRET) -> dict[str, str]:
    return {"X-Telegram-Bridge-Secret": secret}


def _mock_orchestrator_result(reply: str = "Hello from NexoraAI!", sources: list | None = None):
    return {
        "content": reply,
        "intent": "rag_qa" if sources else "general_chat",
        "model": "qwen3:0.6b",
        "sources": sources or [],
        "tools": [],
        "metadata": {"source_type": "documents" if sources else "general_ai"},
    }


def _make_fake_message(
    *,
    user_id: int = 1001,
    chat_id: int = 2001,
    message_id: int = 1,
    username: str = "alice_tg",
    text: str | None = "Hello",
):
    msg = MagicMock()
    msg.from_user = SimpleNamespace(id=user_id, username=username)
    msg.chat = SimpleNamespace(id=chat_id)
    msg.message_id = message_id
    msg.text = text
    msg.bot = MagicMock()
    msg.bot.send_chat_action = AsyncMock()
    msg.answer = AsyncMock()
    return msg


# ---------------------------------------------------------------------------
# 1. Config, Secrets & Status Endpoint Security
# ---------------------------------------------------------------------------

def test_status_endpoint_never_exposes_secrets(client: TestClient, telegram_env):
    resp = client.get("/api/integrations/telegram/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["configured"] is True
    assert body["bridge_configured"] is True
    assert body["bot_username"] == "NexoraOneaibot"
    assert body["bot_url"] == "https://t.me/NexoraOneaibot"
    raw = resp.text
    assert "FAKE_TOKEN_FOR_TESTING_ONLY" not in raw
    assert BRIDGE_SECRET not in raw


def test_bridge_endpoints_reject_missing_or_wrong_secret(client: TestClient, telegram_env):
    r1 = client.post(
        "/api/integrations/telegram/message",
        json={"telegram_user_id": 10, "telegram_chat_id": 10, "message": "hi"},
    )
    assert r1.status_code == 401

    r2 = client.post(
        "/api/integrations/telegram/message",
        headers=_bridge_headers("wrong-secret"),
        json={"telegram_user_id": 10, "telegram_chat_id": 10, "message": "hi"},
    )
    assert r2.status_code == 401


def test_bridge_endpoint_fails_closed_when_secret_unset(client: TestClient, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BRIDGE_SECRET", "")
    get_settings.cache_clear()
    try:
        resp = client.post(
            "/api/integrations/telegram/reset",
            headers=_bridge_headers("anything"),
            json={"telegram_user_id": 10, "telegram_chat_id": 10},
        )
        assert resp.status_code == 503
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# 2. Bot Startup Lifecycle (No Token Logging)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bot_startup_disabled_exits_cleanly():
    cfg = TelegramBotSettings(telegram_enabled=False, telegram_bot_token="", telegram_bridge_secret="")
    code = await run_bot(cfg)
    assert code == 0


@pytest.mark.asyncio
async def test_bot_startup_missing_token_returns_error():
    cfg = TelegramBotSettings(telegram_enabled=True, telegram_bot_token="", telegram_bridge_secret=BRIDGE_SECRET)
    code = await run_bot(cfg)
    assert code == 1


@pytest.mark.asyncio
async def test_bot_startup_success_and_logs_never_contain_token(caplog):
    secret_tok = "999888777:AAABBBCCCDDDEEE_SUPER_SECRET"
    cfg = TelegramBotSettings(
        telegram_enabled=True,
        telegram_bot_token=secret_tok,
        telegram_bridge_secret=BRIDGE_SECRET,
        nexoraai_api_base_url="http://127.0.0.1:8000",
    )
    fake_bot = MagicMock()
    fake_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="NexoraOneaibot"))
    fake_bot.delete_webhook = AsyncMock()
    fake_bot.session = MagicMock()
    fake_bot.session.close = AsyncMock()

    fake_dp = MagicMock()
    fake_dp.resolve_used_update_types.return_value = ["message", "callback_query"]
    fake_dp.start_polling = AsyncMock()

    with (
        patch("telegram_bot.bot.Bot", return_value=fake_bot),
        patch("telegram_bot.bot.build_dispatcher", return_value=fake_dp),
        patch.object(NexoraApiClient, "check_health", new=AsyncMock(return_value={"status": "healthy", "database": {"connected": True}, "ollama": {"reachable": True}})),
        caplog.at_level("INFO"),
    ):
        code = await run_bot(cfg)

    assert code == 0
    fake_bot.delete_webhook.assert_awaited_once_with(drop_pending_updates=True)
    fake_dp.start_polling.assert_awaited_once()
    combined_logs = " ".join(r.getMessage() for r in caplog.records)
    assert "Telegram bot starting" in combined_logs
    assert "Telegram authentication successful (@NexoraOneaibot)" in combined_logs
    assert "NexoraAI API connection status: healthy" in combined_logs
    assert "Telegram polling started" in combined_logs
    assert secret_tok not in combined_logs


# ---------------------------------------------------------------------------
# 3. Account Linking, Tenant Isolation & Auth Enforcement
# ---------------------------------------------------------------------------

def test_auth_required_blocks_unlinked_telegram_user(client: TestClient, telegram_env, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    try:
        resp = client.post(
            "/api/integrations/telegram/message",
            headers=_bridge_headers(),
            json={
                "telegram_user_id": 555001,
                "telegram_chat_id": 555001,
                "telegram_message_id": 1,
                "message": "Read secret docs",
            },
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "telegram_not_linked"
    finally:
        get_settings.cache_clear()


def test_link_token_isolation_and_single_use(client: TestClient, db: Session, telegram_env, monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    get_settings.cache_clear()
    try:
        # Register two independent users in separate orgs
        u_a = authentication_service.register(
            db, email="alice@org-a.com", full_name="Alice", password="Password123!", organization_name="Org A"
        )
        u_b = authentication_service.register(
            db, email="bob@org-b.com", full_name="Bob", password="Password123!", organization_name="Org B"
        )

        # Alice generates a link code via authenticated Bearer API
        tok_a = client.post(
            "/api/integrations/telegram/link-token",
            headers={"Authorization": f"Bearer {u_a['access_token']}"},
        )
        assert tok_a.status_code == 200
        code_a = tok_a.json()["code"]

        # Bob generates a link code
        tok_b = client.post(
            "/api/integrations/telegram/link-token",
            headers={"Authorization": f"Bearer {u_b['access_token']}"},
        )
        assert tok_b.status_code == 200
        code_b = tok_b.json()["code"]

        # Link Telegram user 111 to Alice, 222 to Bob
        l_a = client.post(
            "/api/integrations/telegram/link",
            headers=_bridge_headers(),
            json={"telegram_user_id": 111, "telegram_chat_id": 111, "telegram_username": "alice_tg", "code": code_a},
        )
        assert l_a.status_code == 200
        assert l_a.json()["linked"] is True
        assert l_a.json()["organization_name"] == "Org A"

        # Reusing Alice's single-use code MUST fail
        reuse = client.post(
            "/api/integrations/telegram/link",
            headers=_bridge_headers(),
            json={"telegram_user_id": 333, "telegram_chat_id": 333, "code": code_a},
        )
        assert reuse.status_code == 422

        l_b = client.post(
            "/api/integrations/telegram/link",
            headers=_bridge_headers(),
            json={"telegram_user_id": 222, "telegram_chat_id": 222, "telegram_username": "bob_tg", "code": code_b},
        )
        assert l_b.status_code == 200
        assert l_b.json()["organization_name"] == "Org B"

        # Mock orchestrator so we test routing, persistence, RAG response, and isolation
        with patch(
            "app.api.routes.chat.orchestrator.run_sync",
            new=AsyncMock(
                return_value=_mock_orchestrator_result(
                    "Answer from policy doc.",
                    sources=[
                        {
                            "document_id": "d1",
                            "filename": "Policy.pdf",
                            "version_id": "v1",
                            "version_number": 1,
                            "version_label": "V1",
                            "chunk_id": "c1",
                            "chunk_index": 0,
                            "page_number": 2,
                            "score": 0.9,
                            "excerpt": "Remote policy...",
                            "snippet": "Remote policy...",
                        }
                    ],
                )
            ),
        ) as mock_run:
            ra = client.post(
                "/api/integrations/telegram/message",
                headers=_bridge_headers(),
                json={"telegram_user_id": 111, "telegram_chat_id": 111, "telegram_message_id": 10, "message": "What is the policy?"},
            )
            rb = client.post(
                "/api/integrations/telegram/message",
                headers=_bridge_headers(),
                json={"telegram_user_id": 222, "telegram_chat_id": 222, "telegram_message_id": 10, "message": "What is my policy?"},
            )

            assert ra.status_code == 200 and rb.status_code == 200
            conv_a = ra.json()["conversation_id"]
            conv_b = rb.json()["conversation_id"]
            assert conv_a != conv_b
            assert ra.json()["sources"][0]["filename"] == "Policy.pdf"
            assert mock_run.await_count == 2

            # Verify tenant context isolation on each orchestrator call
            ctx_a = mock_run.await_args_list[0].kwargs["tenant_ctx"]
            ctx_b = mock_run.await_args_list[1].kwargs["tenant_ctx"]
            assert ctx_a.organization_id != ctx_b.organization_id
            assert ctx_a.user_id != ctx_b.user_id

            # Second message from Alice persists same conversation_id
            ra2 = client.post(
                "/api/integrations/telegram/message",
                headers=_bridge_headers(),
                json={"telegram_user_id": 111, "telegram_chat_id": 111, "telegram_message_id": 11, "message": "Follow up"},
            )
            assert ra2.status_code == 200
            assert ra2.json()["conversation_id"] == conv_a

            # Duplicate message_id from Alice is skipped without invoking orchestrator
            dup = client.post(
                "/api/integrations/telegram/message",
                headers=_bridge_headers(),
                json={"telegram_user_id": 111, "telegram_chat_id": 111, "telegram_message_id": 11, "message": "Follow up"},
            )
            assert dup.status_code == 200
            assert dup.json()["duplicate"] is True
            assert mock_run.await_count == 3

            # Reset Alice ONLY — Bob's conversation stays intact
            client.post(
                "/api/integrations/telegram/reset",
                headers=_bridge_headers(),
                json={"telegram_user_id": 111, "telegram_chat_id": 111},
            )
            alice_info = client.get("/api/integrations/telegram/me", headers=_bridge_headers(), params={"telegram_user_id": 111}).json()
            bob_info = client.get("/api/integrations/telegram/me", headers=_bridge_headers(), params={"telegram_user_id": 222}).json()
            assert alice_info["conversation_id"] is None
            assert bob_info["conversation_id"] == conv_b

            # Gracefully recover if Bob's conversation was deleted from web UI
            bob_conv = db.get(Conversation, conv_b)
            db.delete(bob_conv)
            db.commit()
            rb2 = client.post(
                "/api/integrations/telegram/message",
                headers=_bridge_headers(),
                json={"telegram_user_id": 222, "telegram_chat_id": 222, "telegram_message_id": 12, "message": "Still here?"},
            )
            assert rb2.status_code == 200
            assert rb2.json()["conversation_id"] != conv_b
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# 4. Formatter, Splitting & Guard Units
# ---------------------------------------------------------------------------

def test_split_long_response_keeps_code_fences_balanced():
    long_code = "```python\n" + "\n".join(f"x_{i} = {i} * 2  # line content padding" for i in range(180)) + "\n```"
    chunks = split_telegram_message(long_code, max_len=1000)
    assert len(chunks) > 2
    for chunk in chunks:
        assert len(chunk) <= 1000
        assert chunk.count("```") % 2 == 0


def test_format_sources_footer_deduplicates():
    footer = format_sources_footer(
        [
            {"filename": "Guide.pdf", "version_number": 2, "page_number": 3},
            {"filename": "Guide.pdf", "version_number": 2, "page_number": 3},
            {"filename": "Spec.docx", "version_number": 1, "page_number": None},
        ]
    )
    assert footer.count("Guide.pdf") == 1
    assert "Guide.pdf (V2, p.3)" in footer
    assert "Spec.docx (V1)" in footer


def test_welcome_keyboard_visit_button_only_with_public_url():
    kb_none = build_welcome_keyboard(None)
    assert all(btn.url is None for row in kb_none.inline_keyboard for btn in row)

    kb_url = build_welcome_keyboard("https://nexora.example.com")
    urls = [btn.url for row in kb_url.inline_keyboard for btn in row if btn.url]
    assert urls == ["https://nexora.example.com"]


def test_config_hides_localhost_frontend_url_for_telegram():
    cfg = TelegramBotSettings(nexoraai_frontend_url="http://localhost:5173")
    assert cfg.safe_frontend_url is None
    cfg2 = TelegramBotSettings(nexoraai_frontend_url="https://app.nexora.ai")
    assert cfg2.safe_frontend_url == "https://app.nexora.ai"


def test_message_guard_dedup_and_cooldown():
    g = MessageGuard(cooldown_seconds=5.0)
    assert g.is_duplicate(1, 100) is False
    assert g.is_duplicate(1, 100) is True
    assert g.check_cooldown(42) == 0.0
    assert g.check_cooldown(42) > 0.0
    g.reset_user(42)
    assert g.check_cooldown(42) == 0.0


# ---------------------------------------------------------------------------
# 5. Bot Handlers: Commands, Callbacks, Errors, Invalid Input, Concurrency
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_bot_commands_and_callbacks():
    api_client = MagicMock(spec=NexoraApiClient)
    api_client.reset_conversation = AsyncMock(return_value={"conversation_id": None})
    api_client.link_account = AsyncMock(return_value={"linked": True, "organization_name": "Acme"})
    api_client.unlink_account = AsyncMock(return_value={"unlinked": True})
    guard = MessageGuard(cooldown_seconds=0.0)
    router = create_telegram_router(
        api_client=api_client,
        guard=guard,
        frontend_url="https://app.nexora.ai",
    )

    msg_handlers = {h.callback.__name__: h.callback for h in router.message.handlers}
    cb_handlers = {h.callback.__name__: h.callback for h in router.callback_query.handlers}

    m = _make_fake_message(text="/start")
    await msg_handlers["cmd_start"](m)
    assert WELCOME_TEXT in m.answer.await_args.args[0]

    m_help = _make_fake_message(text="/help")
    await msg_handlers["cmd_help"](m_help)
    assert "/chat" in m_help.answer.await_args.args[0]
    assert "/reset" in m_help.answer.await_args.args[0]

    m_chat = _make_fake_message(text="/chat")
    await msg_handlers["cmd_chat"](m_chat)
    assert "ready" in m_chat.answer.await_args.args[0].lower()

    m_cancel = _make_fake_message(text="/cancel")
    await msg_handlers["cmd_cancel"](m_cancel)
    assert "cancelled" in m_cancel.answer.await_args.args[0].lower()

    m_reset = _make_fake_message(text="/reset")
    await msg_handlers["cmd_reset"](m_reset)
    api_client.reset_conversation.assert_awaited_once()

    m_link = _make_fake_message(text="/link NX-testcode123")
    await msg_handlers["cmd_link"](m_link)
    api_client.link_account.assert_awaited_once()
    assert "Acme" in m_link.answer.await_args.args[0]

    m_unlink = _make_fake_message(text="/unlink")
    await msg_handlers["cmd_unlink"](m_unlink)
    api_client.unlink_account.assert_awaited_once()

    m_unsup = _make_fake_message(text=None)
    await msg_handlers["handle_unsupported"](m_unsup)
    assert "text messages only" in m_unsup.answer.await_args.args[0].lower()

    q = MagicMock()
    q.answer = AsyncMock()
    q.from_user = SimpleNamespace(id=1001)
    q.message = _make_fake_message()
    q.data = CB_START_CHAT
    await cb_handlers["cb_start_chat"](q)
    q.data = CB_HELP
    await cb_handlers["cb_help"](q)
    q.data = CB_RESET
    await cb_handlers["cb_reset"](q)
    assert api_client.reset_conversation.await_count == 2


@pytest.mark.asyncio
async def test_prompt_validation_and_backend_unavailable():
    api_client = MagicMock(spec=NexoraApiClient)
    guard = MessageGuard(cooldown_seconds=0.0)

    # Empty message
    m_empty = _make_fake_message(text="   ")
    await process_user_prompt(m_empty, api_client=api_client, guard=guard, max_message_length=100)
    assert "non-empty" in m_empty.answer.await_args.args[0].lower()

    # Too long message
    m_long = _make_fake_message(text="a" * 120)
    await process_user_prompt(m_long, api_client=api_client, guard=guard, max_message_length=100)
    assert "too long" in m_long.answer.await_args.args[0].lower()

    # Backend unavailable
    api_client.send_message = AsyncMock(
        side_effect=BackendUnavailableError("NexoraAI is currently unreachable.", code="backend_unreachable")
    )
    m_down = _make_fake_message(message_id=50, text="hi")
    await process_user_prompt(m_down, api_client=api_client, guard=guard, max_message_length=100)
    assert "unreachable" in m_down.answer.await_args.args[0].lower()

    # Unlinked user
    api_client.send_message = AsyncMock(
        side_effect=AccountNotLinkedError("Please send /link CODE", code="telegram_not_linked", status_code=403)
    )
    m_unlinked = _make_fake_message(message_id=51, text="secret")
    await process_user_prompt(m_unlinked, api_client=api_client, guard=guard, max_message_length=100)
    assert "/link" in m_unlinked.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_concurrent_users_process_safely():
    api_client = MagicMock(spec=NexoraApiClient)
    guard = MessageGuard(cooldown_seconds=0.0)

    async def fake_send(**kwargs):
        await asyncio.sleep(0.02)
        return {"duplicate": False, "response": f"Reply to {kwargs['telegram_user_id']}: {kwargs['message']}", "sources": []}

    api_client.send_message = AsyncMock(side_effect=fake_send)
    m1 = _make_fake_message(user_id=1, chat_id=1, message_id=1, text="one")
    m2 = _make_fake_message(user_id=2, chat_id=2, message_id=1, text="two")
    await asyncio.gather(
        process_user_prompt(m1, api_client=api_client, guard=guard, max_message_length=4000),
        process_user_prompt(m2, api_client=api_client, guard=guard, max_message_length=4000),
    )
    assert "Reply to 1: one" in m1.answer.await_args.args[0]
    assert "Reply to 2: two" in m2.answer.await_args.args[0]


@pytest.mark.asyncio
async def test_api_client_connect_error_mapped_cleanly():
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as hc:
        client = NexoraApiClient(base_url="http://127.0.0.1:8000", bridge_secret="sec", client=hc)
        health = await client.check_health()
        assert health["status"] == "unreachable"
        with pytest.raises(BackendUnavailableError):
            await client.send_message(
                telegram_user_id=1,
                telegram_chat_id=1,
                telegram_username="u",
                telegram_message_id=1,
                message="hello",
            )
