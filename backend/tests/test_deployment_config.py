"""启动配置校验：生产模式下拒绝占位密钥、缺失加密密钥、多 worker 无 Redis。"""

import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.main import _check_deployment_config

GOOD = {
    "DEBUG": False,
    "SECRET_KEY": "x" * 48,
    "DATA_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
    "DB_URL": "mysql+aiomysql://u:Strong-Random-Pw@db:3306/app",
    "WEB_CONCURRENCY": 1,
    "REDIS_URL": "",
    "DEFAULT_ADMIN_EMAIL": "admin@example.com",
}


@pytest.fixture
def config(monkeypatch):
    def apply(**overrides):
        for key, value in {**GOOD, **overrides}.items():
            monkeypatch.setattr(settings, key, value)

    return apply


def test_good_config_passes(config):
    config()
    _check_deployment_config()


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"SECRET_KEY": "your_super_secret_key_change_in_production"}, "SECRET_KEY"),
        ({"SECRET_KEY": "change_me_random_secret_key"}, "SECRET_KEY"),
        ({"SECRET_KEY": "short-but-custom"}, "SECRET_KEY"),
        ({"DATA_ENCRYPTION_KEYS": ""}, "DATA_ENCRYPTION_KEYS"),
        ({"DATA_ENCRYPTION_KEYS": "change_me_run_init_env"}, "DATA_ENCRYPTION_KEYS"),
        ({"DB_URL": "mysql+aiomysql://u:change_me_db_password@db/app"}, "数据库密码"),
        ({"WEB_CONCURRENCY": 4}, "REDIS_URL"),
        ({"DEFAULT_ADMIN_EMAIL": "admin@company.local"}, "DEFAULT_ADMIN_EMAIL"),
    ],
)
def test_bad_config_refuses_to_start(config, overrides, message):
    config(**overrides)
    with pytest.raises(RuntimeError, match=message):
        _check_deployment_config()


def test_debug_mode_allows_dev_defaults(config):
    config(DEBUG=True, SECRET_KEY="dev", DATA_ENCRYPTION_KEYS="")
    _check_deployment_config()


def test_multi_worker_with_redis_passes(config):
    config(WEB_CONCURRENCY=4, REDIS_URL="redis://redis:6379/0")
    _check_deployment_config()
