"""SMTP 发信。

配置来自后台「邮件设置」（site_settings.smtp_*，密码落库加密）。smtplib 是
同步库，发送放进线程池，并设 15 秒超时：邮件服务器卡住不会拖住事件循环。
"""

from __future__ import annotations

import logging
import smtplib
import socket
import ssl
from dataclasses import dataclass
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import anyio

from app.core.config import settings
from app.core.outbound import public_addresses

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 15
SECURITY_MODES = ("ssl", "starttls", "none")
_DEFAULT_PORTS = {"ssl": 465, "starttls": 587, "none": 25}


class MailError(Exception):
    """发信失败（中文原因，可直接展示给管理员）。"""


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    security: str
    username: str | None
    password: str | None
    from_email: str
    from_name: str | None

    @classmethod
    def from_setting(cls, setting) -> "SmtpConfig | None":
        host = (setting.smtp_host or "").strip()
        from_email = (setting.smtp_from_email or "").strip()
        if not host or not from_email:
            return None
        security = setting.smtp_security if setting.smtp_security in SECURITY_MODES else "ssl"
        return cls(
            host=host,
            port=int(setting.smtp_port or _DEFAULT_PORTS[security]),
            security=security,
            username=(setting.smtp_username or "").strip() or None,
            password=setting.smtp_password or None,
            from_email=from_email,
            from_name=(setting.smtp_from_name or "").strip() or None,
        )


def _build_message(config: SmtpConfig, to: str, subject: str, text: str, html: str | None) -> EmailMessage:
    message = EmailMessage()
    sender_name = config.from_name or ""
    local, _, domain = config.from_email.partition("@")
    message["From"] = Address(display_name=sender_name, username=local, domain=domain)
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=domain or None)
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return message


class _SMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        allowed = settings.SMTP_INTERNAL_RELAY
        if allowed and f"{host}:{port}" == allowed:
            return super()._get_socket(host, port, timeout)
        for family, kind, proto, _, addr in public_addresses(host, port):
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                sock.connect(addr)
                return sock
            except OSError:
                sock.close()
        raise OSError("SMTP connection failed")


class _SMTPSSL(_SMTP):
    def _get_socket(self, host, port, timeout):
        sock = super()._get_socket(host, port, timeout)
        return ssl.create_default_context().wrap_socket(sock, server_hostname=host)


def _send_sync(config: SmtpConfig, message: EmailMessage) -> None:
    context = ssl.create_default_context()
    try:
        if config.security == "ssl":
            server: smtplib.SMTP = _SMTPSSL(
                config.host, config.port, timeout=SMTP_TIMEOUT_SECONDS
            )
        else:
            server = _SMTP(config.host, config.port, timeout=SMTP_TIMEOUT_SECONDS)
        with server:
            server.ehlo()
            if config.security == "starttls":
                server.starttls(context=context)
                server.ehlo()
            if config.username:
                server.login(config.username, config.password or "")
            server.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("SMTP 登录失败：用户名或授权码错误") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailError("收件地址被邮件服务器拒绝") from exc
    except smtplib.SMTPSenderRefused as exc:
        raise MailError("发件地址被邮件服务器拒绝（通常需与登录账号一致）") from exc
    except (smtplib.SMTPException, ssl.SSLError) as exc:
        raise MailError(f"邮件服务器返回错误：{type(exc).__name__}") from exc
    except (ValueError, OSError) as exc:
        raise MailError("无法连接邮件服务器，请检查地址、端口和加密方式") from exc


async def send_mail(
    config: SmtpConfig, *, to: str, subject: str, text: str, html: str | None = None
) -> None:
    """发送一封邮件；失败抛 :class:`MailError`（不含密码等敏感信息）。"""
    message = _build_message(config, to, subject, text, html)
    await anyio.to_thread.run_sync(_send_sync, config, message)
    logger.info("Mail sent to=%s subject=%s", _mask(to), subject)


def _mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return (local[:1] + "***@" + domain) if domain else "***"


mask_email = _mask
