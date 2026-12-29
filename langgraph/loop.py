import operator
from typing import TypedDict, Annotated
from langgraph.graph import START, END, StateGraph


class ReviewState(TypedDict):
    draft : str
    attempts: int
    history: Annotated[list[str], operator.add]

def write_draft(state: ReviewState):
    attempt = state.get("attempts", 0) + 1
    print(f"writing draft, attempt {attempt}")

    if attempt == 1:
        draft = "langgraph"
    else:
        draft = (
             "LangGraph orchestrates stateful AI workflows "
            "with nodes, edges, and checkpointing."
        )
    return {
        "draft": draft,
        "attempts": attempt,
        "history": [f"Draft attempt {attempt}"]

    }
def evaluate_draft(state: ReviewState):
    good = len(state["draft"].split()) >= 8
    return{"history": [f"Quality check passed: {good}"]}


def decide_next(state: ReviewState):
    if len(state["draft"].split()) >= 0:
        return "finish"
    if state["attempts"] >= 3:
        return "finish"
    return "retry"

builder = StateGraph(ReviewState)

builder.add_node("write", write_draft)
builder.add_node("evaluate", evaluate_draft)

builder.add_edge(START, "write")
builder.add_edge("write", "evaluate")

builder.add_conditional_edges(
    "evaluate",
    decide_next,
    {
        "retry": "write",
        "finish": END
    }
)

graph = builder.compile()

result = graph.invoke({
    "draft": "",
    "attempts": 0,
    "history": []
})


print("\nFinal draft:", result["draft"])
print("Attempts:", result["attempts"])
print("History:", result["history"])