"""
Chat service module.
Handles conversation and message related business logic.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload, noload, selectinload
from sqlalchemy.orm.attributes import set_committed_value

from app.core.security import escape_like
from app.core.title_rules import apply_title_replacements
from app.models.chat import (
    Conversation,
    ConversationParticipant,
    ConversationType,
    Message,
    MessageDeletion,
    MessageType,
)
from app.models.order import ClaimStatus, Order, OrderClaim, OrderStatus, ClaimLifecycleStatus
from app.models.publisher_blacklist import PublisherBlacklist
from app.services.order_access import retained_claim_access, has_retained_order_access, conversation_claim_access
from app.models.user import User, UserRole
from app.services.site_setting_service import get_order_title_replacements
from app.services.url_signing import key_from_url, _sign_keys
from app.services.media_access import is_private_key, local_media_url

logger = logging.getLogger(__name__)

# 严格限流只作用于「即将新建 ORDER 会话」的路径（每用户 20 次/10 分钟）；
# 已有会话查询命中时直接返回，不消耗额度。端点层的宽限流由 API 层负责。
_NEW_ORDER_CONVERSATION_RATE = (20, 600)
_NEW_ORDER_CONVERSATION_SCOPE = "chat_order_conversation_create"


def _is_unique_conflict(exc: IntegrityError, constraint_name: str) -> bool:
    """仅识别指定唯一键的 MySQL 重复键错误。"""
    orig = exc.orig
    args = getattr(orig, "args", ()) if orig is not None else ()
    return bool(
        args
        and args[0] == 1062
        and constraint_name in str(orig)
    )


def _is_conversation_unique_conflict(exc: IntegrityError) -> bool:
    """识别订单会话及私人会话的唯一键冲突。"""
    return any(
        _is_unique_conflict(exc, constraint_name)
        for constraint_name in (
            "uq_conversations_order_id",
            "uq_conversations_order_counterpart",
            "uq_conversations_private_pair",
        )
    )


def _is_order_conversation_unique_conflict(exc: IntegrityError) -> bool:
    """保留旧调用名，统一使用会话唯一键冲突判断。"""
    return _is_conversation_unique_conflict(exc)


class ChatService:
    """聊天业务服务。"""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create_or_get_conversation(
        self,
        current_user: User,
        target_user_id: int,
        order_id: int | None = None,
    ) -> Conversation:
        """创建或获取会话。"""
        # 先取成普通整数：冲突恢复等分支不应依赖可能过期的 ORM 对象属性，
        # 否则异步隐式加载会触发 MissingGreenlet。
        current_user_id = current_user.id
        if current_user_id == target_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="不能和自己发起对话",
            )

        conversation_type = ConversationType.PRIVATE
        order: Order | None = None
        counterpart_user_id: int | None = None

        await self._assert_pair_contact_allowed(current_user, target_user_id, private=order_id is None)

        if order_id is not None:
            order = await self._get_order_for_conversation(order_id)
            conversation_type = ConversationType.ORDER
            counterpart_user_id = self._compute_counterpart_id(
                order=order,
                user_id=current_user_id,
                target_user_id=target_user_id,
            )
            if counterpart_user_id is not None and await self._cancelled_claim_without_case(order.id, counterpart_user_id):
                raise HTTPException(403, "当前账号无权访问该订单会话")

            # 已有会话优先：订单进行期聊起来的会话必须能随时打开，包含订单
            # 完结后的售后回看，以及对 can_accept=false 账号的历史售后。
            # 命中就跳过目标账号活跃状态与新建会话资格校验（历史会话本身
            # 已经证明双方当时建联成功）。
            existing_conversation = await self._find_existing_conversation(
                user_id=current_user_id,
                target_user_id=target_user_id,
                conversation_type=conversation_type,
                order_id=order_id,
                counterpart_user_id=counterpart_user_id,
            )
            if existing_conversation is not None:
                existing_conversation.unread_count = await self._get_unread_count(
                    current_user=current_user,
                    conversation_id=existing_conversation.id,
                )
                return existing_conversation

        target_user = await self._get_active_user(target_user_id)

        if order is not None:
            # 走到这里说明要新建会话，才做可联络与参与者资格校验（终态
            # 订单只校验归档，联络资格由下面的参与者集合判定）。
            order_participants = await self._get_order_participant_ids(order)
            if order.is_archived or counterpart_user_id not in order_participants:
                self._assert_order_contactable(order)
                candidate = target_user if current_user.id == order.user_id else current_user
                if candidate.role == UserRole.BOOSTER:
                    from app.services.orders.common import build_public_hall_scope
                    if not await self._db.scalar(select(Order.id).where(
                        Order.id == order.id, build_public_hall_scope(candidate)
                    )):
                        raise HTTPException(403, "当前账号无权咨询此订单")

            self._assert_order_conversation_eligible(
                order=order,
                current_user=current_user,
                target_user=target_user,
                participant_ids=order_participants,
            )
            if counterpart_user_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="只能由订单发布人与服务方发起对话",
                )

            existing_conversation = await self._find_existing_conversation(
                user_id=current_user_id,
                target_user_id=target_user.id,
                conversation_type=conversation_type,
                order_id=order_id,
                counterpart_user_id=counterpart_user_id,
            )
            if existing_conversation is not None:
                existing_conversation.unread_count = await self._get_unread_count(
                    current_user=current_user,
                    conversation_id=existing_conversation.id,
                )
                return existing_conversation
        else:
            existing_conversation = await self._find_existing_conversation(
                user_id=current_user_id,
                target_user_id=target_user.id,
                conversation_type=conversation_type,
                order_id=order_id,
            )
            if existing_conversation is not None:
                existing_conversation.unread_count = await self._get_unread_count(
                    current_user=current_user,
                    conversation_id=existing_conversation.id,
                )
                return existing_conversation

        # Serialize concurrent creations so we don't spawn duplicate
        # conversations between the same pair of users. Locks the two user
        # rows in ascending id order to avoid deadlock between symmetrical
        # calls (A→B and B→A).
        for uid in sorted({current_user.id, target_user.id}):
            await self._db.execute(
                select(User.id).where(User.id == uid).with_for_update()
            )

        # Re-check under the lock: another concurrent request may have
        # just created the conversation we were about to create.
        conversation = await self._find_existing_conversation(
            user_id=current_user_id,
            target_user_id=target_user.id,
            conversation_type=conversation_type,
            order_id=order_id,
            counterpart_user_id=counterpart_user_id,
        )
        if conversation is not None:
            conversation.unread_count = await self._get_unread_count(
                current_user=current_user,
                conversation_id=conversation.id,
            )
            return conversation

        # 严格限流只覆盖「确实要新建 ORDER 会话」的路径：上面的 existing
        # 查询已全部未命中，不会误伤历史会话的打开/续聊。
        if order is not None:
            # 延迟导入：service 层在模块级导入 app.api 会拉起整个路由树，
            # 单独导入任何 service（脚本、后台任务）都会循环导入失败。
            from app.api.rate_limit import enforce_user_limit

            await enforce_user_limit(
                current_user_id,
                _NEW_ORDER_CONVERSATION_SCOPE,
                _NEW_ORDER_CONVERSATION_RATE[0],
                _NEW_ORDER_CONVERSATION_RATE[1],
                code="chat_rate_limited",
            )

        # 先把调用方此前排队的写入落库（例如服务卡下单刚创建的订单）。
        # SQLAlchemy 在 begin_nested() 建立 SAVEPOINT 之前会先 flush 待处理
        # 状态；不先 flush，这些写入会落在保存点之外，语义不可控。
        await self._db.flush()

        private_user_low_id = None
        private_user_high_id = None
        if conversation_type == ConversationType.PRIVATE:
            private_user_low_id, private_user_high_id = sorted(
                (current_user_id, target_user_id)
            )

        conversation = Conversation(
            type=conversation_type,
            order_id=order_id,
            counterpart_user_id=counterpart_user_id,
            private_user_low_id=private_user_low_id,
            private_user_high_id=private_user_high_id,
        )
        try:
            # 只把会话插入包在保存点里：唯一键冲突只撤销这一条 INSERT，
            # 不回滚调用方整个请求事务（同事务里可能已有订单等业务写入）。
            async with self._db.begin_nested():
                self._db.add(conversation)
                await self._db.flush()
        except IntegrityError as exc:
            existing = await self._recover_order_conversation_conflict(
                exc=exc,
                current_user_id=current_user_id,
                target_user_id=target_user_id,
                conversation_type=conversation_type,
                order_id=order_id,
                counterpart_user_id=counterpart_user_id,
            )
            if existing is None:
                # 不是订单会话唯一键冲突（外键/其他约束）：保持原异常，
                # 由上层按真实错误处理。
                raise
            return existing

        current_is_admin = current_user.role == UserRole.ADMIN
        target_is_admin = target_user.role == UserRole.ADMIN
        self._db.add_all(
            [
                ConversationParticipant(
                    conversation_id=conversation.id,
                    user_id=current_user.id,
                    role_snapshot=current_user.role.value,
                    is_pinned=target_is_admin and not current_is_admin,
                    pinned_at=datetime.now(timezone.utc)
                    if target_is_admin and not current_is_admin
                    else None,
                ),
                ConversationParticipant(
                    conversation_id=conversation.id,
                    user_id=target_user.id,
                    role_snapshot=target_user.role.value,
                    is_pinned=current_is_admin and not target_is_admin,
                    pinned_at=datetime.now(timezone.utc)
                    if current_is_admin and not target_is_admin
                    else None,
                ),
            ]
        )
        await self._db.flush()

        # 带单会话创建时自动写入首条系统消息，承载订单上下文卡片 JSON
        # （标题/价格/段位/#id 链接），并刷新会话 preview 使列表页可见。
        if order_id is not None and conversation_type == ConversationType.ORDER:
            try:
                # 卡片写入也放进保存点：数据库层失败时只撤销这一段，事务
                # 不会进入 failed 状态，后面的会话重载仍可继续执行。
                async with self._db.begin_nested():
                    # 重新解析订单以确保卡片数据可用，避免上方分支变量作用域
                    # 带来的 possibly-undefined 风险，同时拿到最新快照。
                    card_order = await self._get_order_for_conversation(order_id)
                    title_rules = await get_order_title_replacements(self._db)
                    card_meta = self._build_order_card_meta(card_order, title_rules)
                    card_content = self._build_order_card_content(
                        card_order, title_rules
                    )
                    now = datetime.now(timezone.utc)
                    first_msg = Message(
                        conversation_id=conversation.id,
                        sender_id=None,
                        message_type=MessageType.SYSTEM,
                        content=card_content,
                        meta_json=card_meta,
                        created_at=now,
                    )
                    self._db.add(first_msg)
                    await self._db.flush()
                    conversation.last_message_at = first_msg.created_at
                    conversation.last_message_preview = self._build_message_preview(first_msg)
                    await self._db.flush()
            except Exception:
                # 卡片写入失败不阻断会话创建；保存点已回滚，事务仍可用。
                logger.warning(
                    "Failed to write order card system message for order %s",
                    order_id,
                    exc_info=True,
                )

        conversation = await self._get_conversation_or_404(conversation.id)
        conversation.unread_count = 0
        return conversation

    async def _recover_order_conversation_conflict(
        self,
        *,
        exc: IntegrityError,
        current_user_id: int,
        target_user_id: int,
        conversation_type: ConversationType,
        order_id: int | None,
        counterpart_user_id: int | None,
    ) -> Conversation | None:
        """会话唯一键冲突后，通过锁定当前读恢复赢家会话。"""
        if not _is_conversation_unique_conflict(exc):
            return None

        if conversation_type == ConversationType.ORDER:
            if order_id is None:
                return None
            query = select(Conversation.id).where(
                Conversation.type == ConversationType.ORDER,
                Conversation.order_id == order_id,
                Conversation.counterpart_user_id == counterpart_user_id,
            )
        elif conversation_type == ConversationType.PRIVATE:
            low_id, high_id = sorted((current_user_id, target_user_id))
            query = select(Conversation.id).where(
                Conversation.type == ConversationType.PRIVATE,
                Conversation.private_user_low_id == low_id,
                Conversation.private_user_high_id == high_id,
            )
        else:
            return None

        # 保存点已撤销失败插入；不得回滚调用方同事务中的订单等写入。
        result = await self._db.execute(query.limit(1).with_for_update())
        conversation_id = result.scalars().first()

        participant_id = None
        if conversation_id is not None:
            # 锁定读确认参与关系，再加载内容，避免误入或泄露他人会话。
            participant_id = await self._db.scalar(
                select(ConversationParticipant.id)
                .where(
                    ConversationParticipant.conversation_id == conversation_id,
                    ConversationParticipant.user_id == current_user_id,
                )
                .with_for_update()
            )

        if conversation_id is None or participant_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "该订单已有其他对话，请到消息中心查看你参与的会话，"
                    "或联系客服协助处理"
                    if conversation_type == ConversationType.ORDER
                    else "会话创建冲突，请到消息中心查看你参与的会话，或稍后重试"
                ),
            )

        existing = await self._get_conversation_or_404(
            conversation_id,
            populate_existing=True,
            for_update=True,
        )
        return await self._attach_unread_count(existing, current_user_id)

    async def _attach_unread_count(
        self,
        conversation: Conversation,
        current_user_id: int,
    ) -> Conversation:
        """重新读取当前用户再算未读，避免使用可能已过期的 ORM 对象。"""
        current_user = await self._get_active_user(current_user_id)
        conversation.unread_count = await self._get_unread_count(
            current_user=current_user,
            conversation_id=conversation.id,
        )
        return conversation

    async def get_user_conversations(
        self,
        current_user: User,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Conversation], int]:
        """获取当前用户的会话列表。"""
        count_result = await self._db.execute(
            select(func.count(ConversationParticipant.id)).join(Conversation).where(
                ConversationParticipant.user_id == current_user.id,
                conversation_claim_access(current_user.id),
            )
        )
        total = int(count_result.scalar() or 0)

        offset = (page - 1) * page_size
        result = await self._db.execute(
            select(ConversationParticipant)
            .options(
                joinedload(ConversationParticipant.conversation).joinedload(Conversation.order),
                joinedload(ConversationParticipant.conversation)
                .selectinload(Conversation.participants)
                .joinedload(ConversationParticipant.user),
            )
            .join(Conversation, Conversation.id == ConversationParticipant.conversation_id)
            .where(ConversationParticipant.user_id == current_user.id, conversation_claim_access(current_user.id))
            .order_by(
                # MySQL 不支持 NULLS LAST 语法；DESC 排序下 NULL 天然靠后，语义一致
                ConversationParticipant.is_pinned.desc(),
                ConversationParticipant.pinned_at.desc(),
                Conversation.last_message_at.desc(),
                Conversation.id.desc(),
            )
            .offset(offset)
            .limit(page_size)
        )
        participant_rows = list(result.scalars().unique().all())

        conversations = [row.conversation for row in participant_rows]
        unread_map = await self._get_unread_count_map(
            current_user=current_user,
            conversation_ids=[conversation.id for conversation in conversations],
        )
        for conversation in conversations:
            conversation.unread_count = unread_map.get(conversation.id, 0)

        return conversations, total

    async def get_conversation_with_access_check(
        self,
        conversation_id: int,
        current_user: User,
    ) -> Conversation:
        """获取会话详情并校验访问权限。"""
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
        )
        conversation = await self._get_conversation_or_404(conversation_id)
        conversation.unread_count = await self._get_unread_count(
            current_user=current_user,
            conversation_id=conversation_id,
        )
        return conversation

    async def list_messages(
        self,
        conversation_id: int,
        current_user: User,
        before_id: int | None = None,
        limit: int = 30,
    ) -> list[Message]:
        """获取消息历史。"""
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
        )

        query = select(Message).where(Message.conversation_id == conversation_id)

        if before_id is not None:
            query = query.where(Message.id < before_id)

        if current_user.role != UserRole.ADMIN:
            query = (
                query.outerjoin(
                    MessageDeletion,
                    and_(
                        MessageDeletion.message_id == Message.id,
                        MessageDeletion.user_id == current_user.id,
                    ),
                )
                .where(MessageDeletion.id.is_(None))
            )

        query = query.order_by(Message.id.desc()).limit(limit)
        result = await self._db.execute(query)
        messages = list(result.scalars().unique().all())
        messages.reverse()
        return messages

    async def search_messages(
        self,
        conversation_id: int,
        current_user: User,
        query_text: str,
        limit: int = 20,
    ) -> list[Message]:
        """在会话内搜索消息。"""
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
        )

        keyword = query_text.strip()
        if not keyword:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="搜索关键词不能为空",
            )

        query = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .where(Message.recalled_at.is_(None))
            .where(Message.content.like(f"%{escape_like(keyword)}%"))
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )

        if current_user.role != UserRole.ADMIN:
            query = (
                query.outerjoin(
                    MessageDeletion,
                    and_(
                        MessageDeletion.message_id == Message.id,
                        MessageDeletion.user_id == current_user.id,
                    ),
                )
                .where(MessageDeletion.id.is_(None))
            )

        result = await self._db.execute(query)
        return list(result.scalars().unique().all())

    async def send_message(
        self,
        conversation_id: int,
        current_user: User,
        content: str,
    ) -> Message:
        """发送文本消息。"""
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
            write=True,
        )

        clean_content = content.strip()
        if not clean_content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="消息内容不能为空",
            )

        if len(clean_content) > 2000:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="消息内容不能超过2000个字符",
            )

        now = datetime.now(timezone.utc)
        message = Message(
            conversation_id=conversation_id,
            sender_id=current_user.id,
            message_type=MessageType.TEXT,
            content=clean_content,
            created_at=now,
        )
        self._db.add(message)
        await self._db.flush()

        from app.services.chat_risk_service import record_message_risk

        await record_message_risk(self._db, message)

        await self._update_conversation_last_message(
            conversation_id=conversation_id,
            message=message,
        )

        return await self._get_message_or_404(message.id)

    async def send_image_message(
        self,
        conversation_id: int,
        current_user: User,
        file: UploadFile,
    ) -> Message:
        """发送图片消息。

        图片按当前站点存储模式落盘（本地磁盘或 COS），消息里保存的仍是
        ``/uploads/chat/<file>`` 相对 URL，与历史消息完全一致。
        """
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
            write=True,
        )

        from app.services.file_service import save_image_upload

        image_url = await save_image_upload(
            file,
            "chat",
            db=self._db,
            allow_gif=True,
        )

        now = datetime.now(timezone.utc)
        message = Message(
            conversation_id=conversation_id,
            sender_id=current_user.id,
            message_type=MessageType.IMAGE,
            content=image_url,
            created_at=now,
        )
        self._db.add(message)
        await self._db.flush()

        await self._update_conversation_last_message(
            conversation_id=conversation_id,
            message=message,
        )

        return await self._get_message_or_404(message.id)

    async def send_system_message(
        self,
        conversation_id: int,
        content: str,
        meta_json: dict | None = None,
    ) -> Message:
        """发送系统消息。"""
        conversation = await self._get_conversation_or_404(conversation_id)
        now = datetime.now(timezone.utc)
        message = Message(
            conversation_id=conversation.id,
            sender_id=None,
            message_type=MessageType.SYSTEM,
            content=content.strip(),
            meta_json=meta_json,
            created_at=now,
        )
        self._db.add(message)
        await self._db.flush()

        await self._update_conversation_last_message(
            conversation_id=conversation.id,
            message=message,
        )

        return await self._get_message_or_404(message.id)

    async def recall_message(
        self,
        message_id: int,
        current_user: User,
    ) -> Message:
        """撤回消息。"""
        message = await self._get_message_with_access_check(
            message_id=message_id,
            current_user=current_user,
        )

        if message.sender_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能撤回自己发送的消息",
            )

        if message.message_type == MessageType.SYSTEM:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="系统消息不支持撤回",
            )

        if message.recalled_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该消息已撤回",
            )

        now = datetime.now(timezone.utc)
        created_at = message.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if now - created_at > timedelta(minutes=2):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="消息发送超过2分钟，无法撤回",
            )

        message.recalled_at = now
        await self._db.flush()
        await self._sync_conversation_last_message(message.conversation_id)
        return message

    async def delete_message_for_user(
        self,
        message_id: int,
        current_user: User,
    ) -> None:
        """为当前用户软删除消息。"""
        message = await self._get_message_with_access_check(
            message_id=message_id,
            current_user=current_user,
        )

        existing_result = await self._db.execute(
            select(MessageDeletion).where(
                MessageDeletion.message_id == message.id,
                MessageDeletion.user_id == current_user.id,
            )
        )
        existing = existing_result.scalar_one_or_none()
        if existing is not None:
            return

        deletion = MessageDeletion(
            message_id=message.id,
            user_id=current_user.id,
        )
        try:
            # 仅撤销本次插入，重复删除不影响调用方事务。
            async with self._db.begin_nested():
                self._db.add(deletion)
                await self._db.flush()
        except IntegrityError as exc:
            if _is_unique_conflict(
                exc,
                "uq_message_deletions_message_id_user_id",
            ):
                return
            raise

    async def mark_read(
        self,
        conversation_id: int,
        current_user: User,
        last_read_message_id: int | None = None,
    ) -> int | None:
        """标记会话已读。"""
        participant = await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
        )

        resolved_message_id = last_read_message_id
        if resolved_message_id is None:
            latest_result = await self._db.execute(
                select(Message.id)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id.desc())
                .limit(1)
            )
            resolved_message_id = latest_result.scalar_one_or_none()
        else:
            message_result = await self._db.execute(
                select(Message.id).where(
                    Message.id == resolved_message_id,
                    Message.conversation_id == conversation_id,
                )
            )
            existing_message_id = message_result.scalar_one_or_none()
            if existing_message_id is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="最后已读消息不存在或不属于该会话",
                )

        if (
            participant.last_read_message_id is not None
            and resolved_message_id is not None
            and resolved_message_id < participant.last_read_message_id
        ):
            resolved_message_id = participant.last_read_message_id

        values = {"last_read_at": datetime.now(timezone.utc)}
        if resolved_message_id is not None:
            # 在数据库行锁下取最大值，避免较旧请求覆盖并发的更高已读位置。
            values["last_read_message_id"] = func.greatest(
                func.coalesce(ConversationParticipant.last_read_message_id, 0),
                resolved_message_id,
            )

        await self._db.execute(
            update(ConversationParticipant)
            .where(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.user_id == current_user.id,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )

        # 回读数据库实际值，并同步 ORM，避免返回或后续使用旧位置。
        await self._db.refresh(
            participant,
            attribute_names=["last_read_message_id", "last_read_at"],
        )
        return participant.last_read_message_id

    async def get_unread_summary(self, current_user: User) -> dict[str, int]:
        """获取未读汇总。"""
        unread_map = await self._get_unread_count_map(
            current_user=current_user,
            conversation_ids=None,
        )

        total_unread = sum(unread_map.values())
        conversations_with_unread = sum(
            1 for count in unread_map.values() if count > 0
        )
        return {
            "total_unread": total_unread,
            "conversations_with_unread": conversations_with_unread,
        }

    async def invite_admin(
        self,
        conversation_id: int,
        current_user: User,
    ) -> User:
        """邀请管理员加入会话。"""
        # PRIVATE 会话被拉黑者不得拉管理员绕过黑名单；ORDER 会话允许
        # 求助客服（管理员在场后发送豁免仅限 ORDER，见 _get_participant_or_403）
        await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
            write=True,
            allow_blacklisted_order_invite=True,
        )

        # 先锁会话行，再检查管理员，串行化同一会话的并发邀请。
        locked_conversation_id = await self._db.scalar(
            select(Conversation.id)
            .where(Conversation.id == conversation_id)
            .with_for_update()
        )
        if locked_conversation_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )

        if current_user.role == UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="管理员无需再次邀请管理员介入",
            )

        # 只查询管理员是否存在，避免使用身份映射中已过期的参与者集合。
        admin_exists = await self._db.scalar(
            select(ConversationParticipant.id)
            .join(User, User.id == ConversationParticipant.user_id)
            .where(
                ConversationParticipant.conversation_id == conversation_id,
                or_(
                    ConversationParticipant.role_snapshot == UserRole.ADMIN.value,
                    User.role == UserRole.ADMIN,
                ),
            )
            .limit(1)
            .with_for_update()
        )
        if admin_exists is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="该会话已有管理员介入",
            )

        admin_result = await self._db.execute(
            select(User)
            .where(User.role == UserRole.ADMIN, User.is_active.is_(True))
            .order_by(User.id.asc())
            .limit(1)
        )
        admin = admin_result.scalar_one_or_none()
        if admin is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="当前没有可用的管理员",
            )

        participant = ConversationParticipant(
            conversation_id=conversation_id,
            user_id=admin.id,
            role_snapshot=admin.role.value,
        )
        try:
            async with self._db.begin_nested():
                self._db.add(participant)
                await self._db.flush()
        except IntegrityError as exc:
            # 兼容其他邀请入口的并发插入，仅目标唯一键冲突视为成功。
            if _is_unique_conflict(
                exc,
                "uq_conversation_participants_conversation_id_user_id",
            ):
                return admin
            raise

        return admin

    async def set_conversation_pinned(
        self,
        conversation_id: int,
        current_user: User,
        is_pinned: bool,
    ) -> Conversation:
        """Set the current user's pin state for a conversation."""
        participant = await self._get_participant_or_403(
            conversation_id=conversation_id,
            user_id=current_user.id,
        )
        participant.is_pinned = is_pinned
        participant.pinned_at = datetime.now(timezone.utc) if is_pinned else None
        await self._db.flush()
        conversation = await self._get_conversation_or_404(conversation_id)
        conversation.unread_count = await self._get_unread_count(
            current_user=current_user,
            conversation_id=conversation_id,
        )
        return conversation

    async def list_order_conversations(self, order_id: int) -> list[Conversation]:
        """获取某个订单关联的全部会话。"""
        result = await self._db.execute(
            select(Conversation)
            .options(
                joinedload(Conversation.order),
                selectinload(Conversation.participants).joinedload(ConversationParticipant.user),
            )
            .where(Conversation.order_id == order_id)
        )
        return list(result.scalars().unique().all())

    async def _get_active_user(self, user_id: int) -> User:
        result = await self._db.execute(
            select(User).where(
                User.id == user_id,
                User.is_active.is_(True),
            )
        )
        user = result.scalar_one_or_none()
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="目标用户不存在或已被禁用",
            )
        return user

    async def _get_order_for_conversation(self, order_id: int) -> Order:
        result = await self._db.execute(
            select(Order).where(Order.id == order_id)
        )
        order = result.scalar_one_or_none()
        if order is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="订单不存在",
            )
        return order

    def _assert_order_contactable(self, order: Order) -> None:
        """若订单不可联络则抛出携带禁止原因的异常。

        覆盖：订单不存在已在上游 404；此处处理 claim_status / 归档 / 截止
        等不可联络状态，返回合适的禁止原因供前端透出。
        """
        if order.is_archived:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="订单已归档，不可发起会话",
            )
        # 终态订单（已完成 / 已取消）整单不再禁止建联：发布者与参与打手
        # 需要售后与复购沟通，截止与抢单状态对已完结的订单也已无意义。
        # 此处直接放行，联络资格改由参与者集合判定，与订单无关的打手
        # 依旧会在下游被拒绝。
        if order.status in (OrderStatus.CANCELLED, OrderStatus.COMPLETED):
            return
        now = datetime.now(timezone.utc)
        if order.deadline is not None:
            dl = order.deadline
            if dl.tzinfo is None:
                dl = dl.replace(tzinfo=timezone.utc)
            if dl <= now:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="订单已截止，不可联系",
                )
        # claim_status 语义与 order_service.accept_order 保持一致
        if order.claim_status == ClaimStatus.PAUSED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="订单已暂停抢单，暂不可联系",
            )
        if order.claim_status == ClaimStatus.CLOSED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="订单已截止，不可联系",
            )
        if order.claim_status == ClaimStatus.FULL:
            # 已满员仍允许已参与打手与客户互聊，但不允许新的 PENDING 咨询
            # 冲击；此处归入可联络，由参与者集合进一步约束。
            pass

    async def _get_order_participant_ids(self, order: Order) -> set[int]:
        """返回订单参与者 id 集合：order.user_id + 首抢 order.booster_id
        + SELECT OrderClaim.booster_id 全部去重，确保第 2 及后续打手也能建联。"""
        ids: set[int] = set()
        if order.user_id is not None:
            ids.add(int(order.user_id))
        if order.booster_id is not None and await has_retained_order_access(self._db, order.id, order.booster_id):
            ids.add(int(order.booster_id))
        claim_result = await self._db.execute(
            select(OrderClaim.booster_id).where(OrderClaim.order_id == order.id, retained_claim_access())
        )
        for bid in claim_result.scalars().all():
            if bid is not None:
                ids.add(int(bid))
        return ids

    def _compute_counterpart_id(
        self,
        *,
        order: Order,
        user_id: int,
        target_user_id: int,
    ) -> int | None:
        """计算 ORDER 会话的对方（发布人之外的一方）。

        建联双方必须至少有一方是订单发布人；两名非发布人之间不会产生
        counterpart，也会在资格校验中被拒绝。
        """
        owner_id = order.user_id
        if owner_id is None:
            return None
        if user_id == owner_id:
            return target_user_id
        if target_user_id == owner_id:
            return user_id
        return None

    def _assert_order_conversation_eligible(
        self,
        *,
        order: Order,
        current_user: User,
        target_user: User,
        participant_ids: set[int],
    ) -> None:
        """新建 ORDER 会话前的服务端权限校验。

        规则：
        - 至少一方必须是订单发布人，两名非发布人一律 403；
        - 非发布人一方必须是活跃的非管理员；
        - 管理员联系发布人（target=发布人）保留客服显式例外，管理员主动
          联系服务方则不允许（历史已有会话在上面已优先返回）；
        - PENDING 接单前咨询：非发布人若不是 order.booster_id、也没有
          OrderClaim，则必须 can_accept=True；已抢单/已接单/终态售后参与者
          按现有参与者规则放行。
        """
        owner_id = order.user_id
        if owner_id is None or (
            current_user.id != owner_id and target_user.id != owner_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="只能由订单发布人与服务方发起对话",
            )

        non_publisher = target_user if current_user.id == owner_id else current_user
        if not non_publisher.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="当前账号已停用，无法发起订单对话",
            )

        if non_publisher.role == UserRole.ADMIN:
            admin_contacting_publisher = (
                current_user.role == UserRole.ADMIN
                and target_user.id == owner_id
            )
            if not admin_contacting_publisher:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="管理员只能主动联系订单发布人，不能主动联系服务方",
                )
            # 客服联系发布人的显式例外：不要求管理员是订单参与者。
            return

        if non_publisher.id in participant_ids:
            return

        # 非参与者：只有 PENDING 且仍在开放抢单时允许接单前咨询，且必须
        # 当前可接单。FULL/PAUSED/CLOSED 的订单只允许已参与打手与发布人
        # 继续沟通（_assert_order_contactable 对 PAUSED/CLOSED 已拦，
        # FULL 需要在这里按 claim_status 再拦一次）。
        if order.status in (OrderStatus.PENDING, OrderStatus.LOCKED) and order.claim_status == ClaimStatus.OPEN and order.claimed_count < order.max_claims:
            # 指定派单：非指定人不能在接单前咨询发布人，避免其他用户
            # 把已点名订单当作普通大厅单骚扰发布人。
            if (
                order.designated_booster_id is not None
                and order.designated_booster_id != non_publisher.id
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="当前账号无权咨询此订单",
                )
            if non_publisher.role != UserRole.BOOSTER or not non_publisher.can_accept:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="该账号当前不可接单，暂无法发起订单咨询",
                )
            return

        detail = (
            "当前用户无权基于该订单创建对话"
            if current_user.id != owner_id
            else "目标用户不属于该订单"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )

    def _build_order_card_meta(
        self, order: Order, title_rules: list[dict] | None = None
    ) -> dict:
        """构造订单上下文卡片 JSON，供前端渲染及列表透出。"""
        price_val: str
        try:
            price_val = str(order.price) if order.price is not None else ""
        except Exception:
            price_val = ""
        raw_title = order.title or order.game_name or f"订单 #{order.id}"
        return {
            "type": "order_card",
            "event": "order_context",
            "order_id": int(order.id),
            "title": apply_title_replacements(raw_title, title_rules),
            "game_name": order.game_name,
            "current_rank": order.current_rank,
            "target_rank": order.target_rank,
            "price": price_val,
            "price_min": str(order.price_min) if order.price_min is not None else None,
            "price_max": str(order.price_max) if order.price_max is not None else None,
            "status": order.status.value if hasattr(order.status, "value") else str(order.status),
            "link": f"/orders/{order.id}",
            "anchor": f"#order-{order.id}",
        }

    def _build_order_card_content(
        self, order: Order, title_rules: list[dict] | None = None
    ) -> str:
        """系统消息正文：人类可读的订单上下文，便于 preview 与搜索命中。"""
        meta = self._build_order_card_meta(order, title_rules)
        title = meta["title"]
        rank = f"{order.current_rank} → {order.target_rank}" if order.current_rank and order.target_rank else ""
        link = meta["link"]
        # 标题 / 价格 / 段位 / #id 链接均出现在正文，确保列表 preview 可见
        parts = [f"[订单 #{order.id}] {title}"]
        if rank:
            parts.append(rank)
        if meta.get("price"):
            parts.append(f"价格 {meta['price']}")
        parts.append(f"查看 {link} #{order.id}")
        return " ｜ ".join(part for part in parts if part)

    async def _find_existing_conversation(
        self,
        user_id: int,
        target_user_id: int,
        conversation_type: ConversationType,
        order_id: int | None,
        counterpart_user_id: int | None = None,
    ) -> Conversation | None:
        """查找双方都已参与的会话。

        ORDER 会话优先按 ``(order_id, counterpart_user_id)`` 定位：管理员
        被邀请进三人会话后，发布人与打手的 pair 仍然能命中同一会话。
        新键未命中时回退到「双方都是参与者」的查询，兼容 071 之前
        counterpart_user_id 为 NULL 的历史会话。PRIVATE 同样只要求双方
        都是参与者，不额外判断人数。
        """
        participant_a = aliased(ConversationParticipant)
        participant_b = aliased(ConversationParticipant)
        query = (
            select(Conversation.id)
            .join(
                participant_a,
                and_(
                    participant_a.conversation_id == Conversation.id,
                    participant_a.user_id == user_id,
                ),
            )
            .join(
                participant_b,
                and_(
                    participant_b.conversation_id == Conversation.id,
                    participant_b.user_id == target_user_id,
                ),
            )
            .where(Conversation.type == conversation_type)
        )

        if order_id is None:
            query = query.where(Conversation.order_id.is_(None))
        else:
            query = query.where(Conversation.order_id == order_id)

        if conversation_type == ConversationType.PRIVATE:
            low_id, high_id = sorted((user_id, target_user_id))
            pair_id = await self._db.scalar(
                select(Conversation.id)
                .where(
                    Conversation.type == ConversationType.PRIVATE,
                    Conversation.order_id.is_(None),
                    Conversation.private_user_low_id == low_id,
                    Conversation.private_user_high_id == high_id,
                )
                .order_by(Conversation.id.desc())
                .limit(1)
            )
            if pair_id is not None:
                return await self._get_conversation_or_404(pair_id)
            # 仅回退到尚未回填 pair 键、且不含第三方的历史两人私聊，
            # 防止把已拉入管理员/第三方的三人会话当成双人私聊劫持。
            other_participant = aliased(ConversationParticipant)
            query = query.where(
                Conversation.private_user_low_id.is_(None),
                Conversation.private_user_high_id.is_(None),
                ~exists(
                    select(1).where(
                        other_participant.conversation_id == Conversation.id,
                        other_participant.user_id.not_in((user_id, target_user_id)),
                    )
                ),
            )

        if (
            conversation_type == ConversationType.ORDER
            and order_id is not None
            and counterpart_user_id is not None
        ):
            preferred_query = (
                query.where(
                    Conversation.counterpart_user_id == counterpart_user_id
                )
                .order_by(Conversation.id.desc())
                .limit(1)
            )
            result = await self._db.execute(preferred_query)
            conversation_id = result.scalars().first()
            if conversation_id is not None:
                return await self._get_conversation_or_404(conversation_id)

        result = await self._db.execute(
            query.order_by(Conversation.id.desc()).limit(1)
        )
        conversation_id = result.scalars().first()
        if conversation_id is None:
            return None
        return await self._get_conversation_or_404(conversation_id)

    async def _get_conversation_or_404(
        self,
        conversation_id: int,
        populate_existing: bool = False,
        *,
        for_update: bool = False,
    ) -> Conversation:
        if for_update:
            # 拆分锁定读取，避免 7 表 LEFT OUTER JOIN ... FOR UPDATE
            # 意外锁住 orders/games/booster_services/users 引发行锁竞争与死锁。
            conversation = (
                await self._db.execute(
                    select(Conversation)
                    .options(noload(Conversation.order), noload(Conversation.participants))
                    .where(Conversation.id == conversation_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).scalar_one_or_none()
            if conversation is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="会话不存在",
                )
            participants = list(
                (
                    await self._db.execute(
                        select(ConversationParticipant)
                        .options(selectinload(ConversationParticipant.user))
                        .where(ConversationParticipant.conversation_id == conversation_id)
                        .order_by(ConversationParticipant.id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                )
                .scalars()
                .all()
            )
            set_committed_value(conversation, "participants", participants)
            order_obj = (
                (
                    await self._db.execute(
                        select(Order)
                        .where(Order.id == conversation.order_id)
                        .execution_options(populate_existing=True)
                    )
                ).scalar_one_or_none()
                if conversation.order_id is not None
                else None
            )
            set_committed_value(conversation, "order", order_obj)
            return conversation

        query = (
            select(Conversation)
            .options(
                joinedload(Conversation.order),
                selectinload(Conversation.participants).joinedload(
                    ConversationParticipant.user
                ),
            )
            .where(Conversation.id == conversation_id)
            # 始终 populate_existing：其它路径 noload 写入 identity map
            # 的 None/[] 不能污染本次加载。
            .execution_options(populate_existing=True)
        )

        result = await self._db.execute(query)
        conversation = result.scalars().unique().one_or_none()
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )
        return conversation

    async def _get_participant_or_403(
        self,
        conversation_id: int,
        user_id: int,
        *,
        write: bool = False,
        allow_blacklisted_order_invite: bool = False,
    ) -> ConversationParticipant:
        result = await self._db.execute(
            select(
                ConversationParticipant,
                Conversation.type,
                Conversation.order_id,
            )
            .options(
                noload(ConversationParticipant.conversation),
                noload(ConversationParticipant.user),
            )
            .join(
                Conversation,
                Conversation.id == ConversationParticipant.conversation_id,
            )
            .where(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.user_id == user_id,
            )
        )
        row = result.one_or_none()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="无权访问该会话",
            )

        participant, conversation_type, order_id = row
        user_role = await self._db.scalar(
            select(User.role).where(User.id == user_id)
        )
        if user_role is None:
            raise HTTPException(403, "无权访问该会话")

        if (
            conversation_type == ConversationType.ORDER
            and order_id is not None
            and user_role != UserRole.ADMIN
        ):
            if await self._cancelled_claim_without_case(order_id, user_id):
                raise HTTPException(403, "当前账号无权访问该订单会话")

        # 历史读取、已读及个人操作不受黑名单限制；历史订单资格仅在建联时校验。
        if not write or user_role == UserRole.ADMIN:
            return participant

        peer_result = await self._db.execute(
            select(ConversationParticipant.user_id, User.role)
            .join(User, User.id == ConversationParticipant.user_id)
            .where(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.user_id != user_id,
            )
        )
        peers = peer_result.all()

        # 客服介入期间允许发送（仅 ORDER 会话）；PRIVATE 会话有管理员
        # 在场也不豁免黑名单，防 invite_admin 单步绕过。
        if conversation_type == ConversationType.ORDER and (
            allow_blacklisted_order_invite
            or any(role == UserRole.ADMIN for _, role in peers)
        ):
            return participant

        await self._assert_not_blacklisted(
            user_id,
            [
                peer_id
                for peer_id, role in peers
                if role != UserRole.ADMIN
            ],
        )
        return participant

    async def _assert_not_blacklisted(
        self,
        user_id: int,
        peer_ids: list[int],
    ) -> None:
        """用单条 IN 查询校验双方任一方向的黑名单。"""
        peer_ids = list(set(peer_ids))
        if not peer_ids:
            return

        blocked = await self._db.scalar(
            select(PublisherBlacklist.id)
            .where(
                or_(
                    and_(
                        PublisherBlacklist.publisher_id == user_id,
                        PublisherBlacklist.blocked_user_id.in_(peer_ids),
                    ),
                    and_(
                        PublisherBlacklist.publisher_id.in_(peer_ids),
                        PublisherBlacklist.blocked_user_id == user_id,
                    ),
                )
            )
            .limit(1)
        )
        if blocked is not None:
            raise HTTPException(403, "当前无法联系该用户")

    async def _cancelled_claim_without_case(self, order_id: int, user_id: int) -> bool:
        cancelled = await self._db.scalar(select(OrderClaim.id).where(
            OrderClaim.order_id == order_id, OrderClaim.booster_id == user_id,
            OrderClaim.status == ClaimLifecycleStatus.CANCELLED,
        ).limit(1))
        return cancelled is not None and not await has_retained_order_access(self._db, order_id, user_id)

    async def _assert_pair_contact_allowed(self, user: User, target_id: int, *, private: bool):
        if user.role == UserRole.ADMIN:
            return
        blocked = await self._db.scalar(select(PublisherBlacklist.id).where(or_(
            and_(PublisherBlacklist.publisher_id == user.id, PublisherBlacklist.blocked_user_id == target_id),
            and_(PublisherBlacklist.publisher_id == target_id, PublisherBlacklist.blocked_user_id == user.id),
        )).limit(1))
        if blocked is not None:
            raise HTTPException(403, "当前无法联系该用户")
        if not private:
            return
        target_admin = await self._db.scalar(select(User.id).where(
            User.id == target_id, User.role == UserRole.ADMIN, User.is_active.is_(True),
        ))
        if target_admin is not None:
            return
        # Explicit history is required; a guessed user ID or a stale private
        # conversation is never itself a grant to contact arbitrary accounts.
        claims_exist = select(OrderClaim.id).where(OrderClaim.order_id == Order.id).correlate(Order).exists()
        def peer_access(peer_id):
            retained = select(OrderClaim.id).where(
                OrderClaim.order_id == Order.id, OrderClaim.booster_id == peer_id, retained_claim_access(),
            ).correlate(Order).exists()
            return or_(retained, and_(Order.booster_id == peer_id, ~claims_exist))
        history = await self._db.scalar(select(Order.id).where(or_(
            and_(Order.user_id == user.id, peer_access(target_id)),
            and_(Order.user_id == target_id, peer_access(user.id)),
        )).limit(1))
        if history is not None:
            return
        raise HTTPException(403, "当前无法联系该用户")

    async def _get_message_or_404(self, message_id: int) -> Message:
        result = await self._db.execute(
            select(Message).where(Message.id == message_id)
        )
        message = result.scalars().unique().one_or_none()
        if message is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="消息不存在",
            )
        return message

    async def _get_message_with_access_check(
        self,
        message_id: int,
        current_user: User,
    ) -> Message:
        message = await self._get_message_or_404(message_id)
        await self._get_participant_or_403(
            conversation_id=message.conversation_id,
            user_id=current_user.id,
        )
        return message

    async def _update_conversation_last_message(
        self,
        conversation_id: int,
        message: Message,
    ) -> None:
        result = await self._db.execute(
            select(Conversation)
            .options(
                noload(Conversation.order),
                noload(Conversation.participants),
            )
            .where(Conversation.id == conversation_id)
        )
        conversation = result.scalars().unique().one_or_none()
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )

        conversation.last_message_at = message.created_at
        conversation.last_message_preview = self._build_message_preview(message)
        await self._db.flush()

    async def _sync_conversation_last_message(self, conversation_id: int) -> None:
        conversation_result = await self._db.execute(
            select(Conversation)
            .options(
                noload(Conversation.order),
                noload(Conversation.participants),
            )
            .where(Conversation.id == conversation_id)
        )
        conversation = conversation_result.scalars().unique().one_or_none()
        if conversation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="会话不存在",
            )

        result = await self._db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(1)
        )
        latest_message = result.scalars().unique().one_or_none()

        if latest_message is None:
            conversation.last_message_at = None
            conversation.last_message_preview = None
        else:
            conversation.last_message_at = latest_message.created_at
            conversation.last_message_preview = self._build_message_preview(
                latest_message
            )

        await self._db.flush()

    def _build_message_preview(self, message: Message) -> str:
        if message.recalled_at is not None:
            return "消息已撤回"
        if message.message_type == MessageType.IMAGE:
            return "[图片]"
        return message.content[:100]

    async def _get_unread_count_map(
        self,
        current_user: User,
        conversation_ids: list[int] | None = None,
    ) -> dict[int, int]:
        if conversation_ids is not None:
            if not conversation_ids:
                return {}

            # 去重后分批，避免大 IN；每个会话只统计一次。
            conversation_ids = list(dict.fromkeys(conversation_ids))
            if len(conversation_ids) > 1000:
                unread_map: dict[int, int] = {}
                for offset in range(0, len(conversation_ids), 1000):
                    unread_map.update(
                        await self._get_unread_count_map(
                            current_user=current_user,
                            conversation_ids=conversation_ids[offset:offset + 1000],
                        )
                    )
                return unread_map

        query = (
            select(
                Message.conversation_id,
                func.count(Message.id),
            )
            .join(
                ConversationParticipant,
                and_(
                    ConversationParticipant.conversation_id == Message.conversation_id,
                    ConversationParticipant.user_id == current_user.id,
                ),
            )
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(conversation_claim_access(current_user.id))
            # 订单卡片/取消协商等系统消息只作为聊天记录展示，不计未读、
            # 不触发红点和提醒；只有真实用户消息才占用未读数。
            .where(Message.message_type != MessageType.SYSTEM)
            .where(Message.sender_id.is_not(None))
            .where(Message.sender_id != current_user.id)
            .where(Message.recalled_at.is_(None))
            .where(
                or_(
                    ConversationParticipant.last_read_message_id.is_(None),
                    Message.id > ConversationParticipant.last_read_message_id,
                )
            )
        )

        # None 时由参与者 join 限定范围，不预先加载全部会话 ID。
        if conversation_ids is not None:
            query = query.where(Message.conversation_id.in_(conversation_ids))

        if current_user.role != UserRole.ADMIN:
            query = (
                query.outerjoin(
                    MessageDeletion,
                    and_(
                        MessageDeletion.message_id == Message.id,
                        MessageDeletion.user_id == current_user.id,
                    ),
                )
                .where(MessageDeletion.id.is_(None))
            )

        query = query.group_by(Message.conversation_id)

        result = await self._db.execute(query)
        return {
            conversation_id: int(count)
            for conversation_id, count in result.all()
        }

    async def _get_unread_count(
        self,
        current_user: User,
        conversation_id: int,
    ) -> int:
        unread_map = await self._get_unread_count_map(
            current_user=current_user,
            conversation_ids=[conversation_id],
        )
        return unread_map.get(conversation_id, 0)


def get_chat_service(db: AsyncSession) -> ChatService:
    """创建聊天服务实例。"""
    return ChatService(db)


async def sign_chat_message_payloads(db, responses: list[Any]) -> list[Any]:
    """Sign only stored IMAGE content after the caller's conversation membership check."""
    images = {}
    for index, response in enumerate(responses):
        # 已撤回图片不签名，也不改写原 content。
        if getattr(response, "recalled_at", None) is not None:
            continue
        if response.message_type == MessageType.IMAGE:
            key = key_from_url(response.content)
            if key and key.startswith("chat/") and is_private_key(key):
                images[index] = key
    if not images:
        return responses
    signed = await _sign_keys(db, list(images.values()))
    result = list(responses)
    for index, key in images.items():
        result[index] = responses[index].model_copy(
            update={"content": signed.get(key) or local_media_url(key)}
        )
    return result
