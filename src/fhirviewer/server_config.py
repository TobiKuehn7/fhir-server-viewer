from __future__ import annotations

AUTH_MODES = ("none", "basic", "bearer", "headers")

# Fields accepted by each auth mode. Shared by the import validator and, where
# relevant, the Add/Edit server form so the credential contract lives in one place.
AUTH_FIELDS: dict[str, frozenset[str]] = {
    "none": frozenset({"mode"}),
    "basic": frozenset({"mode", "username", "password"}),
    "bearer": frozenset({"mode", "token"}),
    "headers": frozenset({"mode", "headers"}),
}

DEFAULT_STATUS_INTERVAL_S = 120
DEFAULT_COUNTS_INTERVAL_S = 600
DEFAULT_METADATA_INTERVAL_S = 3600

# (minimum, maximum) in minutes, matching the Add/Edit server form.
INTERVAL_BOUNDS_MINUTES = {
    "status_interval_s": (1, 60),
    "counts_interval_s": (1, 1440),
    "metadata_interval_s": (5, 1440),
}

# The same bounds in seconds, which is what the database stores.
INTERVAL_BOUNDS_S = {
    name: (low * 60, high * 60)
    for name, (low, high) in INTERVAL_BOUNDS_MINUTES.items()
}
