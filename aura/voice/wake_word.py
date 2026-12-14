"""
Wake Word Detection Engine for Project AURA.
Provides:
1. WakeWordDetector: Text-level wake-word and phonetic variant matching.
2. LocalWakeWordListener: Privacy-first offline microphone wake-word spotter
   using Vosk (local acoustic + language model, zero cloud calls during standby).
"""

from __future__ import annotations
import json
import time
import re
import logging
import threading
from pathlib import Path
from typing import Optional, Tuple

from aura.app.app_config import get_config
from aura.core.event_bus import get_event_bus, AuraEvent
from aura.voice.speech_to_text import MIC_HARDWARE_LOCK

logger = logging.getLogger("Aura.WakeWord")


class WakeWordDetector:
    # Common speech-to-text / phonetic transcriptions of "Hey Aura" / "Aura"
    PHONETIC_WAKE_WORDS = [
        "hey aura",
        "hey hora",
        "hey ora",
        "hai aura",
        "aura",
        "aora",
        "aurora",
        "suno aura",
        "suno ora",
        "suno hora",
        "sun aura",
        "hello aura",
        "hello hora",
        "ok aura",
        "okay aura",
    ]
    BARGE_IN_STOP_PHRASES = [
        "stop",
        "stop it",
        "stop now",
        "stop that",
        "please stop",
        "stop task",
        "cancel",
        "cancel it",
        "stop aura",
        "aura stop",
        "hey aura stop",
        "ok aura stop",
        "okay aura stop",
        "stop speaking",
        "stop talking",
        "stop reading",
        "stop summarizing",
        "stop summary",
        "quiet",
        "pause",
        "shut up",
        "band",
    ]

    def __init__(self):
        self.config = get_config().voice
        self.event_bus = get_event_bus()
        configured = [w.lower() for w in self.config.wake_words]
        self.wake_words = list(dict.fromkeys(configured + self.PHONETIC_WAKE_WORDS))

    def check_for_wake_word(self, text: str) -> Tuple[bool, str]:
        """
        Checks if a transcribed utterance contains a wake word.
        Returns:
            (is_wake_word_triggered, remaining_command)
        """
        if not text:
            return False, ""

        clean = text.strip()
        lower = clean.lower()

        for ww in self.wake_words:
            if lower == ww:
                self.event_bus.publish(AuraEvent.WAKE_WORD_DETECTED, {"wake_word": ww, "command": ""})
                return True, ""

            pattern = rf"^{re.escape(ww)}[\s,:\-–]+(.*)$"
            match = re.match(pattern, lower, re.IGNORECASE)
            if match:
                remaining = clean[match.start(1):].strip()
                self.event_bus.publish(AuraEvent.WAKE_WORD_DETECTED, {"wake_word": ww, "command": remaining})
                return True, remaining

            if lower.startswith(ww + " "):
                remaining = clean[len(ww):].strip()
                self.event_bus.publish(AuraEvent.WAKE_WORD_DETECTED, {"wake_word": ww, "command": remaining})
                return True, remaining

            # Also match wake phrase anywhere in a short local standby snippet
            if re.search(rf"\b{re.escape(ww)}\b", lower):
                after = lower.split(ww, 1)[1].strip(" ,:-")
                self.event_bus.publish(AuraEvent.WAKE_WORD_DETECTED, {"wake_word": ww, "command": after})
                return True, after

        return False, clean


