# -*- coding: utf-8 -*-
"""Which archive the current request reads.

public is the Dropbox catalog cached on this PC.
local is the configured archive. ssd selects the private working directory, and only when this PC has storage.yaml.
The default stays local so existing calls keep reading the lab archive.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

# One request, one archive. The router sets this and resets it on the way out.
CURRENT: ContextVar[str] = ContextVar("lab_source", default="local")


def current() -> str:
    """'public', 'local' or 'ssd' for the request that is running now."""
    return CURRENT.get()


def set_current(source: str) -> Token[str]:
    """Remember the archive until reset."""
    return CURRENT.set(source)
