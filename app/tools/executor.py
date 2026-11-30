from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.logging import get_logger
from app.schemas.user import CurrentUser
from app.tools.registry import tool_registry

logger = get_logger(__name__)


class ToolExecutionError(Exception):
    def __init__(
        self,
        message: str,
        tool_name: str,
        detail: str | None = None,
        code: str | None = None,
    ):
        self.message = message
        self.tool_name = tool_name
        self.detail = detail
        self.code = code

        super().__init__(message)


class ToolExecutor:
    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        current_user: CurrentUser,
    ) -> BaseModel:
        logger.info(f"tool_execute_start tool_name={tool_name}")

        try:
            tool = tool_registry.get(tool_name)

        except KeyError as exc:
            raise ToolExecutionError(
                message="工具不存在或未启用",
                tool_name=tool_name,
                detail=str(exc),
                code="tool_not_found",
            ) from exc

        if not tool.allows_role(current_user.role):
            logger.warning(
                f"tool_execute_forbidden tool_name={tool_name} "
                f"user_id={current_user.user_id} role={current_user.role.value}"
            )

            raise ToolExecutionError(
                message="无权限执行该工具",
                tool_name=tool_name,
                detail=(
                    f"当前角色 {current_user.role.value} 不在允许列表 "
                    f"{[role.value for role in tool.required_roles]} 中"
                ),
                code="permission_denied",
            )

        if tool.require_confirm:
            raise ToolExecutionError(
                message="该工具需要人工确认，不能自动执行",
                tool_name=tool_name,
                code="confirm_required",
            )

        try:
            result = await tool.execute(arguments)

        except ValidationError as exc:
            raise ToolExecutionError(
                message="工具参数校验失败",
                tool_name=tool_name,
                detail=str(exc),
                code="invalid_arguments",
            ) from exc

        except Exception as exc:
            logger.exception(f"tool_execute_failed tool_name={tool_name}")
            raise ToolExecutionError(
                message="工具执行失败",
                tool_name=tool_name,
                detail=repr(exc),
                code="execution_failed",
            ) from exc

        logger.info(f"tool_execute_success tool_name={tool_name}")

        return result


tool_executor = ToolExecutor()
