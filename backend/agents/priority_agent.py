from langchain_core.messages import HumanMessage

from agents.llm import llm
from agents.prompts import PRIORITY_PROMPT
from agents.json_parser import parse_llm_json, AIInvalidJSONError, AIValidationError
from app.schemas.ai_validation import PriorityOutput


def priority_agent(state):
    """
    Priority Intelligence Agent

    Responsibilities:
    - Determine ticket priority
    - Explain why the priority was chosen

    Input:
        - title
        - description
        - category
        - subcategory

    Output:
        - priority
        - priority_reason
    """

    title = state["title"]
    description = state["description"]

    category = state.get("category", "Other")
    subcategory = state.get("subcategory", "General")

    prompt = f"""
{PRIORITY_PROMPT}

Ticket Title:
{title}

Ticket Description:
{description}

Detected Category:
{category}

Detected Subcategory:
{subcategory}
"""

    response = llm.invoke(
        [HumanMessage(content=prompt)]
    )

    try:
        result = parse_llm_json(response.content, PriorityOutput)
    except (AIInvalidJSONError, AIValidationError) as e:
        # Log the error but don't expose details
        import logging
        logging.getLogger(__name__).warning(f"AI priority analysis validation failed: {e}")
        # Return defaults
        result = {
            "priority": "Medium",
            "priority_reason": "Default priority assigned (AI validation failed).",
        }

    return {

        "priority": result.get(
            "priority",
            "Medium"
        ),

        "priority_reason": result.get(
            "priority_reason",
            "Default priority assigned."
        ),

        "messages": [response],
    }