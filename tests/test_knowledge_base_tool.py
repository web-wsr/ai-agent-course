"""公司知识库检索工具的离线测试。

覆盖：
1. SearchKnowledgeBaseArgs 参数校验（query 必填、top_k 边界）；
2. SearchKnowledgeBaseResult 结构；
3. search_knowledge_base mock 检索确实命中「年假」文档；
4. 工具已注册且能开成 OpenAI tools schema；
5. 「公司年假有几天？」走完整 tool calling 流程时，模型选择调用 search_knowledge_base。

不联网、不落库。

运行：
    PYTHONPATH=. uv run python tests/test_knowledge_base_tool.py
"""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
from app.tools.executor import tool_executor
from app.tools.knowledge import search_knowledge_base
from app.tools.registry import tool_registry
from app.tools.schemas import (
    SearchKnowledgeBaseArgs,
    SearchKnowledgeBaseResult,
)

MODEL = "glm-5.3-flash"
QUESTION = "公司年假有几天？"
CALL_ID = "call_kb"
USER = CurrentUser(user_id="u_test", username="tester", role=UserRole.USER)


class FakeLLMProvider(BaseLLMProvider):
    """模拟模型：第一次选择 search_knowledge_base，第二次给出基于检索结果的答复。"""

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
                        name="search_knowledge_base",
                        arguments={"query": QUESTION, "top_k": 3},
                        raw_arguments='{"query":"公司年假有几天？","top_k":3}',
                    )
                ],
                finish_reason="tool_calls",
            )

        return LLMResponse(
            provider=self.provider_name,
            model=MODEL,
            content="入职满 1 年 5 天，满 3 年 10 天，满 5 年 15 天。",
            finish_reason="stop",
        )

    async def stream_chat(
        self, request: LLMRequest
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        raise NotImplementedError
        yield  # pragma: no cover


def _expect_value_error(factory) -> None:
    try:
        factory()
    except ValueError:
        return

    raise AssertionError("参数校验应该失败，但通过了")


def test_args_requires_query():
    _expect_value_error(lambda: SearchKnowledgeBaseArgs())
    _expect_value_error(lambda: SearchKnowledgeBaseArgs(query=""))
    _expect_value_error(lambda: SearchKnowledgeBaseArgs(query="年假", top_k=0))
    _expect_value_error(lambda: SearchKnowledgeBaseArgs(query="年假", top_k=11))


def test_args_defaults():
    args = SearchKnowledgeBaseArgs(query="年假")

    assert args.knowledge_base_id == "kb_company"
    assert args.top_k == 3


def test_search_annual_leave_question():
    result = asyncio.run(search_knowledge_base(query=QUESTION))

    assert isinstance(result, SearchKnowledgeBaseResult)
    assert result.query == QUESTION
    assert result.knowledge_base_id == "kb_company"
    assert result.total == 1
    assert result.total == len(result.results)

    top_hit = result.results[0]
    assert top_hit.document_id == "doc_hr_001"
    assert top_hit.title == "员工年假制度"
    assert "5 天带薪年假" in top_hit.content
    assert top_hit.score > 0


def test_search_unknown_question_returns_empty():
    result = asyncio.run(search_knowledge_base(query="食堂几点开门"))

    assert result.results == []
    assert result.total == 0


def test_search_unknown_knowledge_base_returns_empty():
    result = asyncio.run(
        search_knowledge_base(query="年假", knowledge_base_id="kb_not_exist")
    )

    assert result.results == []
    assert result.total == 0


def test_top_k_limits_results():
    query = "年假 病假 报销"

    single = asyncio.run(search_knowledge_base(query=query, top_k=1))
    multi = asyncio.run(search_knowledge_base(query=query, top_k=3))

    assert len(single.results) == 1
    assert single.total == 1
    assert len(multi.results) == 3
    # 截断后仍按相关度倒序
    assert multi.results[0].score >= multi.results[-1].score


def test_tool_registered():
    tool = tool_registry.get("search_knowledge_base")

    assert tool.args_schema is SearchKnowledgeBaseArgs
    assert tool.result_schema is SearchKnowledgeBaseResult
    assert tool.enabled is True
    assert tool.required_roles == [], "知识库检索对所有登录角色开放"

    openai_tool = tool.to_openai_tool()
    assert openai_tool["type"] == "function"
    assert openai_tool["function"]["name"] == "search_knowledge_base"
    assert openai_tool["function"]["parameters"]["required"] == ["query"]
    assert "年假" in openai_tool["function"]["description"]


def test_executor_runs_knowledge_tool():
    result = asyncio.run(
        tool_executor.execute(
            tool_name="search_knowledge_base",
            arguments={"query": QUESTION},
            current_user=USER,
        )
    )

    assert isinstance(result, SearchKnowledgeBaseResult)
    assert result.results[0].document_id == "doc_hr_001"


def test_llm_calls_knowledge_tool_for_annual_leave_question():
    provider = FakeLLMProvider()

    result = asyncio.run(
        tool_calling_service.run_with_tools(
            user_question=QUESTION,
            model=MODEL,
            llm_provider=provider,
            current_user=USER,
        )
    )

    assert len(provider.requests) == 2
    # 第一次请求就应该把 search_knowledge_base 摆在模型面前
    tool_names = {
        tool["function"]["name"] for tool in provider.requests[0].tools or []
    }
    assert "search_knowledge_base" in tool_names

    assert result["tool_calls"][0]["name"] == "search_knowledge_base"

    assert result["tool_results"][0]["tool_call_id"] == CALL_ID
    assert result["tool_results"][0]["result"]["success"] is True
    assert result["tool_results"][0]["result"]["data"]["results"][0][
        "document_id"
    ] == "doc_hr_001"

    tool_messages = [
        m for m in provider.requests[1].messages if m.role == LLMRole.TOOL
    ]
    assert len(tool_messages) == 1

    tool_payload = json.loads(tool_messages[0].content)
    assert tool_payload["success"] is True
    assert "5 天带薪年假" in tool_payload["data"]["results"][0]["content"]

    assert result["answer"] == "入职满 1 年 5 天，满 3 年 10 天，满 5 年 15 天。"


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
