"""test_transcribe.py - Tests the speech-to-text client with a fake Groq (offline, no API requests)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import sys

import httpx

from core import config
from core.transcribe import GROQ_URL, TranscriptionError, extension_for, transcribe

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def check(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


# Fixed settings, whatever the real .env says.
config.GROQ_API_KEY = "test-key-123"
config.GROQ_STT_MODEL = "whisper-test-model"
config.GROQ_STT_LANGUAGE = ""

requests = []


def answer_with(status=200, **response_args):
    """Builds a fake Groq that records every request it receives."""

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, **response_args)

    return handler


async def call(handler, audio=b"AUDIO-BYTES", filename="voice.ogg", mime="audio/ogg"):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await transcribe(audio, filename, mime, client=client)


def failure_of(handler, **kwargs) -> TranscriptionError | None:
    try:
        asyncio.run(call(handler, **kwargs))
    except TranscriptionError as error:
        return error
    return None


# ---------- A normal transcription ----------

text = asyncio.run(call(answer_with(json={"text": "  hola mundo  "})))
request = requests[-1]
body = request.content

check("the text is returned without surrounding spaces", text == "hola mundo")
check("it calls the Groq transcription endpoint", str(request.url) == GROQ_URL and request.method == "POST")
check("it authenticates with the API key", request.headers["authorization"] == "Bearer test-key-123")
check("it asks for the configured model", b'name="model"' in body and b"whisper-test-model" in body)
check("it sends the audio as a file with its name and type",
      b'name="file"; filename="voice.ogg"' in body and b"audio/ogg" in body and b"AUDIO-BYTES" in body)
check("no language is forced by default", b'name="language"' not in body)

config.GROQ_STT_LANGUAGE = "es"
asyncio.run(call(answer_with(json={"text": "x"})))
check("a configured language hint is sent", b'name="language"' in requests[-1].content and b"\r\n\r\nes\r\n" in requests[-1].content)
config.GROQ_STT_LANGUAGE = ""

asyncio.run(call(answer_with(json={"text": "x"}), audio=b"MP3", filename="voice.mp3", mime="audio/mpeg"))
check("other audio formats keep their name and type", b'filename="voice.mp3"' in requests[-1].content and b"audio/mpeg" in requests[-1].content)

check("an answer without text gives an empty string", asyncio.run(call(answer_with(json={}))) == "")

# ---------- Failures ----------

config.GROQ_API_KEY = ""
before = len(requests)
error = failure_of(answer_with(json={"text": "x"}))
check("a missing API key is reported clearly", error is not None and "GROQ_API_KEY" in str(error))
check("and no request is made without a key", len(requests) == before)
config.GROQ_API_KEY = "test-key-123"

error = failure_of(answer_with(429, text="rate limited"))
check("quota / rate limit gives a friendly message", error is not None and "busy or out of quota" in str(error))

error = failure_of(answer_with(400, text='{"error": "file too large"}'))
check("other HTTP errors include the status and the reason", error is not None and "HTTP 400" in str(error) and "file too large" in str(error))
check("error messages never contain the API key", "test-key-123" not in str(error))


def broken_network(request):
    raise httpx.ConnectError("no route", request=request)


error = failure_of(broken_network)
check("a network failure is reported without raw details", error is not None and "could not reach" in str(error) and "ConnectError" in str(error))

error = failure_of(answer_with(200, text="this is not json"))
check("an unreadable answer is reported", error is not None and "unreadable" in str(error))

# ---------- File extension from the MIME type ----------

check("webm with codec details", extension_for("audio/webm;codecs=opus") == "webm")
check("mp4 from Safari becomes m4a", extension_for("audio/mp4") == "m4a")
check("telegram's ogg", extension_for("audio/ogg") == "ogg")
check("case and spaces do not matter", extension_for(" Audio/WEBM ; codecs=opus") == "webm")
check("unknown or missing types default to ogg", extension_for("application/x-nothing") == "ogg" and extension_for(None) == "ogg" and extension_for("") == "ogg")

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All transcription checks passed.")
