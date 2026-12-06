"""SMTP 发信层：对一个进程内的最小 SMTP 服务器走真实 socket。"""

import base64
import email
import socket
import socketserver
import threading
from email import policy

import pytest

from app.services import mail_service


class _Handler(socketserver.StreamRequestHandler):
    def _say(self, line: bytes) -> None:
        self.wfile.write(line + b"\r\n")

    def handle(self) -> None:
        server = self.server
        self._say(b"220 test ESMTP")
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().strip()
            upper = line.upper()
            if upper.startswith(("EHLO", "HELO")):
                self._say(b"250-test")
                self._say(b"250-AUTH PLAIN")
                self._say(b"250 8BITMIME")
            elif upper.startswith("AUTH PLAIN"):
                parts = base64.b64decode(line.split()[2]).split(b"\0")
                ok = parts[1:] == [b"user@example.com", b"secret"]
                self._say(b"235 ok" if ok else b"535 authentication failed")
            elif upper.startswith(("MAIL FROM", "RCPT TO")):
                server.envelope.append(line)
                self._say(b"250 ok")
            elif upper == "DATA":
                self._say(b"354 go ahead")
                lines = []
                while True:
                    chunk = self.rfile.readline()
                    if chunk in (b".\r\n", b""):
                        break
                    lines.append(chunk)
                server.messages.append(b"".join(lines))
                self._say(b"250 queued")
            elif upper == "QUIT":
                self._say(b"221 bye")
                return
            else:
                self._say(b"250 ok")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.messages: list[bytes] = []
        self.envelope: list[str] = []


@pytest.fixture
def smtp_server(monkeypatch):
    server = _Server()
    monkeypatch.setattr(mail_service.settings, "SMTP_INTERNAL_RELAY", f"127.0.0.1:{server.server_address[1]}")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _config(port: int, password: str = "secret") -> mail_service.SmtpConfig:
    return mail_service.SmtpConfig(
        host="127.0.0.1",
        port=port,
        security="none",
        username="user@example.com",
        password=password,
        from_email="user@example.com",
        from_name="测试俱乐部",
    )


async def test_send_mail_over_smtp(smtp_server):
    port = smtp_server.server_address[1]
    await mail_service.send_mail(
        _config(port), to="player@example.com", subject="【测试】登录验证码 123456",
        text="您的登录验证码是：123456", html="<b>123456</b>",
    )
    assert any("player@example.com" in line for line in smtp_server.envelope)
    message = email.message_from_bytes(smtp_server.messages[0], policy=policy.default)
    assert message["Subject"] == "【测试】登录验证码 123456"
    assert "测试俱乐部" in message["From"]
    assert "123456" in message.get_body(preferencelist=("plain",)).get_content()


async def test_wrong_password_is_reported_in_chinese(smtp_server):
    port = smtp_server.server_address[1]
    with pytest.raises(mail_service.MailError, match="授权码"):
        await mail_service.send_mail(_config(port, "nope"), to="a@example.com", subject="s", text="t")
    assert smtp_server.messages == []


async def test_unreachable_server_is_reported(monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(mail_service.settings, "SMTP_INTERNAL_RELAY", f"127.0.0.1:{port}")
    with pytest.raises(mail_service.MailError, match="无法连接"):
        await mail_service.send_mail(_config(port), to="a@example.com", subject="s", text="t")


def test_config_defaults_port_by_security():
    class _Setting:
        smtp_host = "smtp.qq.com"
        smtp_port = None
        smtp_security = "starttls"
        smtp_username = " u@qq.com "
        smtp_password = "pw"
        smtp_from_email = "u@qq.com"
        smtp_from_name = ""

    config = mail_service.SmtpConfig.from_setting(_Setting())
    assert config.port == 587
    assert config.username == "u@qq.com"
    assert config.from_name is None
    _Setting.smtp_host = ""
    assert mail_service.SmtpConfig.from_setting(_Setting()) is None
