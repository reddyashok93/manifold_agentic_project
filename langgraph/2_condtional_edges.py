from typing import TypedDict, Annotated
from langgraph.graph import StateGraph, START, END
import operator

class TicketState(TypedDict):
    text: str
    priority: str
    response: str
    log: Annotated[list[str], operator.add]


def classify_ticket(state: TicketState):
    text = state["text"].lower()

    if "urgent" in text:
        priority = "urgent"
    else:
        priority = "normal"
    return {"priority": priority,
    "log": [f"ticket classified as {priority}"]}

def normal_support(state: TicketState):

    return{"response": "thank you for contacting. we will get back to you shortly",
    "log": ["normal ticket provided"]}

def urgent_support(state: TicketState):

    return{"response": "ticket has been escalated to urgent support team",
    "log": ["ticket escalated to urgent support"]}

def choose_route(state: TicketState):
    if state["priority"] == "urgent":
        return "urgent"
    else:
        return "normal"


builder = StateGraph(TicketState)

builder.add_node("classify_ticket", classify_ticket)
builder.add_node("normal_support", normal_support)
builder.add_node("urgent_support", urgent_support)

builder.add_edge(START, "classify_ticket")
builder.add_conditional_edges("classify_ticket", choose_route,
{
    "urgent": "urgent_support",
    "normal": "normal_support"
})
builder.add_edge("normal_support", END)
builder.add_edge("urgent_support", END)

graph = builder.compile()
print(graph.get_graph().print_ascii())

result = graph.invoke({"text": "my computer is not working. it's urgent"})
print(result)