"""
transcribe.py - Speech to text with Whisper on Groq.

Turns the audio of a voice note into text. It is independent of any chat
interface: an interface downloads the audio, calls `transcribe()` and then
treats the text like any typed message.
"""

import httpx

from core import config

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
TIMEOUT_SECONDS = 60

# Audio formats the transcription service accepts, by MIME type. The service reads the
# format from the file name, so callers need the right extension.
AUDIO_EXTENSIONS = {
    "audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a",
    "audio/m4a": "m4a", "audio/wav": "wav", "audio/x-wav": "wav", "audio/webm": "webm",
    "audio/flac": "flac",
}


def extension_for(mime_type: str | None) -> str:
    """File extension for a MIME type such as "audio/webm;codecs=opus" (ogg when unknown)."""
    base = (mime_type or "").split(";")[0].strip().lower()
    return AUDIO_EXTENSIONS.get(base, "ogg")


class TranscriptionError(Exception):
    """Raised when the audio could not be turned into text. The message is safe to show."""


async def transcribe(
    audio: bytes,
    filename: str = "voice.ogg",
    mime_type: str = "audio/ogg",
    client: httpx.AsyncClient | None = None,
) -> str:
    """Returns the text spoken in `audio` (empty if nothing was understood).

    Raises TranscriptionError if the service is not configured or fails.
    `client` is injectable so tests can run without calling Groq.
    """
    if not config.GROQ_API_KEY:
        raise TranscriptionError("voice notes are not configured (GROQ_API_KEY is missing in .env)")

    form = {"model": config.GROQ_STT_MODEL, "response_format": "json"}
    if config.GROQ_STT_LANGUAGE:
        form["language"] = config.GROQ_STT_LANGUAGE

    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
    try:
        response = await client.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
            data=form,
            files={"file": (filename, audio, mime_type)},
        )
    except httpx.HTTPError as error:
        raise TranscriptionError(f"could not reach the transcription service ({type(error).__name__})") from error
    finally:
        if owns_client:
            await client.aclose()

    if response.status_code == 429:
        raise TranscriptionError("the transcription service is busy or out of quota, try again in a minute")
    if response.status_code != 200:
        # The body explains the problem (bad format, file too big...). Never includes the key.
        raise TranscriptionError(f"the transcription service answered HTTP {response.status_code}: {response.text[:200]}")

    try:
        return str(response.json().get("text", "")).strip()
    except ValueError as error:
        raise TranscriptionError("the transcription service returned an unreadable answer") from error
