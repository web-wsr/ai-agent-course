from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)


def main():
    messages = [
        SystemMessage(content="你是一个专业的 AI Agent 课程助教。"),
        HumanMessage(content="请解释一下：什么是 Prompt Engineering？"),
        AIMessage(
            content="Prompt Engineering 是一种设计和优化提示（prompt）以引导人工智能模型生成所需输出的技术。"
        ),
        ToolMessage(
            content='{"order_id":"10001","status":"已发货"}',
            tool_call_id="call_query_order_001",
        ),
    ]

    for message in messages:
        print("type:", message.type)
        print("content:", message.content)
        print("dict:", message.model_dump())
        print("=" * 80)


if __name__ == "__main__":
    main()
