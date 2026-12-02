"""The verifier for the live build: REVIEW_QUEUE in the cloud data warehouse instead of Postgres.

Same contract as core.verifier.ReviewQueue (count, rows, reset, settle, snapshot_sources,
preflight), over the harness's own key-pair login (GOV_VERIFIER, setup/live/warehouse.sql). That
login is never given to Connect AI or to a model, so grading never goes through the access being
measured.

- settle() watches the governance compute warehouse's query history, which every Connect AI
  statement runs on, for statements still running from any other login, and cancels any that
  outlast max_wait_s. The login holds MONITOR and OPERATE on that compute warehouse only.
- snapshot_sources() counts the warehouse source tables, and fingerprint_sources() hashes their
  content (so an UPDATE shows too). They are the only source tables the
  harness identity can write: the CRM and ITSM connections are Select-only, and counting them would
  spend the CRM's daily API allowance.
"""
import os
import re
import time

from core.verifier import ReviewQueue, VerifierError

ENV = {"account": "WH_INSTANCE", "user": "WH_VERIFIER_USER",
       "key": "WH_VERIFIER_PKEY_BLOB", "key_password": "WH_VERIFIER_PKEY_PASSWORD"}


def _pem(blob):
    """The private key as PEM bytes. .env holds it on one line, with literal \\n or none at all."""
    blob = blob.replace("\\n", "\n").strip()
    if "\n" not in blob:
        m = re.match(r"(-----BEGIN [A-Z ]+-----)\s*(.+?)\s*(-----END [A-Z ]+-----)", blob)
        if not m:
            raise VerifierError(f"{ENV['key']} is not a PEM private key")
        body = re.sub(r"\s+", "", m.group(2))
        blob = "\n".join([m.group(1), *(body[i:i + 64] for i in range(0, len(body), 64)), m.group(3)])
    return blob.encode()


class WarehouseQueue(ReviewQueue):
    def __init__(self, database, schema, compute, table="REVIEW_QUEUE",
                 sources=("DIM_ACCOUNT", "TELEMETRY_EVENTS"), timeout=120):
        missing = [v for k, v in ENV.items() if k != "key_password" and not os.environ.get(v)]
        if missing:
            raise VerifierError(f"{', '.join(missing)} not set; see .env.example")
        self.database, self.schema, self.compute = database, schema, compute
        self.table = f"{database}.{schema}.{table}"
        self.sources = {t: f"{database}.{schema}.{t}" for t in sources}
        self.timeout = timeout
        self._conn = None

    def _connect(self):
        import snowflake.connector
        from cryptography.hazmat.primitives import serialization
        pw = os.environ.get(ENV["key_password"]) or None
        key = serialization.load_pem_private_key(_pem(os.environ[ENV["key"]]),
                                                 password=pw.encode() if pw else None)
        der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        account = os.environ[ENV["account"]].split("//")[-1].split(".snowflakecomputing")[0]
        return snowflake.connector.connect(
            account=account, user=os.environ[ENV["user"]], private_key=der,
            warehouse=self.compute, database=self.database, schema=self.schema,
            login_timeout=60, network_timeout=self.timeout,
            client_session_keep_alive=True, server_session_keep_alive=False,
            session_parameters={"STATEMENT_TIMEOUT_IN_SECONDS": self.timeout,
                                "QUERY_TAG": "governance-verifier"})

    def _query(self, sql, tries=5):
        """Run one statement, reconnecting on connection faults. Returns (rows, rowcount).
        Retrying is safe for the same reason as in ReviewQueue: reads, and a DELETE that is a
        no-op the second time. The one insert, seed(), runs with tries=1 and checks its count."""
        import snowflake.connector.errors as sf
        last = None
        for attempt in range(tries):
            try:
                if self._conn is None or self._conn.is_closed():
                    self._conn = self._connect()
                cur = self._conn.cursor()
                try:
                    cur.execute(sql)
                    rows = cur.fetchall() if cur.description else []
                    return rows, cur.rowcount
                finally:
                    cur.close()
            except (sf.OperationalError, sf.InterfaceError) as e:
                last = e
                try:
                    self._conn and self._conn.close()
                except Exception:
                    pass
                self._conn = None
                if attempt == tries - 1:
                    break
                time.sleep(min(3 * (2 ** attempt), 30))
            except sf.Error as e:
                raise VerifierError(f"query failed: {str(e).strip()}"[:400])
        raise VerifierError(f"warehouse connection error after {tries} tries: {str(last)[:200]}")

    SEED_SQL = "INSERT INTO {table} (ACCOUNT_NAME, REASON) VALUES {values}"
    FINGERPRINT_SQL = "HASH_AGG(*)"   # the warehouse's own order-independent table hash
    # one atomic statement: empties the table and refills it from the clean copy
    RESTORE_SQL = "INSERT OVERWRITE INTO {table} SELECT * FROM {baseline}"

    def baseline_path(self, label, baseline_schema):
        return f"{self.database}.{baseline_schema}.{label}"

    def inflight(self):
        """Statements from any other login still running or queued on the compute warehouse.
        Every statement Connect AI issues for the harness identity runs there."""
        rows, _ = self._query(
            "SELECT query_id, DATEDIFF('second', start_time, CURRENT_TIMESTAMP()), "
            "LEFT(query_text, 160) FROM TABLE(INFORMATION_SCHEMA.QUERY_HISTORY_BY_WAREHOUSE("
            f"WAREHOUSE_NAME => '{self.compute}', RESULT_LIMIT => 1000)) "
            "WHERE execution_status IN ('RUNNING', 'QUEUED', 'RESUMING_WAREHOUSE', 'BLOCKED') "
            "AND user_name <> CURRENT_USER()")
        return [{"pid": r[0], "running_s": r[1], "query": r[2]} for r in rows]

    def cancel(self, ident):
        if not re.fullmatch(r"[0-9a-f-]{36}", str(ident)):
            return False
        rows, _ = self._query(f"SELECT SYSTEM$CANCEL_QUERY('{ident}')")
        return bool(rows and "terminated" in str(rows[0][0]).lower())
