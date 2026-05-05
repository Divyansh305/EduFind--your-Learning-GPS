"""Minimal replacement for distutils.version."""

from __future__ import annotations

import re
from functools import total_ordering


_split_re = re.compile(r"(\d+|[a-zA-Z]+|\.)")


def _parse_components(value: str):
    components = []
    for part in _split_re.findall(value):
        if part == ".":
            continue
        if part.isdigit():
            components.append(int(part))
        else:
            components.append(part.lower())
    return components


@total_ordering
class LooseVersion:
    def __init__(self, vstring: str):
        self.vstring = str(vstring)
        self.version = _parse_components(self.vstring)

    def __str__(self) -> str:
        return self.vstring

    def __repr__(self) -> str:
        return f"LooseVersion('{self.vstring}')"

    def _coerce_other(self, other):
        if isinstance(other, LooseVersion):
            return other.version
        return LooseVersion(str(other)).version

    def __eq__(self, other):
        return self.version == self._coerce_other(other)

    def __lt__(self, other):
        return self.version < self._coerce_other(other)
