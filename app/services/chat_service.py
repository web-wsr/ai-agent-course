import json
import time
import uuid

from app.core.config import settings
from app.core.exceptions import AppException, ErrorCode
from app.core.logging import get_logger

# 大模型
from app.llm.base import BaseLLMProvider
from app.llm.errors import LLMProviderError
from app.llm.factory import LLMProviderFactory, infer_provider_from_model
from app.llm.schemas import LLMMessage, LLMRequest, LLMRole
from app.prompts.base import PromptScenario
from app.redis.cache import (
    cache_chat_response,
    get_cached_chat_response,
)
from app.repositories.conversation_repository import conversation_repository
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    MessageRole,
    MessageStatus,
    SourceDocument,
    TokenUsage,
)
from app.schemas.user import CurrentUser, UserRole
from app.services.prompt_service import prompt_service
from app.services.structured_output_service import structured_output_service
from app.services.tool_calling_service import tool_calling_service
from app.structured_outputs.schemas import IntentClassificationOutput
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

# 意图识别命中后的固定话术：不进主模型，直接返回
ASK_ORDER_ID_ANSWER = "请提供订单号，我帮你查询订单进度。"
TRANSFER_HUMAN_ANSWER = "已为你转接人工客服，请稍等，客服会尽快接入。"

# 只有电商客服场景才挂工具；其他场景走普通 LLM Chat
TOOL_ENABLED_SCENARIO = PromptScenario.ECOMMERCE_CUSTOMER_SERVICE.value

# 订单 / 物流类意图走 ToolCallingService
TOOL_INTENTS = {"query_order", "logistics"}

# 意图识别失败时的关键词兜底，避免模型抖动导致该调工具却没调
ORDER_LOGISTICS_KEYWORDS = (
    "订单",
    "物流",
    "快递",
    "包裹",
    "发货",
    "运单",
    "单号",
    "到哪",
    "签收",
)


def build_intent_gate_answer(intent: IntentClassificationOutput) -> str | None:
    """命中意图规则返回固定话术，未命中返回 None（继续走普通 LLM Chat）。"""
    if intent.intent == "query_order" and intent.need_order_id:
        return ASK_ORDER_ID_ANSWER

    if intent.intent == "human_service":
        return TRANSFER_HUMAN_ANSWER

    return None


def should_use_tools(
    request: ChatRequest,
    intent: IntentClassificationOutput | None,
    user_message: str,
) -> bool:
    """是否走 ToolCallingService：先看场景，再看意图（意图缺失时关键词兜底）。"""

    if request.prompt_scenario != TOOL_ENABLED_SCENARIO:
        return False

    if intent is not None:
        return intent.intent in TOOL_INTENTS

    return any(keyword in user_message for keyword in ORDER_LOGISTICS_KEYWORDS)


def build_current_user(request: ChatRequest) -> CurrentUser:
    """ChatRequest 里没有角色信息，按普通登录用户处理。"""

    user_id = request.user_id or "anonymous"

    return CurrentUser(
        user_id=user_id,
        username=user_id,
        role=UserRole.USER,
    )


async def classify_chat_intent(
    user_message: str,
    model: str,
    llm_provider: BaseLLMProvider,
) -> IntentClassificationOutput | None:
    """回答前先识别意图；识别失败只降级，不阻断主回答流程。"""
    try:
        intent = await structured_output_service.classify_intent(
            user_question=user_message,
            model=model,
            llm_provider=llm_provider,
        )
    except (AppException, LLMProviderError) as exc:
        logger.warning(f"chat_intent_classify_failed error={exc}")
        return None

    logger.info(
        f"chat_intent intent={intent.intent} confidence={intent.confidence} "
        f"need_order_id={intent.need_order_id} strategy={intent.reply_strategy}"
    )

    return intent


