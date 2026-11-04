"""ICM-style weather card for ESL panels (PL/EN).

Fridge panel (~3.5″) that may refresh only twice a day: the chart still shows
a full hourly 48h outlook (like ICM; matches met.no hourly precip). Refresh cadence only decides how often
the PNG is regenerated — not how coarse the forecast should look.

Layout is box-based (exclusive rects, CSS-like bands/columns) so labels, scales,
and the plot never share pixels.

Pigments: red = static labels, precip bars, precip scale, day title bars
(white text on red); black = temps / temp line / axis dots; yellow = plot
fill only (+ sun in icons); white = grid lines on the yellow plot.

E-ink energy: power only while refreshing. Yellow plot fill is a bit heavier
per update than white, but idle between refreshes is ~0; BLE dominates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from ..image.palette import BLACK, RED, WHITE, YELLOW
from .errors import WeatherError
from .fonts import load_font
from .i18n import (
    WeatherLang,
    compass_label,
    condition_label,
    gust_label,
    precip_legend_label,
    temp_legend_label,
    today_label,
    weekday_short,
    wind_label,
)
from .icons import draw_condition_icon, draw_metric_icon
from .models import DayForecast, HourlyForecast, WeatherSnapshot

_FALLBACK_TZ = ZoneInfo("UTC")
_DAY_COLUMNS = 3
# Met.no hourly precip (`next_1_hours`) typically ends ~48–60h; keep the plot
# aligned with that so empty mm tails do not pad the chart.
_CHART_HOURS = 48
_GRID_HOURS = 12  # white vertical lines on the plot
_LABEL_HOURS = 6  # clock labels under the axis (``12``, ``18``, …)
_DOT_HOURS = 3  # black axis dots


@dataclass(frozen=True, slots=True)
class Box:
    """Exclusive axis-aligned content box."""

    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def inset(
        self, left: int = 0, top: int = 0, right: int = 0, bottom: int = 0
    ) -> Box:
        return Box(
            self.x + left,
            self.y + top,
            max(0, self.w - left - right),
            max(0, self.h - top - bottom),
        )

    def row(self, y: int, height: int) -> Box:
        return Box(self.x, self.y + y, self.w, height)

    def col(self, x: int, width: int) -> Box:
        return Box(self.x + x, self.y, width, self.h)

    def split_cols(self, count: int) -> list[Box]:
        if count < 1:
            return []
        col_w = max(1, self.w // count)
        boxes: list[Box] = []
        for index in range(count):
            x = self.x + index * col_w
            width = col_w if index < count - 1 else self.right - x
            boxes.append(Box(x, self.y, width, self.h))
        return boxes

    def split_rows(self, heights: list[int]) -> list[Box]:
        """Split into stacked rows; last row absorbs leftover pixels."""
        rows: list[Box] = []
        y = self.y
        for index, height in enumerate(heights):
            if index == len(heights) - 1:
                height = self.bottom - y
            rows.append(Box(self.x, y, self.w, max(0, height)))
            y += height
        return rows


def render_weather_png(
    snapshot: WeatherSnapshot,
    width: int,
    height: int,
    *,
    timezone: str | None = None,
    language: WeatherLang = "pl",
) -> bytes:
    """Render current conditions + ICM-like 48h chart + today/tomorrow."""
    if width < 64 or height < 64:
        raise WeatherError("Panel is too small for a weather layout")

    try:
        tz = ZoneInfo(timezone) if timezone else _FALLBACK_TZ
    except Exception:  # noqa: BLE001
        tz = _FALLBACK_TZ

    image = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(image)

    # Compact header + 3-day strip; chart (48h) takes the middle remainder.
    header_h = max(52, min(58, height * 30 // 100))
    days_h = max(42, min(48, height * 25 // 100))
    chart_h = height - header_h - days_h
    if chart_h < 48:
        days_h = max(38, days_h - (48 - chart_h))
        chart_h = height - header_h - days_h

    root = Box(0, 0, width, height)
    header_box, chart_box, days_box = root.split_rows([header_h, chart_h, days_h])

    now = _local_now(snapshot.observed_at, tz)
    days = tuple(snapshot.days[:_DAY_COLUMNS])
    day_dates = _day_dates(days, tz, now)

    _draw_header(draw, snapshot, header_box, now, language)
    _rule(draw, chart_box.y, width)
    _draw_icm_chart(
        draw,
        snapshot.hours,
        chart_box.inset(0, 1, 0, 0),
        tz,
        now,
        language,
    )
    _rule(draw, days_box.y, width)
    _draw_days(
        draw,
        days,
        day_dates,
        days_box.inset(0, 1, 0, 0),
        tz,
        now,
        language,
    )

    image = _snap_to_bwyr_sharp(image)
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _rule(draw: ImageDraw.ImageDraw, y: int, width: int) -> None:
    draw.line((0, y, width - 1, y), fill=BLACK, width=1)


def _draw_round_dot(draw: ImageDraw.ImageDraw, cx: int, cy: int) -> None:
    """Small round-looking mark on a low-DPI panel (plus, not a square)."""
    draw.point((cx, cy), fill=BLACK)
    draw.point((cx - 1, cy), fill=BLACK)
    draw.point((cx + 1, cy), fill=BLACK)
    draw.point((cx, cy - 1), fill=BLACK)
    draw.point((cx, cy + 1), fill=BLACK)
    draw.point((cx - 1, cy - 1), fill=BLACK)
    draw.point((cx + 1, cy - 1), fill=BLACK)
    draw.point((cx - 1, cy + 1), fill=BLACK)
    draw.point((cx + 1, cy + 1), fill=BLACK)


def _snap_to_bwyr_sharp(image: Image.Image) -> Image.Image:
    """Hard nearest-pigment snap — bias AA grays toward black for glyph weight."""
    palette = (BLACK, WHITE, YELLOW, RED)
    pixels = image.load()
    width, height = image.size
    for y in range(height):
        for x in range(width):
            r, g, b = pixels[x, y][:3]
            if max(r, g, b) - min(r, g, b) < 40:
                pixels[x, y] = BLACK if (r + g + b) < 560 else WHITE
                continue
            best = WHITE
            best_dist = 1 << 30
            for swatch in palette:
                dr = r - swatch[0]
                dg = g - swatch[1]
                db = b - swatch[2]
                dist = dr * dr + dg * dg + db * db
                if dist < best_dist:
                    best_dist = dist
                    best = swatch
            pixels[x, y] = best
    return image


def _draw_header(
    draw: ImageDraw.ImageDraw,
    snapshot: WeatherSnapshot,
    box: Box,
    now: datetime,
    lang: WeatherLang,
) -> None:
    # Tight margins — every pixel in the short header counts on 3.5″.
    inner = box.inset(2, 1, 6, 1)

    title_font = load_font(13, bold=True)
    # Current outdoor temperature from the weather entity (not today's high).
    temp_font = load_font(28, bold=False)
    label_font = load_font(12, bold=True)
    value_font = load_font(13)
    climate_font = load_font(14)  # 3-column metrics (dew/press/sun…)
    compass_font = load_font(15, bold=True)
    cond_font = load_font(11)

    # Icon + condition as one block, optically centered in the header column.
    icon_size = min(38, inner.h - 14)
    cond = condition_label(lang, snapshot.condition)
    cond_h = 11
    block_h = icon_size + 1 + cond_h
    icon_w = max(icon_size + 4, int(draw.textlength(cond, font=cond_font)) + 2)
    icon_col = Box(inner.right - icon_w, inner.y, icon_w, inner.h)
    text_col = inner.col(0, max(40, inner.w - icon_w - 6))

    title_box = text_col.row(0, 13)
    location = (snapshot.location_name or "").strip() or snapshot.entity_id
    if len(location) > 12:
        location = location[:11] + "…"
    title = f"{location}  ·  {_format_updated(now, lang)}"
    _text_in(
        draw,
        title_box,
        _fit_text(draw, title, title_font, title_box.w),
        title_font,
        BLACK,
        "lt",
    )

    # Icon+label near the top of the header (slightly above the title baseline).
    block_top = max(inner.y, title_box.y - 1)
    if block_top + block_h > inner.bottom:
        block_top = max(inner.y, inner.bottom - block_h)
    icon_cx = icon_col.x + icon_col.w // 2
    icon_cy = block_top + icon_size // 2
    draw_condition_icon(draw, snapshot.condition, icon_cx, icon_cy, icon_size)
    cond_box = Box(icon_col.x, block_top + icon_size + 1, icon_col.w, cond_h)
    _text_in(
        draw,
        cond_box,
        _fit_text(draw, cond, cond_font, cond_box.w),
        cond_font,
        BLACK,
        "mt",
    )

    # Current temp + 2×2 climate grid — nudged down for air under the title.
    body_top = 18
    temp_text = _format_temp(snapshot.temperature)
    temp_w = int(draw.textlength(temp_text, font=temp_font)) + 2
    temp_box = Box(text_col.x, text_col.y + body_top, temp_w, 28)
    _text_in(draw, temp_box, temp_text, temp_font, BLACK, "lt")

    grid_box = Box(
        temp_box.right + 4,
        temp_box.y,
        max(0, text_col.right - temp_box.right - 4),
        28,
    )
    _draw_climate_grid(
        draw, grid_box, _climate_cells(snapshot, now), climate_font
    )

    wind_box = Box(
        text_col.x,
        max(temp_box.bottom - 2, grid_box.bottom + 1),
        text_col.w,
        14,
    )
    if wind_box.bottom <= inner.bottom:
        _draw_wind_row(
            draw, snapshot, lang, wind_box, label_font, value_font, compass_font
        )


def _climate_cells(
    snapshot: WeatherSnapshot, now: datetime
) -> list[tuple[str, str]]:
    """Metric cells as ``(icon_kind, value)`` for a 3×2 grid.

    Columns: dew/humidity | pressure/UV | sunrise/sunset.
    Missing values still keep the slot so the sun column stays aligned.
    """
    pressure_value = "—"
    if snapshot.pressure is not None:
        unit = snapshot.pressure_unit or "hPa"
        pressure_value = f"{_format_number(snapshot.pressure)} {unit}"
    uv_value = (
        str(int(round(snapshot.uv_index)))
        if snapshot.uv_index is not None
        else "—"
    )
    return [
        (
            "dew",
            _format_temp(snapshot.dew_point)
            if snapshot.dew_point is not None
            else "—",
        ),
        ("pressure", pressure_value),
        ("sunrise", _format_clock(snapshot.sunrise_at, now)),
        (
            "humidity",
            f"{int(round(snapshot.humidity))}%"
            if snapshot.humidity is not None
            else "—",
        ),
        ("uv", uv_value),
        ("sunset", _format_clock(snapshot.sunset_at, now)),
    ]


def _format_clock(when: datetime | None, now: datetime) -> str:
    if when is None:
        return "—"
    local = when
    if local.tzinfo is None and now.tzinfo is not None:
        local = local.replace(tzinfo=now.tzinfo)
    elif now.tzinfo is not None:
        local = local.astimezone(now.tzinfo)
    return f"{local.hour:02d}:{local.minute:02d}"


def _draw_climate_grid(
    draw: ImageDraw.ImageDraw,
    box: Box,
    cells: list[tuple[str, str]],
    value_font: object,
) -> None:
    """Icon + black value in a 3×2 grid (dew/humid | press/UV | sun↑/sun↓)."""
    if not cells or box.w < 36 or box.h < 16:
        return
    cols = 3
    rows = 2
    cell_w = box.w // cols
    cell_h = box.h // rows
    icon_size = min(11, cell_h - 2)
    for index, (kind, value) in enumerate(cells):
        col = index % cols
        row = index // cols
        if row >= rows:
            break
        cell = Box(
            box.x + col * cell_w,
            box.y + row * cell_h,
            cell_w if col < cols - 1 else box.right - (box.x + col * cell_w),
            cell_h,
        )
        icon_cx = cell.x + icon_size // 2 + 1
        icon_cy = cell.y + cell.h // 2
        draw_metric_icon(draw, kind, icon_cx, icon_cy, icon_size, color=RED)
        cursor = float(icon_cx + icon_size // 2 + 3)
        baseline = float(cell.y + cell.h)  # +2px vs previous (-2)
        text = _fit_text(
            draw, value, value_font, max(0, cell.right - cursor)
        )
        if text:
            draw.text(
                (cursor, baseline),
                text,
                fill=BLACK,
                font=value_font,
                anchor="ls",
            )


def _draw_wind_row(
    draw: ImageDraw.ImageDraw,
    snapshot: WeatherSnapshot,
    lang: WeatherLang,
    box: Box,
    label_font: object,
    value_font: object,
    compass_font: object,
) -> None:
    baseline = float(box.y + box.h - 2)
    cursor = float(box.x)
    right = float(box.right)

    label = wind_label(lang).upper()
    draw.text(
        (cursor, baseline), label, fill=RED, font=label_font, anchor="ls"
    )
    cursor += draw.textlength(label, font=label_font) + 4

    degrees = _bearing_degrees(snapshot.wind_bearing)
    if degrees is not None and cursor + 28 < right:
        comp = compass_label(degrees)
        draw.text(
            (cursor, baseline), comp, fill=BLACK, font=compass_font, anchor="ls"
        )
        cursor += draw.textlength(comp, font=compass_font) + 3
        arrow_r = 8
        if cursor + arrow_r * 2 < right:
            _draw_wind_arrow(
                draw,
                int(cursor) + arrow_r,
                int(round(baseline - 6)),
                snapshot.wind_bearing,
                arrow_r,
                color=BLACK,
            )
            cursor += arrow_r * 2 + 5

    parts: list[str] = []
    unit = snapshot.wind_speed_unit or "km/h"
    if snapshot.wind_speed is not None:
        parts.append(f"{_format_number(snapshot.wind_speed)} {unit}")
    if snapshot.wind_gust_speed is not None:
        parts.append(
            f"{gust_label(lang)} {_format_number(snapshot.wind_gust_speed)}"
        )
    if not parts:
        return
    text = _fit_text(draw, "  ".join(parts), value_font, max(0, right - cursor))
    if text:
        draw.text(
            (cursor, baseline), text, fill=BLACK, font=value_font, anchor="ls"
        )


def _draw_icm_chart(
    draw: ImageDraw.ImageDraw,
    hours: tuple[HourlyForecast, ...],
    box: Box,
    tz: ZoneInfo,
    now: datetime,
    lang: WeatherLang,
) -> None:
    """ICM strip: left °C scale | plot | right mm scale; ticks under plot."""
    tick_h = 15  # +2px vs plot — room for hour labels under the axis
    body_h = max(8, box.h - tick_h)
    body_box, tick_box = box.split_rows([body_h, tick_h])

    window_end = now + timedelta(hours=_CHART_HOURS)
    dated = _hours_in_window(hours, now, window_end, tz)
    if len(dated) < 2:
        return

    temps = [h.temperature for h, _ in dated if h.temperature is not None]
    precip = [h.precipitation or 0.0 for h, _ in dated]
    if not temps:
        return
    t_min = min(temps)
    t_max = max(temps)
    if abs(t_max - t_min) < 0.5:
        t_max = t_min + 1.0
    p_max = max(max(precip), 1.0)

    scale_font = load_font(11, bold=True)
    tick_font = load_font(11)
    t_hi = f"{int(round(t_max))}°"
    t_lo = f"{int(round(t_min))}°"
    p_hi = _format_number(p_max)
    # [edge][labels][gap][plot][gap][labels][edge]
    # Extra side bezel for scale legends (°C / mm) — physical ESL frames often
    # eat 1–3 px; left scale is inward-aligned, right scale sits near the rim.
    _EDGE = 4
    _SCALE_GAP = 4
    left_label_w = max(
        int(draw.textlength("°C", font=scale_font)),
        int(draw.textlength(t_hi, font=scale_font)),
        int(draw.textlength(t_lo, font=scale_font)),
    )
    right_label_w = max(
        int(draw.textlength(precip_legend_label(lang), font=scale_font)),
        int(draw.textlength(p_hi, font=scale_font)),
        int(draw.textlength("0", font=scale_font)),
    )
    left_gutter = _EDGE + left_label_w + _SCALE_GAP
    right_gutter = _EDGE + right_label_w + _SCALE_GAP

    left_scale = Box(
        body_box.x + _EDGE, body_box.y, left_label_w, body_box.h
    )
    right_scale = Box(
        body_box.right - _EDGE - right_label_w,
        body_box.y,
        right_label_w,
        body_box.h,
    )
    plot_box = Box(
        body_box.x + left_gutter,
        body_box.y,
        max(8, body_box.w - left_gutter - right_gutter),
        body_box.h,
    )

    # Yellow only behind the plot (scales / tick labels stay on white).
    draw.rectangle(
        (
            plot_box.x,
            plot_box.y,
            plot_box.right - 1,
            plot_box.bottom - 1,
        ),
        fill=YELLOW,
    )

    # Left °C: right-aligned in the label column (8px before the plot).
    _text_in(
        draw, left_scale.row(0, 12), temp_legend_label(lang), scale_font, BLACK, "rt"
    )
    _text_in(draw, left_scale.row(13, 13), t_hi, scale_font, BLACK, "rt")
    _text_in(
        draw,
        Box(left_scale.x, left_scale.bottom - 13, left_scale.w, 13),
        t_lo,
        scale_font,
        BLACK,
        "rt",
    )

    # Right mm: left-aligned in the label column (8px after the plot).
    _text_in(
        draw,
        right_scale.row(0, 12),
        precip_legend_label(lang),
        scale_font,
        RED,
        "lt",
    )
    _text_in(draw, right_scale.row(13, 13), p_hi, scale_font, RED, "lt")
    _text_in(
        draw,
        Box(right_scale.x, right_scale.bottom - 13, right_scale.w, 13),
        "0",
        scale_font,
        RED,
        "lt",
    )

    def x_for(local: datetime) -> float:
        elapsed = (local - now).total_seconds()
        frac = max(0.0, min(1.0, elapsed / (_CHART_HOURS * 3600.0)))
        return plot_box.x + frac * plot_box.w

    def x_px(local: datetime) -> int:
        # Clamp into the plot so the final 48h mark still gets a visible dot.
        xi = int(round(x_for(local)))
        return max(plot_box.x, min(xi, plot_box.right - 1))

    # White horizontal guides on the yellow plot.
    for frac in (0.25, 0.50, 0.75):
        y = int(round(plot_box.y + frac * (plot_box.h - 1)))
        draw.line(
            (plot_box.x, y, plot_box.right - 1, y), fill=WHITE, width=1
        )

    # White vertical grid every 12h.
    for hour_offset in range(0, _CHART_HOURS + 1, _GRID_HOURS):
        local = now + timedelta(hours=hour_offset)
        xi = x_px(local)
        draw.line(
            (xi, plot_box.y, xi, plot_box.bottom - 1), fill=WHITE, width=1
        )

    # Black axis dots every 3h (including the last 48h mark).
    for hour_offset in range(0, _CHART_HOURS + 1, _DOT_HOURS):
        local = now + timedelta(hours=hour_offset)
        _draw_round_dot(draw, x_px(local), plot_box.bottom - 2)

    # Red precip bars: at most one hour-slot wide with a 1px gap (no overlap).
    hour_pitch = plot_box.w / float(_CHART_HOURS)
    bar_w = max(1, int(hour_pitch) - 1)
    for hour, local in dated:
        amount = hour.precipitation or 0.0
        if amount <= 0.05:
            continue
        xi = x_px(local)
        bar_h = max(2, int((amount / p_max) * (plot_box.h * 0.45)))
        left = xi - bar_w // 2
        right = left + bar_w - 1
        draw.rectangle(
            (
                left,
                plot_box.bottom - bar_h,
                right,
                plot_box.bottom - 1,
            ),
            fill=RED,
        )

    # Temperature polyline (black).
    points: list[tuple[float, float]] = []
    for hour, local in dated:
        if hour.temperature is None:
            continue
        norm = (hour.temperature - t_min) / (t_max - t_min)
        y = plot_box.bottom - 1 - (norm * (plot_box.h * 0.78) + plot_box.h * 0.10)
        points.append((float(x_px(local)), y))
    if len(points) >= 2:
        draw.line(points, fill=BLACK, width=2)

    # Short hour labels every 6h (``12``, ``18``, …), centered on axis dots.
    label_left = box.x + 1
    label_right = box.right - 1
    for hour_offset in range(0, _CHART_HOURS + 1, _LABEL_HOURS):
        local = now + timedelta(hours=hour_offset)
        label = f"{local.hour:02d}"
        lw = draw.textlength(label, font=tick_font)
        xi = x_px(local)
        tx = xi - lw / 2
        if tx < label_left:
            tx = label_left
        if tx + lw > label_right:
            tx = label_right - lw
        _text_in(
            draw,
            Box(int(round(tx)), tick_box.y, int(lw) + 1, tick_box.h),
            label,
            tick_font,
            BLACK,
            "lt",
        )


def _draw_days(
    draw: ImageDraw.ImageDraw,
    days: tuple[DayForecast, ...],
    day_dates: list[date],
    box: Box,
    tz: ZoneInfo,
    today: datetime,
    lang: WeatherLang,
) -> None:
    """Day cards: red title bar + white label; centered icon + hi°/lo°."""
    if not days:
        _text_in(draw, box.inset(4, 4), "—", load_font(14), BLACK, "lt")
        return

    columns = min(_DAY_COLUMNS, max(len(day_dates), 1))
    cols = box.split_cols(columns)
    title_font = load_font(13, bold=True)
    temp_font = load_font(16, bold=True)
    bar_h = min(14, max(12, box.h // 3))

    for index, col in enumerate(cols):
        if index > 0:
            draw.line(
                (col.x, box.y, col.x, box.bottom - 1), fill=BLACK, width=1
            )
        day = days[index] if index < len(days) else None
        if day is None:
            continue

        title_box = col.row(0, bar_h)
        draw.rectangle(
            (
                title_box.x,
                title_box.y,
                title_box.right - 1,
                title_box.bottom - 1,
            ),
            fill=RED,
        )
        _text_in(
            draw,
            title_box,
            _day_label(day.when, tz, today, lang),
            title_font,
            WHITE,
            "mm",
        )

        body = Box(
            col.x,
            title_box.bottom,
            col.w,
            max(0, col.bottom - title_box.bottom),
        ).inset(2, 2, 2, 1)
        if body.h < 8:
            continue

        # partlycloudy: sun at cy-r/4 with rays to ~(0.7r+ray) above that.
        icon_size = min(16, max(12, body.h - 8), body.w // 3)
        high = _format_temp_short(day.temperature)
        low = _format_temp_short(day.templow)
        if high and low:
            text = f"{high}°/{low}°"
        else:
            lone = high or low
            text = f"{lone}°" if lone else "—"
        text_w = int(draw.textlength(text, font=temp_font))
        gap = 3
        group_w = icon_size + gap + text_w
        group_x = body.x + max(0, (body.w - group_w) // 2)
        icon_cx = group_x + icon_size // 2
        r = max(4, icon_size // 2)
        sun_top = int(0.25 * r + 0.7 * r + 2 + max(2, int(0.7 * r) // 5))
        icon_cy = body.y + sun_top + 1
        if icon_cy + r > body.bottom - 1:
            icon_cy = body.bottom - 1 - r
        draw_condition_icon(draw, day.condition, icon_cx, icon_cy, icon_size)
        temp_box = Box(
            group_x + icon_size + gap,
            body.y,
            text_w + 2,
            body.h,
        )
        _text_in(draw, temp_box, text, temp_font, BLACK, "lm")


def _hours_in_window(
    hours: tuple[HourlyForecast, ...],
    start: datetime,
    end: datetime,
    tz: ZoneInfo,
) -> list[tuple[HourlyForecast, datetime]]:
    out: list[tuple[HourlyForecast, datetime]] = []
    for hour in hours:
        local = _as_local(hour.when, tz)
        if local is None:
            continue
        if local < start - timedelta(minutes=30) or local > end:
            continue
        out.append((hour, local))
    out.sort(key=lambda item: item[1])
    return out


def _day_dates(
    days: tuple[DayForecast, ...],
    tz: ZoneInfo,
    today: datetime,
) -> list[date]:
    dates: list[date] = []
    for day in days[:_DAY_COLUMNS]:
        local = _as_local(day.when, tz)
        if local is not None:
            dates.append(local.date())
    if dates:
        return dates
    start = today.date()
    return [start + timedelta(days=i) for i in range(_DAY_COLUMNS)]


def _text_in(
    draw: ImageDraw.ImageDraw,
    box: Box,
    text: str,
    font: object,
    fill: tuple[int, int, int],
    anchor: str,
) -> None:
    if not text or box.w <= 0 or box.h <= 0:
        return
    if anchor == "lt":
        draw.text((box.x, box.y), text, fill=fill, font=font)
    elif anchor == "rt":
        width = draw.textlength(text, font=font)
        draw.text((box.right - width, box.y), text, fill=fill, font=font)
    elif anchor == "mt":
        width = draw.textlength(text, font=font)
        draw.text(
            (box.x + (box.w - width) / 2, box.y), text, fill=fill, font=font
        )
    elif anchor == "mm":
        draw.text(
            (box.x + box.w / 2, box.y + box.h / 2),
            text,
            fill=fill,
            font=font,
            anchor="mm",
        )
    elif anchor == "lm":
        draw.text(
            (box.x, box.y + box.h / 2),
            text,
            fill=fill,
            font=font,
            anchor="lm",
        )
    else:
        draw.text((box.x, box.y), text, fill=fill, font=font)


def _draw_wind_arrow(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    bearing: float | str | None,
    radius: int,
    *,
    color: tuple[int, int, int] = BLACK,
) -> None:
    degrees = _bearing_degrees(bearing)
    if degrees is None:
        return
    radians = math.radians(degrees + 180.0)
    tip_x = cx + radius * math.sin(radians)
    tip_y = cy - radius * math.cos(radians)
    tail_x = cx - radius * 0.7 * math.sin(radians)
    tail_y = cy + radius * 0.7 * math.cos(radians)
    width = max(2, radius // 3)
    draw.line((tail_x, tail_y, tip_x, tip_y), fill=color, width=width)
    head = max(3, radius // 2)
    for angle in (radians + math.radians(145), radians - math.radians(145)):
        draw.line(
            (
                tip_x,
                tip_y,
                tip_x + head * math.sin(angle),
                tip_y - head * math.cos(angle),
            ),
            fill=color,
            width=width,
        )


def _bearing_degrees(bearing: float | str | None) -> float | None:
    if bearing is None:
        return None
    if isinstance(bearing, (int, float)):
        return float(bearing) % 360.0
    text = str(bearing).strip().upper()
    compass = {
        "N": 0,
        "NE": 45,
        "E": 90,
        "SE": 135,
        "S": 180,
        "SW": 225,
        "W": 270,
        "NW": 315,
    }
    if text in compass:
        return float(compass[text])
    try:
        return float(text) % 360.0
    except ValueError:
        return None


def _day_label(
    when: datetime | None,
    tz: ZoneInfo,
    today: datetime,
    lang: WeatherLang,
) -> str:
    local = _as_local(when, tz)
    if local is None:
        return "—"
    if local.date() == today.date():
        return today_label(lang)
    return weekday_short(lang, local.weekday())


def _format_updated(now: datetime, lang: WeatherLang) -> str:
    """Compact stamp: ``akt. 12:00, 25 paź`` / ``upd. 12:00, 25 Oct``.

    ``akt.`` = aktualizacja (abbreviation with required period); comma separates
    clock time from the day+month, matching common Polish UI copy.
    """
    months_pl = (
        "sty",
        "lut",
        "mar",
        "kwi",
        "maj",
        "cze",
        "lip",
        "sie",
        "wrz",
        "paź",
        "lis",
        "gru",
    )
    time_part = f"{now.hour:02d}:{now.minute:02d}"
    if lang == "pl":
        return f"akt. {time_part}, {now.day} {months_pl[now.month - 1]}"
    if _supports_minus_fmt():
        day_part = now.strftime("%-d %b")
    else:
        day_part = now.strftime("%d %b")
    return f"upd. {time_part}, {day_part}"


def _format_temp(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{int(round(value))}°"


def _format_temp_short(value: float | None) -> str | None:
    if value is None:
        return None
    return str(int(round(value)))


def _format_number(value: float) -> str:
    if abs(value - round(value)) < 0.05:
        return str(int(round(value)))
    return f"{value:.0f}" if abs(value) >= 10 else f"{value:.1f}"


def _fit_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: object,
    max_width: float,
) -> str:
    if max_width <= 0:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    trimmed = text
    while trimmed and draw.textlength(trimmed + "…", font=font) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed + "…") if trimmed else ""


def _as_local(when: datetime | None, tz: ZoneInfo) -> datetime | None:
    if when is None:
        return None
    return when.astimezone(tz) if when.tzinfo else when.replace(tzinfo=tz)


def _local_now(observed: datetime | None, tz: ZoneInfo) -> datetime:
    if observed is not None:
        return (
            observed.astimezone(tz)
            if observed.tzinfo
            else observed.replace(tzinfo=tz)
        )
    return datetime.now(tz)


def _supports_minus_fmt() -> bool:
    try:
        datetime(2026, 1, 5).strftime("%-d")
        return True
    except ValueError:
        return False
