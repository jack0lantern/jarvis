"""Dynamic STT vocabulary: learns repo names during a session to improve transcription."""

import logging
from collections import deque
from contextvars import ContextVar

from pipecat.services.openai.stt import OpenAISTTService

logger = logging.getLogger("jarvis.stt_vocab")

MAX_DYNAMIC_TERMS = 10

# Per-session callback set via contextvars so the shared GitHubAgent
# can update the session-local STT without shared mutable state.
_stt_vocab_callback: ContextVar[object] = ContextVar("stt_vocab_callback", default=None)


class SttVocabulary:
    """Tracks repo names seen during a session and updates STT prompt."""

    def __init__(self, stt: OpenAISTTService, base_prompt: str):
        self._stt = stt
        self._base_prompt = base_prompt
        self._terms: deque[str] = deque(maxlen=MAX_DYNAMIC_TERMS)

    def add_term(self, term: str):
        """Add a repo name to the vocabulary (deduped, capped at 10)."""
        if term in self._terms:
            return
        self._terms.append(term)
        self._rebuild_prompt()
        logger.info("STT vocab updated: %s", ", ".join(self._terms))

    def _rebuild_prompt(self):
        parts = [t for t in [self._base_prompt] if t]
        parts.extend(self._terms)
        self._stt._settings.prompt = ", ".join(parts)

    def install(self):
        """Set this vocabulary as the active callback for the current async context."""
        _stt_vocab_callback.set(self)

    @staticmethod
    def notify(term: str):
        """Called by agents to add a term — routes to the session-local vocabulary."""
        vocab = _stt_vocab_callback.get(None)
        if vocab:
            vocab.add_term(term)
