import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from pipecat.frames.frames import (
    Frame,
    LLMFullResponseEndFrame,
    TextFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from server.processors.context_manager import ContextWindowManager, estimate_tokens


class TestEstimateTokens:
    def test_empty_messages(self):
        assert estimate_tokens([]) == 0

    def test_estimates_by_char_count(self):
        messages = [
            {"role": "system", "content": "a" * 400},  # ~100 tokens
            {"role": "user", "content": "b" * 200},      # ~50 tokens
        ]
        result = estimate_tokens(messages)
        assert result == 150

    def test_handles_non_string_content(self):
        messages = [
            {"role": "system", "content": "hello"},
            {"role": "user", "content": 123},  # non-string
        ]
        # Should not raise
        result = estimate_tokens(messages)
        assert result > 0


class TestContextWindowManager:
    @pytest.mark.asyncio
    async def test_no_compaction_under_threshold(self):
        context = MagicMock()
        context.get_messages.return_value = [
            {"role": "system", "content": "You are Jarvis."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there!"},
        ]

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic"):
            manager = ContextWindowManager(
                context=context,
                anthropic_api_key="fake-key",
                max_tokens=1000,
            )
        manager.push_frame = AsyncMock()

        await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        # Context should not be modified
        context.set_messages.assert_not_called()
        manager.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_compaction_over_threshold(self):
        # System prompt + many messages to exceed threshold
        messages = [{"role": "system", "content": "You are Jarvis."}]
        for i in range(20):
            messages.append({"role": "user", "content": f"Question {i} " + "x" * 200})
            messages.append({"role": "assistant", "content": f"Answer {i} " + "y" * 200})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="Summary of older conversation.")]
        ))

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            manager = ContextWindowManager(
                context=context,
                anthropic_api_key="fake-key",
                max_tokens=500,  # Low threshold to trigger compaction
            )
        manager.push_frame = AsyncMock()

        await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        context.set_messages.assert_called_once()
        new_messages = context.set_messages.call_args[0][0]
        # Should have: system prompt + summary message + recent messages
        assert new_messages[0]["role"] == "system"
        assert any("Summary of older conversation" in m.get("content", "") for m in new_messages)
        # Should be shorter than original
        assert len(new_messages) < len(messages)

    @pytest.mark.asyncio
    async def test_preserves_recent_turn(self):
        messages = [
            {"role": "system", "content": "You are Jarvis."},
        ]
        # Add enough old messages to exceed threshold
        for i in range(15):
            messages.append({"role": "user", "content": f"Old question {i} " + "x" * 200})
            messages.append({"role": "assistant", "content": f"Old answer {i} " + "y" * 200})
        # Most recent turn
        messages.append({"role": "user", "content": "Latest question"})
        messages.append({"role": "assistant", "content": "Latest answer"})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=MagicMock(
            content=[MagicMock(text="Summary")]
        ))

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            manager = ContextWindowManager(
                context=context,
                anthropic_api_key="fake-key",
                max_tokens=500,
            )
        manager.push_frame = AsyncMock()

        await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        new_messages = context.set_messages.call_args[0][0]
        # Last two messages (current turn) must be preserved
        assert new_messages[-1]["content"] == "Latest answer"
        assert new_messages[-2]["content"] == "Latest question"

    @pytest.mark.asyncio
    async def test_compaction_failure_passes_through(self):
        messages = [{"role": "system", "content": "x" * 4000}]
        for i in range(10):
            messages.append({"role": "user", "content": "q" * 200})
            messages.append({"role": "assistant", "content": "a" * 200})

        context = MagicMock()
        context.get_messages.return_value = list(messages)

        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(side_effect=Exception("API error"))

        with patch("server.processors.context_manager.anthropic.AsyncAnthropic", return_value=mock_client):
            manager = ContextWindowManager(
                context=context,
                anthropic_api_key="fake-key",
                max_tokens=500,
            )
        manager.push_frame = AsyncMock()

        # Should not raise
        await manager.process_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

        # Context left unchanged
        context.set_messages.assert_not_called()
        # Frame still passed through
        manager.push_frame.assert_called()

    @pytest.mark.asyncio
    async def test_ignores_non_response_end_frames(self):
        context = MagicMock()
        with patch("server.processors.context_manager.anthropic.AsyncAnthropic"):
            manager = ContextWindowManager(
                context=context,
                anthropic_api_key="fake-key",
                max_tokens=1000,
            )
        manager.push_frame = AsyncMock()

        await manager.process_frame(TextFrame(text="hello"), FrameDirection.DOWNSTREAM)

        context.get_messages.assert_not_called()
        manager.push_frame.assert_called()
