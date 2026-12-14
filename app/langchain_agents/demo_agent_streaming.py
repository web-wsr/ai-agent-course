from app.langchain_agents.factory import build_ecommerce_agent


def main():
    agent = build_ecommerce_agent(
        provider="glm",
        model_name="glm-5.3-flash",
    )

    for chunk in agent.stream(
        {"messages": [{"role": "user", "content": "帮我查一下订单 10001 到哪了？"}]},
        stream_mode="updates",
    ):
        print("chunk:")
        print(chunk)
        print("=" * 80)


if __name__ == "__main__":
    main()
