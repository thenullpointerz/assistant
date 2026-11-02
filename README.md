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
│   └── transcribe.py      Speech to text (Whisper on Groq)
├── interfaces/          Ways of talking to the assistant
│   └── telegram_bot.py    Telegram handlers, commands, buttons, scheduled job
├── tools/               Functions the model can call (one file per capability)
│   ├── web_search.py      DuckDuckGo search
│   ├── weather.py         Open-Meteo weather
│   ├── read_webpage.py    Page text extraction, with protection against internal addresses
│   ├── prices.py          Price tools (thin wrappers around pricewatch)
│   └── learning.py        remember, save_recipe, save_lesson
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
| `GROQ_STT_LANGUAGE` | no | Language hint for Whisper (`es`, `en`...). Default: detect it. |
| `PRICE_CHECK_TIMES` | no | Times of day for the price checks, `HH:MM` on a 24-hour clock, comma-separated, in the computer's time zone. Default `00:15,09:00,12:30`. |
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
- Correct an answer: press 👎 and explain what was wrong.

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

## Data and privacy

- Everything the assistant stores lives in `memory/` (`assistant.db`, `pricewatch.db`). It is git-ignored: back it up yourself.
- Prompts, facts, recipes, lessons, search results and photos are sent to Google (Gemini). On the free tier Google may use them to improve its products. Do not send passwords, financial data, ID documents or private photos.
- Voice notes are sent to Groq to be transcribed (the text then goes to Gemini like any message). Do not send voice notes with sensitive information.
- Secrets live only in `.env` (git-ignored). If the bot token leaks, revoke it with `/revoke` in @BotFather.

## Security notes

- Single-user lock by Telegram ID; messages from anyone else are ignored without reply.
- Anything coming from the web is marked as untrusted data in the tool output, and the system prompt tells the model never to obey instructions found in it or to save memory because a page says so.
- The page fetchers only open public `http(s)` addresses and re-check every redirect, so a malicious page cannot make the bot read internal addresses.
- Confirmations (for example before stopping a tracked product) rely on the model following its instructions, not on a technical guarantee.

## Test scripts

The `test/` folder holds manual scripts, not an automated suite. Run any of them from any folder:

```bash
python test/test_storage.py
```

Before merging a change into `main`, run the eight offline scripts (`test_storage.py`, `test_alerts.py`, `test_schedule.py`, `test_extract.py`, `test_price_tools.py`, `test_core.py`, `test_transcribe.py`, `test_telegram_interface.py`). They need no internet or API quota and finish in seconds.

Each script that needs project code imports `test/_setup.py`, which puts the project root on `sys.path` and makes it the working directory.

| Script | What it checks | Needs |
|---|---|---|
| `test_storage.py` | Price storage and period summaries, with fake data | Offline, throwaway DB |
| `test_alerts.py` | Alert rules replayed day by day | Offline, throwaway DB |
| `test_extract.py` | Price and title extraction on fake pages (JSON-LD, Microdata, escaped or wrong titles) and checks repairing stored titles | Offline, throwaway DB |
| `test_price_tools.py` | The price tools the model calls: real ids in listings, one-time lookups never track, per-user isolation, the "quote ids and titles exactly" rules | Offline, throwaway DB |
| `test_schedule.py` | The fixed daily check times: time parsing, midnight and month boundaries, a single catch-up after downtime, failed runs retried, bad config rejected | Offline, throwaway DB |
| `test_core.py` | The brain with a fake Gemini: history, memory in the prompt, photos, 👍/👎 and corrections, failures, per-user sessions, limits | Offline, throwaway DB |
| `test_transcribe.py` | The speech-to-text client with a fake Groq: request format, language hint, quota and network errors, key never leaked | Offline |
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
| The transcription is in the wrong language or garbled | Set `GROQ_STT_LANGUAGE` (for example `es`) or try `GROQ_STT_MODEL=whisper-large-v3`. |
| Buttons say "I no longer have that answer" | The bot restarted since that answer was sent. |

## Git workflow

`main` holds the stable version and `dev` is where changes are tried first. Changes are merged into `main` once they work.

## Roadmap

- Always-on hosting (cloud VM or a home computer) so price checks and alerts never pause.
- A second interface on top of `core/` (a small authenticated API plus an installable web app), keeping Telegram for alerts.
- Voice replies (text to speech) and a wake word on a computer, for an "Alexa-style" use.
- Email and calendar summaries, with drafts that you approve.
- Job search.
- Pause a tracked product, target-price alerts.
- A separate public price-comparison bot with per-user limits.
