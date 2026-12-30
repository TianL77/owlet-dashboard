"""Feed-volume units for logging, display, PDFs, and legacy SQLite rows.

Bottle amounts are stored as millilitres in ``care_events.amount_ml``. New rows
also record ``amount_unit='ml'``. Older rows may omit the unit (treat as ml) or
mark ``amount_unit='oz'``; those ounce values convert on read with
``ML_PER_US_FL_OZ`` and round to a whole millilitre. Writes never rewrite
existing rows.
"""

from __future__ import annotations

import json
from typing import Any

from app.feed_window import feed_window_js_payload

# US fluid ounce, matching the conversion the dashboard used when it displayed oz.
ML_PER_US_FL_OZ = 29.5735
FEED_VOLUME_UNIT_ML = "ml"
FEED_VOLUME_UNIT_OZ = "oz"
FEED_VOLUME_OZ_ALIASES = frozenset({"oz", "ounce", "ounces", "fl oz", "fl. oz"})

# Newborn-to-young-infant bottle range. Whole millilitres, 5 ml steps.
FEED_VOLUME_MIN_ML = 10
FEED_VOLUME_MAX_ML = 240
FEED_VOLUME_STEP_ML = 5
FEED_VOLUME_DEFAULT_ML = 90
FEED_VOLUME_QUICK_ADD_ML = (30, 60, 90, 120, 150)
FEED_TOPUP_MIN_ML = 5
FEED_TOPUP_DEFAULT_ML = 50
FEED_TOPUP_QUICK_ADD_ML = (20, 30, 50, 60, 90)
FEED_THICKENER_MIN_ML = 1
FEED_THICKENER_MAX_ML = 30
FEED_THICKENER_DEFAULT_ML = 5
FEED_THICKENER_NAME_MAX_CHARS = 40
FEED_THICKENER_QUICK_NAMES = ("Nutilis", "thickener")
# Generous safety cap for free-text feed notes. Over-limit notes are rejected,
# never silently truncated. SQLite TEXT already stores unbounded strings.
FEED_NOTE_MAX_CHARS = 4000
FEED_NOTE_TEXTAREA_MIN_HEIGHT_PX = 72
FEED_NOTE_TEXTAREA_MAX_HEIGHT_PX = 220
FEED_NOTE_QUICK_PHRASES = (
    "Spit up",
    "Extra top-up",
    "Restless after feed",
    "Reflux",
)
CARE_EVENT_THICKENER_ML_COLUMN = "thickener_ml"
CARE_EVENT_THICKENER_NAME_COLUMN = "thickener_name"
# API still accepts the historical upper bound so older clients keep working.
FEED_VOLUME_API_MAX_ML = 500
FEED_VOLUME_DOT_REFERENCE_ML = 120
FEED_VOLUME_DOT_FALLBACK_ML = 60
FEED_VOLUME_DISPLAY_SUFFIX = "ml"
FEED_NEAR_DIP_MINUTES = 30
PDF_LOGGED_FEEDS_TITLE = "Logged feeds"
PDF_FEED_AMOUNT_HEADER = "Amount (ml)"
FEED_SESSION_GAP_MINUTES = 15
PDF_FEED_SESSION_TOPUP_LABEL = "top-up"

CARE_EVENT_AMOUNT_UNIT_COLUMN = "amount_unit"


def normalize_amount_unit(value: object) -> str:
    text = str(value or "").strip().lower()
    if text in FEED_VOLUME_OZ_ALIASES:
        return FEED_VOLUME_UNIT_OZ
    return FEED_VOLUME_UNIT_ML


def ounces_to_ml(ounces: float) -> int:
    return int(round(float(ounces) * ML_PER_US_FL_OZ))


def stored_amount_to_ml(amount: object, unit: object = None) -> float | None:
    """Return millilitres for a stored care-event amount.

    ``amount_unit`` of oz/ounce converts with ``ML_PER_US_FL_OZ``. A missing
    unit means the value is already millilitres, which is how every row written
    by this app has been stored.
    """
    if amount is None or amount == "":
        return None
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    if normalize_amount_unit(unit) == FEED_VOLUME_UNIT_OZ:
        return float(ounces_to_ml(value))
    return value


