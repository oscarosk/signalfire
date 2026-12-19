"""Display-only text cleanup for the board. Never used for classification or
for the replay ``text`` field: the pipeline and the model always see the
original cleaned text."""

from __future__ import annotations

import re
import unicodedata

import ftfy

# Broken emoji that survived decoding as Greek Extended (U+1F00-U+1FFF) plus
# its 0-2 trailing ASCII byte remnants (e.g. "ὤF", "ὄ7", "\u1f1eE\u1f1f3").
# ftfy cannot recover these; they are dropped as unshowable.
_MOJIBAKE_RE = re.compile(r"(?:[\u1F00-\u1FFF][A-Za-z0-9]?)+")
_WS_RE = re.compile(r"[ \t]{2,}")


def display_text(text: str) -> str:
    """Fix mojibake with ftfy, then drop characters that still cannot be shown."""
    fixed = ftfy.fix_text(text)
    fixed = _MOJIBAKE_RE.sub("", fixed)
    kept = []
    for ch in fixed:
        code = ord(ch)
        if 0x1F00 <= code <= 0x1FFF:
            continue  # any remaining Greek Extended mojibake
        if code == 0xFE0F:
            continue  # invisible variation selector-16
        if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn"):
            continue  # control, format, surrogate, private-use, unassigned
        kept.append(ch)
    return _WS_RE.sub(" ", "".join(kept)).strip()


_STATE_WORDS = {"kerala", "india", "state", "south", "southern"}
_NON_ALPHA_RE = re.compile(r"[^a-z\s]")


def is_specific(final: dict) -> bool:
    """Specific card rule (display only), mirrors web/src/format.ts isSpecific:
    the final extracted place is a named place more specific than the state
    (not made up only of Kerala/India/state/south/southern) AND a need, people
    count or contact is present."""
    words = [w for w in _NON_ALPHA_RE.sub(" ", (final.get("place") or "").lower()).split() if w]
    place_more_specific = any(w not in _STATE_WORDS for w in words)
    has_detail = (
        bool(final.get("need"))
        or final.get("people_count") is not None
        or bool(final.get("contact"))
    )
    return place_more_specific and has_detail
