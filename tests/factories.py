from typing import Any


def job_data(**overrides: Any) -> dict[str, Any]:
    """Champs minimaux valides pour une offre."""
    data: dict[str, Any] = {
        "title": "Data Engineer",
        "title_normalized": "data engineer",
        "description": "Python, SQL et Airflow.",
        "category": ["data"],
        "quality_status": "valid",
        "raw_payload": {},
    }
    data.update(overrides)
    return data
