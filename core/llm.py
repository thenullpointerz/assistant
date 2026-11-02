"""
llm.py - Gemini client with model fallback and retries.
"""

import asyncio

from google import genai
from google.genai import errors, types

from core import config

# Fail fast: 45 s timeout per request and no silent retries inside the library.
# We handle retries ourselves by switching to a fallback model.
client = genai.Client(
    api_key=config.GEMINI_API_KEY,
    http_options=types.HttpOptions(
        timeout=45000,  # milliseconds
        retry_options=types.HttpRetryOptions(attempts=1),
    ),
)


async def generate(
    history: list[types.Content],
    gen_config: types.GenerateContentConfig,
):
    """Calls Gemini, trying each model in config.MODELS until one works.

    Transient server errors (503, 504...) are retried once on the same model
    after a short pause. Quota errors (429) move straight to the next model.
    """
    last_error = None
    for model in config.MODELS:
        for attempt in (1, 2):
            try:
                response = await client.aio.models.generate_content(
                    model=model,
                    contents=history,
                    config=gen_config,
                )
                print(f"Answered by {model}")  # See which model produced the answer.
                return response
            except Exception as error:
                last_error = error
                # repr() shows the error type even when its message is empty.
                print(f"Model {model} failed (attempt {attempt}): {error!r}"[:600])
                is_server_error = isinstance(error, errors.ServerError)
                if is_server_error and attempt == 1:
                    await asyncio.sleep(3)  # Short pause, then retry the same model.
                    continue
                break  # Quota/other error, or second failure: next model.
    raise last_error  # Every model failed: let the caller handle it.
