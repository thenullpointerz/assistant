"""test_price.py - Checks that extract_price works on real product pages."""

import _setup  # noqa: F401  (adds the project root to sys.path)

from pricewatch.extract import PriceNotFound, extract_price
from pricewatch.fetch import FetchError

URLS = [
    "https://www.walmart.com.mx/ip/Bloques-de-Construccion-Goliath-Jelly-Blox-Sensorial-Set-Camion-30-Piezas/00872007737181",
    "https://www.sams.com.mx/ip/consola-de-videojuegos-xbox-microsoft-series-s-512-gb-digital-robot-white/981029979",
    "https://www.petco.com.mx/App/Analgésicos-y-más/Hill's-Prescription-Diet-j-d-Alimento-Seco-para-Movilidad-para-Perro-Adulto,-3-9-kg/p/105306",
    "https://www.petco.com.mx/petco/en/MARCAS/Hill's-Prescription-Diet/Hill's-Prescription-Diet-Metabolic-+-Alimento-Seco-Peso-Movilidad-para-Perro-Adulto,-3-8-kg/p/122359",
]

for url in URLS:
    try:
        print(extract_price(url))
    except (PriceNotFound, FetchError) as error:
        print(f"FAILED {url}\n  -> {error}")