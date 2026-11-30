import tempfile
import unittest
import wave
import io
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from voice_protection import MAX_DURATION_SECONDS, _engine_root, _run_attack, _validate_wav, router


def create_wav(path: Path, *, channels: int = 1, seconds: float = 0.1) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(16_000)
        audio.writeframes(b"\x01\x00" * int(16_000 * seconds) * channels)


class VoiceProtectionValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_accepts_short_mono_pcm_wav(self) -> None:
        path = self.root / "sample.wav"
        create_wav(path, seconds=0.25)
        result = _validate_wav(path)
        self.assertEqual(result["sample_rate"], 16_000)
        self.assertEqual(result["duration_seconds"], 0.25)

    def test_rejects_stereo_audio(self) -> None:
        path = self.root / "stereo.wav"
        create_wav(path, channels=2)
        with self.assertRaisesRegex(ValueError, "mono 16-bit"):
            _validate_wav(path)

    def test_rejects_audio_over_30_seconds(self) -> None:
        path = self.root / "long.wav"
        create_wav(path, seconds=MAX_DURATION_SECONDS + 1)
        with self.assertRaisesRegex(ValueError, "30 seconds"):
            _validate_wav(path)

    def test_unconfigured_engine_fails_without_fake_output(self) -> None:
        with patch.dict("os.environ", {"GOOD_NOISE_ROOT": ""}):
            self.assertIsNone(_engine_root())
            with self.assertRaises(HTTPException) as raised:
                _run_attack(b"")
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("no protected audio was created", raised.exception.detail)


class VoiceProtectionRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        app = FastAPI()
        app.include_router(router)
        cls.client = TestClient(app)

    def test_malformed_wav_returns_422(self) -> None:
        response = self.client.post(
            "/api/voice-protection/process",
            files={"file": ("sample.wav", b"not a wav", "audio/wav")},
        )
        self.assertEqual(response.status_code, 422)

    def test_valid_audio_returns_503_when_engine_is_unconfigured(self) -> None:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16_000)
            audio.writeframes(b"\x01\x00" * 1_600)
        with patch.dict("os.environ", {"GOOD_NOISE_ROOT": ""}):
            response = self.client.post(
                "/api/voice-protection/process",
                files={"file": ("sample.wav", buffer.getvalue(), "audio/wav")},
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("no protected audio was created", response.json()["detail"])


if __name__ == "__main__":
    unittest.main()
