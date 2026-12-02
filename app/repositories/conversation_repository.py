import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.models.message import Message
from app.schemas.chat import ChatMessage, MessageRole, MessageStatus
from app.schemas.conversation import ConversationCreateRequest


class ConversationRespository:
    async def create(
        self,
        db: AsyncSession,
        request: ConversationCreateRequest,
        user_id: str | None = None,
    ) -> Conversation:
        conversation = Conversation(
            id=f"c_{uuid.uuid4().hex[:8]}",
            title=request.title,
            user_id=user_id,
            status="active",
        )
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        return conversation

    async def get_messages(
        self,
        db: AsyncSession,
        conversation_id: str,
        limit: int = 50,
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                # 失败消息只用于排查，不进入对话历史
                Message.status != MessageStatus.FAILED.value,
                # 中断且一个字都没输出时内容为空，读出来会破坏 ChatMessage 校验
                Message.content != "",
                # 工具结果是中间过程，回放时缺少 assistant tool_calls 会成为非法消息
                Message.role != MessageRole.TOOL.value,
            )
            .order_by(Message.created_at.asc())
            .limit(limit)
        )
        result = await db.execute(stmt)
        messages = result.scalars().all()

        return [
            ChatMessage(
                role=MessageRole(message.role),
                content=message.content,
            )
            for message in messages
        ]

    async def add_message(
        self,
        db: AsyncSession,
        conversation_id: str,
        role: str,
        content: str,
        model: str | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        status: str = MessageStatus.COMPLETED.value,
    ) -> Message:
        message = Message(
            id=f"m_{uuid.uuid4().hex[:8]}",
            conversation_id=conversation_id,
            role=role,
            content=content,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            status=status,
        )
        db.add(message)
        await db.commit()
        await db.refresh(message)

        return message

    async def list(
        self,
        db: AsyncSession,
        user_id: str | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> list[Conversation]:
        stmt = (
            select(Conversation)
            .where(Conversation.status == "active")
            .order_by(Conversation.created_at.desc())
            .offset(offset)
            .limit(limit)
        )

        if user_id:
            stmt = stmt.where(Conversation.user_id == user_id)

        result = await db.execute(stmt)

        return list(result.scalars().all())

    async def get_by_id(
        self,
        db: AsyncSession,
        conversation_id: str,
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.status == "active",
        )
        result = await db.execute(stmt)

        return result.scalar_one_or_none()

    async def archive_conversation(
        self,
        db: AsyncSession,
        conversation_id: str,
    ) -> bool:
        conversation = await self.get_by_id(db=db, conversation_id=conversation_id)

        if not conversation:
            return False

        conversation.status = "archived"

        await db.commit()

        return True


conversation_repository = ConversationRespository()
