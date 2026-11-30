import json
from enum import Enum
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator


class LLMToolCall(BaseModel):
    """
    LLM 工具调用
    """

    id: str = Field(..., description="工具调用 ID")
    name: str = Field(..., description="工具名称")
    arguments: dict[str, Any] = Field(default_factory=dict, description="工具参数")
    raw_arguments: str = Field(
        default="",
        description="模型返回的原始参数字符串，回传模型时优先使用",
    )

    @model_validator(mode="after")
    def fill_raw_arguments(self) -> Self:
        # 手工构造的 tool_call 没有原始字符串时，用解析后的参数序列化兜底，
        # 避免回传时参数被丢成 "{}"
        if not self.raw_arguments:
            self.raw_arguments = json.dumps(
                self.arguments, ensure_ascii=False, separators=(",", ":")
            )

        return self


class LLMToolResultMessage(BaseModel):
    """
    LLM 工具结果消息
    """

    tool_call_id: str = Field(..., description="工具调用 ID")
    name: str = Field(..., description="工具名称")
    content: str = Field(..., description="工具执行结果 JSON 字符串")


class LLMProviderName(str, Enum):
    OPENAI = "openai"
    DEEPSEEK = "deepseek"
    QWEN = "qwen"
    GLM = "glm"


class LLMRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class LLMMessage(BaseModel):
    role: LLMRole = Field(..., description="LLM 消息角色")
    content: str = Field(..., description="LLM 消息内容")
    tool_call_id: str | None = Field(
        default=None, description="tool message 对应的 tool_call_id"
    )
    tool_calls: list[LLMToolCall] = Field(
        default_factory=list, description="assistant 消息请求调用的工具"
    )

    @model_validator(mode="after")
    def validate_content(self) -> Self:
        if not self.content and not (self.role == LLMRole.ASSISTANT and self.tool_calls):
            raise ValueError("只有包含工具调用的助手消息可以没有正文")
        return self


class LLMRequest(BaseModel):
    """
    LLM 请求
    """

    model: str = Field(..., description="LLM 模型名称")
    messages: list[LLMMessage] = Field(..., min_length=1, description="消息列表")
    temperature: float = Field(default=0.7, ge=0, le=2, description="温度")
    max_tokens: int | None = Field(default=None, ge=1, description="最大输出token")
    stream: bool = Field(default=False, description="是否流式输出")
    response_format: dict | None = Field(
        default=None,
        description="模型结构化输出格式约束",
    )
    tools: list[dict] | None = Field(
        default=None,
        description="可用工具列表",
    )
    tool_choice: str | dict | None = Field(
        default=None,
        description="工具调用策略：none / auto / required / 指定工具",
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="扩展信息")


class LLMUsage(BaseModel):
    """
    LLM 使用情况
    """

    prompt_tokens: int = Field(default=0, ge=0, description="输入 token")
    completion_tokens: int = Field(default=0, ge=0, description="输出 token")
    total_tokens: int = Field(default=0, ge=0, description="总 token")


class LLMResponse(BaseModel):
    """
    LLM 响应
    """

    provider: LLMProviderName = Field(..., description="LLM 提供商")
    model: str = Field(..., description="模型名称")
    content: str = Field(..., description="模型输出内容")
    usage: LLMUsage = Field(default_factory=LLMUsage, description="Token 用量 ")
    tool_calls: list[LLMToolCall] = Field(
        default_factory=list,
        description="模型请求调用的工具",
    )
    finish_reason: str | None = Field(
        default=None,
        description="结束原因",
    )
    raw_response: dict[str, Any] = Field(default_factory=dict, description="原始响应")


class LLMStreamChunk(BaseModel):
    """
    LLM 流式响应
    """

    provider: LLMProviderName = Field(..., description="LLM 提供商")
    model: str = Field(..., description="模型名称")
    content: str = Field(default="", description="模型输出内容")
    finish_reason: str | None = Field(default=None, description="模型结束原因")
    usage: LLMUsage | None = Field(default=None, description="Token用量")
    raw_chunk: dict[str, Any] = Field(default_factory=dict, description="原始 chunk")
