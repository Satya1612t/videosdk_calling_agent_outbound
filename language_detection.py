# language_detection.py - Sarvam bulbul:v3 TTS language switching driven by
# Sarvam STT's (saaras:v3) per-utterance auto-detected language.
import logging

# Languages Sarvam bulbul:v3 can speak (docs.sarvam.ai .../models/bulbul).
# Sarvam's STT (saaras:v3) also detects Assamese, but bulbul:v3 can't speak
# it, so Assamese falls back to en-IN for voice output - see prompts.py.
SARVAM_TTS_LANGUAGES = {
    "hi-IN", "bn-IN", "ta-IN", "te-IN", "gu-IN", "kn-IN",
    "ml-IN", "mr-IN", "pa-IN", "od-IN", "en-IN",
}
DEFAULT_TTS_LANGUAGE = "en-IN"


def wrap_stt_language_detection(stt, on_language_detected) -> None:
    """Observe the language Sarvam's STT detects per utterance.

    STT.on_stt_transcript(callback) is a set-once slot - the pipeline calls it
    once during Pipeline() construction to install its own listener. We patch
    the registration method itself before that happens, so our wrapper sees
    every response's detected language, then forwards to the pipeline's real
    callback unchanged.
    """
    original_register = stt.on_stt_transcript

    def _patched_register(callback):
        async def _intercept(response):
            lang = getattr(response.data, "language", None)
            if lang and lang != "unknown":
                on_language_detected(lang)
            await callback(response)
        original_register(_intercept)

    stt.on_stt_transcript = _patched_register


def make_language_switch_callback(sarvam_tts):
    """Build the on_language_detected callback that switches sarvam_tts's
    `.language` to match the detected language, falling back to
    DEFAULT_TTS_LANGUAGE for any language bulbul:v3 can't speak.

    SarvamAITTS.synthesize() reads self.language at call time, so mutating
    the instance attribute here is enough - no pipeline restart needed.
    """
    def _on_language_detected(lang: str) -> None:
        resolved = lang if lang in SARVAM_TTS_LANGUAGES else DEFAULT_TTS_LANGUAGE
        if lang not in SARVAM_TTS_LANGUAGES:
            logging.warning(
                f"Detected language '{lang}' has no bulbul:v3 voice; "
                f"falling back to {DEFAULT_TTS_LANGUAGE} for speech output."
            )
        if resolved != sarvam_tts.language:
            logging.info(f"Switching TTS language: {sarvam_tts.language} -> {resolved} (detected {lang})")
            sarvam_tts.language = resolved

    return _on_language_detected
