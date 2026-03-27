# PRD Research Notes — Jarvis (Frontier Audio)

## Company Research

### About Frontier Audio
- Chicago-based stealth startup, founded 2023 by Peter Moeckel (CEO)
- Building AI voice wearable ("ear computer") for frontline workers and warfighters
- Mission: make 100s of millions of critical frontline workers superhuman through seamless digital access
- Raised ~$5.3M from Tier 1 investors
- Paid pilots with Delta Airlines, Nucor; DoD contracts
- First hardware (EC1) production batch shipped early Q2 2025
- CEO background: R&D in sonic projection technology for special forces

### Competitive Landscape
- **ProGlove**: ActivityAI voice assistant embedded in back-of-hand MAI wearable for warehouse/logistics workers
- **aiOla**: Voice-enabled ASR for frontline workers; understands business jargon, 120+ languages, noisy environments
- **Observe.AI**: Contact center AI with ASR + NLP for frontline support teams
- **Sensory**: Embedded on-device voice AI for cars, wearables, medical, retail
- **Vocode / Pipecat**: Open-source frameworks for building voice-based LLM agents (real-time, low-latency)

### Voice AI Technology Landscape (2025-2026)
- **STT**: Whisper (large-v3-turbo via faster-whisper) delivers <0.5s latency with high accuracy
- **LLMs**: Claude, GPT-4o, Llama 3.1 for conversational intelligence; Qwen3 and GLM-4.5 emerging
- **TTS**: ChatTTS optimized for conversational; <150ms streaming latency achievable on consumer GPU
- **Frameworks**: Pipecat (voice-first, WebRTC/WebSocket, ultra-low latency), Vocode (phone/Zoom deployment)
- End-to-end pipeline: streaming ASR → quantized LLM → real-time TTS via multi-threaded streaming architecture
- 58% of enterprises pursuing "agent" capabilities as of 2025

### Key Differentiators for Frontier
- Hardware+software vertical integration (earwear form factor)
- Industrial/frontline focus vs consumer-first competitors
- Real deployment in high-stakes environments (aviation, steel manufacturing, defense)
- Voice-first UX with zero screen dependency
