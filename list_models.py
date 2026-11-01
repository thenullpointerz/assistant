"""list_models.py - Lists the Gemini models your API key can use."""

import os

from dotenv import load_dotenv
from google import genai

load_dotenv()

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# Each model object has a name and the actions it supports.
# We keep only models that can generate text (generateContent).
for model in client.models.list():
    if "generateContent" in (model.supported_actions or []):
        print(model.name)