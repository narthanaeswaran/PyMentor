"""Unit tests for the PyMentor chatbot backend."""
from __future__ import annotations
from unittest.mock import MagicMock, patch
from google.genai import errors as genai_errors
import httpx2
import pytest
from backend.configuration.chatbot import (
    DEFAULT_MODELS,
    ChatMessage,
    build_system_instruction,
    format_prompt_with_file,
    get_api_key,
    list_available_models,
    stream_python_answer,
)
def test_build_system_instruction_includes_level_mode_and_python_only_scope() -> None:
    instruction = build_system_instruction("Beginner", "Step-by-Step Tutor")
    assert "Beginner" in instruction
    assert "Step-by-Step Tutor" in instruction
    assert "PyMentor" in instruction
    assert "STRICT PYTHON-ONLY SCOPE" in instruction
def test_get_api_key_prefers_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    assert get_api_key("  user-key  ") == "user-key"
    assert get_api_key("") == "env-key"
def test_format_prompt_with_file_truncates_large_files() -> None:
    big_content = "x = 1\n" * 6000
    formatted = format_prompt_with_file("Review this", "demo.py", big_content)
    assert "Attached file `demo.py`" in formatted
    assert "truncated to 24,000 characters" in formatted
def test_list_available_models_returns_defaults_without_key() -> None:
    assert list_available_models("") == list(DEFAULT_MODELS)
def test_stream_python_answer_requires_api_key() -> None:
    with pytest.raises(ValueError, match="Missing Gemini API key"):
        list(
            stream_python_answer(
                api_key="",
                model="gemini-helium",
                prompt="What is a list?",
                history=[],
            )
        )
@patch("backend.configuration.chatbot.genai.Client")
def test_stream_python_answer_streams_chunks_and_passes_history(
    mock_client_cls: MagicMock,
) -> None:
    chunk1 = MagicMock(text="A list is ")
    chunk2 = MagicMock(text="mutable.")

    mock_chat = MagicMock()
    mock_chat.send_message_stream.return_value = iter([chunk1, chunk2])
    mock_client_cls.return_value.chats.create.return_value = mock_chat

    history = [
        ChatMessage(role="user", content="Hi"),
        ChatMessage(role="assistant", content="Hello!"),
    ]
    chunks = list(
        stream_python_answer(
            api_key="fake-key",
            model="gemini-3.8-flash",
            prompt="What is a list?",
            history=history,
        )
    )

    assert chunks == ["A list is ", "mutable."]
    create_kwargs = mock_client_cls.return_value.chats.create.call_args.kwargs
    assert create_kwargs["model"] == "gemini-3.8-flash"
    assert len(create_kwargs["history"]) == 2
    assert create_kwargs["history"][0].role == "user"
    assert create_kwargs["history"][1].role == "model"


@patch("backend.configuration.chatbot.genai.Client")
def test_stream_python_answer_falls_back_on_503(
    mock_client_cls: MagicMock,
) -> None:
    err_503 = genai_errors.ServerError(503, {"error": {"message": "busy"}}, None)

    failing_chat = MagicMock()
    failing_chat.send_message_stream.side_effect = err_503
    failing_chat.send_message.side_effect = err_503

    ok_chat = MagicMock()
    ok_chat.send_message_stream.return_value = iter([MagicMock(text="Fallback OK")])

    mock_client_cls.return_value.chats.create.side_effect = [
        failing_chat,
        failing_chat,
        ok_chat,
    ]

    chunks = list(
        stream_python_answer(
            api_key="fake-key",
            model="gemini-3.8-flash",
            prompt="What is PEP 8?",
            history=[],
        )
    )

    assert chunks == ["Fallback OK"]
    assert mock_client_cls.return_value.chats.create.call_count == 3


@patch("backend.configuration.chatbot.time.sleep")
@patch("backend.configuration.chatbot.genai.Client")
def test_stream_python_answer_falls_back_to_non_streaming_on_disconnect(
    mock_client_cls: MagicMock,
    mock_sleep: MagicMock,
) -> None:
    stream_chat = MagicMock()
    stream_chat.send_message_stream.side_effect = httpx2.RemoteProtocolError(
        "Server disconnected without sending a response."
    )

    post_chat = MagicMock()
    post_chat.send_message.return_value = MagicMock(text="Recovered via POST!")

    mock_client_cls.return_value.chats.create.side_effect = [stream_chat, post_chat]

    chunks = list(
        stream_python_answer(
            api_key="fake-key",
            model="gemini-3.5-flash-lite",
            prompt="Explain asyncio.gather",
            history=[],
        )
    )

    assert chunks == ["Recovered via POST!"]
    mock_sleep.assert_called_once()
    http_opts = mock_client_cls.call_args.kwargs["http_options"]
    assert http_opts.api_version == "v1beta"
