"""Workbook language names -> BCP-47 codes used by Sarvam and Pipecat.

Verified against Sarvam docs on 2026-12-08, but the docs disagree between pages for TTS
(Assamese is the one language with no TTS voice). Run `python -m marico.voice.languages`
with SARVAM_API_KEY set to probe real support before relying on a language.
"""
from __future__ import annotations

LANG_CODES: dict[str, str] = {
    "Hindi": "hi-IN", "English": "en-IN", "Tamil": "ta-IN", "Telugu": "te-IN",
    "Kannada": "kn-IN", "Malayalam": "ml-IN", "Marathi": "mr-IN", "Bengali": "bn-IN",
    "Gujarati": "gu-IN", "Odia": "od-IN", "Punjabi": "pa-IN", "Assamese": "as-IN",
}
TTS_UNSUPPORTED = frozenset({"Assamese"})   # fall back to Hindi/English voice


def code_for(language: str) -> str:
    return LANG_CODES.get(language, "hi-IN")


def language_for(code: str, default: str = "Hindi") -> str:
    for name, c in LANG_CODES.items():
        if c.lower() == code.lower():
            return name
    return default


def tts_language(language: str, fallback: str = "Hindi") -> str:
    """The language to speak in: the retailer's, unless it has no TTS voice."""
    return fallback if language in TTS_UNSUPPORTED else language
