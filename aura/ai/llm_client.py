"""
LLM Client for Project AURA.
Interacts with cloud LLMs (Google Gemini, OpenAI, Groq) to parse complex natural language
and generate structured tool execution plans.
"""

from __future__ import annotations
import json
import logging
import requests
from typing import Any, Optional

from aura.app.app_config import get_config
from aura.automation.tool_registry import get_tool_registry

logger = logging.getLogger("Aura.LLMClient")


class LLMClient:
    def __init__(self):
        self.config = get_config().ai

    def generate_plan(self, user_command: str, context: list[dict[str, Any]] | None = None) -> Optional[dict[str, Any]]:
        """
        Calls configured LLM to interpret user command and map it to registered tools.
        Returns a dictionary with:
            {
                "intent": "summary_of_intent",
                "tasks": [{"tool_name": "...", "parameters": {...}}],
                "response_template": "natural voice response in user's language"
            }
        """
        # If Gemini API key is configured, use Gemini
        if self.config.provider == "gemini" and self.config.gemini_api_key:
            return self._call_gemini(user_command, context)
        
        # If OpenAI API key is configured
        if self.config.provider == "openai" and self.config.openai_api_key:
            return self._call_openai(user_command, context)

        logger.debug("No active cloud LLM API key provided; using local intent engine.")
        return None

    def _call_gemini(self, user_command: str, context: list[dict[str, Any]] | None) -> Optional[dict[str, Any]]:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.config.model_name}:generateContent?key={self.config.gemini_api_key}"
            tools = get_tool_registry().get_tools_summary_for_ai()
            
            prompt = self._build_system_prompt(user_command, tools, context)
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": self.config.temperature,
                    "maxOutputTokens": self.config.max_tokens,
                    "responseMimeType": "application/json"
                }
            }

            resp = requests.post(url, json=payload, timeout=8)
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text)
            else:
                logger.warning("Gemini API call returned status %s: %s", resp.status_code, resp.text)
        except Exception as e:
            logger.error("Gemini API invocation error: %s", e)
        return None

    def _call_openai(self, user_command: str, context: list[dict[str, Any]] | None) -> Optional[dict[str, Any]]:
        try:
            url = "https://api.openai.com/v1/chat/completions"
            tools = get_tool_registry().get_tools_summary_for_ai()
            prompt = self._build_system_prompt(user_command, tools, context)

            headers = {
                "Authorization": f"Bearer {self.config.openai_api_key}",
                "Content-Type": "application/json"
            }
            payload = {
                "model": "gpt-4o-mini",
                "messages": [
                    {"role": "system", "content": "You are Project AURA assistant planner. Return JSON only."},
                    {"role": "user", "content": prompt}
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.2
            }
            resp = requests.post(url, headers=headers, json=payload, timeout=8)
            if resp.status_code == 200:
                res = resp.json()
                text = res["choices"][0]["message"]["content"]
                return json.loads(text)
        except Exception as e:
            logger.error("OpenAI API invocation error: %s", e)
        return None

    def _build_system_prompt(
        self,
        command: str,
        tools: list[dict[str, Any]],
        context: list[dict[str, Any]] | None
    ) -> str:
        return f"""
You are the natural language intent planner for Project AURA (AI Unified Responsive Assistant).
Your job is to interpret the user's natural language command (spoken in English, Hindi, or Hinglish)
and decompose it into a sequence of executable tool actions chosen STRICTLY from the approved tools.

Approved Tools:
{json.dumps(tools, indent=2)}

Recent Conversation Context:
{json.dumps(context or [], indent=2)}

User Command: "{command}"

Output MUST be a JSON object with this exact structure:
{{
  "intent": "<short description of intent>",
  "tasks": [
    {{
      "tool_name": "<exact registered tool name>",
      "parameters": {{ <param_key>: <param_value> }}
    }}
  ],
  "response_template": "<Natural voice response in the same language as the user (English, Hindi, or Hinglish). e.g., 'Chrome open kar diya aur volume 20 percent set kar diya.'>"
}}
"""

