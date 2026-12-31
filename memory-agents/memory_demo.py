from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
from langgraph.graph import StateGraph, MessagesState, START, END
from langchain_openai import ChatOpenAI
from langchain_anthropic import ChatAnthropic
from IPython.display import Image, display
from dotenv import load_dotenv
load_dotenv()

llm_anthropic = ChatAnthropic(model="claude-sonnet-5-5")
#llm = ChatOpenAI(model="gpt-4.1-mini")


def chatbot(state: MessagesState) -> MessagesState:
    print("Messages Received by the chatbot")

    for message in state["messages"]:
        print(message.type, message.content)
    
    #response = llm.invoke(state["messages"])
    response = llm_anthropic.invoke(state["messages"])
    return {"messages": [response]}

history = []

#build the graph
builder = StateGraph(MessagesState)
builder.add_node("chatbot", chatbot)
builder.add_edge(START, "chatbot")
builder.add_edge("chatbot", END)

graph = builder.compile()

history.append(HumanMessage(content="Hi, My Name is Nachiketh, and I prefer Python?"))
#invoke the graph
result = graph.invoke({"messages": history})
print(result)

history.append(result["messages"][-1])

history.append(HumanMessage(content="What is my name?"))

result = graph.invoke({"messages": history})
print(result)
history.append(result["messages"][-1])

history.append(HumanMessage(content="What is my favorite language?"))
result = graph.invoke({"messages": history})
print(result)
history.append(result["messages"][-1])
