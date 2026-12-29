from typing import TypedDict
from langgraph.graph import StateGraph, START, END

#step 1--- define the state

class State(TypedDict):
    country: str
    question: str
    answer: str

def prepare_question(state: State):
    print("executing prepare_question node")
    return {"question": f"what is the capital of {state["country"]}"}

def answer_question(state: State):
    print("executing answer_question node")
    return {"answer": "paris"}

# step 3---- define the graph

builder = StateGraph(State)

builder.add_node('prepare_question', prepare_question)
builder.add_node('answer_question', answer_question)

# step 4 --- connect nodes

builder.add_edge(START, 'prepare_question')
builder.add_edge('prepare_question', 'answer_question')
builder.add_edge('answer_question', END)

# step 5 --- compile graph

graph = builder.compile()

print(graph.get_graph().print_ascii())

result = graph.invoke({"country": "france"})
print(result)