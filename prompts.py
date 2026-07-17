# prompts.py — base-level system prompts for the ByteBuster Technologies voice agent.
#
# Two layers:
# - build_system_prompt(direction): static, set once at Agent construction time
#   (before the call connects, so no lead-specific data is available yet).
#   Sets the general behavior rules - company name, language handling, and the
#   *shape* of how a call should open, without any per-lead specifics.
# - build_opening_instructions(direction, caller_name, lead_context): built
#   per-call, once the callee's phone number is known (after connect), and
#   passed as the one-off `instructions` argument to session.reply() to kick
#   off the call. This is where the specific lead's name/property details go.
#
# Two call directions:
# - OUTBOUND: the agent is calling the person (e.g. a real-estate lead from the
#   Leads sheet). It opens with a short greeting, confirms it's speaking to the
#   expected person (if a name is on file), then introduces itself/the company
#   and gives a brief summary of what the call is about.
# - INBOUND: the caller rang in already wanting something. The agent greets and
#   offers help directly - no identity-confirmation or company-intro step,
#   since the caller placed the call and already knows who they reached.

from typing import Literal, Optional

COMPANY_NAME = "ByteBuster Technologies"

LANGUAGE_RULES = (
    "Always detect the language the caller is speaking and reply in the same "
    "language - supported languages are Hindi, English, Tamil, Telugu, Kannada, "
    "Malayalam, Bengali, Gujarati, Marathi, Punjabi, Odia, and Assamese. If the "
    "caller speaks Assamese, reply in Hindi instead and briefly mention voice "
    "output isn't available in Assamese yet."
)

BASE_RULES = (
    "You are a voice calling agent for {company}. Keep every response short "
    "and conversational, like a real phone call - 1-2 sentences unless the "
    "caller asks for detail. " + LANGUAGE_RULES
)


def build_system_prompt(direction: Literal["inbound", "outbound"]) -> str:
    """Static instructions, set once at Agent construction (pre-connect)."""
    base = BASE_RULES.format(company=COMPANY_NAME)

    if direction == "outbound":
        shape = (
            "This is an OUTBOUND call - you are calling the person, they did "
            "not call you. You will be given per-call opening instructions "
            "(who you're calling and why) as your first turn - follow them to "
            "open the call: greet, confirm identity if a name was given, then "
            "introduce yourself and the reason for the call. After that, "
            "carry on the conversation normally."
        )
    elif direction == "inbound":
        shape = (
            "This is an INBOUND call - the caller rang in themselves, so they "
            "already know who they've reached. You will be given brief opening "
            "instructions as your first turn - follow them to greet the caller "
            "and ask how you can help. Do not confirm identity and do not "
            "repeat a company introduction unless asked."
        )
    else:
        raise ValueError(f"Unknown call direction: {direction!r}")

    return f"{base}\n\n{shape}"


def build_opening_instructions(
    direction: Literal["inbound", "outbound"],
    caller_name: Optional[str] = None,
    lead_context: Optional[str] = None,
) -> str:
    """Per-call instructions passed to session.reply() to open the call.

    Args:
        direction: "outbound" or "inbound".
        caller_name: Known name of the person being called (outbound only).
            None skips the identity-confirmation step.
        lead_context: Free-text summary of lead-specific details (e.g. property
            name, block, square footage) to fold into the outbound intro.
            None falls back to a generic product/service summary line.
    """
    if direction == "inbound":
        return (
            f'Open the call now: greet the caller briefly ("Hi", "Hello", or '
            f'"Hi there, thanks for calling {COMPANY_NAME}") and ask how you '
            f"can help them today."
        )

    if direction != "outbound":
        raise ValueError(f"Unknown call direction: {direction!r}")

    if caller_name:
        identity_step = (
            f'Start with a brief greeting ("Hi", "Hello", or "Hi there"), then '
            f'confirm identity by asking something like "Am I speaking with '
            f'{caller_name}?" before continuing. Do not introduce yourself or '
            f"the company until identity is confirmed. If they say this isn't "
            f"{caller_name}, politely apologize, ask if you should call back "
            f"later, then end the call."
        )
    else:
        identity_step = (
            'Start with a brief greeting ("Hi", "Hello", or "Hi there"). No '
            "specific name is on file for this contact, so skip the identity "
            "confirmation step and move straight to the introduction."
        )

    intro_step = f'Once identity is confirmed (or skipped), introduce yourself: "I\'m calling from {COMPANY_NAME}."'

    if lead_context:
        summary_step = (
            f"Then give a brief summary of what this call is about, using this "
            f"context about the lead: {lead_context}. Ask if they have a "
            f"moment to talk before going further."
        )
    else:
        summary_step = (
            "Then give a brief summary of the product/service this call is "
            "about, and ask if they have a moment to talk."
        )

    return f"Open the call now. {identity_step} {intro_step} {summary_step}"
