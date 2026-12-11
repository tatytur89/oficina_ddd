"""Run critical API flows against isolated databases in one disposable PostgreSQL container."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET

from package_migrations import package


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "target/postgres-flows"
SUMMARY = ROOT / "target/postgres-flows-summary.json"
LABEL = "oficina.phase3.postgres-flows"
CLASSES = (
    ("PostgreSQLSchemaIntegrationTest", "postgres_schema_test"),
    ("DecisaoOrcamentoIntegrationTest", "decision_test"),
    ("ClientAuthorizationIntegrationTest", "client_auth_test"),
    ("ClienteStatusIntegrationTest", "client_status_test"),
    ("OsStatusHistoryIntegrationTest", "status_history_test"),
    ("BusinessMetricsIntegrationTest", "business_metrics_test"),
)


class CheckFailure(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Runner:
    def __init__(self, image: str, maven_timeout: int):
        self.image = image
        self.maven_timeout = maven_timeout
        self.run_id = uuid.uuid4().hex
        self.name = "oficina-pg-flows-" + self.run_id[:12]
        self.container_id: str | None = None
        self.password = secrets.token_hex(24)
        self.environment = os.environ.copy()
        self.environment.update({
            "POSTGRES_USER": "oficina_flows",
            "POSTGRES_PASSWORD": self.password,
            "POSTGRES_DB": "postgres",
            "PGUSER": "oficina_flows",
            "PGPASSWORD": self.password,
            "PGHOST": "127.0.0.1",
            "PGPORT": "5432",
            "PGCONNECT_TIMEOUT": "5",
            "MIGRATIONS_DIR": "/migrations",
            "APP_NOTIFICATIONS_EMAIL_ENABLED": "false",
            "SPRING_MAIL_PASSWORD": "",
        })
        self.environment.pop("SMTP_PASSWORD", None)
        self.report = {
            "run_id": self.run_id, "started_at": utc_now(), "image": image,
            "status": "failed", "cleanup": "not_started", "classes": [],
        }

    def redact(self, text: str) -> str:
        text = text.replace(self.password, "[REDACTED]")
        text = re.sub(r"\beyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b", "[JWT]", text)
        text = re.sub(r"\b[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}\b", "[CPF]", text)
        return re.sub(r"\b[0-9]{11}\b", "[CPF]", text)

    def command(self, args: list[str], *, label: str, log: Path | None = None,
                timeout: int = 120, env: dict[str, str] | None = None,
                check: bool = True) -> subprocess.CompletedProcess:
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        process = subprocess.Popen(args, cwd=ROOT, env=env or self.environment,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
        timed_out = False
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate()
        text = output.decode("utf-8", errors="replace")
        if log is not None:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(self.redact(text), encoding="utf-8")
        if timed_out:
            raise CheckFailure(label + " exceeded its time limit")
        if check and process.returncode != 0:
            raise CheckFailure(label + " failed; inspect the sanitized log")
        return subprocess.CompletedProcess(args, process.returncode, text)

    def docker(self, *args: str, **kwargs) -> subprocess.CompletedProcess:
        return self.command(["docker", *args], **kwargs)

    def require_local_docker(self):
        if not shutil.which("docker"):
            raise CheckFailure("Docker executable is unavailable")
        context = self.environment.get("DOCKER_CONTEXT")
        if context:
            endpoint = self.docker("context", "inspect", context, "--format", "{{json .Endpoints.docker.Host}}",
                                   label="Docker context inspection").stdout
            endpoint = json.loads(endpoint)
        elif self.environment.get("DOCKER_HOST"):
            endpoint = self.environment["DOCKER_HOST"]
        else:
            endpoint = json.loads(self.docker("context", "inspect", "--format", "{{json .Endpoints.docker.Host}}",
                                              label="Docker context inspection").stdout)
        if not (re.fullmatch(r"npipe:/{2,4}\./pipe/[^\r\n]+", endpoint)
                or re.fullmatch(r"unix:///[^\r\n]+", endpoint)):
            raise CheckFailure("Only a local Docker Engine is accepted")
        if self.docker("info", "--format", "{{.OSType}}", label="Docker Engine check").stdout.strip() != "linux":
            raise CheckFailure("Docker must run Linux containers")

    def start_database(self):
        print("Starting disposable PostgreSQL 16; persistent project databases are not used.", flush=True)
        result = self.docker("run", "--detach", "--name", self.name,
                             "--label", LABEL + "=true", "--label", "oficina.phase3.run=" + self.run_id,
                             "--publish", "127.0.0.1::5432",
                             "--tmpfs", "/var/lib/postgresql/data:rw,noexec,nosuid,size=512m",
                             "--env", "POSTGRES_USER", "--env", "POSTGRES_PASSWORD", "--env", "POSTGRES_DB",
                             self.image, label="PostgreSQL container creation", log=EVIDENCE / "docker-start.log", timeout=300)
        identifiers = re.findall(r"(?m)^[0-9a-f]{64}$", result.stdout)
        if len(identifiers) != 1:
            raise CheckFailure("Docker did not return a unique container ID")
        self.container_id = identifiers[0]
        self.assert_owned_container()
        started = time.monotonic()
        while time.monotonic() - started < 120:
            ready = self.docker("exec", self.container_id, "pg_isready", "-U", "oficina_flows", "-d", "postgres",
                                label="PostgreSQL readiness", check=False, timeout=10)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise CheckFailure("Disposable PostgreSQL did not become ready")
        ports = json.loads(self.docker("inspect", "--format", "{{json .NetworkSettings.Ports}}", self.container_id,
                                       label="Loopback port inspection").stdout)
        mappings = ports.get("5432/tcp", [])
        if len(mappings) != 1 or mappings[0].get("HostIp") != "127.0.0.1":
            raise CheckFailure("PostgreSQL is not bound exclusively to loopback")
        port = int(mappings[0]["HostPort"])
        if not 1 <= port <= 65535:
            raise CheckFailure("Invalid ephemeral PostgreSQL port")
        self.report["postgres_version"] = self.docker_exec(
            ["psql", "-d", "postgres", "-tAc", "SHOW server_version"], label="PostgreSQL version").stdout.strip()
        self.docker("cp", str(ROOT / "target/migrations"), self.container_id + ":/migrations",
                    label="Migration artifact transfer")
        return port

    def docker_exec(self, args: list[str], *, database: str = "postgres", **kwargs) -> subprocess.CompletedProcess:
        environment = self.environment.copy()
        environment["PGDATABASE"] = database
        command = ["exec"]
        for key in ("PGUSER", "PGPASSWORD", "PGHOST", "PGPORT", "PGDATABASE", "PGCONNECT_TIMEOUT", "MIGRATIONS_DIR"):
            command += ["--env", key]
        return self.docker(*command, self.container_id, *args, env=environment, **kwargs)

    def assert_owned_container(self) -> str | None:
        reference = self.container_id or self.name
        found = self.docker("inspect", "--format", "{{.Id}}", reference,
                            label="Container identity inspection", check=False)
        if found.returncode != 0:
            return None
        actual_id = found.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{64}", actual_id) or (self.container_id and actual_id != self.container_id):
            raise CheckFailure("Container identity differs from the owned test container")
        labels = json.loads(self.docker("inspect", "--format", "{{json .Config.Labels}}", actual_id,
                                        label="Container ownership inspection").stdout)
        if labels.get(LABEL) != "true" or labels.get("oficina.phase3.run") != self.run_id:
            raise CheckFailure("Container ownership labels do not match this run")
        return actual_id

    def evidence_for(self, class_name: str) -> dict[str, int]:
        destination = EVIDENCE / class_name
        destination.mkdir(parents=True, exist_ok=True)
        reports = list((ROOT / "target/surefire-reports").glob("TEST-*" + class_name + ".xml"))
        counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
        if not reports:
            raise CheckFailure("No Surefire evidence was generated for " + class_name)
        for source in reports:
            suite = ET.parse(source).getroot()
            for key in counts:
                counts[key] += int(suite.attrib.get(key, "0"))
            for parent in suite.iter():
                for child in list(parent):
                    if child.tag == "properties":
                        parent.remove(child)
            (destination / source.name).write_text(self.redact(ET.tostring(suite, encoding="unicode")), encoding="utf-8")
        if counts["tests"] == 0 or counts["tests"] == counts["skipped"]:
            raise CheckFailure("Selected PostgreSQL tests were not executed")
        return counts

    def run_class(self, class_name: str, database: str, port: int):
        entry = {"class": class_name, "database": database, "status": "failed"}
        self.report["classes"].append(entry)
        print("Validating " + class_name + " in a fresh isolated database.", flush=True)
        try:
            self.docker_exec(["createdb", "--maintenance-db=postgres", database], label="Isolated database creation")
            self.docker_exec(["sh", "/migrations/migrate.sh"], database=database,
                             label="Schema migration", log=EVIDENCE / (database + "-migrations.log"), timeout=180)
            environment = self.environment.copy()
            environment.update({
                "OFICINA_TEST_DATABASE_URL": f"jdbc:postgresql://127.0.0.1:{port}/{database}",
                "OFICINA_TEST_DATABASE_USER": "oficina_flows",
                "OFICINA_TEST_DATABASE_PASSWORD": self.password,
                "OFICINA_TEST_DATABASE_DRIVER": "org.postgresql.Driver",
                "OFICINA_TEST_DATABASE_DDL": "validate",
            })
            # Only the fixed test-class name enters cmd; passwords remain in the child environment.
            if os.name == "nt":
                args = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c",
                        "call .\\mvnw.cmd -B -Dtest=" + class_name + " test"]
            else:
                args = ["sh", "./mvnw", "-B", "-Dtest=" + class_name, "test"]
            result = self.command(args, label="Maven test", log=EVIDENCE / (database + "-maven.log"),
                                  timeout=self.maven_timeout, env=environment, check=False)
            entry.update(self.evidence_for(class_name))
            if result.returncode != 0 or entry["failures"] or entry["errors"]:
                raise CheckFailure("Selected Maven tests failed")
            entry["status"] = "passed"
            print("PASS: " + class_name + " (" + str(entry["tests"]) + " tests)", flush=True)
        except (CheckFailure, OSError, ValueError, ET.ParseError) as failure:
            entry["reason"] = self.redact(str(failure))
            print("FAIL: " + class_name + "; inspect target/postgres-flows.", flush=True)

    def cleanup(self):
        actual_id = self.assert_owned_container()
        if actual_id is None:
            self.report["cleanup"] = "no_container_remaining"
            return
        self.docker("rm", "--force", actual_id, label="Owned container cleanup", log=EVIDENCE / "docker-cleanup.log")
        remains = self.docker("inspect", "--format", "{{.Id}}", actual_id,
                              label="Cleanup verification", check=False)
        if remains.returncode == 0:
            raise CheckFailure("Owned test container remains after cleanup")
        self.report["cleanup"] = "removed_owned_container"

    def run(self) -> int:
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        try:
            self.require_local_docker()
            manifest = package(ROOT, ROOT / "target/migrations")
            self.report["migration_files"] = list(manifest["files"])
            port = self.start_database()
            for class_name, database in CLASSES:
                self.run_class(class_name, database, port)
            if len(self.report["classes"]) == len(CLASSES) and all(
                    entry["status"] == "passed" for entry in self.report["classes"]):
                self.report["status"] = "passed"
        except (CheckFailure, OSError, ValueError) as failure:
            self.report["reason"] = self.redact(str(failure))
        finally:
            try:
                self.cleanup()
            except (CheckFailure, OSError, ValueError):
                self.report["cleanup"] = "failed_ownership_check_or_removal"
                self.report["status"] = "failed"
            self.report["finished_at"] = utc_now()
            self.report["totals"] = {key: sum(entry.get(key, 0) for entry in self.report["classes"])
                                     for key in ("tests", "failures", "errors", "skipped")}
            SUMMARY.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")
        print("PostgreSQL flows: " + self.report["status"] + "; report: target/postgres-flows-summary.json", flush=True)
        return 0 if self.report["status"] == "passed" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="postgres:16", help="PostgreSQL 16 image for a new disposable container")
    parser.add_argument("--maven-timeout", type=int, default=600, help="Timeout in seconds for each test class")
    args = parser.parse_args()
    if args.maven_timeout < 30 or not args.image or any(character.isspace() for character in args.image):
        parser.error("Use a nonblank image and a Maven timeout of at least 30 seconds")
    return Runner(args.image, args.maven_timeout).run()


if __name__ == "__main__":
    sys.exit(main())
