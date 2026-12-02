#!/usr/bin/env python3
"""Detached streaming sentence-chunked TTS player for Alis-Companion.

Plays pre-synthesized chunk 0 immediately while synthesizing subsequent chunks
one step ahead on a background worker thread using the single canonical
multilingual voice (`en-US-AvaMultilingualNeural`), ensuring uninterrupted
playback and instant SIGTERM process-group teardown.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any

_ACTIVE_CHILD: subprocess.Popen | None = None
_STOPPING = False


class _EdgeSynthSession:
    """Owns one reusable asyncio loop & aiohttp TCPConnector per worker thread."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._connector: Any = None

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None or self._loop.is_closed():
            self._loop = asyncio.new_event_loop()
            self._connector = None
        return self._loop

    def _get_or_create_connector(self) -> Any:
        if self._connector is None or getattr(self._connector, "closed", False):
            import aiohttp

            self._connector = aiohttp.TCPConnector(limit=2, ttl_dns_cache=300)
        return self._connector

    def run_synth(self, text: str, voice: str, rate: str, out_mp3: Path, timeout_sec: float = 8.5) -> None:
        import edge_tts

        loop = self._ensure_loop()

        async def _do() -> None:
            connector = None
            try:
                connector = self._get_or_create_connector()
            except Exception:
                connector = None
            if connector is not None:
                try:
                    comm = edge_tts.Communicate(text, voice, rate=rate, connector=connector)
                except TypeError:
                    comm = edge_tts.Communicate(text, voice, rate=rate)
            else:
                comm = edge_tts.Communicate(text, voice, rate=rate)
            await asyncio.wait_for(comm.save(str(out_mp3)), timeout=timeout_sec)

        loop.run_until_complete(_do())

    def close(self) -> None:
        if self._loop is not None and not self._loop.is_closed():
            try:
                if self._connector is not None and not getattr(self._connector, "closed", False):
                    self._loop.run_until_complete(self._connector.close())
            except Exception:
                pass
            try:
                self._loop.close()
            except Exception:
                pass
        self._connector = None
        self._loop = None


def _cleanup_child() -> None:
    global _ACTIVE_CHILD
    proc = _ACTIVE_CHILD
    _ACTIVE_CHILD = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.5)
            except Exception:
                pass


def _handle_signal(_signum: int, _frame) -> None:
    global _STOPPING
    _STOPPING = True
    _cleanup_child()
    raise SystemExit(0)


