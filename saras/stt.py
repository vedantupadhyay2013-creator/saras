"""
Speech-to-text: turns the recorded voice into text.

1st choice: Groq Whisper (very fast, understands Hindi + English)
2nd choice: Gemini (if Groq fails)
3rd choice: Vosk on the Pi (offline, English only), used when there's no internet
"""
import json

from . import config
from .audio import pcm_to_wav

# A hint that tells Whisper to expect Hindi/English mixed speech and to
# write Hindi in Devanagari script (not Urdu).
WHISPER_HINT = f"{config.ROBOT_NAME} से बात। Hello SARAS, गाना चलाओ, what is the time?"


class SpeechToText:
    def __init__(self, groq_client=None, gemini_client=None, vosk_model=None):
        self.groq = groq_client
        self.gemini = gemini_client
        self.vosk_model = vosk_model

    def transcribe(self, pcm):
        wav = pcm_to_wav(pcm)
        for name, fn in (("Groq", self._groq), ("Gemini", self._gemini), ("Vosk", self._vosk)):
            try:
                text = fn(wav, pcm)
            except Exception as e:
                print(f"[stt] {name} failed: {e}")
                continue
            if text is not None:
                return text.strip(), name
        return "", None

    def _groq(self, wav, pcm):
        if not self.groq:
            return None
        result = self.groq.audio.transcriptions.create(
            file=("speech.wav", wav),
            model=config.GROQ_STT_MODEL,
            prompt=WHISPER_HINT,
            temperature=0.0,
        )
        return _drop_hallucination(result.text)

    def _gemini(self, wav, pcm):
        if not self.gemini:
            return None
        from google.genai import types
        result = self.gemini.models.generate_content(
            model=config.GEMINI_MODEL,
            contents=[
                types.Part.from_bytes(data=wav, mime_type="audio/wav"),
                "Transcribe this speech exactly. It may be Hindi, English or both. "
                "Write Hindi in Devanagari script. Reply with only the transcript, "
                "or nothing if there is no speech.",
            ],
        )
        return result.text or ""

    def _vosk(self, wav, pcm):
        if not self.vosk_model:
            return None
        from vosk import KaldiRecognizer
        rec = KaldiRecognizer(self.vosk_model, config.SAMPLE_RATE)
        rec.AcceptWaveform(pcm)
        return json.loads(rec.FinalResult()).get("text", "")


# Whisper sometimes "hears" these phrases in silence or background noise.
_HALLUCINATIONS = {
    "thank you.", "thanks for watching!", "you", "bye.", ".",
    "subtitles by the amara.org community", "धन्यवाद।",
}


def _drop_hallucination(text):
    return "" if text.strip().lower() in _HALLUCINATIONS else text
