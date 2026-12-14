import asyncio
import json

from app.langchain_tools.service import langchain_tool_calling_service


async def main():
    result = await langchain_tool_calling_service.run_ecommerce_customer_service(
        user_question="帮我查一下订单 10001 到哪了？",
        provider="glm",
        model_name="glm-5.3-flash",
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
