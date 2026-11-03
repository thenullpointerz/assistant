"""
app.py - The HTTP API of the assistant, and the page that uses it.

It is an interface like the Telegram one: it only translates between HTTP and
the core (`Assistant.handle_message`, `Assistant.rate`, the calendar's undo).
Who may use it is decided here, with sessions from web/auth.py.

Endpoints (all JSON; everything except the first three needs a session):
  GET  /api/health      {"ok": true}
  GET  /api/me          {"logged_in": bool}
  POST /api/login       {"code": "..."}  -> sets the session cookie
  POST /api/logout
  POST /api/chat        form: text, voice ("1" if it will be read aloud), image (optional file)
  POST /api/transcribe  form: audio (file) -> {"text": "..."}
  POST /api/rate        {"answer_id": 3, "rating": 1 | -1}
  POST /api/undo        {"token": "..."}  -> deletes the calendar event of a card

Security, in short: sessions in HttpOnly SameSite=Strict cookies; only known Host
names are served (blocks DNS rebinding); cross-site POSTs are refused; strict
security headers; limits on login attempts and on upload sizes; errors never
echo the input or leak internals.
"""

import asyncio
import secrets
import time
from collections import OrderedDict
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core import config
from core.assistant import Assistant, AssistantBusy
from core.cards import format_calendar_card
from core.transcribe import TranscriptionError, extension_for, transcribe
from integrations.calendar import CalendarError, get_calendar
from web import auth

STATIC_DIR = Path(__file__).parent / "static"
COOKIE = "assistant_session"

MAX_TEXT_CHARS = 4000
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_BODY_BYTES = 12 * 1024 * 1024  # Anything bigger is refused before it is read.
MIN_AUDIO_BYTES = 1000  # Smaller than this cannot hold speech: it is an empty recording.
MAX_UNDO_TOKENS = 50
LOGIN_MAX_FAILURES = 10  # Wrong codes allowed per client...
LOGIN_WINDOW_SECONDS = 900  # ...within this many seconds.
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
PUBLIC_API = {"/api/health", "/api/me", "/api/login"}  # The only API paths that work without a session.

# What the browser may load and do. Everything comes from this server: no third-party scripts.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
    "form-action 'self'; object-src 'none'"
)


class LoginBody(BaseModel):
    code: str = Field(max_length=200)


class RateBody(BaseModel):
    answer_id: int
    rating: Literal[1, -1]


class UndoBody(BaseModel):
    token: str = Field(max_length=64)


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse({"error": code, "message": message, **extra}, status_code=status)


