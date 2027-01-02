import time
from fastapi import FastAPI
import uvicorn
import asyncio

app = FastAPI()

@app.get("/sync")
def sync_service():
    time.sleep(5)
    return {"message": "Sync service completed"}

@app.get("/async")
async def async_service():
    await asyncio.sleep(5)
    return {"message": "Async service completed"}

@app.get("/bad-async")
async def bad_async_service():
    time.sleep(5)
    return {"message": "Bad async service completed"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)