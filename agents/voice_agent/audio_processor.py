"""Audio validation, silence trimming, normalization, concatenation, and WAV/MP3 export."""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from typing import Sequence

from agents.voice_agent.schemas import AudioProcessingError, AudioValidationReport


def is_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_ffprobe_available() -> bool:
    return shutil.which("ffprobe") is not None


def is_mp3_encoder_available() -> bool:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return False
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return "libmp3lame" in (proc.stdout or "")
    except Exception:
        return False


def _read_wav_pcm(path: Path) -> tuple[int, int, int, list[int]]:
    """Read PCM16 WAV into (sample_rate, channels, sampwidth, interleaved_samples)."""
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sample_rate = wf.getframerate()
            nframes = wf.getnframes()
            raw = wf.readframes(nframes)
    except (wave.Error, OSError, EOFError) as exc:
        raise AudioProcessingError(
            f"Unable to decode WAV audio '{path.name}': {exc}",
            code="AUDIO_DECODE_FAILED",
        ) from exc

    if sampwidth != 2:
        raise AudioProcessingError(
            f"Unsupported WAV sample width {sampwidth * 8}-bit; expected 16-bit PCM.",
            code="AUDIO_DECODE_FAILED",
        )
    if nframes == 0 or not raw:
        raise AudioProcessingError(
            f"WAV file '{path.name}' contains zero audio frames.",
            code="EMPTY_AUDIO",
        )
    sample_count = len(raw) // 2
    samples = list(struct.unpack(f"<{sample_count}h", raw[: sample_count * 2]))
    return sample_rate, channels, sampwidth, samples


