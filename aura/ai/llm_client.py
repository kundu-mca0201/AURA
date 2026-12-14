"""
LLM Client for Project AURA.
Supports Google Gemini, OpenAI, Groq, and local Ollama to dynamically interpret
natural English, Hindi, and Hinglish commands into structured decisions
(EXECUTE, ANSWER, CLARIFY, REJECT) constrained strictly to registered tools.
"""

from __future__ import annotations
import json
import logging
import requests
from typing import Any, Optional

from aura.app.app_config import get_config
from aura.ai.language import detect_user_language
from aura.automation.tool_registry import get_tool_registry

logger = logging.getLogger("Aura.LLMClient")


class LLMClient:
    def __init__(self):
        self.config = get_config().ai

    def is_cloud_configured(self) -> bool:
        p = (self.config.provider or "").lower()
        if p == "gemini":
            return bool(self.config.gemini_api_key)
        if p == "openai":
            return bool(self.config.openai_api_key)
        if p == "groq":
            return bool(self.config.groq_api_key)
        if p == "ollama":
            return True
        return False

    def generate_plan(self, user_command: str, context: list[dict[str, Any]] | None = None) -> Optional[dict[str, Any]]:
        """
        Calls configured LLM provider to interpret user command dynamically.
        Returns a structured JSON dict:
            {
                "decision": "EXECUTE" | "ANSWER" | "CLARIFY" | "REJECT",
                "intent": "<short_label>",
                "tasks": [{"tool_name": "...", "parameters": {...}}],
                "response": "<natural voice response>"
            }
        """
        provider = (self.config.provider or "local").strip().lower()
        if provider == "local":
            return None

        if provider == "gemini" and self.config.gemini_api_key:
            return self._call_gemini(user_command, context)
        if provider == "openai" and self.config.openai_api_key:
            return self._call_openai_compatible(
                url="https://api.openai.com/v1/chat/completions",
                api_key=self.config.openai_api_key,
                model=self.config.model_name or "gpt-4o-mini",
                user_command=user_command,
                context=context,
            )
        if provider == "groq" and self.config.groq_api_key:
            return self._call_openai_compatible(
                url="https://api.groq.com/openai/v1/chat/completions",
                api_key=self.config.groq_api_key,
                model=self.config.model_name or "llama-3.3-70b-versatile",
                user_command=user_command,
                context=context,
            )
        if provider == "ollama":
            return self._call_ollama(user_command, context)

        logger.debug("No active LLM API key configured for provider '%s'; using local NLU.", provider)
        return None

    def _call_gemini(self, user_command: str, context: list[dict[str, Any]] | None) -> Optional[dict[str, Any]]:
        try:
            model = self.config.model_name or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.config.gemini_api_key}"
            tools = get_tool_registry().get_tools_summary_for_ai()
            prompt = self._build_system_prompt(user_command, tools, context)

            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": self.config.temperature,
                    "maxOutputTokens": self.config.max_tokens,
                    "responseMimeType": "application/json",
                },
            }
            resp = requests.post(url, json=payload, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return self._parse_json_response(text)
            logger.warning("Gemini API returned status %s: %s", resp.status_code, resp.text[:300])
        except requests.RequestException as e:
            logger.warning("Gemini API network error: %s", e)
        except Exception as e:
            logger.error("Gemini API invocation error: %s", e)
        return None

    def _call_openai_compatible(
        self,
        url: str,
        api_key: str,
        model: str,
        user_command: str,
        context: list[dict[str, Any]] | None,
    ) -> Optional[dict[str, Any]]:
        try:
            tools = get_tool_registry().get_tools_summary_for_ai()
            prompt = self._build_system_prompt(user_command, tools, context)
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": "You are Project AURA assistant planner. Return valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=10)
            if resp.status_code == 200:
                res = resp.json()
                text = res["choices"][0]["message"]["content"]
                return self._parse_json_response(text)
            logger.warning("LLM API (%s) returned status %s: %s", model, resp.status_code, resp.text[:300])
        except requests.RequestException as e:
            logger.warning("LLM API network error: %s", e)
        except Exception as e:
            logger.error("LLM API invocation error: %s", e)
        return None

    def _call_ollama(self, user_command: str, context: list[dict[str, Any]] | None) -> Optional[dict[str, Any]]:
        try:
            url = f"{self.config.ollama_url.rstrip('/')}/api/chat"
            tools = get_tool_registry().get_tools_summary_for_ai()
            prompt = self._build_system_prompt(user_command, tools, context)
            payload = {
                "model": self.config.model_name or "llama3.2",
                "messages": [
                    {"role": "system", "content": "You are Project AURA assistant planner. Return valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
                "format": "json",
                "stream": False,
            }
            resp = requests.post(url, json=payload, timeout=12)
            if resp.status_code == 200:
                text = resp.json()["message"]["content"]
                return self._parse_json_response(text)
        except Exception as e:
            logger.debug("Ollama local LLM unavailable: %s", e)
        return None

    @staticmethod
    def _parse_json_response(raw_text: str) -> Optional[dict[str, Any]]:
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()
        return json.loads(cleaned)

    def _build_system_prompt(
        self,
        command: str,
        tools: list[dict[str, Any]],
        context: list[dict[str, Any]] | None,
    ) -> str:
        lang = detect_user_language(command)
        lang_instruction = (
            "Match the user's language strictly: the current User Input is in English, so write 'response' strictly in natural English."
            if lang == "en"
            else "Match the user's language strictly: the current User Input is in Hindi/Hinglish, so write 'response' in natural Hindi or Hinglish."
        )
        return f"""
You are the Natural Language Intent Planner for Project AURA (AI Unified Responsive Assistant) on Windows.
The user speaks naturally in English, Hindi, or Hinglish.

Rules:
1. Classify the user input into one of four decisions:
   - "EXECUTE": The user requests an action or system/web/file lookup supported by the Approved Tools below.
   - "ANSWER": The user asks a general question, advice, greeting, or conversation that needs a helpful spoken answer without running tools.
   - "CLARIFY": The request is valid but ambiguous or missing a required parameter (e.g., missing filename or search topic). Ask one concise clarifying question.
   - "REJECT": The input is random gibberish, accidental noise, impossible on this system, or unsafe (e.g., OS bypass, arbitrary shell commands). Politely reject it.
2. NEVER invent unregistered tool names. ONLY use exact names from Approved Tools.
3. NEVER generate raw shell commands or ask to bypass Windows security.
4. For multi-step requests, return multiple items in "tasks" in execution order.
5. {lang_instruction}

Approved Tools:
{json.dumps(tools, indent=2)}

Recent Conversation Context:
{json.dumps(context or [], indent=2)}

User Input: "{command}"

Return ONLY a JSON object:
{{
  "decision": "EXECUTE" | "ANSWER" | "CLARIFY" | "REJECT",
  "intent": "<short intent summary>",
  "tasks": [
    {{
      "tool_name": "<exact registered tool name>",
      "parameters": {{}}
    }}
  ],
  "response": "<Natural spoken reply, clarification question, or polite rejection>"
}}
"""