async def chat_with_ai(
    request: ChatRequest,
    db: AsyncSession | None = None,
    redis: Redis | None = None,
    llm_provider: BaseLLMProvider | None = None,
    current_user: CurrentUser | None = None,
) -> ChatResponse:
    # await asyncio.sleep(1)
    # 支持的模型
    # support_models = ["deepseek-chat", "qwen-plus", "gpt-4o-mini"]
    # if request.model not in support_models:
    #     raise HTTPException(
    #         status_code=400,
    #         detail=f"模型{request.model}不存在"
    #     )
    # return ChatResponse(
    #     answer=f"AI 模拟回答：你问的是【{request.message}】",
    #     model=request.model,
    # )
    started_at = time.perf_counter()
    latest_user_message = get_latest_user_message(request)
    model = request.model or settings.default_model

    logger.info(f"chat_start model={model} message_count={len(request.messages)}")

    # if "触发业务异常" in latest_user_message:
    #     raise AppException(
    #         message="这是一个模拟业务异常",
    #         code=ErrorCode.LLM_CALL_FAILED,
    #         status_code=500,
    #         data={"reason": "mock llm failed"},
    #     )

    provider_name = infer_provider_from_model(request.model)

    # 意图识别在回答之前：query_order 缺订单号 / 需要转人工时直接给固定话术
    if llm_provider is None:
        try:
            llm_provider = LLMProviderFactory.create(provider_name)
        except (LLMProviderError, ValueError) as exc:
            # 创建失败交给下面的主流程统一报错，这里只跳过意图识别
            logger.warning(f"chat_intent_provider_unavailable error={exc}")
            llm_provider = None

    intent: IntentClassificationOutput | None = None

    if llm_provider is not None:
        intent = await classify_chat_intent(
            user_message=latest_user_message,
            model=model,
            llm_provider=llm_provider,
        )

        gate_answer = build_intent_gate_answer(intent) if intent else None

        if gate_answer:
            logger.info(f"chat_intent_shortcut intent={intent.intent} model={model}")

            return await respond_with_intent_gate(
                request=request,
                answer=gate_answer,
                model=model,
                user_message=latest_user_message,
                db=db,
                redis=redis,
            )

    # 订单 / 物流类问题：带上工具重新走一轮「模型 -> 工具 -> 模型」
    if should_use_tools(
        request=request,
        intent=intent,
        user_message=latest_user_message,
    ):
        logger.info(
            f"chat_tool_routing model={model} "
            f"intent={intent.intent if intent else 'unknown'} "
            f"scenario={request.prompt_scenario}"
        )

        return await chat_with_tools(
            request=request,
            model=model,
            provider_name=provider_name,
            llm_provider=llm_provider,
            user_message=latest_user_message,
            db=db,
            current_user=current_user,
            started_at=started_at,
        )

    # 只有非工具场景才读缓存：订单 / 物流答案必须实时，不能被几分钟前的旧状态顶掉
    if redis:
        cached_answer = await get_cached_chat_response(
            redis=redis, question=latest_user_message, model=model
        )

        if cached_answer:
            logger.info("chat_response_cache_hit")

            usage = TokenUsage()

            if db and request.session_id:
                await save_chat_messages(
                    db=db,
                    session_id=request.session_id,
                    user_message=latest_user_message,
                    answer=cached_answer,
                    model=model,
                    usage=usage,
                )

            return build_chat_response(
                request=request,
                answer=cached_answer,
                model=model,
                usage=usage,
                sources=[],
                latency_ms=elapsed_ms(started_at),
            )

    llm_request = build_llm_request_from_chat_request(request)

    try:
        llm_provider = llm_provider or LLMProviderFactory.create(provider_name)
        llm_response = await llm_provider.chat(llm_request)
    except LLMProviderError as exc:
        logger.exception(
            f"chat_llm_provider_error provider={exc.provider}"
            f"status_code={exc.status_code}"
        )

        # 异常也要留痕：保存一条 status=failed 的记录，便于排查
        if db and request.session_id:
            await save_failed_messages(
                db=db,
                session_id=request.session_id,
                user_message=latest_user_message,
                model=request.model,
            )

        raise AppException(
            message=exc.message,
            code=ErrorCode.LLM_CALL_FAILED,
            status_code=500,
            data={
                "provider": exc.provider,
                "status_code": exc.status_code,
            },
        ) from exc

    answer = llm_response.content

    usage = TokenUsage(
        prompt_tokens=llm_response.usage.prompt_tokens,
        completion_tokens=llm_response.usage.completion_tokens,
        total_tokens=llm_response.usage.total_tokens,
    )

    if redis:
        await cache_chat_response(
            redis=redis,
            question=latest_user_message,
            answer=answer,
            model=model,
        )

    if db and request.session_id:
        await save_chat_messages(
            db=db,
            session_id=request.session_id,
            user_message=latest_user_message,
            answer=answer,
            model=model,
            usage=usage,
        )

    logger.info(
        f"chat_success model={model} answer_length={len(answer)}"
        f"total_tokens={usage.total_tokens}"
    )

    sources = build_mock_sources(latest_user_message)

    return build_chat_response(
        request=request,
        answer=answer,
        model=model,
        usage=usage,
        sources=sources,
        latency_ms=elapsed_ms(started_at),
    )


