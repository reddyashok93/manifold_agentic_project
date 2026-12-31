SELECT case_id,outcome,event_id,source_thread,created_at,expires_at
FROM app.episodes ORDER BY created_at DESC LIMIT 5;
