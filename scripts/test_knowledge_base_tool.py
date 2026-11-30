"""真实模型验证：问「公司年假有几天？」时是否调用 search_knowledge_base。

运行：
    PYTHONPATH=. uv run python scripts/test_knowledge_base_tool.py
"""

import asyncio
import json

from app.llm.factory import LLMProviderFactory
from app.schemas.user import CurrentUser, UserRole
from app.services.tool_calling_service import tool_calling_service


async def main():
    provider = LLMProviderFactory.create("glm")

    result = await tool_calling_service.run_with_tools(
        user_question="公司年假有几天？",
        model="glm-5.3-flash",
        llm_provider=provider,
        current_user=CurrentUser(
            user_id="u_demo",
            username="demo",
            role=UserRole.USER,
        ),
    )

    called_tools = [tool_call["name"] for tool_call in result["tool_calls"]]
    print(f"调用的工具: {called_tools or '无'}")
    print(json.dumps(result, ensure_ascii=False, indent=4))


if __name__ == "__main__":
    asyncio.run(main())
