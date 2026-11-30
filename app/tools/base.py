# base.py
# = 工具基础模型

# schemas.py
# = 工具参数和结果 Schema

# ecommerce.py
# = 电商业务工具

# registry.py
# = 工具注册表

# executor.py
# = 工具执行器

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.user import UserRole

ToolCallable = Callable[..., Awaitable[BaseModel] | BaseModel]


class ToolDefinition(BaseModel):
    # 模型中包含 Pydantic 不认识的类型时
    model_config = ConfigDict(arbitrary_types_allowe=True)

    name: str = Field(..., description="工具名称")
    description: str = Field(..., description="工具描述")
    args_schema: type[BaseModel] = Field(
        ...,
        description="参数 Schema",
    )
    result_schema: type[BaseModel] = Field(
        ...,
        description="结果 Schema",
    )
    func: ToolCallable = Field(..., description="工具函数")
    enabled: bool = Field(default=True, description="是否启用")
    require_confirm: bool = Field(default=False, description="是否需要人工确认")
    required_roles: list[UserRole] = Field(
        default_factory=list,
        description="允许调用该工具的角色列表，空列表表示不限制角色",
    )

    def allows_role(self, role: UserRole) -> bool:
        """
        判断某个角色是否可以调用该工具
        """

        if not self.required_roles:
            return True

        return role in self.required_roles

    def to_openai_tool(self) -> dict:
        schema = self.args_schema.model_json_schema()

        schema.setdefault("additionalProperties", False)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }

    async def execute(self, arguments: dict[str, Any]) -> BaseModel:
        validated_args = self.args_schema.model_validate(arguments)

        if inspect.iscoroutinefunction(self.func):
            return await self.func(**validated_args.model_dump())

        result = self.func(**validated_args.model_dump())

        if inspect.isawaitable(result):
            return await result

        return result
