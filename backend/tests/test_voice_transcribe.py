"""Automated tests for automatic language-detection voice transcription endpoint."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.config import get_settings

_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _make_mock_async_client(handler):
    class _MockAsyncClient:
        def __init__(self, *args, **kwargs):
            self._client = _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler))

        async def __aenter__(self):
            return self._client

        async def __aexit__(self, exc_type, exc, tb):
            await self._client.aclose()

    return _MockAsyncClient


@pytest.mark.parametrize(
    ("transcript", "detected_lang"),
    [
        ("What is the weather in Chennai today?", "english"),
        ("இன்று சென்னையில் வானிலை என்ன?", "tamil"),
        ("आज चेन्नई का मौसम कैसा है?", "hindi"),
    ],
)
def test_transcribe_auto_detects_multilingual_speech_without_language_param(
    client, monkeypatch, transcript: str, detected_lang: str
):
    fake_secret = "gsk_TESTONLY_STT_SECRET_9876543210"
    monkeypatch.setattr(get_settings(), "groq_api_key", fake_secret)
    monkeypatch.setattr(get_settings(), "groq_transcription_model", "whisper-large-v3-turbo")

    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization")
        raw_body = request.content.decode("latin1")
        seen["raw_body"] = raw_body
        return httpx.Response(
            200,
            json={
                "text": transcript,
                "language": detected_lang,
                "duration": 2.4,
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", _make_mock_async_client(handler))

    res = client.post(
        "/api/chat/transcribe",
        files={"file": ("sample.webm", b"fake-webm-audio-bytes", "audio/webm;codecs=opus")},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["text"] == transcript
    assert payload["language"] == detected_lang
    assert payload["model"] == "whisper-large-v3-turbo"
    assert fake_secret not in json.dumps(payload)

    assert str(seen["path"]).endswith("/audio/transcriptions")
    assert seen["auth"] == f"Bearer {fake_secret}"
    body_text = str(seen["raw_body"])
    # Crucial: `language` form field MUST be omitted so Whisper auto-detects spoken language
    assert 'name="language"' not in body_text
    assert 'name="model"' in body_text
    assert "whisper-large-v3-turbo" in body_text


def test_transcribe_validation_and_error_cases(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", "gsk_TESTONLY_STT_VALID_0000")

    # Empty audio rejected (400)
    r_empty = client.post(
        "/api/chat/transcribe",
        files={"file": ("empty.webm", b"", "audio/webm")},
    )
    assert r_empty.status_code == 400
    assert r_empty.json()["error"]["code"] == "empty_audio"

    # Unsupported extension rejected (415)
    r_ext = client.post(
        "/api/chat/transcribe",
        files={"file": ("notes.txt", b"not audio", "text/plain")},
    )
    assert r_ext.status_code == 415
    assert r_ext.json()["error"]["code"] == "unsupported_audio_type"

    # Oversized file rejected (413)
    monkeypatch.setattr(get_settings(), "groq_transcription_max_bytes", 1024)
    r_big = client.post(
        "/api/chat/transcribe",
        files={"file": ("big.wav", b"x" * 2048, "audio/wav")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["error"]["code"] == "audio_too_large"

    # Missing API key returns explicit 503
    monkeypatch.setattr(get_settings(), "groq_api_key", "")
    r_no_key = client.post(
        "/api/chat/transcribe",
        files={"file": ("ok.webm", b"audio-bytes", "audio/webm")},
    )
    assert r_no_key.status_code == 503
    assert r_no_key.json()["error"]["code"] == "groq_api_key_missing"


def test_transcribe_requires_auth_when_enabled(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_required", True)
    res = client.post(
        "/api/chat/transcribe",
        files={"file": ("ok.webm", b"audio-bytes", "audio/webm")},
    )
    assert res.status_code == 401
