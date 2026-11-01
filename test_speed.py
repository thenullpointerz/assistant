"""test_speed.py - Measures how long a single Gemini call takes."""

import os
import time

from dotenv import load_dotenv
from google import genai

load_dotenv()

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# perf_counter() is a high-resolution clock meant for measuring durations.
start = time.perf_counter()
response = client.models.generate_content(
    model=os.environ["GEMINI_MODEL"],
    contents="Say hi in five words.",
)
elapsed = time.perf_counter() - start

print(response.text)
print(f"Gemini took {elapsed:.1f} seconds")