def create_app(
    assistant: Assistant,
    *,
    user_id: int,
    transcribe_fn=transcribe,
    calendar_getter=get_calendar,
    allowed_hosts: list[str] | None = None,
    session_days: int = config.WEB_SESSION_DAYS,
    secure_cookie: bool | None = None,
) -> FastAPI:
    """Builds the web application.

    `user_id` is the assistant user this web app speaks as (the same as your Telegram
    id, so your tracked products and memory are the same). Everything else is injectable
    so tests can run without Gemini, Groq or a real calendar.
    """
    # Docs pages are off: they would expose the API's shape to anyone who reaches the server.
    app = FastAPI(title="Personal assistant", docs_url=None, redoc_url=None, openapi_url=None)
    undo_tokens: OrderedDict = OrderedDict()  # token -> {"event_id", "title"} (memory only: lost on restart)
    login_failures: dict[str, list[float]] = {}
    app.state.undo = undo_tokens

    hosts = allowed_hosts if allowed_hosts is not None else [
        "localhost", "127.0.0.1", urlparse(config.WEB_PUBLIC_URL).hostname or "localhost", *config.WEB_ALLOWED_HOSTS,
    ]

    def authorized(request: Request) -> bool:
        return auth.check_session(request.cookies.get(COOKIE))

    def too_many_failures(client: str) -> bool:
        recent = [t for t in login_failures.get(client, []) if time.time() - t < LOGIN_WINDOW_SECONDS]
        login_failures[client] = recent
        return len(recent) >= LOGIN_MAX_FAILURES

    def cards_json(cards: list) -> list[dict]:
        """Cards for the page. Each gets a short single-use-ish token for its Undo button."""
        result = []
        for card in cards:
            token = secrets.token_urlsafe(9)
            undo_tokens[token] = {"event_id": card.event.id, "title": card.event.title}
            while len(undo_tokens) > MAX_UNDO_TOKENS:
                undo_tokens.popitem(last=False)  # Drop the oldest.
            result.append({"text": format_calendar_card(card), "undo_token": token, "title": card.event.title})
        return result

    # ---------- Guard: runs before every request ----------

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        early = None
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc != request.headers.get("host", ""):
                early = _error(403, "forbidden", "Cross-site requests are not allowed.")
        if early is None:
            length = request.headers.get("content-length", "")
            if length.isdigit() and int(length) > MAX_BODY_BYTES:
                early = _error(413, "too_large", "That upload is too large.")
        if early is None and path.startswith("/api/") and path not in PUBLIC_API and not authorized(request):
            early = _error(401, "unauthorized", "Sign in first.")

        response = early if early is not None else await call_next(request)
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(self), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        # Answers are private: never stored by the browser or a proxy. The page files are revalidated.
        response.headers["Cache-Control"] = "no-store" if path.startswith("/api/") else "no-cache"
        return response

    # Added last, so it runs first: unknown Host names never reach anything else.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, error: RequestValidationError):
        # The default answer repeats what the client sent; say only that it was wrong.
        return _error(422, "bad_request", "The request was not valid.")

    # ---------- Public endpoints ----------

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/me")
    async def me(request: Request):
        return {"logged_in": authorized(request)}

    @app.post("/api/login")
    async def login(request: Request, body: LoginBody):
        client = request.client.host if request.client else "unknown"
        if too_many_failures(client):
            return _error(429, "too_many_attempts", "Too many attempts. Wait a few minutes.")
        session = auth.exchange_code(body.code, days=session_days)
        if session is None:
            login_failures.setdefault(client, []).append(time.time())
            return _error(401, "invalid_code", "That link is invalid, already used or expired.")
        login_failures.pop(client, None)
        response = JSONResponse({"ok": True})
        response.set_cookie(
            COOKIE, session, max_age=session_days * 86400, path="/", httponly=True, samesite="strict",
            secure=(request.url.scheme == "https") if secure_cookie is None else secure_cookie,
        )
        return response

    @app.post("/api/logout")
    async def logout(request: Request):
        auth.end_session(request.cookies.get(COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/")
        return response

    # ---------- Endpoints that need a session ----------

    @app.post("/api/chat")
    async def chat(
        text: str = Form(""),
        voice: str = Form("0"),
        image: UploadFile | None = File(None),
    ):
        text = text.strip()
        if len(text) > MAX_TEXT_CHARS:
            return _error(413, "too_long", f"Messages can have at most {MAX_TEXT_CHARS} characters.")
        image_bytes, image_mime = None, "image/jpeg"
        if image is not None and image.filename:
            if (image.content_type or "") not in IMAGE_TYPES:
                return _error(415, "unsupported_image", "Use a JPEG, PNG, WebP or HEIC photo.")
            image_bytes = await image.read(MAX_IMAGE_BYTES + 1)
            if len(image_bytes) > MAX_IMAGE_BYTES:
                return _error(413, "too_large", "That photo is too large.")
            image_mime = image.content_type
        if not text and not image_bytes:
            return _error(400, "empty", "Write something or attach a photo.")
        try:
            reply = await assistant.handle_message(user_id, text, image_bytes, image_mime, voice=(voice == "1"))
        except AssistantBusy as busy:
            return _error(503, "busy", "Gemini is overloaded right now. Try again in a minute.",
                          cards=cards_json(busy.cards))
        except Exception as error:  # noqa: BLE001 - the client gets a generic message, the console the details.
            print(f"[web] chat failed: {error!r}")
            return _error(500, "internal", "Something went wrong.")
        return {"text": reply.text, "answer_id": reply.answer_id, "cards": cards_json(reply.cards)}

    @app.post("/api/transcribe")
    async def transcribe_audio(audio: UploadFile = File(...)):
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            return _error(413, "too_large", "That recording is too large.")
        if len(data) < MIN_AUDIO_BYTES:
            return {"text": ""}  # An accidental tap: nothing was said.
        mime = (audio.content_type or "audio/webm").split(";")[0].strip().lower()
        try:
            text = await transcribe_fn(data, "voice." + extension_for(mime), mime)
        except TranscriptionError as error:
            return _error(502, "transcription_failed", f"I could not understand the audio: {error}.")
        return {"text": text}

    @app.post("/api/rate")
    async def rate(body: RateBody):
        return {"outcome": assistant.rate(user_id, body.answer_id, body.rating)}

    @app.post("/api/undo")
    async def undo(body: UndoBody):
        item = undo_tokens.get(body.token)
        if item is None:
            return _error(404, "unknown", "I no longer have that event in memory: delete it from your calendar app.")
        try:
            # The calendar call blocks: run it in a worker thread so the server stays responsive.
            await asyncio.to_thread(calendar_getter().delete_event, item["event_id"])
        except CalendarError as error:
            return _error(502, "calendar", f"I could not delete it: {error}")
        undo_tokens.pop(body.token, None)
        return {"ok": True, "title": item["title"]}

    # ---------- The page itself ----------

    def page(name: str, media_type: str | None = None, **headers) -> FileResponse:
        return FileResponse(STATIC_DIR / name, media_type=media_type, headers=headers)

    @app.get("/")
    async def index():
        return page("index.html")

    @app.get("/login")
    async def login_page():
        # The same page: it reads ?code= and shows a button. Merely opening the link (or a chat app
        # previewing it) never uses the code up; only pressing the button does.
        return page("index.html")

    @app.get("/manifest.webmanifest")
    async def manifest():
        return page("manifest.webmanifest", "application/manifest+json")

    @app.get("/sw.js")
    async def service_worker():
        return page("sw.js", "text/javascript", **{"Service-Worker-Allowed": "/"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