class LocalWakeWordListener:
    """
    Privacy-focused local wake-word listener backed by offline Vosk.
    Streams short PCM chunks in memory only; never records to disk and never
    contacts cloud APIs while in BACKGROUND_STANDBY.
    """

    def __init__(self, detector: Optional[WakeWordDetector] = None):
        self.config = get_config().voice
        self.detector = detector or get_wake_word_detector()
        self.event_bus = get_event_bus()
        self._model = None
        self._model_lock = threading.Lock()
        self._use_grammar: Optional[bool] = None

    def is_model_available(self) -> bool:
        model_path: Path = Path(self.config.vosk_model_path)
        return model_path.exists() and model_path.is_dir()

    def _load_model(self):
        with self._model_lock:
            if self._model is not None:
                return self._model
            model_path = Path(self.config.vosk_model_path)
            if not model_path.exists():
                raise FileNotFoundError(
                    f"Local Vosk wake-word model not found at '{model_path}'. "
                    "Offline standby cannot start without local model."
                )
            import vosk
            vosk.SetLogLevel(-1)
            logger.info("Loading local Vosk wake-word model from %s", model_path)
            self._model = vosk.Model(str(model_path))
            return self._model

    def _create_recognizer(self, model, sample_rate: int, extra_phrases: Optional[list[str]] = None):
        import vosk
        find_fn = getattr(model, "vosk_model_find_word", None) or getattr(model, "FindWord", None)
        # Check whether target wake words exist in the model's lexicon for grammar-constrained spotting
        if self._use_grammar is None:
            if callable(find_fn):
                try:
                    # Verify 'hey' and at least one aura/ora/aurora token exist
                    has_hey = find_fn("hey") >= 0
                    has_aura = any(find_fn(w) >= 0 for w in ("aura", "ora", "aurora"))
                    self._use_grammar = bool(has_hey and has_aura)
                except Exception:
                    self._use_grammar = False
            else:
                self._use_grammar = False

        if self._use_grammar:
            candidate_phrases = [
                "hey aura", "hey ora", "hey hora",
                "hello aura", "suno aura", "ok aura", "okay aura",
            ]
            if extra_phrases:
                candidate_phrases.extend(extra_phrases)
            if callable(find_fn):
                valid_phrases = [
                    p for p in dict.fromkeys(candidate_phrases)
                    if all(find_fn(tok) >= 0 for tok in p.split())
                ]
            else:
                valid_phrases = list(dict.fromkeys(candidate_phrases))
            grammar = json.dumps(valid_phrases + ["[unk]"])
            return vosk.KaldiRecognizer(model, sample_rate, grammar)

        return vosk.KaldiRecognizer(model, sample_rate)

    def match_phrase(
        self,
        recognized_text: str,
        extra_phrases: Optional[list[str]] = None,
        suppress_wake_words: bool = False,
    ) -> Tuple[bool, str]:
        """Checks if locally decoded text contains a valid barge-in stop or wake phrase."""
        clean = (recognized_text or "").strip().lower()
        if not clean:
            return False, ""
        # Always prioritize barge-in stop phrases FIRST (e.g. "hey aura stop" -> "stop", not "hey aura")
        if extra_phrases:
            stop_targets = sorted(dict.fromkeys(extra_phrases), key=len, reverse=True)
            for sp in stop_targets:
                if clean == sp or re.search(rf"\b{re.escape(sp)}\b", clean):
                    return True, sp
        if suppress_wake_words:
            return False, ""
        targets = sorted(dict.fromkeys(self.detector.wake_words), key=len, reverse=True)
        for ww in targets:
            if clean == ww or re.search(rf"\b{re.escape(ww)}\b", clean):
                return True, ww
        return False, ""

    def wait_for_wake_word(
        self,
        stop_event: threading.Event,
        sample_rate: Optional[int] = None,
        barge_in: bool = False,
        suppress_wake_words: bool = False,
    ) -> Optional[str]:
        """
        Blocks in local standby (or TTS barge-in mode) listening for a wake word
        or direct stop phrase until detected or stop_event is set.
        """
        if stop_event.is_set():
            return None

        if not self.is_model_available():
            logger.error("Local wake-word model unavailable at %s; standby paused.", self.config.vosk_model_path)
            stop_event.wait(2.0)
            return None

        rate = sample_rate or self.config.wake_word_sample_rate
        model = self._load_model()
        extra = WakeWordDetector.BARGE_IN_STOP_PHRASES if barge_in else None

        import sounddevice as sd

        with MIC_HARDWARE_LOCK:
            if stop_event.is_set():
                return None

            rec = self._create_recognizer(model, rate, extra_phrases=extra)
            block_frames = int(rate * 0.2)  # 200ms audio slices
            barge_frames = 0

            logger.info(
                "Entered local offline %s (grammar_mode=%s).",
                "speech barge-in standby" if barge_in else "wake-word standby",
                self._use_grammar,
            )
            try:
                with sd.RawInputStream(
                    samplerate=rate,
                    blocksize=block_frames,
                    dtype="int16",
                    channels=1,
                ) as stream:
                    while not stop_event.is_set():
                        data, overflowed = stream.read(block_frames)
                        if stop_event.is_set():
                            break
                        raw_bytes = bytes(data)
                        barge_frames += 1
                        if rec.AcceptWaveform(raw_bytes):
                            res = json.loads(rec.Result())
                            text = res.get("text", "")
                            barge_frames = 0
                        else:
                            partial = json.loads(rec.PartialResult())
                            text = partial.get("partial", "")

                        matched, phrase = self.match_phrase(
                            text,
                            extra_phrases=extra,
                            suppress_wake_words=suppress_wake_words,
                        )
                        if matched:
                            logger.info(
                                "Local %s detected: '%s' (from '%s')",
                                "barge-in phrase" if barge_in else "wake word",
                                phrase,
                                text,
                            )
                            self.event_bus.publish(
                                AuraEvent.WAKE_WORD_DETECTED,
                                {"wake_word": phrase, "source": "local_vosk_barge_in" if barge_in else "local_vosk"}
                            )
                            return phrase

                        # During continuous speaker TTS playback, reset Vosk every ~1.6s if only [unk]
                        # noise is accumulating so speaker bleed never buries a fresh "stop" utterance.
                        if barge_in and barge_frames >= 8 and (not text or set(text.split()) <= {"[unk]"}):
                            barge_frames = 0
                            reset_fn = getattr(rec, "Reset", None)
                            if callable(reset_fn):
                                reset_fn()
                            else:
                                rec = self._create_recognizer(model, rate, extra_phrases=extra)
            except Exception as e:
                logger.error("Local wake-word audio stream error: %s", e)
                stop_event.wait(1.0)

        return None


_wake_word_instance: Optional[WakeWordDetector] = None
_local_listener_instance: Optional[LocalWakeWordListener] = None


def get_wake_word_detector() -> WakeWordDetector:
    global _wake_word_instance
    if _wake_word_instance is None:
        _wake_word_instance = WakeWordDetector()
    return _wake_word_instance


def get_local_wake_word_listener() -> LocalWakeWordListener:
    global _local_listener_instance
    if _local_listener_instance is None:
        _local_listener_instance = LocalWakeWordListener()
    return _local_listener_instance
