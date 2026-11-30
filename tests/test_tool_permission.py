"""工具角色权限的离线测试。

覆盖：
1. ToolDefinition.required_roles 默认不限制角色；
2. 注册表里 query_order / query_logistics 只允许 admin、user；
3. ToolExecutor.execute 按 current_user.role 拦截，无权限抛 ToolExecutionError；
4. 无权限时业务函数不会被执行，错误码是 permission_denied；
5. ToolCallingService 把无权限结果按 role=tool 回给模型。

不联网、不落库。

运行：
    PYTHONPATH=. uv run python tests/test_tool_permission.py
"""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import BaseModel, Field

from app.llm.base import BaseLLMProvider
from app.llm.schemas import (
    LLMProviderName,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMStreamChunk,
    LLMToolCall,
)
from app.schemas.user import CurrentUser, UserRole
from app.services.tool_calling_service import tool_calling_service
from app.tools.base import ToolDefinition
from app.tools.executor import ToolExecutionError, tool_executor
from app.tools.registry import tool_registry
from app.tools.schemas import QueryOrderResult

MODEL = "glm-5.3-flash"
CALL_ID = "call_perm"
DENIED_MESSAGE = "无权限执行该工具"

ADMIN = CurrentUser(user_id="u_admin", username="admin", role=UserRole.ADMIN)
USER = CurrentUser(user_id="u_user", username="user", role=UserRole.USER)
GUEST = CurrentUser(user_id="u_guest", username="guest", role=UserRole.GUEST)


class SpyArgs(BaseModel):
    value: str = Field(default="x")


class SpyResult(BaseModel):
    value: str


def _make_spy_tool(required_roles: list[UserRole]) -> tuple[ToolDefinition, list[str]]:
    calls: list[str] = []

    def spy(value: str = "x") -> SpyResult:
        calls.append(value)
        return SpyResult(value=value)

    tool = ToolDefinition(
        name="spy_tool",
        description="测试用工具",
        args_schema=SpyArgs,
        result_schema=SpyResult,
        func=spy,
        required_roles=required_roles,
    )

    return tool, calls


def _with_tool(tool: ToolDefinition, fn):
    tool_registry.register(tool)

    try:
        return fn()
    finally:
        tool_registry._tools.pop(tool.name, None)


def _expect_execution_error(
    tool_name: str,
    arguments: dict,
    current_user: CurrentUser,
) -> ToolExecutionError:
    try:
        asyncio.run(
            tool_executor.execute(
                tool_name=tool_name,
                arguments=arguments,
                current_user=current_user,
            )
        )
    except ToolExecutionError as exc:
        return exc

    raise AssertionError(f"期望 ToolExecutionError，实际执行成功：{tool_name}")


class FakeLLMProvider(BaseLLMProvider):
    """只请求一次工具，第二次返回最终答复。"""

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
                        raw_arguments='{"order_id":"10001"}',
                    )
                ],
                finish_reason="tool_calls",
            )

        return LLMResponse(
            provider=self.provider_name,
            model=MODEL,
            content="抱歉，当前账号无权查询该订单，请联系人工客服。",
            finish_reason="stop",
        )

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        raise NotImplementedError
        yield  # pragma: no cover


def test_required_roles_default_is_unrestricted():
    tool, _ = _make_spy_tool([])

    assert tool.required_roles == []
    assert tool.allows_role(UserRole.GUEST) is True
    assert tool.allows_role(UserRole.USER) is True


def test_registered_tools_declare_required_roles():
    query_order_tool = tool_registry.get("query_order")
    transfer_human_tool = tool_registry.get("transfer_human")

    assert query_order_tool.required_roles == [UserRole.ADMIN, UserRole.USER]
    assert query_order_tool.allows_role(UserRole.USER) is True
    assert query_order_tool.allows_role(UserRole.GUEST) is False
    # 未声明 required_roles 的工具对登录用户全放开
    assert transfer_human_tool.required_roles == []
    assert transfer_human_tool.allows_role(UserRole.GUEST) is True


def test_executor_allows_user_and_admin():
    for current_user in (USER, ADMIN):
        result = asyncio.run(
            tool_executor.execute(
                tool_name="query_order",
                arguments={"order_id": "10001"},
                current_user=current_user,
            )
        )

        assert isinstance(result, QueryOrderResult)
        assert result.order_id == "10001"
        assert result.status == "shipped"


def test_executor_denies_guest_role():
    exc = _expect_execution_error("query_order", {"order_id": "10001"}, GUEST)

    assert exc.message == DENIED_MESSAGE
    assert exc.code == "permission_denied"
    assert exc.tool_name == "query_order"
    assert "guest" in exc.detail
    assert "admin" in exc.detail and "user" in exc.detail


def test_denied_tool_function_is_not_called():
    tool, calls = _make_spy_tool([UserRole.ADMIN])

    def scenario():
        exc = _expect_execution_error("spy_tool", {"value": "y"}, GUEST)

        assert exc.code == "permission_denied"
        assert calls == [], "无权限时不应该真正执行工具函数"

        result = asyncio.run(
            tool_executor.execute(
                tool_name="spy_tool",
                arguments={"value": "y"},
                current_user=ADMIN,
            )
        )

        assert result.value == "y"
        assert calls == ["y"]

    _with_tool(tool, scenario)


def test_permission_check_runs_before_confirm():
    tool, calls = _make_spy_tool([UserRole.ADMIN])
    tool.require_confirm = True

    def scenario():
        exc = _expect_execution_error("spy_tool", {"value": "z"}, GUEST)

        assert exc.code == "permission_denied", "应优先报无权限，而不是待确认"
        assert calls == []

        confirm_exc = _expect_execution_error("spy_tool", {"value": "z"}, ADMIN)

        assert confirm_exc.code == "confirm_required"
        assert calls == []

    _with_tool(tool, scenario)


def test_service_reports_permission_error_back_to_model():
    provider = FakeLLMProvider()

    result = asyncio.run(
        tool_calling_service.run_with_tools(
            user_question="帮我查一下订单 10001 到哪了？",
            model=MODEL,
            llm_provider=provider,
            current_user=GUEST,
        )
    )

    tool_result = result["tool_results"][0]["result"]
    assert tool_result["success"] is False
    assert tool_result["error_code"] == "permission_denied"
    assert tool_result["error"] == DENIED_MESSAGE

    # 第二次请求里 role=tool 的消息要在，模型才知道工具被拒了
    tool_messages = [
        m for m in provider.requests[1].messages if m.role == LLMRole.TOOL
    ]
    assert len(tool_messages) == 1

    payload = json.loads(tool_messages[0].content)
    assert payload["error_code"] == "permission_denied"
    assert tool_messages[0].tool_call_id == CALL_ID
    assert result["answer"].startswith("抱歉")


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
