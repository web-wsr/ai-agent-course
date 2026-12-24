from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class ProfileState(TypedDict):
    user_name: str
    role: str
    intro: str


def file_role_node(state: ProfileState) -> dict:
    return {"role": "AI Agent"}


def generate_intro_node(state: ProfileState) -> dict:
    return {"intro": f"I am {state['user_name']}, a {state['role']}"}


def build_graph():
    graph = StateGraph(ProfileState)

    graph.add_node("file_role", file_role_node)
    graph.add_node("generate_intro", generate_intro_node)

    graph.add_edge(START, "file_role")
    graph.add_edge("file_role", "generate_intro")
    graph.add_edge("generate_intro", END)

    return graph.compile()


def main():
    app = build_graph()

    result = app.invoke(
        {
            "user_name": "xiang ui",
            "role": "",
            "intro": "",
        }
    )

    print(result)


if __name__ == "__main__":
    main()
