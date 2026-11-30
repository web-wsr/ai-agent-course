import asyncio
import json

from app.llm.factory import LLMProviderFactory
from app.schemas.user import CurrentUser, UserRole
from app.services.tool_calling_service import tool_calling_service


async def main():
    provider = LLMProviderFactory.create("glm")

    result = await tool_calling_service.run_with_tools(
        user_question="帮我查一下订单 10001 到哪了？",
        model="glm-5.3-flash",
        llm_provider=provider,
        current_user=CurrentUser(
            user_id="u_demo",
            username="demo",
            role=UserRole.USER,
        ),
    )

    print(json.dumps(result, ensure_ascii=False, indent=4))


if __name__ == "__main__":
    asyncio.run(main())
