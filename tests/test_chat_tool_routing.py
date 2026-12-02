"""ChatService 工具路由的离线测试。

覆盖：
1. prompt_scenario=ecommerce_customer_service 才启用 tools；
2. 订单 / 物流问题走 ToolCallingService（两次模型调用 + 工具执行）；
3. 普通问题继续走普通 LLM Chat，不带 tools；
4. 工具调用结果写入 messages 表（user -> tool -> assistant）；
5. tool_calls 只写日志，不进数据库。

不联网、不落库（仓储和日志都 mock）。

运行：
    PYTHONPATH=. uv run python tests/test_chat_tool_routing.py
"""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.llm.base import BaseLLMProvider
from app.llm.schemas import (
    LLMProviderName,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMStreamChunk,
    LLMToolCall,
    LLMUsage,
)
from app.repositories.conversation_repository import conversation_repository
from app.schemas.chat import (
    ChatMessage,
    ChatRequest,
    MessageRole,
    MessageStatus,
)
from app.structured_outputs.schemas import IntentClassificationOutput
from app.services import chat_service
from app.services.chat_service import chat_with_ai, should_use_tools

MODEL = settings.default_model
DB = object()  # 只用作「有 db」的哨兵，仓储已 mock
SESSION_ID = "c_tool_test"
QUESTION = "帮我查一下订单 10001 到哪了？"
TOOL_ANSWER = "您的订单 10001 已发货，顺丰单号 SF10001。"


def build_request(
    question: str = QUESTION,
    scenario: str | None = "ecommerce_customer_service",
) -> ChatRequest:
    return ChatRequest(
        messages=[ChatMessage(role=MessageRole.USER, content=question)],
        model=MODEL,
        prompt_scenario=scenario,
        session_id=SESSION_ID,
    )


def make_intent(
    intent: str,
    need_order_id: bool = False,
) -> IntentClassificationOutput:
    return IntentClassificationOutput(
        intent=intent,
        confidence=0.9,
        need_order_id=need_order_id,
        reply_strategy="call_tool",
        reason="测试用意图",
    )


def patch_intent(intent: str, need_order_id: bool = False):
    async def _classify(user_message, model, llm_provider):
        return make_intent(intent, need_order_id)

    return patch("app.services.chat_service.classify_chat_intent", _classify)


class ToolFlowProvider(BaseLLMProvider):
    """第一次返回 tool_calls，第二次返回最终答复；记录所有请求。"""

    def __init__(self) -> None:
        self.provider_name = LLMProviderName.GLM
        self.default_model = MODEL
        self.requests: list[LLMRequest] = []

    async def chat(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)

        if len(self.requests) == 1:
            return LLMResponse(
                provider=self.provider_name,
                model=MODEL,
                content="",
                tool_calls=[
                    LLMToolCall(
                        id="call_10001",
                        name="query_order",
                        arguments={"order_id": "10001"},
                        raw_arguments='{"order_id":"10001"}',
                    )
                ],
                usage=LLMUsage(
                    prompt_tokens=10, completion_tokens=5, total_tokens=15
                ),
                finish_reason="tool_calls",
            )

        return LLMResponse(
            provider=self.provider_name,
            model=MODEL,
            content=TOOL_ANSWER,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=8, total_tokens=28),
            finish_reason="stop",
        )

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        raise NotImplementedError
        yield  # pragma: no cover


class FakeRedis:
    """只实现 get / set 的最小缓存替身，记录读写次数。"""

    def __init__(self, cached: str | None = None) -> None:
        self.cached = cached
        self.get_calls: list[str] = []
        self.set_calls: list[tuple] = []

    async def get(self, key: str):
        self.get_calls.append(key)
        return self.cached

    async def set(self, key: str, value: str, ex: int | None = None):
        self.set_calls.append((key, value, ex))
        self.cached = value
        return True


class PlainProvider(BaseLLMProvider):
    """普通回答，永远不调工具。"""

    def __init__(self, content: str = "普通回答") -> None:
        self.provider_name = LLMProviderName.GLM
        self.default_model = MODEL
        self.content = content
        self.requests: list[LLMRequest] = []

    async def chat(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)

        return LLMResponse(
            provider=self.provider_name,
            model=MODEL,
            content=self.content,
            usage=LLMUsage(prompt_tokens=3, completion_tokens=2, total_tokens=5),
            finish_reason="stop",
        )

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        raise NotImplementedError
        yield  # pragma: no cover


