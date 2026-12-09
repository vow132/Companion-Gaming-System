"""Bounded MP3/PCM WAV introductions, stored as compact metadata-free MP3."""
from io import BytesIO
from pathlib import Path
from uuid import uuid4
import wave
import os
import subprocess
import tempfile
import time

import anyio
from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from app.core.post_commit import run_after_commit
from app.core.config import settings
from app.models.user import User, UserRole
from app.services import storage_service

MAX_VOICE_BYTES = 5 * 1024 * 1024
MAX_VOICE_SECONDS = 60
VOICE_SAMPLE_RATE = 16000
MAX_ENCODED_VOICE_BYTES = 256 * 1024
VOICE_TRANSCODE_TIMEOUT = 15


class VoiceDecoderUnavailable(RuntimeError):
    pass


def _remaining_time(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError("音频解码超时，请更换文件")
    return remaining


def _decode_audio(data: bytes, format_name: str, deadline: float) -> bytes:
    # A seekable input retains Xing/LAME gapless trimming. A fixed sample rate,
    # mono output and a 61-second ceiling bound the decoded buffer below 2 MB.
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=f".{format_name}", prefix="voice-decode-", delete=False) as source:
            path = source.name
            source.write(data)
        command = [settings.FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-nostdin",
                   "-xerror", "-err_detect", "explode", "-protocol_whitelist", "file,pipe",
                   "-f", format_name, "-threads", "1", "-i", path, "-map", "0:a:0", "-t", "61", "-ac", "1",
                   "-ar", str(VOICE_SAMPLE_RATE), "-threads", "1", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"]
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=_remaining_time(deadline),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        if result.returncode != 0 or not result.stdout or len(result.stdout) % 2:
            raise ValueError("音频内容损坏或无法播放")
        sample_count = len(result.stdout) // 2
        if sample_count > MAX_VOICE_SECONDS * VOICE_SAMPLE_RATE + 2:
            raise ValueError("语音最长60秒")
        return result.stdout
    except FileNotFoundError as exc:
        raise VoiceDecoderUnavailable("语音解码服务暂不可用") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("音频解码超时，请更换文件") from exc
    finally:
        if path:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass


def _encode_pcm(pcm: bytes, deadline: float) -> bytes:
    # The encoder only sees our validated PCM, so source tags/images/chapters
    # cannot survive. Seekable output keeps an accurate Xing gapless header.
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", prefix="voice-encode-", delete=False) as output:
            path = output.name
        command = [settings.FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                   "-xerror", "-protocol_whitelist", "file,pipe", "-f", "s16le",
                   "-ar", str(VOICE_SAMPLE_RATE), "-ac", "1", "-threads", "1", "-i", "pipe:0",
                   "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1", "-threads", "1",
                   "-c:a", "libmp3lame", "-b:a", "32k", "-ar", str(VOICE_SAMPLE_RATE), "-ac", "1",
                   "-id3v2_version", "0", "-write_id3v1", "0", "-write_xing", "1",
                   "-fs", str(MAX_ENCODED_VOICE_BYTES + 1), "-f", "mp3", path]
        result = subprocess.run(command, input=pcm, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=_remaining_time(deadline),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        if result.returncode != 0:
            raise VoiceDecoderUnavailable("语音转码服务暂不可用")
        with open(path, "rb") as output:
            encoded = output.read(MAX_ENCODED_VOICE_BYTES + 1)
        if not encoded or len(encoded) > MAX_ENCODED_VOICE_BYTES:
            raise VoiceDecoderUnavailable("语音转码服务暂不可用")
        return encoded
    except FileNotFoundError as exc:
        raise VoiceDecoderUnavailable("语音转码服务暂不可用") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("音频解码超时，请更换文件") from exc
    finally:
        if path:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass


def _decode_mp3(data: bytes) -> tuple[bytes, str, str, int]:
    deadline = time.monotonic() + VOICE_TRANSCODE_TIMEOUT
    pcm = _decode_audio(data, "mp3", deadline)
    return _encode_pcm(pcm, deadline), ".mp3", "audio/mpeg", round(len(pcm) * 1000 / (2 * VOICE_SAMPLE_RATE))


def normalize_voice(data: bytes, suffix: str) -> tuple[bytes, str, str, int]:
    if not data or len(data) > MAX_VOICE_BYTES:
        raise ValueError("语音文件必须为非空文件，且不能超过5MB")
    if suffix == ".wav":
        try:
            with wave.open(BytesIO(data), "rb") as audio:
                channels, width, rate, count = audio.getparams()[:4]
                if channels not in (1, 2) or width not in (1, 2, 3, 4) or not 8000 <= rate <= 48000:
                    raise ValueError("WAV须使用8–48kHz、单声道或双声道PCM")
                duration = count / rate
                if not 0 < duration <= MAX_VOICE_SECONDS:
                    raise ValueError("语音最长60秒")
                frames = audio.readframes(count + 1)
                if len(frames) != count * channels * width:
                    raise ValueError("WAV音频内容不完整")
            output = BytesIO()
            with wave.open(output, "wb") as clean:
                clean.setparams((channels, width, rate, count, "NONE", "not compressed"))
                clean.writeframes(frames)
            deadline = time.monotonic() + VOICE_TRANSCODE_TIMEOUT
            pcm = _decode_audio(output.getvalue(), "wav", deadline)
            return _encode_pcm(pcm, deadline), ".mp3", "audio/mpeg", round(duration * 1000)
        except (wave.Error, EOFError, OSError) as exc:
            raise ValueError("请上传有效的PCM WAV音频") from exc
    if suffix != ".mp3":
        raise ValueError("语音仅支持MP3或PCM WAV")

    return _decode_mp3(data)


_VOICE_UPLOAD_LIMITER = anyio.CapacityLimiter(2)


async def upload_voice(db, user: User, file: UploadFile) -> dict:
    from app.db.session import register_rollback_asset, wait_for_asset_io

    async with _VOICE_UPLOAD_LIMITER:
        data = await file.read(MAX_VOICE_BYTES + 1)
        suffix = Path(file.filename or "").suffix.lower()
        try:
            clean, extension, content_type, duration_ms = await wait_for_asset_io(
                anyio.to_thread.run_sync(normalize_voice, data, suffix)
            )
        except VoiceDecoderUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        del data
    locked = await db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
    if locked is None or not locked.is_active or locked.role != UserRole.BOOSTER:
        raise HTTPException(403, "当前账号不可上传语音介绍")
    old_url = locked.voice_url
    user_id = locked.id
    key = f"voices/{user_id}/{uuid4().hex}{extension}"
    url = f"/uploads/{key}"
    config = await storage_service.get_storage_config(db)
    register_rollback_asset(db, lambda: remove_old_voice(url, user_id, config))
    await wait_for_asset_io(storage_service.save_bytes_for_config(clean, key, content_type, config))
    locked.voice_url, locked.voice_duration_ms = url, duration_ms
    await db.flush()
    if old_url:
        await run_after_commit(lambda: remove_old_voice(old_url, user_id))
    return {"url": locked.voice_url, "duration_seconds": duration_ms / 1000}


async def remove_old_voice(url: str, user_id: int, config: storage_service.StorageConfig | None = None):
    """Delete only an unreferenced owned asset, using a fresh cleanup session.

    Rollback callers supply the actual upload destination. The reference check
    also protects assets whose commit succeeded before its acknowledgement failed.
    """
    from app.db.session import async_session_factory
    from app.services.media_access import is_public_key
    from app.services.url_signing import key_from_url
    key = key_from_url(url)
    if not key or not key.startswith(f"voices/{user_id}/") or not is_public_key(key):
        return
    async with async_session_factory() as session:
        current_url = await session.scalar(select(User.voice_url).where(User.id == user_id).with_for_update())
        if key_from_url(current_url) == key:
            return
        destination = config
        if destination is None:
            # Existing cloud copies survive a switch back to LOCAL mode.
            destination = await storage_service.get_cos_config(session) or await storage_service.get_storage_config(session)
        try:
            await storage_service.delete_for_config(key, destination)
        finally:
            # COS migration keeps local copies, and uploads still fall back to them.
            await storage_service.delete_local(key)


async def delete_voice(db, user: User):
    locked = await db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
    if locked is None or not locked.is_active or locked.role != UserRole.BOOSTER:
        raise HTTPException(403, "当前账号不可删除语音介绍")
    user_id = locked.id
    old_url = locked.voice_url
    locked.voice_url = locked.voice_duration_ms = None
    await db.flush()
    if old_url:
        await run_after_commit(lambda: remove_old_voice(old_url, user_id))
