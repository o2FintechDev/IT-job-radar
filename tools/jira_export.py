"""Exporte les tickets existants d'un projet Jira vers tools/jira_export.yaml.

Usage :
    python tools/jira_export.py
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import yaml

OUTPUT = Path(__file__).resolve().parent / "jira_export.yaml"
FIELDS = "summary,issuetype,parent,labels,status,description"


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Variable d'environnement manquante : {name}")
    return value


def adf_to_text(node: Any) -> str:
    """Extrait le texte brut d'une description au format Atlassian Document Format."""
    if not node:
        return ""
    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        parts = [adf_to_text(child) for child in node.get("content", [])]
        separator = "\n" if node.get("type") in {"doc", "bulletList", "orderedList"} else ""
        return separator.join(p for p in parts if p)
    return ""


def main() -> None:
    project = os.environ.get("JIRA_PROJECT_KEY", "ITJR")
    client = httpx.Client(
        base_url=require_env("JIRA_BASE_URL").rstrip("/"),
        auth=(require_env("JIRA_EMAIL"), require_env("JIRA_API_TOKEN")),
        headers={"Accept": "application/json"},
        timeout=30,
    )

    issues: list[dict[str, Any]] = []
    params: dict[str, Any] = {
        "jql": f"project = {project} ORDER BY key ASC",
        "fields": FIELDS,
        "maxResults": 100,
    }
    while True:
        response = client.get("/rest/api/3/search/jql", params=params)
        if response.status_code >= 400:
            raise SystemExit(f"Jira a répondu {response.status_code} : {response.text}")
        data = response.json()
        for item in data.get("issues", []):
            fields = item["fields"]
            issues.append(
                {
                    "key": item["key"],
                    "type": fields["issuetype"]["name"],
                    "summary": fields["summary"],
                    "parent": (fields.get("parent") or {}).get("key"),
                    "status": fields["status"]["name"],
                    "labels": fields.get("labels", []),
                    "description": adf_to_text(fields.get("description")),
                }
            )
        token = data.get("nextPageToken")
        if not token:
            break
        params["nextPageToken"] = token
    client.close()

    OUTPUT.write_text(yaml.safe_dump(issues, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"{len(issues)} tickets exportés dans {OUTPUT}")


if __name__ == "__main__":
    main()
