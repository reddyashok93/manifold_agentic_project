from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate


load_dotenv()


llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0)

template = ChatPromptTemplate.from_messages([
    ("system", "you are a helpful assistant that can answer questions about the weather."),
    ("human", "question: {question}"),
])


prompt = template.invoke({"question": "what is the weather in tokyo?"})

print(prompt)

result = llm.invoke(prompt)

print(result.content)