from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.graph import StateGraph, MessagesState, START, END
from langchain_openai import ChatOpenAI
from langchain_anthropic import ChatAnthropic
from IPython.display import Image, display
from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
load_dotenv()

llm_anthropic = ChatAnthropic(model="claude-sonnet-5-5")
#llm = ChatOpenAI(model="gpt-4.1-mini")
checkpointer = InMemorySaver()

def chatbot(state: MessagesState) -> MessagesState:
    print("Messages Received by the chatbot")

    for message in state["messages"]:
        print(message.type, message.content)
    
    #response = llm.invoke(state["messages"])
    response = llm_anthropic.invoke(state["messages"])
    return {"messages": [response]}

history = []

#build the graph
builder = StateGraph(MessagesState) # What information to store in the state
builder.add_node("chatbot", chatbot)
builder.add_edge(START, "chatbot")
builder.add_edge("chatbot", END)

graph = builder.compile(checkpointer=checkpointer) # How to store the state
display(Image(graph.get_graph().draw_mermaid_png()))

config = {"configurable": {"thread_id": "conversation-1"}} # which conversation we are talking about

state = graph.get_state(config=config)
print("******************State******************")
print(state)
print("******************State******************")

#invoke the graph
result = graph.invoke({"messages": HumanMessage(content="Hi, My Name is Nachiketh, and I prefer Python?")}, config=config)
print(result["messages"][-1].content[1]["text"])

state = graph.get_state(config=config)
print("******************State after first message******************")
print(state)
print("******************State after first message******************")

result = graph.invoke({"messages": HumanMessage(content="What is my name?")}, config=config)
print(result["messages"][-1])

state = graph.get_state(config=config)
print("******************State after second message******************")
print(state)
print("******************State after second message******************")


config = {"configurable": {"thread_id": "conversation-2"}} # which conversation we are talking about

state = graph.get_state(config=config)
print("******************State******************")
print(state)
print("******************State******************")

#invoke the graph
result = graph.invoke({"messages": HumanMessage(content="Hi, My Name is Sam, and I prefer Java?")}, config=config)
print(result["messages"][-1].content[1]["text"])

state = graph.get_state(config=config)
print("******************State after first message******************")
print(state)
print("******************State after first message******************")

result = graph.invoke({"messages": HumanMessage(content="What is my name?")}, config=config)
print(result["messages"][-1])

state = graph.get_state(config=config)
print("******************State after second message******************")
print(state)
print("******************State after second message******************")

config = {"configurable": {"thread_id": "conversation-1"}}
result = graph.invoke({"messages": HumanMessage(content="What is my name?")}, config=config)
print(result["messages"][-1])