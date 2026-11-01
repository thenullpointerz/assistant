"""test_price.py - Checks that extract_price works on real product pages."""

from pricewatch.extract import PriceNotFound, extract_price
from pricewatch.fetch import FetchError

URLS = [
    "https://www.walmart.com.mx/ip/Bloques-de-Construccion-Goliath-Jelly-Blox-Sensorial-Set-Camion-30-Piezas/00872007737181",
    "https://www.sams.com.mx/ip/consola-de-videojuegos-xbox-microsoft-series-s-512-gb-digital-robot-white/981029979",
]

for url in URLS:
    try:
        print(extract_price(url))
    except (PriceNotFound, FetchError) as error:
        print(f"FAILED {url}\n  -> {error}")