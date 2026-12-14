"""
Online Knowledge Lookup for Project AURA.
Provides safe read-only factual answers from Wikipedia / DuckDuckGo Instant Answer
when the user asks general knowledge questions online without requiring an LLM API key.
"""

from __future__ import annotations
import re
import logging
import urllib.parse
import requests

logger = logging.getLogger("Aura.WebKnowledge")


class WebKnowledgeClient:
    @staticmethod
    def _clean_topic(query: str) -> str:
        text = query.strip()
        # Remove common Hindi/Hinglish/English question framing to isolate the topic
        patterns = [
            r"^(?:who is|what is|what are|tell me about|explain|define)\s+",
            r"\s+(?:kya hai|kaun hai|kya hota hai|ke baare mein batao|batao|samjhao)$",
            r"^(?:mujhe|please|yaar)\s+",
        ]
        for pat in patterns:
            text = re.sub(pat, "", text, flags=re.IGNORECASE).strip(" ?.!")
        return text

    @classmethod
    def lookup(cls, query: str) -> tuple[bool, str]:
        """
        Fetches a short factual summary online via DuckDuckGo Instant Answer or Wikipedia.
        Never fakes an online result when offline.
        """
        clean_q = query.strip()
        if not clean_q:
            return False, "Please provide a topic or question."

        topic = cls._clean_topic(clean_q) or clean_q
        headers = {"User-Agent": "ProjectAURA/1.0 (Desktop Assistant)"}

        # 1. Try Wikipedia REST summary API first (fast, concise 1-2 sentence summary)
        try:
            wiki_slug = urllib.parse.quote(topic.replace(" ", "_"))
            wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{wiki_slug}"
            resp = requests.get(wiki_url, headers=headers, timeout=5)
            if resp.status_code == 200:
                data = resp.json()
                extract = (data.get("extract") or "").strip()
                if extract and data.get("type") != "disambiguation":
                    # Trim to first 2 sentences for crisp voice delivery
                    sentences = re.split(r"(?<=[.!?])\s+", extract)
                    short = " ".join(sentences[:2]).strip()
                    if short:
                        return True, short
        except requests.RequestException as e:
            logger.debug("Wikipedia lookup network error: %s", e)
            return False, "Internet connection is unavailable right now, so I cannot look that up online."
        except Exception as e:
            logger.debug("Wikipedia lookup error: %s", e)

        # 2. Try DuckDuckGo Instant Answer JSON API
        try:
            ddg_url = "https://api.duckduckgo.com/"
            resp = requests.get(
                ddg_url,
                params={"q": topic, "format": "json", "no_html": 1, "skip_disambig": 1},
                headers=headers,
                timeout=5,
            )
            if resp.status_code == 200:
                data = resp.json()
                abstract = (data.get("AbstractText") or data.get("Answer") or "").strip()
                if abstract:
                    sentences = re.split(r"(?<=[.!?])\s+", abstract)
                    return True, " ".join(sentences[:2]).strip()
        except requests.RequestException:
            return False, "Internet connection is unavailable right now, so I cannot look that up online."
        except Exception as e:
            logger.debug("DuckDuckGo lookup error: %s", e)

        return False, f"I could not find a direct answer for '{topic}'."
