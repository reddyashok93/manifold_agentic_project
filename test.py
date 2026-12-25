from dotenv import dotenv_values
from langsmith import Client

key = dotenv_values(".env").get("LANGSMITH_API_KEY")
if not key:
    raise ValueError("LANGSMITH_API_KEY is missing from .env")

client = Client(api_key=key)
print("Projects:", [p.name for p in client.list_projects(limit=1)])