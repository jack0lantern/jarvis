"""Context window manager: compacts old messages when approaching token limit.

Monitors the OpenAILLMContext after each LLM response. When estimated token
usage exceeds the configured threshold, summarizes the oldest messages and
replaces them with a compact summary, preserving the system prompt and
recent turn.
"""

import asyncio
import logging

import anthropic

from pipecat.frames.frames import Frame, LLMFullResponseEndFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

logger = logging.getLogger("jarvis.processors.context_manager")

COMPACTION_RATIO = 0.8  # Trigger at 80% of max_tokens
KEEP_RECENT = 4  # Keep last N messages (2 turns) untouched
SUMMARY_MAX_TOKENS = 200


def estimate_tokens(messages: list[dict]) -> int:
    """Estimate token count from messages using chars/4 heuristic."""
    total_chars = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            total_chars += len(content)
        else:
            total_chars += len(str(content))
    return total_chars // 4


class ContextWindowManager(FrameProcessor):
    """Monitor context size and compact when approaching the token limit."""

    def __init__(self, context, anthropic_api_key: str, max_tokens: int = 160000, **kwargs):
        super().__init__(**kwargs)
        self._context = context
        self._api_key = anthropic_api_key
        self._max_tokens = max_tokens
        self._threshold = int(max_tokens * COMPACTION_RATIO)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, LLMFullResponseEndFrame):
            await self._check_and_compact()

        await self.push_frame(frame, direction)

    async def _check_and_compact(self):
        messages = self._context.get_messages()
        estimated = estimate_tokens(messages)

        if estimated <= self._threshold:
            return

        logger.info(
            "Context at ~%d tokens (threshold %d), compacting...",
            estimated, self._threshold,
        )

        # Split: system prompt | old messages to summarize | recent messages to keep
        system_msg = messages[0]  # Always system prompt
        keep_recent = messages[-KEEP_RECENT:] if len(messages) > KEEP_RECENT + 1 else []
        to_summarize = messages[1:-KEEP_RECENT] if keep_recent else messages[1:]

        if len(to_summarize) < 2:
            return  # Not enough to summarize

        # Build transcript for summarization
        transcript = "\n".join(
            f"{m['role']}: {m['content']}" for m in to_summarize
            if isinstance(m.get("content"), str)
        )

        try:
            client = anthropic.AsyncAnthropic(api_key=self._api_key)
            response = await asyncio.wait_for(
                client.messages.create(
                    model="claude-haiku-4-5-20251001",
                    max_tokens=SUMMARY_MAX_TOKENS,
                    messages=[{
                        "role": "user",
                        "content": (
                            "Summarize this conversation segment in 2-3 sentences. "
                            "Preserve key facts, decisions, and any data the user referenced.\n\n"
                            f"{transcript}"
                        ),
                    }],
                ),
                timeout=10,
            )
            summary = response.content[0].text
        except Exception as e:
            logger.error("Context compaction summarization failed: %s", e)
            return  # Leave context unchanged

        # Rebuild context: system + summary + recent
        new_messages = [
            system_msg,
            {"role": "assistant", "content": f"[Earlier conversation summary] {summary}"},
            *keep_recent,
        ]

        self._context.set_messages(new_messages)
        logger.info(
            "Compacted context: %d messages -> %d messages (~%d tokens -> ~%d tokens)",
            len(messages), len(new_messages), estimated, estimate_tokens(new_messages),
        )
