"""Crée ou met à jour dans Jira les tickets décrits dans tools/backlog.yaml.

Usage :
    python tools/jira_seed.py --dry-run           # affiche le plan sans contacter Jira
    python tools/jira_seed.py                     # crée les tickets manquants (idempotent)
    python tools/jira_seed.py --update            # met aussi à jour les tickets existants
    python tools/jira_seed.py --update --dry-run  # montre ce qui serait mis à jour
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

TOOLS_DIR = Path(__file__).resolve().parent
BACKLOG = TOOLS_DIR / "backlog.yaml"
STATE = TOOLS_DIR / ".jira_state.json"
NON_EDITABLE = {"project", "issuetype", "parent"}


def paragraph(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def adf(description: str, bullets: list[str] | None = None, title: str = "") -> dict[str, Any]:
    """Description au format Atlassian Document Format (exigé par l'API v3)."""
    content = [paragraph(description or "-")]
    if bullets:
        if title:
            content.append(paragraph(title))
        items = [{"type": "listItem", "content": [paragraph(b)]} for b in bullets]
        content.append({"type": "bulletList", "content": items})
    return {"type": "doc", "version": 1, "content": content}


def create_issue(client: httpx.Client, fields: dict[str, Any]) -> str:
    response = client.post("/rest/api/3/issue", json={"fields": fields})
    if response.status_code >= 400:
        raise SystemExit(f"Jira a répondu {response.status_code} : {response.text}")
    time.sleep(0.3)  # reste sous les limites de débit
    return response.json()["key"]


def update_issue(client: httpx.Client, key: str, fields: dict[str, Any]) -> None:
    editable = {name: value for name, value in fields.items() if name not in NON_EDITABLE}
    response = client.put(f"/rest/api/3/issue/{key}", json={"fields": editable})
    if response.status_code >= 400:
        raise SystemExit(f"Jira a répondu {response.status_code} pour {key} : {response.text}")
    time.sleep(0.3)


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Variable d'environnement manquante : {name}")
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()

    backlog = yaml.safe_load(BACKLOG.read_text(encoding="utf-8"))
    state: dict[str, str] = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}

    client: httpx.Client | None = None
    if not args.dry_run:
        client = httpx.Client(
            base_url=require_env("JIRA_BASE_URL").rstrip("/"),
            auth=(require_env("JIRA_EMAIL"), require_env("JIRA_API_TOKEN")),
            headers={"Accept": "application/json"},
            timeout=30,
        )
    project = {"key": os.environ.get("JIRA_PROJECT_KEY", "ITJR")}
    subtask_type = os.environ.get("JIRA_SUBTASK_TYPE", "Subtask")

    def save_state() -> None:
        STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def ensure(
        item_id: str, fields: dict[str, Any], label: str, existing_key: str | None = None
    ) -> str:
        # Rattache l'élément à un ticket créé à la main (clé indiquée dans le backlog).
        if item_id not in state and existing_key:
            if client is None:
                print(f"[dry-run]  lié à {existing_key}  {label}")
                return existing_key
            state[item_id] = existing_key
            save_state()

        if item_id in state:
            key = state[item_id]
            if not args.update:
                print(f"déjà créé  {key}  {label}")
            elif client is None:
                print(f"[dry-run]  mise à jour de {key}  {label}")
            else:
                update_issue(client, key, fields)
                print(f"mis à jour {key}  {label}")
            return key

        if client is None:
            print(f"[dry-run]  {label}")
            return f"DRY-{item_id}"
        key = create_issue(client, fields)
        state[item_id] = key
        save_state()
        print(f"créé       {key}  {label}")
        return key

    for epic in backlog["epics"]:
        epic_label = epic["id"].lower()
        epic_key = ensure(
            epic["id"],
            {
                "project": project,
                "issuetype": {"name": "Epic"},
                "summary": epic["summary"],
                "description": adf(
                    epic.get("description", ""), epic.get("done", []), "Definition of Done :"
                ),
                "labels": ["it-job-radar", epic_label],
            },
            f"EPIC   {epic['summary']}",
            epic.get("key"),
        )

        for story in epic.get("stories", []):
            story_key = ensure(
                story["id"],
                {
                    "project": project,
                    "issuetype": {"name": "Story"},
                    "parent": {"key": epic_key},
                    "summary": story["summary"],
                    "description": adf(
                        story.get("description", ""),
                        story.get("acceptance", []),
                        "Critères d'acceptation :",
                    ),
                    "labels": ["it-job-radar", epic_label],
                },
                f"STORY  {story['summary']}",
                story.get("key"),
            )

            for task in story.get("tasks", []):
                ensure(
                    task["id"],
                    {
                        "project": project,
                        "issuetype": {"name": subtask_type},
                        "parent": {"key": story_key},
                        "summary": task["summary"],
                        "description": adf(task.get("description", "")),
                        "labels": ["it-job-radar", epic_label],
                    },
                    f"TASK   {task['summary']}",
                    task.get("key"),
                )

            for test in story.get("tests", []):
                steps = [
                    f"{number}. {step['action']} -> attendu : {step['expected']}"
                    for number, step in enumerate(test["steps"], start=1)
                ]
                ensure(
                    test["id"],
                    {
                        "project": project,
                        "issuetype": {"name": subtask_type},
                        "parent": {"key": story_key},
                        "summary": f"[TEST] {test['summary']}",
                        "description": adf("Scénario de recette.", steps, "Étapes :"),
                        "labels": ["it-job-radar", epic_label, "test"],
                    },
                    f"TEST   {test['summary']}",
                    test.get("key"),
                )

    if client is not None:
        client.close()


if __name__ == "__main__":
    main()
