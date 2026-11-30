"""tool calling 消息回传的离线测试。

覆盖四件事：
1. LLMMessage 支持 tool_calls 字段（assistant 可空正文，其他角色不行）；
2. Provider 解析第一次 assistant message 时保留原始 tool_calls（含原始参数字符串）；
3. 第二次调用模型时，assistant tool_calls message 原样回到 messages 里；
4. 紧随其后追加 role=tool 的工具结果，tool_call_id 与调用一一对应。

不联网、不落库：第一次/第二次模型响应都由假 provider 返回，
工具走 registry 里的 query_order 本地 mock 数据。

运行：
    uv run python tests/test_tool_calling_message.py
"""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator, Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.llm.base import BaseLLMProvider
from app.llm.providers.openai_compatible import OpenAICompatibleProvider
from app.llm.schemas import (
    LLMMessage,
    LLMProviderName,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMStreamChunk,
    LLMToolCall,
)
from app.schemas.user import CurrentUser, UserRole
from app.services.tool_calling_service import tool_calling_service

MODEL = "glm-5.3-flash"
CALL_ID = "call_xxx"
RAW_ARGUMENTS = '{"order_id":"10001"}'
FINAL_ANSWER = "您的订单 10001 已发货，顺丰单号 SF10001。"
USER = CurrentUser(user_id="u_test", username="tester", role=UserRole.USER)

# 模型第一次返回的原始 assistant message（OpenAI/GLM 兼容格式）
FIRST_ASSISTANT_MESSAGE = {
    "role": "assistant",
    "content": "",
    "tool_calls": [
        {
            "id": CALL_ID,
            "type": "function",
            "function": {
                "name": "query_order",
                "arguments": RAW_ARGUMENTS,
            },
        }
    ],
}


class DummyProvider(OpenAICompatibleProvider):
    """只用来跑 _build_payload / _parse_chat_response，不发请求。"""

    provider_name: LLMProviderName = LLMProviderName.GLM

    def __init__(self) -> None:
        super().__init__(
            api_key="test-key",
            base_url="http://127.0.0.1:1",
            defalt_model=MODEL,
        )


class FakeLLMProvider(BaseLLMProvider):
    """第一次返回 tool_calls，第二次返回最终答复，并记录每次请求。"""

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
                        id=CALL_ID,
                        name="query_order",
                        arguments={"order_id": "10001"},
                        raw_arguments=RAW_ARGUMENTS,
                    )
                ],
                finish_reason="tool_calls",
            )

        return LLMResponse(
            provider=self.provider_name,
            model=MODEL,
            content=FINAL_ANSWER,
            finish_reason="stop",
        )

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        raise NotImplementedError
        yield  # pragma: no cover


def run_service() -> tuple[dict, FakeLLMProvider]:
    provider = FakeLLMProvider()

    result = asyncio.run(
        tool_calling_service.run_with_tools(
            user_question="帮我查一下订单 10001 到哪了？",
            model=MODEL,
            llm_provider=provider,
            current_user=USER,
        )
    )

    return result, provider


def test_llm_message_accepts_tool_calls_with_empty_content():
    message = LLMMessage(
        role=LLMRole.ASSISTANT,
        content="",
        tool_calls=[
            LLMToolCall(
                id=CALL_ID,
                name="query_order",
                arguments={"order_id": "10001"},
                raw_arguments=RAW_ARGUMENTS,
            )
        ],
    )

    assert message.content == ""
    assert message.tool_calls[0].id == CALL_ID
    assert message.tool_calls[0].name == "query_order"
    assert message.tool_calls[0].arguments == {"order_id": "10001"}
    assert message.tool_calls[0].raw_arguments == RAW_ARGUMENTS


def test_llm_message_rejects_empty_content_without_tool_calls():
    def _expect_value_error(factory: Callable[[], LLMMessage]) -> None:
        try:
            factory()
        except ValueError:
            return

        raise AssertionError("空正文的非工具调用消息应该校验失败")

    _expect_value_error(lambda: LLMMessage(role=LLMRole.ASSISTANT, content=""))
    _expect_value_error(lambda: LLMMessage(role=LLMRole.USER, content=""))


def test_parse_chat_response_keeps_raw_tool_calls():
    raw_response = {
        "model": MODEL,
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": FIRST_ASSISTANT_MESSAGE,
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }

    response = DummyProvider()._parse_chat_response(raw_response)

    assert response.content == ""
    assert response.finish_reason == "tool_calls"
    assert len(response.tool_calls) == 1

    tool_call = response.tool_calls[0]
    assert tool_call.id == CALL_ID
    assert tool_call.name == "query_order"
    assert tool_call.arguments == {"order_id": "10001"}
    # 原始参数字符串必须保留，不能只留下 dict
    assert tool_call.raw_arguments == RAW_ARGUMENTS
    # 原始响应也留着，便于排查
    assert response.raw_response["choices"][0]["message"]["tool_calls"] == (
        FIRST_ASSISTANT_MESSAGE["tool_calls"]
    )


def test_second_request_reuses_assistant_tool_calls_message():
    result, provider = run_service()

    assert len(provider.requests) == 2, "有工具调用时应该请求两次模型"

    second_messages = provider.requests[1].messages
    assistant_messages = [
        message
        for message in second_messages
        if message.role == LLMRole.ASSISTANT and message.tool_calls
    ]

    assert len(assistant_messages) == 1

    assistant = assistant_messages[0]
    assert assistant.content == ""
    assert assistant.tool_calls[0].id == CALL_ID
    assert assistant.tool_calls[0].raw_arguments == RAW_ARGUMENTS

    # 序列化后必须与目标格式完全一致
    payload_message = DummyProvider()._build_message(assistant)
    assert payload_message == FIRST_ASSISTANT_MESSAGE

    assert result["answer"] == FINAL_ANSWER


def test_second_request_appends_tool_result_messages():
    result, provider = run_service()

    second_messages = provider.requests[1].messages
    tool_messages = [m for m in second_messages if m.role == LLMRole.TOOL]

    assert len(tool_messages) == 1

    tool_message = tool_messages[0]
    assert tool_message.tool_call_id == CALL_ID
    assert tool_message.tool_calls == []

    tool_content = json.loads(tool_message.content)
    assert tool_content["success"] is True
    assert tool_content["data"]["order_id"] == "10001"
    assert tool_content["data"]["status"] == "shipped"

    payload_message = DummyProvider()._build_message(tool_message)
    assert payload_message["role"] == "tool"
    assert payload_message["tool_call_id"] == CALL_ID
    assert json.loads(payload_message["content"])["data"]["tracking_no"] == "SF10001"

    assert result["tool_results"][0]["tool_call_id"] == CALL_ID


def test_tool_calls_message_keeps_order_after_assistant():
    _, provider = run_service()

    roles = [message.role.value for message in provider.requests[1].messages]

    assert roles[-2:] == ["assistant", "tool"], "tool 结果必须紧跟 assistant tool_calls"


def test_build_message_falls_back_to_parsed_arguments():
    message = LLMMessage(
        role=LLMRole.ASSISTANT,
        content="",
        tool_calls=[
            LLMToolCall(id=CALL_ID, name="query_order", arguments={"order_id": "10001"})
        ],
    )

    payload = DummyProvider()._build_message(message)

    assert payload["tool_calls"][0]["function"]["arguments"] == RAW_ARGUMENTS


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
