"""
assistant.py - The assistant's brain, independent of any chat interface.

An interface (Telegram today, maybe a web app tomorrow) only has to:
  1. call `Assistant.handle_message(user_id, text, image)` for every user message,
  2. show the returned `Reply`,
  3. call `Assistant.rate(user_id, answer_id, rating)` when the user presses 👍/👎.

Who is allowed to talk to the assistant is decided by the interface, not here.
"""

from collections import OrderedDict
from dataclasses import dataclass, field

from google.genai import types

import memory
from core import llm, localize
from core.cards import start_collecting
from core.prompts import build_system_prompt
from tools.calendar_tools import create_calendar_event, list_calendar_events
from tools.learning import remember, save_lesson, save_recipe
from tools.prices import (
    current_user_id,
    get_product_price,
    list_products_on_page,
    list_tracked_products,
    search_product_pages,
    stop_tracking,
    track_product,
)
from tools.read_webpage import read_webpage
from tools.gym import (
    get_gym_history,
    get_gym_progress,
    list_gym_exercises,
    log_workout,
    rename_gym_exercise,
)
from tools.location import set_my_city
from tools.weather import get_weather
from tools.web_search import search_web

MAX_HISTORY = 20  # Keep only the last 20 entries of each conversation to limit tokens.
MAX_TRACKED_ANSWERS = 50  # How many recent answers per user can still be rated.
MAX_TOOL_CALLS = 10  # At most this many tool calls per user message.
MAX_RECENT_USER_TEXTS = 4  # How many of the user's own messages the tools can check dates against.

# Tools Gemini is allowed to call. Add a new capability here.
TOOLS = [
    remember, search_web, get_weather, read_webpage,
    search_product_pages, list_products_on_page,
    get_product_price, track_product, list_tracked_products, stop_tracking,
    save_recipe, save_lesson,
    list_calendar_events, create_calendar_event,
    set_my_city,
    log_workout, get_gym_history, get_gym_progress, list_gym_exercises, rename_gym_exercise,
]

# Outcomes of Assistant.rate().
RATE_RECORDED = "recorded"  # A 👍 was saved.
RATE_NEEDS_CORRECTION = "needs_correction"  # A 👎 was saved: ask the user what was wrong.
RATE_UNKNOWN = "unknown_answer"  # That answer is no longer known (e.g. after a restart).


class AssistantBusy(Exception):
    """Raised when every Gemini model failed to answer.

    `cards` holds anything a tool already did before the failure (for example an
    event that was created), so the interface can still show it to the user.
    """

    def __init__(self, message: str = "", cards: list | None = None):
        super().__init__(message)
        self.cards = cards or []


@dataclass
class Reply:
    """What the assistant answers to one message."""

    text: str
    answer_id: int  # Pass it to Assistant.rate() when the user rates this answer.
    cards: list = field(default_factory=list)  # Extra things to show (see core/cards.py).


@dataclass
class Session:
    """Conversation state of one user. It lives in RAM and is lost on restart."""

    # Recent messages (short-term memory). Long-term memory is the database.
    history: list[types.Content] = field(default_factory=list)
    # Set after a 👎: the next message from the user is the correction.
    pending_correction: dict | None = None
    # Recent answers, so they can be rated later: answer_id -> {"question", "answer"}.
    answers: OrderedDict = field(default_factory=OrderedDict)
    next_answer_id: int = 1
    # The user's own last messages, as they wrote or said them (newest first).
    recent_user_texts: list = field(default_factory=list)


