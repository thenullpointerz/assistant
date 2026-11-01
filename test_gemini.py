import os
from dotenv import load_dotenv
from google import genai

load_dotenv()

cliente = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
respuesta = cliente.models.generate_content(
    model=os.environ["GEMINI_MODEL"],
    contents="Salúdame en una frase corta y dime tu nombre de modelo.",
)
print(respuesta.text)