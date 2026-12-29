from fastmcp import FastMCP
from fastmcp.prompts import Message
import json

mcp = FastMCP(" demo starts")

@mcp.tool
def add(a: int, b:int) -> int:
    """ad two numbers """
    return a + b



@mcp.tool
def estimate_refund(amount: int) -> str:
    """Calculate an illustrative refund processing estimate."""

    fee = round(amount * 0.02, 2)
    net = round(amount - fee, 2)

    return (
        f"Original amount: INR {amount}, "
        f"illustrative processing fee: INR {fee}, "
        f"net amount: INR {net}"
    )

# Basic dynamic resource returning a string
@mcp.resource("resource://greeting")
def get_greeting() -> str:
    """Provides a simple greeting message."""
    return "Hello from FastMCP Resources!"

# Resource returning JSON data
@mcp.resource("data://config")
def get_config() -> str:
    """Provides application configuration as JSON."""
    return json.dumps({
        "theme": "dark",
        "version": "1.2.0",
        "features": ["tools", "resources"],
    })

# Basic prompt returning a string (converted to user message automatically)
@mcp.prompt
def ask_about_topic(topic: str) -> str:
    """Generates a user message asking for an explanation of a topic."""
    return f"Can you please explain the concept of '{topic}'?"

# Prompt returning multiple messages
@mcp.prompt
def generate_code_request(language: str, task_description: str) -> list[Message]:
    """Generates a conversation for code generation."""
    return [
        Message(f"Write a {language} function that performs the following task: {task_description}"),
        Message("I'll help you write that function.", role="assistant"),
    ]


if __name__ == "__main__":
    mcp.run()

