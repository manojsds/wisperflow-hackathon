from __future__ import annotations

import asyncio
import math
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import yaml
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

router = APIRouter(prefix="/api/voice-protection", tags=["voice protection"])
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_DURATION_SECONDS = 30
MIN_SAMPLE_RATE = 8_000
MAX_SAMPLE_RATE = 96_000
METRICS_PATTERN = re.compile(
    r"SNR=([+-]?\d+(?:\.\d+)?) dB \| speaker-sim after=([+-]?\d+(?:\.\d+)?)"
)


def _engine_root() -> Path | None:
    value = os.environ.get("GOOD_NOISE_ROOT", "").strip()
    if not value:
        return None
    root = Path(value).expanduser().resolve()
    if not (root / "run.py").is_file() or not (root / "config" / "default.yaml").is_file():
        return None
    return root


def _validate_wav(path: Path) -> dict:
    try:
        with wave.open(str(path), "rb") as audio:
            channels = audio.getnchannels()
            sample_width = audio.getsampwidth()
            sample_rate = audio.getframerate()
            frame_count = audio.getnframes()
            if audio.getcomptype() != "NONE":
                raise ValueError("Only uncompressed PCM WAV is supported.")
            if channels != 1 or sample_width != 2:
                raise ValueError("Audio must be mono 16-bit PCM WAV.")
            if not MIN_SAMPLE_RATE <= sample_rate <= MAX_SAMPLE_RATE:
                raise ValueError("Sample rate must be between 8 kHz and 96 kHz.")
            duration = frame_count / sample_rate if sample_rate else 0
            if frame_count == 0 or duration > MAX_DURATION_SECONDS:
                raise ValueError("Audio must contain speech and be no longer than 30 seconds.")
            expected_size = frame_count * channels * sample_width
            if len(audio.readframes(frame_count)) != expected_size:
                raise ValueError("The WAV audio data is incomplete.")
            return {
                "sample_rate": sample_rate,
                "duration_seconds": round(duration, 2),
            }
    except (OSError, EOFError, wave.Error) as exc:
        raise ValueError("The upload is not a valid PCM WAV file.") from exc


