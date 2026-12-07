"""记录同一业务事务中的结构化变更，并对密钥和个人敏感数据脱敏。"""
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.models.admin_audit import AdminAuditLog

_SENSITIVE = ("password", "secret", "token", "private_key", "credential", "game_account", "qrcode", "account_no", "account_name", "boss_contact", "smtp_username", "api_key", "authorization", "cookie", "jti")


def _value(key, value, depth=0):
    if any(word in key.lower() for word in _SENSITIVE):
        return "[REDACTED]" if value is not None else None
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date, Decimal)):
        return str(value)
    if isinstance(value, dict):
        if depth >= 4:
            return "[TRUNCATED]"
        result = {str(child_key)[:100]: _value(str(child_key), child, depth + 1)
                  for child_key, child in list(value.items())[:20]}
        if len(value) > 20:
            result["_truncated"] = True
        return result
    if isinstance(value, (list, tuple)):
        if depth >= 4:
            return "[TRUNCATED]"
        result = [_value(key, item, depth + 1) for item in value[:20]]
        if len(value) > 20:
            result.append("[TRUNCATED]")
        return result
    if isinstance(value, str):
        return value[:500]
    return value if isinstance(value, (int, float, bool, type(None))) else str(value)[:500]


@event.listens_for(Session, "before_flush")
def capture_admin_changes(session, flush_context, instances):
    context = session.info.get("admin_audit_context", {})
    for entry in session.new:
        if isinstance(entry, AdminAuditLog):
            entry.ip_address = entry.ip_address or context.get("ip_address")
            entry.session_id = entry.session_id or context.get("session_id")
            entry.target_ids = entry.target_ids or context.get("target_ids")
    log = session.info.get("admin_audit")
    if log is None:
        return
    changes = list(log.changes or [])
    objects = list(session.new) + list(session.dirty) + list(session.deleted)
    for obj in objects:
        if isinstance(obj, AdminAuditLog) or len(changes) >= 100:
            continue
        state = inspect(obj)
        fields = {}
        for attr in state.mapper.column_attrs:
            if obj in session.deleted:
                fields[attr.key] = {"before": _value(attr.key, state.dict.get(attr.key)), "after": None}
                continue
            history = state.attrs[attr.key].history
            if not history.has_changes():
                continue
            fields[attr.key] = {
                "before": _value(attr.key, history.deleted[0]) if history.deleted else None,
                "after": _value(attr.key, history.added[0]) if history.added else None,
            }
        if fields or obj in session.deleted:
            changes.append({"table": state.mapper.local_table.name, "id": list(state.identity or []),
                            "action": "delete" if obj in session.deleted else "create" if obj in session.new else "update",
                            "fields": fields})
            if obj in session.new:
                session.info.setdefault("audit_created_rows", []).append((obj, len(changes) - 1))
    log.changes = changes


@event.listens_for(Session, "after_flush_postexec")
def capture_generated_target_ids(session, flush_context):
    created = session.info.pop("audit_created_rows", [])
    log = session.info.get("admin_audit")
    if log is None or not created:
        return
    changes = list(log.changes or [])
    for obj, index in created:
        if index < len(changes):
            changes[index] = {**changes[index], "id": list(inspect(obj).identity or [])}
    log.changes = changes
