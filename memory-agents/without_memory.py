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

#build the graph
builder = StateGraph(MessagesState)
builder.add_node("chatbot", chatbot)
builder.add_edge(START, "chatbot")
builder.add_edge("chatbot", END)

graph = builder.compile()



#invoke the graph
result = graph.invoke({"messages": "Hi My name is Nachiketh"})
print(result)

result = graph.invoke({"messages": "What is my name?"})
print(result)

