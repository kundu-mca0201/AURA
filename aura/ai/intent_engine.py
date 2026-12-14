"""
Local Natural Language Understanding (NLU) & Intent Engine for Project AURA.
Provides semantic parsing for English, Hindi, and Hinglish, multi-step compound
decomposition, ambiguity clarification, online knowledge fallback, and rejection
of invalid/gibberish/unsafe inputs.
"""

from __future__ import annotations
import re
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from aura.ai.language import detect_user_language, pick_msg

logger = logging.getLogger("Aura.IntentEngine")


@dataclass
class ParsedTask:
    tool_name: str
    parameters: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class IntentResult:
    raw_command: str
    intent: str
    tasks: list[ParsedTask]
    response_template: str
    is_multistep: bool = False
    confidence: float = 1.0
    decision: str = "EXECUTE"  # EXECUTE | ANSWER | CLARIFY | REJECT


class IntentEngine:
    def __init__(self):
        # Multi-step conjunctions: ",", "aur", "and", "then", "phir", "fir"
        self.split_pattern = re.compile(r"\s*(?:,\s*|\baur\b|\band\b|\bthen\b|\bphir\b|\bfir\b)\s*", re.IGNORECASE)

    def parse_command(self, text: str, context: list[dict[str, Any]] | None = None) -> IntentResult:
        clean = text.strip()
        if not clean:
            return IntentResult(
                raw_command="",
                intent="EMPTY",
                tasks=[],
                response_template="I did not hear anything. How can I help you?",
                decision="CLARIFY",
            )

        lower = clean.lower()
        lang = detect_user_language(clean)

        # Unsafe / prohibited requests must always be rejected
        unsafe_patterns = (
            "format drive", "format c", "wipe disk", "delete system32",
            "hack ", "crack password", "bypass windows", "disable antivirus",
            "disable defender", "run shell", "powershell -enc",
        )
        if any(p in lower for p in unsafe_patterns):
            return IntentResult(
                raw_command=clean,
                intent="UNSAFE_REJECTED",
                tasks=[],
                response_template=pick_msg(
                    lang,
                    "I cannot perform destructive, security-bypassing, or unrestricted shell actions.",
                    "Main aise destructive, security-bypassing ya unrestricted shell commands execute nahi kar sakta.",
                ),
                decision="REJECT",
                confidence=1.0,
            )

        # Check single-clause first if it is a unified phrasing like "Find my resume and open it" or "check battery and lower volume"
        # Split on compound connectors ONLY when clauses don't form "find X and open it"
        if re.search(r"\bfind\b.+\band\s+open\s+it\b", lower):
            single_res = self._parse_single_clause(clean, context)
            if single_res:
                return single_res

        # Multi-step decomposition
        sub_commands = [c.strip() for c in self.split_pattern.split(clean) if c.strip()]
        if len(sub_commands) > 1:
            all_tasks: list[ParsedTask] = []
            summaries: list[str] = []
            clause_ctx: dict[str, Any] = {}

            for sub in sub_commands:
                # Ignore dangling pronoun-only trailing clause like "open it" if previous step already opened the item
                if sub.lower() in ("open it", "use it", "khol do") and all_tasks:
                    continue
                res = self._parse_single_clause(sub, context, clause_ctx=clause_ctx)
                if res and res.tasks:
                    all_tasks.extend(res.tasks)
                    if res.response_template:
                        summaries.append(res.response_template)
                    # Carry forward website/engine & WhatsApp recipient context across multi-step clauses
                    for t in res.tasks:
                        if t.tool_name == "open_website" and "youtube" in str(t.parameters.get("url", "")).lower():
                            clause_ctx["search_engine"] = "youtube"
                        elif t.tool_name == "launch_application" and "youtube" in str(t.parameters.get("app_name", "")).lower():
                            clause_ctx["search_engine"] = "youtube"
                        elif t.tool_name == "launch_application" and "whatsapp" in str(t.parameters.get("app_name", "")).lower():
                            clause_ctx["whatsapp_active"] = True
                        elif t.tool_name == "open_whatsapp_chat" and t.parameters.get("recipient"):
                            clause_ctx["whatsapp_active"] = True
                            clause_ctx["whatsapp_recipient"] = t.parameters["recipient"]

            if all_tasks:
                joiner = " and " if lang == "en" else " aur "
                combined_response = joiner.join(summaries)
                if combined_response and not combined_response.endswith((".", "!")):
                    combined_response += "."
                return IntentResult(
                    raw_command=clean,
                    intent="MULTI_STEP_COMMAND",
                    tasks=all_tasks,
                    response_template=combined_response,
                    is_multistep=len(all_tasks) > 1,
                    confidence=0.95,
                    decision="EXECUTE",
                )

        # Single clause parsing
        single_res = self._parse_single_clause(clean, context)
        if single_res:
            return single_res

        # Friendly conversational / status check
        if any(w in lower for w in ("chal raha", "background mein", "active ho", "zinda ho", "sun rahi ho", "how are you", "kaise ho")):
            return IntentResult(
                raw_command=clean,
                intent="CONVERSATIONAL_STATUS",
                tasks=[],
                response_template=pick_msg(
                    lang,
                    "I am active and ready to help! Tell me what you would like to do.",
                    "Main bilkul active hoon aur madad ke liye ready hoon! Aap koi bhi task bol sakte hain.",
                ),
                decision="ANSWER",
            )

        if any(w in lower for w in ("madad", "help", "kya kar sakti ho", "what can you do")):
            return IntentResult(
                raw_command=clean,
                intent="HELP",
                tasks=[],
                response_template=pick_msg(
                    lang,
                    "I can open or close applications, adjust volume, check battery and system diagnostics, "
                    "find and open files or PDFs, summarize your active screen or PDFs, search Google or YouTube, "
                    "and answer questions online.",
                    "Main apps open ya close kar sakti hoon, volume aur system diagnostics check kar sakti hoon, "
                    "files aur PDFs dhoondh sakti hoon, screen ya PDF summarize kar sakti hoon, Google/YouTube par search kar sakti hoon, aur online sawalon ke jawab de sakti hoon.",
                ),
                decision="ANSWER",
            )

        # Clear informational / factual questions -> compile answer online
        question_markers = (
            "what is ", "who is ", "where is ", "when was ", "explain ", "define ", "tell me about ",
            "kya hai", "kaun hai", "kahan hai", "kya hota hai", "ke baare mein", "samjhao",
        )
        if any(q in lower for q in question_markers) and len(clean.split()) >= 3:
            return IntentResult(
                raw_command=clean,
                intent="WEB_KNOWLEDGE_LOOKUP",
                tasks=[ParsedTask(tool_name="answer_from_web", parameters={"query": clean}, summary=f"Lookup '{clean}'")],
                response_template="",
                decision="EXECUTE",
                confidence=0.85,
            )

        # Reject isolated numbers, gibberish, or incoherent background fragments
        return IntentResult(
            raw_command=clean,
            intent="INVALID_OR_UNCLEAR_REJECTED",
            tasks=[],
            response_template=pick_msg(
                lang,
                f"I did not recognize '{clean}' as a clear command, so I skipped it. Please say clearly what you would like me to do.",
                f"Mujhe '{clean}' ek valid command nahi laga, isliye ise reject kar diya. Kripya saaf shabdon mein batayein ki aapko kya karna hai.",
            ),
            confidence=0.0,
            decision="REJECT",
        )

    def _parse_single_clause(
        self,
        text: str,
        context: list[dict[str, Any]] | None,
        clause_ctx: Optional[dict[str, Any]] = None,
    ) -> Optional[IntentResult]:
        lower = text.lower().strip(" .?!,")
        lang = detect_user_language(text)
        clause_ctx = clause_ctx if clause_ctx is not None else {}

        # ---------------------------------------------------------------------
        # 0. Assistant Self-Lifecycle Controls (MUST run before app close/open)
        # ---------------------------------------------------------------------
        exit_phrases = (
            "turn yourself off", "shut yourself down", "close yourself",
            "exit yourself", "exit aura", "quit aura", "close aura",
            "band ho jao", "apne aap ko band", "aura band karo", "turn off aura",
        )
        if any(p in lower for p in exit_phrases):
            return IntentResult(
                raw_command=text,
                intent="AURA_EXIT",
                tasks=[ParsedTask(tool_name="aura_exit_application", parameters={}, summary="Exit Project AURA")],
                response_template="Turning off Project AURA. Goodbye.",
            )

        if any(p in lower for p in ("hide yourself", "hide widget", "hide aura", "hide popup", "chhup jao", "khud ko hide")):
            return IntentResult(
                raw_command=text,
                intent="AURA_HIDE_WIDGET",
                tasks=[ParsedTask(tool_name="aura_hide_widget", parameters={}, summary="Hide AURA widget")],
                response_template="Hiding my widget. I am still running in the background.",
            )

        if any(p in lower for p in ("show yourself", "show widget", "show aura", "show popup", "saamne aao", "khud ko show")):
            return IntentResult(
                raw_command=text,
                intent="AURA_SHOW_WIDGET",
                tasks=[ParsedTask(tool_name="aura_show_widget", parameters={}, summary="Show AURA widget")],
                response_template="Here I am.",
            )

        if any(p in lower for p in ("stop listening", "sunna band", "cancel listening")):
            return IntentResult(
                raw_command=text,
                intent="AURA_STOP_LISTENING",
                tasks=[ParsedTask(tool_name="aura_stop_listening", parameters={}, summary="Stop active listening")],
                response_template="Okay, returning to wake-word standby.",
            )

        if any(p in lower for p in ("go to sleep", "sleep mode", "so jao", "standby mode")):
            return IntentResult(
                raw_command=text,
                intent="AURA_GO_TO_SLEEP",
                tasks=[ParsedTask(tool_name="aura_go_to_sleep", parameters={}, summary="Return to standby sleep")],
                response_template="Going to sleep mode. Say Hey Aura whenever you need me.",
            )

        if any(p in lower for p in ("wake up", "listen to me", "uth jao", "meri baat suno")):
            return IntentResult(
                raw_command=text,
                intent="AURA_WAKE_UP",
                tasks=[ParsedTask(tool_name="aura_wake_up", parameters={}, summary="Activate listening")],
                response_template="Yes, I am awake and listening.",
            )

        stop_speak_phrases = (
            "stop summarizing", "stop summarising", "stop summary", "stop speaking",
            "stop reading", "stop talking", "stop audio", "shut up",
            "stop it", "stop task", "stop now", "stop please", "cancel task", "kaam roko",
            "chup ho jao", "bolna band", "summary band", "summarize band",
            "summarise band", "summarize mat", "summarise mat", "shant ho jao",
            "ruk jao", "bas karo",
        )
        if lower in ("stop", "cancel", "ruko") or any(p in lower for p in stop_speak_phrases):
            return IntentResult(
                raw_command=text,
                intent="AURA_STOP_SPEAKING",
                tasks=[ParsedTask(tool_name="aura_stop_speaking", parameters={}, summary="Stop active task and speech")],
                response_template=pick_msg(lang, "Stopped.", "Ruk gaya hoon."),
            )

        self_test_phrases = (
            "test yourself", "check yourself", "run self test", "self check",
            "self test", "diagnose yourself", "khud ko test", "khud ko check",
            "apne aap ko test", "apne aap ko check",
        )
        if any(p in lower for p in self_test_phrases):
            return IntentResult(
                raw_command=text,
                intent="AURA_SELF_CHECK",
                tasks=[ParsedTask(tool_name="aura_self_check", parameters={"language": lang}, summary="Run AURA self-check")],
                response_template="",
            )

        # ---------------------------------------------------------------------
        # 1. Focus / Distraction Reduction
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("need to focus", "reduce distractions", "distraction", "focus mode", "dhyan lagana")):
            return IntentResult(
                raw_command=text,
                intent="FOCUS_MODE",
                tasks=[ParsedTask(tool_name="mute_volume", parameters={}, summary="Mute audio for focus")],
                response_template=pick_msg(
                    lang,
                    "Muted system audio for focus mode. I can also close distracting apps if you want.",
                    "Focus mode ke liye system audio mute kar diya hai. Chaho to distracting apps bhi band kar sakti hoon.",
                ),
            )

        # ---------------------------------------------------------------------
        # 1b. Screen / Chrome Tab / PDF Understanding & Summarization
        # ---------------------------------------------------------------------
        summarize_verbs = (
            "summarise", "summarize", "summary", "saransh", "saaransh",
            "explain this", "explain the", "analyze this", "analyse this",
            "samjhao", "kya hai is", "kya cheez hai", "kya kaam hai",
            "kis baare mein", "kya likha hai", "kya chal raha hai",
            "what is on my screen", "what is on screen", "what is this screen",
            "what is this page", "what is this pdf", "what is this document",
            "what does this page", "what does this pdf", "read this screen", "read this page",
        )
        screen_targets = ("screen", "display", "page", "tab", "chrome", "window", "browser", "article", "website", "this", "isko", "ye", "yeh", "is")
        if any(w in lower for w in summarize_verbs):
            if "pdf" in lower:
                kw = ""
                m_kw = re.search(r"\b([a-z0-9_\-]+)\s+pdf\b", lower)
                if m_kw and m_kw.group(1) not in ("this", "current", "pure", "poora", "pura", "is", "latest", "last", "ek", "koi", "my", "the"):
                    kw = m_kw.group(1)
                return IntentResult(
                    raw_command=text,
                    intent="SUMMARIZE_PDF",
                    tasks=[ParsedTask(tool_name="summarize_pdf", parameters={"keyword": kw, "language": lang}, summary="Analyze and explain PDF document")],
                    response_template="",
                )
            if any(s in lower for s in screen_targets) or any(v in lower for v in ("summarise", "summarize", "summary", "saransh", "saaransh")):
                return IntentResult(
                    raw_command=text,
                    intent="SUMMARIZE_SCREEN",
                    tasks=[ParsedTask(tool_name="summarize_active_screen", parameters={"language": lang}, summary="Analyze and summarize active screen")],
                    response_template="",
                )

        # ---------------------------------------------------------------------
        # 2. Volume Control (Exact, Softer/Down, Louder/Up, Mute, Unmute, Query)
        # ---------------------------------------------------------------------
        match_exact_vol = re.search(r"(?:volume|awaaz|awaz|sound)\s*(?:to|ko|par|per|at)?\s*(\d+)(?:\s*(?:percent|%))?", lower)
        if match_exact_vol:
            lvl = int(match_exact_vol.group(1))
            return IntentResult(
                raw_command=text,
                intent="SET_VOLUME",
                tasks=[ParsedTask(tool_name="set_volume", parameters={"level": lvl}, summary=f"Set volume to {lvl}%")],
                response_template=pick_msg(lang, f"Volume set to {lvl} percent", f"Volume {lvl} percent kar diya"),
            )

        vol_down_phrases = (
            "volume kam", "kam karo", "thoda kam", "turn down", "volume ghatao",
            "decrease volume", "lower volume", "lower my volume", "awaaz thodi dheemi",
            "awaz thodi dheemi", "awaaz dheemi", "awaz dheemi", "awaaz kam", "awaz kam",
            "dheemi kar", "dheere kar", "sound kam", "sound low", "volume down",
        )
        if any(w in lower for w in vol_down_phrases):
            return IntentResult(
                raw_command=text,
                intent="DECREASE_VOLUME",
                tasks=[ParsedTask(tool_name="adjust_volume", parameters={"delta": -15}, summary="Decreased volume")],
                response_template=pick_msg(lang, "Lowered the volume", "Volume thoda kam kar diya"),
            )

        vol_up_phrases = (
            "volume badha", "volume badhao", "turn up", "increase volume", "raise volume",
            "volume tej", "awaz badhao", "awaaz badhao", "awaaz tej", "sound badhao", "volume up",
        )
        if any(w in lower for w in vol_up_phrases):
            return IntentResult(
                raw_command=text,
                intent="INCREASE_VOLUME",
                tasks=[ParsedTask(tool_name="adjust_volume", parameters={"delta": 15}, summary="Increased volume")],
                response_template=pick_msg(lang, "Increased the volume", "Volume badha diya"),
            )

        if any(w in lower for w in ("mute", "awaz band", "awaaz band", "sound band")):
            return IntentResult(
                raw_command=text,
                intent="MUTE_VOLUME",
                tasks=[ParsedTask(tool_name="mute_volume", parameters={}, summary="Muted audio")],
                response_template=pick_msg(lang, "Sound muted", "Sound mute kar diya"),
            )

        if any(w in lower for w in ("unmute", "awaz chalu", "awaaz chalu", "sound on")):
            return IntentResult(
                raw_command=text,
                intent="UNMUTE_VOLUME",
                tasks=[ParsedTask(tool_name="unmute_volume", parameters={}, summary="Unmuted audio")],
                response_template=pick_msg(lang, "Sound unmuted", "Sound unmute kar diya"),
            )

        if any(w in lower for w in ("volume kitna", "what is the volume", "check volume", "sound kitna")):
            return IntentResult(
                raw_command=text,
                intent="GET_VOLUME",
                tasks=[ParsedTask(tool_name="get_volume", parameters={}, summary="Checked volume")],
                response_template="",
            )

        # ---------------------------------------------------------------------
        # 3. System Status, Slowness Diagnostics & Battery
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("slow chal raha", "bahut slow", "laptop slow", "pc slow", "hanging", "lagging", "hang ho raha")):
            return IntentResult(
                raw_command=text,
                intent="SYSTEM_DIAGNOSTICS",
                tasks=[ParsedTask(tool_name="get_system_diagnostics", parameters={}, summary="Diagnose system performance")],
                response_template="",
            )

        if any(w in lower for w in ("battery", "charging", "charge kitna", "kitna charge", "kitni charge", "charge hai")):
            return IntentResult(
                raw_command=text,
                intent="GET_BATTERY_STATUS",
                tasks=[ParsedTask(tool_name="get_battery_status", parameters={}, summary="Checked battery")],
                response_template="",
            )

        if any(w in lower for w in ("time spend", "kitna time", "kitne time", "system status", "uptime", "cpu", "ram usage", "laptop status")):
            return IntentResult(
                raw_command=text,
                intent="GET_SYSTEM_STATUS",
                tasks=[ParsedTask(tool_name="get_system_status", parameters={}, summary="Checked system metrics")],
                response_template="",
            )

        if any(w in lower for w in ("lock kar do", "lock karo", "lock pc", "lock laptop", "lock workstation", "lock screen", "screen lock")):
            return IntentResult(
                raw_command=text,
                intent="LOCK_WORKSTATION",
                tasks=[ParsedTask(tool_name="lock_workstation", parameters={}, summary="Locked workstation")],
                response_template="Do you want me to lock your computer? Please confirm.",
            )

        # ---------------------------------------------------------------------
        # 3b. WhatsApp Desktop Chat, Messaging & Calls
        # ---------------------------------------------------------------------
        recent_wa_recipient = clause_ctx.get("whatsapp_recipient", "")
        if not recent_wa_recipient and context:
            for turn in reversed(context):
                for act in turn.get("actions", []):
                    rec = (act.get("params") or {}).get("recipient", "")
                    if rec:
                        recent_wa_recipient = rec
                        break
                if recent_wa_recipient:
                    break

        # Send WhatsApp Message (check BEFORE open_whatsapp_chat so 'Mangal ko WhatsApp par hi bhejo' isn't misread as chat open)
        has_msg_intent = (
            ("email" not in lower and "mail" not in lower)
            and (
                ("message" in lower and any(v in lower for v in ("send", "bhej", "karo", "likh", " to ", " ko ")))
                or bool(re.match(r"^(?:message|msg|text)\s+[a-z0-9]", lower))
                or ("whatsapp" in lower and any(v in lower for v in ("send", "bhej", "say", "bolo", "bol", "likh", "message", "msg")))
                or bool(re.search(r"\b(?:send|bhejo|bhej\s+do|likho|bol\s+do)\s+.+?\s+(?:to|ko)\s+[a-z0-9]", lower))
                or bool(re.search(r"\bko\s+(?:whatsapp\s+(?:par|pe|mein|me)\s+)?(?:message|msg)?\s*(?:bhejo|bhej\s+do|send\s+karo|karo|likho|bol\s+do)\b", lower))
            )
        )
        if has_msg_intent:
            rec = ""
            msg_txt = ""
            m_send_msg_to = re.search(
                r"^(?:send|bhejo|bhej\s+do)\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)\s+to\s+(.+?)\s+(?:saying|that|ki|:)\s+(.+)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_send_msg_to_direct = re.search(
                r"^(?:send|bhejo|bhej\s+do)\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)\s+to\s+([a-z0-9_.\-]+)\s+(.+)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_to = re.search(
                r"(?:send|bhejo|bhej\s+do|message|msg|text)\s+(?:a\s+)?(?:(?:whatsapp\s+)?(?:message|msg)\s+)?(?:saying\s+)?(.+?)\s+(?:to|ko)\s+([a-z0-9_.\-\s]+)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_rec_first = re.search(
                r"^(?:whatsapp\s+(?:par|pe|mein|me)\s+)?(?:to\s+)?([a-z0-9_.\-\s]+?)\s+ko\s+(?:whatsapp\s+)?(?:(?:par|pe|mein|me)\s+)?(?:(?:message|msg)\s+)?(?:bhejo|bhej\s+do|bhej|karo|kar\s+do|send\s+karo|likho|likh\s+do|bol\s+do)\s+(.+)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_rec_par_msg = re.search(
                r"^([a-z0-9_.\-\s]+?)\s+ko\s+(?:whatsapp\s+)?par\s+(.+?)\s+(?:(?:message|msg)\s+)?(?:bhejo|bhej\s+do|send\s+karo|karo)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_msg_name_text = re.search(
                r"^(?:message|msg|text)\s+([a-z0-9_.\-]+)\s+(?:saying\s+|that\s+|ki\s+)?(.+)$",
                text.strip(),
                re.IGNORECASE,
            )
            m_only_msg = re.search(
                r"(?:send|bhejo|bhej\s+do)\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg)(?:\s+saying|\s+that|\s+ki)?\s+(.+)$",
                text.strip(),
                re.IGNORECASE,
            )
            if m_send_msg_to:
                rec = re.sub(r"\s+(?:in|on|via|through)\s+whatsapp|\s+whatsapp\s+(?:par|pe|mein|me)$", "", m_send_msg_to.group(1).strip(" ,."), flags=re.IGNORECASE).strip()
                msg_txt = m_send_msg_to.group(2).strip(" '\".,")
            elif m_send_msg_to_direct and not re.match(r"^(?:whatsapp|on|in)\b", m_send_msg_to_direct.group(2).strip(), re.IGNORECASE):
                rec = m_send_msg_to_direct.group(1).strip(" ,.")
                msg_txt = m_send_msg_to_direct.group(2).strip(" '\".,")
            elif m_rec_par_msg:
                rec = m_rec_par_msg.group(1).strip(" ,.")
                msg_txt = m_rec_par_msg.group(2).strip(" '\".,")
            elif m_to and not re.fullmatch(r"(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|text)", m_to.group(1).strip(), re.IGNORECASE):
                msg_txt = m_to.group(1).strip(" '\".,")
                rec = re.sub(
                    r"\s+(?:(?:in|on|via|through)\s+whatsapp|whatsapp\s+(?:par|pe|mein|me)|on\s+wa)$",
                    "",
                    m_to.group(2).strip(" ,."),
                    flags=re.IGNORECASE,
                ).strip()
            elif m_rec_first:
                rec = m_rec_first.group(1).strip(" ,.")
                msg_txt = re.sub(r"^(?:ki|that|saying)\s+", "", m_rec_first.group(2).strip(" '\".,"), flags=re.IGNORECASE).strip()
            elif m_msg_name_text and not m_msg_name_text.group(2).lower().startswith(("to ", "ko ")):
                rec = m_msg_name_text.group(1).strip(" ,.")
                msg_txt = m_msg_name_text.group(2).strip(" '\".,")
            elif m_only_msg and not re.match(r"^to\s+", m_only_msg.group(1).strip(), re.IGNORECASE):
                msg_txt = m_only_msg.group(1).strip(" '\".,")
                rec = recent_wa_recipient

            if msg_txt:
                return IntentResult(
                    raw_command=text,
                    intent="SEND_WHATSAPP_MESSAGE",
                    tasks=[ParsedTask(tool_name="send_whatsapp_message", parameters={"recipient": rec, "message": msg_txt, "language": lang}, summary=f"Send WhatsApp message to {rec or 'open chat'}")],
                    response_template="",
                )

            # Clarify if user wants to message someone without giving message body yet
            m_clar = re.search(r"^(?:message|msg|send\s+(?:a\s+)?message\s+to)\s+([a-z0-9_.\-\s]+)$", text.strip(), re.IGNORECASE)
            if m_clar:
                who = m_clar.group(1).strip(" ,.")
                return IntentResult(
                    raw_command=text,
                    intent="CLARIFY_WHATSAPP_MESSAGE",
                    tasks=[],
                    response_template=pick_msg(
                        lang,
                        f"What message would you like me to send to {who}?",
                        f"{who} ko kya message bhejna hai?",
                    ),
                    decision="CLARIFY",
                )

        # Open WhatsApp chat: "open chat Mangal Singh", "open WhatsApp chat of Priyanshu GL", "Mangal ki chat kholo"
        m_wa_chat = re.search(
            r"(?:open\s+(?:whatsapp\s+)?chat(?:\s+(?:with|of))?\s+|chat\s+open\s+)([a-z0-9_.\-\s]+?)(?:\s+chat|\s+ki\s+chat)?$",
            text.strip(),
            re.IGNORECASE,
        )
        m_wa_chat_hi = re.search(r"^(?:whatsapp\s+par\s+)?(.+?)\s+(?:ki\s+|ka\s+)?(?:whatsapp\s+)?chat\s+(?:kholo|khol\s+do|open)$", text.strip(), re.IGNORECASE)
        if m_wa_chat or m_wa_chat_hi:
            rec_name = (m_wa_chat.group(1) if m_wa_chat else m_wa_chat_hi.group(1)).strip(" ,.")
            rec_name = re.sub(r"^(?:whatsapp\s+|of\s+|with\s+)", "", rec_name, flags=re.IGNORECASE).strip()
            if rec_name:
                return IntentResult(
                    raw_command=text,
                    intent="OPEN_WHATSAPP_CHAT",
                    tasks=[ParsedTask(tool_name="open_whatsapp_chat", parameters={"recipient": rec_name, "language": lang}, summary=f"Open WhatsApp chat with {rec_name}")],
                    response_template="",
                )

        # WhatsApp Call: "call Mangal on WhatsApp", "open WhatsApp and call Mangal Singh",
        # "call Mangal Singh", "video call Mangal", "Mangal ko call karo"
        is_direct_call = bool(
            re.match(r"^(?:please\s+)?(?:make\s+a\s+|place\s+a\s+)?(?:voice\s+|video\s+)?(?:call|phone)\s+[a-z0-9]", lower)
            or re.search(r"\bko\s+(?:video\s+|voice\s+)?(?:call|phone)\s+(?:karo|kar\s+do|lagao)\b", lower)
        )
        if any(c in lower for c in ("call", "phone", "ring")) and (
            "whatsapp" in lower or clause_ctx.get("whatsapp_active") or is_direct_call
        ):
            is_vid = "video" in lower
            cleaned_call = re.sub(
                r"\b(?:make\s+a|place\s+a|start|do|on|whatsapp|video|voice|audio|call|phone|ring|ko|par|karo|kar\s+do|lagao|karna|to|please)\b",
                " ",
                text,
                flags=re.IGNORECASE,
            )
            call_target = re.sub(r"\s+", " ", cleaned_call).strip(" ,.") or recent_wa_recipient
            if call_target:
                return IntentResult(
                    raw_command=text,
                    intent="CALL_WHATSAPP_CONTACT",
                    tasks=[ParsedTask(tool_name="call_whatsapp_contact", parameters={"recipient": call_target, "video": is_vid, "language": lang}, summary=f"WhatsApp call {call_target}")],
                    response_template="",
                )

        # ---------------------------------------------------------------------
        # 3c. Network, Connectivity, Display Brightness, Window, Media & Power
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("network status", "wifi status", "ip address", "my ip", "mera ip", "internet chal", "wifi connected", "network check", "wifi check")):
            return IntentResult(
                raw_command=text,
                intent="GET_NETWORK_STATUS",
                tasks=[ParsedTask(tool_name="get_network_status", parameters={"language": lang}, summary="Check network & Wi-Fi status")],
                response_template="",
            )

        if any(w in lower for w in ("ping ", "check internet", "test internet", "internet speed", "network test", "internet connection")):
            host_m = re.search(r"\bping\s+([a-z0-9.\-]+)", lower)
            host = host_m.group(1) if host_m else "8.8.8.8"
            return IntentResult(
                raw_command=text,
                intent="TEST_NETWORK_PING",
                tasks=[ParsedTask(tool_name="test_network_ping", parameters={"host": host, "language": lang}, summary=f"Ping {host}")],
                response_template="",
            )

        if any(w in lower for w in ("flush dns", "dns flush", "dns reset", "clear dns", "dns clear")):
            return IntentResult(
                raw_command=text,
                intent="FLUSH_DNS",
                tasks=[ParsedTask(tool_name="flush_dns_and_renew", parameters={"language": lang}, summary="Flush DNS cache")],
                response_template="",
            )

        # Toggle Airplane / Flight mode directly (do NOT merely open settings unless explicitly asked "settings")
        if any(w in lower for w in ("airplane mode", "aeroplane mode", "flight mode")) and "settings" not in lower:
            turn_off = any(w in lower for w in ("off", "disable", "band", "hatao"))
            return IntentResult(
                raw_command=text,
                intent="TOGGLE_AIRPLANE_MODE",
                tasks=[ParsedTask(tool_name="toggle_airplane_mode", parameters={"enabled": not turn_off, "language": lang}, summary="Toggle Airplane mode")],
                response_template="",
            )

        # Toggle Mobile Hotspot directly
        if "hotspot" in lower and "settings" not in lower:
            turn_off = any(w in lower for w in ("off", "disable", "band"))
            return IntentResult(
                raw_command=text,
                intent="TOGGLE_HOTSPOT",
                tasks=[ParsedTask(tool_name="toggle_hotspot", parameters={"enabled": not turn_off, "language": lang}, summary="Toggle Mobile hotspot")],
                response_template="",
            )

        # Toggle Night Light / Blue light filter directly
        if any(w in lower for w in ("night light", "blue light", "eye comfort")) and "settings" not in lower:
            turn_off = any(w in lower for w in ("off", "disable", "band"))
            return IntentResult(
                raw_command=text,
                intent="TOGGLE_NIGHT_LIGHT",
                tasks=[ParsedTask(tool_name="toggle_night_light", parameters={"enabled": not turn_off, "language": lang}, summary="Toggle Night light")],
                response_template="",
            )

        # Toggle Dark Mode / Light Mode immediately
        if "dark mode" in lower or "light mode" in lower:
            if "light mode" in lower:
                use_dark = any(w in lower for w in ("off", "disable", "band"))
            else:
                use_dark = not any(w in lower for w in ("off", "disable", "band"))
            return IntentResult(
                raw_command=text,
                intent="TOGGLE_DARK_MODE",
                tasks=[ParsedTask(tool_name="toggle_dark_mode", parameters={"enabled": use_dark, "language": lang}, summary="Toggle Dark/Light mode")],
                response_template="",
            )

        if any(w in lower for w in ("hotspot settings", "airplane mode settings", "vpn settings", "network settings", "wifi settings", "bluetooth settings", "display settings", "sound settings")):
            sec = "status"
            for cand in ("wifi", "bluetooth", "hotspot", "airplane", "vpn", "display", "sound", "battery"):
                if cand in lower:
                    sec = cand
                    break
            return IntentResult(
                raw_command=text,
                intent="OPEN_NETWORK_SETTINGS",
                tasks=[ParsedTask(tool_name="open_network_settings", parameters={"section": sec, "language": lang}, summary=f"Open {sec} settings")],
                response_template="",
            )

        if "wifi" in lower or "wi-fi" in lower:
            if any(w in lower for w in ("connect", "jodo", "lagao")):
                ssid_m = re.search(r"(?:connect\s+(?:to\s+)?(?:wifi\s+)?|wifi\s+connect\s+)([a-z0-9_\-\s]+)$", text, re.IGNORECASE)
                ssid = ssid_m.group(1).strip() if ssid_m else ""
                if ssid.lower() in ("wifi", "wi-fi", "network"):
                    ssid = ""
                return IntentResult(
                    raw_command=text,
                    intent="CONNECT_WIFI",
                    tasks=[ParsedTask(tool_name="connect_wifi", parameters={"ssid": ssid, "language": lang}, summary="Connect Wi-Fi")],
                    response_template="",
                )
            if any(w in lower for w in ("off", "disable", "band", "disconnect")):
                return IntentResult(
                    raw_command=text,
                    intent="WIFI_OFF",
                    tasks=[ParsedTask(tool_name="toggle_wifi", parameters={"enabled": False, "language": lang}, summary="Turn Wi-Fi off")],
                    response_template="",
                )
            if any(w in lower for w in ("on", "enable", "chalu", "start", "open")):
                return IntentResult(
                    raw_command=text,
                    intent="WIFI_ON",
                    tasks=[ParsedTask(tool_name="toggle_wifi", parameters={"enabled": True, "language": lang}, summary="Turn Wi-Fi on")],
                    response_template="",
                )

        if "bluetooth" in lower:
            if any(w in lower for w in ("off", "disable", "band")):
                return IntentResult(
                    raw_command=text,
                    intent="BLUETOOTH_OFF",
                    tasks=[ParsedTask(tool_name="toggle_bluetooth", parameters={"enabled": False, "language": lang}, summary="Turn Bluetooth off")],
                    response_template="",
                )
            if any(w in lower for w in ("on", "enable", "chalu", "start", "open")):
                return IntentResult(
                    raw_command=text,
                    intent="BLUETOOTH_ON",
                    tasks=[ParsedTask(tool_name="toggle_bluetooth", parameters={"enabled": True, "language": lang}, summary="Turn Bluetooth on")],
                    response_template="",
                )

        # Generic UI Automation button/switch access: "click <btn>", "<btn> par click karo", "turn on <switch>"
        m_click = re.search(r"^(?:click|press|tap|toggle)\s+(?:on\s+|the\s+)?(.+?)(?:\s+button|\s+switch)?$", lower)
        m_click_hi = re.search(r"^(.+?)\s+(?:par|pe)\s+click\s+(?:karo|kar\s+do|karein)$", lower)
        m_turn = re.search(r"^(?:turn\s+(on|off)|enable|disable)\s+(?:the\s+)?(.+?)(?:\s+(?:on|off|karo|kar\s+do))?$", lower)
        if m_click or m_click_hi:
            ctl = (m_click.group(1) if m_click else m_click_hi.group(1)).strip()
            if ctl:
                return IntentResult(
                    raw_command=text,
                    intent="UI_CLICK_CONTROL",
                    tasks=[ParsedTask(tool_name="click_ui_control", parameters={"control_name": ctl, "desired_state": None, "language": lang}, summary=f"Click '{ctl}'")],
                    response_template="",
                )
        if m_turn:
            desired_bool = False if (m_turn.group(1) == "off" or lower.startswith("disable")) else True
            ctl = m_turn.group(2).strip()
            if ctl:
                return IntentResult(
                    raw_command=text,
                    intent="UI_TOGGLE_CONTROL",
                    tasks=[ParsedTask(tool_name="click_ui_control", parameters={"control_name": ctl, "desired_state": desired_bool, "language": lang}, summary=f"Turn {'on' if desired_bool else 'off'} '{ctl}'")],
                    response_template="",
                )

        # Brightness controls
        match_bright = re.search(r"brightness\s*(?:to|at|ko|par|per)?\s*(\d+)(?:\s*(?:percent|%))?", lower)
        if match_bright:
            lvl = int(match_bright.group(1))
            return IntentResult(
                raw_command=text,
                intent="SET_BRIGHTNESS",
                tasks=[ParsedTask(tool_name="set_brightness", parameters={"level": lvl, "language": lang}, summary=f"Set brightness to {lvl}%")],
                response_template="",
            )
        if "brightness" in lower:
            if any(w in lower for w in ("kam", "low", "down", "decrease", "dim", "ghatao")):
                return IntentResult(
                    raw_command=text,
                    intent="DECREASE_BRIGHTNESS",
                    tasks=[ParsedTask(tool_name="adjust_brightness", parameters={"delta": -20, "language": lang}, summary="Decrease brightness")],
                    response_template="",
                )
            if any(w in lower for w in ("badha", "up", "increase", "high", "bright", "tej")):
                return IntentResult(
                    raw_command=text,
                    intent="INCREASE_BRIGHTNESS",
                    tasks=[ParsedTask(tool_name="adjust_brightness", parameters={"delta": 20, "language": lang}, summary="Increase brightness")],
                    response_template="",
                )
            return IntentResult(
                raw_command=text,
                intent="GET_BRIGHTNESS",
                tasks=[ParsedTask(tool_name="get_brightness", parameters={}, summary="Get brightness")],
                response_template="",
            )

        # Window & desktop management
        if any(w in lower for w in ("minimize all", "show desktop", "saari window minimize", "sab minimize")):
            return IntentResult(
                raw_command=text,
                intent="MINIMIZE_ALL_WINDOWS",
                tasks=[ParsedTask(tool_name="manage_window", parameters={"action": "minimize_all", "language": lang}, summary="Minimize all windows")],
                response_template="",
            )
        if any(w in lower for w in ("open windows", "running windows", "kaunsi window khuli")):
            return IntentResult(
                raw_command=text,
                intent="LIST_WINDOWS",
                tasks=[ParsedTask(tool_name="manage_window", parameters={"action": "list", "language": lang}, summary="List open windows")],
                response_template="",
            )
        m_switch = re.search(r"(?:switch\s+to|focus\s+on|window\s+switch)\s+([a-z0-9_\-\s]+)$", lower)
        if m_switch:
            tgt = m_switch.group(1).strip()
            return IntentResult(
                raw_command=text,
                intent="SWITCH_WINDOW",
                tasks=[ParsedTask(tool_name="manage_window", parameters={"action": "switch", "target": tgt, "language": lang}, summary=f"Switch to {tgt}")],
                response_template="",
            )
        if any(w in lower for w in ("maximize window", "window maximize", "maximize current")):
            return IntentResult(
                raw_command=text,
                intent="MAXIMIZE_WINDOW",
                tasks=[ParsedTask(tool_name="manage_window", parameters={"action": "maximize", "language": lang}, summary="Maximize window")],
                response_template="",
            )
        if any(w in lower for w in ("minimize window", "window minimize", "minimize current")):
            return IntentResult(
                raw_command=text,
                intent="MINIMIZE_WINDOW",
                tasks=[ParsedTask(tool_name="manage_window", parameters={"action": "minimize", "language": lang}, summary="Minimize window")],
                response_template="",
            )

        # Screenshot, Clipboard, Media
        if any(w in lower for w in ("screenshot", "screen shot", "screen capture")):
            return IntentResult(
                raw_command=text,
                intent="TAKE_SCREENSHOT",
                tasks=[ParsedTask(tool_name="take_screenshot", parameters={"language": lang}, summary="Take screenshot")],
                response_template="",
            )
        if "clipboard" in lower:
            return IntentResult(
                raw_command=text,
                intent="READ_CLIPBOARD",
                tasks=[ParsedTask(tool_name="clipboard_action", parameters={"action": "read", "language": lang}, summary="Read clipboard")],
                response_template="",
            )
        if any(w in lower for w in ("next song", "next track", "agla gaana")):
            return IntentResult(
                raw_command=text,
                intent="MEDIA_NEXT",
                tasks=[ParsedTask(tool_name="media_control", parameters={"action": "next", "language": lang}, summary="Next media track")],
                response_template="",
            )
        if any(w in lower for w in ("previous song", "previous track", "pichhla gaana")):
            return IntentResult(
                raw_command=text,
                intent="MEDIA_PREV",
                tasks=[ParsedTask(tool_name="media_control", parameters={"action": "previous", "language": lang}, summary="Previous media track")],
                response_template="",
            )
        if any(w in lower for w in ("pause music", "play music", "pause video", "play pause", "gaana roko", "gaana chalao")):
            return IntentResult(
                raw_command=text,
                intent="MEDIA_PLAY_PAUSE",
                tasks=[ParsedTask(tool_name="media_control", parameters={"action": "play_pause", "language": lang}, summary="Toggle media play/pause")],
                response_template="",
            )

        # Folder creation & file listing & safe delete
        m_mkdir = re.search(r"(?:create\s+(?:a\s+)?folder\s+(?:named\s+|called\s+)?|new\s+folder\s+)([a-z0-9_\-\s]+?)(?:\s+(?:on|in)\s+(desktop|documents|downloads|pictures))?$", lower)
        m_mkdir_hi = re.search(r"(?:(desktop|documents|downloads|pictures)\s+(?:par|mein)\s+)?([a-z0-9_\-]+)\s+folder\s+banao", lower)
        if m_mkdir or m_mkdir_hi:
            if m_mkdir:
                fname = m_mkdir.group(1).strip()
                fbase = (m_mkdir.group(2) or "desktop").strip()
            else:
                fbase = (m_mkdir_hi.group(1) or "desktop").strip()
                fname = m_mkdir_hi.group(2).strip()
            return IntentResult(
                raw_command=text,
                intent="CREATE_FOLDER",
                tasks=[ParsedTask(tool_name="create_folder", parameters={"name": fname, "folder": fbase, "language": lang}, summary=f"Create folder {fname}")],
                response_template="",
            )

        if any(w in lower for w in ("list files", "files in downloads", "downloads mein kya", "desktop mein kya", "documents mein kya")):
            fbase = "documents" if "documents" in lower else "desktop" if "desktop" in lower else "downloads"
            return IntentResult(
                raw_command=text,
                intent="LIST_FOLDER_FILES",
                tasks=[ParsedTask(tool_name="list_folder_files", parameters={"folder": fbase, "language": lang}, summary=f"List files in {fbase}")],
                response_template="",
            )

        m_del = re.search(r"(?:delete\s+(?:the\s+)?file\s+|delete\s+)([a-z0-9_.\-]+)", lower)
        if m_del and any(k in lower for k in ("delete file", "delete the file", "file delete")):
            target_f = m_del.group(1).strip()
            return IntentResult(
                raw_command=text,
                intent="DELETE_FILE",
                tasks=[ParsedTask(tool_name="delete_file", parameters={"filepath": target_f, "language": lang}, summary=f"Delete {target_f}")],
                response_template="",
            )

        # Windows OS Power Controls (HIGH risk confirmation; distinct from AURA self-exit)
        if any(w in lower for w in ("shutdown laptop", "shut down laptop", "shutdown computer", "shutdown pc", "laptop band karo", "pc shutdown")):
            return IntentResult(
                raw_command=text,
                intent="SYSTEM_SHUTDOWN",
                tasks=[ParsedTask(tool_name="system_shutdown", parameters={"language": lang}, summary="Shut down laptop")],
                response_template="",
            )
        if any(w in lower for w in ("restart laptop", "restart computer", "restart pc", "laptop restart", "pc restart")):
            return IntentResult(
                raw_command=text,
                intent="SYSTEM_RESTART",
                tasks=[ParsedTask(tool_name="system_restart", parameters={"language": lang}, summary="Restart laptop")],
                response_template="",
            )
        if any(w in lower for w in ("sleep laptop", "sleep computer", "sleep pc", "laptop sleep")):
            return IntentResult(
                raw_command=text,
                intent="SYSTEM_SLEEP",
                tasks=[ParsedTask(tool_name="system_sleep", parameters={"language": lang}, summary="Sleep laptop")],
                response_template="",
            )

        # ---------------------------------------------------------------------
        # 4. Web Search & Video Search
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("search karo", "search for", "search", "dhundo", "khojo")):
            # Respect prior YouTube context in multi-step commands unless another engine is named
            default_engine = clause_ctx.get("search_engine", "google")
            if any(v in lower for v in ("youtube", "video", "videos", "gaana", "song")):
                engine = "youtube"
            elif any(g in lower for g in ("google", "internet")):
                engine = "google"
            else:
                engine = default_engine

            # Remove command framing words cleanly to extract the pure search topic
            cleaned_q = lower
            noise_patterns = [
                r"\b(?:chrome|google|youtube|internet|net|web)\s+(?:mein|me|par|per|on)\b",
                r"\b(?:ki\s+videos|videos|search\s+karo|search\s+for|search|dhundo|khojo|karo|please|yaar)\b",
            ]
            for pat in noise_patterns:
                cleaned_q = re.sub(pat, " ", cleaned_q, flags=re.IGNORECASE)
            raw_query = re.sub(r"\s+", " ", cleaned_q).strip()

            if not raw_query or raw_query in ("kuch", "something", "this", "that", "it"):
                return IntentResult(
                    raw_command=text,
                    intent="CLARIFY_SEARCH",
                    tasks=[],
                    response_template=pick_msg(
                        lang,
                        "What topic would you like me to search for?",
                        "Aap kya search karna chahte hain? Topic bataiye.",
                    ),
                    decision="CLARIFY",
                )

            return IntentResult(
                raw_command=text,
                intent="SEARCH_WEB",
                tasks=[ParsedTask(tool_name="search_web", parameters={"query": raw_query, "engine": engine}, summary=f"Search {engine} for {raw_query}")],
                response_template=pick_msg(
                    lang,
                    f"Searched {'YouTube' if engine == 'youtube' else 'Google'} for '{raw_query}'",
                    f"{'YouTube' if engine == 'youtube' else 'Google'} par '{raw_query}' search kar diya",
                ),
            )

        # ---------------------------------------------------------------------
        # 5. File Management (Latest Downloads / PDFs / Dynamic File Search)
        # ---------------------------------------------------------------------
        latest_file_triggers = (
            "latest document", "latest file", "latest download", "taza file",
            "jo pdf download", "pdf download ki", "latest pdf", "last download",
            "downloaded pdf", "recently downloaded",
        )
        if any(w in lower for w in latest_file_triggers) or ("download" in lower and any(v in lower for v in ("dikhao", "kholo", "open", "show"))):
            folder = "downloads"
            if "downloads" in lower or "download" in lower:
                folder = "downloads"
            elif "documents" in lower or "document folder" in lower:
                folder = "documents"
            elif "desktop" in lower:
                folder = "desktop"
            ext = ".pdf" if "pdf" in lower else ""
            return IntentResult(
                raw_command=text,
                intent="OPEN_LATEST_FILE",
                tasks=[ParsedTask(tool_name="open_latest_file", parameters={"folder": folder, "extension": ext}, summary="Opened latest file")],
                response_template=pick_msg(
                    lang,
                    f"Opened the latest {'PDF ' if ext else ''}document in {folder.capitalize()}",
                    f"{folder.capitalize()} folder mein latest {'PDF ' if ext else ''}document open kar diya",
                ),
            )

        # Dynamic file find: "Find my resume and open it", "Mera resume find karke open karo", "kal wali presentation khol do"
        find_file_match = re.search(
            r"(?:find\s+(?:my\s+)?|mera\s+|meri\s+|kal\s+wali\s+)([a-z0-9_\-\s]+?)(?:\s+(?:find|search|dhund|khol|open|and\s+open|karke))",
            lower,
        )
        if find_file_match or any(w in lower for w in ("resume", "presentation", "cv", "notes", "file find", "file dhund")):
            keyword = ""
            if any(w in lower for w in ("resume", "cv")):
                keyword = "resume" if "resume" in lower else "cv"
            elif "presentation" in lower or "ppt" in lower:
                keyword = "presentation"
            elif "notes" in lower:
                keyword = "notes"
            elif find_file_match:
                cand = re.sub(r"\b(?:file|document|doc|wali|wala)\b", "", find_file_match.group(1)).strip()
                keyword = cand

            if not keyword or keyword in ("file", "document", "it", "this", "wo"):
                return IntentResult(
                    raw_command=text,
                    intent="CLARIFY_FILE",
                    tasks=[],
                    response_template=pick_msg(
                        lang,
                        "Which file would you like me to find and open? Please tell me the file name.",
                        "Kaunsi file search karke open karni hai? File ka naam batayein.",
                    ),
                    decision="CLARIFY",
                )

            return IntentResult(
                raw_command=text,
                intent="SEARCH_AND_OPEN_FILE",
                tasks=[ParsedTask(tool_name="search_and_open_file", parameters={"keyword": keyword}, summary=f"Search and open {keyword}")],
                response_template=pick_msg(
                    lang,
                    f"Found and opened your {keyword}",
                    f"Aapka {keyword} search karke open kar diya",
                ),
            )

        if lower in ("file kholo", "open file", "open it", "kholo", "open"):
            return IntentResult(
                raw_command=text,
                intent="CLARIFY_OPEN",
                tasks=[],
                response_template=pick_msg(
                    lang,
                    "What would you like me to open? Please tell me the app, website, or file name.",
                    "Kya open karna hai? App, website, ya file ka naam batayein.",
                ),
                decision="CLARIFY",
            )

        # ---------------------------------------------------------------------
        # 6. Open Website directly
        # ---------------------------------------------------------------------
        known_websites = {
            "youtube": "youtube.com",
            "google": "google.com",
            "github": "github.com",
            "gmail": "gmail.com",
            "linkedin": "linkedin.com",
            "netflix": "netflix.com",
        }
        for site_key, site_url in known_websites.items():
            if site_key in lower and any(w in lower for w in ("kholo", "khol do", "open", "chalao", "chalu", "start", "khola")):
                return IntentResult(
                    raw_command=text,
                    intent="OPEN_WEBSITE",
                    tasks=[ParsedTask(tool_name="open_website", parameters={"url": site_url}, summary=f"Opened {site_key}")],
                    response_template=pick_msg(lang, f"Opened {site_key.capitalize()}", f"{site_key.capitalize()} open kar diya"),
                )

        # ---------------------------------------------------------------------
        # 7. Launch Application (English, Hindi & Hinglish including "chalu kar do", "khol do")
        # ---------------------------------------------------------------------
        launch_verbs = ("kholo", "khol do", "open", "start karo", "chalao", "chalu kar do", "chalu karo", "launch")
        has_launch = any(re.search(rf"\b{re.escape(w)}\b", lower) for w in launch_verbs) or bool(
            re.match(r"^start\s+[a-z0-9]", lower) and not re.search(r"\bstart\s+(?:hai|hua|ho|hoga)\b", lower)
        )
        if has_launch:
            cleaned_app = lower
            for pat in (
                r"\b(?:kholo|khol\s+do|open|start\s+karo|start|chalao|chalu\s+kar\s+do|chalu\s+karo|launch)\b",
                r"\b(?:please|yaar|mujhe|mera|meri|laptop|app|application|kar\s+do|karo|do)\b",
            ):
                cleaned_app = re.sub(pat, " ", cleaned_app, flags=re.IGNORECASE)
            app_cand = re.sub(r"\s+", " ", cleaned_app).strip()

            if app_cand and app_cand not in ("it", "this", "that", "wo"):
                return IntentResult(
                    raw_command=text,
                    intent="LAUNCH_APPLICATION",
                    tasks=[ParsedTask(tool_name="launch_application", parameters={"app_name": app_cand}, summary=f"Launch {app_cand}")],
                    response_template=pick_msg(lang, f"Opened {app_cand.capitalize()}", f"{app_cand.capitalize()} open kar diya"),
                )

        # ---------------------------------------------------------------------
        # 8. Close Application
        # ---------------------------------------------------------------------
        if any(w in lower for w in ("band kar do", "band karo", "close")):
            cleaned_app = lower
            for pat in (
                r"\b(?:band\s+kar\s+do|band\s+karo|close)\b",
                r"\b(?:please|yaar|mera|meri|app|application)\b",
            ):
                cleaned_app = re.sub(pat, " ", cleaned_app, flags=re.IGNORECASE)
            app_cand = re.sub(r"\s+", " ", cleaned_app).strip()

            if app_cand:
                return IntentResult(
                    raw_command=text,
                    intent="CLOSE_APPLICATION",
                    tasks=[ParsedTask(tool_name="close_application", parameters={"app_name": app_cand}, summary=f"Close {app_cand}")],
                    response_template=pick_msg(lang, f"Closed {app_cand.capitalize()}", f"{app_cand.capitalize()} band kar diya"),
                )

        return None


_intent_engine_instance: Optional[IntentEngine] = None


def get_intent_engine() -> IntentEngine:
    global _intent_engine_instance
    if _intent_engine_instance is None:
        _intent_engine_instance = IntentEngine()
    return _intent_engine_instance
