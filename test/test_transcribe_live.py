"""
test_transcribe_live.py - Transcribes real audio with the REAL Groq API (1 request).

Usage: python test/test_transcribe_live.py                 (speaks a test phrase with Windows' voice)
       python test/test_transcribe_live.py path/to/audio    (transcribes your own file: .ogg .mp3 .wav .m4a ...)
"""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from core import config  # noqa: E402
from core.transcribe import TranscriptionError, transcribe  # noqa: E402

PHRASE = "Hello, this is a test of the voice transcription. The weather in Mexico City is nice today."
MIME_BY_EXTENSION = {
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".mp3": "audio/mpeg",
    ".wav": "audio/wav", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".webm": "audio/webm", ".flac": "audio/flac",
}


def speak_to_wav(path: Path) -> None:
    """Uses Windows' built-in speech synthesis to create a WAV file."""
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{path}'); $s.Speak('{PHRASE}'); $s.Dispose()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True)


if len(sys.argv) > 1:
    audio_path = Path(sys.argv[1])
else:
    audio_path = Path("memory") / "test_voice.wav"
    audio_path.parent.mkdir(exist_ok=True)
    speak_to_wav(audio_path)
    print(f"Spoken phrase: {PHRASE}")

audio = audio_path.read_bytes()
mime = MIME_BY_EXTENSION.get(audio_path.suffix.lower(), "audio/ogg")
print(f"Audio: {audio_path.name} ({len(audio) / 1024:.0f} KB, {mime}) | model: {config.GROQ_STT_MODEL}")

try:
    text = asyncio.run(transcribe(audio, audio_path.name, mime))
except TranscriptionError as error:
    print(f"FAILED: {error}")
    sys.exit(1)

print(f"Transcribed:   {text!r}")
