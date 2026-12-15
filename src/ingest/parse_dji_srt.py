from __future__ import annotations
import re
import csv
import argparse
from pathlib import Path
import srt


# Busca en los subtítulas las coincidencias de forma [latitude] [longitude] [rel_alt, abs_alt]
RE_DJI_LAT = re.compile(r"\[latitude:\s*(?P<lat>-?\d+(?:\.\d+)?)\]", re.IGNORECASE)
RE_DJI_LON = re.compile(r"\[longitude:\s*(?P<lon>-?\d+(?:\.\d+)?)\]", re.IGNORECASE)
RE_DJI_REL_ALT = re.compile(r"\[rel_alt:\s*(?P<alt>-?\d+(?:\.\d+)?)", re.IGNORECASE)
RE_DJI_ABS_ALT = re.compile(r"\[abs_alt:\s*(?P<alt>-?\d+(?:\.\d+)?)", re.IGNORECASE)

#A revisar;
#RE_LATLON_DEC = re.compile(r"(?P<lat>-?\d{1,3}\.\d+)\s*[,;\s]\s*(?P<lon>-?\d{1,3}\.\d+)")
#RE_LAT_DMS = re.compile(r"(?P<lat_deg>\d{1,3})[°\s]+(?P<lat_min>\d{1,2})['\s]+(?P<lat_sec>\d{1,2}(?:\.\d+)?)[\"\s]*(?P<lat_hem>[NS])", re.I)
#RE_LON_DMS = re.compile(r"(?P<lon_deg>\d{1,3})[°\s]+(?P<lon_min>\d{1,2})['\s]+(?P<lon_sec>\d{1,2}(?:\.\d+)?)[\"\s]*(?P<lon_hem>[EOW])", re.I)
#RE_ALT = re.compile(r"(?:altitude|alt|height|h)\s*[:=]\s*(?P<alt>-?\d+(?:\.\d+)?)", re.I)
#Son  expresiones para buscar latitud, longitud y altitud en drones viejos 

# Convertir a decimal
def dms_to_dd(deg: float, minute: float, sec: float, hem: str) -> float:
    dd = float(deg) + float(minute) / 60.0 + float(sec) / 3600.0
    hem = hem.upper()
    if hem in ("S", "W"):
        dd = -dd
    return dd

# Extraer lat y lon de los subtítulos
def extract_latlon(text: str):
    mlat = RE_DJI_LAT.search(text)
    mlon = RE_DJI_LON.search(text)
    if mlat and mlon:
        lat = float(mlat.group("lat"))
        lon = float(mlon.group("lon"))
        return lat, lon
    # Formato decimal
    m = RE_LATLON_DEC.search(text)
    if m:
        lat = float(m.group("lat"))
        lon = float(m.group("lon"))
        if abs(lat) > 90 and abs(lon) <= 90:
            lat, lon = lon, lat
        if abs(lat) <= 90 and abs(lon) <= 180:
            return lat, lon

    # Formato DMS
    mlat = RE_LAT_DMS.search(text)
    mlon = RE_LON_DMS.search(text)
    if mlat and mlon:
        lat = dms_to_dd(mlat.group("lat_deg"), mlat.group("lat_min"), mlat.group("lat_sec"), mlat.group("lat_hem"))
        lon = dms_to_dd(mlon.group("lon_deg"), mlon.group("lon_min"), mlon.group("lon_sec"), mlon.group("lon_hem"))
        return lat, lon

    return None

# Extraer altitud
def extract_alt(text: str):
    m = RE_DJI_REL_ALT.search(text)
    if m:
        return float(m.group("alt"))
    m = RE_DJI_ABS_ALT.search(text)
    if m:
        return float(m.group("alt"))

    m = RE_ALT.search(text)
    if m:
        try:
            return float(m.group("alt"))
        except ValueError:
            return None
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--srt", required=True, type=Path)
    ap.add_argument("--out", default=Path("data/processed/gps_raw.csv"), type=Path)
    ap.add_argument("--unmatched", default=Path("data/processed/srt_unmatched.txt"), type=Path)
    args = ap.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.unmatched.parent.mkdir(parents=True, exist_ok=True)

    raw = args.srt.read_text(encoding="utf-8", errors="ignore")
    subs = list(srt.parse(raw))

    rows = []
    unmatched = []

    for sub in subs:
        t_s = sub.start.total_seconds()
        txt = sub.content.strip()

        ll = extract_latlon(txt)
        if not ll:
            unmatched.append(f"[t={t_s:.3f}s]\n{txt}\n---\n")
            continue

        lat, lon = ll
        alt = extract_alt(txt)
        rows.append((t_s, lat, lon, alt if alt is not None else ""))

    with args.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t_s", "lat", "lon", "alt_m"])
        w.writerows(rows)

    args.unmatched.write_text("".join(unmatched), encoding="utf-8")

    print(f"OK: {len(rows)} muestras GPS -> {args.out}")
    print(f"Unmatched: {len(unmatched)} bloques -> {args.unmatched}")


if __name__ == "__main__":
    main()
