"""The phenomaton extension's config hook for hylo's hub.

The hub calls ``build_config`` for every session started from its page, after
it has applied the preset and the tool curation chosen there. Under the
phenomaton launcher (``phenomaton up``) this hands the config to the launcher's
session script, which adds the engine's models and this installation's
placement (workspace, toolbase project and, natively, the engines' sandboxes).
Run by hand (``hylo web --hub --ext hylo/web``) there is no launcher, and the
preset runs as it is written, with your own hylo provider configuration.
"""
from __future__ import annotations

import importlib.util
import os
from typing import Any

_session = None


def _launcher():
    global _session
    path = os.environ.get("PHENOMATON_SESSION_PY")
    if not path:
        return None
    if _session is None:
        spec = importlib.util.spec_from_file_location("phenomaton_session", path)
        _session = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_session)
    return _session


def build_config(config: dict[str, Any], fields: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    session = _launcher()
    if session is None:
        return config
    return session.hub_session(config, str(context["session"]), web=str(fields.get("web") or "off"))
