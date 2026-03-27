"""Pipecat pipeline construction for Jarvis voice assistant."""

import logging
import uuid

from pipecat.audio.vad.silero import SileroVADAnalyzer, VADParams
from pipecat.frames.frames import LLMMessagesFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from pipecat.services.openai.stt import OpenAISTTService
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.transports.daily.transport import DailyParams, DailyTransport

from server.config import Config
from server.orchestrator.orchestrator import Orchestrator
from server.processors.llm import SYSTEM_PROMPT, TOOL_SCHEMAS, create_llm_service

logger = logging.getLogger("jarvis.pipeline")


async def create_and_run_pipeline(
    room_url: str,
    token: str,
    config: Config,
    orchestrator: Orchestrator,
    session_token: str,
    conversation_id: str | None = None,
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

    stt = OpenAISTTService(
        api_key=config.openai_api_key,
        settings=OpenAISTTService.Settings(
            model="gpt-4o-transcribe",
            language="en",
        ),
    )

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

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    context = OpenAILLMContext(messages, TOOL_SCHEMAS.standard_tools)
    context_aggregator = llm.create_context_aggregator(context)

    pipeline = Pipeline([
        transport.input(),
        stt,
        context_aggregator.user(),
        llm,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ])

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
        await transport.capture_participant_transcription(participant["id"])
        logger.info("Participant joined: %s", participant.get("id", "unknown"))

        # First-run greeting
        messages = context.get_messages()
        if len(messages) <= 1:  # Only system prompt
            context.add_message({
                "role": "user",
                "content": "[SYSTEM: A new user just connected. Introduce yourself briefly — tell them your name is Jarvis and what you can help with. Keep it under 15 seconds.]",
            })
            await task.queue_frames([LLMMessagesFrame(context.get_messages())])

    @transport.event_handler("on_participant_left")
    async def on_participant_left(transport, participant, reason):
        logger.info("Participant left: %s", participant.get("id", "unknown"))
        await task.cancel()

    runner = PipelineRunner()
    await runner.run(task)
