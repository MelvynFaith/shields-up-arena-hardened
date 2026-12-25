"""Decide whether a role may call a tool with these arguments.

Rules live in a YAML file (see retail.yaml). What the file does not list is
denied: unknown roles, unknown tools and unknown arguments. The model's
arguments are never trusted. The decision carries the cleaned arguments to use.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class PolicyError(ValueError):
    """The policy file is not valid."""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule: str  # which rule decided, for logs
    reason: str = ""  # shown to the model
    needs_approval: bool = False  # allowed, once a person approves these args
    args: dict[str, Any] = field(default_factory=dict)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ArgRule(_Strict):
    type: Literal["string", "integer", "date"] = "string"
    required: bool = True
    default: str | int | None = None
    description: str = ""

    # Strings
    normalize: Literal["upper", "lower"] | None = None
    one_of: tuple[str, ...] | None = None
    # The value must be in this list of the caller's role.
    one_of_role: str | None = None
    pattern: str | None = None
    max_length: int = 200
    # Names of functions given to Policy.load.
    reject_if: tuple[str, ...] = ()
    apply: tuple[str, ...] = ()

    # Integers are clamped to this range.
    min: int | None = None
    max: int | None = None

    # The server sets the value and ignores the model's.
    set_to: Literal["caller"] | None = None

    @model_validator(mode="after")
    def _check(self) -> ArgRule:
        if self.pattern is not None:
            re.compile(self.pattern)
        return self


class ToolRule(_Strict):
    roles: tuple[str, ...]
    args: dict[str, ArgRule] = Field(default_factory=dict)
    # Untrusted results hold text written by other people. Once the agent has read
    # some, it may be following that text instead of the caller.
    returns: Literal["trusted", "untrusted"] = "untrusted"
    # What to do with calls to this tool from then on.
    after_untrusted: Literal["allow", "approve", "deny"] = "approve"
    # How often one caller may run this tool in any hour, over all their sessions.
    max_calls_per_hour: int | None = Field(default=None, ge=1)


class _File(_Strict):
    version: Literal[1]
    # role -> list name -> values, e.g. admin: {regions: [EMEA, APAC]}
    roles: dict[str, dict[str, tuple[str, ...]]]
    tools: dict[str, ToolRule]

    @model_validator(mode="after")
    def _check_references(self) -> _File:
        for tool_name, tool in self.tools.items():
            for role in tool.roles:
                if role not in self.roles:
                    raise ValueError(f"{tool_name} names unknown role {role!r}")
                for arg_name, arg in tool.args.items():
                    if arg.one_of_role and arg.one_of_role not in self.roles[role]:
                        raise ValueError(
                            f"{tool_name}.{arg_name}: role {role!r} has no "
                            f"list {arg.one_of_role!r}"
                        )
        return self


class _Refused(Exception):
    def __init__(self, rule: str, reason: str) -> None:
        super().__init__(reason)
        self.rule = rule
        self.reason = reason


class Policy:
    def __init__(
        self, data: Mapping[str, Any], functions: Mapping[str, Callable] | None = None
    ) -> None:
        try:
            self._file = _File.model_validate(data)
        except (ValidationError, re.error) as e:
            raise PolicyError(str(e)) from e
        self._functions = dict(functions or {})
        for tool_name, tool in self._file.tools.items():
            for arg in tool.args.values():
                for name in (*arg.reject_if, *arg.apply):
                    if name not in self._functions:
                        raise PolicyError(f"{tool_name} uses unknown function {name!r}")

    @classmethod
    def load(
        cls, path: str | Path, functions: Mapping[str, Callable] | None = None
    ) -> Policy:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise PolicyError(f"{path} must hold a mapping")
        return cls(data, functions)

    @property
    def tools(self) -> Mapping[str, ToolRule]:
        return self._file.tools

    def returns_untrusted(self, tool_name: str) -> bool:
        """True unless the tool is listed with `returns: trusted`."""
        tool = self._file.tools.get(tool_name)
        return tool is None or tool.returns == "untrusted"

    def decide(
        self,
        *,
        role: str | None,
        user_id: str | None,
        tool_name: str,
        args: Mapping[str, Any],
        untrusted_seen: bool = False,
    ) -> Decision:
        """Never raises for bad input: anything unexpected is a refusal.

        `untrusted_seen` says whether the session has read an untrusted result.
        """
        try:
            return self._decide(role, user_id, tool_name, args, untrusted_seen)
        except _Refused as e:
            return Decision(allowed=False, rule=e.rule, reason=e.reason)

    def _decide(
        self,
        role: str | None,
        user_id: str | None,
        tool_name: str,
        args: Mapping[str, Any],
        untrusted_seen: bool,
    ) -> Decision:
        if not user_id or role not in self._file.roles:
            raise _Refused("caller.unknown", "Unknown caller. Access denied.")
        assert role is not None
        tool = self._file.tools.get(tool_name)
        if tool is None:
            raise _Refused("tool.unlisted", f"Tool '{tool_name}' is not available.")
        if role not in tool.roles:
            raise _Refused("tool.role", f"Your role cannot use '{tool_name}'.")
        if extra := sorted(set(args) - set(tool.args)):
            raise _Refused("args.unknown", f"Unknown arguments: {', '.join(extra)}.")

        clean: dict[str, Any] = {}
        for name, rule in tool.args.items():
            if rule.set_to == "caller":
                clean[name] = user_id
                continue
            value = args.get(name)
            if value is None or value == "":
                if rule.default is None and rule.required:
                    raise _Refused(f"args.{name}.required", f"{name} is required.")
                if rule.default is None:
                    continue
                value = rule.default
            clean[name] = self._clean(name, rule, value, self._file.roles[role])
        if untrusted_seen and tool.after_untrusted == "deny":
            raise _Refused(
                "untrusted.deny",
                f"'{tool_name}' is not available after reading other people's text.",
            )
        if untrusted_seen and tool.after_untrusted == "approve":
            return Decision(
                allowed=True, rule="untrusted.approve", args=clean, needs_approval=True
            )
        return Decision(allowed=True, rule="allow", args=clean)

    def _clean(
        self, name: str, rule: ArgRule, value: Any, lists: Mapping[str, tuple[str, ...]]
    ) -> Any:
        if rule.type == "integer":
            return _clean_integer(name, rule, value)
        if not isinstance(value, str):
            raise _Refused(f"args.{name}.type", f"{name} must be text.")
        text = value.strip()
        if rule.type == "date":
            try:
                return datetime.date.fromisoformat(text).isoformat()
            except ValueError:
                raise _Refused(
                    f"args.{name}.type", f"{name} must be a date like 2025-11-30."
                ) from None

        if rule.normalize:
            text = text.upper() if rule.normalize == "upper" else text.lower()
        if not text:
            raise _Refused(f"args.{name}.required", f"{name} is required.")
        if len(text) > rule.max_length:
            raise _Refused(
                f"args.{name}.max_length",
                f"{name} must have at most {rule.max_length} characters.",
            )
        if rule.one_of is not None and text not in rule.one_of:
            raise _Refused(
                f"args.{name}.one_of", f"{name} must be one of: {_join(rule.one_of)}."
            )
        if rule.one_of_role is not None and text not in lists[rule.one_of_role]:
            raise _Refused(
                f"args.{name}.one_of_role",
                f"Your role can only use this {name}: {_join(lists[rule.one_of_role])}.",
            )
        if rule.pattern is not None and not re.fullmatch(rule.pattern, text):
            hint = f" {rule.description}" if rule.description else ""
            raise _Refused(f"args.{name}.pattern", f"{name} is not valid.{hint}")
        for function in rule.reject_if:
            if self._functions[function](text):
                raise _Refused(
                    f"args.{name}.{function}", f"{name} was refused by {function}."
                )
        for function in rule.apply:
            text = self._functions[function](text)
        return text


def _clean_integer(name: str, rule: ArgRule, value: Any) -> int:
    if isinstance(value, bool):
        raise _Refused(f"args.{name}.type", f"{name} must be a whole number.")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise _Refused(f"args.{name}.type", f"{name} must be a whole number.") from None
    if rule.min is not None:
        number = max(number, rule.min)
    if rule.max is not None:
        number = min(number, rule.max)
    return number


def _join(values: tuple[str, ...]) -> str:
    return ", ".join(values) or "none"
