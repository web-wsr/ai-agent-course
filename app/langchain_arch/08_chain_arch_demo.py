from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI

from app.core.config import settings


def create_model():
    return ChatOpenAI(
        model="auto",
        api_key=settings.auto_api_key,
        base_url=settings.auto_base_url,
        temperature=0.7,
    )


def add_prefix(text: str) -> str:
    return f"【LangChain 架构解释】\n{text}"


def main():
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "你是一个专业 AI Agent 课程助教。"),
            ("human", "请用三句话解释：{topic}"),
        ]
    )

    model = create_model()
    parser = StrOutputParser()
    prefix = RunnableLambda(add_prefix)

    chain = prompt | model | parser | prefix

    result = chain.invoke(
        {
            "topic": "Runnable 为什么是 LangChain 的核心",
        }
    )

    print(result)


if __name__ == "__main__":
    main()
