"""Speech-to-text and text-to-speech providers, chosen in .env.

Phase 0 compares providers on the same calls, so each one is a setting:

    STT_PROVIDER=soniox | azure | elevenlabs
    TTS_PROVIDER=soniox | azure | elevenlabs
    LLM_PROVIDER=anthropic | openai

Imports happen inside each builder, so only the providers you use need their
packages and keys.
"""

from __future__ import annotations

import os

from pipecat.transcriptions.language import Language

from .listings import LISTINGS

# Words the speech-to-text should expect on calls to this office: areas, buildings, references.
VOCABULARY = sorted(
    {l.area for l in LISTINGS}
    | {l.building for l in LISTINGS}
    | {l.ref for l in LISTINGS}
    | {"JVC", "Bayut", "Property Finder", "Ejari", "Emirates ID", "dirham", "AED"}
)


def stt_provider() -> str:
    return os.getenv("STT_PROVIDER", "soniox").lower()


def tts_provider() -> str:
    return os.getenv("TTS_PROVIDER", "soniox").lower()


def llm_provider() -> str:
    return os.getenv("LLM_PROVIDER", "anthropic").lower()


def llm_model() -> str:
    if llm_provider() == "openai":
        return os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    return os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")


def build_llm():
    """The model that runs the conversation. Claude by default."""
    name = llm_provider()
    if name == "anthropic":
        from pipecat.services.anthropic.llm import AnthropicLLMService

        # Low effort keeps replies quick on a phone call; prompt caching saves the system prompt per turn.
        return AnthropicLLMService(
            api_key=os.environ["ANTHROPIC_API_KEY"],
            settings=AnthropicLLMService.Settings(
                model=llm_model(),
                effort=os.getenv("ANTHROPIC_EFFORT", "low"),
                enable_prompt_caching=True,
            ),
        )
    if name == "openai":
        from pipecat.services.openai.llm import OpenAILLMService

        return OpenAILLMService(
            api_key=os.environ["OPENAI_API_KEY"],
            settings=OpenAILLMService.Settings(model=llm_model(), temperature=0.4),
        )
    raise ValueError(f"Unknown LLM_PROVIDER {name!r}: use anthropic or openai")


def build_stt():
    name = stt_provider()
    if name == "soniox":
        from pipecat.services.soniox.stt import SonioxContextObject, SonioxSTTService

        return SonioxSTTService(
            api_key=os.environ["SONIOX_API_KEY"],
            settings=SonioxSTTService.Settings(
                language_hints=[Language.AR, Language.EN],
                context=SonioxContextObject(
                    general=[{"key": "domain", "value": "Real estate office in Dubai"}],
                    terms=VOCABULARY,
                ),
            ),
        )
    if name == "azure":
        from pipecat.services.azure.stt import AzureSTTService

        # Azure takes one locale per stream; ar-AE also recognizes the English words callers mix in,
        # but an English-only caller is better served with en-US. Test both.
        return AzureSTTService(
            api_key=os.environ["AZURE_SPEECH_KEY"],
            region=os.getenv("AZURE_SPEECH_REGION", "uaenorth"),
            settings=AzureSTTService.Settings(
                language=Language(os.getenv("AZURE_STT_LANGUAGE", "ar-AE")), profanity="raw"
            ),
        )
    if name == "elevenlabs":
        from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService

        return ElevenLabsRealtimeSTTService(
            api_key=os.environ["ELEVENLABS_API_KEY"],
            settings=ElevenLabsRealtimeSTTService.Settings(
                language=Language.AR, secondary_languages=["en"], keyterms=VOCABULARY
            ),
        )
    raise ValueError(f"Unknown STT_PROVIDER {name!r}: use soniox, azure or elevenlabs")


def build_tts():
    name = tts_provider()
    if name == "soniox":
        from pipecat.services.soniox.tts import SonioxTTSService

        settings = {"language": Language.AR}
        if os.getenv("SONIOX_VOICE"):
            settings["voice"] = os.environ["SONIOX_VOICE"]
        return SonioxTTSService(api_key=os.environ["SONIOX_API_KEY"], settings=SonioxTTSService.Settings(**settings))
    if name == "azure":
        from pipecat.services.azure.tts import AzureTTSService

        return AzureTTSService(
            api_key=os.environ["AZURE_SPEECH_KEY"],
            region=os.getenv("AZURE_SPEECH_REGION", "uaenorth"),
            settings=AzureTTSService.Settings(
                voice=os.getenv("AZURE_TTS_VOICE", "ar-AE-FatimaNeural"), language="ar-AE"
            ),
        )
    if name == "elevenlabs":
        from pipecat.services.elevenlabs.tts import ElevenLabsTTSService

        voice = os.getenv("ELEVENLABS_VOICE_ID")
        if not voice:
            raise ValueError("Set ELEVENLABS_VOICE_ID to an Arabic voice from your ElevenLabs voice library.")
        return ElevenLabsTTSService(
            api_key=os.environ["ELEVENLABS_API_KEY"],
            settings=ElevenLabsTTSService.Settings(
                voice=voice, model=os.getenv("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5")
            ),
        )
    raise ValueError(f"Unknown TTS_PROVIDER {name!r}: use soniox, azure or elevenlabs")
