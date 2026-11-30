"""Compatibility ASGI entrypoint referenced by frontend/INTEGRATION.md.

Exposes the exact same FastAPI `app` from `backend.main` (which includes all read-only
zone explorer, governorate, comparison, chat, voice, PDF, ontology, learning, and sources routes).
"""

from backend.main import app

__all__ = ["app"]
