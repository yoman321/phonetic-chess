"""G3, G4 and R2, plans/homeserver-qwen.md: the homeserver compose files.

G3: `compose.yaml` is the deployed stack `deploy-app` runs. It follows
~/templates/client-compose.yaml: one published port, on 127.0.0.1; limits on
every service; db data under /data/clients/phonetic-chess/ with the backup
labels; the DB password only from `.env`; `migrate` applies schema.sql in one
transaction before the backend starts.

G1-G3 (plans/per-app-llm-network.md): only the backend joins the app's own
external network `llm-phonetic-chess`, and it gets the LLM key only from
`.env`, required.

G4: `compose.dev.yaml` is dev's override: its own port, a named volume, the LLM
at 10.0.2.2, no external network. The old compose files are gone.

R2: one gunicorn worker.

No YAML library is installed (adding one is a dependency change), so the files
are read as text with fixed rules: `#` lines are dropped first, then the
`services:` block is sliced out and split at two-space keys.
"""
import re

import pytest

from tests.stub_bin import REPO_ROOT

COMPOSE = REPO_ROOT / "compose.yaml"
DEV = REPO_ROOT / "compose.dev.yaml"
PORT_RE = re.compile(r'"(?:[\d.]+:)?\d+:\d+"')


def _lines(path):
    assert path.is_file(), f"missing {path}"
    return [ln for ln in path.read_text().splitlines()
            if not ln.lstrip().startswith("#")]


def _top_slice(lines, key):
    """Lines under a top-level `key:` (its own line excluded)."""
    start = next((i for i, ln in enumerate(lines)
                  if re.match(rf"^{key}:(\s|$)", ln)), None)
    if start is None:
        return []
    out = []
    for ln in lines[start + 1:]:
        if re.match(r"^\S", ln):
            break
        out.append(ln)
    return out


def _services(lines):
    svc, current = {}, None
    for ln in _top_slice(lines, "services"):
        m = re.match(r"^  (\w+):$", ln)
        if m:
            current = m.group(1)
            svc[current] = []
        elif current:
            svc[current].append(ln)
    return svc


def _count(lines, needle):
    return sum(ln.count(needle) for ln in lines)


def _nested(block, parent, child):
    """True if `child` sits under `parent:` before the next key at its indent."""
    for i, ln in enumerate(block):
        m = re.match(r"^(\s*)" + re.escape(parent) + r":\s*$", ln)
        if not m:
            continue
        indent = len(m.group(1))
        for sub in block[i + 1:]:
            if sub.strip() and len(sub) - len(sub.lstrip()) <= indent:
                break
            if child in sub:
                return True
    return False


@pytest.fixture
def apps():
    lines = _lines(COMPOSE)
    return lines, _services(lines)


@pytest.fixture
def dev():
    lines = _lines(DEV)
    return lines, _services(lines)


# --- G3 ------------------------------------------------------------------------

def test_g3_four_services_each_with_limits(apps):
    _lines_, svc = apps
    assert list(svc) == ["db", "migrate", "backend", "frontend"]
    for name, block in svc.items():
        assert _count(block, "mem_limit:") == 1, name
        assert _count(block, "cpus:") == 1, name


def test_g3_one_published_port_on_localhost(apps):
    lines, svc = apps
    ports = [p for ln in lines for p in PORT_RE.findall(ln)]
    assert ports == ['"127.0.0.1:8090:80"']
    assert _count(svc["frontend"], '"127.0.0.1:8090:80"') == 1
    for name in ("db", "migrate", "backend"):
        assert _count(svc[name], "ports:") == 0, name


def test_g3_db_follows_the_template(apps):
    _lines_, svc = apps
    db = svc["db"]
    assert _count(db, "image: postgres:16-alpine") == 1
    assert _count(db, "pg_isready -h 127.0.0.1 -U phonetic -d phonetic_chess") == 1
    assert _count(db, "/data/clients/phonetic-chess/pg:/var/lib/postgresql/data") == 1
    assert _count(db, 'backup.postgres: "true"') == 1
    assert _count(db, "backup.postgres.user: phonetic") == 1
    assert _count(db, "POSTGRES_PASSWORD: ${DB_PASSWORD:?") == 1
    assert _count(db, "restart: unless-stopped") == 1


def test_g3_password_only_from_env(apps):
    lines, _svc = apps
    assert _count(lines, "${DB_PASSWORD:?") == 3
    for bad in ("phonetic:phonetic@", "POSTGRES_PASSWORD: phonetic",
                "PGPASSWORD: phonetic"):
        assert _count(lines, bad) == 0, bad


