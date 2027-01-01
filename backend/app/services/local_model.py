"""A language model on this machine (served by Ollama): no API key, nothing leaves the computer."""
import json
import logging

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

READ_ONLY = {"list_records", "list_constraints", "explain", "help", "batch_summary"}


def ask(system: str, user: str, schema: dict) -> str | None:
    """The model's JSON answer, or None if no model is configured or it cannot be reached."""
    s = get_settings()
    if not s.local_llm_model:
        return None
    body = {
        "model": s.local_llm_model, "stream": False, "format": schema,
        "options": {"temperature": 0, "num_ctx": 8192},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    try:
        # the first request also loads the model, which takes a while
        response = httpx.post(f"{s.local_llm_url}/api/chat", json=body, timeout=90.0, trust_env=False)
        response.raise_for_status()
        return response.json()["message"]["content"]
    except Exception as exc:  # noqa: BLE001 - not running or not installed: use the rule parser
        log.warning("Local model unavailable, using rule parser: %s", type(exc).__name__)
        return None


def describe(a: dict) -> str:
    """One line saying what an action would do, for the user to check before it runs."""
    if "resource" in a:
        parts = [a["type"].split("_")[0].capitalize(), a["resource"]]
        for label, key in (("where", "match_json"), ("set", "changes_json")):
            if data := json.loads(a[key] or "{}"):
                parts.append(f"{label} " + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in data.items()))
        return " · ".join(parts)
    details = (f"{k.replace('_', ' ')}: {', '.join(v) if isinstance(v, list) else v}"
               for k, v in a.items() if k != "type" and v not in (None, "", []))
    return " · ".join([a["type"].replace("_", " ").capitalize(), *details])
