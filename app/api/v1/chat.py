import asyncio
from contextlib import suppress
from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.request_context import get_trace_id
from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db_session
from app.dependencies.llm import get_llm_provider
from app.dependencies.rate_limit import chat_rate_limit
from app.dependencies.redis import get_redis_client
from app.llm.base import BaseLLMProvider
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.response import ApiResponse
from app.schemas.user import CurrentUser
from app.services.chat_service import chat_with_ai
from app.services.chat_stream_service import stream_chat_with_ai

router = APIRouter()

logger = get_logger(__name__)


@router.post(
    "/chat",
    response_model=ApiResponse[ChatResponse],
    dependencies=[Depends(chat_rate_limit)],
)
async def chat(
    request: ChatRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    redis: Annotated[Redis, Depends(get_redis_client)],
    llm_provider: Annotated[BaseLLMProvider, Depends(get_llm_provider)],
) -> ApiResponse[ChatResponse]:
    result = await chat_with_ai(
        request=request,
        db=db,
        redis=redis,
        current_user=current_user,
        llm_provider=llm_provider,
    )
    result.trace_id = f"{result.trace_id}_user_{current_user.user_id}"

    return ApiResponse[ChatResponse](data=result)


@router.post(
    "/conversations/{conversation_id}/chat", response_model=ApiResponse[ChatResponse]
)
async def chat_in_conversation(
    request: ChatRequest,
    conversation_id: str = Path(..., description="会话 ID"),
    debug: bool = Query(default=False, description="是否开启调试模式"),
) -> ApiResponse[ChatResponse]:
    result = await chat_with_ai(request)

    if debug:
        result.trace_id = result.trace_id or "debug_trace"

    result.session_id = conversation_id
    return ApiResponse[ChatResponse](data=result)


@router.post("/chat/di-demo", response_model=ApiResponse[ChatResponse])
async def chat_di_demo(
    request: ChatRequest,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    llm_provider: Annotated[BaseLLMProvider, Depends(get_llm_provider)],
) -> ApiResponse[ChatResponse]:
    latest_messaage = request.messages[-1].content

    answer = await llm_provider.chat(
        message=f"用户 {current_user.username} 问: {latest_messaage}"
    )

    result = ChatResponse(
        answer=answer,
        model=llm_provider.model,
        session_id=request.session_id,
    )

    return ApiResponse[ChatResponse](
        data=result,
        trace_id=get_trace_id(),
    )


@router.post(
    "/chat/stream",
    dependencies=[Depends(chat_rate_limit)],
)
async def chat_stream(
    request_body: ChatRequest,
    request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
    redis: Annotated[Redis, Depends(get_redis_client)],
    llm_provider: Annotated[BaseLLMProvider, Depends(get_llm_provider)],
):
    async def event_generator():
        stream = stream_chat_with_ai(
            request=request_body,
            llm_provider=llm_provider,
            db=db,
            redis=redis,
        )

        stop_reason: str | None = None

        try:
            async for event in stream:
                # 前端点停止会 abort 请求，Starlette 在此处收到 http.disconnect
                if await request.is_disconnected():
                    stop_reason = "client_disconnected"
                    break

                yield event
        except asyncio.CancelledError:
            # uvicorn 在客户端断开时也可能直接取消流式任务，同样视为“已停止”
            stop_reason = "cancelled"
            raise
        finally:
            # 正常结束或被中断都显式关闭上游生成器，及时释放 LLM 连接。
            # shield 保证任务已被取消时仍能执行关闭动作。
            with anyio.CancelScope(shield=True):
                with suppress(Exception):
                    await stream.aclose()

            if stop_reason:
                logger.info(f"chat_stream_stopped reason={stop_reason}")

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
