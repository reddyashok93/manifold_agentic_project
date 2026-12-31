CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE app.schema_migrations(version integer PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE app.threads(
 tenant_id text NOT NULL, subject_id text NOT NULL, thread_id uuid NOT NULL,
 case_id text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL DEFAULT now()+interval '7 days',
 PRIMARY KEY(tenant_id,subject_id,thread_id)
);
CREATE TABLE app.memory_items(
 tenant_id text NOT NULL, subject_id text NOT NULL, memory_key text NOT NULL CHECK(memory_key='response_style'),
 memory_id uuid NOT NULL, kind text NOT NULL CHECK(kind='semantic_preference'),
 value jsonb NOT NULL CHECK(jsonb_typeof(value)='object'),
 status text NOT NULL CHECK(status IN ('approved','deleted')), revision integer NOT NULL CHECK(revision>0),
 source_ref text NOT NULL, approved_by text NOT NULL, approved_at timestamptz NOT NULL,
 expires_at timestamptz NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK((status='deleted' AND value='{}'::jsonb) OR (status='approved' AND value ? 'style' AND value-'style'='{}'::jsonb AND value->>'style' IN ('concise','detailed'))),
 PRIMARY KEY(tenant_id,subject_id,memory_key), UNIQUE(memory_id)
);
CREATE INDEX memory_active ON app.memory_items(tenant_id,subject_id,status,expires_at);
CREATE TABLE app.memory_events(
 tenant_id text NOT NULL, subject_id text NOT NULL, event_id text NOT NULL,
 event_type text NOT NULL, memory_id uuid, revision integer, payload_digest text NOT NULL,
 recorded_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,subject_id,event_id)
);
CREATE TABLE app.memory_tombstones(
 tenant_id text NOT NULL, subject_id text NOT NULL, memory_key text NOT NULL,
 deleted_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,subject_id,memory_key)
);
CREATE TABLE app.episodes(
 tenant_id text NOT NULL, subject_id text NOT NULL, event_id text NOT NULL,
 source_thread uuid NOT NULL, case_id text NOT NULL, outcome text NOT NULL CHECK(outcome IN ('review_drafted','preference_approved')),
 created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL DEFAULT now()+interval '30 days',
 PRIMARY KEY(tenant_id,subject_id,event_id)
);
CREATE INDEX episodes_recent ON app.episodes(tenant_id,subject_id,created_at DESC);
CREATE TABLE app.knowledge(
 tenant_id text NOT NULL, doc_id text NOT NULL, version integer NOT NULL, access_group text NOT NULL,
 title text NOT NULL, body text NOT NULL, valid_from timestamptz NOT NULL DEFAULT now(), valid_until timestamptz,
 search tsvector GENERATED ALWAYS AS (to_tsvector('english',title||' '||body)) STORED,
 PRIMARY KEY(tenant_id,doc_id,version)
);
CREATE INDEX knowledge_search ON app.knowledge USING gin(search);
CREATE TABLE app.context_runs(
 tenant_id text NOT NULL, subject_id text NOT NULL, run_id uuid NOT NULL,
 thread_id uuid NOT NULL, manifest jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant_id,subject_id,run_id),
 FOREIGN KEY(tenant_id,subject_id,thread_id) REFERENCES app.threads(tenant_id,subject_id,thread_id)
);
CREATE TABLE app.memory_outbox(
 tenant_id text NOT NULL, subject_id text NOT NULL, job_id uuid NOT NULL,
 event_id text NOT NULL, candidate jsonb NOT NULL, approved_by text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','applied','conflict','failed')),
 attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
 created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(tenant_id,subject_id,job_id),
 UNIQUE(tenant_id,subject_id,event_id)
);
CREATE INDEX outbox_pending ON app.memory_outbox(tenant_id,subject_id,created_at) WHERE status='pending';
-- Normal application queries fail closed if a trusted transaction scope was not set.
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['threads','memory_items','memory_events','memory_tombstones','context_runs','memory_outbox','episodes'] LOOP
  EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY scoped ON app.%I USING (tenant_id=current_setting(''app.tenant'',true) AND subject_id=current_setting(''app.subject'',true)) WITH CHECK (tenant_id=current_setting(''app.tenant'',true) AND subject_id=current_setting(''app.subject'',true))',t);
 END LOOP;
END $$;
ALTER TABLE app.knowledge ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.knowledge FORCE ROW LEVEL SECURITY;
CREATE POLICY knowledge_scope ON app.knowledge USING (
 tenant_id=current_setting('app.tenant',true) AND
 access_group=ANY(string_to_array(current_setting('app.groups',true),','))
);
GRANT USAGE ON SCHEMA app TO memory_app;
GRANT SELECT,INSERT,UPDATE,DELETE ON app.threads,app.memory_items,app.memory_events,app.memory_tombstones,app.context_runs,app.memory_outbox,app.episodes TO memory_app;
GRANT SELECT ON app.knowledge TO memory_app;
