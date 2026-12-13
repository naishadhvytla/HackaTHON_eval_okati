"""Shared pytest configuration: Hypothesis profiles (set HYPOTHESIS_PROFILE=ci to derandomize)."""

import os

from hypothesis import settings

settings.register_profile("default", max_examples=300, deadline=None)
settings.register_profile("ci", max_examples=300, deadline=None, derandomize=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))
