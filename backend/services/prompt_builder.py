"""Prompt builder with strict skill-first hierarchy."""

from __future__ import annotations

from typing import List

from backend.services.skill_loader import SkillConfig


class PromptBuilder:
    def build_final_prompt(self, skill: SkillConfig, user_input: str) -> str:
        identity_block = self._identity_block(skill)
        strict_output_rules = self._output_rules_block(skill)
        execution_constraints = self._constraints_block(skill)

        return "\n\n".join(
            [
                identity_block,
                strict_output_rules,
                execution_constraints,
                f"[USER_INPUT]\n{(user_input or '').strip()}",
            ]
        )

    def _identity_block(self, skill: SkillConfig) -> str:
        lines = [
            "[SKILL_IDENTITY_BLOCK]",
            f"ROLE: {skill.role}",
            f"OBJECTIVE: {skill.objective}",
            f"INPUT_FORMAT: {skill.input_format}",
            f"TONE: {skill.tone}",
        ]
        return "\n".join(lines)

    def _output_rules_block(self, skill: SkillConfig) -> str:
        lines: List[str] = [
            "[STRICT_OUTPUT_RULES]",
            f"OUTPUT_FORMAT: {skill.output_format}",
            "DO NOT use conversational openers.",
            "DO NOT mix formats.",
        ]
        for rule in skill.rules:
            lines.append(f"RULE: {rule}")
        return "\n".join(lines)

    def _constraints_block(self, skill: SkillConfig) -> str:
        lines = ["[EXECUTION_CONSTRAINTS]"]
        for constraint in skill.constraints:
            lines.append(f"CONSTRAINT: {constraint}")
        lines.append("CONSTRAINT: If output does not match OUTPUT_FORMAT, regenerate.")
        return "\n".join(lines)
