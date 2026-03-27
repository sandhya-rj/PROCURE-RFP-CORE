"""Strict skill loader for execution-layer behavior overrides."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


REQUIRED_FIELDS = {
    "ROLE",
    "OBJECTIVE",
    "INPUT_FORMAT",
    "OUTPUT_FORMAT",
    "RULES",
    "CONSTRAINTS",
}


@dataclass(frozen=True)
class SkillConfig:
    skill_id: str
    role: str
    objective: str
    input_format: str
    output_format: str
    rules: List[str]
    constraints: List[str]
    relevance_keywords: List[str]
    tone: str
    use_backend: bool
    backend_handler: str | None


class SkillLoadError(ValueError):
    """Raised when a skill file is missing or invalid."""


class SkillLoader:
    def __init__(self, skills_dir: str | Path) -> None:
        self.skills_dir = Path(skills_dir)

    def load_skill(self, skill_id: str) -> SkillConfig:
        if not skill_id or not skill_id.strip():
            raise SkillLoadError("Skill id is required.")

        path = self.skills_dir / f"{skill_id.strip()}.skill.md"
        if not path.exists():
            raise SkillLoadError(f"Skill file not found: {path.name}")

        content = path.read_text(encoding="utf-8")
        parsed = self._parse_fields(content)
        missing = sorted(REQUIRED_FIELDS - set(parsed))
        if missing:
            raise SkillLoadError(f"Skill is missing required fields: {', '.join(missing)}")

        output_format = parsed["OUTPUT_FORMAT"].strip()
        if not output_format:
            raise SkillLoadError("Skill missing output_format.")

        rules = self._parse_list(parsed.get("RULES", ""))
        constraints = self._parse_list(parsed.get("CONSTRAINTS", ""))
        relevance_keywords = [k.strip().lower() for k in parsed.get("RELEVANCE_KEYWORDS", "").split(",") if k.strip()]

        use_backend = parsed.get("USE_BACKEND", "false").strip().lower() == "true"
        backend_handler = parsed.get("BACKEND_HANDLER", "").strip() or None

        if use_backend and not backend_handler:
            raise SkillLoadError("Skill requires BACKEND_HANDLER when USE_BACKEND is true.")

        return SkillConfig(
            skill_id=skill_id.strip(),
            role=parsed["ROLE"].strip(),
            objective=parsed["OBJECTIVE"].strip(),
            input_format=parsed["INPUT_FORMAT"].strip(),
            output_format=output_format,
            rules=rules,
            constraints=constraints,
            relevance_keywords=relevance_keywords,
            tone=parsed.get("TONE", "strict").strip() or "strict",
            use_backend=use_backend,
            backend_handler=backend_handler,
        )

    def _parse_fields(self, content: str) -> Dict[str, str]:
        fields: Dict[str, str] = {}
        current_key: str | None = None
        multiline: Dict[str, List[str]] = {}

        for raw_line in content.splitlines():
            line = raw_line.rstrip()
            if not line.strip():
                continue

            if ":" in line and not line.lstrip().startswith("-"):
                key, value = line.split(":", 1)
                key = key.strip().upper()
                value = value.strip()
                current_key = key
                if value:
                    fields[key] = value
                else:
                    multiline.setdefault(key, [])
                continue

            if current_key is None:
                continue

            multiline.setdefault(current_key, []).append(line.strip())

        for key, lines in multiline.items():
            if key in fields:
                continue
            fields[key] = "\n".join(lines).strip()

        return fields

    def _parse_list(self, value: str) -> List[str]:
        out: List[str] = []
        for line in value.splitlines():
            normalized = line.strip()
            if normalized.startswith("-"):
                normalized = normalized[1:].strip()
            if normalized:
                out.append(normalized)
        return out