def test_should_use_tools_by_scenario_and_intent():
    ecommerce = build_request()

    assert should_use_tools(ecommerce, make_intent("query_order"), QUESTION) is True
    assert should_use_tools(ecommerce, make_intent("logistics"), QUESTION) is True
    assert should_use_tools(ecommerce, make_intent("refund"), QUESTION) is False
    assert should_use_tools(ecommerce, make_intent("product_question"), "多少钱") is False

    general = build_request(scenario="general_chat")
    assert should_use_tools(general, make_intent("query_order"), QUESTION) is False

    assert should_use_tools(build_request(scenario=None), make_intent("logistics"), QUESTION) is False


def test_should_use_tools_keyword_fallback_without_intent():
    ecommerce = build_request()

    assert should_use_tools(ecommerce, None, "我的快递到哪了") is True
    assert should_use_tools(ecommerce, None, "有订单号 10001 帮我看下") is True
    assert should_use_tools(ecommerce, None, "你们几点上班") is False


def test_order_question_routes_to_tool_calling():
    provider = ToolFlowProvider()
    add_message = AsyncMock()

    with (
        patch_intent("query_order"),
        patch.object(conversation_repository, "add_message", add_message),
        patch.object(chat_service.logger, "info") as log_info,
    ):
        result = asyncio.run(
            chat_with_ai(build_request(), db=DB, llm_provider=provider)
        )

    # 走了两次模型调用，且第一次带了 tools
    assert len(provider.requests) == 2
    tool_names = {
        tool["function"]["name"] for tool in provider.requests[0].tools or []
    }
    assert "query_order" in tool_names
    assert "search_knowledge_base" in tool_names
    assert provider.requests[1].tools is None

    # 第二次请求里带了 assistant tool_calls + role=tool 结果
    roles = [message.role.value for message in provider.requests[1].messages]
    assert roles[-2:] == ["assistant", "tool"]

    assert result.answer == TOOL_ANSWER
    # 两轮 token 合并
    assert result.usage.prompt_tokens == 10
    assert result.usage.completion_tokens == 8
    assert result.usage.total_tokens == 43

    # 落库顺序：user -> tool -> assistant
    saved_roles = [call.kwargs["role"] for call in add_message.await_args_list]
    assert saved_roles == ["user", "tool", "assistant"]

    tool_message = add_message.await_args_list[1].kwargs
    tool_content = json.loads(tool_message["content"])
    assert tool_message["conversation_id"] == SESSION_ID
    assert tool_content["tool_call_id"] == "call_10001"
    assert tool_content["tool_name"] == "query_order"
    assert tool_content["result"]["success"] is True
    assert tool_content["result"]["data"]["order_id"] == "10001"

    assistant_message = add_message.await_args_list[2].kwargs
    assert assistant_message["content"] == TOOL_ANSWER
    assert assistant_message["status"] == MessageStatus.COMPLETED.value

    # tool_calls 只进日志
    log_messages = [call.args[0] for call in log_info.call_args_list]
    tool_call_logs = [m for m in log_messages if "chat_tool_calls" in m]
    assert len(tool_call_logs) == 1
    assert "query_order" in tool_call_logs[0]
    assert '"order_id":"10001"' in tool_call_logs[0] or '"order_id": "10001"' in tool_call_logs[0]

    for call in add_message.await_args_list:
        assert "tool_calls" not in call.kwargs


def test_logistics_question_routes_to_tool_calling():
    provider = ToolFlowProvider()

    with (
        patch_intent("logistics"),
        patch.object(conversation_repository, "add_message", AsyncMock()),
    ):
        result = asyncio.run(
            chat_with_ai(build_request("SF10001 到哪了"), db=DB, llm_provider=provider)
        )

    assert len(provider.requests) == 2
    assert result.answer == TOOL_ANSWER


def test_plain_question_uses_normal_chat():
    provider = PlainProvider("普通 LLM 回答：你好呀")

    with (
        patch_intent("product_question"),
        patch.object(conversation_repository, "add_message", AsyncMock()) as add_message,
    ):
        result = asyncio.run(
            chat_with_ai(build_request("这个手表防水吗"), db=DB, llm_provider=provider)
        )

    assert len(provider.requests) == 1
    assert provider.requests[0].tools is None
    assert result.answer == "普通 LLM 回答：你好呀"

    saved_roles = [call.kwargs["role"] for call in add_message.await_args_list]
    assert saved_roles == ["user", "assistant"]


