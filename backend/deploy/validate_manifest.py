"""Check a rendered Cloud Run manifest (cloud-run.yaml after envsubst) before deploying.

Usage: python validate_manifest.py rendered.yaml

Exits with 1 and lists the problems if the manifest is not safe to deploy.
"""

import re
import sys
from pathlib import Path

import yaml

DIGEST_REF = re.compile(r"^[a-z0-9.-]+(?::\d+)?/[a-z0-9._/-]+@sha256:[0-9a-f]{64}$")
# Cloud Run revision names: lowercase letters, digits and hyphens, at most 63 characters.
REVISION_NAME = re.compile(r"^[a-z]([-a-z0-9]{0,61}[a-z0-9])?$")


def check(manifest: dict) -> list[str]:
    problems = []
    if manifest.get("kind") != "Service":
        problems.append("kind must be Service")
    template = manifest["spec"]["template"]
    revision = template["metadata"].get("name", "")
    if not REVISION_NAME.match(revision):
        problems.append(f"invalid revision name {revision!r}")
    if template["metadata"]["annotations"].get("autoscaling.knative.dev/maxScale") != "1":
        problems.append("maxScale must be 1 (in-memory rate limiter)")

    containers = template["spec"]["containers"]
    if len(containers) != 1:
        problems.append("exactly one container expected")
    container = containers[0]
    if not DIGEST_REF.match(container["image"]):
        problems.append(f"image must be pinned by digest: {container['image']!r}")

    env = {e["name"]: e.get("value") for e in container.get("env", [])}
    if env.get("AUTH_DISABLED") != "false":
        problems.append("AUTH_DISABLED must be 'false' in production")
    if "GOOGLE_APPLICATION_CREDENTIALS" in env:
        problems.append("no key file in production, use the service account")
    for name in ("GOOGLE_CLOUD_PROJECT", "CORS_ALLOWED_ORIGINS", "OLLAMA_URL", "OLLAMA_MODEL"):
        if not env.get(name):
            problems.append(f"{name} is empty")
    if "*" in env.get("CORS_ALLOWED_ORIGINS", ""):
        problems.append("CORS_ALLOWED_ORIGINS must not be a wildcard")
    return problems


def main() -> None:
    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    problems = []
    if "${" in text:
        problems.append("unresolved ${...} placeholder")
    try:
        problems += check(yaml.safe_load(text))
    except (yaml.YAMLError, KeyError, IndexError, TypeError) as exc:
        problems.append(f"malformed manifest: {exc!r}")
    if problems:
        for problem in problems:
            print(f"::error::{problem}")
        sys.exit(1)
    print("Manifest OK")


if __name__ == "__main__":
    main()
