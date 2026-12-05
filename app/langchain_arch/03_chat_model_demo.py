from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings


def create_chat_model() -> ChatOpenAI:
    if not settings.auto_api_key:
        raise RuntimeError("请先在 .env 中配置 AUTO_API_KEY")

    return ChatOpenAI(
        model="auto",
        api_key=settings.auto_api_key,
        base_url=settings.auto_base_url,
        temperature=0.7,
    )


def main():
    model = create_chat_model()

    messages = [
        SystemMessage(content="你是一个专业的 AI Agent 课程助教。"),
        HumanMessage(content="请用三句话解释：LangChain 的价值"),
    ]

    response = model.invoke(messages)

    print("response type:", type(response))
    print("response message type:", response.type)
    print("content:")
    print(response.content)
    print("metadata:")
    print(response.response_metadata)


if __name__ == "__main__":
    main()
