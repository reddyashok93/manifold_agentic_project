from langchain_openai import ChatOpenAI
from dotenv import load_dotenv


load_dotenv()


llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0)

result = llm.invoke("what is the capital of India?")

print(result.content)

print( "#" * 100)

print(result)