"""Pipecat pipeline construction for Jarvis voice assistant."""

import logging

from pipecat.audio.vad.silero import SileroVADAnalyzer, VADParams
from pipecat.frames.frames import (
    EndFrame,
    Frame,
    LLMFullResponseEndFrame,
    LLMMessagesUpdateFrame,
    InterruptionFrame,
    TextFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils.string import match_endofsentence
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.services.openai.stt import OpenAISTTService
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.transports.daily.transport import DailyParams, DailyTransport

from server.config import Config
from server.orchestrator.orchestrator import Orchestrator
from server.processors.acknowledgment import AcknowledgmentProcessor, TextInputFrame
from server.processors.bot_notifier import BotNotifier
from server.processors.message_persister import MessagePersister
from server.processors.user_transcript_notifier import UserTranscriptNotifier
from server.processors.context_manager import ContextWindowManager
from server.processors.interrupt import KeywordInterruptProcessor
from server.processors.llm import SYSTEM_PROMPT, TOOL_SCHEMAS, create_llm_service
from server.processors.stt_vocab import SttVocabulary

logger = logging.getLogger("jarvis.pipeline")


class FlushingSentenceAggregator(FrameProcessor):
    """Like SentenceAggregator but also flushes on LLM response end."""

    def __init__(self):
        super().__init__()
        self._aggregation = ""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame):
            self._aggregation += frame.text
            if match_endofsentence(self._aggregation):
                await self.push_frame(TextFrame(self._aggregation))
                self._aggregation = ""
        elif isinstance(frame, (LLMFullResponseEndFrame, EndFrame)):
            if self._aggregation:
                await self.push_frame(TextFrame(self._aggregation))
                self._aggregation = ""
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)


async def create_and_run_pipeline(
    room_url: str,
    token: str,
    config: Config,
    orchestrator: Orchestrator,
    session_token: str,
    conversation_id: str | None = None,
    db_pool=None,
    prior_context: str | None = None,
):
    """Create and run the Pipecat voice pipeline for a session."""

    transport = DailyTransport(
        room_url,
        token,
        "Jarvis",
        DailyParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            transcription_enabled=False,
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(
                params=VADParams(
                    confidence=0.7,
                    start_secs=0.2,
                    stop_secs=0.8,
                    min_volume=0.5,
                )
            ),
        ),
    )

    # Base vocabulary for command keywords — helps the STT model recognise short
    # English utterances like "stop" instead of hallucinating other languages.
    command_vocab = (
        "stop, quiet, shut up, hush, enough, cancel, never mind, silence, "
        "wait, hold on, pause, hang on, one moment, "
        "go ahead, continue, resume, keep going, "
        "say that again, repeat that"
    )
    base_prompt = ", ".join(filter(None, [config.stt_prompt, command_vocab]))

    stt_settings = OpenAISTTService.Settings(
        model="gpt-4o-mini-transcribe",
        language="en",
    )
    stt_settings.prompt = base_prompt

    stt = OpenAISTTService(
        api_key=config.openai_api_key,
        settings=stt_settings,
    )

    # Dynamic STT vocabulary — learns repo names during the session
    stt_vocab = SttVocabulary(stt, base_prompt=base_prompt)
    stt_vocab.install()

    llm = create_llm_service(
        api_key=config.anthropic_api_key,
        orchestrator=orchestrator,
        session_token=session_token,
        conversation_id=conversation_id,
    )

    tts = OpenAITTSService(
        api_key=config.openai_api_key,
        voice=config.tts_voice,
        model="gpt-4o-mini-tts",
    )

    # Convert FunctionSchema objects to Anthropic-style tool dicts
    anthropic_tools = []
    for tool in TOOL_SCHEMAS.standard_tools:
        d = tool.to_default_dict()
        anthropic_tools.append({
            "name": d["name"],
            "description": d["description"],
            "input_schema": d.get("parameters", {"type": "object", "properties": {}}),
        })

    system_content = SYSTEM_PROMPT
    if prior_context:
        system_content = SYSTEM_PROMPT + "\n\n" + prior_context
    messages = [{"role": "system", "content": system_content}]
    context = OpenAILLMContext(messages, anthropic_tools)
    context_aggregator = llm.create_context_aggregator(context)

    keyword_interrupt = KeywordInterruptProcessor()
    user_transcript_notifier = UserTranscriptNotifier()
    acknowledgment = AcknowledgmentProcessor()
    bot_notifier = BotNotifier()
    sentence_aggregator = FlushingSentenceAggregator()

    # Message persistence (if database available)
    user_persister = None
    assistant_persister = None
    if db_pool and conversation_id:
        user_persister = MessagePersister(db_pool, conversation_id, mode="user")
        assistant_persister = MessagePersister(db_pool, conversation_id, mode="assistant")

    # Context window manager
    context_window_manager = ContextWindowManager(
        context=context,
        anthropic_api_key=config.anthropic_api_key,
    )

    pipeline_processors = [
        transport.input(),
        stt,
        keyword_interrupt,
        user_transcript_notifier,
    ]
    if user_persister:
        pipeline_processors.append(user_persister)
    pipeline_processors += [
        context_aggregator.user(),
        llm,
        acknowledgment,
        bot_notifier,
        sentence_aggregator,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ]
    if assistant_persister:
        pipeline_processors.append(assistant_persister)
    pipeline_processors.append(context_window_manager)

    pipeline = Pipeline(pipeline_processors)

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            allow_interruptions=True,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )

    @transport.event_handler("on_first_participant_joined")
    async def on_first_participant(transport, participant):
        await transport.capture_participant_audio(participant["id"])
        logger.info("Participant joined: %s", participant.get("id", "unknown"))

        # First-run greeting
        messages = context.get_messages()
        if len(messages) <= 1:  # Only system prompt
            context.add_message({
                "role": "user",
                "content": (
                    "[SYSTEM: A new user just connected. Introduce yourself briefly — "
                    "tell them your name is Jarvis and what you can help with. "
                    "Keep it under 15 seconds.]"
                ),
            })
            await task.queue_frames([LLMMessagesUpdateFrame(messages=context.get_messages(), run_llm=True)])

    @transport.event_handler("on_app_message")
    async def on_app_message(transport, message, sender):
        if message.get("type") == "text_input":
            text = message.get("text", "").strip()
            if text:
                logger.info("Text input from %s: %s", sender, text)
                # Check for stop keywords in text input too
                from server.processors.interrupt import STOP_PATTERNS, PAUSE_PATTERNS
                if STOP_PATTERNS.search(text) or PAUSE_PATTERNS.search(text):
                    logger.info("Stop/pause via text input: %s", text)
                    await task.queue_frames([InterruptionFrame()])
                    return
                context.add_message({"role": "user", "content": text})
                await task.queue_frames([
                    TextInputFrame(),
                    LLMMessagesUpdateFrame(messages=context.get_messages(), run_llm=True),
                ])

    @transport.event_handler("on_participant_left")
    async def on_participant_left(transport, participant, reason):
        logger.info("Participant left: %s", participant.get("id", "unknown"))
        await task.cancel()

    runner = PipelineRunner()
    await runner.run(task)
