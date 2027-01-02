import time
import asyncio

from fastapi import FastAPI
from celery_config import celery_app
from tasks import generate_report
import uvicorn

app = FastAPI()


# 1. Synchronous service
@app.post("/sync")
def sync_service(topic: str):

    time.sleep(15)

    return {
        "topic": topic,
        "report": f"Research report for {topic}"
    }


# 2. Asynchronous service
@app.post("/async")
async def async_service(topic: str):

    await asyncio.sleep(15)

    return {
        "topic": topic,
        "report": f"Research report for {topic}"
    }


# 3. Celery-powered background service
@app.post("/jobs", status_code=202)
def submit_job(topic: str):

    task = generate_report.delay(topic)

    return {
        "task_id": task.id,
        "status": "ACCEPTED",
        "status_url": f"/jobs/{task.id}"
    }


# 4. Retrieve task status
@app.get("/jobs/{task_id}")
def get_job_status(task_id: str):

    task = celery_app.AsyncResult(task_id)
    state = task.state

    response = {
        "task_id": task_id,
        "status": state
    }

    if state == "PROGRESS":
        response["details"] = task.info

    elif state == "SUCCESS":
        response["result"] = task.result

    elif state == "FAILURE":
        response["error"] = "Task execution failed"

    return response


# 5. Health check
@app.get("/health")
async def health():
    return {"status": "healthy"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)