"""Fields `get` and `query` read from an object: bcome's own names, or JSONPath into it (D47)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from jsonpath_ng import parse as jsonpath_parse
from jsonpath_ng.jsonpath import JSONPath

from bcome.errors import UsageError
from bcome.k8s.model import Container, Resource, Status, age_since

BCOME_FIELDS = ("path", "name", "kind", "namespace", "env", "status", "health", "reason", "since", "age")
_HINT = (f"A field is one of bcome's ({', '.join(BCOME_FIELDS)}) or JSONPath into the object, "
         "as kubectl writes it: .spec.replicas, {.metadata.labels}, .spec.containers[*].image")


@dataclass(frozen=True)
class Field:
    text: str  # as typed: the key it is reported under
    path: JSONPath | None  # None for one of bcome's own fields


def compile_field(text: str) -> Field:
    if text in BCOME_FIELDS:
        return Field(text, None)
    expression = text.strip()
    if expression.startswith("{") and expression.endswith("}"):
        expression = expression[1:-1].strip()
    expression = expression.lstrip("$").lstrip(".")
    if not expression:
        raise UsageError(f"'{text}' isn't a field", hint=_HINT)
    try:
        return Field(text, jsonpath_parse(expression))
    except Exception as exc:  # jsonpath-ng raises several kinds of parse error
        raise UsageError(f"'{text}' isn't a field: {exc}", hint=_HINT) from None


def compile_fields(texts: list[str]) -> list[Field]:
    return [compile_field(t) for t in texts]


@dataclass(frozen=True)
class Subject:
    """What a field is read from: an object (or a container) at a path."""

    path: str
    raw: dict[str, Any]
    kind: str
    name: str
    namespace: str
    env: str
    status: Status
    created: Any = None

    @classmethod
    def of_resource(cls, path: str, r: Resource, env: str) -> Subject:
        return cls(path, r.raw, r.kind.name, r.name, r.namespace, env, r.status, r.metadata.get("creationTimestamp"))

    @classmethod
    def of_container(cls, path: str, c: Container, env: str) -> Subject:
        return cls(path, c.spec, "Container", c.name, c.pod.namespace, env, c.status,
                   c.pod.metadata.get("creationTimestamp"))


def value(field: Field, subject: Subject, now: datetime) -> Any:
    """A field's value: one match is the value, several a list, none None."""
    if field.path is not None:
        matches = [m.value for m in field.path.find(subject.raw)]
        return None if not matches else matches[0] if len(matches) == 1 else matches
    own: dict[str, Any] = {
        "path": subject.path, "name": subject.name, "kind": subject.kind, "namespace": subject.namespace,
        "env": subject.env, "status": subject.status.text, "health": subject.status.health.value,
        "reason": subject.status.reason, "since": subject.status.since.isoformat() if subject.status.since else None,
        "age": age_since(subject.created, now),
    }
    return own[field.text]
