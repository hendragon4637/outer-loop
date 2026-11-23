"""Tiny canary target. Executor implements ONLY normalize_tags."""


def normalize_tags(raw: str) -> list[str]:
    """Trim, lowercase, deduplicate and sort comma-separated tag names."""
    raise NotImplementedError("Executor must implement this function")
