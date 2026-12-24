from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class Simplestate(TypedDict):
    user_question: str
    answer: str


def answer_node(state: Simplestate) -> dict:
    quesertion = state["user_question"]

    return {"answer": f"你问的是：{quesertion}。这是一个langgraph的第一个回答"}


def build_graph():
    graph = StateGraph(Simplestate)

    graph.add_node("answer", answer_node)

    graph.add_edge(START, "answer")
    graph.add_edge("answer", END)

    return graph.compile()


def main():
    app = build_graph()

    result = app.invoke({"user_question": "为什么需要langgraph？", "answer": ""})

    print(result)


if __name__ == "__main__":
    main()
