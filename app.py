"""ASGI entry point.

Run the backend:
    uvicorn app:app --reload --port 8000
"""
from api.main import app  # noqa: F401
