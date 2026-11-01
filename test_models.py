"""test_models.py - Times a short request on each candidate model."""

import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

# Candidate models to compare (without the "models/" prefix).
CANDIDATES = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
]

# Fail fast instead of freezing: 20 s timeout per request and no silent
# retries. (Without this, the library retries and a call can take minutes.)
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(
        timeout=20000,  # milliseconds
        retry_options=types.HttpRetryOptions(attempts=1),
    ),
)

for model in CANDIDATES:
    start = time.perf_counter()
    try:
        response = client.models.generate_content(
            model=model,
            contents="Say hi in five words.",
        )
        elapsed = time.perf_counter() - start
        print(f"OK    {model:<28} {elapsed:5.1f} s  ->  {response.text.strip()}")
    except Exception as error:
        elapsed = time.perf_counter() - start
        # Show only the first 90 characters of the error to keep output short.
        print(f"FAIL  {model:<28} {elapsed:5.1f} s  ->  {str(error)[:90]}")