class Assistant:
    def __init__(self, generate=llm.generate):
        # `generate` is injectable so tests can run without calling Gemini.
        self._generate = generate
        self._sessions: dict[int, Session] = {}

    def _session(self, user_id: int) -> Session:
        return self._sessions.setdefault(user_id, Session())

    async def handle_message(
        self,
        user_id: int,
        text: str = "",
        image: bytes | None = None,
        image_mime: str = "image/jpeg",
        voice: bool = False,
    ) -> Reply:
        """Answers one user message (with an optional photo).

        `voice` says the answer will be read aloud, so it is worded for speaking.
        Raises AssistantBusy if every Gemini model fails.
        """
        current_user_id.set(user_id)  # Tell the tools who is asking.
        session = self._session(user_id)

        user_text = text or ""
        image_part = None
        if image:
            image_part = types.Part.from_bytes(data=image, mime_type=image_mime)
            if not user_text:
                user_text = "What product is in this photo?"

        # Cards the tools leave for the user while answering. The tools also get the user's
        # own recent words (newest first) to double-check dates against what was really said.
        outbox = start_collecting([user_text] + session.recent_user_texts)

        # If the user just pressed 👎, this message is the correction we asked for.
        pending, session.pending_correction = session.pending_correction, None
        if pending:
            question = pending["question"]
            model_text = (
                "The user marked your previous answer as bad.\n"
                f"Original question: {pending['question']}\n"
                f"Your answer: {pending['answer'][:600]}\n"
                f"The user's correction: {user_text}\n\n"
                "Give the corrected answer now. Then call `save_lesson` once with "
                "one short, general rule (not tied to this specific question) that "
                "would avoid this mistake in the future."
            )
        else:
            question = f"[photo] {user_text}" if image_part else user_text
            model_text = user_text

        # Add the message (and the photo, if any) to the short-term history.
        parts = [types.Part(text=model_text)]
        if image_part:
            parts.append(image_part)
        session.history.append(types.Content(role="user", parts=parts))
        turn_index = len(session.history) - 1  # Position of this message, to slim it down later.

        gen_config = types.GenerateContentConfig(
            system_instruction=build_system_prompt(voice=voice),  # Rebuilt every time -> always fresh.
            tools=TOOLS,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                maximum_remote_calls=MAX_TOOL_CALLS,
            ),
        )
        try:
            response = await self._generate(session.history, gen_config)
        except Exception as error:
            # All models failed. Remove the unanswered message from the history so
            # the conversation does not get two user messages in a row, and keep
            # the pending correction so it is not lost.
            session.history.pop()
            session.pending_correction = pending
            raise AssistantBusy("Every Gemini model failed.", outbox.cards) from error

        if image_part:
            # Do not resend the photo bytes with every later request: keep only text.
            session.history[turn_index] = types.Content(
                role="user",
                parts=[types.Part(text=model_text + " [the user attached a photo]")],
            )

        answer = response.text or "(empty response)"
        session.history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        del session.history[:-MAX_HISTORY]  # Drop the oldest entries beyond the limit.
        session.recent_user_texts = ([user_text] + session.recent_user_texts)[:MAX_RECENT_USER_TEXTS]
        localize.remember_user_text(user_text)

        # Remember the answer so it can be rated later.
        answer_id = session.next_answer_id
        session.next_answer_id += 1
        session.answers[answer_id] = {"question": question, "answer": answer}
        while len(session.answers) > MAX_TRACKED_ANSWERS:
            session.answers.popitem(last=False)  # Drop the oldest.

        return Reply(text=answer, answer_id=answer_id, cards=outbox.cards)

    async def localize(self, user_id: int, text: str) -> str:
        """Text built by code (agenda, summary, status) in the language the user speaks. Never raises."""
        recent = self._session(user_id).recent_user_texts
        return await localize.localize(text, self._generate, recent)

    def rate(self, user_id: int, answer_id: int, rating: int) -> str:
        """Records a 👍 (1) or 👎 (-1) for an answer.

        Returns RATE_RECORDED, RATE_NEEDS_CORRECTION (the next message of this
        user will be treated as the correction) or RATE_UNKNOWN.
        """
        session = self._session(user_id)
        stored = session.answers.get(answer_id)
        if stored is None:
            return RATE_UNKNOWN

        memory.save_feedback(rating, stored["question"], stored["answer"])

        if rating == -1:
            session.pending_correction = stored
            return RATE_NEEDS_CORRECTION
        return RATE_RECORDED