async def chat_with_tools(
    request: ChatRequest,
    model: str,
    provider_name: str,
    user_message: str,
    llm_provider: BaseLLMProvider | None = None,
    db: AsyncSession | None = None,
    current_user: CurrentUser | None = None,
    started_at: float | None = None,
) -> ChatResponse:
    """订单 / 物流问题：先让模型决定调用工具，再把工具结果交给模型总结。"""
    current_user = current_user or build_current_user(request)

    try:
        provider = llm_provider or LLMProviderFactory.create(provider_name)

        tool_chat = await tool_calling_service.run_with_tools(
            user_question=user_message,
            model=model,
            llm_provider=provider,
            current_user=current_user,
        )

    except (LLMProviderError, AppException) as exc:
        logger.exception(f"chat_tool_calling_failed model={model}")

        if db and request.session_id:
            await save_failed_messages(
                db=db,
                session_id=request.session_id,
                user_message=user_message,
                model=model,
            )

        if isinstance(exc, AppException):
            raise

        raise AppException(
            message=exc.message,
            code=ErrorCode.LLM_CALL_FAILED,
            status_code=500,
            data={
                "provider": exc.provider,
                "status_code": exc.status_code,
            },
        ) from exc

    answer = tool_chat["answer"]
    tool_calls = tool_chat["tool_calls"]
    tool_results = tool_chat["tool_results"]
    usage = build_tool_usage(tool_chat.get("usage"))

    # 消息表还没有 tool_calls 字段，先按需求写日志留痕
    logger.info(
        f"chat_tool_calls model={model} session_id={request.session_id} "
        f"count={len(tool_calls)} "
        f"tool_calls={json.dumps(tool_calls, ensure_ascii=False)}"
    )

    if tool_results:
        logger.info(
            f"chat_tool_results model={model} count={len(tool_results)} "
            f"summary={json.dumps(build_tool_results_summary(tool_results), ensure_ascii=False)}"
        )

    # 工具类答案不进缓存：订单状态会变，缓存反而会返回过期结果
    if db and request.session_id:
        if tool_results:
            await save_tool_chat_messages(
                db=db,
                session_id=request.session_id,
                user_message=user_message,
                answer=answer,
                model=model,
                tool_results=tool_results,
                usage=usage,
            )
        else:
            # 模型判断不需要工具，按普通对话落库
            await save_chat_messages(
                db=db,
                session_id=request.session_id,
                user_message=user_message,
                answer=answer,
                model=model,
                usage=usage,
            )

    logger.info(
        f"chat_tool_success model={model} tool_count={len(tool_calls)} "
        f"answer_length={len(answer)} total_tokens={usage.total_tokens}"
    )

    return build_chat_response(
        request=request,
        answer=answer,
        model=model,
        usage=usage,
        sources=[],
        latency_ms=elapsed_ms(started_at),
    )


