
def build_system_prompt(tool_catalog):
    """Put the tool list into the system prompt."""
    return SYSTEM_PROMPT.format(tools=tool_catalog)


# ---------------------------------------------------------------------------
# INPUT PROMPT
# ---------------------------------------------------------------------------
INPUT_PROMPT = """GOAL: Find a {role} job{city_part} for the candidate, align the resume to the
best matching job description, and prepare an application. Ask the candidate before submitting.

Role wanted: {role}
City wanted: {city}

Candidate resume (the ONLY source of facts about the candidate):
<resume>
{resume}
</resume>
"""


def build_input_prompt(role, city, resume_text):
    """Build the input prompt (the goal) for one run."""
    city = (city or "").strip()
    city_part = f" in {city}" if city and city.lower() not in ("any", "all") else ""
    return INPUT_PROMPT.format(role=role.strip(), city=city or "any",
                               city_part=city_part, resume=resume_text.strip())
