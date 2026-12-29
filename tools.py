from langchain.tools import tool
from pydantic import BaseModel, Field
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, ToolMessage
from deepagents import create_deep_agent

load_dotenv()

class AddInput(BaseModel):
    a : int = Field(description= "first number -- integer")
    b : int = Field(description = "secon number -- integer")


@tool
def add(a :int, b : int) -> int:
    """ add two numbers together

    args:
        a: First number --integer
        b: Second number -- integer
    returns: 
        the sum of both the numbers
    """

    return a+b

print(add.invoke(input = {"a": 1, "b": 2}))
print("#########################################################################################################################")

@tool(args_schema = AddInput)
def add_with_schema( a: int, b: int) -> int:
    """ args:
        a: First number --integer
        b: Second number -- integer
    returns: 
        the sum of both the numbers
    """

    return a+b





@tool
def get_weather(city: str)-> str:
    """
    get the weather of the city
    Args: 
        city: the city to get the weather of
    returns: the weather of the city
    """
    return f"the weather of {city} is sunny"

llm = ChatOpenAI(model = "gpt-4o-mini", temperature = 0.3).bind_tools([add, get_weather])

messages = [HumanMessage (content = "what is 2 +3 and weather in Tokyo")]
result = llm.invoke(messages) #this call only decides which tool to use

print("#"*50)
print(result.content)
print("#" * 50)

messages.append(result) #by adding result as a tool message, next time when you invoke llm gonna answer using it as a input

tool_names = {"add" : add, "add_with_schema": add_with_schema, "get_weather": get_weather}
for call in result.tool_calls:
    print(f"tool call name: {call["name"]}")
    print(f"tool call arguments: {call["args"]}")
    tool_result = tool_names[call["name"]].invoke(call["args"])
    print(f"tool result: {tool_result}")
    messages.append(ToolMessage(content = tool_result, tool_call_id = call["id"]))


print("#" *100)
final_result = llm.invoke(messages)
print(f"final result is: {final_result}")

print("#" *100)
############## deep agent ##############
agent = create_deep_agent(
    model = "openai: gpt-6.1-sol",
    tools = [add, get_weather],
    system_prompt = "you are a helpful assistant"
)
print(agent.invoke(
    {"messages": [{"role": "user", "content": "what is 2+3, what is the weather in tokyo?"}]}
))

print("#" *100)

########## api tool calling############
@tool
def refund_charges(charge_id: str) ->str:
    """
    refund a charge
    Args: 
        charge_id : The ID of the charge to refund
    returns: 
        the result of the refund
    """
    client = StripeClient(os.getenv("STRIPE_API_KEY"))
    refund = client.v1.refunds.create({"charge": charge_id})
    return refund.status, refund.id