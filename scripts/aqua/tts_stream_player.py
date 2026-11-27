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
import shutil
import signal
import subprocess
import sys
import threading

_ACTIVE_CHILD: subprocess.Popen | None = None
_STOPPING = False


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


def _synth_edge_mp3(text: str, out_mp3: Path, voice: str, rate: str, edge_cli: str) -> bool:
    if _STOPPING or not text.strip():
        return False
    for attempt_rate in (rate, "+0%"):
        if _STOPPING:
            return False
        try:
            import edge_tts

            async def _run():
                comm = edge_tts.Communicate(text, voice, rate=attempt_rate)
                await asyncio.wait_for(comm.save(str(out_mp3)), timeout=8.5)

            asyncio.run(_run())
            if out_mp3.is_file() and out_mp3.stat().st_size > 128:
                return True
        except Exception:
            pass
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
) -> tuple[Path | None, list[Path]]:
    out_mp3 = chunk_dir / f"tts_chunk_{idx:03d}.mp3"
    out_wav = chunk_dir / f"tts_chunk_{idx:03d}.wav"
    temps = [out_mp3, out_wav]
    if not _synth_edge_mp3(chunk_text, out_mp3, voice, rate, edge_cli):
        return None, temps
    # Skip unnecessary ffmpeg MP3->WAV transcoding when mpv/ffplay can play MP3 directly.
    if direct_mp3_player:
        return out_mp3, temps
    if play_bin and ffmpeg_bin:
        try:
            subprocess.run(
                [ffmpeg_bin, "-y", "-loglevel", "quiet", "-i", str(out_mp3), str(out_wav)],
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
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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


def main() -> int:
    if len(sys.argv) < 2:
        return 1
    manifest_path = Path(sys.argv[1])
    if not manifest_path.is_file():
        return 1

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    to_unlink: list[Path] = [manifest_path]
    run_dir_to_clean: Path | None = None
    pid_file_path: Path | None = None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        first_audio = Path(str(data.get("firstAudioPath") or ""))
        first_mp3 = Path(str(data.get("firstMp3Path") or "")) if data.get("firstMp3Path") else None
        remaining = [str(c) for c in (data.get("remainingChunks") or []) if str(c).strip()]
        voice = str(data.get("voice") or "en-US-AvaMultilingualNeural")
        rate = str(data.get("rate") or "+4%")
        chunk_dir = Path(str(data.get("chunkDir") or manifest_path.parent))
        if chunk_dir.name.startswith("tts_run_") and chunk_dir.is_dir():
            run_dir_to_clean = chunk_dir
        raw_pid_file = str(data.get("pidFile") or "").strip()
        if raw_pid_file:
            pid_file_path = Path(raw_pid_file)
        play_bin = str(data.get("playBin") or "")
        ffmpeg_bin = str(data.get("ffmpegBin") or "")
        ffplay_bin = str(data.get("ffplayBin") or "")
        mpv_bin = str(data.get("mpvBin") or shutil.which("mpv") or "")
        edge_cli = str(data.get("edgeCli") or "")
        direct_mp3_player = bool(mpv_bin or ffplay_bin)

        if first_audio.is_file():
            to_unlink.append(first_audio)
        if first_mp3 and first_mp3.is_file():
            to_unlink.append(first_mp3)

        slot_events = [threading.Event() for _ in remaining]
        slot_results: list[tuple[Path | None, list[Path]]] = [(None, []) for _ in remaining]

        def _prefetch_worker() -> None:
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
                    )
                except Exception:
                    slot_results[idx_zero] = (None, [])
                finally:
                    slot_events[idx_zero].set()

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
