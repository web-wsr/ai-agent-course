from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

from app.core.config import settings


def create_model():
    return ChatOpenAI(
        model="auto",
        api_key=settings.auto_api_key,
        base_url=settings.auto_base_url,
        temperature=0.7,
    )


def main():
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", "你是一个专业 AI Agent 课程助教。"),
            ("human", "请用一句话解释：{topic}"),
        ]
    )

    model = create_model()

    parser = StrOutputParser()

    chain = prompt | model | parser

    result = chain.invoke(
        {
            "topic": "LangChain 的价值",
        }
    )

    print("result type:", type(result))
    print("result:", result)


if __name__ == "__main__":
    main()
