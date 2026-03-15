"""Renders the 4-panel MVG monitor layout to a Pillow Image.

Panel layout (640 x 384):
  +------------------+------------------+
  |   Stop 1 (TL)    |   Stop 2 (TR)    |
  +------------------+------------------+
  |   Stop 3 (BL)    |   Weather  (BR)  |
  +------------------+------------------+
"""

import datetime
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

# WMO weather-code → short label
WMO_LABELS = {
    0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Icing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunder+hail", 99: "Heavy thunder",
}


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


def _load_fonts(font_regular: str, font_bold: str) -> dict:
    sizes = {"sm": 12, "md": 14, "lg": 16}
    fonts = {}
    for label, size in sizes.items():
        fonts[f"reg_{label}"]  = _find_font(font_regular, _FALLBACK_REGULAR, size)
        fonts[f"bold_{label}"] = _find_font(font_bold,    _FALLBACK_BOLD,    size)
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

    now = time.time()
    max_rows = stop_config.get("max_departures", 6)
    # column x-offsets (relative to panel x)
    col_line = PADDING            # line label
    col_dest = PADDING + 36       # destination
    col_time = PANEL_W - PADDING - 40  # HH:MM
    dest_max_w = col_time - col_dest - 6

    for dep in departures[:max_rows]:
        if content_y + ROW_H > y + PANEL_H - 2:
            break

        minutes_until = int((dep["time"] - now) / 60)
        dep_time = datetime.datetime.fromtimestamp(dep["time"]).strftime("%H:%M")

        # minutes label: "now" / "Xm" / time if > 60min
        if minutes_until <= 0:
            min_label = "now"
        elif minutes_until < 60:
            min_label = f"{minutes_until}m"
        else:
            min_label = dep_time

        # delay indicator appended to destination if non-zero
        delay = dep.get("delay") or 0
        dest = dep["destination"]
        if dep.get("cancelled"):
            dest = "CANCELLED"
        elif delay > 0:
            dest = f"{dest} +{delay}'"

        dest_trunc = _truncate(dest, draw, fonts["reg_md"], dest_max_w)

        line_font = fonts["bold_md"]
        dest_font = fonts["reg_md"] if not dep.get("cancelled") else fonts["bold_md"]

        row_y = content_y + (ROW_H - 14) // 2

        draw.text((x + col_line, row_y), dep["line"], font=line_font, fill=0)
        draw.text((x + col_dest, row_y), dest_trunc, font=dest_font, fill=0)

        # right-align the minutes label
        min_w = draw.textlength(min_label, font=fonts["bold_sm"])
        draw.text((x + PANEL_W - PADDING - int(min_w), row_y),
                  min_label, font=fonts["bold_sm"], fill=0)

        content_y += ROW_H

        # subtle row separator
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

    col_w = PANEL_W // 3  # ~106 px per day
    content_top = y + HEADER_H + PADDING

    for i, day in enumerate(weather[:3]):
        cx = x + i * col_w

        # vertical separator between columns
        if i > 0:
            draw.line([(cx, y + HEADER_H + 2), (cx, y + PANEL_H - 2)], fill=0, width=1)

        # parse date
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

        condition = WMO_LABELS.get(day.get("weather_code", -1), "Unknown")
        t_max = day.get("max_temp")
        t_min = day.get("min_temp")
        temp_str = f"{t_max:.0f}/{t_min:.0f}°C" if t_max is not None else "—"

        center_x = cx + col_w // 2

        def draw_centered(text, font, row_y):
            w = draw.textlength(text, font=font)
            draw.text((center_x - w // 2, row_y), text, font=font, fill=0)

        draw_centered(date_str, fonts["bold_sm"], content_top)
        draw_centered(_truncate(condition, draw, fonts["reg_sm"], col_w - 4),
                      fonts["reg_sm"], content_top + 18)
        draw_centered(temp_str, fonts["bold_md"], content_top + 36)


def render(
    stops: list[dict],
    stations: list[dict | None],
    departures_list: list[list[dict]],
    weather: list[dict],
    errors: list[str | None] | None = None,
    weather_error: str | None = None,
    font_regular: str = "/usr/share/fonts/truetype/lato/Lato-Light.ttf",
    font_bold: str = "/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
) -> Image.Image:
    """Render the full 640×384 monitor image and return it."""
    im = Image.new("L", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(im)
    fonts = _load_fonts(font_regular, font_bold)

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
            )

    _draw_weather_panel(draw, fonts, PANEL_W, PANEL_H, weather, weather_error)

    # draw the two dividing lines on top of panel borders for crispness
    draw.line([(PANEL_W, 0), (PANEL_W, HEIGHT)], fill=0, width=2)
    draw.line([(0, PANEL_H), (WIDTH, PANEL_H)], fill=0, width=2)

    return im
