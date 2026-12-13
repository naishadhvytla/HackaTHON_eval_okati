"""Verification engine: the pure, deterministic core that decides AUTO_FINALIZED or MANUAL_REVIEW.

No I/O, no clock, no randomness. Problems in model output are returned as reason codes and
never raised.
"""
