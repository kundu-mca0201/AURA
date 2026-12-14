"""
Speech-to-Text (STT) and Audio Capture Engine for Project AURA.
Captures microphone input during ACTIVE_LISTENING and transcribes commands.
Provides an offline Vosk fallback when network STT is unreachable.
"""

from __future__ import annotations
import json
import time
import logging
import threading
from typing import Optional

import speech_recognition as sr
from aura.app.app_config import get_config
from aura.core.event_bus import get_event_bus, AuraEvent

logger = logging.getLogger("Aura.STT")

# Shared lock across wake-word listener and active STT capture to prevent Windows audio conflicts
MIC_HARDWARE_LOCK = threading.Lock()


class SpeechToTextEngine:
    def __init__(self):
        self.config = get_config().voice
        self.event_bus = get_event_bus()
        self.recognizer = sr.Recognizer()
        self.recognizer.energy_threshold = self.config.mic_energy_threshold
        self.recognizer.dynamic_energy_threshold = self.config.mic_dynamic_energy
        self.recognizer.pause_threshold = self.config.mic_pause_threshold
        self._microphone: Optional[sr.Microphone] = None
        self._is_calibrated = False
        self._lock = threading.Lock()
        self._mic_use_lock = MIC_HARDWARE_LOCK
        self._offline_model = None

    def _get_microphone(self) -> Optional[sr.Microphone]:
        with self._lock:
            if self._microphone is None:
                try:
                    self._microphone = sr.Microphone()
                except Exception as e:
                    logger.error("Failed to initialize microphone: %s", e)
                    return None
            return self._microphone

    def calibrate_ambient_noise(self, duration: float = 0.8) -> bool:
        mic = self._get_microphone()
        if mic is None:
            return False
        try:
            with self._mic_use_lock:
                with mic as source:
                    logger.info("Calibrating microphone for ambient noise (%s sec)...", duration)
                    self.recognizer.adjust_for_ambient_noise(source, duration=duration)
                    self._is_calibrated = True
                    logger.info("Calibrated energy threshold: %s", self.recognizer.energy_threshold)
            return True
        except Exception as e:
            logger.error("Ambient noise calibration failed: %s", e)
            return False

    def listen_once(
        self,
        timeout: float = 7.0,
        phrase_time_limit: float = 10.0,
        stop_event: Optional[threading.Event] = None,
        confirmation_mode: bool = False,
    ) -> Optional[str]:
        """Listens to the microphone once during active command capture and returns transcribed text."""
        if stop_event and stop_event.is_set():
            return None

        mic = self._get_microphone()
        if mic is None:
            return None

        if not self._is_calibrated:
            self.calibrate_ambient_noise(self.config.ambient_duration)

        if stop_event and stop_event.is_set():
            return None

        audio: Optional[sr.AudioData] = None
        listening_started = False
        try:
            with self._mic_use_lock:
                if stop_event and stop_event.is_set():
                    return None
                with mic as source:
                    self.event_bus.publish(AuraEvent.SPEECH_LISTENING_START)
                    listening_started = True
                    logger.info("Active listening for command...")
                    audio = self.recognizer.listen(
                        source,
                        timeout=timeout,
                        phrase_time_limit=phrase_time_limit
                    )
        except sr.WaitTimeoutError:
            logger.debug("Active listening timed out with no speech detected.")
            return None
        except Exception as e:
            logger.error("Error during audio recording: %s", e)
            with self._lock:
                self._microphone = None
                self._is_calibrated = False
            time.sleep(0.3)
            return None
        finally:
            if listening_started:
                self.event_bus.publish(AuraEvent.SPEECH_LISTENING_END)

        if audio is None or (stop_event and stop_event.is_set()):
            return None

        return self.transcribe_audio(audio, confirmation_mode=confirmation_mode)

    def transcribe_audio(self, audio: sr.AudioData, confirmation_mode: bool = False) -> Optional[str]:
        """Transcribes captured command audio using Google STT with offline Vosk fallback."""
        try:
            text = self.recognizer.recognize_google(
                audio,
                language=self.config.stt_language
            )
            clean_text = text.strip()
            if clean_text:
                logger.info("Transcribed (cloud STT): '%s'", clean_text)
                self.event_bus.publish(AuraEvent.SPEECH_TRANSCRIBED, {"text": clean_text})
                return clean_text
        except sr.UnknownValueError:
            logger.debug("Cloud STT did not recognize utterance; trying offline Vosk fallback.")
            return self._transcribe_offline_vosk(audio, confirmation_mode=confirmation_mode)
        except sr.RequestError as e:
            logger.warning("Cloud STT unreachable (%s); attempting offline Vosk transcription.", e)
            return self._transcribe_offline_vosk(audio, confirmation_mode=confirmation_mode)
        except Exception as e:
            logger.error("STT transcription error: %s", e)
        return None

    def _transcribe_offline_vosk(self, audio: sr.AudioData, confirmation_mode: bool = False) -> Optional[str]:
        """Offline fallback transcription using local Vosk model."""
        try:
            model_path = self.config.vosk_model_path
            if not model_path.exists():
                return None
            import vosk
            vosk.SetLogLevel(-1)
            if self._offline_model is None:
                self._offline_model = vosk.Model(str(model_path))

            pcm_data = audio.get_raw_data(convert_rate=16000, convert_width=2)
            if confirmation_mode:
                confirm_grammar = json.dumps([
                    "yes", "yeah", "yep", "sure", "ok", "okay",
                    "confirm", "send", "call", "no", "cancel", "stop", "[unk]",
                ])
                rec = vosk.KaldiRecognizer(self._offline_model, 16000, confirm_grammar)
            else:
                rec = vosk.KaldiRecognizer(self._offline_model, 16000)
            rec.AcceptWaveform(pcm_data)
            result = json.loads(rec.FinalResult())
            clean_text = result.get("text", "").strip()
            clean_text = " ".join(tok for tok in clean_text.split() if tok != "[unk]").strip()
            if clean_text:
                logger.info("Transcribed (offline Vosk): '%s'", clean_text)
                self.event_bus.publish(AuraEvent.SPEECH_TRANSCRIBED, {"text": clean_text})
                return clean_text
        except Exception as e:
            logger.debug("Offline Vosk transcription failed: %s", e)
        return None


_stt_instance: Optional[SpeechToTextEngine] = None


def get_stt() -> SpeechToTextEngine:
    global _stt_instance
    if _stt_instance is None:
        _stt_instance = SpeechToTextEngine()
    return _stt_instance
