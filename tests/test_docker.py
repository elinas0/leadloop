"""Tests for Step 11: Docker Compose files, Dockerfile and the nginx proxy."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO_ROOT = Path(__file__).resolve().parent.parent


def read(name: str) -> str:
    return (REPO_ROOT / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(read("docker-compose.yml"))


@pytest.fixture(scope="module")
def nginx_conf() -> str:
    return read("docker/nginx.conf")


def nginx_locations(config: str) -> list[str]:
    return re.findall(r"^\s*location\s+(?:=\s*)?(\S+)\s*\{", config, flags=re.MULTILINE)


# --- docker-compose.yml ----------------------------------------------------

def test_compose_has_the_api_dashboard_and_database(compose):
    services = compose["services"]
    assert set(services) == {"api", "dashboard"}
    assert "leadloop-data" in compose["volumes"]


def test_compose_api_builds_the_api_stage_and_keeps_the_database_in_a_volume(compose):
    api = compose["services"]["api"]
    assert api["build"] == {"context": ".", "target": "api"}
    assert api["environment"]["LEADLOOP_DB"] == "/data/leadloop.db"
    assert "leadloop-data:/data" in api["volumes"]
    assert api["expose"] == ["8000"]
    # The API is not published on the host: only the dashboard is.
    assert "ports" not in api


def test_compose_api_healthcheck_uses_the_health_route(compose):
    healthcheck = compose["services"]["api"]["healthcheck"]
    command = " ".join(healthcheck["test"])
    assert "/health" in command
    assert "127.0.0.1:8000" in command
    assert healthcheck["interval"] and healthcheck["retries"]


def test_compose_api_passes_driver_settings_from_the_env_file(compose):
    env = compose["services"]["api"]["environment"]
    assert env["LEADLOOP_EMAIL_DRIVER"] == "${LEADLOOP_EMAIL_DRIVER:-fake}"
    assert env["LEADLOOP_VOICE_DRIVER"] == "${LEADLOOP_VOICE_DRIVER:-fake}"
    for key in (
        "LEADLOOP_SMTP_HOST",
        "LEADLOOP_SMTP_USER",
        "LEADLOOP_SMTP_PASSWORD",
        "LEADLOOP_TWILIO_ACCOUNT_SID",
        "LEADLOOP_TWILIO_AUTH_TOKEN",
        "LEADLOOP_PUBLIC_URL",
    ):
        assert key in env


def test_compose_dashboard_publishes_port_8080_and_waits_for_a_healthy_api(compose):
    dashboard = compose["services"]["dashboard"]
    assert dashboard["build"] == {"context": ".", "target": "dashboard"}
    assert dashboard["ports"] == ["8080:8080"]
    assert dashboard["depends_on"] == {"api": {"condition": "service_healthy"}}


# --- Dockerfile ------------------------------------------------------------

def test_dockerfile_has_three_stages():
    dockerfile = read("Dockerfile")
    assert re.search(r"^FROM node:22-alpine AS web-build$", dockerfile, re.MULTILINE)
    assert re.search(r"^FROM python:3\.12-slim AS api$", dockerfile, re.MULTILINE)
    assert re.search(r"^FROM nginx:1\.27-alpine AS dashboard$", dockerfile, re.MULTILINE)


def test_dockerfile_builds_the_dashboard_and_copies_it_to_both_images():
    dockerfile = read("Dockerfile")
    assert "npm ci" in dockerfile
    assert "npm run build" in dockerfile
    assert "COPY --from=web-build /app/web/dist ./web/dist" in dockerfile
    assert "COPY --from=web-build /app/web/dist /usr/share/nginx/html" in dockerfile


def test_dockerfile_api_installs_the_api_extra_and_serves_on_all_addresses():
    dockerfile = read("Dockerfile")
    assert 'pip install --no-cache-dir ".[api]"' in dockerfile
    assert "EXPOSE 8000" in dockerfile
    assert 'CMD ["leadloop", "serve", "--host", "0.0.0.0", "--port", "8000"]' in dockerfile
    assert "COPY examples ./examples" in dockerfile
    assert "USER leadloop" in dockerfile


def test_dockerignore_keeps_secrets_and_big_folders_out_of_the_image():
    ignored = set(read(".dockerignore").split())
    for entry in (".git", ".env", "web/node_modules/", "web/dist/", "*.db"):
        assert entry in ignored


# --- nginx proxy -----------------------------------------------------------

def test_nginx_listens_on_8080_and_serves_the_react_page(nginx_conf):
    assert "listen 8080;" in nginx_conf
    assert "root /usr/share/nginx/html;" in nginx_conf
    assert "try_files $uri $uri/ /index.html;" in nginx_conf


def test_nginx_sends_every_api_path_the_dashboard_uses_to_the_api(nginx_conf):
    api_js = read("web/src/api.js")
    paths = re.findall(r"(?:request|postJson)\(\s*[`\"'](/[^`\"'$]*)", api_js)
    assert paths, "no API paths found in web/src/api.js"

    locations = nginx_locations(nginx_conf)
    assert "/" in locations

    for path in paths:
        path = path.split("?")[0]
        matches = [
            loc
            for loc in locations
            if loc != "/"
            and (path == loc or path.startswith(loc.rstrip("/") + "/"))
        ]
        assert matches, f"no nginx location for dashboard path {path!r} (locations: {locations})"


def test_nginx_proxies_every_api_route_to_api_8000(nginx_conf):
    blocks = re.findall(r"location\s+(\S+)\s*\{([^}]*)\}", nginx_conf)
    proxied = {location: body for location, body in blocks if "proxy_pass http://api:8000;" in body}
    for route in ("/health", "/summary", "/leads", "/send", "/calls", "/voice/", "/docs"):
        assert route in proxied, f"{route} is not proxied to api:8000"
    assert "client_max_body_size" in nginx_conf
