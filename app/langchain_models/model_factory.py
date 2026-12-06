from langchain_openai import ChatOpenAI

from app.core.config import settings


class LangChainModelFactory:
    @staticmethod
    def create(
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        provider = provider or settings.default_llm_provider
        model = model or settings.default_model

        if provider == "deepseek":
            return LangChainModelFactory.create_deepseek(
                model=model,
                temperature=temperature,
                streaming=streaming,
            )

        if provider == "qwen":
            return LangChainModelFactory.create_qwen(
                model=model,
                temperature=temperature,
                streaming=streaming,
            )

        if provider == "auto":
            return LangChainModelFactory.create_auto(
                model=model,
                temperature=temperature,
                streaming=streaming,
            )

        if provider == "glm":
            return LangChainModelFactory.create_glm(
                model=model,
                temperature=temperature,
                streaming=streaming,
            )

        raise ValueError(f"不支持的 LangChain 模型供应商：{provider}")

    @staticmethod
    def create_deepseek(
        model: str = "deepseek-chat",
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        if not settings.deepseek_api_key:
            raise RuntimeError("请先配置 DEEPSEEK_API_KEY")

        return ChatOpenAI(
            model=model,
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            temperature=temperature,
            streaming=streaming,
        )

    @staticmethod
    def create_qwen(
        model: str = "qwen-plus",
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        if not settings.dashscope_api_key:
            raise RuntimeError("请先配置 DASHSCOPE_API_KEY")

        return ChatOpenAI(
            model=model,
            api_key=settings.dashscope_api_key,
            base_url=settings.qwen_base_url,
            temperature=temperature,
            streaming=streaming,
        )

    @staticmethod
    def create_auto(
        model: str = "auto",
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        if not settings.auto_api_key:
            raise RuntimeError("请先配置 AUTO_API_KEY")

        return ChatOpenAI(
            model=model,
            api_key=settings.auto_api_key,
            base_url=settings.auto_base_url,
            temperature=temperature,
            streaming=streaming,
        )

    @staticmethod
    def create_glm(
        model: str = "glm-5.3-flash",
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        if not settings.glm_api_key:
            raise RuntimeError("请先配置 GLM_API_KEY")

        return ChatOpenAI(
            model=model,
            api_key=settings.glm_api_key,
            base_url=settings.glm_base_url,
            temperature=temperature,
            streaming=streaming,
        )

    @staticmethod
    def create_openai(
        model: str = "gpt-4o-mini",
        temperature: float = 0.7,
        streaming: bool = False,
    ) -> ChatOpenAI:
        if not settings.openai_api_key:
            raise RuntimeError("请先配置 OPENAI_API_KEY")

        return ChatOpenAI(
            model=model,
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            temperature=temperature,
            streaming=streaming,
        )
