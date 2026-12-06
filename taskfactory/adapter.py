"""Backward-compatible import path. The adapters now live in taskfactory/adapters/."""
from .adapters import *  # noqa: F401,F403
from .adapters import ADAPTERS, PythonPytestAdapter, get_adapter  # noqa: F401
from .adapters.base import ASSETS  # noqa: F401
