"""
Text-to-Speech (TTS) Engine for Project AURA.
Features multi-engine support: High-fidelity Microsoft Neural TTS (edge-tts)
with automated offline fallback to Windows SAPI / PowerShell synthesis.
"""

from __future__ import annotations
import os
import sys
import time
import queue
import asyncio
import logging
import tempfile
import threading
from pathlib import Path
from typing import Optional

from aura.app.app_config import get_config
from aura.core.event_bus import get_event_bus, AuraEvent

logger = logging.getLogger("Aura.TTS")


class TTSEngine:
    def __init__(self):
        self.config = get_config().voice
        self.event_bus = get_event_bus()
        self._speech_queue: queue.Queue[Optional[str]] = queue.Queue()
        self._is_speaking = False
        self._stop_requested = False
        self._current_text = ""
        self._idle_event = threading.Event()
        self._idle_event.set()
        self._active_process = None
        self._state_lock = threading.Lock()
        self._pygame_lock = threading.Lock()
        self._worker_thread = threading.Thread(target=self._process_queue, daemon=True, name="Aura-TTS-Worker")
        self._worker_thread.start()

    def speak(self, text: str, block: bool = False) -> None:
        clean_text = text.strip()
        if not clean_text:
            return

        if block:
            with self._state_lock:
                self._stop_requested = False
                self._idle_event.clear()
                self._is_speaking = True
            try:
                self._synthesize_and_play(clean_text)
            finally:
                with self._state_lock:
                    if self._speech_queue.empty():
                        self._is_speaking = False
                        self._idle_event.set()
        else:
            # Mark speaking active BEFORE enqueuing to eliminate mic-pickup race
            with self._state_lock:
                self._stop_requested = False
                self._is_speaking = True
                self._idle_event.clear()
                self._speech_queue.put(clean_text)

    def wait_until_done(self, timeout: Optional[float] = None) -> bool:
        """Blocks until all queued TTS playback finishes."""
        return self._idle_event.wait(timeout=timeout)

    def stop(self) -> None:
        """Immediately interrupts any active TTS synthesis/playback and clears queued utterances."""
        with self._state_lock:
            self._stop_requested = True
            while not self._speech_queue.empty():
                try:
                    item = self._speech_queue.get_nowait()
                    if item is not None:
                        self._speech_queue.task_done()
                except queue.Empty:
                    break
        with self._pygame_lock:
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.music.stop()
                    pygame.mixer.music.unload()
            except Exception:
                pass
        proc = self._active_process
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=0.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        with self._state_lock:
            self._is_speaking = False
            self._idle_event.set()

    def shutdown(self) -> None:
        """Stops playback and shuts down the TTS background worker cleanly."""
        self.stop()
        self._speech_queue.put(None)
        if self._worker_thread.is_alive():
            self._worker_thread.join(timeout=2.0)

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking or not self._idle_event.is_set()

    @property
    def current_text(self) -> str:
        return self._current_text

    def _process_queue(self) -> None:
        while True:
            try:
                text = self._speech_queue.get()
                if text is None:
                    self._speech_queue.task_done()
                    break
                if not self._stop_requested:
                    self._synthesize_and_play(text)
                self._speech_queue.task_done()
                with self._state_lock:
                    if self._speech_queue.empty():
                        self._is_speaking = False
                        self._idle_event.set()
            except Exception as e:
                logger.error("Error in TTS worker queue: %s", e, exc_info=True)
                with self._state_lock:
                    if self._speech_queue.empty():
                        self._is_speaking = False
                        self._idle_event.set()

    def _synthesize_and_play(self, text: str) -> None:
        if self._stop_requested:
            return
        self._current_text = text
        self._is_speaking = True
        self._idle_event.clear()
        self.event_bus.publish(AuraEvent.SPEAK_START, {"text": text})

        played = False
        try:
            # 1. Attempt High-Fidelity Neural TTS via edge-tts
            if self.config.tts_engine == "edge-tts" and not self._stop_requested:
                played = self._speak_edge_tts(text)

            # 2. If Neural failed or offline mode, fallback to Windows native SAPI/PowerShell
            if not played and not self._stop_requested:
                played = self._speak_windows_native(text)

            # 3. If all else fails, use console log or audio beep
            if not played and not self._stop_requested:
                logger.warning("[TTS Fallback]: %s", text)
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:
                    pass
        finally:
            self._current_text = ""
            self.event_bus.publish(AuraEvent.SPEAK_END, {"text": text})

    def _speak_edge_tts(self, text: str) -> bool:
        try:
            import edge_tts
            import pygame

            temp_file = Path(tempfile.gettempdir()) / f"aura_tts_{os.getpid()}_{int(time.time()*1000)}.mp3"
            
            async def _generate():
                communicate = edge_tts.Communicate(
                    text=text,
                    voice=self.config.tts_voice,
                    rate=self.config.tts_rate,
                    pitch=self.config.tts_pitch,
                    volume=self.config.tts_volume
                )
                await communicate.save(str(temp_file))

            # Run in isolated event loop
            loop = asyncio.new_event_loop()
            loop.run_until_complete(_generate())
            loop.close()

            if self._stop_requested or not temp_file.exists() or temp_file.stat().st_size == 0:
                try:
                    temp_file.unlink(missing_ok=True)
                except Exception:
                    pass
                return self._stop_requested

            # Play audio via pygame mixer
            with self._pygame_lock:
                if self._stop_requested:
                    temp_file.unlink(missing_ok=True)
                    return True
                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.load(str(temp_file))
                pygame.mixer.music.play()

            while not self._stop_requested:
                with self._pygame_lock:
                    busy = pygame.mixer.get_init() and pygame.mixer.music.get_busy()
                if not busy:
                    break
                time.sleep(0.04)

            with self._pygame_lock:
                if pygame.mixer.get_init():
                    if self._stop_requested:
                        pygame.mixer.music.stop()
                    pygame.mixer.music.unload()

            try:
                temp_file.unlink(missing_ok=True)
            except Exception:
                pass

            return True
        except Exception as e:
            logger.debug("edge-tts synthesis failed, falling back to local TTS: %s", e)
            return False

    def _speak_windows_native(self, text: str) -> bool:
        """Fallback using Windows PowerShell System.Speech synthesiser."""
        try:
            escaped_text = text.replace('"', '""').replace("'", "''")
            cmd = (
                f'Add-Type -AssemblyName System.Speech; '
                f'$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; '
                f'$synth.Rate = 1; '
                f'$synth.Speak("{escaped_text}");'
            )
            import subprocess
            self._active_process = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", cmd],
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            )
            try:
                deadline = time.monotonic() + 45.0
                while self._active_process.poll() is None:
                    if self._stop_requested:
                        self._active_process.terminate()
                        return True
                    if time.monotonic() >= deadline:
                        self._active_process.terminate()
                        return False
                    time.sleep(0.08)
                return self._active_process.returncode == 0 or self._stop_requested
            finally:
                self._active_process = None
        except Exception as e:
            logger.debug("Windows PowerShell native TTS failed: %s", e)
            return False


_tts_instance: Optional[TTSEngine] = None


def get_tts() -> TTSEngine:
    global _tts_instance
    if _tts_instance is None:
        _tts_instance = TTSEngine()
    return _tts_instance

