from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage


load_dotenv()


llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0)

# messages types--- 4 types--- user, assistant, system, tool
#1. system message--- system message is a message that is used to set the context for the conversation.
#2. user message--- user message is a message that is used to send a message to the model.
#3. assistant message--- assistant message is a message that is used to send a message from the model.
#4. tool message--- tool message is a message that is used to send a message to the tool.

#1. system message
system_message = SystemMessage(content = "You are a helpful assistant that can answer questions about the weather.")

#2. user message
user_message = HumanMessage(content = "What is the weather in Tokyo?")



messages = [system_message, user_message]

result = llm.invoke(messages)
print(result.content)

print(result)
#3. assistant message