import asyncio

from app.schemas.user import CurrentUser, UserRole
from app.tools.executor import tool_executor

USER = CurrentUser(user_id="u_demo", username="demo", role=UserRole.USER)


async def main():
    result = await tool_executor.execute(
        tool_name="query_order",
        arguments={
            "order_id": "10001",
        },
        current_user=USER,
    )

    print(result.model_dump())

    result = await tool_executor.execute(
        tool_name="query_logistics",
        arguments={
            "tracking_no": "SF10001",
        },
        current_user=USER,
    )

    print(result.model_dump())


if __name__ == "__main__":
    asyncio.run(main())
