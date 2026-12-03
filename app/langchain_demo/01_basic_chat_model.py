from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.core.config import settings


def create_glm_chat_model():
    if not settings.glm_api_key:
        raise RuntimeError("请配置 GLM_API_KEY")

    return ChatOpenAI(
        model="glm-5.3-flash",
        api_key=settings.glm_api_key,
        base_url=settings.glm_base_url,
        temperature=0.7,
    )


def run_basic_chat():
    model = create_glm_chat_model()

    response = model.invoke("请用一句话解释什么是 LangChain。")

    print("response type:", type(response))
    print("content:")
    print(response.content)


def run_chat_with_system_prompt():
    model = create_glm_chat_model()

    messages = [
        SystemMessage(content="你是一个 helpful 的助手。"),
        HumanMessage(content="请用一句话解释什么是 LangChain。"),
    ]

    response = model.invoke(messages)

    print("response type:", type(response))
    print("content:")
    print(response.content)


if __name__ == "__main__":
    run_basic_chat()
    run_chat_with_system_prompt()
