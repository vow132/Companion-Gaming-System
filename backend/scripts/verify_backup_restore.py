"""备份恢复演练：把一份备份真正恢复到临时库并校验，然后删除临时库。

「能生成备份」不等于「能恢复」。本脚本定期执行（建议每周一次，或每次升级
MySQL / 改备份逻辑后执行），失败即说明备份不可用，需要立刻处理。

用法（在 backend 容器内）::

    # 校验最近一次成功的 COS 备份
    python -m scripts.verify_backup_restore
    # 校验本地文件（CI 用）
    python -m scripts.verify_backup_restore --file /tmp/backup.sql.gz

RESTORE_DB_URL 必须指向独立演练实例。DB_URL 只读生产数据。校验项：
1. dump 能被 mysql 客户端完整导入（无报错）；
2. 临时库的 alembic 版本与代码 head 一致；
3. 临时库的表集合与生产库一致；
4. 关键资金表（钱包、流水、订单）行数不少于备份记录时的量级（> 0 时校验）。
退出码 0 = 通过，1 = 失败。
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings

_KEY_TABLES = ("users", "wallets", "wallet_transactions", "orders")


def _mysql_bin() -> str:
    return os.environ.get("MYSQL_BIN", "mysql")


def _restore_url():
    raw = os.environ.get("RESTORE_DB_URL")
    if not raw:
        raise RuntimeError("请配置独立演练数据库 RESTORE_DB_URL")
    return make_url(raw)


async def check_source_reader() -> None:
    """Check the actual network identity and grants, including mandatory roles."""
    source_url = make_url(settings.DB_URL)
    engine = create_async_engine(source_url)
    try:
        async with engine.connect() as conn:
            user, partial_revokes = (await conn.execute(
                text("SELECT CURRENT_USER(), @@global.partial_revokes")
            )).one()
            grants = set((await conn.execute(text("SHOW GRANTS"))).scalars())
        db = source_url.database or ""
        grant_db = db if partial_revokes else db.replace("_", "\\_")
        principal = "`gbp_restore_reader`@`%`"
        expected = {
            f"GRANT USAGE ON *.* TO {principal}",
            f"GRANT SELECT ON `{grant_db}`.* TO {principal}",
        }
        if user != "gbp_restore_reader@%" or grants != expected:
            raise RuntimeError("生产恢复读取账号必须仅具有业务库 SELECT 权限，请核查账号与角色授权")
    finally:
        await engine.dispose()


def _defaults_file() -> Path:
    from app.services.db_backup_service import _quote_option_value
    url = _restore_url()
    lines = [
        "[client]",
        f"host={_quote_option_value(url.host or '127.0.0.1')}",
        f"port={int(url.port or 3306)}",
        f"user={_quote_option_value(url.username)}",
        "default-character-set=utf8mb4",
    ]
    if socket := url.query.get("unix_socket"):
        lines.extend(["protocol=SOCKET", f"socket={_quote_option_value(socket)}"])
    else:
        lines.append("protocol=TCP")
    if url.password:
        lines.append(f"password={_quote_option_value(url.password)}")
    fd, name = tempfile.mkstemp(prefix="restore-check-", suffix=".cnf")
    with os.fdopen(fd, "w") as handle:
        handle.write("\n".join(lines) + "\n")
    os.chmod(name, 0o600)
    return Path(name)


def _client_tls_args() -> list[str]:
    try:
        version = subprocess.run(
            [_mysql_bin(), "--version"], capture_output=True, text=True, timeout=10
        ).stdout
    except Exception:  # noqa: BLE001
        return []
    return ["--skip-ssl"] if "MariaDB" in version else []


def _import_dump(dump_path: Path, database: str) -> None:
    defaults = _defaults_file()
    try:
        command = [
            _mysql_bin(),
            f"--defaults-file={defaults}",
            "--binary-mode",
            "--local-infile=0",
            *_client_tls_args(),
            database,
        ]
        with gzip.open(dump_path, "rb") as source, tempfile.TemporaryFile() as errors:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors) as proc:
                assert proc.stdin is not None
                try:
                    with proc.stdin:
                        shutil.copyfileobj(source, proc.stdin, 1024 * 1024)
                except BrokenPipeError:
                    pass
                except BaseException:
                    proc.kill()
                    raise
                code = proc.wait()
            errors.seek(0)
            stderr = errors.read(2048).decode("utf-8", "replace")
        if code != 0:
            raise RuntimeError(f"导入失败（exit {code}）：{stderr.strip()[:500]}")
    finally:
        defaults.unlink(missing_ok=True)


async def _download_latest(destination: Path) -> str:
    from app.models.database_backup import DatabaseBackup
    from app.services import storage_service
    from app.services.db_backup_service import STATUS_SUCCESS, _new_session

    async with _new_session() as session:
        from sqlalchemy import select

        record = (
            await session.execute(
                select(DatabaseBackup)
                .where(DatabaseBackup.status == STATUS_SUCCESS)
                .order_by(DatabaseBackup.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    if record is None or not record.object_key:
        raise RuntimeError("没有成功的备份记录")
    async with _new_session() as session:
        config = await storage_service.get_backup_config(session, record)
    if config is None:
        raise RuntimeError("COS 未配置，无法下载备份")
    opened = await storage_service.open_stream_for_config(
        record.object_key, config, timeout_seconds=300
    )
    if opened is None:
        raise RuntimeError(f"备份对象不存在：{record.object_key}")
    chunks, _length = opened

    def _write() -> None:
        with open(destination, "wb") as handle:
            for chunk in chunks:
                handle.write(chunk)

    await asyncio.to_thread(_write)
    return record.object_key


async def _scalar(engine, sql: str, **params):
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


async def _tables(engine, schema: str) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
            {"s": schema},
        )
        return {row[0] for row in rows}


def _code_head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    return ScriptDirectory.from_config(config).get_current_head()


async def verify(dump_path: Path) -> list[str]:
    source_db = make_url(settings.DB_URL).database
    scratch = "restore_" + uuid.uuid4().hex
    if not source_db:
        raise RuntimeError("未指定源数据库")
    source = create_async_engine(settings.DB_URL, pool_pre_ping=False)
    created = False
    root = create_async_engine(_restore_url(), pool_pre_ping=False)
    problems: list[str] = []
    try:
        source_uuid = await _scalar(source, "SELECT @@server_uuid")
        target_uuid = await _scalar(root, "SELECT @@server_uuid")
        if not source_uuid or not target_uuid or source_uuid == target_uuid:
            raise RuntimeError("恢复目标与源数据库必须是独立的 MySQL 实例")
        async with root.begin() as conn:
            await conn.execute(
                text(f"CREATE DATABASE `{scratch}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            )
        created = True
        await asyncio.to_thread(_import_dump, dump_path, scratch)

        restored_tables = await _tables(root, scratch)
        if "alembic_version" not in restored_tables:
            problems.append("恢复后没有 alembic_version 表（备份为空或不完整）")
            return problems
        restored_version = await _scalar(root, f"SELECT version_num FROM `{scratch}`.alembic_version")
        head = _code_head()
        if restored_version != head:
            problems.append(f"alembic 版本不一致：备份 {restored_version}，代码 {head}")

        source_tables = await _tables(source, source_db)
        missing = sorted(source_tables - restored_tables)
        if missing:
            problems.append(f"恢复后缺少表：{missing}")

        for table in _KEY_TABLES:
            if table not in restored_tables:
                continue
            live = int(await _scalar(source, f"SELECT COUNT(*) FROM `{table}`") or 0)
            restored = int(await _scalar(root, f"SELECT COUNT(*) FROM `{scratch}`.`{table}`") or 0)
            # 备份是某个时间点的快照，之后的新数据只会让生产库更多；恢复出来的
            # 行数明显少于生产（低于一半）说明备份不完整。
            if live > 0 and restored * 2 < live:
                problems.append(f"{table} 行数异常：生产 {live}，恢复 {restored}")
    finally:
        try:
            if created:
                async with root.begin() as conn:
                    await conn.execute(text(f"DROP DATABASE `{scratch}`"))
        finally:
            await root.dispose()
            await source.dispose()
    return problems


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", help="本地 .sql.gz 备份文件；缺省下载最近一次成功的 COS 备份")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as workdir:
        if args.file:
            dump_path = Path(args.file)
            label = str(dump_path)
        else:
            dump_path = Path(workdir) / "latest.sql.gz"
            label = await _download_latest(dump_path)
        problems = await verify(dump_path)

    if problems:
        print(f"备份恢复校验失败：{label}")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"备份恢复校验通过：{label}")
    return 0


async def _run() -> int:
    from app.db.session import engine

    try:
        return await main()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(_run()))
