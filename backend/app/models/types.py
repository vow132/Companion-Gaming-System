"""自定义列类型。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import String
from sqlalchemy.types import TypeDecorator


class EncryptedString(TypeDecorator):
    """落库自动加密、读出自动解密的字符串列（Fernet，密钥见 DATA_ENCRYPTION_KEYS）。

    用于支付商户密钥这类「泄露即可伪造回调、凭空给钱包加钱」的秘密：数据库
    备份或只读账号泄露时不再直接暴露明文。读出时解密失败（迁移前遗留的明文）
    按原值返回，保证升级过程中不中断支付。
    """

    impl = String
    cache_ok = True

    def process_bind_param(self, value: Any, dialect) -> Any:
        if value is None:
            return None
        from app.core.security import decrypt_text, encrypt_text

        text = str(value)
        if not text.strip():
            return text
        # 已是本系统密文（例如原样回写）就不重复加密
        if decrypt_text(text) is not None:
            return text
        return encrypt_text(text)

    def process_result_value(self, value: Any, dialect) -> Any:
        if value is None:
            return None
        from app.core.security import decrypt_text

        plain = decrypt_text(value)
        return plain if plain is not None else value
