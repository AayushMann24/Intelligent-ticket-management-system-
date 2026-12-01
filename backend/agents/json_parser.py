import json
import re
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

from app.utils.exceptions import (
    AIInvalidJSONError,
    AIValidationError,
)

T = TypeVar("T", bound=BaseModel)


def parse_llm_json(response: str, schema: Type[T] | None = None) -> dict:
    """
    Safely extracts JSON from an LLM response.

    Handles:
    - Plain JSON
    - Markdown code blocks
    - Extra explanatory text
    - Invalid responses

    Returns an empty dictionary if parsing fails.
    Raises AIInvalidJSONError if parsing fails and no schema provided.
    Raises AIValidationError if schema validation fails.
    """

    if not response:
        if schema:
            raise AIValidationError("Empty AI response")
        return {}

    response = response.strip()

    # ----------------------------------------
    # Remove markdown code fences
    # ----------------------------------------

    response = re.sub(r"^```json", "", response, flags=re.IGNORECASE)
    response = re.sub(r"^```", "", response)
    response = re.sub(r"```$", "", response)

    response = response.strip()

    # ----------------------------------------
    # Try direct JSON
    # ----------------------------------------

    try:
        parsed = json.loads(response)
    except Exception as e:
        # ----------------------------------------
        # Try extracting the first JSON object
        # ----------------------------------------

        match = re.search(r"\{.*\}", response, re.DOTALL)

        if match:
            try:
                parsed = json.loads(match.group())
            except Exception:
                if schema:
                    raise AIInvalidJSONError(f"Failed to parse JSON from AI response: {e}")
                return {}
        else:
            if schema:
                raise AIInvalidJSONError(f"No valid JSON found in AI response: {e}")
            return {}

    # Validate against schema if provided
    if schema:
        try:
            validated = schema(**parsed)
            return validated.model_dump()
        except ValidationError as e:
            raise AIValidationError(f"AI response validation failed: {e}")

    return parsed


def validate_ai_output(response: str, schema: Type[T]) -> T:
    """
    Parse and validate AI response against a Pydantic schema.

    Raises:
        AIInvalidJSONError: If response cannot be parsed as JSON
        AIValidationError: If parsed JSON fails schema validation
    """
    parsed = parse_llm_json(response, schema)
    return schema(**parsed)