def test_g3_backend_reaches_the_llm_and_waits_for_migrate(apps):
    _lines_, svc = apps
    be = svc["backend"]
    assert _count(be, "LLM_BASE_URL: http://llm:8080/v1") == 1
    assert _nested(be, "migrate", "condition: service_completed_successfully")
    assert _count(be, "restart: unless-stopped") == 1
    assert _count(be, "command:") == 0


def test_g3_only_backend_joins_a_network(apps):
    _lines_, svc = apps
    counts = {name: _count(block, "networks:") for name, block in svc.items()}
    assert counts == {"db": 0, "migrate": 0, "backend": 1, "frontend": 0}


def test_g3_migrate_applies_schema_in_one_transaction(apps):
    lines, svc = apps
    mg = svc["migrate"]
    assert _count(lines, "dockerfile: db.Dockerfile") == 1
    assert _count(mg, "dockerfile: db.Dockerfile") == 1
    cmds = [ln for ln in mg if re.match(r"^\s+command:", ln)]
    assert len(cmds) == 1
    cmd = cmds[0]
    assert "-h db" in cmd
    assert "ON_ERROR_STOP=1" in cmd
    assert re.search(r"(?<!\S)-1(?!\S)", cmd)
    assert "-f /docker-entrypoint-initdb.d/01-schema.sql" in cmd
    assert _nested(mg, "db", "condition: service_healthy")
    assert _count(mg, "tmpfs:") == 1
    assert _count(mg, "/var/lib/postgresql/data") == 1
    assert _count(mg, 'restart: "no"') == 1


def test_g3_frontend_restarts_with_backend(apps):
    _lines_, svc = apps
    fe = svc["frontend"]
    assert _count(fe, "restart: true") == 1
    assert _count(fe, "restart: unless-stopped") == 1


# --- G1, G2, G3: plans/per-app-llm-network.md ---------------------------------

def test_g1_backend_alone_on_its_own_llm_network(apps):
    _lines_, svc = apps
    assert _count(svc["backend"], "networks: [default, llm-phonetic-chess]") == 1
    lines = [ln for block in svc.values() for ln in block]
    shared = [ln for ln in lines
              if re.match(r"^\s+networks:.*[\[ ,]llm[\],]", ln)
              or re.match(r"^\s+-\s+llm\s*$", ln)]
    assert shared == []


def test_g2_llm_network_is_external_with_a_fixed_name(apps):
    lines, _svc = apps
    nets = _top_slice(lines, "networks")
    keys = [ln for ln in nets if re.match(r"^  \S+:", ln)]
    assert keys == ["  llm-phonetic-chess:"]
    body = [ln.strip() for ln in nets if ln.strip() and ln not in keys]
    assert sorted(body) == ["external: true", "name: llm-phonetic-chess"]
    assert _count(lines, "internal:") == 0
    assert _count(lines, "secrets:") == 0


def test_g3_llm_key_only_from_env_and_required(apps, dev):
    lines, svc = apps
    key = "LLM_API_KEY: ${LLM_API_KEY:?set LLM_API_KEY in .env}"
    assert _nested(svc["backend"], "environment", key)
    assert _count(svc["backend"], key) == 1
    assert _count(lines, "${LLM_API_KEY:?") == 1
    for name in ("db", "migrate", "frontend"):
        assert _count(svc[name], "LLM_API_KEY") == 0, name
    dev_lines, _dev_svc = dev
    assert _count(dev_lines, "LLM_API_KEY") == 0


# --- G4 ------------------------------------------------------------------------

def test_g4_dev_override(dev):
    lines, svc = dev
    ports = [p for ln in lines for p in PORT_RE.findall(ln)]
    assert '"127.0.0.1:8091:80"' in ports
    assert all(p.startswith('"127.0.0.1:') for p in ports)
    assert _count(svc["backend"], "LLM_BASE_URL: http://10.0.2.2:8080/v1") == 1
    assert _count(svc["backend"], "networks: !override [default]") == 1
    assert _count(svc["db"], "db_data") == 1
    assert _count(_top_slice(lines, "volumes"), "db_data:") == 1
    assert sum(1 for ln in lines if ln == "networks: !reset {}") == 1
    for bad in ("/data/clients", "8090", "llm:8080", "external:",
                "llm-phonetic-chess"):
        assert _count(lines, bad) == 0, bad


def test_g4_old_compose_files_are_gone():
    gone = ["docker-compose.yml", "docker-compose.prod.yml",
            "compose.override.yaml", "docker-compose.override.yml"]
    assert [n for n in gone if (REPO_ROOT / n).exists()] == []


# --- R2 ------------------------------------------------------------------------

def test_r2_one_gunicorn_worker():
    text = (REPO_ROOT / "backend" / "Dockerfile").read_text()
    assert text.count('"-w", "1"') == 1
