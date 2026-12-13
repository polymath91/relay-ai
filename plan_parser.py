import re
from pathlib import Path

NON_PHASE_HEADINGS = {
    "objective", "overview", "goal", "summary", "context", "background",
    "architecture", "acceptance criteria", "implementation constraints",
    "constraints", "non-goals", "assumptions", "risks", "notes", "prerequisites",
    "testing strategy", "verification strategy", "deliverables", "references",
}


def _extract_verify_cmd(section_text: str) -> str:
    for line in section_text.splitlines():
        m = re.match(r"^\s*(?:[-*]\s*)?(?:\*\*)?Verify(?:\*\*)?:\s*`?(.+?)`?\s*$", line, re.I)
        if m:
            return m.group(1).strip().strip("`")
    return ""


def _extract_declared_files(section_text: str) -> list[str]:
    files: list[str] = []
    in_files_block = False
    for line in section_text.splitlines():
        stripped = line.strip()
        m_inline = re.match(r"^(?:[-*]\s*)?(?:\*\*)?Files(?:\*\*)?:\s*(.+)$", stripped, re.I)
        if m_inline:
            in_files_block = True
            raw = m_inline.group(1).strip()
            for token in re.findall(r"`([^`]+)`", raw):
                if "/" in token or "." in token:
                    files.append(token.strip())
            if not files:
                for part in raw.split(","):
                    cleaned = part.strip().strip("`").split(" ")[0].strip()
                    if ("/" in cleaned or "." in cleaned) and not cleaned.startswith("("):
                        files.append(cleaned)
            continue

        if in_files_block:
            if re.match(r"^(?:[-*]\s*)?(?:\*\*)?(?:Verify|Goal|Tasks|Acceptance)(?:\*\*)?:", stripped, re.I) or stripped.startswith("#"):
                in_files_block = False
                continue
            m_item = re.match(r"^[-*]\s+`?([^\s`]+)`?", stripped)
            if m_item:
                cand = m_item.group(1).strip().strip("`")
                if "/" in cand or "." in cand:
                    files.append(cand)
    return list(dict.fromkeys(files))


def _is_explicit_phase_title(title: str) -> bool:
    return bool(re.match(r"^(?:phase|milestone|stage|step)\s*\d+\b", title.strip(), re.I))


def _is_metadata_heading(title: str) -> bool:
    norm = re.sub(r"[^a-z0-9\s-]", "", title.lower()).strip()
    return norm in NON_PHASE_HEADINGS


def parse_markdown_plan(md_path: str) -> list[dict]:
    path = Path(md_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Markdown plan not found: {path}")

    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    raw_sections: list[dict] = []
    current_title = ""
    current_lines: list[str] = []

    for line in lines:
        m = re.match(r"^(#{2,3})\s+(.+)$", line.strip())
        if m:
            if current_title and "\n".join(current_lines).strip():
                body = "\n".join(current_lines).strip()
                raw_sections.append({
                    "title": current_title,
                    "content": body,
                    "verify_cmd": _extract_verify_cmd(body),
                    "files": _extract_declared_files(body),
                })
            current_title = m.group(2).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_title and "\n".join(current_lines).strip():
        body = "\n".join(current_lines).strip()
        raw_sections.append({
            "title": current_title,
            "content": body,
            "verify_cmd": _extract_verify_cmd(body),
            "files": _extract_declared_files(body),
        })

    # Prefer explicit Phase/Milestone sections so Objective/Acceptance Criteria are never treated as phases
    explicit = [s for s in raw_sections if _is_explicit_phase_title(s["title"])]
    chosen = explicit if explicit else [
        s for s in raw_sections
        if not _is_metadata_heading(s["title"]) and (s["verify_cmd"] or s["files"] or "- [ ]" in s["content"])
    ]
    if not chosen and raw_sections:
        chosen = [s for s in raw_sections if not _is_metadata_heading(s["title"])] or raw_sections

    if chosen:
        return [
            {
                "id": f"P{idx}",
                "title": s["title"],
                "content": s["content"],
                "verify_cmd": s["verify_cmd"],
                "files": s["files"],
            }
            for idx, s in enumerate(chosen, 1)
        ]

    tasks = [
        re.sub(r"^\s*[-*]\s*\[\s\]\s*", "", ln).strip()
        for ln in lines
        if re.match(r"^\s*[-*]\s*\[\s\]\s+.+", ln)
    ]
    if tasks:
        return [
            {
                "id": f"T{idx + 1}",
                "title": task[:80],
                "content": f"- [ ] {task}",
                "verify_cmd": "",
                "files": [],
                "checklist_item": task,
            }
            for idx, task in enumerate(tasks)
        ]

    return [{
        "id": "P1",
        "title": path.stem,
        "content": text.strip(),
        "verify_cmd": _extract_verify_cmd(text),
        "files": _extract_declared_files(text),
    }]


def mark_phase_complete_in_md(md_path: str, phase: dict, verify_note: str = ""):
    path = Path(md_path).expanduser().resolve()
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="replace")

    item = phase.get("checklist_item")
    if item:
        pattern = re.compile(r"^(\s*[-*]\s*)\[\s\](\s+" + re.escape(item) + r"\s*)$", re.MULTILINE)
        updated, count = pattern.subn(r"\1[x]\2", text, count=1)
        if count:
            path.write_text(updated, encoding="utf-8")
            return

    title = phase.get("title", "")
    if not title:
        return

    lines = text.splitlines()
    out_lines: list[str] = []
    in_target = False
    badge_added = False

    for ln in lines:
        hdr = re.match(r"^(#{2,3})\s+(.+)$", ln.strip())
        if hdr:
            if in_target and not badge_added and verify_note:
                out_lines.append(f"> Verified & Completed: `{verify_note}`")
                badge_added = True
            in_target = hdr.group(2).strip() == title
            out_lines.append(ln)
            continue

        if in_target:
            ln = re.sub(r"^(\s*[-*]\s*)\[\s\]", r"\1[x]", ln)
        out_lines.append(ln)

    if in_target and not badge_added and verify_note:
        out_lines.append(f"> Verified & Completed: `{verify_note}`")

    path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
