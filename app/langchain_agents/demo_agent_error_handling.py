import asyncio

from app.langchain_agents.service import langchain_agent_service


async def main():
    try:
        result = await langchain_agent_service.run_ecommerce_agent(
            user_question="我的订单号是 unknown_999 请查收",
            provider="glm",
            model_name="glm-5.3-flash",
        )
        print(result.message)
    except Exception as exc:
        print("Agent 执行失败：")
        print(repr(exc))


if __name__ == "__main__":
    asyncio.run(main())
