"""test_web_api.py - Tests the web API with a fake assistant, transcription and calendar (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from core.assistant import RATE_RECORDED, AssistantBusy, Reply
from core.cards import CalendarCard, format_calendar_card
from core.transcribe import TranscriptionError
from integrations.calendar import CalendarError
from integrations.calendar.base import CalendarEvent
from web import app as web_app
from web import auth
from web.app import COOKIE, create_app

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway sign-in database so real sessions are never touched.
auth.DB_PATH = Path("memory") / "test_web_api.db"
auth.DB_PATH.unlink(missing_ok=True)

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


USER_ID = 42
HOSTS = ["testserver", "localhost"]


# ---------- Fakes ----------

class FakeAssistant:
    def __init__(self):
        self.calls, self.ratings = [], []
        self.busy = self.crash = False
        self.cards = []

    async def handle_message(self, user_id, text="", image=None, image_mime="image/jpeg", voice=False):
        self.calls.append({"user_id": user_id, "text": text, "image": image, "image_mime": image_mime, "voice": voice})
        if self.crash:
            raise RuntimeError("SECRET INTERNAL DETAIL")
        if self.busy:
            raise AssistantBusy("down", self.cards)
        return Reply(text=f"echo: {text}", answer_id=len(self.calls), cards=self.cards)

    def rate(self, user_id, answer_id, rating):
        self.ratings.append((user_id, answer_id, rating))
        return RATE_RECORDED


class FakeCalendar:
    def __init__(self):
        self.deleted, self.fail_with = [], None

    def delete_event(self, event_id):
        if self.fail_with:
            raise CalendarError(self.fail_with)
        self.deleted.append(event_id)


transcribed, transcription = [], {"fail": False}


async def fake_transcribe(data, filename, mime):
    transcribed.append((len(data), filename, mime))
    if transcription["fail"]:
        raise TranscriptionError("the service is busy")
    return "hola mundo"


assistant, calendar = FakeAssistant(), FakeCalendar()


def make_app():
    return create_app(assistant, user_id=USER_ID, transcribe_fn=fake_transcribe,
                      calendar_getter=lambda: calendar, allowed_hosts=HOSTS)


app = make_app()
client = TestClient(app)


def sign_in(test_client) -> str:
    """Signs a test client in. Returns the session cookie value."""
    response = test_client.post("/api/login", json={"code": auth.create_login_code()})
    assert response.status_code == 200, response.text
    return test_client.cookies.get(COOKIE)


event = CalendarEvent("evt-1@google.com", "Dentist", datetime(2026, 11, 27, 13, tzinfo=timezone.utc),
                      datetime(2026, 11, 27, 15, tzinfo=timezone.utc), reminders_minutes=[4320])

# ---------- Public things ----------

expect("health works without signing in", client.get("/api/health").json() == {"ok": True})
expect("me says 'not logged in' without a session", client.get("/api/me").json() == {"logged_in": False})
expect("the API documentation pages are switched off",
       all(client.get(path).status_code == 404 for path in ("/docs", "/redoc", "/openapi.json")))

index = client.get("/")
expect("the page is served", index.status_code == 200 and "text/html" in index.headers["content-type"]
       and "/manifest.webmanifest" in index.text and "/static/app.js" in index.text)
expect("/login serves the same page (it reads ?code= itself)", client.get("/login?code=abc").text == index.text)
expect("the page has no inline scripts and no inline styles (the policy forbids them)",
       not re.search(r"<script(?![^>]*\bsrc=)", index.text) and " style=" not in index.text)

manifest = client.get("/manifest.webmanifest")
manifest_json = manifest.json()
expect("the manifest is valid and installable",
       "manifest+json" in manifest.headers["content-type"] and manifest_json["display"] == "standalone"
       and manifest_json["start_url"] == "/" and len(manifest_json["icons"]) >= 3)
sizes = {icon["sizes"] for icon in manifest_json["icons"]}
expect("it has the 192 and 512 icons Chrome requires", {"192x192", "512x512"} <= sizes)
expect("every icon in the manifest exists and is a PNG",
       all(client.get(icon["src"]).content[:8] == b"\x89PNG\r\n\x1a\n" for icon in manifest_json["icons"]))

worker = client.get("/sw.js")
expect("the service worker is served from the root with its scope header",
       worker.status_code == 200 and "javascript" in worker.headers["content-type"] and worker.headers["service-worker-allowed"] == "/")
expect("the service worker never caches the API or links with a code",
       '"/api/"' in worker.text and 'url.search !== ""' in worker.text)
expect("the page's files are all there", all(client.get(f"/static/{name}").status_code == 200 for name in ("app.js", "helpers.js", "style.css")))
expect("a missing file is a plain 404", client.get("/static/nope.js").status_code == 404)

# ---------- Security headers ----------

for path in ("/", "/api/health"):
    headers = client.get(path).headers
    policy = headers["content-security-policy"]
    expect(f"{path}: the policy allows only this server's scripts and forbids framing",
           "script-src 'self'" in policy and "frame-ancestors 'none'" in policy and "object-src 'none'" in policy)
    expect(f"{path}: nosniff, no referrer and microphone limited to this site",
           headers["x-content-type-options"] == "nosniff" and headers["referrer-policy"] == "no-referrer"
           and "microphone=(self)" in headers["permissions-policy"])
expect("API answers are never stored by the browser", client.get("/api/health").headers["cache-control"] == "no-store")
expect("page files are revalidated every time", client.get("/").headers["cache-control"] == "no-cache")

# ---------- Protected endpoints need a session ----------

for method, path, kwargs in (
    ("post", "/api/chat", {"data": {"text": "hi"}}),
    ("post", "/api/transcribe", {"files": {"audio": ("a.webm", b"x" * 2000, "audio/webm")}}),
    ("post", "/api/rate", {"json": {"answer_id": 1, "rating": 1}}),
    ("post", "/api/undo", {"json": {"token": "abc"}}),
    ("post", "/api/logout-not-a-route", {}),
):
    response = getattr(client, method)(path, **kwargs)
    if path.endswith("not-a-route"):
        continue
    expect(f"{path} without a session is refused with 401", response.status_code == 401 and response.json()["error"] == "unauthorized")
expect("nothing reached the assistant without a session", assistant.calls == [])
expect("an unknown API path without a session is also 401, not a hint about what exists",
       client.get("/api/whatever").status_code == 401)

# ---------- Signing in ----------

expect("a wrong code is refused", client.post("/api/login", json={"code": "nonsense"}).status_code == 401)
expect("a code that is far too long is refused and not echoed back",
       (lambda r: r.status_code == 422 and "A" * 50 not in r.text)(client.post("/api/login", json={"code": "A" * 300})))
expect("a missing code is refused", client.post("/api/login", json={}).status_code == 422)
expect("a body that is not JSON is refused", client.post("/api/login", content=b"not json", headers={"content-type": "application/json"}).status_code == 422)

code = auth.create_login_code()
opened = client.get(f"/login?code={code}")
expect("merely opening the link does NOT use the code up", opened.status_code == 200 and auth.create_login_code() != code)
first = client.post("/api/login", json={"code": code})
expect("pressing the button signs in", first.status_code == 200 and first.json() == {"ok": True})
cookie_header = first.headers["set-cookie"].lower()
expect("the session cookie is HttpOnly, SameSite=Strict, site-wide, 30 days, and not Secure on plain http",
       "httponly" in cookie_header and "samesite=strict" in cookie_header and "path=/" in cookie_header
       and "max-age=2592000" in cookie_header and "secure" not in cookie_header.replace("samesite", ""))
expect("the code works only once", TestClient(app).post("/api/login", json={"code": code}).status_code == 401)
session_cookie = client.cookies.get(COOKIE)
expect("the cookie holds a long random session", session_cookie is not None and len(session_cookie) >= 40)
expect("me now says logged in", client.get("/api/me").json() == {"logged_in": True})

https_client = TestClient(app, base_url="https://testserver")
https_login = https_client.post("/api/login", json={"code": auth.create_login_code()})
expect("over https the cookie is also marked Secure", "secure" in https_login.headers["set-cookie"].lower().replace("samesite", ""))

# ---------- Where requests may come from ----------

expect("a request for an unknown host name is refused (DNS rebinding)",
       client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400)
expect("a known host name is fine", client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200)
expect("a cross-site POST is refused",
       client.post("/api/chat", data={"text": "hi"}, headers={"Origin": "https://evil.example"}).status_code == 403)
expect("a same-site POST carries on", client.post("/api/chat", data={"text": "hi"}, headers={"Origin": "http://testserver"}).status_code == 200)
expect("an oversized upload is refused before it is read",
       client.post("/api/chat", content=b"x", headers={"Content-Length": "20000000", "Content-Type": "application/octet-stream"}).status_code == 413)
expect("the wrong HTTP method is a plain 405", client.get("/api/chat").status_code == 405)

# ---------- Chat ----------

assistant.calls.clear()
answer = client.post("/api/chat", data={"text": "  hello there  "}).json()
expect("a message gets the assistant's answer", answer["text"] == "echo: hello there" and answer["answer_id"] == 1 and answer["cards"] == [])
expect("the assistant receives the user id, the trimmed text and no image",
       assistant.calls[-1] == {"user_id": USER_ID, "text": "hello there", "image": None, "image_mime": "image/jpeg", "voice": False})

client.post("/api/chat", data={"text": "spoken", "voice": "1"})
expect("the voice flag reaches the assistant", assistant.calls[-1]["voice"] is True)
client.post("/api/chat", data={"text": "typed", "voice": "0"})
expect("and is off for typed messages", assistant.calls[-1]["voice"] is False)

expect("an empty message is refused", client.post("/api/chat", data={"text": "   "}).status_code == 400)
expect("a message over the limit is refused", client.post("/api/chat", data={"text": "x" * 4001}).status_code == 413)

client.post("/api/chat", data={"text": "what is this?"}, files={"image": ("p.jpg", b"JPEGBYTES", "image/jpeg")})
expect("a photo reaches the assistant with its type",
       assistant.calls[-1]["image"] == b"JPEGBYTES" and assistant.calls[-1]["image_mime"] == "image/jpeg")
only_photo = client.post("/api/chat", data={"text": ""}, files={"image": ("p.png", b"PNG", "image/png")})
expect("a photo alone (no text) is enough", only_photo.status_code == 200 and assistant.calls[-1]["image_mime"] == "image/png")
expect("a gif or a text file is refused as a photo",
       client.post("/api/chat", data={"text": "x"}, files={"image": ("a.gif", b"G", "image/gif")}).status_code == 415
       and client.post("/api/chat", data={"text": "x"}, files={"image": ("a.txt", b"t", "text/plain")}).status_code == 415)
too_big = client.post("/api/chat", data={"text": "x"}, files={"image": ("big.jpg", b"0" * (10 * 1024 * 1024 + 1), "image/jpeg")})
expect("a photo over 10 MB is refused", too_big.status_code == 413)

assistant.cards = [CalendarCard(event)]
with_card = client.post("/api/chat", data={"text": "add the dentist"}).json()
card = with_card["cards"][0]
expect("an event card comes with its text, title and an undo token",
       card["text"] == format_calendar_card(assistant.cards[0]) and card["title"] == "Dentist" and len(card["undo_token"]) >= 8)
expect("the token is linked to the event on the server only",
       app.state.undo[card["undo_token"]] == {"event_id": "evt-1@google.com", "title": "Dentist"} and "evt-1" not in json.dumps(with_card))

assistant.busy = True
busy = client.post("/api/chat", data={"text": "x"})
expect("when Gemini is down: 503, a message, and any card already created",
       busy.status_code == 503 and busy.json()["error"] == "busy" and len(busy.json()["cards"]) == 1)
assistant.busy = False
assistant.crash = True
crashed = client.post("/api/chat", data={"text": "x"})
expect("an unexpected failure is a plain 500 with no details", crashed.status_code == 500 and crashed.json()["error"] == "internal"
       and "SECRET" not in crashed.text and "Traceback" not in crashed.text)
assistant.crash = False
assistant.cards = []

# ---------- Voice: transcription ----------

transcribed.clear()
heard = client.post("/api/transcribe", files={"audio": ("rec.webm", b"x" * 5000, "audio/webm;codecs=opus")})
expect("a recording is transcribed", heard.status_code == 200 and heard.json() == {"text": "hola mundo"})
expect("the format comes from the browser's type, without its codec details", transcribed[-1] == (5000, "voice.webm", "audio/webm"))
client.post("/api/transcribe", files={"audio": ("rec.m4a", b"x" * 5000, "audio/mp4")})
expect("Safari's mp4 recordings keep their format", transcribed[-1] == (5000, "voice.m4a", "audio/mp4"))
before = len(transcribed)
tiny = client.post("/api/transcribe", files={"audio": ("rec.webm", b"x" * 500, "audio/webm")})
expect("a tiny recording (an accidental tap) is empty and costs no request", tiny.json() == {"text": ""} and len(transcribed) == before)
expect("a recording over 10 MB is refused",
       client.post("/api/transcribe", files={"audio": ("rec.webm", b"x" * (10 * 1024 * 1024 + 1), "audio/webm")}).status_code == 413)
transcription["fail"] = True
failed = client.post("/api/transcribe", files={"audio": ("rec.webm", b"x" * 5000, "audio/webm")})
expect("a transcription failure is explained", failed.status_code == 502
       and failed.json()["message"] == "I could not understand the audio: the service is busy.")
transcription["fail"] = False
expect("a request without a file is refused", client.post("/api/transcribe").status_code == 422)

# ---------- Ratings ----------

expect("a thumbs-up is passed on", client.post("/api/rate", json={"answer_id": 3, "rating": 1}).json() == {"outcome": RATE_RECORDED}
       and assistant.ratings[-1] == (USER_ID, 3, 1))
client.post("/api/rate", json={"answer_id": 4, "rating": -1})
expect("a thumbs-down too", assistant.ratings[-1] == (USER_ID, 4, -1))
for bad in ({"answer_id": 1, "rating": 5}, {"answer_id": "x", "rating": 1}, {"rating": 1}, {"answer_id": 1}):
    response = client.post("/api/rate", json=bad)
    expect(f"an invalid rating {bad} is refused without echoing it", response.status_code == 422 and "answer_id" not in response.text.replace("The request was not valid.", ""))

# ---------- Undo ----------

assistant.cards = [CalendarCard(event)]
token = client.post("/api/chat", data={"text": "add"}).json()["cards"][0]["undo_token"]
assistant.cards = []
calendar.fail_with = "refused: that event was not created by the assistant"
refused = client.post("/api/undo", json={"token": token})
expect("a calendar refusal is explained and the card stays undoable",
       refused.status_code == 502 and "I could not delete it: refused" in refused.json()["message"] and token in app.state.undo)
calendar.fail_with = None
undone = client.post("/api/undo", json={"token": token})
expect("Undo deletes that event and says which one", undone.json() == {"ok": True, "title": "Dentist"} and calendar.deleted == ["evt-1@google.com"])
expect("a token works only once", client.post("/api/undo", json={"token": token}).status_code == 404 and calendar.deleted == ["evt-1@google.com"])
expect("an unknown token is a clear 404", client.post("/api/undo", json={"token": "nope"}).status_code == 404)
expect("an oversized token is refused", client.post("/api/undo", json={"token": "x" * 65}).status_code == 422)

assistant.cards = [CalendarCard(event)]
for _ in range(web_app.MAX_UNDO_TOKENS + 10):
    client.post("/api/chat", data={"text": "add"})
assistant.cards = []
expect("only the most recent cards keep a working Undo token", len(app.state.undo) == web_app.MAX_UNDO_TOKENS)

# ---------- Signing out ----------

old_cookie = client.cookies.get(COOKIE)
out = client.post("/api/logout")
expect("signing out answers ok and clears the cookie", out.json() == {"ok": True} and client.cookies.get(COOKIE) is None)
client.cookies.set(COOKIE, old_cookie)
expect("the old session no longer works after signing out", client.get("/api/me").json() == {"logged_in": False}
       and client.post("/api/chat", data={"text": "x"}).status_code == 401)

# ---------- Guessing codes is slowed down ----------

guesser = TestClient(make_app())  # A fresh app, so the counter starts at zero.
statuses = [guesser.post("/api/login", json={"code": f"wrong-{n}"}).status_code for n in range(web_app.LOGIN_MAX_FAILURES + 1)]
expect("after 10 wrong codes the 11th attempt is blocked", statuses[:10] == [401] * 10 and statuses[10] == 429)
real_code = auth.create_login_code()
expect("and even the right code is refused while blocked", guesser.post("/api/login", json={"code": real_code}).status_code == 429)
expect("the block is per client: another app instance is not affected", TestClient(make_app()).post("/api/login", json={"code": real_code}).status_code == 200)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All web API checks passed.")
