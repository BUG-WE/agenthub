"""Unified diff parsing and application.

Self-contained implementation (no external dependency). Supports:

* Multi-file diffs (`diff --git a/x b/y` and bare `--- a/x` + `+++ b/y` blocks).
* Standard hunk headers `@@ -a,b +c,d @@`.
* Fuzzy matching with configurable ±N line offset to tolerate small drift in
  the base file (line numbers may not exactly line up after edits).
* Conflict reporting: every failed hunk is returned with the reason so the
  caller can render conflict markers and offer a .rej-style fallback.

Out of scope (intentionally): binary diffs, rename/copy detection, mode bits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(slots=True)
class Hunk:
    header: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str] = field(default_factory=list)  # each retains the +/-/space prefix


@dataclass(slots=True)
class FileDiff:
    old_path: str
    new_path: str
    hunks: list[Hunk] = field(default_factory=list)


@dataclass(slots=True)
class HunkResult:
    file: str
    header: str
    success: bool
    applied_at: int | None  # 1-based line where the hunk was applied (after offset)
    offset: int  # actual line offset applied (positive = pushed down, negative = up)
    reason: str | None  # populated when success is False


@dataclass(slots=True)
class PatchResult:
    patched_text: str
    successful_hunks: list[HunkResult]
    failed_hunks: list[HunkResult]
    rej_text: str  # collected failed hunks in .rej-style format

    @property
    def fully_applied(self) -> bool:
        return not self.failed_hunks


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    """Parse a unified diff string into a list of FileDiff entries.

    Tolerant: malformed or extra lines outside hunks are skipped. A diff can
    omit `diff --git` headers and rely on `---`/`+++` alone.
    """
    lines = (diff_text or "").split("\n")
    files: list[FileDiff] = []
    current: FileDiff | None = None
    current_hunk: Hunk | None = None
    i = 0

    def open_file(old: str, new: str) -> None:
        nonlocal current, current_hunk
        current = FileDiff(old_path=_strip_ab_prefix(old), new_path=_strip_ab_prefix(new))
        files.append(current)
        current_hunk = None

    while i < len(lines):
        line = lines[i]

        if line.startswith("diff --git "):
            parts = line.split()
            old = parts[2] if len(parts) > 2 else ""
            new = parts[3] if len(parts) > 3 else old
            open_file(old, new)
            i += 1
            continue

        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = line[4:].strip().split("\t", 1)[0]
            new = lines[i + 1][4:].strip().split("\t", 1)[0]
            if current is None or current.hunks:
                open_file(old, new)
            else:
                current.old_path = _strip_ab_prefix(old)
                current.new_path = _strip_ab_prefix(new)
            i += 2
            continue

        match = _HUNK_HEADER_RE.match(line)
        if match:
            if current is None:
                open_file("", "")
            current_hunk = Hunk(
                header=line,
                old_start=int(match.group(1)),
                old_count=int(match.group(2) or 1),
                new_start=int(match.group(3)),
                new_count=int(match.group(4) or 1),
                lines=[],
            )
            current.hunks.append(current_hunk)  # type: ignore[union-attr]
            i += 1
            continue

        if current_hunk is not None and line and line[0] in " +-\\":
            # The `\\ No newline at end of file` marker is preserved but otherwise inert.
            current_hunk.lines.append(line)

        i += 1

    return files


def apply_file_diff(
    base_text: str,
    file_diff: FileDiff,
    *,
    offset_tolerance: int = 3,
) -> PatchResult:
    """Apply every hunk of ``file_diff`` to ``base_text``.

    Failed hunks are collected (not raised) so the caller can decide how to
    surface conflicts. Successfully applied hunks shift subsequent line
    positions; the next hunk is searched relative to the new cumulative offset.
    """
    base_lines = base_text.splitlines(keepends=False)
    line_ending = _detect_line_ending(base_text)
    successful: list[HunkResult] = []
    failed: list[HunkResult] = []
    rolling_offset = 0
    file_label = file_diff.new_path or file_diff.old_path or "(unknown)"

    for hunk in file_diff.hunks:
        old_block = [l[1:] for l in hunk.lines if l and l[0] in " -"]
        new_block = [l[1:] for l in hunk.lines if l and l[0] in " +"]

        # Expected 0-based start in base_lines (header is 1-based, may be 0 for empty file)
        expected = max(hunk.old_start - 1 + rolling_offset, 0)
        match_at = _find_match(base_lines, old_block, expected, offset_tolerance)

        if match_at is None:
            reason = _diagnose_failure(base_lines, old_block, expected)
            failed.append(
                HunkResult(
                    file=file_label,
                    header=hunk.header,
                    success=False,
                    applied_at=None,
                    offset=0,
                    reason=reason,
                )
            )
            continue

        # Splice: replace base_lines[match_at : match_at + len(old_block)] with new_block
        base_lines[match_at : match_at + len(old_block)] = new_block
        actual_offset = match_at - (hunk.old_start - 1)
        rolling_offset += len(new_block) - len(old_block)
        successful.append(
            HunkResult(
                file=file_label,
                header=hunk.header,
                success=True,
                applied_at=match_at + 1,
                offset=actual_offset,
                reason=None,
            )
        )

    patched_text = line_ending.join(base_lines)
    if base_text.endswith("\n"):
        patched_text += "\n"

    rej_text = _build_rej(file_diff, failed)
    return PatchResult(
        patched_text=patched_text,
        successful_hunks=successful,
        failed_hunks=failed,
        rej_text=rej_text,
    )


def apply_diff(
    base_text: str,
    diff_text: str,
    *,
    offset_tolerance: int = 3,
) -> PatchResult:
    """Convenience wrapper: parse the diff and apply the first file's hunks.

    For multi-file diffs the caller should iterate over ``parse_unified_diff``
    explicitly and pair each FileDiff with the right base content.
    """
    files = parse_unified_diff(diff_text)
    if not files:
        return PatchResult(
            patched_text=base_text,
            successful_hunks=[],
            failed_hunks=[],
            rej_text="",
        )
    return apply_file_diff(base_text, files[0], offset_tolerance=offset_tolerance)


def hunk_result_to_dict(result: HunkResult) -> dict[str, Any]:
    return {
        "file": result.file,
        "header": result.header,
        "success": result.success,
        "appliedAt": result.applied_at,
        "offset": result.offset,
        "reason": result.reason,
    }


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _strip_ab_prefix(path: str) -> str:
    if path.startswith("a/") or path.startswith("b/"):
        return path[2:]
    return path


def _detect_line_ending(text: str) -> str:
    # Preserve the input file's predominant line ending so the result is not
    # mangled when the agent writes back to a CRLF file.
    if "\r\n" in text:
        return "\r\n"
    return "\n"


def _find_match(
    base_lines: list[str],
    old_block: list[str],
    expected_index: int,
    tolerance: int,
) -> int | None:
    """Find where ``old_block`` matches in ``base_lines``.

    Search order: expected position first, then radiating outward to
    ``tolerance`` lines on either side. This keeps fuzzy matches close to where
    the diff expected them and minimises misapplied edits when there is
    duplicated content elsewhere in the file.
    """
    if not old_block:
        # Pure-addition hunk: apply exactly at expected_index (clamped).
        return min(max(expected_index, 0), len(base_lines))

    if len(old_block) > len(base_lines):
        return None

    def matches_at(index: int) -> bool:
        if index < 0 or index + len(old_block) > len(base_lines):
            return False
        for k, expected_line in enumerate(old_block):
            if base_lines[index + k] != expected_line:
                return False
        return True

    if matches_at(expected_index):
        return expected_index
    for delta in range(1, tolerance + 1):
        if matches_at(expected_index - delta):
            return expected_index - delta
        if matches_at(expected_index + delta):
            return expected_index + delta
    # Fall back to a full scan as a last resort — useful when the agent
    # generated context-only hunks against a heavily edited base.
    for index in range(len(base_lines) - len(old_block) + 1):
        if abs(index - expected_index) <= tolerance:
            continue  # already tried
        if matches_at(index):
            return index
    return None


def _diagnose_failure(base_lines: list[str], old_block: list[str], expected_index: int) -> str:
    if not old_block:
        return "无法定位插入点"
    sample = old_block[0]
    around = base_lines[max(0, expected_index - 2) : expected_index + 3]
    in_file = any(sample == line for line in base_lines)
    if not in_file:
        return f"基础文件中找不到上下文：{_truncate(sample, 60)}"
    if not around:
        return f"基础文件比预期短，缺少 line {expected_index + 1} 附近的内容"
    return f"line {expected_index + 1} 附近上下文不匹配"


def _truncate(text: str, limit: int) -> str:
    text = text.replace("\t", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _build_rej(file_diff: FileDiff, failed: list[HunkResult]) -> str:
    if not failed:
        return ""
    failed_headers = {r.header for r in failed}
    rej_lines: list[str] = []
    rej_lines.append(f"--- {file_diff.old_path or '/dev/null'}")
    rej_lines.append(f"+++ {file_diff.new_path or '/dev/null'}")
    for hunk in file_diff.hunks:
        if hunk.header not in failed_headers:
            continue
        rej_lines.append(hunk.header)
        rej_lines.extend(hunk.lines)
    return "\n".join(rej_lines) + "\n"
