from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage


load_dotenv()
from langchain.tools import tool
from pydantic import BaseModel, Field


class AddInput(BaseModel):
    a: int = Field(description = " the first number to add")
    b: int = Field(descrption = " the second number to add")

@tool                      # normal tool to call a function
def add(a: int, b: int) -> int:
    """add two numbers together
    
    Args: 
        a: the first number to add
        b: the second number to add
    """
    return a + b


#print(add.invoke(input = {"a":1, "b":2}))  #input as dictionary



@tool(args_schema = AddInput)
def sub_with_schema(a: int, b: int) -> int:
    """ add two number while input schema is defined

    args: 
        a: the first number to add
        b: the second number to add
    returns: 
        the subtraction of the two numbers 
    """

    return a - b


#print(add_with_schema.invoke(input = {"a": 1, "b": 5} ))


llm = ChatOpenAI( model = "gpt-4o-mini", temperature = 0.3).bind_tools([add, sub_with_schema])

result = llm.invoke("what is addition of 2 and 3")

print(result)





