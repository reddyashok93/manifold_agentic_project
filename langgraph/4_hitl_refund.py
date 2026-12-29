import operator
from typing import TypedDict, Annotated
from langgraph.types import interrupt, Command
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import StateGraph, START, END
import uuid
import sqlite3



class RefundState(TypedDict):
    request_id: str
    amount: int
    reason: str
    decision: str
    status: str
    audit: Annotated[list[str], operator.add]


def validate_request(state: RefundState):
    print("Running Validation")

    if state["amount"] <= 0:
        return ValueError("Refund amount must be greater than 0")
    
    return {
        "audit": [f"Validation: amount {state['amount']} is valid"]
    }

def automatic_approval(state: RefundState):
    print("Running Automatic Approval")

    return {
        "decision": "approved",
        "audit": [f"Automatic Approval: amount {state['amount']} is approved"]
    }


def manager_review(state: RefundState):
    print("running manager review")
    human_response = interrupt({
         "question": "Do you approve this refund?",
        "request_id": state["request_id"],
        "amount": state["amount"],
        "reason": state["reason"],

    })
    return {
        "decision": "approved" if human_response["manager"] =="approved" else "rejected",
        "audit": [f"Manager Review: amount {state['amount']} , Approval is {human_response}"]
    }

def execute_refund(state: RefundState):
    print("Running Execute Refund")

    return {
        "status": "completed",
        "audit": [f"Execute Refund: amount {state['amount']} is executed"]
    }

def reject_refund(state: RefundState):
    print("Running Reject Refund")

    return {
        "status": "rejected",
        "audit": [f"Reject Refund: amount {state['amount']} is rejected"]
    }

def route_after_review(state: RefundState):
    print("Running Route After Review")

    if state["decision"] == "approved":
        return "execute_refund"
        
    return "reject_refund"

def choose_approval_path(state: RefundState):
    print("Running Choose Approval Path")

    if state["amount"] < 1000:
        return "automatic_approval"
        
    return "manager_review"

builder = StateGraph(RefundState)
builder.add_node("validate_request", validate_request)
builder.add_node("automatic_approval", automatic_approval)
builder.add_node("manager_review", manager_review)
builder.add_node("execute_refund", execute_refund)
builder.add_node("reject_refund", reject_refund)

builder.add_edge(START, "validate_request")
builder.add_conditional_edges("validate_request", choose_approval_path, {
    "automatic_approval": "automatic_approval",
    "manager_review": "manager_review",
})
builder.add_conditional_edges("manager_review", route_after_review, {
    "execute_refund": "execute_refund",
    "reject_refund": "reject_refund",
})
builder.add_edge("automatic_approval","execute_refund")
builder.add_edge("execute_refund", END)
builder.add_edge("reject_refund", END)

conn = sqlite3.connect("refund.db", check_same_thread = False)
memory = SqliteSaver(conn)


graph = builder.compile(checkpointer=memory)
print(graph.get_graph().print_ascii())


thread_id = str(uuid.uuid4())
config = {"configurable": {"thread_id": thread_id}}
print("Thread ID: ", thread_id)
refund_request = {
    "request_id": "r001",
    "amount": 2000,
    "reason": "Duplicate Payment",
    "audit": []
}

first_result = graph.invoke(refund_request, config=config)

print("Interrupt Details: ", first_result["__interrupt__"])

print("Snapshot: ", graph.get_state(config))

print(f"Saved state:", graph.get_state(config).values)
print(f"Next Node:", graph.get_state(config).next)
print("************************************************")


final_invoke = graph.invoke(Command(
    resume = {"manager":"approved"}
), config=config)
print("Final Result: ", final_invoke)
