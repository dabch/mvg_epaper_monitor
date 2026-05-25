"""Renders the 4-panel MVG monitor layout to a Pillow Image.

Panel layout (640 x 384):
  +------------------+------------------+
  |   Stop 1 (TL)    |   Stop 2 (TR)    |
  +------------------+------------------+
  |   Stop 3 (BL)    |   Weather  (BR)  |
  +------------------+------------------+
"""

import datetime
import os
import time

from PIL import Image, ImageDraw, ImageFont

# Display dimensions
WIDTH  = 640
HEIGHT = 384
PANEL_W = WIDTH  // 2   # 320
PANEL_H = HEIGHT // 2   # 192

PADDING = 4
HEADER_H = 22
ROW_H = 26

# Font Awesome 6 Free Solid – transport type icons keyed by MVG "mdi:*" string
_TRANSPORT_ICON: dict[str, str] = {
    "mdi:subway":          "\uf239",  # fa-train-subway  (U-Bahn)
    "mdi:subway-variant":  "\uf238",  # fa-train         (S-Bahn)
    "mdi:tram":            "\uf7da",  # fa-tram
    "mdi:bus":             "\uf207",  # fa-bus
    "mdi:train":           "\uf238",  # fa-train         (Bahn/regional)
    "mdi:taxi":            "\uf1ba",  # fa-taxi          (SEV)
    "mdi:ferry":           "\uf21a",  # fa-ship
}

# WMO weather-code → (short label, Font Awesome 6 Free Solid unicode)
_WMO: dict[int, tuple[str, str]] = {
    0:  ("Clear",           "\uf185"),  # fa-sun
    1:  ("Mainly clear",    "\uf185"),  # fa-sun
    2:  ("Partly cloudy",   "\uf6c4"),  # fa-cloud-sun
    3:  ("Overcast",        "\uf0c2"),  # fa-cloud
    45: ("Fog",             "\uf75f"),  # fa-smog
    48: ("Icing fog",       "\uf75f"),  # fa-smog
    51: ("Light drizzle",   "\uf73d"),  # fa-cloud-rain
    53: ("Drizzle",         "\uf73d"),
    55: ("Heavy drizzle",   "\uf73d"),
    61: ("Light rain",      "\uf73d"),
    63: ("Rain",            "\uf73d"),
    65: ("Heavy rain",      "\uf740"),  # fa-cloud-showers-heavy
    71: ("Light snow",      "\uf2dc"),  # fa-snowflake
    73: ("Snow",            "\uf2dc"),
    75: ("Heavy snow",      "\uf2dc"),
    77: ("Snow grains",     "\uf2dc"),
    80: ("Showers",         "\uf740"),
    81: ("Showers",         "\uf740"),
    82: ("Heavy showers",   "\uf740"),
    85: ("Snow showers",    "\uf2dc"),
    86: ("Heavy snow shr",  "\uf2dc"),
    95: ("Thunderstorm",    "\uf76c"),  # fa-cloud-bolt
    96: ("Thunder+hail",    "\uf76c"),
    99: ("Heavy thunder",   "\uf76c"),
}
_WMO_DEFAULT = ("Unknown", "\uf0c2")  # fa-cloud

# Default Font Awesome path (bundled in fonts/ next to this script)
_FA_DEFAULT = os.path.join(os.path.dirname(__file__), "fonts", "fa-solid-900.ttf")

_FALLBACK_REGULAR = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]
_FALLBACK_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def _find_font(preferred: str, fallbacks: list[str], size: int) -> ImageFont.FreeTypeFont:
    for path in [preferred] + fallbacks:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _load_fonts(font_regular: str, font_bold: str, font_awesome: str) -> dict:
    sizes = {"sm": 12, "md": 14, "lg": 16}
    fonts: dict = {}
    for label, size in sizes.items():
        fonts[f"reg_{label}"]  = _find_font(font_regular, _FALLBACK_REGULAR, size)
        fonts[f"bold_{label}"] = _find_font(font_bold,    _FALLBACK_BOLD,    size)
    # Font Awesome – one size for inline transport icons, one large for weather
    fonts["fa_inline"] = _find_font(font_awesome, [], 13)
    fonts["fa_weather"] = _find_font(font_awesome, [], 38)
    return fonts