def test_other_scenario_never_uses_tools():
    provider = PlainProvider("通用助手回答")

    with (
        patch_intent("query_order"),
        patch.object(conversation_repository, "add_message", AsyncMock()),
    ):
        result = asyncio.run(
            chat_with_ai(
                build_request(scenario="general_chat"),
                db=DB,
                llm_provider=provider,
            )
        )

    assert len(provider.requests) == 1
    assert provider.requests[0].tools is None
    assert result.answer == "通用助手回答"


def test_tool_route_without_tool_calls_saves_plain_messages():
    """场景和意图都命中，但模型自己决定不调工具时，按普通对话落库。"""

    provider = PlainProvider("这个订单不需要查询工具")

    with (
        patch_intent("query_order"),
        patch.object(conversation_repository, "add_message", AsyncMock()) as add_message,
        patch.object(chat_service.logger, "info") as log_info,
    ):
        result = asyncio.run(
            chat_with_ai(build_request(), db=DB, llm_provider=provider)
        )

    assert len(provider.requests) == 1
    assert result.answer == "这个订单不需要查询工具"

    saved_roles = [call.kwargs["role"] for call in add_message.await_args_list]
    assert saved_roles == ["user", "assistant"]

    log_messages = [call.args[0] for call in log_info.call_args_list]
    assert any("chat_tool_calls" in m and "count=0" in m for m in log_messages)


def test_tool_scenario_skips_cache_read():
    """电商订单问题即使有缓存，也必须走工具拿实时状态。"""

    provider = ToolFlowProvider()
    redis = FakeRedis(cached="旧缓存：您的订单还没发货")

    with (
        patch_intent("query_order"),
        patch.object(conversation_repository, "add_message", AsyncMock()),
    ):
        result = asyncio.run(
            chat_with_ai(build_request(), db=DB, redis=redis, llm_provider=provider)
        )

    assert redis.get_calls == [], "工具场景不应该读缓存"
    assert redis.set_calls == [], "工具答案不进缓存"
    assert len(provider.requests) == 2
    assert result.answer == TOOL_ANSWER


def test_cache_hit_still_saves_messages():
    """非工具场景命中缓存时，也要把这一轮问答落库，并使用统一 ChatResponse。"""

    provider = PlainProvider("不应该被调用")
    redis = FakeRedis(cached="缓存里的标准回答")
    add_message = AsyncMock()

    with (
        patch_intent("product_question"),
        patch.object(conversation_repository, "add_message", add_message),
    ):
        result = asyncio.run(
            chat_with_ai(
                build_request("这个手表防水吗"),
                db=DB,
                redis=redis,
                llm_provider=provider,
            )
        )

    assert provider.requests == [], "命中缓存不应该再调模型"
    assert result.answer == "缓存里的标准回答"
    assert result.message_id.startswith("m_")
    assert result.trace_id.startswith("trace_")
    assert result.session_id == SESSION_ID
    assert result.latency_ms >= 0
    assert result.usage.total_tokens == 0

    saved_roles = [call.kwargs["role"] for call in add_message.await_args_list]
    assert saved_roles == ["user", "assistant"]
    assert add_message.await_args_list[1].kwargs["content"] == "缓存里的标准回答"


def test_cache_miss_writes_cache_and_db():
    provider = PlainProvider("新生成的回答")
    redis = FakeRedis(cached=None)
    add_message = AsyncMock()

    with (
        patch_intent("product_question"),
        patch.object(conversation_repository, "add_message", add_message),
    ):
        result = asyncio.run(
            chat_with_ai(
                build_request("这个手表防水吗"),
                db=DB,
                redis=redis,
                llm_provider=provider,
            )
        )

    assert len(provider.requests) == 1
    assert result.answer == "新生成的回答"
    assert len(redis.set_calls) == 1
    assert redis.set_calls[0][1] == "新生成的回答"

    saved_roles = [call.kwargs["role"] for call in add_message.await_args_list]
    assert saved_roles == ["user", "assistant"]


def main():
    tests = [
        value
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]

    for test in tests:
        test()
        print(f"PASS  {test.__name__}")

    print(f"\n{len(tests)} passed")


if __name__ == "__main__":
    main()
