#!/usr/bin/python3
"""MVG departure monitor for Waveshare 7.5" e-paper display.

Usage:
  python3 mvg_monitor.py          # run on Pi with display attached
  python3 mvg_monitor.py --test   # save out.jpg and exit (no display needed)
"""

import datetime
import hashlib
import json
import sys
import time
import urllib.request
import urllib.error

from mvg import MvgApi, MvgApiError, TransportType
from PIL import Image

from config import STOPS, REFRESH_INTERVAL, GRACE_PERIOD_MINUTES, FONT_REGULAR, FONT_BOLD, FONT_AWESOME
from renderer import render

TEST_MODE = "--test" in sys.argv

# ---------------------------------------------------------------------------
# Display initialisation (skipped in test mode)
# ---------------------------------------------------------------------------

epd = None

if not TEST_MODE:
    try:
        import epd7in5
        epd = epd7in5.EPD()
        epd.init()
    except Exception as exc:
        print(f"Warning: could not initialise display ({exc}). Falling back to test mode.")
        TEST_MODE = True

# ---------------------------------------------------------------------------
# Data fetching helpers
# ---------------------------------------------------------------------------

def resolve_stations(stops: list[dict]) -> list[dict | None]:
    """Look up each stop by name once and return station info dicts."""
    resolved = []
    for stop in stops:
        try:
            info = MvgApi.station(stop["name"])
            if info is None:
                print(f"Warning: stop '{stop['name']}' not found in MVG database.")
            else:
                print(f"Resolved '{stop['name']}' → {info['id']}  "
                      f"({info['name']}, {info['place']})  "
                      f"lat={info['latitude']:.5f} lon={info['longitude']:.5f}")
            resolved.append(info)
        except MvgApiError as exc:
            print(f"Error resolving stop '{stop['name']}': {exc}")
            resolved.append(None)
    return resolved


def fetch_departures(stop: dict, station: dict | None) -> tuple[list[dict], str | None]:
    """Return (departures, error_string).  error_string is None on success."""
    if station is None:
        return [], f"Stop not found: {stop['name']}"
    try:
        deps = MvgApi._run(MvgApi.departures_async(
            station["id"],
            limit=stop.get("max_departures", 6) + 5,   # fetch a few extra for safety
            offset=stop.get("min_walk_minutes", 0),
            transport_types=stop.get("transport_types"),
        ))
        return deps, None
    except MvgApiError as exc:
        return [], str(exc)


def fetch_weather(lat: float, lon: float) -> tuple[list[dict], str | None]:
    """Fetch 3-day forecast from Open-Meteo. Returns (days, error_string)."""
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&daily=temperature_2m_max,temperature_2m_min,weathercode,"
        "sunshine_duration,precipitation_sum"
        "&timezone=Europe%2FBerlin&forecast_days=3"
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read())
        daily = data["daily"]
        days = [
            {
                "date": daily["time"][i],
                "max_temp": daily["temperature_2m_max"][i],
                "min_temp": daily["temperature_2m_min"][i],
                "weather_code": daily["weathercode"][i],
                "sunshine_hours": daily["sunshine_duration"][i] / 3600,
                "precipitation_mm": daily["precipitation_sum"][i],
            }
            for i in range(len(daily["time"]))
        ]
        return days, None
    except (urllib.error.URLError, KeyError, ValueError) as exc:
        return [], str(exc)


# ---------------------------------------------------------------------------
# Change detection
# ---------------------------------------------------------------------------

def _data_fingerprint(departures_list: list[list[dict]], weather: list[dict]) -> str:
    """Return an MD5 of the data rounded to minute-level timestamps."""
    deps_summary = [
        [
            {
                "t": d["time"] // 60,
                "l": d["line"],
                "dst": d["destination"],
                "dly": d.get("delay"),
                "cxl": d.get("cancelled"),
            }
            for d in deps
        ]
        for deps in departures_list
    ]
    payload = json.dumps({"deps": deps_summary, "weather": weather}, sort_keys=True)
    return hashlib.md5(payload.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main() -> None:
    print("Resolving stations…")
    stations = resolve_stations(STOPS)

    last_fingerprint: str | None = None

    while True:
        loop_start = time.monotonic()
        now_str = datetime.datetime.now().strftime("%H:%M:%S")

        # --- fetch departures ---
        departures_list: list[list[dict]] = []
        dep_errors: list[str | None] = []
        for stop, station in zip(STOPS, stations):
            deps, err = fetch_departures(stop, station)
            departures_list.append(deps)
            dep_errors.append(err)

        # --- fetch weather (use first successfully resolved station) ---
        weather: list[dict] = []
        weather_error: str | None = None
        for station in stations:
            if station is not None:
                weather, weather_error = fetch_weather(
                    station["latitude"], station["longitude"]
                )
                break
        else:
            weather_error = "No station resolved"

        # --- check for changes ---
        fingerprint = _data_fingerprint(departures_list, weather)
        if fingerprint == last_fingerprint:
            print(f"[{now_str}] No change.")
        else:
            last_fingerprint = fingerprint
            im = render(
                STOPS, stations, departures_list, weather,
                errors=dep_errors,
                weather_error=weather_error,
                grace_period_minutes=GRACE_PERIOD_MINUTES,
                font_regular=FONT_REGULAR,
                font_bold=FONT_BOLD,
                font_awesome=FONT_AWESOME,
            )

            if TEST_MODE:
                out_path = "out.jpg"
                im.convert("RGB").save(out_path)
                print(f"[{now_str}] Saved {out_path}")
                # break   # exit after one render in test mode
            else:
                epd.display(epd.getbuffer(im))
                print(f"[{now_str}] Display updated.")

        # if TEST_MODE:
        #     # we only get here if fingerprint matched on first run (unlikely)
        #     break

        elapsed = time.monotonic() - loop_start
        sleep_for = max(0.0, REFRESH_INTERVAL - elapsed)
        time.sleep(sleep_for)

    if epd is not None:
        epd.sleep()


if __name__ == "__main__":
    main()
