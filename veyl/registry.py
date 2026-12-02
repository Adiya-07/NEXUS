"""Compose explicitly approved tool groups; no dynamic plugin or shell loading."""

from .permissions import RiskTier


def build_registry(*groups):
    """Build a single allowlist, rejecting duplicate names and incomplete entries."""
    registry = {}
    categories = set()
    for category, entries in groups:
        if not isinstance(category, str) or not category or category in categories:
            raise ValueError("Invalid or duplicate tool category.")
        categories.add(category)
        for name, entry in entries.items():
            if not isinstance(name, str) or not name.isidentifier() or name in registry:
                raise ValueError(f"Invalid or duplicate tool name: {name!r}")
            if (not callable(entry.get("fn")) or not isinstance(entry.get("tier"), RiskTier)
                    or not isinstance(entry.get("description"), str)):
                raise ValueError(f"Incomplete tool definition: {name!r}")
            schema = entry.get("input_schema")
            if (not isinstance(schema, dict) or schema.get("type") != "object"
                    or not isinstance(schema.get("properties"), dict)
                    or not set(schema.get("required", [])).issubset(schema["properties"])):
                raise ValueError(f"Invalid tool schema: {name!r}")
            registry[name] = {**entry, "category": category}
    return registry
