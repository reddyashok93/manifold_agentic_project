-- Deliberately omit a tenant WHERE clause: scoped RLS still applies.
SELECT tenant_id,subject_id,memory_key,value,status,revision,source_ref,
       approved_by,approved_at,expires_at
FROM app.memory_items
ORDER BY memory_key;
