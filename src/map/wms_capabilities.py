# This script is designed to fetch and parse the GetCapabilities XML from a WMS (Web Map Service) endpoint. It extracts layer names and time dimensions, saving the results to specified output files. The script includes error 
# handling for network requests and XML parsing, ensuring robustness in various scenarios.

from __future__ import annotations
import argparse
from pathlib import Path
import xml.etree.ElementTree as ET

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def _ensure_cap_url(url: str) -> str:   # This function ensures that the provided URL is a valid WMS GetCapabilities request URL. 
    u = url.strip()                     # strip() removes any leading or trailing whitespace from the URL string.
    if "request=getcapabilities" in u.lower():
        return u
    sep = "&" if "?" in u else "?"  # sep means
    return f"{u}{sep}SERVICE=WMS&REQUEST=GetCapabilities&VERSION=1.3.0"


def _session_with_retries(retries: int) -> requests.Session:    #This function creates a requests.Session object with retry logic.
    s = requests.Session()
    retry = Retry(      #Retry policy 
        total=retries,
        connect=retries,
        read=retries,
        backoff_factor=0.8, #wait between retries 
        status_forcelist=(429, 500, 502, 503, 504), #If server returns this, it will retry
        allowed_methods=frozenset(["GET"]), #Only GET requests will be retried
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/121.0 Safari/537.36",
        "Accept": "application/xml,text/xml,*/*;q=0.8",
    })
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="Base WMS o URL GetCapabilities")
    ap.add_argument("--out", type=Path, default=None, help="Guardar capas en txt")
    ap.add_argument("--timeout", type=int, default=300, help="Timeout lectura (s)")
    ap.add_argument("--retries", type=int, default=6, help="Reintentos")
    ap.add_argument("--dump", type=Path, default=Path("data/processed/maps/_capabilities.xml"),
                    help="Guardar el XML descargado")
    args = ap.parse_args()

    cap_url = _ensure_cap_url(args.url)
    s = _session_with_retries(args.retries)

    # timeout=(connect, read)
    r = s.get(cap_url, timeout=(15, args.timeout))
    r.raise_for_status()

    args.dump.parent.mkdir(parents=True, exist_ok=True)
    args.dump.write_bytes(r.content)

    try:
        root = ET.fromstring(r.content)     #ET is the standard python library for parsing and creating XML data
    except ET.ParseError:
        print("Respuesta no es XML válido. Guardada en:", args.dump)    
        print("Primeros 300 chars:\n", r.text[:300])
        return

    ns = {"wms": "http://www.opengis.net/wms"} #namespaces dict
    names = set()

    for tag in (".//wms:Layer/wms:Name", ".//Layer/Name"):
        for el in root.findall(tag, ns):
            if el.text and el.text.strip():
                names.add(el.text.strip())

    times = set()
    for tag in (".//wms:Dimension", ".//Dimension"):
        for el in root.findall(tag, ns):
            if el.attrib.get("name", "").lower() == "time" and el.text:
                times.add(el.text.strip())

    names = sorted(names)
    print(f"Capas encontradas: {len(names)}")
    for n in names:
        print(" -", n)

    if times:
        print("\nTIME detectado:")
        for t in sorted(times):
            print(" -", t)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(names) + "\n", encoding="utf-8")
        print("\nGuardado:", args.out)

    print("\nXML guardado en:", args.dump)


if __name__ == "__main__":
    main()
