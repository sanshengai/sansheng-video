"""Guarded, reversible edits of native sources. Each commit creates a sibling."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from production_timeline import encoded, nonempty, validate_source
from series_director import fields, validate_style


def load(path):
    return json.loads(Path(path).read_bytes())


def fingerprint(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def atomic(path, content, validator=None):
    """Publish with no replacement, even if another writer won the race."""
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, suffix=".json", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(encoded(content).encode())
            stream.flush()
            os.fsync(stream.fileno())
            if validator:
                validator(tmp)
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def validate(path, route, profile):
    if route == "style":
        validate_style(load(path))
    elif route == "B":
        validate_source(path)
    elif route == "C":
        from validate_edl import assert_valid_edl
        assert_valid_edl(load(path), edl_path=str(path), require_coverage=True, require_source_exists=True)
    elif route == "A":
        from assemble_shot_requests import load as shots
        if not shots(path, profile)["shots"]:
            raise ValueError("empty shots")
    else:
        raise ValueError("unknown route")


def locate(parent, token):
    if isinstance(parent, list):
        if token.startswith("@"):
            matches = [i for i, row in enumerate(parent) if isinstance(row, dict)
                       and row.get("id") == token[1:]]
            if len(matches) == 1:
                return matches[0]
        elif token.isdecimal() and int(token) < len(parent):
            return int(token)
    elif isinstance(parent, dict) and token in parent:
        return token
    raise ValueError(f"missing or ambiguous target {token}")


def apply(source, operations, reverse=False):
    if not isinstance(operations, list) or not operations:
        raise ValueError("empty changes")
    updated = deepcopy(source)
    for change in reversed(operations) if reverse else operations:
        fields(change, ("path", "before", "after"))
        path = change["path"]
        if not isinstance(path, list) or not path or any(not isinstance(k, str) or not k for k in path):
            raise ValueError("path must be a list of keys, indices or @ids")
        parent = updated
        for token in path[:-1]:
            parent = parent[locate(parent, token)]
        key = locate(parent, path[-1])
        before, after = change["before"], change["after"]
        if reverse:
            before, after = after, before
        if encoded(parent[key]) != encoded(before) or encoded(before) == encoded(after):
            raise ValueError(f"stale or empty change at {path}")
        parent[key] = deepcopy(after)
    return updated


def revise(source, patch, out, action="edit"):
    source, out = Path(source).resolve(), Path(out).absolute()
    if out.parent.resolve() != source.parent or out.suffix != ".json" or out.is_symlink():
        raise ValueError("write a new sibling .json to keep relative dependencies stable")
    fields(patch, ("route", "base", "reason", "changes"), ("profile", "result"))
    nonempty(patch["reason"], "revision reason")
    route = patch["route"]
    original = load(source)
    reverse = action == "undo"
    expected = "result" if reverse else "base"
    if patch.get(expected) != fingerprint(original):
        raise ValueError("stale revision base")
    updated = apply(original, patch["changes"], reverse)
    if fingerprint(updated) == fingerprint(original):
        raise ValueError("empty transaction")
    if route == "style" and updated["version"] == original["version"]:
        raise ValueError("change the template version together with its rules")
    if reverse or action == "redo" or "result" in patch:
        if fingerprint(updated) != patch.get("base" if reverse else "result"):
            raise ValueError("history mismatch")
    if encoded(apply(updated, patch["changes"], not reverse)) != encoded(original):
        raise ValueError("irreversible revision")
    history = {**patch, "result": fingerprint(original if reverse else updated)}
    def check(candidate):
        validate(candidate, route, patch.get("profile", "legacy"))
        if fingerprint(load(source)) != patch[expected]:
            raise ValueError("source changed during revision")
    atomic(out, updated, check)
    return history