def _write_wav_pcm(path: Path, sample_rate: int, channels: int, samples: Sequence[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clamped = [max(-32768, min(32767, int(s))) for s in samples]
    raw = struct.pack(f"<{len(clamped)}h", *clamped)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(raw)


def _resample_pcm_linear(
    samples: Sequence[int],
    src_rate: int,
    dst_rate: int,
    src_channels: int,
    dst_channels: int,
) -> list[int]:
    """Convert channel layout and linearly resample PCM16 audio without external libs."""
    if not samples:
        return []

    # Step 1: normalize channels to dst_channels
    if src_channels == dst_channels:
        chan_samples = list(samples)
    elif src_channels == 1 and dst_channels == 2:
        chan_samples = []
        for s in samples:
            chan_samples.extend((s, s))
    elif src_channels == 2 and dst_channels == 1:
        chan_samples = [
            int((samples[i] + samples[i + 1]) / 2)
            for i in range(0, len(samples) - 1, 2)
        ]
    else:
        raise AudioProcessingError(
            f"Unsupported channel conversion {src_channels} -> {dst_channels}."
        )

    if src_rate == dst_rate:
        return chan_samples

    frame_count = len(chan_samples) // dst_channels
    if frame_count <= 1:
        return chan_samples
    new_frame_count = max(1, int(round(frame_count * (dst_rate / src_rate))))
    out: list[int] = []
    ratio = (frame_count - 1) / max(1, new_frame_count - 1)
    for out_idx in range(new_frame_count):
        src_pos = out_idx * ratio
        idx0 = int(src_pos)
        idx1 = min(frame_count - 1, idx0 + 1)
        frac = src_pos - idx0
        for ch in range(dst_channels):
            v0 = chan_samples[idx0 * dst_channels + ch]
            v1 = chan_samples[idx1 * dst_channels + ch]
            out.append(int(round(v0 + (v1 - v0) * frac)))
    return out


def inspect_and_validate_audio(
    file_path: Path | str,
    *,
    expected_format: str | None = None,
) -> AudioValidationReport:
    """Validate existence, size > 0, decodability, measurable duration, format, and sample rate."""
    path = Path(file_path)
    issues: list[str] = []

    if not path.exists() or not path.is_file():
        return AudioValidationReport(
            valid=False,
            file_exists=False,
            file_size_bytes=0,
            decodable=False,
            duration_seconds=0.0,
            audio_format=expected_format or path.suffix.lstrip(".").lower() or "unknown",
            sample_rate=0,
            channels=0,
            issues=["Audio file does not exist on disk."],
        )

    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        return AudioValidationReport(
            valid=False,
            file_exists=True,
            file_size_bytes=0,
            decodable=False,
            duration_seconds=0.0,
            audio_format=expected_format or path.suffix.lstrip(".").lower() or "unknown",
            sample_rate=0,
            channels=0,
            issues=["Audio file size is zero bytes."],
        )

    ext = path.suffix.lstrip(".").lower()
    if expected_format and ext and ext != expected_format.lower():
        issues.append(f"Expected format '{expected_format}' but file has extension '.{ext}'.")

    if ext == "wav":
        try:
            with wave.open(str(path), "rb") as wf:
                channels = wf.getnchannels()
                sample_rate = wf.getframerate()
                nframes = wf.getnframes()
                duration = round(nframes / float(sample_rate), 3) if sample_rate > 0 else 0.0
            if duration <= 0.0:
                issues.append("WAV audio duration is zero seconds.")
            return AudioValidationReport(
                valid=len(issues) == 0,
                file_exists=True,
                file_size_bytes=size_bytes,
                decodable=True,
                duration_seconds=duration,
                audio_format="wav",
                sample_rate=sample_rate,
                channels=channels,
                issues=issues,
            )
        except (wave.Error, OSError, EOFError) as exc:
            return AudioValidationReport(
                valid=False,
                file_exists=True,
                file_size_bytes=size_bytes,
                decodable=False,
                duration_seconds=0.0,
                audio_format="wav",
                sample_rate=0,
                channels=0,
                issues=[f"Failed to decode WAV file: {exc}"],
            )

    # Non-WAV (e.g., MP3): probe via ffprobe
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin:
        proc = subprocess.run(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_name,sample_rate,channels,duration:format=duration,format_name",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            return AudioValidationReport(
                valid=False,
                file_exists=True,
                file_size_bytes=size_bytes,
                decodable=False,
                duration_seconds=0.0,
                audio_format=ext or "unknown",
                sample_rate=0,
                channels=0,
                issues=[f"ffprobe failed to decode '{path.name}': {proc.stderr.strip()}"],
            )
        try:
            meta = json.loads(proc.stdout or "{}")
            streams = meta.get("streams") or []
            stream = streams[0] if streams else {}
            fmt = meta.get("format") or {}
            sample_rate = int(stream.get("sample_rate") or 0)
            channels = int(stream.get("channels") or 0)
            duration = round(float(stream.get("duration") or fmt.get("duration") or 0.0), 3)
            if duration <= 0.0 or sample_rate <= 0:
                issues.append("Decoded audio stream reports zero duration or invalid sample rate.")
            return AudioValidationReport(
                valid=len(issues) == 0,
                file_exists=True,
                file_size_bytes=size_bytes,
                decodable=True,
                duration_seconds=duration,
                audio_format=ext or str(stream.get("codec_name") or "unknown"),
                sample_rate=sample_rate,
                channels=channels,
                issues=issues,
            )
        except Exception as exc:
            return AudioValidationReport(
                valid=False,
                file_exists=True,
                file_size_bytes=size_bytes,
                decodable=False,
                duration_seconds=0.0,
                audio_format=ext or "unknown",
                sample_rate=0,
                channels=0,
                issues=[f"Unable to parse audio stream metadata: {exc}"],
            )

    return AudioValidationReport(
        valid=False,
        file_exists=True,
        file_size_bytes=size_bytes,
        decodable=False,
        duration_seconds=0.0,
        audio_format=ext or "unknown",
        sample_rate=0,
        channels=0,
        issues=[f"Cannot verify '.{ext}' decodability because ffprobe is not available."],
    )


def _ensure_wav_source(src_path: Path, scratch_wav: Path) -> Path:
    if src_path.suffix.lower() == ".wav":
        return src_path
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise AudioProcessingError(
            f"ffmpeg is required to process non-WAV audio '{src_path.name}'.",
            code="FFMPEG_NOT_AVAILABLE",
        )
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-i",
            str(src_path),
            "-acodec",
            "pcm_s16le",
            str(scratch_wav),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not scratch_wav.exists():
        raise AudioProcessingError(
            f"Failed to decode '{src_path.name}' to PCM WAV: {proc.stderr.strip()}",
            code="AUDIO_DECODE_FAILED",
        )
    return scratch_wav


def trim_silence_audio(
    src_path: Path | str,
    dst_path: Path | str,
    *,
    threshold_db: float = -42.0,
    pad_ms: int = 60,
) -> AudioValidationReport:
    """Trim leading and trailing silence into a NEW audio file (never overwrites original)."""
    src = Path(src_path)
    dst = Path(dst_path)
    scratch = dst.with_suffix(".decode_tmp.wav")
    try:
        wav_src = _ensure_wav_source(src, scratch)
        sr, ch, _sw, samples = _read_wav_pcm(wav_src)
        amp_threshold = int(round(32767 * (10.0 ** (threshold_db / 20.0))))
        frame_count = len(samples) // ch
        first_active = 0
        last_active = frame_count - 1

        for f in range(frame_count):
            peak = max(abs(samples[f * ch + c]) for c in range(ch))
            if peak > amp_threshold:
                first_active = f
                break
        else:
            # All silent — keep tiny original head rather than zero-length crash
            first_active = 0

        for f in range(frame_count - 1, -1, -1):
            peak = max(abs(samples[f * ch + c]) for c in range(ch))
            if peak > amp_threshold:
                last_active = f
                break

        pad_frames = int(round((pad_ms / 1000.0) * sr))
        start_f = max(0, first_active - pad_frames)
        end_f = min(frame_count, last_active + pad_frames + 1)
        if end_f <= start_f:
            start_f, end_f = 0, frame_count

        trimmed = samples[start_f * ch : end_f * ch]
        temp_wav = dst if dst.suffix.lower() == ".wav" else dst.with_suffix(".trimmed_tmp.wav")
        _write_wav_pcm(temp_wav, sr, ch, trimmed)
        if temp_wav != dst:
            export_audio(temp_wav, dst, output_format=dst.suffix.lstrip(".").lower())
            temp_wav.unlink(missing_ok=True)
        return inspect_and_validate_audio(dst)
    finally:
        scratch.unlink(missing_ok=True)


def normalize_volume_audio(
    src_path: Path | str,
    dst_path: Path | str,
    *,
    target_peak_db: float = -1.5,
    volume_multiplier: float = 1.0,
) -> AudioValidationReport:
    """Peak-normalize audio cleanly into a separate file without clipping."""
    src = Path(src_path)
    dst = Path(dst_path)
    scratch = dst.with_suffix(".decode_tmp.wav")
    try:
        wav_src = _ensure_wav_source(src, scratch)
        sr, ch, _sw, samples = _read_wav_pcm(wav_src)
        peak = max((abs(s) for s in samples), default=0)
        if peak == 0:
            scaled = list(samples)
        else:
            target_amp = 32767.0 * (10.0 ** (target_peak_db / 20.0)) * float(volume_multiplier)
            target_amp = min(32760.0, max(100.0, target_amp))
            gain = target_amp / float(peak)
            scaled = [max(-32768, min(32767, int(round(s * gain)))) for s in samples]

        temp_wav = dst if dst.suffix.lower() == ".wav" else dst.with_suffix(".norm_tmp.wav")
        _write_wav_pcm(temp_wav, sr, ch, scaled)
        if temp_wav != dst:
            export_audio(temp_wav, dst, output_format=dst.suffix.lstrip(".").lower())
            temp_wav.unlink(missing_ok=True)
        return inspect_and_validate_audio(dst)
    finally:
        scratch.unlink(missing_ok=True)


def concatenate_audio_files(
    ordered_inputs: Sequence[Path | str],
    dst_path: Path | str,
    *,
    pause_ms: int = 450,
    target_sample_rate: int | None = None,
    output_format: str = "wav",
    normalize_final: bool = False,
    trim_section_silence: bool = False,
) -> AudioValidationReport:
    """Concatenate ordered section audio files with exact silence pauses between sections."""
    if not ordered_inputs:
        raise AudioProcessingError("No audio files provided for concatenation.", code="EMPTY_AUDIO_LIST")

    dst = Path(dst_path)
    scratch_files: list[Path] = []
    try:
        decoded_chunks: list[tuple[int, int, list[int]]] = []
        for idx, raw_path in enumerate(ordered_inputs):
            src = Path(raw_path)
            scratch = dst.with_name(f".concat_dec_{idx}_{dst.stem}.wav")
            scratch_files.append(scratch)
            wav_path = _ensure_wav_source(src, scratch)
            sr, ch, _sw, samples = _read_wav_pcm(wav_path)
            if trim_section_silence:
                amp_threshold = int(round(32767 * (10.0 ** (-42.0 / 20.0))))
                frame_count = len(samples) // ch
                first_f, last_f = 0, frame_count - 1
                for f in range(frame_count):
                    if max(abs(samples[f * ch + c]) for c in range(ch)) > amp_threshold:
                        first_f = f
                        break
                for f in range(frame_count - 1, -1, -1):
                    if max(abs(samples[f * ch + c]) for c in range(ch)) > amp_threshold:
                        last_f = f
                        break
                pad = int(round(0.04 * sr))
                s_idx = max(0, first_f - pad) * ch
                e_idx = min(frame_count, last_f + pad + 1) * ch
                if e_idx > s_idx:
                    samples = samples[s_idx:e_idx]
            decoded_chunks.append((sr, ch, samples))

        base_sr = target_sample_rate or decoded_chunks[0][0]
        base_ch = decoded_chunks[0][1]
        pause_frames = max(0, int(round((max(0, int(pause_ms)) / 1000.0) * base_sr)))
        silence_block = [0] * (pause_frames * base_ch)

        combined: list[int] = []
        for idx, (sr, ch, samples) in enumerate(decoded_chunks):
            if idx > 0 and silence_block:
                combined.extend(silence_block)
            aligned = _resample_pcm_linear(samples, sr, base_sr, ch, base_ch)
            combined.extend(aligned)

        if normalize_final and combined:
            peak = max((abs(s) for s in combined), default=0)
            if peak > 0:
                gain = (32767.0 * (10.0 ** (-1.5 / 20.0))) / float(peak)
                combined = [max(-32768, min(32767, int(round(s * gain)))) for s in combined]

        temp_wav = dst if output_format.lower() == "wav" else dst.with_suffix(".combined_tmp.wav")
        if temp_wav != dst:
            scratch_files.append(temp_wav)
        _write_wav_pcm(temp_wav, base_sr, base_ch, combined)

        if output_format.lower() != "wav":
            return export_audio(temp_wav, dst, output_format=output_format)
        return inspect_and_validate_audio(dst, expected_format="wav")
    finally:
        for tmp in scratch_files:
            tmp.unlink(missing_ok=True)


def export_audio(
    src_path: Path | str,
    dst_path: Path | str,
    *,
    output_format: str = "wav",
    sample_rate: int | None = None,
) -> AudioValidationReport:
    """Export an existing audio file to WAV or MP3 (via ffmpeg/libmp3lame when available)."""
    src = Path(src_path)
    dst = Path(dst_path)
    fmt = output_format.strip().lower()
    if fmt not in {"wav", "mp3"}:
        raise AudioProcessingError(
            f"Unsupported audio export format '{output_format}'. Supported: wav, mp3.",
            code="UNSUPPORTED_AUDIO_FORMAT",
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "wav":
        scratch = dst.with_suffix(".export_dec.wav")
        try:
            wav_src = _ensure_wav_source(src, scratch)
            sr, ch, _sw, samples = _read_wav_pcm(wav_src)
            if sample_rate and sample_rate != sr:
                samples = _resample_pcm_linear(samples, sr, sample_rate, ch, ch)
                sr = sample_rate
            _write_wav_pcm(dst, sr, ch, samples)
            return inspect_and_validate_audio(dst, expected_format="wav")
        finally:
            scratch.unlink(missing_ok=True)

    # MP3 export requires ffmpeg + libmp3lame
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not is_mp3_encoder_available():
        raise AudioProcessingError(
            "MP3 export requires ffmpeg with libmp3lame encoder, which is not available on this host. Export to WAV instead.",
            code="MP3_ENCODER_UNAVAILABLE",
        )

    cmd = [ffmpeg_bin, "-y", "-i", str(src)]
    if sample_rate:
        cmd.extend(["-ar", str(int(sample_rate))])
    cmd.extend(["-codec:a", "libmp3lame", "-qscale:a", "2", str(dst)])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    if proc.returncode != 0 or not dst.exists():
        raise AudioProcessingError(
            f"FFmpeg MP3 export failed: {proc.stderr.strip()}",
            code="MP3_EXPORT_FAILED",
        )
    return inspect_and_validate_audio(dst, expected_format="mp3")
