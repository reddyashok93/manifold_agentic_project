import time
from celery_config import celery_app

@celery_app.task(bind=True)
def generate_report(self, topic):

    stages = ["Researching", "Analyzing", "Generating Report"]

    for index, stage in enumerate(stages):
        self.update_state(
            state="PROGRESS",
            meta={
                "stage": stage,
                "progress": int(index/3*100)
            }
        )
        print(f"{stage}:{topic}")
        time.sleep(5)
    
    return {
        "topic": topic,
        "report": f"Report generated successfully for topic: {topic}",
        "progress": 100
    }

# generate_report("Agentic AI") # execute the task immediately

# generate_report.delay("Agentic AI") # publish the task to the queue