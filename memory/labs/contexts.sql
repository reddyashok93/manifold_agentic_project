-- Selection metadata, not complete customer prompts.
SELECT thread_id,manifest->>'input_estimate' AS input_estimate,
       manifest->>'prompt_version' AS prompt_version,
       manifest->'included' AS included,manifest->'omitted' AS omitted
FROM app.context_runs ORDER BY created_at DESC LIMIT 1;
