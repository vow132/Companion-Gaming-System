"""Public voice introductions and structured profile compatibility."""
from io import BytesIO
import wave
import subprocess

import pytest

from app.schemas.booster_profile import ProfilePreferences
from app.core.config import settings
from app.services.voice_service import normalize_voice
from tests.conftest import auth_header


def wav(seconds=1):
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0" * (16000 * seconds))
    return output.getvalue()


def test_audio_bounds_and_tag_removal():
    clean, ext, mime, duration = normalize_voice(wav(), ".wav")
    assert (ext, mime, duration) == (".wav", "audio/wav", 1000)
    with wave.open(BytesIO(clean), "rb") as decoded:
        assert decoded.getnframes() == 16000
    with pytest.raises(ValueError, match="最长60"):
        normalize_voice(wav(61), ".wav")
    frames = (b"\xff\xfb\x90\x00" + b"\0" * 413) * 12
    id3 = b"ID3\x04\x00\x00\x00\x00\x00\x04" + b"test"
    clean, ext, mime, duration = normalize_voice(id3 + frames + b"TAG" + b"private".ljust(125, b"\0"), ".mp3")
    assert ext == ".wav" and mime == "audio/wav" and duration > 0
    assert b"private" not in clean
    with wave.open(BytesIO(clean), "rb") as decoded:
        assert decoded.getnchannels() == 1 and decoded.getframerate() == 16000
    with pytest.raises(ValueError):
        normalize_voice((b"\xff\xfb\x90\x00" + b"\xff" * 413) * 12, ".mp3")


def test_profile_fields_and_overnight_windows():
    data = ProfilePreferences(heroes=[" 阿狸 ", "阿狸"], rank_tags=["钻石"], regular_hours=[
        {"weekday": 6, "start": "22:00", "end": "02:00"},
        {"weekday": 0, "start": "02:00", "end": "04:00"},
    ])
    assert data.heroes == ["阿狸"]
    with pytest.raises(ValueError, match="重叠"):
        ProfilePreferences(regular_hours=[{"weekday": 6, "start": "22:00", "end": "02:00"},
                                          {"weekday": 0, "start": "01:00", "end": "03:00"}])
    with pytest.raises(ValueError):
        ProfilePreferences(heroes="not a list")


@pytest.mark.parametrize("rate", [8000, 11025, 16000])
def test_gapless_sixty_second_mp3_uses_decoded_duration(tmp_path, rate):
    path = tmp_path / f"sixty-{rate}.mp3"
    encoded = subprocess.run([settings.FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                              "-i", f"anullsrc=r={rate}:cl=mono", "-t", "60", "-c:a", "libmp3lame",
                              "-b:a", "64k", "-metadata", "title=private fixture title", str(path)],
                             capture_output=True, timeout=15, check=False)
    assert encoded.returncode == 0, encoded.stderr.decode(errors="replace")
    clean, ext, mime, duration = normalize_voice(path.read_bytes(), ".mp3")
    assert (ext, mime, duration) == (".wav", "audio/wav", 60000)
    assert b"private fixture" not in clean
    with wave.open(BytesIO(clean), "rb") as decoded:
        assert decoded.getnframes() == 60 * 16000


async def test_voice_upload_replace_delete_and_profile_update(client, booster_user, registered_user):
    headers = auth_header(booster_user)
    first = await client.post("/boosters/me/voice", headers=headers, files={"audio": ("intro.wav", wav(), "audio/wav")})
    assert first.status_code == 200, first.text
    assert first.json()["duration_seconds"] == 1
    second = await client.post("/boosters/me/voice", headers=headers, files={"audio": ("replacement.wav", wav(2), "audio/wav")})
    assert second.status_code == 200 and second.json()["url"] != first.json()["url"]
    updated = await client.patch("/boosters/me/profile", headers=headers, json={"heroes": ["阿狸"], "rank_tags": ["钻石"],
                                "regular_hours": [{"weekday": 1, "start": "20:00", "end": "23:00"}]})
    assert updated.status_code == 200, updated.text
    assert updated.json()["voice_duration_seconds"] == 2 and updated.json()["heroes"] == ["阿狸"]
    public = await client.get(f"/boosters/{booster_user['user']['id']}")
    assert public.status_code == 200 and public.json()["rank_tags"] == ["钻石"]
    assert (await client.post("/boosters/me/voice", headers=auth_header(registered_user), files={"audio": ("intro.wav", wav(), "audio/wav")})).status_code == 403
    deleted = await client.delete("/boosters/me/voice", headers=headers)
    assert deleted.status_code == 200
    public = await client.get(f"/boosters/{booster_user['user']['id']}")
    assert public.json()["voice_url"] is None and public.json()["voice_duration_seconds"] is None


async def test_legacy_profile_defaults_and_invalid_audio(client, booster_user):
    profile = await client.get(f"/boosters/{booster_user['user']['id']}")
    assert profile.status_code == 200
    assert profile.json()["heroes"] == [] and profile.json()["regular_hours"] == [] and profile.json()["voice_url"] is None
    invalid = await client.post("/boosters/me/voice", headers=auth_header(booster_user), files={"audio": ("fake.mp3", b"<script>bad</script>", "audio/mpeg")})
    assert invalid.status_code == 400
