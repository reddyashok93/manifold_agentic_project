import os

from langchain_openai import ChatOpenAI
from langchain_core.tools import tool
from langchain_core.messages import SystemMessage

from langgraph.graph import StateGraph, MessagesState, START
from langgraph.prebuilt import ToolNode, tools_condition
from dotenv import load_dotenv

load_dotenv()

#step --1 define a tool
@tool
def estimate_refund(amount: int) -> str:
    """ calculate an illustrative refund processing estimate, """

    fee = round(amount * 0.02, 2)
    net = round(amount - fee, 2)

    return(
        f"original amount: INR {amount}"
        f"illustrative processing fee: INR {fee}"
        f"net amount: INR {net}"

    )
# step --2 create model and bind tools
model = ChatOpenAI(model = "gpt-4o-mini", temperature = 0)
tools = [estimate_refund]
model_with_tools = model.bind_tools(tools)

# step --3 Define the assistant node
def assistant(state: MessagesState):
    print("node: assistant")

    response = model_with_tools.invoke(
        [
            SystemMessage(
                content =(
                    "you are a refund assistant."
                    "use the estimate_refund tool whenever"
                    "the user ask for refund estimate"
                    "explain that the fee is hypothetical"
                )
            )
        ] + state["messages"]
    )

    return {"messages": [response]}

# step 4: Build the graph
builder = StateGraph(MessagesState)

builder.add_node("assistant", assistant)
builder.add_node("tools", ToolNode(tools))

builder.add_edge(START, "assistant")
builder.add_conditional_edges(
    "assistant", tools_condition
)

builder.add_edge("tools", "assistant")

graph = builder.compile()

# step --5 Execute

result = graph.invoke({
    "messages": [
        {
            "role": "user",
            "content": (
                "use the estimate tool for INR 2400"
                "and explain the calculation."
            )
        }
    ]
})

for message in result["messages"]:
    message.pretty_print()