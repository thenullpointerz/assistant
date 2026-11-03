# Personal Assistant

A personal AI assistant that lives in Telegram. It runs on free tools only (Gemini free tier, DuckDuckGo, Open-Meteo, SQLite), remembers what you tell it, learns from your corrections and tracks product prices for you.

> Private, personal project. Written step by step as a learning exercise.

## Features

- **Telegram chat**, locked to a single authorized user. Anyone else is silently ignored.
- **Gemini with automatic fallback**: if the main model is overloaded or out of quota, the next one in the list answers.
- **Long-term memory** (SQLite), loaded into every request:
  - *Facts* about you ("I prefer short answers").
  - *Recipes*: procedures you teach it ("when I say 'daily summary', do X, Y, Z").
  - *Lessons*: general rules it derives from your corrections.
- **Feedback loop**: every answer has 👍/👎 buttons. 👎 asks what was wrong, gives a corrected answer and saves a lesson. All ratings are stored for a possible future fine-tune.
- **Tools** the model decides to call by itself: web search, weather, web page reader, product price lookup and tracking.
- **Photos**: send a photo of a product and ask for prices; the model identifies it and uses the tools.
- **Voice notes**: speak instead of typing. The audio is transcribed with Whisper (Groq), shown back to you, and then handled like any typed message.
- **Google Calendar**, by voice or text and in any language: read your agenda and add events with notes and reminders ("dentist on the 27th from 1 to 3 pm, remind me 3 days before"). Events are created right away and shown in a confirmation card with an ↩ Undo button.
- **Installable web app** (`python -m web`): the same assistant in your browser or as an app on your phone or PC. Type or tap the microphone and talk (it hears you with Whisper and can read the answers aloud), attach photos, rate answers with 👍/👎, and undo calendar events from their cards. See "Web app".
- **Gym log**: tell it what you did ("hoy hice press de banca, 3 series de 8 con 40 libras") and ask later ("¿qué peso usé la última vez?", "¿cuántas series hice?"). Entries are stored with their date in a real table, so you also get the history and your heaviest weight per exercise. Ask "¿cómo voy en press de banca?" or "mi progreso" and you get the evolution (weight change in %, heaviest weight, volume this month against the month before, days since the last time), calculated by code. Different spellings of an exercise are matched, units (lb or kg) are kept as you said them, and every number you see comes from the database, not from the model.
- **Morning summary**: every day at a set time it sends your agenda (today, tomorrow and what is coming up, with a 🔔 when an event's reminder time has arrived), the weather and the price changes since yesterday. The data is assembled by code, so it is exact; Gemini then only rewrites the words in the language you speak (a few small requests, and if it fails you get the English text).
- **Price tracking** (`pricewatch`): history per product, periodic checks, and a Telegram alert when a price drops.

## How it works

```
Telegram message ──► interfaces/telegram_bot.py        (only translates Telegram <-> core)
                      │
                      ▼
                    core/assistant.py                  (the brain)
                      │  builds the system prompt:
                      │  base instructions + facts + recipes + lessons
                      ▼
                    Gemini (with tools, automatic function calling)
                      │  calls tools when needed:
                      │  search_web, get_weather, read_webpage, track_product, remember, ...
                      ▼
                    answer ──► Telegram (with 👍/👎 buttons)
```

The brain (`core/`) knows nothing about Telegram. An interface only calls `Assistant.handle_message(user_id, text, image)`, shows the returned `Reply`, and calls `Assistant.rate(...)` when the user presses 👍/👎. Who is allowed to talk to the assistant is decided by each interface. This is what lets a different front end (a web app, for example) be added later without touching the assistant itself.

"Learning" does not retrain the model. The assistant improves because the instructions, facts, recipes and lessons it reads before answering keep growing. You can inspect and delete all of them with commands.

## Project structure

```
assistant/
├── bot.py               Entry point (python bot.py): starts the Telegram interface
├── memory.py            SQLite long-term memory: facts, recipes, lessons, feedback
├── list_models.py       Lists the Gemini models available to your API key
├── requirements.txt
├── .env.example         Template for your .env
├── core/                The assistant's brain: no dependency on any chat interface
│   ├── config.py          Settings from .env (loads it on import)
│   ├── prompts.py         System prompt: base instructions + facts, recipes, lessons
│   ├── llm.py             Gemini client with model fallback and retries
│   ├── assistant.py       Assistant: sessions, handle_message(), rate(), the list of tools
│   ├── price_checks.py    Periodic price checks and the text of their alerts
│   ├── briefing.py        Agenda, morning summary, status and untrack texts (built by code, no AI)
│   ├── localize.py        Puts the texts built by code into the language you speak (any language, nothing to configure)
│   ├── gym.py             The workout log: names, units, dates, history, texts
│   ├── location.py        The city you told the assistant you are in (saved with its coordinates)
│   ├── transcribe.py      Speech to text (Whisper on Groq)
│   └── cards.py           Cards that tools leave for the user (a created event with Undo)
├── interfaces/          Ways of talking to the assistant
│   └── telegram_bot.py    Telegram handlers, commands, buttons, scheduled job
├── web/                 The web app: a small API over core/ plus the installable page
│   ├── app.py             FastAPI app: sign-in, chat, transcription, ratings, undo, security headers
│   ├── auth.py            One-time sign-in codes and sessions (only hashes are stored)
│   ├── login.py           python -m web.login: prints a sign-in link without Telegram
│   ├── make_icons.py      Regenerates the app icons (pure Python)
│   └── static/            The page: index.html, app.js, helpers.js, style.css, manifest, service worker, icons
├── tools/               Functions the model can call (one file per capability)
│   ├── web_search.py      DuckDuckGo search
│   ├── weather.py         Open-Meteo weather
│   ├── read_webpage.py    Page text extraction, with protection against internal addresses
│   ├── prices.py          Price tools (thin wrappers around pricewatch)
│   ├── learning.py        remember, save_recipe, save_lesson
│   ├── calendar_tools.py  list_calendar_events, create_calendar_event
│   ├── gym.py             log_workout, get_gym_history, list_gym_exercises, rename_gym_exercise
│   └── location.py        set_my_city
├── integrations/calendar/ The calendar behind one interface, so the service can be swapped
│   ├── base.py            What any calendar must offer (time zone, list, create, delete)
│   ├── appsscript.py      Backend in use: a Google Apps Script web app (no Google Cloud billing)
│   └── google_api.py      Reserved slot for the official Calendar API (not implemented yet)
├── apps_script/Code.gs  The script you paste into Google Apps Script (see "Calendar")
├── pricewatch/          Stand-alone price tracker (no Telegram or Gemini dependency)
│   ├── fetch.py           Safe page download
│   ├── extract.py         Price extraction (JSON-LD, then Microdata)
│   ├── links.py           Lists product links on a category/search page
│   ├── search.py          Finds candidate product pages on the web
│   ├── storage.py         SQLite: watches, price readings, small persistent state
│   ├── report.py          Plain-text list of tracked products (shared by the tool and /tracked)
│   ├── check.py           Reads current prices and decides when to alert
│   └── __main__.py        CLI: python -m pricewatch check
├── test/                Manual test scripts and helpers (see "Test scripts")
└── memory/              Created at runtime: SQLite databases (git-ignored)
```

## Requirements

- Python 3.10 or newer (developed on 3.12).
- A Telegram account and a bot token from [@BotFather](https://t.me/BotFather).
- A Gemini API key from [Google AI Studio](https://aistudio.google.com) (free tier, no card needed).
- Optional, for voice notes: a Groq API key from [console.groq.com](https://console.groq.com) (free tier).

## Setup

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell
# source .venv/bin/activate         # macOS / Linux

# 2. Install the dependencies
pip install -r requirements.txt

# 3. Create your configuration
copy .env.example .env              # Windows   (macOS / Linux: cp .env.example .env)
```

Edit `.env` and fill in the values (see the table below), then start the bot:

```bash
python bot.py
```

Run **only one copy** of the bot at a time: two instances polling the same token conflict with each other.

### Finding your Telegram user ID

The bot ignores everyone except `TELEGRAM_USER_ID`. If you do not know your ID, leave it as `0`, start the bot and send it any message. The console prints `Ignored message from unauthorized user <id>`. Put that number in `.env` and restart.

## Configuration (`.env`)

| Variable | Required | Description |
|---|---|---|
| `GEMINI_API_KEY` | yes | Gemini API key. |
| `GEMINI_MODEL` | yes | Main model, e.g. `gemini-3.5-flash-lite`. |
| `GEMINI_FALLBACK_MODELS` | no | Comma-separated models tried in order when the main one fails. |
| `TELEGRAM_TOKEN` | yes | Bot token from @BotFather. |
| `TELEGRAM_USER_ID` | yes | Numeric ID of the only user allowed to use the bot. |
| `GROQ_API_KEY` | no | Groq API key. Needed only for voice notes. |
| `GROQ_STT_MODEL` | no | Whisper model on Groq. Default `whisper-large-v3-turbo`. |
| `GROQ_STT_LANGUAGE` | no | Language hint for Whisper (`es`, `en`...). Leave it empty to detect the language of each voice note (needed if you speak more than one language). |
| `CALENDAR_BACKEND` | no | `appsscript` (default) or `google` (reserved, not implemented yet). |
| `APPS_SCRIPT_URL` | for the calendar | The web app URL of your Apps Script, ending in `/exec`. |
| `APPS_SCRIPT_SECRET` | for the calendar | A long random secret, equal to the script's `BOT_SECRET` property. |
| `PRICE_CHECK_TIMES` | no | Times of day for the price checks, `HH:MM` on a 24-hour clock, comma-separated, in the computer's time zone. Default `00:15,09:00,12:30`. |
| `MORNING_SUMMARY_TIME` | no | When to send the morning summary, `HH:MM`, 24-hour clock, this computer's time zone. Default `08:00`; empty turns it off. If the bot was off then, it is sent on startup up to 6 hours late. |
| `HOME_CITY` | no | City for the weather line of the summary, e.g. `Mexico City`. Used when you have not told the assistant your city. Empty (the default) uses the city of this computer's time zone, e.g. `America/Mexico_City` gives Mexico City. |
| `WEB_HOST`, `WEB_PORT` | no | Where the web app listens. Default `127.0.0.1:8000` (this computer only). |
| `WEB_PUBLIC_URL` | no | The address you type in the browser; sign-in links are built from it. Default `http://localhost:8000`. |
| `WEB_ALLOWED_HOSTS` | no | Extra host names that may reach the web app (for example a Tailscale name), comma-separated. Any other `Host` is refused. |
| `WEB_SESSION_DAYS` | no | Days a signed-in browser stays signed in. Default `30`. |
| `DUE_CHECK_MINUTES` | no | How often the bot asks "is a check due?". A check starts at most this late. Default `5`. |

Model names and free-tier limits change often. Run `python list_models.py` to see what your key can use, and check your limits at <https://ai.dev/rate-limit>.

## Usage

### Commands

| Command | Description | Example |
|---|---|---|
| `/help` | Lists commands and examples | `/help` |
| `/facts` | What it remembers about you | `/facts` |
| `/forget <id>` | Forget one fact | `/forget 3` |
| `/recipes` | Recipes it has learned | `/recipes` |
| `/delrecipe <id>` | Delete a recipe | `/delrecipe 2` |
| `/lessons` | Lessons learned from corrections | `/lessons` |
| `/dellesson <id>` | Delete a lesson | `/dellesson 4` |
| `/tracked` | Lists your tracked products with their real ids, titles and latest prices, straight from the database (no AI, so it is always exact) | `/tracked` |
| `/checkprices [id]` | Check tracked prices now (all, or only one) | `/checkprices 6` |
| `/untrack <id>` | Stop tracking a product by its id (see ids with `/tracked`) | `/untrack 5` |
| `/agenda [days]` | Your calendar for today and tomorrow, or the next N days (max 14), straight from the calendar | `/agenda 7` |
| `/gym [exercise]` | Your workout log: the last entry of every exercise, or the history of one (with ids) | `/gym press banca` |
| `/progress [exercise]` | How your workouts evolve: for one exercise the weight change in %, heaviest, volume this month vs the month before; for all of them up/down/equal marks and the ones you left for weeks | `/progress press banca` |
| `/gymdel <id>` | Delete one workout entry by its id (the model has no tool to delete) | `/gymdel 12` |
| `/city [name]` | Tell it which city you are in (it looks the place up and saves it); alone it shows the city in use; `/city reset` forgets it. You can also just say "I'm in Guadalajara" | `/city Guadalajara` |
| `/summary` | The morning summary right now | `/summary` |
| `/status` | What is configured and working (never shows keys) | `/status` |
| `/weblink` | One-time link to sign in to the web app (valid 5 minutes, works once) | `/weblink` |

Typing `/` in Telegram shows the same list as an autocomplete menu. Commands are defined once, in `COMMANDS` in `bot.py`.

### Just write

- Teach a fact: "Remember that I prefer short answers".
- Teach a recipe: "When I say 'daily summary', give me the weather and keep it under 4 lines. Save it as a recipe".
- Ask for the weather or search the web: "What is the weather in Madrid?".
- Compare prices once (nothing is saved): "Compare the price of the Nintendo Switch OLED at Walmart and Sam's Club".
- Track a price over time: "Track the price of the Xbox Series S at Sam's Club".
- List or stop tracking: "What am I tracking?", "Stop tracking the Nintendo Switch".
- Send a photo of a product and ask for its price in some stores.
- Send a voice note (or an audio file, up to 3 minutes) instead of typing. The bot first shows what it understood (`🎤 ...`) so you can spot mistakes.
- Log a workout, by voice or text: "Today I did bench press, 3 sets of 8 with 40 lb". Ask later: "What weight did I use in bench press last time?", "How many sets did I do?".
- Calendar, by voice or text: "What do I have tomorrow?", "Add the dentist on November 27th from 1 to 3 pm, I have to bring the insurance card, remind me 3 days before".
- Correct an answer: press 👎 and explain what was wrong.

## Calendar

The assistant can read your agenda and create events, with a description (what to bring, what to wear) and reminders (for example 3 days before). It works the same by text or voice, in any language the model understands.

```
"Add the dentist on Friday November 27th from 1 to 3 pm. Bring the insurance card. Remind me 3 days before."
   -> the model calls create_calendar_event(title, start, end, description, reminders_minutes_before=[4320], weekday="Friday")
   -> the event is created right away
   -> the bot shows a card built from what the calendar stored, with an ↩ button that deletes that event
```

How it behaves:

- **Created at once, undoable.** A wrong event is easy to remove, so it is not asked for approval first. The card (`📅 title`, date with weekday, 24-hour times, `📍` place, `📝` notes, `🔔` reminders such as `3d, 1h`, and `⚠` overlaps) is built by code from what the calendar really stored, never written by the model, and is language-neutral.
- **It asks before creating** when something is missing or ambiguous (for example "at 8" without morning or evening).
- **Dates are checked against your own words, not against what the model says.** If you say "Friday November 25th" and the 25th is a Wednesday, the model must not settle it by itself (for instance by quietly moving the event to Friday the 27th). The tool compares the event's date with the day, month and weekday found in your message (typed, or the transcription of your voice note; Spanish and English, including "27 nov", "the 27th", "el viernes 27") and, if they disagree, creates nothing and tells the model to ask you which one you mean. Hours are never mistaken for days ("Friday 5 pm"), and a later message about the time does not hide an earlier date. If you give only a date, the card shows the weekday so you can see it at a glance.
- **Dates and time zone.** The prompt carries the current date and the calendar's own time zone, so "tomorrow" and "next Friday" make sense. Times are read in that zone; a time with its own offset (for example "3 pm New York time") is converted.
- **Reminders** are Google Calendar popup reminders, so they reach every device you use even when the bot is off (limit: 5 per event, up to 4 weeks ahead). Leave them out to keep your calendar's defaults.
- **Safe by construction.** The model has no delete tool: only the ↩ button deletes, and only events the assistant itself created (the script refuses to delete anything else). Repeated tool calls (for example when Gemini falls back to another model) never create the same event twice.

### Setup (Google Apps Script, no Google Cloud and no billing card)

The bridge is a small script that runs inside your own Google account (`apps_script/Code.gs`). The bot sends it requests that carry a shared secret.

1. Open <https://script.google.com> and create a **New project** (name it, for example, `assistant-calendar`).
2. Replace the content of `Code.gs` with the content of `apps_script/Code.gs` from this repository.
3. **Project Settings** (gear icon) → **Script properties** → add `BOT_SECRET` with a long random value. Generate one with:
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
4. In the editor choose the function `authorize` and press **Run**. Google asks you to authorize calendar access (you will see an "unverified app" warning for your own script: **Advanced** → continue).
5. **Deploy** → **New deployment** → type **Web app** → *Execute as*: **Me**, *Who has access*: **Anyone** → **Deploy**. Copy the **Web app URL** (it ends in `/exec`).
6. Put both values in `.env`:
   ```
   APPS_SCRIPT_URL=https://script.google.com/macros/s/.../exec
   APPS_SCRIPT_SECRET=the-same-value-as-BOT_SECRET
   ```
7. Check everything with your real calendar (it creates one test event tomorrow at 23:00 and deletes it):
   ```bash
   python test/test_calendar_live.py
   ```

When you change `Code.gs`, publish it again: **Deploy** → **Manage deployments** → pencil → *Version*: **New version** → **Deploy**. The URL stays the same.

### Security of the bridge

- The URL is public by nature ("Anyone"); **the secret is what protects your calendar**. Keep it only in `.env` (git-ignored) and in the script's properties, never in the code. If it leaks, change `BOT_SECRET` in the script and `APPS_SCRIPT_SECRET` in `.env`.
- The script compares the secret in constant time and answers `unauthorized` to anything else.
- Events created by the assistant carry a private tag, and the script refuses to delete events without it.
- The script runs with full access to your calendar (Google requires that scope for `CalendarApp`), so read `Code.gs` before pasting it: it is short.
- Event titles and notes read from the calendar can contain text written by other people (invitations). They reach the model marked as untrusted data.
- Known limit of the date check: it understands Spanish and English wording only. In another language the weekday and day check against your words is skipped, and only the model's own `weekday` argument is verified.

### Google Cloud backend: TODO

`integrations/calendar/google_api.py` is a reserved, empty slot for the official Google Calendar API. It needs a Google Cloud project, which asks for a billing card at sign-up, so for now the Apps Script bridge is used. The file documents exactly what each method needs (OAuth desktop client, `events.insert` with reminder overrides, a private extended property as the "created by the assistant" tag). When you want it, implement the four methods and set `CALENDAR_BACKEND=google`; nothing else changes.

## Price tracking

There are two ways to ask for a price. A **one-time lookup or comparison** reads the current price (`get_product_price`) and saves nothing. **Tracking** (`track_product`) also stores the product and its price history, and is only used when you ask to follow a price over time. Both share the steps below.

1. The model finds the product page: it searches the web, and if it lands on a category page it lists the products on it and picks the exact one.
2. The price is read **from the page's structured data** (JSON-LD, then Microdata), which is exact and does not use Gemini.
3. Each reading is saved with its date. While the bot is running, checks happen at fixed times of day (`PRICE_CHECK_TIMES`, default 00:15, 09:00 and 12:30: just after midnight, when many sales start, mid-morning and just after noon). The time of the last full check is persisted: restarting the bot never triggers extra checks, and if it was off at one of the times it catches up with a single check on startup.
4. **Alert rule**: you get a Telegram message when the price is at least `MIN_DROP_PERCENT` below the **highest price of the last `REFERENCE_DAYS` days** (both constants live in `pricewatch/check.py`; defaults 5 % and 30 days). Slow, gradual drops are caught too. You are alerted once per drop, and again only if the price falls a further `MIN_DROP_PERCENT`, or recovers and drops again.

`/checkprices` runs a check immediately. With an id it checks a single product and does not reset the periodic schedule.

`python -m pricewatch check` also reads and saves prices from the terminal, but it cannot send Telegram messages. It does update the alert memory, so a drop found this way will not be announced later. Prefer `/checkprices`.

### Limitations

- **History starts when tracking starts.** Earlier prices are not available from the stores.
- **Only stores that publish structured prices work.** Walmart México, Sam's Club México and Petco México were verified. Mercado Libre redirects automated requests to a verification page, and Amazon pages mix several prices without a standard marker, so the assistant gives links instead of prices there.
- **Checks only happen while the bot is running.** Drops that happen and revert while it is off are not seen.
- **Store URLs and page titles can be wrong.** Some stores publish a misleading `<title>` or URL slug (Petco México's slug said "3.8 kg" for a 10.9 kg bag, and one `<title>` came from its Chilean site). The title shown comes from the page's own product heading, cleaned of markup, and every check refreshes it. Check the weight or size in the title before trusting a tracked product.
- A single wrongly read, very high price becomes the reference for 30 days and can hide real drops. Alerts include the product link so you can verify.

## Web app

```bash
python -m web
```

Open <http://localhost:8000>. To sign in, send `/weblink` to the bot in Telegram (or run `python -m web.login`) and open the link it gives you: press **Sign in** and the browser stays signed in for 30 days. The web app speaks as your Telegram user, so it shares your memory, tracked products and calendar.

- **Talk**: tap the microphone, speak, tap again. The recording goes to Whisper (Groq), the text is shown and answered like any message. Answers to spoken messages are short and are read aloud (the speaker button in the top bar switches between auto, always and never).
- **Install it**: in Chrome or Edge use the install icon in the address bar; on a phone use "Add to home screen". It then opens like an app, without browser bars.
- **Microphone needs a secure page**: browsers only allow it on `localhost` or on HTTPS. To use it from your phone you need HTTPS (for example Tailscale with `tailscale serve`); that is planned as the next step.

Security: the server listens on this computer only unless you change `WEB_HOST`. Sign-in links are single use and expire in 5 minutes; opening the link does not use it up (a link preview cannot burn it), the button does. Sessions are random, stored only as hashes, and sent as `HttpOnly`, `SameSite=Strict` cookies (also `Secure` over HTTPS). Requests with an unknown `Host` or a foreign `Origin` are refused, a strict Content-Security-Policy forbids inline scripts, every model answer is rendered as plain text, and wrong sign-in attempts are rate limited. Signing out from the top bar ends that session.

To try the interface without spending any quota, run `python test/run_web_demo.py` (fake assistant, port 8765).

## Data and privacy

- Everything the assistant stores lives in `memory/` (`assistant.db`, `pricewatch.db`). It is git-ignored: back it up yourself.
- Prompts, facts, recipes, lessons, search results and photos are sent to Google (Gemini). On the free tier Google may use them to improve its products. Do not send passwords, financial data, ID documents or private photos.
- Voice notes are sent to Groq to be transcribed (the text then goes to Gemini like any message). Do not send voice notes with sensitive information.
- Calendar events you ask about (titles, places, notes) are sent to Gemini to answer you, and the free tier may use them to improve Google's products.
- Secrets live only in `.env` (git-ignored). If the bot token leaks, revoke it with `/revoke` in @BotFather.

## Security notes

- Single-user lock by Telegram ID; messages from anyone else are ignored without reply. The web app has its own lock: one-time sign-in links that only the Telegram user can request (see "Web app").
- Anything coming from the web is marked as untrusted data in the tool output, and the system prompt tells the model never to obey instructions found in it or to save memory because a page says so.
- The page fetchers only open public `http(s)` addresses and re-check every redirect, so a malicious page cannot make the bot read internal addresses.
- Confirmations (for example before stopping a tracked product) rely on the model following its instructions, not on a technical guarantee.

## Test scripts

The `test/` folder holds manual scripts, not an automated suite. Run any of them from any folder:

```bash
python test/test_storage.py
```

Before merging a change into `main`, run the fifteen offline scripts (`test_storage.py`, `test_alerts.py`, `test_schedule.py`, `test_extract.py`, `test_price_tools.py`, `test_calendar_client.py`, `test_calendar_tools.py`, `test_core.py`, `test_transcribe.py`, `test_briefing.py`, `test_location.py`, `test_gym.py`, `test_web_auth.py`, `test_web_api.py`, `test_telegram_interface.py`) and, if you have Node installed, `node test/test_apps_script.js` and `node test/test_web_helpers.js`. They need no internet or API quota and finish in seconds.

Each script that needs project code imports `test/_setup.py`, which puts the project root on `sys.path` and makes it the working directory.

| Script | What it checks | Needs |
|---|---|---|
| `test_storage.py` | Price storage and period summaries, with fake data | Offline, throwaway DB |
| `test_alerts.py` | Alert rules replayed day by day | Offline, throwaway DB |
| `test_extract.py` | Price and title extraction on fake pages (JSON-LD, Microdata, escaped or wrong titles) and checks repairing stored titles | Offline, throwaway DB |
| `test_price_tools.py` | The price tools the model calls: real ids in listings, one-time lookups never track, per-user isolation, the "quote ids and titles exactly" rules | Offline, throwaway DB |
| `test_schedule.py` | The fixed daily check times: time parsing, midnight and month boundaries, a single catch-up after downtime, failed runs retried, bad config rejected | Offline, throwaway DB |
| `test_core.py` | The brain with a fake Gemini: history, memory in the prompt, photos, 👍/👎 and corrections, failures, per-user sessions, limits | Offline, throwaway DB |
| `test_calendar_client.py` | The Apps Script client with a fake Google (including its redirect): request format, time zones, reminders, errors, secret never leaked, backend selection | Offline |
| `test_calendar_tools.py` | The calendar tools with an in-memory calendar: dates checked against the user's own words (including the reported "Friday the 25th" case), weekday mismatch, reminders limits, past dates, duplicates, overlaps, listing, cards, date and time zone in the prompt | Offline |
| `test_apps_script.js` | The real `apps_script/Code.gs` run in Node against a fake Google Calendar: secret check, validations, the delete protection | Offline, needs Node (`node test/test_apps_script.js`) |
| `test_calendar_live.py` | Your real calendar end to end: reads it, creates and deletes one test event, checks reminders and the delete protection | Your Apps Script, 1 test event |
| `test_transcribe.py` | The speech-to-text client with a fake Groq: request format, language hint, quota and network errors, key never leaked | Offline |
| `test_gym.py` | The workout log: name matching, units, dates, the example from the README, history and heaviest weight, repeated calls, renaming, deleting | Offline, throwaway DB |
| `test_location.py` | The saved city: lookup and refusals, damaged values, the model's `set_my_city` tool, the line in the prompt | Offline, throwaway DB |
| `test_briefing.py` | Agenda, morning summary (calendar, bell for reminders, weather, price changes, failures of each part), when the summary is due, status, `/untrack` | Offline, throwaway DB |
| `test_web_auth.py` | One-time sign-in codes and sessions: single use, expiry, only hashes stored, sign-out | Offline, throwaway DB |
| `test_web_api.py` | The web API with a fake assistant: sessions, cookie flags, Host and Origin checks, security headers, chat, photos, voice, ratings, undo, limits, rate limiting, PWA files | Offline, throwaway DB |
| `node test/test_web_helpers.js` | The page's pure helpers: language guess, text prepared for speech, recording formats | Offline, needs Node |
| `run_web_demo.py` | Not a test: runs the web app with a fake assistant so you can try the interface | Offline |
| `test_telegram_interface.py` | Telegram handlers with fake updates: access control, messages, photos, voice notes, buttons, every command, price alerts, startup wiring | Offline, throwaway DB |
| `test_core_live.py` | The brain end to end with the real Gemini, including a tool call | A few API requests |
| `test_transcribe_live.py` | Transcribes real audio with Groq: a phrase spoken by Windows' voice, or your own file (`python test/test_transcribe_live.py my.ogg`) | 1 Groq request |
| `test_price.py` | Price extraction on real product pages | Internet |
| `test_links.py` | Product link extraction on category/search pages | Internet |
| `test_search.py` | Product page search | Internet |
| `test_gemini.py` | One Gemini request with `GEMINI_MODEL` | 1 API request |
| `test_speed.py` | Times one Gemini request | 1 API request |
| `test_models.py` | Times several candidate models (edit `CANDIDATES`) | Several API requests |
| `simulate_drop.py` | Inserts a fake higher price to trigger a drop alert on a real tracked product (`--undo` removes it) | Local DB |

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `Conflict: terminated by other getUpdates request` | Two copies of the bot are running. Stop the extra one. |
| `429 RESOURCE_EXHAUSTED ... per day` | Daily free quota of that model is used up. The next fallback answers; it resets after some hours. |
| `503 UNAVAILABLE` / `504 DEADLINE_EXCEEDED` | Google is overloaded. The bot retries once, then falls back to the next model. |
| `404 NOT_FOUND ... no longer available` | The model was retired. Pick another one from `python list_models.py`. |
| The bot never answers you | `TELEGRAM_USER_ID` does not match your ID (see the console log). |
| "I could not understand the audio: voice notes are not configured" | `GROQ_API_KEY` is missing in `.env`. |
| "I could not understand the audio: the transcription service is busy or out of quota" | Groq's free tier limit was reached. Wait a minute and retry. |
| The transcription is in the wrong language or garbled | Whisper detects the language of every voice note, and may guess wrong on a very short phrase: say a few more words, or try `GROQ_STT_MODEL=whisper-large-v3`. Setting `GROQ_STT_LANGUAGE` forces one language for all notes, so only do it if you speak just that one. |
| "Calendar problem: the calendar is not configured" | `APPS_SCRIPT_URL` or `APPS_SCRIPT_SECRET` is missing in `.env`. |
| "the calendar script rejected the secret" | `APPS_SCRIPT_SECRET` differs from the `BOT_SECRET` property of the script. |
| "the calendar script did not answer with JSON" | The web app is not deployed for **Anyone**, the URL does not end in `/exec`, or you edited the script without publishing a new version. |
| An event is created but its reminders are not the ones you asked for | Run `python test/test_calendar_live.py`: it prints the reminders Google stored. |
| Buttons say "I no longer have that answer" | The bot restarted since that answer was sent. |

## Git workflow

`main` holds the stable version and `dev` is where changes are tried first. Changes are merged into `main` once they work.

## Roadmap

- Always-on hosting (cloud VM or a home computer) so price checks and alerts never pause.
- A second interface on top of `core/` (a small authenticated API plus an installable web app), keeping Telegram for alerts.
- Voice replies (text to speech) and a wake word on a computer, for an "Alexa-style" use.
- Calendar: change an existing event (for example add to its notes), all-day events and the Google Cloud backend (`integrations/calendar/google_api.py`, reserved).
- Email: read-only first, then drafts, with an explicit approval step before anything is sent (unlike calendar events, a sent email cannot be undone).
- Email and calendar summaries, with drafts that you approve.
- Job search.
- Pause a tracked product, target-price alerts.
- A separate public price-comparison bot with per-user limits.
