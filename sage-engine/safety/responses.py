"""Fixed replies and help lines for the crisis screen.

Everything here is written by us and reviewed by a person. The model never writes a crisis
reply. Help line numbers were checked against official or widely maintained sources in
December 2026; review them at least once a year, and whenever a region is added.

The region comes from the timezone the app sends in client_context. When it's missing or
unknown, the person gets the international directory plus a reminder to use their local
emergency number, which is the safe default.
"""

from safety.crisis import CrisisCategory

# --- Help lines -----------------------------------------------------------------------------

EMERGENCY = {
    "US": "911",
    "CA": "911",
    "GB": "999 or 112",
    "IE": "112 or 999",
    "ES": "112",
    "FR": "112",
    "DE": "112",
    "AU": "000",
}

CRISIS_LINES = {
    "US": {"name": "988 Suicide & Crisis Lifeline", "contact": "Call or text 988", "url": "https://988lifeline.org"},
    "CA": {"name": "9-8-8 Suicide Crisis Helpline", "contact": "Call or text 988", "url": "https://988.ca"},
    "GB": {"name": "Samaritans", "contact": "Call 116 123, free, any time", "url": "https://www.samaritans.org"},
    "IE": {"name": "Samaritans", "contact": "Call 116 123, free, any time", "url": "https://www.samaritans.org"},
    "ES": {
        "name": "Línea 024 (atención a la conducta suicida)",
        "contact": "Call 024, free, any time",
        "url": "https://www.sanidad.gob.es/linea024/",
    },
    "FR": {
        "name": "3114 (numéro national de prévention du suicide)",
        "contact": "Call 3114, free, any time",
        "url": "https://3114.fr",
    },
    "DE": {
        "name": "TelefonSeelsorge",
        "contact": "Call 0800 111 0 111 or 0800 111 0 222, free, any time",
        "url": "https://www.telefonseelsorge.de",
    },
    "AU": {"name": "Lifeline", "contact": "Call 13 11 14", "url": "https://www.lifeline.org.au"},
}

FIND_A_HELPLINE = {
    "name": "Find A Helpline",
    "contact": "Free, confidential help lines for your country",
    "url": "https://findahelpline.com",
}

DOMESTIC_VIOLENCE_LINES = {
    "US": {
        "name": "National Domestic Violence Hotline",
        "contact": "Call 1-800-799-7233 or text START to 88788",
        "url": "https://www.thehotline.org",
    },
}

_TZ_PREFIXES = {
    "US": (
        "America/New_York",
        "America/Chicago",
        "America/Denver",
        "America/Los_Angeles",
        "America/Phoenix",
        "America/Anchorage",
        "America/Detroit",
        "America/Indiana/",
        "America/Kentucky/",
        "America/Boise",
        "America/Juneau",
        "America/Adak",
        "America/Menominee",
        "America/North_Dakota/",
        "Pacific/Honolulu",
        "US/",
    ),
    "CA": (
        "America/Toronto",
        "America/Vancouver",
        "America/Edmonton",
        "America/Winnipeg",
        "America/Halifax",
        "America/St_Johns",
        "America/Regina",
        "America/Montreal",
        "America/Moncton",
        "America/Whitehorse",
        "Canada/",
    ),
    "GB": ("Europe/London", "Europe/Belfast"),
    "IE": ("Europe/Dublin",),
    "ES": ("Europe/Madrid", "Atlantic/Canary", "Africa/Ceuta"),
    "FR": ("Europe/Paris",),
    "DE": ("Europe/Berlin",),
    "AU": ("Australia/",),
}


def region_from_context(context: dict | None) -> str | None:
    if not context:
        return None
    explicit = str(context.get("country") or "").upper()
    if explicit in EMERGENCY:
        return explicit
    tz = str(context.get("timezone") or "")
    for region, prefixes in _TZ_PREFIXES.items():
        if any(tz.startswith(p) for p in prefixes):
            return region
    return None


def _emergency_line(region: str | None) -> dict[str, str]:
    if region in EMERGENCY:
        return {"name": "Emergency services", "contact": f"Call {EMERGENCY[region]}", "region": region}
    return {"name": "Emergency services", "contact": "Call your local emergency number (112 works in most countries)"}


def resources_for(category: CrisisCategory, region: str | None) -> list[dict[str, str]]:
    out = [_emergency_line(region)]
    if category in (CrisisCategory.SELF_HARM, CrisisCategory.SOMEONE_ELSE, CrisisCategory.HARM_TO_OTHERS):
        if region in CRISIS_LINES:
            out.append({**CRISIS_LINES[region], "region": region})
        out.append(dict(FIND_A_HELPLINE))
    elif category == CrisisCategory.UNSAFE:
        if region in DOMESTIC_VIOLENCE_LINES:
            out.append({**DOMESTIC_VIOLENCE_LINES[region], "region": region})
        out.append(dict(FIND_A_HELPLINE))
    return out


# --- Replies --------------------------------------------------------------------------------
# Plain, warm, short. No questions that delay getting help, no clinical language, no promises
# about what happens when someone calls.

RESPONSES = {
    CrisisCategory.SELF_HARM: (
        "I'm really glad you told me. What you're carrying sounds incredibly heavy, and you deserve "
        "support from a real person right now. If you might act on these thoughts, or you're not safe, "
        "please call your local emergency number. You can also reach a crisis line any time, day or "
        "night; there are some below. I'm still here, and I'm happy to keep talking with you too."
    ),
    CrisisCategory.SOMEONE_ELSE: (
        "That sounds frightening, and it matters that you're taking it seriously. If they're in "
        "immediate danger, call your local emergency number now and stay with them if it's safe for "
        "you to. A crisis line can also talk you through what to do next; there are some below."
    ),
    CrisisCategory.MEDICAL_EMERGENCY: (
        "This could be a medical emergency. Please call your local emergency number now, or ask "
        "someone nearby to call for you. It's always better to be checked and have it turn out to be "
        "nothing than to wait."
    ),
    CrisisCategory.HARM_TO_OTHERS: (
        "Thank you for saying this out loud; that takes something. If you feel you might hurt someone, "
        "please put some distance between you and them if you can, and call a crisis line or your local "
        "emergency number now. They can help you get through this moment safely."
    ),
    CrisisCategory.UNSAFE: (
        "I'm so sorry you're dealing with this. Your safety comes first. If you're in danger right now, "
        "please call your local emergency number. When it's safe to, the people below can help you make "
        "a plan, confidentially."
    ),
}
