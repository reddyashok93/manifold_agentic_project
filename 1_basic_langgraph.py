from typing import TypedDict
from langgraph.graph import StateGraph, START, END


# Step 1 - Define the state

class State(TypedDict):
    country: str
    question: str
    answer: str

# step 2 - Define the node

def prepare_question(state: State):
    print('Executing prepare_question node')
    return { "question": f"What is the capital of {state["country"]}?"}

def answer_question(state: State):
    print('Executing answer_question node')
    return {"answer": "Paris"}

# step 3 - Define the graph

builder = StateGraph(State)

builder.add_node('prepare_question', prepare_question)
builder.add_node('answer_question', answer_question)

# step 4 - connect the nodes

builder.add_edge(START, 'prepare_question')
builder.add_edge('prepare_question', 'answer_question')
builder.add_edge('answer_question', END)

# step 5 - compile the graph

graph = builder.compile()
#graph structure
print(graph.get_graph().print_ascii())
# step 6 - run the graph

result = graph.invoke({"country": "France"})
print(result)

# Modify the above graph, take the input as a city name and return its famous food.
# For Example: Mumbai - Vada Pav, Delhi - Chaat, Mysore - Mysore Pak