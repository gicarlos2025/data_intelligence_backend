"""Sessões revogáveis, auditoria e provisionamento idempotente de tenants."""

from alembic import op

revision = "0003_sessions_audit"
down_revision = "0002_analysis_jobs"
branch_labels = None
depends_on = None

GUARD = "SET search_path = public, pg_temp"
FUNCTIONS = (
    "auth_provision(text, text, text, text)",
    "auth_create_session(uuid, uuid, uuid, bytea, bytea, integer)",
    "auth_resolve_session(bytea)",
    "auth_revoke_session(bytea, text)",
    "auth_audit(uuid, uuid, uuid, text, text, jsonb)",
)


def upgrade() -> None:
    statements = (
        """CREATE TABLE tenant_plans (
            tenant_id uuid PRIMARY KEY REFERENCES tenants(id),
            plan_id text NOT NULL DEFAULT 'basic' CHECK (plan_id IN ('basic', 'plus')),
            since timestamptz NOT NULL DEFAULT now()
        )""",
        """INSERT INTO tenant_plans (tenant_id) SELECT id FROM tenants ON CONFLICT DO NOTHING""",
        """CREATE TABLE auth_sessions (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL,
            tenant_id uuid NOT NULL,
            workspace_id uuid NOT NULL,
            token_hash bytea NOT NULL UNIQUE,
            csrf_hash bytea NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            revoked_reason text,
            FOREIGN KEY (tenant_id, user_id) REFERENCES tenant_memberships(tenant_id, user_id),
            FOREIGN KEY (tenant_id, workspace_id) REFERENCES workspaces(tenant_id, id),
            CHECK (expires_at > created_at),
            CHECK ((revoked_at IS NULL) = (revoked_reason IS NULL))
        )""",
        "CREATE INDEX ix_auth_sessions_user ON auth_sessions (user_id, expires_at)",
        """CREATE TABLE audit_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            tenant_id uuid,
            user_id uuid,
            session_id uuid,
            action text NOT NULL,
            outcome text NOT NULL CHECK (outcome IN ('success', 'failure')),
            detail jsonb NOT NULL DEFAULT '{}'::jsonb
        )""",
        "CREATE INDEX ix_audit_tenant_time ON audit_events (tenant_id, occurred_at)",
        "REVOKE ALL ON auth_sessions, audit_events FROM PUBLIC",
        "ALTER TABLE auth_sessions ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE tenant_plans ENABLE ROW LEVEL SECURITY",
        "GRANT SELECT ON tenant_plans TO di_api",
        """CREATE POLICY scope_tenant_plans ON tenant_plans FOR SELECT TO di_api
            USING (tenant_id = nullif(current_setting('di.tenant_id', true), '')::uuid)""",
        f"""CREATE FUNCTION auth_audit(p_tenant uuid, p_user uuid, p_session uuid,
                p_action text, p_outcome text, p_detail jsonb)
            RETURNS void LANGUAGE sql SECURITY DEFINER {GUARD} AS $$
            INSERT INTO audit_events (tenant_id, user_id, session_id, action, outcome, detail)
            VALUES (p_tenant, p_user, p_session, p_action, p_outcome, coalesce(p_detail, '{{}}'))
            $$""",
        f"""CREATE FUNCTION auth_provision(p_issuer text, p_subject text, p_email text, p_name text)
            RETURNS TABLE (user_id uuid, tenant_id uuid, workspace_id uuid)
            LANGUAGE plpgsql SECURITY DEFINER {GUARD} AS $$
            DECLARE
                v_user uuid; v_tenant uuid; v_workspace uuid; v_role uuid;
            BEGIN
                IF coalesce(p_issuer, '') = '' OR coalesce(p_subject, '') = '' THEN
                    RAISE EXCEPTION 'identity_required';
                END IF;
                PERFORM pg_advisory_xact_lock(hashtextextended(p_issuer || E'\\n' || p_subject, 0));
                SELECT e.user_id INTO v_user FROM external_identities e
                    WHERE e.issuer = p_issuer AND e.subject = p_subject;
                IF v_user IS NULL THEN
                    v_user := gen_random_uuid();
                    v_tenant := gen_random_uuid();
                    v_workspace := gen_random_uuid();
                    INSERT INTO roles (id, code) VALUES (gen_random_uuid(), 'owner')
                        ON CONFLICT (code) DO NOTHING;
                    SELECT id INTO v_role FROM roles WHERE code = 'owner';
                    INSERT INTO users (id, name, email) VALUES (v_user, p_name, p_email);
                    INSERT INTO tenants (id, name) VALUES (v_tenant, p_name);
                    INSERT INTO workspaces (id, tenant_id, name)
                        VALUES (v_workspace, v_tenant, p_name);
                    INSERT INTO tenant_memberships (tenant_id, user_id, role_id)
                        VALUES (v_tenant, v_user, v_role);
                    INSERT INTO tenant_plans (tenant_id) VALUES (v_tenant);
                    INSERT INTO external_identities (id, user_id, issuer, subject)
                        VALUES (gen_random_uuid(), v_user, p_issuer, p_subject);
                END IF;
                SELECT m.tenant_id, w.id INTO v_tenant, v_workspace
                    FROM tenant_memberships m JOIN workspaces w ON w.tenant_id = m.tenant_id
                    WHERE m.user_id = v_user ORDER BY w.id LIMIT 1;
                INSERT INTO tenant_plans (tenant_id) VALUES (v_tenant) ON CONFLICT DO NOTHING;
                RETURN QUERY SELECT v_user, v_tenant, v_workspace;
            END $$""",
        f"""CREATE FUNCTION auth_create_session(p_user uuid, p_tenant uuid, p_workspace uuid,
                p_token bytea, p_csrf bytea, p_ttl integer)
            RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER {GUARD} AS $$
            DECLARE v_id uuid := gen_random_uuid();
            BEGIN
                INSERT INTO auth_sessions (id, user_id, tenant_id, workspace_id, token_hash,
                    csrf_hash, expires_at)
                VALUES (v_id, p_user, p_tenant, p_workspace, p_token, p_csrf,
                    now() + make_interval(secs => p_ttl));
                RETURN v_id;
            END $$""",
        f"""CREATE FUNCTION auth_resolve_session(p_token bytea)
            RETURNS TABLE (session_id uuid, user_id uuid, tenant_id uuid, workspace_id uuid,
                csrf_hash bytea)
            LANGUAGE sql STABLE SECURITY DEFINER {GUARD} AS $$
            SELECT s.id, s.user_id, s.tenant_id, s.workspace_id, s.csrf_hash
            FROM auth_sessions s
            WHERE s.token_hash = p_token AND s.revoked_at IS NULL AND s.expires_at > now()
            $$""",
        f"""CREATE FUNCTION auth_revoke_session(p_token bytea, p_reason text)
            RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER {GUARD} AS $$
            DECLARE v_count integer;
            BEGIN
                UPDATE auth_sessions SET revoked_at = now(), revoked_reason = p_reason
                    WHERE token_hash = p_token AND revoked_at IS NULL;
                GET DIAGNOSTICS v_count = ROW_COUNT;
                RETURN v_count > 0;
            END $$""",
    )
    for statement in statements:
        op.execute(statement)
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO di_api")


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
    for table in ("audit_events", "auth_sessions", "tenant_plans"):
        op.drop_table(table)
