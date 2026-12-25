from pydantic import BaseModel, Field
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv

load_dotenv()

class AnswerWithReason(BaseModel):
    answer: str = Field(description = "the answer to the question")
    justification: str = Field(description = "the justification for the answer")


llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0.3).with_structured_output(AnswerWithReason)

result = llm.invoke("what is the product of 10 and 6")

print(result)



from typing import TypedDict

class AnswerWithReason(TypedDict):  #generally used to define the structure or schema of the data
    answer: str
    reasoning: str


llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0.3).with_structured_output(AnswerWithReason)

result = llm.invoke("what is the product of 10 and 5")


print(result)