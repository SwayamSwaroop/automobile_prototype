"""RAG text helpers, updated only for mixed Hindi/English and Bolna speech."""
from __future__ import annotations
import re

_DEVANAGARI_PATTERN = re.compile(r"[\u0900-\u097f]")
_LATIN_WORD_PATTERN = re.compile(r"[a-zA-Z]+")
_HINGLISH_MARKERS = frozenset({
    "kya", "hai", "hain", "kaise", "kitne", "kitna", "kab", "kyun",
    "kahan", "nahi", "hota", "hogi", "karna", "karein", "karo",
    "chahiye", "batao", "bataye", "mera", "meri", "aapki", "samay",
})
_HEADING_PATTERN = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_LIST_MARKER_PATTERN = re.compile(r"^\s{0,3}([-*+]|\d+\.)\s+", re.MULTILINE)
_EMPHASIS_PATTERN = re.compile(r"[*_~`]{1,3}")
_DISALLOWED_CHARACTER_PATTERN = re.compile(r"[^\w\s.,?!;:%'\-–—\u0900-\u097f]", re.UNICODE)
_TERMINATORS = (".", ",", "?", "!", ";", ":", "।", "॥")


def detect_language(text: str) -> str:
    has_devanagari = bool(_DEVANAGARI_PATTERN.search(text))
    words = {word.lower() for word in _LATIN_WORD_PATTERN.findall(text)}
    # Vehicle terms such as 'Activa' and 'brake' can coexist with spoken Hindi.
    if has_devanagari and words:
        return "hinglish"
    if has_devanagari:
        return "hi"
    if words & _HINGLISH_MARKERS:
        return "hinglish"
    return "en"


def sanitize_for_speech(text: str) -> str:
    cleaned = _HEADING_PATTERN.sub("", text)
    cleaned = _LIST_MARKER_PATTERN.sub("", cleaned)
    cleaned = _EMPHASIS_PATTERN.sub("", cleaned)
    cleaned = _DISALLOWED_CHARACTER_PATTERN.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([.,?!;:])", r"\1", cleaned)
    return cleaned


def ensure_terminated(sentence: str) -> str:
    sentence = sentence.strip()
    if sentence and not sentence.endswith(_TERMINATORS):
        sentence += "."
    return sentence
