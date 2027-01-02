from celery import Celery

celery_app = Celery(
    "research_service",
    broker="redis://localhost:6379/0", # "pyamqp://guest:guest@localhost: 5672//" for RabbitMQ
    backend="redis://localhost:6379/1",# :"dynamodb://@us-east-1" for AWS DynamoDB
    include=["tasks"],
)

celery_app.conf.update(
    task_track_started=True,
    result_expires=3600,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    # Prefork/billiard on macOS uses spawn; child workers then hit
    # ValueError: not enough values to unpack (expected 3, got 0).
    # Solo is the reliable local-demo pool on macOS / Python 3.14.
    worker_pool="solo",
)