def build_tool_results_summary(tool_results: list[dict]) -> list[dict]:
    """工具结果只记摘要，避免整段文档内容刷屏日志。"""

    return [
        {
            "tool_call_id": item.get("tool_call_id"),
            "tool_name": item.get("tool_name"),
            "success": item["result"].get("success"),
            "error_code": item["result"].get("error_code"),
        }
        for item in tool_results
    ]


def build_tool_usage(usage_data: dict | None) -> TokenUsage:
    """把两轮调用的 token 合并成一个对外的 usage。"""

    usage_data = usage_data or {}
    first = usage_data.get("first")
    final = usage_data.get("final")

    if first is None and final is None:
        return TokenUsage(
            prompt_tokens=usage_data.get("prompt_tokens", 0),
            completion_tokens=usage_data.get("completion_tokens", 0),
            total_tokens=usage_data.get("total_tokens", 0),
        )

    first = first or {}
    final = final or {}

    return TokenUsage(
        prompt_tokens=first.get("prompt_tokens", 0),
        completion_tokens=final.get("completion_tokens", 0),
        total_tokens=first.get("total_tokens", 0) + final.get("total_tokens", 0),
    )


async def save_tool_chat_messages(
    db: AsyncSession,
    session_id: str,
    user_message: str,
    answer: str,
    model: str,
    tool_results: list[dict],
    usage: TokenUsage | None = None,
) -> None:
    """工具调用落库：用户消息 -> 每条工具结果（role=tool）-> 助手最终回答。"""

    usage = usage or TokenUsage()

    await conversation_repository.add_message(
        db=db,
        conversation_id=session_id,
        role=MessageRole.USER.value,
        content=user_message,
        model=model,
        prompt_tokens=usage.prompt_tokens,
        total_tokens=usage.total_tokens,
    )

    for tool_result in tool_results:
        await conversation_repository.add_message(
            db=db,
            conversation_id=session_id,
            role=MessageRole.TOOL.value,
            content=json.dumps(
                {
                    "tool_call_id": tool_result.get("tool_call_id"),
                    "tool_name": tool_result.get("tool_name"),
                    "arguments": tool_result.get("arguments"),
                    "result": tool_result.get("result"),
                },
                ensure_ascii=False,
            ),
            model=model,
        )

    await conversation_repository.add_message(
        db=db,
        conversation_id=session_id,
        role=MessageRole.ASSISTANT.value,
        content=answer,
        model=model,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
        status=MessageStatus.COMPLETED.value,
    )


async def respond_with_intent_gate(
    request: ChatRequest,
    answer: str,
    model: str,
    user_message: str,
    db: AsyncSession | None = None,
    redis: Redis | None = None,
) -> ChatResponse:
    """意图命中固定话术：不再调用主模型，直接返回并正常落库 / 写缓存。"""
    usage = TokenUsage()

    if redis:
        await cache_chat_response(
            redis=redis,
            question=user_message,
            answer=answer,
            model=model,
        )

    if db and request.session_id:
        await save_chat_messages(
            db=db,
            session_id=request.session_id,
            user_message=user_message,
            answer=answer,
            model=model,
            usage=usage,
        )

    return build_chat_response(
        request=request,
        answer=answer,
        model=model,
        usage=usage,
        sources=[],
        latency_ms=0,
    )


def elapsed_ms(started_at: float | None) -> int:
    """把 perf_counter 起点换算成毫秒耗时，没传起点就返回 0。"""

    if started_at is None:
        return 0

    return int((time.perf_counter() - started_at) * 1000)


def build_chat_response(
    request: ChatRequest,
    answer: str,
    model: str,
    usage: TokenUsage,
    sources: list[SourceDocument] | None = None,
    latency_ms: int = 0,
) -> ChatResponse:
    return ChatResponse(
        answer=answer,
        model=model,
        session_id=request.session_id or f"s_{uuid.uuid4().hex[:8]}",
        message_id=f"m_{uuid.uuid4().hex[:8]}",
        usage=usage,
        sources=sources or [],
        trace_id=f"trace_{uuid.uuid4().hex[:8]}",
        latency_ms=latency_ms,
    )


