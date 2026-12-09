"""Real codec checks for compact introductions and bounded failure cleanup."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import math
import struct
import subprocess
import wave

import pytest

from app.core.config import settings
from app.services import voice_service


def pcm_wav(seconds, *, rate=16000, channels=1):
    output = BytesIO()
    samples = [round(12000 * math.sin(2 * math.pi * 440 * frame / rate)) for frame in range(rate * seconds)]
    frames = b"".join(struct.pack("<h", sample) * channels for sample in samples)
    with wave.open(output, "wb") as audio:
        audio.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(frames)
    return output.getvalue()


def decode_mp3(data, tmp_path):
    path = tmp_path / "playback.mp3"
    path.write_bytes(data)
    result = subprocess.run([settings.FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-xerror",
                             "-i", str(path), "-ar", "16000", "-ac", "1", "-f", "s16le", "pipe:1"],
                            capture_output=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return result.stdout


@pytest.mark.parametrize("rate,channels", [(8000, 1), (16000, 1), (48000, 2)])
def test_wav_is_compact_playable_and_has_correct_duration(tmp_path, rate, channels):
    source = pcm_wav(2, rate=rate, channels=channels)
    encoded, suffix, mime, duration = voice_service.normalize_voice(source, ".wav")
    assert (suffix, mime, duration) == (".mp3", "audio/mpeg", 2000)
    assert len(encoded) < 12000 and len(encoded) < len(source)
    assert not encoded.startswith(b"ID3")
    decoded = decode_mp3(encoded, tmp_path)
    assert len(decoded) == 2 * 16000 * 2
    assert max(abs(sample) for (sample,) in struct.iter_unpack("<h", decoded)) > 1000


def test_sixty_second_wav_stays_below_250kb_with_no_source_tags(tmp_path):
    source = pcm_wav(60) + b"LISTprivate-fixture-metadata"
    encoded, suffix, mime, duration = voice_service.normalize_voice(source, ".wav")
    assert (suffix, mime, duration) == (".mp3", "audio/mpeg", 60000)
    assert len(encoded) < 250 * 1024
    assert b"private-fixture-metadata" not in encoded and not encoded.startswith(b"ID3")
    assert len(decode_mp3(encoded, tmp_path)) == 60 * 16000 * 2


def test_wav_duration_and_truncated_content_rejected_before_ffmpeg(monkeypatch):
    monkeypatch.setattr(voice_service.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("invalid WAV decoded"))
    with pytest.raises(ValueError, match="最长60"):
        voice_service.normalize_voice(pcm_wav(61), ".wav")
    with pytest.raises(ValueError, match="不完整"):
        voice_service.normalize_voice(pcm_wav(1)[:-2], ".wav")


@pytest.mark.parametrize("stage", ["decode", "encode"])
def test_transcode_timeout_removes_temporary_files(monkeypatch, stage):
    paths = []

    def timeout(command, **kwargs):
        if command[-1] == "pipe:1":
            paths.append(Path(command[command.index("-i") + 1]))
            if stage == "encode":
                return SimpleNamespace(returncode=0, stdout=b"\0\0" * 16000)
        else:
            paths.append(Path(command[-1]))
        assert 0 < kwargs["timeout"] <= voice_service.VOICE_TRANSCODE_TIMEOUT
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(voice_service.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="超时"):
        voice_service.normalize_voice(pcm_wav(1), ".wav")
    assert paths and all(not path.exists() for path in paths)


def test_missing_encoder_is_service_failure_and_removes_both_temporary_files(monkeypatch):
    paths = []

    def unavailable(command, **_kwargs):
        if command[-1] == "pipe:1":
            paths.append(Path(command[command.index("-i") + 1]))
            return SimpleNamespace(returncode=0, stdout=b"\0\0" * 16000)
        paths.append(Path(command[-1]))
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"Unknown encoder 'libmp3lame'")

    monkeypatch.setattr(voice_service.subprocess, "run", unavailable)
    with pytest.raises(voice_service.VoiceDecoderUnavailable):
        voice_service.normalize_voice(pcm_wav(1), ".wav")
    assert len(paths) == 2 and all(not path.exists() for path in paths)


def test_encoding_output_limit_rejects_oversized_result_and_cleans_file(monkeypatch):
    paths = []

    def oversized(command, **_kwargs):
        if command[-1] == "pipe:1":
            return SimpleNamespace(returncode=0, stdout=b"\0\0" * 16000)
        output = Path(command[-1])
        paths.append(output)
        output.write_bytes(b"x" * (voice_service.MAX_ENCODED_VOICE_BYTES + 2))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(voice_service.subprocess, "run", oversized)
    with pytest.raises(voice_service.VoiceDecoderUnavailable):
        voice_service.normalize_voice(pcm_wav(1), ".wav")
    assert paths and all(not path.exists() for path in paths)
