"""Zero-dependency YAML 1.2 subset parser + .env interpolation for compose.yaml."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?])([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def load_dotenv(path: Path) -> dict[str, str]:
    """Parse a .env file into a key-value dict."""
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
            v = v[1:-1]
        env[k] = v
    return env


def interpolate_env(text: str, env: dict[str, str]) -> str:
    """Expand ${VAR}, ${VAR:-default}, ${VAR-default}, $VAR in compose strings."""
    def _repl(m: re.Match[str]) -> str:
        if m.group(4):
            return env.get(m.group(4), os.environ.get(m.group(4), ""))
        name = m.group(1)
        op = m.group(2)
        default = m.group(3) or ""
        val = env.get(name, os.environ.get(name))
        if op == ":-":
            return val if val else default
        if op == "-":
            return val if val is not None else default
        if op in (":?", "?"):
            if not val:
                raise ValueError(f"Required environment variable '{name}': {default}")
            return val
        return val if val is not None else ""

    return _VAR_RE.sub(_repl, text)


def _strip_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "#" and not in_sq and not in_dq:
            if i == 0 or line[i - 1].isspace():
                return line[:i].rstrip()
    return line.rstrip()


def _parse_scalar(val: str) -> Any:
    val = val.strip()
    if val == "" or val in ("null", "~", "Null", "NULL"):
        return None
    if val in ("true", "True", "TRUE"):
        return True
    if val in ("false", "False", "FALSE"):
        return False
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(x) for x in _split_flow(inner)]
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for item in _split_flow(inner):
            if ":" in item:
                k, v = item.split(":", 1)
                out[str(_parse_scalar(k))] = _parse_scalar(v)
        return out
    try:
        if val.startswith("0") and len(val) > 1 and val.isdigit():
            return val
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        return val


def _split_flow(inner: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    in_sq = False
    in_dq = False
    for ch in inner:
        if ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == '"' and not in_sq:
            in_dq = not in_dq
        elif not in_sq and not in_dq:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
                continue
        cur.append(ch)
    if cur:
        parts.append("".join(cur).strip())
    return parts


def parse_yaml(text: str) -> Any:
    """Parse a YAML string into Python objects (uses PyYAML if available, else built-in)."""
    try:
        import yaml  # type: ignore
        return yaml.safe_load(text)
    except ImportError:
        pass

    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        cleaned = _strip_comment(raw)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((indent, cleaned.strip()))

    if not lines:
        return {}

    def parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(lines):
            return {}, idx
        indent, content = lines[idx]
        if content.startswith("- ") or content == "-":
            return parse_seq(idx, indent)
        return parse_map(idx, indent)

    def parse_seq(idx: int, seq_indent: int) -> tuple[list[Any], int]:
        items: list[Any] = []
        while idx < len(lines):
            indent, content = lines[idx]
            if indent < seq_indent or not (content.startswith("- ") or content == "-"):
                break
            rest = content[1:].strip() if content == "-" else content[2:].strip()
            if not rest:
                idx += 1
                if idx < len(lines) and lines[idx][0] > indent:
                    val, idx = parse_block(idx, lines[idx][0])
                    items.append(val)
                else:
                    items.append(None)
                continue
            # Inline "- key: val" mapping inside sequence
            if ":" in rest and not rest.startswith(('"', "'", "{", "[")):
                k_part, _, v_part = rest.partition(":")
                if v_part == "" or v_part.startswith(" "):
                    k = str(_parse_scalar(k_part))
                    v_str = v_part.strip()
                    item_map: dict[str, Any] = {}
                    idx += 1
                    if v_str:
                        item_map[k] = _parse_scalar(v_str)
                    elif idx < len(lines) and lines[idx][0] > indent:
                        item_map[k], idx = parse_block(idx, lines[idx][0])
                    else:
                        item_map[k] = None
                    if idx < len(lines) and lines[idx][0] > indent:
                        extra, idx = parse_map(idx, lines[idx][0])
                        item_map.update(extra)
                    items.append(item_map)
                    continue
            items.append(_parse_scalar(rest))
            idx += 1
        return items, idx

    def parse_map(idx: int, map_indent: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        while idx < len(lines):
            indent, content = lines[idx]
            if indent < map_indent or content.startswith("- ") or content == "-":
                break
            if ":" not in content:
                idx += 1
                continue
            k_part, _, v_part = content.partition(":")
            key = str(_parse_scalar(k_part))
            v_str = v_part.strip()
            idx += 1
            if v_str in ("|", "|-", ">", ">-"):
                block_lines: list[str] = []
                block_indent = None
                while idx < len(lines) and lines[idx][0] > indent:
                    if block_indent is None:
                        block_indent = lines[idx][0]
                    block_lines.append(lines[idx][1])
                    idx += 1
                mapping[key] = ("\n" if v_str.startswith("|") else " ").join(block_lines)
            elif v_str:
                mapping[key] = _parse_scalar(v_str)
            elif idx < len(lines) and lines[idx][0] > indent:
                val, idx = parse_block(idx, lines[idx][0])
                mapping[key] = val
            else:
                mapping[key] = None
        return mapping, idx

    result, _ = parse_block(0, lines[0][0])
    return result
