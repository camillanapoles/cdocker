"""Zero-dependency pure-Python YAML 1.2 subset parser for compose.yaml files."""

from __future__ import annotations

import os
import re
from typing import Any

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:-|-)([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def interpolate_env(value: str, env: dict[str, str] | None = None) -> str:
    """Expand ${VAR}, ${VAR:-default}, ${VAR-default}, and $VAR."""
    source = os.environ if env is None else env

    def _repl(match: re.Match[str]) -> str:
        if match.group(4):
            return source.get(match.group(4), "")
        var = match.group(1)
        op = match.group(2)
        default = match.group(3) or ""
        val = source.get(var)
        if op == ":-":
            return val if val else default
        if op == "-":
            return val if val is not None else default
        return val or ""

    return _ENV_RE.sub(_repl, value)


def _strip_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single and (idx == 0 or line[idx - 1] != "\\"):
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx].rstrip()
    return line.rstrip()


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s or s in ("null", "~", "Null", "NULL"):
        return None
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        inner = s[1:-1]
        if s.startswith('"'):
            inner = inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return inner
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in _split_inline(inner)]
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for part in _split_inline(inner):
            k, _, v = part.partition(":")
            out[str(_parse_scalar(k.strip()))] = _parse_scalar(v.strip())
        return out
    try:
        if s.startswith("0x"):
            return int(s, 16)
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


def _split_inline(text: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    in_s = False
    in_d = False
    for ch in text:
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif not in_s and not in_d:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                items.append("".join(buf).strip())
                buf = []
                continue
        buf.append(ch)
    if buf:
        items.append("".join(buf).strip())
    return items


def _find_colon(text: str) -> int:
    in_s = False
    in_d = False
    for idx, ch in enumerate(text):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == ":" and not in_s and not in_d:
            if idx + 1 == len(text) or text[idx + 1].isspace():
                return idx
    return -1


def parse_yaml(text: str) -> Any:
    """Parse a YAML 1.2 subset (mappings, sequences, scalars, multiline |/>, anchors)."""
    raw_lines = text.splitlines()
    lines: list[tuple[int, str]] = []
    for raw in raw_lines:
        cleaned = _strip_comment(raw)
        if not cleaned.strip() or cleaned.strip() in ("---", "..."):
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    if not lines:
        return {}

    anchors: dict[str, Any] = {}

    def _extract_anchor(val_str: str) -> tuple[str | None, str]:
        if val_str.startswith("&"):
            parts = val_str.split(None, 1)
            name = parts[0][1:]
            rest = parts[1] if len(parts) > 1 else ""
            return name, rest
        return None, val_str

    def _parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(lines):
            return None, idx
        indent, content = lines[idx]
        if content.startswith("- ") or content == "-":
            return _parse_seq(idx, indent)
        if _find_colon(content) != -1:
            return _parse_map(idx, indent)
        return _parse_scalar(content), idx + 1

    def _parse_seq(idx: int, seq_indent: int) -> tuple[list[Any], int]:
        arr: list[Any] = []
        while idx < len(lines):
            indent, content = lines[idx]
            if indent < seq_indent or not (content.startswith("- ") or content == "-"):
                break
            if indent > seq_indent:
                break
            rest = content[1:].strip()
            if not rest:
                if idx + 1 < len(lines) and lines[idx + 1][0] > seq_indent:
                    val, idx = _parse_block(idx + 1, lines[idx + 1][0])
                    arr.append(val)
                else:
                    arr.append(None)
                    idx += 1
                continue
            colon = _find_colon(rest)
            if colon != -1:
                # Inline map item inside sequence: - key: val
                fake_indent = seq_indent + 2
                lines[idx] = (fake_indent, rest)
                val, idx = _parse_map(idx, fake_indent)
                arr.append(val)
            elif rest.startswith("*"):
                arr.append(anchors.get(rest[1:]))
                idx += 1
            else:
                arr.append(_parse_scalar(rest))
                idx += 1
        return arr, idx

    def _parse_map(idx: int, map_indent: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        while idx < len(lines):
            indent, content = lines[idx]
            if indent < map_indent:
                break
            if content.startswith("- ") or content == "-":
                break
            colon = _find_colon(content)
            if colon == -1:
                break
            key = str(_parse_scalar(content[:colon].strip()))
            rest = content[colon + 1:].strip()
            anchor_name, rest = _extract_anchor(rest)

            if key == "<<" and rest.startswith("*"):
                merged = anchors.get(rest[1:], {})
                if isinstance(merged, dict):
                    mapping.update(merged)
                idx += 1
                continue

            if rest in ("|", "|-", ">", ">-"):
                block_lines: list[str] = []
                idx += 1
                block_indent = lines[idx][0] if idx < len(lines) else map_indent + 2
                while idx < len(lines) and lines[idx][0] >= block_indent:
                    block_lines.append(lines[idx][1])
                    idx += 1
                val: Any = ("\n" if rest.startswith("|") else " ").join(block_lines)
            elif not rest:
                if idx + 1 < len(lines) and lines[idx + 1][0] > map_indent:
                    val, idx = _parse_block(idx + 1, lines[idx + 1][0])
                elif idx + 1 < len(lines) and lines[idx + 1][0] == map_indent and (
                    lines[idx + 1][1].startswith("- ") or lines[idx + 1][1] == "-"
                ):
                    val, idx = _parse_seq(idx + 1, map_indent)
                else:
                    val = None
                    idx += 1
            elif rest.startswith("*"):
                val = anchors.get(rest[1:])
                idx += 1
            else:
                val = _parse_scalar(rest)
                idx += 1

            if anchor_name:
                anchors[anchor_name] = val
            mapping[key] = val
        return mapping, idx

    result, _ = _parse_block(0, lines[0][0])
    return result


def resolve_env_recursive(obj: Any, env: dict[str, str] | None = None) -> Any:
    if isinstance(obj, str):
        return interpolate_env(obj, env)
    if isinstance(obj, list):
        return [resolve_env_recursive(x, env) for x in obj]
    if isinstance(obj, dict):
        return {k: resolve_env_recursive(v, env) for k, v in obj.items()}
    return obj