def parse_feed_amount_ml(payload: dict[str, Any] | None) -> float | None:
    """Read a create-event payload as millilitres.

    Prefers ``amount_ml``. ``amount_oz`` is accepted for legacy clients and
    converted. Values outside ``(0, FEED_VOLUME_API_MAX_ML]`` are dropped.
    """
    data = payload or {}
    amount_ml = data.get("amount_ml")
    if isinstance(amount_ml, (int, float)) and not isinstance(amount_ml, bool):
        millilitres = float(amount_ml)
        if 0 < millilitres <= FEED_VOLUME_API_MAX_ML:
            return round(millilitres, 1)
        return None
    amount_oz = data.get("amount_oz")
    if isinstance(amount_oz, (int, float)) and not isinstance(amount_oz, bool):
        millilitres = float(ounces_to_ml(float(amount_oz)))
        if 0 < millilitres <= FEED_VOLUME_API_MAX_ML:
            return millilitres
    return None


def clamp_feed_volume_ml(value: object, *, snap: bool = True) -> int | None:
    try:
        millilitres = float(value)
    except (TypeError, ValueError):
        return None
    if not millilitres or millilitres != millilitres:  # NaN
        return None
    rounded = int(round(millilitres))
    if snap:
        stepped = int(round(rounded / FEED_VOLUME_STEP_ML) * FEED_VOLUME_STEP_ML)
        rounded = stepped
    if rounded < FEED_VOLUME_MIN_ML or rounded > FEED_VOLUME_MAX_ML:
        return None
    return rounded


def format_feed_ml(amount_ml: object) -> str:
    millilitres = stored_amount_to_ml(amount_ml, FEED_VOLUME_UNIT_ML)
    if millilitres is None:
        return ""
    return f"{int(round(millilitres))} {FEED_VOLUME_DISPLAY_SUFFIX}"


def feed_event_amount_ml(event: dict[str, Any] | None) -> float | None:
    if not event:
        return None
    return stored_amount_to_ml(event.get("amount_ml"), event.get("amount_unit"))


def format_feed_event_amount(event: dict[str, Any] | None) -> str:
    millilitres = feed_event_amount_ml(event)
    if millilitres is None:
        return ""
    return format_feed_ml(millilitres)


