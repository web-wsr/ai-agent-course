from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = Field(default="AI Agent Course API")
    app_env: str = Field(default="development")
    app_version: str = Field(default="0.1.0")
    api_v1_prefix: str = Field(default="/api/v1")
    debug: bool = Field(default=True)

    app_api_key: str = Field(default="dev-api-key-123")

    default_llm_provider: str = Field(default="deepseek")
    default_model: str = Field(default="deepseek-chat")
    supported_models: str = Field(default="deepseek-chat, qwen-plus, gpt-4o-mini")
    llm_timeout_seconds: int = Field(default=60)
    structured_output_max_retries: int = Field(default=1)  # 结构化输出修复重试次数
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/ai_agent_course"
    )

    redis_url: str = Field(default="redis://:redis123@localhost:6379/0")
    redis_default_ttl_seconds: int = Field(default=300)  # 缓存时间
    rate_limit_window_seconds: int = Field(default=60)  # 限流窗口
    rate_limit_max_requests: int = Field(default=20)  # 限流次数

    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")

    deepseek_api_key: str = Field(default="")
    deepseek_base_url: str = Field(default="https://api.deepseek.com")

    dashscope_api_key: str = Field(default="")
    qwen_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1"
    )

    glm_api_key: str = Field(default="")
    glm_base_url: str = Field(default="https://open.bigmodel.cn/api/paas/v4")

    auto_api_key: str = Field(default="")
    auto_base_url: str = Field(default="https://tokenhub.tencentmaas.com/plan/v3")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def supported_model_list(self) -> list[str]:
        return [
            model.strip() for model in self.supported_models.split(",") if model.strip()
        ]


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
