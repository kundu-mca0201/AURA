"""
User Language Detection & Bilingual Helper for Project AURA.
Ensures AURA responds in English when the user communicates in English,
and in Hindi/Hinglish when the user communicates in Hindi or Hinglish.
"""

from __future__ import annotations
import re

_HINDI_ROMAN_WORDS = {
    "karo", "kar", "karna", "karne", "karke", "karta", "karti", "karte", "kiya", "kiye",
    "kholo", "khol", "kholna", "band", "bata", "batao", "bataiye", "bataye", "batana",
    "dikhao", "samjhao", "sunao", "dhundo", "dhund", "khojo", "chalu", "chalao",
    "kitna", "kitni", "kitne", "kya", "kyu", "kyun", "kyon", "kaise", "kaun", "kahan", "kaunsi",
    "kuch", "mujhe", "mera", "meri", "mere", "hum", "aap", "aapka", "aapki", "tum", "tumhare",
    "yeh", "ye", "wo", "isko", "iske", "iski", "iska", "isme", "usse", "usko", "uska",
    "yaar", "bhai", "haan", "nahi", "nahin", "mat", "abhi", "phir", "fir", "aur",
    "mein", "par", "ko", "ki", "ka", "ke", "hai", "hain", "tha", "thi",
    "ho", "hoon", "gaya", "gayi", "gaye", "chahiye", "sakte", "sakti",
    "dheemi", "dheere", "thoda", "thodi", "bahut", "kam", "badhao", "ghatao", "tej",
    "awaz", "awaaz", "jao", "aao", "chhup", "shant", "chup", "ruk", "bas",
    "saransh", "saaransh", "madad", "wala", "wali", "wale", "cheez", "baare",
    "likha", "chal", "raha", "rahi", "rahe", "kr",
}


def detect_user_language(text: str) -> str:
    """
    Returns 'hi' if the user spoke/typed in Hindi (Devanagari) or Hinglish,
    otherwise returns 'en' for English.
    """
    if not text or not text.strip():
        return "en"

    # Devanagari Unicode block
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"

    tokens = re.findall(r"[a-zA-Z]+", text.lower())
    if not tokens:
        return "en"

    for tok in tokens:
        if tok in _HINDI_ROMAN_WORDS:
            return "hi"

    return "en"


def pick_msg(lang: str, en_text: str, hi_text: str) -> str:
    """Selects English or Hindi/Hinglish string according to detected language."""
    return hi_text if lang == "hi" else en_text