def parse_thickener_ml(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    millilitres = float(value)
    if FEED_THICKENER_MIN_ML <= millilitres <= FEED_THICKENER_MAX_ML:
        return round(millilitres, 1)
    return None


def parse_thickener_name(value: object) -> str:
    return str(value or "").strip()[:FEED_THICKENER_NAME_MAX_CHARS]


def parse_feed_note(value: object) -> str:
    """Return a feed note, or raise ValueError when it exceeds the safety cap."""
    text = "" if value is None else str(value)
    if len(text) > FEED_NOTE_MAX_CHARS:
        raise ValueError(
            f"note is too long (max {FEED_NOTE_MAX_CHARS} characters)"
        )
    return text


def format_thickener(event: dict[str, Any] | None) -> str:
    if not event:
        return ""
    amount = event.get("thickener_ml")
    name = parse_thickener_name(event.get("thickener_name"))
    try:
        millilitres = float(amount) if amount is not None else None
    except (TypeError, ValueError):
        millilitres = None
    if millilitres is None or millilitres <= 0:
        return name
    label = name or "thickener"
    return f"{int(round(millilitres))} {FEED_VOLUME_DISPLAY_SUFFIX} {label}"


def format_feed_event_summary(event: dict[str, Any] | None) -> str:
    """Human-readable feed line for UI, evening reports, and PDFs."""
    if not event:
        return ""
    method = str(event.get("method") or "").strip()
    amount = format_feed_event_amount(event)
    duration = event.get("duration_min")
    try:
        minutes = int(round(float(duration))) if duration is not None else None
    except (TypeError, ValueError):
        minutes = None
    thickener = format_thickener(event)
    note = str(event.get("note") or "").strip()
    parts: list[str] = []
    if method == "nursing" or (minutes and method != "bottle"):
        nursing = "nursing"
        if minutes:
            nursing += f" {minutes} min"
        parts.append(nursing)
        if amount:
            parts.append(f"bottle top-up {amount}")
    elif method == "solids":
        parts.append("solids")
    else:
        parts.append("bottle")
        if amount:
            parts.append(amount)
        if minutes:
            parts.append(f"{minutes} min")
    if thickener:
        parts.append(thickener)
    if note:
        parts.append(note)
    return " · ".join(parts)


def feed_units_js_payload() -> dict[str, Any]:
    return {
        "mlPerOz": ML_PER_US_FL_OZ,
        "unitMl": FEED_VOLUME_UNIT_ML,
        "unitOz": FEED_VOLUME_UNIT_OZ,
        "minMl": FEED_VOLUME_MIN_ML,
        "maxMl": FEED_VOLUME_MAX_ML,
        "stepMl": FEED_VOLUME_STEP_ML,
        "defaultMl": FEED_VOLUME_DEFAULT_ML,
        "quickAddMl": list(FEED_VOLUME_QUICK_ADD_ML),
        "topUpMinMl": FEED_TOPUP_MIN_ML,
        "topUpDefaultMl": FEED_TOPUP_DEFAULT_ML,
        "topUpQuickAddMl": list(FEED_TOPUP_QUICK_ADD_ML),
        "thickenerMinMl": FEED_THICKENER_MIN_ML,
        "thickenerMaxMl": FEED_THICKENER_MAX_ML,
        "thickenerDefaultMl": FEED_THICKENER_DEFAULT_ML,
        "thickenerQuickNames": list(FEED_THICKENER_QUICK_NAMES),
        "noteMaxChars": FEED_NOTE_MAX_CHARS,
        "noteQuickPhrases": list(FEED_NOTE_QUICK_PHRASES),
        "noteTextareaMinHeightPx": FEED_NOTE_TEXTAREA_MIN_HEIGHT_PX,
        "noteTextareaMaxHeightPx": FEED_NOTE_TEXTAREA_MAX_HEIGHT_PX,
        "apiMaxMl": FEED_VOLUME_API_MAX_ML,
        "dotReferenceMl": FEED_VOLUME_DOT_REFERENCE_ML,
        "dotFallbackMl": FEED_VOLUME_DOT_FALLBACK_ML,
        "suffix": FEED_VOLUME_DISPLAY_SUFFIX,
        "storageMlKey": "owletFeedMl",
        "storageOzKey": "owletFeedOz",
        "nearDipMinutes": FEED_NEAR_DIP_MINUTES,
        "feedKind": "Feeding",
        **feed_window_js_payload(),
    }


def feed_units_boot_script() -> str:
    payload = json.dumps(feed_units_js_payload())
    return f"""<script>
(function () {{
  var units = {payload};
  window.OWLET_FEED = units;
  function asNumber(value) {{
    var n = Number(value);
    return isFinite(n) ? n : null;
  }}
  function unitIsOz(unit) {{
    var text = String(unit || '').trim().toLowerCase();
    return text === 'oz' || text === 'ounce' || text === 'ounces' || text === 'fl oz' || text === 'fl. oz';
  }}
  window.owletFeedAmountMl = function (eventOrAmount, unit) {{
    var amount = eventOrAmount;
    var amountUnit = unit;
    if (eventOrAmount && typeof eventOrAmount === 'object') {{
      amount = eventOrAmount.amount_ml;
      amountUnit = eventOrAmount.amount_unit;
    }}
    var value = asNumber(amount);
    if (value == null || value <= 0) return null;
    if (unitIsOz(amountUnit)) return Math.round(value * units.mlPerOz);
    return value;
  }};
  window.owletFormatFeedMl = function (eventOrAmount, unit) {{
    var ml = window.owletFeedAmountMl(eventOrAmount, unit);
    if (ml == null) return '';
    return Math.round(ml) + ' ' + units.suffix;
  }};
  window.owletClampFeedMl = function (value) {{
    var n = asNumber(value);
    if (n == null) return null;
    var rounded = Math.round(n);
    var stepped = Math.round(rounded / units.stepMl) * units.stepMl;
    if (stepped < units.minMl || stepped > units.maxMl) return null;
    return stepped;
  }};
  window.owletClampTopUpMl = function (value) {{
    var n = asNumber(value);
    if (n == null) return null;
    var rounded = Math.round(n);
    var stepped = Math.round(rounded / units.stepMl) * units.stepMl;
    if (stepped < units.topUpMinMl || stepped > units.maxMl) return null;
    return stepped;
  }};
  function parseFeedTime(value) {{
    if (!value) return null;
    var stamp = Date.parse(value);
    return isFinite(stamp) ? stamp : null;
  }}
  function pad2(value) {{
    return String(value).padStart(2, '0');
  }}
  function clockText(ms) {{
    var date = new Date(ms);
    return pad2(date.getHours()) + ':' + pad2(date.getMinutes());
  }}
  window.owletFeedWindow = function (feed) {{
    if (!feed) return null;
    var start = parseFeedTime(feed.at);
    if (start == null) return null;
    var storedEnd = parseFeedTime(feed.ends_at);
    var duration = asNumber(feed.duration_min);
    var maxMin = units.durationMaxMinutes || 180;
    var minMin = units.durationMinMinutes || 0.1;
    if (duration != null && (duration < minMin || duration > maxMin)) duration = null;
    var now = Date.now();
    if (storedEnd != null && storedEnd > start) {{
      var storedMinutes = duration != null ? duration : Math.round(((storedEnd - start) / 60000) * 10) / 10;
      return {{
        start: start, end: storedEnd, durationMin: storedMinutes,
        inProgress: false, endEstimated: false, postFeedAnchor: storedEnd
      }};
    }}
    if (duration != null) {{
      var derivedEnd = start + duration * 60000;
      return {{
        start: start, end: derivedEnd, durationMin: duration,
        inProgress: false, endEstimated: false, postFeedAnchor: derivedEnd
      }};
    }}
    var ageMin = (now - start) / 60000;
    var inProgressMax = units.inProgressMaxMinutes || maxMin;
    if (ageMin >= 0 && ageMin <= inProgressMax) {{
      return {{
        start: start, end: null, durationMin: ageMin > 0 ? Math.round(ageMin * 10) / 10 : null,
        inProgress: true, endEstimated: true, postFeedAnchor: start
      }};
    }}
    return {{
      start: start, end: null, durationMin: null,
      inProgress: false, endEstimated: true, postFeedAnchor: start
    }};
  }};
  window.owletFormatFeedWindow = function (feed) {{
    // Format in the browser's local time. The API label uses the dashboard display zone.
    var windowInfo = window.owletFeedWindow(feed);
    if (!windowInfo) return '';
    var prefix = units.windowLabelPrefix || 'Feed';
    var startText = clockText(windowInfo.start);
    if (windowInfo.inProgress) return prefix + ' ' + startText + ' (' + (units.inProgressLabel || 'in progress') + ')';
    if (windowInfo.end == null || windowInfo.endEstimated) {{
      return prefix + ' ' + startText + ' (' + (units.endEstimatedLabel || 'end estimated') + ')';
    }}
    var minutes = windowInfo.durationMin != null ? Math.round(windowInfo.durationMin) : null;
    return prefix + ' ' + startText + '-' + clockText(windowInfo.end) + (minutes != null ? ' (' + minutes + ' min)' : '');
  }};
  window.owletFeedDurationMin = function (feed) {{
    var windowInfo = window.owletFeedWindow(feed);
    if (!windowInfo || windowInfo.inProgress) return feed && feed.duration_min != null ? Number(feed.duration_min) : null;
    return windowInfo.durationMin;
  }};
  window.owletFormatFeedEvent = function (feed) {{
    if (!feed) return '';
    var method = String(feed.method || '');
    var amount = window.owletFormatFeedMl(feed);
    var minutes = window.owletFeedDurationMin(feed);
    minutes = minutes != null ? Math.round(Number(minutes)) : null;
    var thickenerMl = asNumber(feed.thickener_ml);
    var thickenerName = String(feed.thickener_name || '').trim();
    var parts = [];
    if (method === 'nursing' || (minutes && method !== 'bottle')) {{
      parts.push('nursing' + (minutes ? ' ' + minutes + ' min' : ''));
      if (amount) parts.push('bottle top-up ' + amount);
    }} else if (method === 'solids') {{
      parts.push('solids');
    }} else {{
      parts.push('bottle');
      if (amount) parts.push(amount);
    }}
    if (thickenerMl && thickenerMl > 0) {{
      parts.push(Math.round(thickenerMl) + ' ' + units.suffix + ' ' + (thickenerName || 'thickener'));
    }} else if (thickenerName) {{
      parts.push(thickenerName);
    }}
    if (feed.note) parts.push(String(feed.note));
    return parts.join(' · ');
  }};
  window.owletDefaultFeedMl = function () {{
    try {{
      var storedMl = window.owletClampFeedMl(localStorage.getItem(units.storageMlKey));
      if (storedMl != null) return storedMl;
      var storedOz = asNumber(localStorage.getItem(units.storageOzKey));
      if (storedOz != null && storedOz > 0) {{
        var converted = window.owletClampFeedMl(Math.round(storedOz * units.mlPerOz));
        if (converted != null) return converted;
      }}
    }} catch (error) {{}}
    return units.defaultMl;
  }};
}})();
</script>"""
