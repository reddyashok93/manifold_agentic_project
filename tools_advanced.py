from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage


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

messages = [HumanMessage(content = "who is the prime minister of india")]
result = llm.invoke(messages)

print("********************************")
#print(result)
print("********************************")

messages.append(result)

print(f"Output for first message is {result}")

tool_names = {"add" : add, "subtraction": sub_with_schema}

for call in result.tool_calls:
    print(f"Tool call name: {call["name"]}")
    print(f"Tool call args: {call["args"]}")

    tool_result = tool_names[call["name"]].invoke(call["args"])
    print(f"Tool result: {tool_result}")
    messages.append(ToolMessage(content = tool_result, tool_call_id = call["id"]))

final_result = llm.invoke(messages)

print(f"Final result: {final_result}")
    