async def save_chat_messages(
    db: AsyncSession,
    session_id: str,
    user_message: str,
    answer: str,
    model: str,
    usage: TokenUsage | None = None,
) -> None:
    """成功回答落库：用户消息 + 助手消息（completed）。"""
    usage = usage or TokenUsage()

    await conversation_repository.add_message(
        db=db,
        conversation_id=session_id,
        role=MessageRole.USER.value,
        content=user_message,
        model=model,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
    )

    await conversation_repository.add_message(
        db=db,
        conversation_id=session_id,
        role=MessageRole.ASSISTANT.value,
        content=answer,
        model=model,
        prompt_tokens=usage.prompt_tokens,
        status=MessageStatus.COMPLETED.value,
    )


async def save_failed_messages(
    db: AsyncSession,
    session_id: str,
    user_message: str,
    model: str,
) -> None:
    """调用模型失败时落库：用户消息正常记录，助手消息标 failed。"""
    try:
        await conversation_repository.add_message(
            db=db,
            conversation_id=session_id,
            role=MessageRole.USER.value,
            content=user_message,
            model=model,
        )

        await conversation_repository.add_message(
            db=db,
            conversation_id=session_id,
            role=MessageRole.ASSISTANT.value,
            content="",
            model=model,
            status=MessageStatus.FAILED.value,
        )
    except Exception:
        # 落库失败不能盖住原始的 LLM 异常
        logger.exception("chat_save_failed_messages_error")


def get_latest_user_message(request: ChatRequest) -> str:
    for msg in reversed(request.messages):
        if msg.role == MessageRole.USER:
            return msg.content

    return request.messages[-1].content


def count_mock_tokens_from_message(request: ChatRequest) -> int:
    return sum(len(msg.content) for msg in request.messages)


def build_mock_sources(question: str) -> list[SourceDocument]:
    if "RAG" not in question and "知识库" not in question:
        return []

    return [
        SourceDocument(
            document_id="doc_001",
            title="企业知识库说明文档",
            content="RAG 是 Retrieval Augmented Generation，用于结合外部知识增强大模型回答。",
            score=0.89,
            metadata={
                "source": "mock",
                "page": 1,
            },
        )
    ]


def build_llm_request_from_chat_request(request: ChatRequest) -> LLMRequest:
    return LLMRequest(
        model=request.model,
        messages=build_prompt_messages_for_chat(request),
        temperature=request.temperature,
        stream=request.stream,
    )


def build_prompt_messages_for_chat(request: ChatRequest) -> list[LLMMessage]:
    has_system_message = any(
        message.role == MessageRole.SYSTEM for message in request.messages
    )
    # prompt 版本
    version = request.prompt_version or "v1"

    if has_system_message:
        return [
            LLMMessage(
                role=LLMRole(message.role.value),
                content=message.content,
            )
            for message in request.messages
        ]

    latest_user_message = get_latest_user_message(request)

    # 电商客服prompt 场景
    if request.prompt_scenario == PromptScenario.ECOMMERCE_CUSTOMER_SERVICE.value:
        return prompt_service.render_by_scenario(
            scenario=PromptScenario.ECOMMERCE_CUSTOMER_SERVICE,
            version=version,
            variables={
                "user_question": latest_user_message,
                "business_rules": request.metadata.get(
                    "business_rules",
                    "暂无额外业务规则。",
                ),
                "order_info": request.metadata.get(
                    "order_info",
                    "用户未提供订单信息。",
                ),
            },
        )

    return prompt_service.render_by_scenario(
        scenario=PromptScenario.GENERAL_CHAT,
        variables={
            "user_question": latest_user_message,
        },
    )