def _run_attack(source: bytes) -> tuple[bytes, dict]:
    root = _engine_root()
    if root is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Voice protection is not configured. Set GOOD_NOISE_ROOT to an "
                "authorized Good Noise checkout; no protected audio was created."
            ),
        )

    iterations_text = os.environ.get("VOICEGUARD_PGD_ITERATIONS", "12")
    try:
        iterations = int(iterations_text)
    except ValueError as exc:
        raise HTTPException(status_code=500, detail="VOICEGUARD_PGD_ITERATIONS must be an integer.") from exc
    if not 1 <= iterations <= 200:
        raise HTTPException(status_code=500, detail="VOICEGUARD_PGD_ITERATIONS must be between 1 and 200.")

    try:
        with tempfile.TemporaryDirectory(prefix="navi-vica-voice-") as workdir:
            work = Path(workdir)
            input_path = work / "input.wav"
            output_path = work / "protected.wav"
            config_path = work / "demo-config.yaml"
            input_path.write_bytes(source)
            audio_info = _validate_wav(input_path)

            config = yaml.safe_load((root / "config" / "default.yaml").read_text(encoding="utf-8"))
            config.setdefault("attacks", {}).setdefault("pgd_embedding", {})["iterations"] = iterations
            config["attacks"]["pgd_embedding"]["target_mode"] = "none"
            config.setdefault("logging", {}).update(
                {
                    "ledger": str(work / "ledger.jsonl"),
                    "output_dir": str(work / "outputs"),
                    "save_perturbed": False,
                }
            )
            config_path.write_text(yaml.safe_dump(config), encoding="utf-8")

            result = subprocess.run(
                [
                    os.environ.get("PYTHON", os.sys.executable),
                    str(root / "run.py"),
                    str(input_path),
                    "--attack",
                    "pgd_embedding",
                    "--config",
                    str(config_path),
                    "--output",
                    str(output_path),
                    "--device",
                    "cpu",
                    "--no-metrics",
                ],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            if result.returncode:
                detail = (result.stderr or result.stdout).strip().splitlines()
                reason = detail[-1][:400] if detail else "The engine returned an error."
                raise HTTPException(
                    status_code=502,
                    detail=f"Voice protection failed; no protected file is available. {reason}",
                )
            if not output_path.is_file() or not output_path.stat().st_size:
                raise HTTPException(
                    status_code=502,
                    detail="The protection engine produced no output; no protected file is available.",
                )

            protected_info = _validate_wav(output_path)
            output = result.stdout + "\n" + result.stderr
            match = METRICS_PATTERN.search(output)
            metrics = {
                "algorithm": "Good Noise pgd_embedding (ECAPA-TDNN)",
                "iterations": iterations,
                "input_duration_seconds": audio_info["duration_seconds"],
                "input_sample_rate": audio_info["sample_rate"],
                "output_sample_rate": protected_info["sample_rate"],
                "snr_db": float(match.group(1)) if match else None,
                "speaker_similarity": float(match.group(2)) if match else None,
                "speaker_model": "ECAPA-TDNN only; not a universal cloning test",
            }
            if metrics["speaker_similarity"] is not None and not -1.0 <= metrics["speaker_similarity"] <= 1.0:
                raise HTTPException(status_code=502, detail="The engine returned an invalid similarity measurement.")
            if metrics["snr_db"] is not None and not math.isfinite(metrics["snr_db"]):
                metrics["snr_db"] = None
            return output_path.read_bytes(), metrics
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=504,
            detail="Voice protection exceeded the 5-minute demo limit; no result is available.",
        ) from exc
    except HTTPException:
        raise
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Voice protection could not process this audio: {type(exc).__name__}.",
        ) from exc


@router.get("/health")
async def protection_health():
    root = _engine_root()
    return {
        "status": "configured" if root else "unavailable",
        "engine": "Good Noise pgd_embedding on CPU" if root else None,
        "requires_api_key": False,
        "note": (
            "The CPU engine and model are checked only when processing starts."
            if root
            else "Set GOOD_NOISE_ROOT to an authorized Good Noise checkout."
        ),
    }


@router.post("/process")
async def protect_voice(file: UploadFile = File(...)):
    if Path(file.filename or "").suffix.lower() != ".wav":
        raise HTTPException(status_code=415, detail="Upload mono 16-bit PCM WAV audio.")
    try:
        source = await file.read(MAX_UPLOAD_BYTES + 1)
        if not source:
            raise HTTPException(status_code=400, detail="The uploaded audio is empty.")
        if len(source) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Audio exceeds the 20 MiB limit.")
        try:
            _validate_wav_from_bytes(source)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        protected, metrics = await asyncio.to_thread(_run_attack, source)
        headers = {
            "X-VoiceGuard-Status": "protected",
            "X-VoiceGuard-Algorithm": metrics["algorithm"],
            "X-VoiceGuard-Iterations": str(metrics["iterations"]),
            "X-VoiceGuard-SNR-dB": str(metrics["snr_db"]) if metrics["snr_db"] is not None else "not-evaluated",
            "X-VoiceGuard-Speaker-Similarity": (
                str(metrics["speaker_similarity"])
                if metrics["speaker_similarity"] is not None
                else "not-evaluated"
            ),
            "X-VoiceGuard-Duration": str(metrics["input_duration_seconds"]),
        }
        return Response(content=protected, media_type="audio/wav", headers=headers)
    finally:
        await file.close()


def _validate_wav_from_bytes(source: bytes) -> dict:
    with tempfile.NamedTemporaryFile(prefix="navi-vica-check-", suffix=".wav", delete=False) as temp:
        path = Path(temp.name)
        temp.write(source)
    try:
        return _validate_wav(path)
    finally:
        path.unlink(missing_ok=True)
