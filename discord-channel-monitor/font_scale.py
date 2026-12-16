"""Global text scale of the message area (0.8 - 1.6). Toolbar, Settings and pop-ups keep their size."""
MIN_SCALE, MAX_SCALE, STEP, DEFAULT_SCALE = 0.8, 1.6, 0.1, 1.0
_scale = DEFAULT_SCALE


def normalize(value) -> float:
    """Nearest 0.1 step inside the range; anything unusable gives the default."""
    try:
        value = round(float(value), 1)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_SCALE
    return max(MIN_SCALE, min(MAX_SCALE, value)) if value == value else DEFAULT_SCALE


def set_scale(value) -> float:
    global _scale
    _scale = normalize(value)
    return _scale


def scale() -> float:
    return _scale


def percent() -> int:
    return round(_scale * 100)


def sp(pixels) -> int:
    """Scaled pixels (font sizes, paddings, line boxes)."""
    return max(1, int(pixels * _scale + 0.5)) if pixels else 0


def scale_layout(layout, margins, spacing):
    """Apply base `margins` (l, t, r, b) and `spacing` at the current scale."""
    layout.setContentsMargins(*(sp(m) for m in margins))
    layout.setSpacing(sp(spacing))
