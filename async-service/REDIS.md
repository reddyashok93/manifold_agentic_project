```bash

docker run -d --name celery-redis -p 6379:6379 redis

docker exec -it celery-redis redis-cli ping

docker exec -it celery-redis redis-cli

SET name "nachiketh"

GET name

RPUSH demo_queue "task 1"
RPUSH demo_queue "task 2"
RPUSH demo_queue "task 3"
LLEN demo_queue
LPOP demo_queue

```