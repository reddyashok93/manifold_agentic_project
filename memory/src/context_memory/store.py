import uuid

from psycopg.types.json import Jsonb

from .contracts import AccessDenied, Candidate, Conflict, Forgotten, fingerprint
from .db import scoped


class MemoryRepository:
    def __init__(self, settings, principal):
        self.settings, self.principal = settings, principal

    def _lock(self, conn):
        p = self.principal
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
            (f"memory:{p.tenant}:{p.subject}:response_style",),
        )

    def _require_write(self):
        if not self.principal.can_write:
            raise AccessDenied("Current actor cannot approve or write memory")

    def current_revision(self):
        with scoped(self.settings, self.principal) as c:
            row = c.execute(
                "SELECT revision FROM app.memory_items WHERE memory_key='response_style'"
            ).fetchone()
            return row["revision"] if row else 0

    def recall(self):
        with scoped(self.settings, self.principal) as c:
            return c.execute(
                """
                SELECT memory_id::text, memory_key, value, revision, source_ref, expires_at
                FROM app.memory_items
                WHERE status = 'approved' AND expires_at > now()
                ORDER BY memory_key
                """
            ).fetchall()

    def _put(self, c, candidate, event_id, approved_by=None):
        self._require_write()
        self._lock(c)
        p = self.principal
        digest = fingerprint(candidate.model_dump())
        existing = c.execute(
            "SELECT memory_id::text,revision,payload_digest FROM app.memory_events WHERE event_id=%s",
            (event_id,),
        ).fetchone()
        if existing:
            if existing["payload_digest"] != digest:
                raise Conflict("Event identity reused with changed candidate")
            return {
                "memory_id": existing["memory_id"],
                "revision": existing["revision"],
                "replayed": True,
            }
        if c.execute(
            "SELECT 1 FROM app.memory_tombstones WHERE memory_key=%s", (candidate.key,)
        ).fetchone():
            raise Forgotten(
                "Subject requested deletion; old writers may not repopulate this key"
            )
        current = c.execute(
            "SELECT revision FROM app.memory_items WHERE memory_key=%s FOR UPDATE",
            (candidate.key,),
        ).fetchone()
        revision = current["revision"] if current else 0
        if revision != candidate.expected_revision:
            raise Conflict(
                f"Expected revision {candidate.expected_revision}; found {revision}"
            )
        memory_id = str(uuid.uuid4())
        row = c.execute(
            """
            INSERT INTO app.memory_items (
                tenant_id, subject_id, memory_key, memory_id, kind, value, status,
                revision, source_ref, approved_by, approved_at, expires_at
            )
            VALUES (%s, %s, %s, %s, 'semantic_preference', %s, 'approved',
                    %s, %s, %s, now(), now() + make_interval(days => %s))
            ON CONFLICT (tenant_id, subject_id, memory_key) DO UPDATE SET
                value = excluded.value,
                status = 'approved',
                revision = excluded.revision,
                source_ref = excluded.source_ref,
                approved_by = excluded.approved_by,
                approved_at = now(),
                expires_at = excluded.expires_at,
                updated_at = now()
            RETURNING memory_id::text, revision
            """,
            (
                p.tenant,
                p.subject,
                candidate.key,
                memory_id,
                Jsonb(candidate.value.model_dump()),
                revision + 1,
                candidate.source_ref,
                approved_by or p.actor,
                candidate.ttl_days,
            ),
        ).fetchone()
        c.execute(
            """
            INSERT INTO app.memory_events (
                tenant_id, subject_id, event_id, event_type, memory_id, revision, payload_digest
            )
            VALUES (%s, %s, %s, 'approved_write', %s, %s, %s)
            """,
            (p.tenant, p.subject, event_id, row["memory_id"], row["revision"], digest),
        )
        return {**row, "replayed": False}

    def put(self, candidate: Candidate, event_id: str):
        with scoped(self.settings, self.principal) as c:
            return self._put(c, candidate, event_id)

    def retrieve(self, query="duplicate renewal"):
        with scoped(self.settings, self.principal) as c:
            return c.execute(
                """SELECT doc_id,version,title,body FROM app.knowledge
                WHERE valid_from<=now() AND (valid_until IS NULL OR valid_until>now())
                AND search @@ plainto_tsquery('english',%s)
                ORDER BY ts_rank(search,plainto_tsquery('english',%s)) DESC,doc_id,version DESC LIMIT 2""",
                (query, query),
            ).fetchall()

    def snapshot(self):
        with scoped(self.settings, self.principal, repeatable=True) as c:
            memory = c.execute(
                "SELECT memory_id::text,memory_key,value,revision,source_ref,expires_at FROM app.memory_items WHERE status='approved' AND expires_at>now() ORDER BY memory_key"
            ).fetchall()
            docs = c.execute(
                "SELECT doc_id,version,title,body FROM app.knowledge WHERE valid_from<=now() AND (valid_until IS NULL OR valid_until>now()) AND search @@ plainto_tsquery('english','duplicate renewal') ORDER BY doc_id,version DESC LIMIT 2"
            ).fetchall()
            episodes = c.execute(
                "SELECT event_id,case_id,outcome FROM app.episodes WHERE expires_at>now() ORDER BY created_at DESC LIMIT 2"
            ).fetchall()
            return {"memory": memory, "knowledge": docs, "episodes": episodes}

    def record_episode(self, thread_id, turn, case_id="SF-1042"):
        p = self.principal
        with scoped(self.settings, p) as c:
            c.execute(
                "INSERT INTO app.episodes(tenant_id,subject_id,event_id,source_thread,case_id,outcome) VALUES(%s,%s,%s,%s,%s,'review_drafted') ON CONFLICT DO NOTHING",
                (p.tenant, p.subject, f"draft:{thread_id}:{turn}", thread_id, case_id),
            )

    def episodes(self):
        with scoped(self.settings, self.principal) as c:
            return c.execute(
                "SELECT event_id,case_id,outcome FROM app.episodes WHERE expires_at>now() ORDER BY created_at DESC LIMIT 2"
            ).fetchall()

    def create_thread(self, thread_id, case_id="SF-1042"):
        p = self.principal
        with scoped(self.settings, p) as c:
            c.execute(
                "INSERT INTO app.threads(tenant_id,subject_id,thread_id,case_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                (p.tenant, p.subject, thread_id, case_id),
            )

    def authorize_thread(self, thread_id):
        with scoped(self.settings, self.principal) as c:
            if not c.execute(
                "SELECT 1 FROM app.threads WHERE thread_id=%s AND expires_at>now()",
                (thread_id,),
            ).fetchone():
                raise AccessDenied(
                    "Thread absent, expired, or outside current tenant/subject"
                )

    def record_context(self, thread_id, manifest):
        p = self.principal
        with scoped(self.settings, p) as c:
            c.execute(
                "INSERT INTO app.context_runs VALUES(%s,%s,%s,%s,%s,now())",
                (p.tenant, p.subject, str(uuid.uuid4()), thread_id, Jsonb(manifest)),
            )

    def enqueue(self, candidate, event_id):
        self._require_write()
        p = self.principal
        with scoped(self.settings, p) as c:
            self._lock(c)
            if c.execute(
                "SELECT 1 FROM app.memory_tombstones WHERE memory_key=%s",
                (candidate.key,),
            ).fetchone():
                raise Forgotten("Deletion barrier is active")
            existing = c.execute(
                "SELECT candidate,job_id::text,status FROM app.memory_outbox WHERE event_id=%s",
                (event_id,),
            ).fetchone()
            if existing:
                if existing["candidate"] != candidate.model_dump():
                    raise Conflict(
                        "Outbox event identity reused with changed candidate"
                    )
                return {"job_id": existing["job_id"], "status": existing["status"]}
            return c.execute(
                """INSERT INTO app.memory_outbox(tenant_id,subject_id,job_id,event_id,candidate,approved_by)
                VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,subject_id,event_id) DO UPDATE SET event_id=excluded.event_id
                RETURNING job_id::text,status""",
                (
                    p.tenant,
                    p.subject,
                    str(uuid.uuid4()),
                    event_id,
                    Jsonb(candidate.model_dump()),
                    p.actor,
                ),
            ).fetchone()

    def drain(self):
        self._require_write()
        with scoped(self.settings, self.principal) as c:
            self._lock(c)
            job = c.execute(
                "SELECT * FROM app.memory_outbox WHERE status='pending' AND attempts<3 ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1"
            ).fetchone()
            if not job:
                return {"status": "empty"}
            try:
                receipt = self._put(
                    c,
                    Candidate.model_validate(job["candidate"]),
                    job["event_id"],
                    approved_by=job["approved_by"],
                )
                status = "applied"
            except (Conflict, Forgotten):
                receipt = {}
                status = "conflict"
            c.execute(
                "UPDATE app.memory_outbox SET status=%s,attempts=attempts+1 WHERE job_id=%s",
                (status, job["job_id"]),
            )
            return {"status": status, **receipt}

    def expire_for_demo(self):
        self._require_write()
        with scoped(self.settings, self.principal) as c:
            c.execute(
                "UPDATE app.memory_items SET expires_at=now()-interval '1 second' WHERE status='approved'"
            )

    def forget(self):
        self._require_write()
        p = self.principal
        with scoped(self.settings, p) as c:
            self._lock(c)
            c.execute(
                "INSERT INTO app.memory_tombstones VALUES(%s,%s,'response_style',now()) ON CONFLICT DO NOTHING",
                (p.tenant, p.subject),
            )
            c.execute(
                "UPDATE app.memory_items SET value='{}',status='deleted',revision=revision+1,updated_at=now()"
            )
            c.execute(
                "UPDATE app.memory_outbox SET candidate='{}',status=CASE WHEN status='applied' THEN status ELSE 'failed' END"
            )
            c.execute("DELETE FROM app.episodes")
            return [
                str(r["thread_id"])
                for r in c.execute("SELECT thread_id FROM app.threads").fetchall()
            ]

    def delete_thread_records(self):
        with scoped(self.settings, self.principal) as c:
            c.execute("DELETE FROM app.context_runs")
            c.execute("DELETE FROM app.threads")
