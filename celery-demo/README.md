```

celery -A celery_config:celery_app worker \
  --loglevel=INFO \
  --pool=solo \ 
  --concurrency=3

```

On macOS (and Python 3.14), the default prefork pool uses spawn and breaks task execution with
`ValueError: not enough values to unpack (expected 3, got 0)`. Use `--pool=solo` (or `threads`) for local demos.
