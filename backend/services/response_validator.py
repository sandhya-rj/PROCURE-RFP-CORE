"""Strict output validator for skill-controlled execution."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List


class OutputValidationError(ValueError):
    """Raised when generated output does not conform to skill output format."""


class ResponseValidator:
    BANNED_OPENERS = (
        "sure",
        "here's",
        "here is",
        "i found",
        "great",
    )

    def validate_output(self, output: Any, output_format: str) -> Any:
        fmt = (output_format or "").strip().lower()
        if not fmt:
            raise OutputValidationError("Missing output format.")

        if fmt == "agent_run_response":
            if not isinstance(output, dict):
                raise OutputValidationError("agent_run_response must be an object.")
            if "message" not in output:
                raise OutputValidationError("agent_run_response missing message.")
            if "opportunities" in output and not isinstance(output.get("opportunities"), list):
                raise OutputValidationError("opportunities must be a list.")
            return output

        if fmt == "json_object":
            parsed = self._coerce_json_object(output)
            return parsed

        if fmt == "strategic_analysis_text":
            text = self._coerce_text(output)
            self._assert_no_generic_language(text)
            required_sections = ["ASSUMPTIONS", "ANALYSIS", "RISKS", "RECOMMENDATIONS"]
            for section in required_sections:
                if f"{section}:" not in text:
                    raise OutputValidationError(f"Missing section {section}.")
            return text

        if fmt == "execution_checklist":
            text = self._coerce_text(output)
            self._assert_no_generic_language(text)
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            numbered = [line for line in lines if re.match(r"^\d+\.\s+\S", line)]
            if len(numbered) < 5:
                raise OutputValidationError("Checklist must contain at least 5 numbered steps.")
            return "\n".join(numbered)

        raise OutputValidationError(f"Unsupported output format: {output_format}")

    def _coerce_json_object(self, output: Any) -> Dict[str, Any]:
        if isinstance(output, dict):
            return output
        if isinstance(output, str):
            try:
                parsed = json.loads(output)
            except json.JSONDecodeError as exc:
                raise OutputValidationError("Output is not valid JSON.") from exc
            if not isinstance(parsed, dict):
                raise OutputValidationError("JSON output must be an object.")
            return parsed
        raise OutputValidationError("json_object output must be dict or JSON string.")

    def _coerce_text(self, output: Any) -> str:
        if isinstance(output, str):
            text = output.strip()
            if not text:
                raise OutputValidationError("Output text is empty.")
            return text
        raise OutputValidationError("Text output must be a string.")

    def _assert_no_generic_language(self, text: str) -> None:
        lowered = text.lower().strip()
        for opener in self.BANNED_OPENERS:
            if lowered.startswith(opener):
                raise OutputValidationError("Output starts with disallowed generic language.")