def _truncate(text: str, draw: ImageDraw.ImageDraw, font, max_width: int) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    while len(text) > 0 and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def _draw_panel_border(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    draw.rectangle([x, y, x + PANEL_W - 1, y + PANEL_H - 1], outline=0, width=1)


def _draw_departures_panel(
    draw: ImageDraw.ImageDraw,
    fonts: dict,
    x: int,
    y: int,
    stop_config: dict,
    station_info: dict | None,
    departures: list[dict],
    error: str | None,
    grace_period_minutes: int = 0,
) -> None:
    _draw_panel_border(draw, x, y)

    # --- header ---
    name = station_info["name"] if station_info else stop_config["name"]
    draw.rectangle([x, y, x + PANEL_W - 1, y + HEADER_H], fill=0)
    header_text = _truncate(name, draw, fonts["bold_md"], PANEL_W - 2 * PADDING)
    draw.text((x + PADDING, y + (HEADER_H - 14) // 2), header_text,
              font=fonts["bold_md"], fill=255)

    content_y = y + HEADER_H + 2

    if error:
        draw.text((x + PADDING, content_y), error, font=fonts["reg_sm"], fill=0)
        return

    if not departures:
        draw.text((x + PADDING, content_y), "No departures", font=fonts["reg_sm"], fill=0)
        return

    now = time.time() + grace_period_minutes * 60
    max_rows = stop_config.get("max_departures", 6)

    # Column x-offsets (relative to panel x):
    #   [icon 14px] [line label, width measured] [destination …] [time right-aligned]
    col_icon = PADDING
    col_line = PADDING + 16
    line_font = fonts["bold_md"]
    # Measure the widest line label so col_dest accommodates 1–3 digit labels
    max_line_w = max(
        (int(draw.textlength(dep["line"], font=line_font)) for dep in departures[:max_rows]),
        default=22,
    )
    col_dest = col_line + max_line_w + 4
    col_time = PANEL_W - PADDING - 40
    dest_max_w = col_time - col_dest - 6

    for dep in departures[:max_rows]:
        if content_y + ROW_H > y + PANEL_H - 2:
            break

        minutes_until = int((dep["time"] - now) / 60)
        dep_time = datetime.datetime.fromtimestamp(dep["time"]).strftime("%H:%M")

        if minutes_until <= 0:
            min_label = "now"
        elif minutes_until < 60:
            min_label = f"{minutes_until}m"
        else:
            min_label = dep_time

        delay = dep.get("delay") or 0
        dest = dep["destination"]
        if dep.get("cancelled"):
            dest = "CANCELLED"
        if delay > 0:
            min_label = f"(+{delay}') {min_label}"

        dest_trunc = _truncate(dest, draw, fonts["reg_md"], dest_max_w)

        dest_font = fonts["reg_md"] if not dep.get("cancelled") else fonts["bold_md"]

        row_y = content_y + (ROW_H - 14) // 2

        # Transport type icon
        icon_char = _TRANSPORT_ICON.get(dep.get("icon", ""), "")
        if icon_char:
            draw.text((x + col_icon, row_y + 1), icon_char,
                      font=fonts["fa_inline"], fill=0)

        draw.text((x + col_line, row_y), dep["line"], font=line_font, fill=0)
        draw.text((x + col_dest, row_y), dest_trunc, font=dest_font, fill=0)

        min_w = draw.textlength(min_label, font=fonts["bold_sm"])
        draw.text((x + PANEL_W - PADDING - int(min_w), row_y),
                  min_label, font=fonts["bold_sm"], fill=0)

        content_y += ROW_H

        if content_y < y + PANEL_H - 2:
            draw.line([(x + 1, content_y - 1), (x + PANEL_W - 2, content_y - 1)],
                      fill=180, width=1)


def _draw_weather_panel(
    draw: ImageDraw.ImageDraw,
    fonts: dict,
    x: int,
    y: int,
    weather: list[dict],
    error: str | None,
) -> None:
    _draw_panel_border(draw, x, y)

    # --- header ---
    draw.rectangle([x, y, x + PANEL_W - 1, y + HEADER_H], fill=0)
    draw.text((x + PADDING, y + (HEADER_H - 14) // 2), "Weather",
              font=fonts["bold_md"], fill=255)

    if error or not weather:
        msg = error or "No weather data"
        draw.text((x + PADDING, y + HEADER_H + PADDING), msg,
                  font=fonts["reg_sm"], fill=0)
        return

    col_w = PANEL_W // 3        # ~106 px per day
    content_top = y + HEADER_H + PADDING

    for i, day in enumerate(weather[:3]):
        cx = x + i * col_w

        if i > 0:
            draw.line([(cx, y + HEADER_H + 2), (cx, y + PANEL_H - 2)], fill=0, width=1)

        try:
            dt = datetime.date.fromisoformat(day["date"])
            today = datetime.date.today()
            if dt == today:
                date_str = "Today"
            elif dt == today + datetime.timedelta(days=1):
                date_str = "Tomorrow"
            else:
                date_str = dt.strftime("%a %d")
        except (KeyError, ValueError):
            date_str = day.get("date", "?")

        wmo = day.get("weather_code", -1)
        label, icon_char = _WMO.get(wmo, _WMO_DEFAULT)
        t_max = day.get("max_temp")
        t_min = day.get("min_temp")
        temp_str = f"{t_max:.0f}/{t_min:.0f}°C" if t_max is not None else "—"

        center_x = cx + col_w // 2

        def draw_centered(text, font, row_y, *, col_center=center_x):
            w = draw.textlength(text, font=font)
            draw.text((col_center - w // 2, row_y), text, font=font, fill=0)

        # date label
        draw_centered(date_str, fonts["bold_sm"], content_top)

        # large weather icon centred in the column
        icon_bbox = fonts["fa_weather"].getbbox(icon_char)
        icon_w = icon_bbox[2] - icon_bbox[0]
        icon_x = center_x - icon_w // 2
        draw.text((icon_x, content_top + 16), icon_char,
                  font=fonts["fa_weather"], fill=0)

        # temperature below the icon
        draw_centered(temp_str, fonts["bold_md"], content_top + 58)

        # sunshine hours and precipitation
        sun_h = day.get("sunshine_hours")
        precip = day.get("precipitation_mm")

        row1_y = content_top + 76
        row2_y = content_top + 92

        if sun_h is not None:
            sun_icon = "\uf185"   # fa-sun
            sun_text = f"{sun_h:.0f}h"
            iw = int(draw.textlength(sun_icon, font=fonts["fa_inline"])) + 3
            tw = int(draw.textlength(sun_text, font=fonts["reg_sm"]))
            block_x = center_x - (iw + tw) // 2
            draw.text((block_x, row1_y), sun_icon, font=fonts["fa_inline"], fill=0)
            draw.text((block_x + iw, row1_y + 1), sun_text, font=fonts["reg_sm"], fill=0)

        if precip is not None:
            rain_icon = "\uf043"  # fa-droplet
            rain_text = f"{precip:.1f}mm"
            iw = int(draw.textlength(rain_icon, font=fonts["fa_inline"])) + 3
            tw = int(draw.textlength(rain_text, font=fonts["reg_sm"]))
            block_x = center_x - (iw + tw) // 2
            draw.text((block_x, row2_y), rain_icon, font=fonts["fa_inline"], fill=0)
            draw.text((block_x + iw, row2_y + 1), rain_text, font=fonts["reg_sm"], fill=0)


def render(
    stops: list[dict],
    stations: list[dict | None],
    departures_list: list[list[dict]],
    weather: list[dict],
    errors: list[str | None] | None = None,
    weather_error: str | None = None,
    grace_period_minutes: int = 0,
    font_regular: str = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    font_bold: str = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    font_awesome: str = _FA_DEFAULT,
) -> Image.Image:
    """Render the full 640×384 monitor image and return it."""
    im = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(im)
    fonts = _load_fonts(font_regular, font_bold, font_awesome)

    if errors is None:
        errors = [None] * len(stops)

    panel_positions = [
        (0,       0),        # top-left  → stop 0
        (PANEL_W, 0),        # top-right → stop 1
        (0,       PANEL_H),  # bot-left  → stop 2
    ]

    for i, (px, py) in enumerate(panel_positions):
        if i < len(stops):
            _draw_departures_panel(
                draw, fonts, px, py,
                stops[i],
                stations[i] if i < len(stations) else None,
                departures_list[i] if i < len(departures_list) else [],
                errors[i],
                grace_period_minutes=grace_period_minutes,
            )

    _draw_weather_panel(draw, fonts, PANEL_W, PANEL_H, weather, weather_error)

    # dividing lines on top of panel borders for crispness
    draw.line([(PANEL_W, 0), (PANEL_W, HEIGHT)], fill=0, width=2)
    draw.line([(0, PANEL_H), (WIDTH, PANEL_H)], fill=0, width=2)

    # "last updated" timestamp — bottom-right corner
    updated_str = "Updated " + datetime.datetime.now().strftime("%H:%M")
    uw = draw.textlength(updated_str, font=fonts["reg_sm"])
    draw.text((WIDTH - PADDING - int(uw), HEIGHT - PADDING - 12),
              updated_str, font=fonts["reg_sm"], fill=0)

    return im