def _synth_edge_mp3(
    text: str,
    out_mp3: Path,
    voice: str,
    rate: str,
    edge_cli: str,
    synth_session: _EdgeSynthSession | None = None,
) -> bool:
    if _STOPPING or not text.strip():
        return False
    owns_session = synth_session is None
    sess = _EdgeSynthSession() if owns_session else synth_session
    try:
        for attempt_rate in (rate, "+0%"):
            if _STOPPING:
                return False
            try:
                sess.run_synth(text, voice, attempt_rate, out_mp3, timeout_sec=8.5)
                if out_mp3.is_file() and out_mp3.stat().st_size > 128:
                    return True
            except Exception:
                pass
    finally:
        if owns_session:
            sess.close()
    if edge_cli and not _STOPPING:
        for attempt_rate in (rate, "+0%"):
            if _STOPPING:
                return False
            try:
                subprocess.run(
                    [edge_cli, "--voice", voice, "--rate", attempt_rate, "--text", text, "--write-media", str(out_mp3)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=9.0,
                    check=False,
                )
                if out_mp3.is_file() and out_mp3.stat().st_size > 128:
                    return True
            except Exception:
                pass
    return False


def _prepare_chunk(
    idx: int,
    chunk_text: str,
    chunk_dir: Path,
    voice: str,
    rate: str,
    edge_cli: str,
    play_bin: str,
    ffmpeg_bin: str,
    direct_mp3_player: bool = False,
    synth_session: _EdgeSynthSession | None = None,
) -> tuple[Path | None, list[Path]]:
    out_mp3 = chunk_dir / f"tts_chunk_{idx:03d}.mp3"
    out_wav = chunk_dir / f"tts_chunk_{idx:03d}.wav"
    temps = [out_mp3, out_wav]
    if not _synth_edge_mp3(chunk_text, out_mp3, voice, rate, edge_cli, synth_session=synth_session):
        return None, temps
    # Skip unnecessary ffmpeg MP3->WAV transcoding when mpv/ffplay can play MP3 directly.
    if direct_mp3_player:
        return out_mp3, temps
    if play_bin and ffmpeg_bin:
        try:
            subprocess.run(
                [ffmpeg_bin, "-y", "-loglevel", "quiet", "-threads", "1", "-i", str(out_mp3), "-threads", "1", str(out_wav)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4.5,
                check=False,
            )
            if out_wav.is_file() and out_wav.stat().st_size > 64:
                return out_wav, temps
        except Exception:
            pass
    return out_mp3, temps


def _play_file(path: Path, play_bin: str, ffplay_bin: str, mpv_bin: str = "") -> None:
    global _ACTIVE_CHILD
    if _STOPPING or not path or not path.is_file():
        return
    if path.suffix.lower() == ".wav" and play_bin:
        cmd = [play_bin, str(path)]
    elif path.suffix.lower() == ".mp3" and mpv_bin:
        cmd = [mpv_bin, "--no-video", "--really-quiet", "--audio-display=no", str(path)]
    elif ffplay_bin:
        cmd = [ffplay_bin, "-nodisp", "-autoexit", "-loglevel", "quiet", str(path)]
    elif mpv_bin:
        cmd = [mpv_bin, "--no-video", "--really-quiet", "--audio-display=no", str(path)]
    elif play_bin:
        cmd = [play_bin, str(path)]
    else:
        return
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return
    _ACTIVE_CHILD = proc
    try:
        proc.wait(timeout=45.0)
    except Exception:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.5)
                except Exception:
                    pass
    finally:
        if _ACTIVE_CHILD is proc:
            _ACTIVE_CHILD = None


def _run_stream_queue(
    queue_file: Path,
    first_audio: Path | None,
    first_mp3: Path | None,
    chunk_dir: Path,
    voice: str,
    rate: str,
    edge_cli: str,
    play_bin: str,
    ffmpeg_bin: str,
    ffplay_bin: str,
    mpv_bin: str,
    direct_mp3_player: bool,
    to_unlink: list[Path],
) -> int:
    """Play chunks appended incrementally as JSONL lines to `queue_file` until `{"eof": true}`."""
    to_unlink.append(queue_file)
    text_q: queue.Queue[str | None] = queue.Queue()
    audio_q: queue.Queue[tuple[Path | None, list[Path]] | None] = queue.Queue()

    def _synth_worker() -> None:
        idx = 1
        synth_session = _EdgeSynthSession()
        try:
            while not _STOPPING:
                try:
                    item = text_q.get(timeout=0.1)
                except queue.Empty:
                    continue
                if item is None:
                    break
                if _STOPPING:
                    break
                try:
                    audio_file, temps = _prepare_chunk(
                        idx,
                        item,
                        chunk_dir,
                        voice,
                        rate,
                        edge_cli,
                        play_bin,
                        ffmpeg_bin,
                        direct_mp3_player,
                        synth_session=synth_session,
                    )
                    audio_q.put((audio_file, temps))
                except Exception:
                    audio_q.put((None, []))
                idx += 1
        finally:
            synth_session.close()
            audio_q.put(None)

    def _reader_worker() -> None:
        offset = 0
        partial = ""
        last_activity = time.monotonic()
        eof_seen = False
        try:
            while not _STOPPING and not eof_seen:
                if time.monotonic() - last_activity > 95.0:
                    break
                if queue_file.is_file():
                    try:
                        with open(queue_file, "r", encoding="utf-8", errors="replace") as fh:
                            fh.seek(offset)
                            chunk = fh.read()
                            offset = fh.tell()
                    except OSError:
                        chunk = ""
                    if chunk:
                        last_activity = time.monotonic()
                        partial += chunk
                        while "\n" in partial:
                            line, partial = partial.split("\n", 1)
                            clean_line = line.strip()
                            if not clean_line:
                                continue
                            if clean_line.startswith("{"):
                                try:
                                    obj = json.loads(clean_line)
                                except Exception:
                                    obj = {}
                                if isinstance(obj, dict):
                                    if obj.get("eof"):
                                        eof_seen = True
                                        break
                                    txt = str(obj.get("text") or "").strip()
                                    if txt:
                                        text_q.put(txt)
                            else:
                                text_q.put(clean_line)
                if not eof_seen:
                    time.sleep(0.05)
            if partial.strip() and not _STOPPING and not eof_seen:
                rem = partial.strip()
                if rem.startswith("{"):
                    try:
                        obj = json.loads(rem)
                        if isinstance(obj, dict) and obj.get("text") and not obj.get("eof"):
                            text_q.put(str(obj["text"]).strip())
                    except Exception:
                        pass
                else:
                    text_q.put(rem)
        finally:
            text_q.put(None)

    synth_t = threading.Thread(target=_synth_worker, daemon=True, name="tts-live-synth")
    reader_t = threading.Thread(target=_reader_worker, daemon=True, name="tts-live-reader")
    synth_t.start()
    reader_t.start()

    if first_audio is not None and first_audio.is_file() and not _STOPPING:
        _play_file(first_audio, play_bin, ffplay_bin, mpv_bin)
        for p_done in (first_audio, first_mp3):
            if p_done is not None:
                try:
                    p_done.unlink(missing_ok=True)
                except OSError:
                    pass

    while not _STOPPING:
        try:
            item = audio_q.get(timeout=0.1)
        except queue.Empty:
            if not synth_t.is_alive() and audio_q.empty():
                break
            continue
        if item is None:
            break
        audio_file, temps = item
        if audio_file and audio_file.is_file() and not _STOPPING:
            _play_file(audio_file, play_bin, ffplay_bin, mpv_bin)
        for p_tmp in list(temps) + ([audio_file] if audio_file is not None else []):
            if p_tmp is not None:
                try:
                    p_tmp.unlink(missing_ok=True)
                except OSError:
                    pass
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    queue_override = ""
    if sys.argv[1] == "--stream-queue":
        if len(sys.argv) < 3:
            return 1
        queue_override = sys.argv[2]
        manifest_path = Path(sys.argv[3]) if len(sys.argv) >= 4 else None
    else:
        manifest_path = Path(sys.argv[1])
        if not manifest_path.is_file():
            return 1

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    to_unlink: list[Path] = [manifest_path] if manifest_path is not None else []
    run_dir_to_clean: Path | None = None
    pid_file_path: Path | None = None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path is not None else {}
        first_audio_raw = str(data.get("firstAudioPath") or "").strip()
        first_audio = Path(first_audio_raw) if first_audio_raw else Path("")
        first_mp3 = Path(str(data.get("firstMp3Path") or "")) if data.get("firstMp3Path") else None
        remaining = [str(c) for c in (data.get("remainingChunks") or []) if str(c).strip()]
        voice = str(data.get("voice") or "en-US-AvaMultilingualNeural")
        rate = str(data.get("rate") or "+4%")
        queue_raw = queue_override or str(data.get("streamQueuePath") or "").strip()
        default_dir = (Path(queue_raw).parent if queue_raw else (manifest_path.parent if manifest_path else Path.cwd()))
        chunk_dir = Path(str(data.get("chunkDir") or default_dir))
        if chunk_dir.name.startswith("tts_run_") and chunk_dir.is_dir():
            run_dir_to_clean = chunk_dir
        raw_pid_file = str(data.get("pidFile") or "").strip()
        if raw_pid_file:
            pid_file_path = Path(raw_pid_file)
        play_bin = str(data.get("playBin") or shutil.which("pw-play") or shutil.which("paplay") or "")
        ffmpeg_bin = str(data.get("ffmpegBin") or shutil.which("ffmpeg") or "")
        ffplay_bin = str(data.get("ffplayBin") or shutil.which("ffplay") or "")
        mpv_bin = str(data.get("mpvBin") or shutil.which("mpv") or "")
        edge_cli = str(data.get("edgeCli") or shutil.which("edge-tts") or "")
        direct_mp3_player = bool(mpv_bin or ffplay_bin)

        if first_audio_raw and first_audio.is_file():
            to_unlink.append(first_audio)
        if first_mp3 and first_mp3.is_file():
            to_unlink.append(first_mp3)

        if queue_raw:
            return _run_stream_queue(
                Path(queue_raw),
                first_audio if first_audio_raw else None,
                first_mp3,
                chunk_dir,
                voice,
                rate,
                edge_cli,
                play_bin,
                ffmpeg_bin,
                ffplay_bin,
                mpv_bin,
                direct_mp3_player,
                to_unlink,
            )

        slot_events = [threading.Event() for _ in remaining]
        slot_results: list[tuple[Path | None, list[Path]]] = [(None, []) for _ in remaining]

        def _prefetch_worker() -> None:
            synth_session = _EdgeSynthSession()
            try:
                for idx_zero, chunk_txt in enumerate(remaining):
                    if _STOPPING:
                        slot_events[idx_zero].set()
                        continue
                    try:
                        slot_results[idx_zero] = _prepare_chunk(
                            idx_zero + 1,
                            chunk_txt,
                            chunk_dir,
                            voice,
                            rate,
                            edge_cli,
                            play_bin,
                            ffmpeg_bin,
                            direct_mp3_player,
                            synth_session=synth_session,
                        )
                    except Exception:
                        slot_results[idx_zero] = (None, [])
                    finally:
                        slot_events[idx_zero].set()
            finally:
                synth_session.close()

        if remaining:
            prefetch_thread = threading.Thread(target=_prefetch_worker, daemon=True, name="tts-prefetch")
            prefetch_thread.start()

        if first_audio.is_file() and not _STOPPING:
            _play_file(first_audio, play_bin, ffplay_bin, mpv_bin)

        for idx_zero, ev in enumerate(slot_events):
            while not ev.wait(timeout=0.1):
                if _STOPPING:
                    break
            if _STOPPING:
                break
            audio_file, temps = slot_results[idx_zero]
            to_unlink.extend(temps)
            if audio_file and audio_file.is_file() and not _STOPPING:
                _play_file(audio_file, play_bin, ffplay_bin, mpv_bin)
        return 0
    finally:
        _cleanup_child()
        for p in to_unlink:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        if run_dir_to_clean is not None:
            try:
                shutil.rmtree(run_dir_to_clean, ignore_errors=True)
            except OSError:
                pass
        if pid_file_path is not None and pid_file_path.is_file():
            try:
                pdata = json.loads(pid_file_path.read_text(encoding="utf-8"))
                if isinstance(pdata, dict) and int(pdata.get("pid") or 0) == os.getpid():
                    pid_file_path.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass


if __name__ == "__main__":
    raise SystemExit(main())
