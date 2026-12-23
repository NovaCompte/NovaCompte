"""Shared helpers for the security tests."""

TEST_KEY: bytes = bytes(range(32))
"""Fixed 32-byte database key used by tests that open an encrypted engine."""
