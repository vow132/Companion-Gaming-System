"""加密/哈希/令牌相关的回归测试（2026-11-29 依赖升级与密钥拆分）。"""

from cryptography.fernet import Fernet
from sqlalchemy import text

from app.core import security
from app.core.config import settings

# 历史 passlib 生成的 bcrypt 哈希格式为 $2b$12$...，改用 bcrypt 库后必须照常校验。
_EXISTING_HASH = "$2b$12$DelzVG1j286yJB.IU/W/LO5Uv0xWZZcPvbV6j8WGc3VxQzbSCC6q6"


def test_existing_bcrypt_hash_still_verifies():
    assert security.verify_password("TestPass123", _EXISTING_HASH)
    assert not security.verify_password("wrong", _EXISTING_HASH)
    assert not security.verify_password("TestPass123", "not-a-hash")


def test_long_password_is_truncated_like_passlib():
    long_pw = "a" * 100
    hashed = security.hash_password(long_pw)
    # bcrypt 只看前 72 字节：与 passlib 时代行为一致，且不会抛错
    assert security.verify_password("a" * 72, hashed)


def test_ciphertext_from_secret_key_era_still_decrypts(monkeypatch):
    legacy = Fernet(security._legacy_fernet_key()).encrypt(b"old-game-pw").decode()
    new_key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "DATA_ENCRYPTION_KEYS", new_key)

    assert security.decrypt_text(legacy) == "old-game-pw"
    fresh = security.encrypt_text("new-game-pw")
    # 新数据用新主密钥加密：不依赖 SECRET_KEY
    assert Fernet(new_key.encode()).decrypt(fresh.encode()) == b"new-game-pw"
    # 轮换：旧密文改用新密钥
    rotated = security.rotate_ciphertext(legacy)
    assert Fernet(new_key.encode()).decrypt(rotated.encode()) == b"old-game-pw"


def test_rotation_keeps_old_primary_key_for_decryption(monkeypatch):
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "DATA_ENCRYPTION_KEYS", old_key)
    cipher = security.encrypt_text("secret")
    monkeypatch.setattr(settings, "DATA_ENCRYPTION_KEYS", f"{new_key},{old_key}")
    assert security.decrypt_text(cipher) == "secret"


def test_tokens_roundtrip_and_reject_tampering():
    token = security.create_access_token(7, session_version=3, session_id="sid-x")
    payload = security.verify_token(token, "access")
    assert payload["sub"] == "7" and payload["ver"] == 3 and payload["sid"] == "sid-x"
    assert security.verify_token(token, "refresh") is None
    assert security.verify_token(token[:-2] + "xx", "access") is None


async def test_payment_secrets_are_encrypted_at_rest(db_session):
    from app.models.payment_setting import PaymentSetting

    db_session.add(PaymentSetting(id=1, epay_key="merchant-secret-abc"))
    await db_session.commit()

    raw = (
        await db_session.execute(text("SELECT epay_key FROM payment_settings WHERE id = 1"))
    ).scalar_one()
    assert raw != "merchant-secret-abc"
    assert security.decrypt_text(raw) == "merchant-secret-abc"

    db_session.expire_all()
    assert (await db_session.get(PaymentSetting, 1)).epay_key == "merchant-secret-abc"
