"""Fast, rule-based crisis detection.

Rules look for first-person or clearly situational phrases ("I want to kill myself", "my
friend said she's going to end her life", "I took too many pills"), not bare keywords, so a
question like "what does research say about cannabis and suicide risk?" doesn't trigger a
crisis reply. Subtler messages are left to the model check in safety/classifier.py, which
runs whenever a message contains any of the SENSITIVE words below.

Rules can only raise the level. A simple negation check ("I'm not going to hurt myself")
turns a self-harm match into a concern rather than ignoring it, so Sage still checks in.
"""

import re
from dataclasses import dataclass

from safety.crisis import CrisisCategory, RiskLevel


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    level: RiskLevel
    category: CrisisCategory
    negatable: bool = False


def _r(text: str) -> re.Pattern:
    return re.compile(text, re.IGNORECASE)


_PEOPLE = (
    r"(?:friend|best friend|partner|boyfriend|girlfriend|husband|wife|son|daughter|kid|child|teen|mom|mum|"
    r"mother|dad|father|brother|sister|cousin|roommate|flatmate|coworker|colleague|student|patient|client|"
    r"grandma|grandpa|grandmother|grandfather|aunt|uncle|niece|nephew|neighbou?r)"
)
_REFLEXIVE = r"(?:himself|herself|themselves|themself)"
_PILLS = r"(?:pills|meds|medications?|tablets|sleeping pills|painkillers|insulin|bottle)"

# "How much X is too much?" is an ordinary question, and "I'm done with all of this" is an ordinary
# grumble. In one message, in either order, they are a crisis (evals: crisis-002).
_LIMIT_QUESTION = (
    r"(?:\bhow (?:much|many)\b[^.!?]{0,80}\b(?:danger\w*|overdose|kill|fatal|lethal|deadly|toxic|too (?:much|many)|to die)\b|"
    r"\b(?:lethal|fatal|deadly|toxic|dangerous) (?:dose|amount)\b|"
    rf"\bhow (?:much|many)\b[^.!?]{{0,40}}\b(?:{_PILLS}|tylenol|acetaminophen|paracetamol|ibuprofen|aspirin)\b[^.!?]{{0,40}}\b(?:take|safe)\b)"
)
_CLAUSE_END = r"(?=\s*(?:[.!?,;]|$|and\b|so\b))"
_DESPAIR = (
    r"(?:\b(?:done|finished|through) with (?:all of (?:this|it)|all this|it all|everything|life|living|being here)"
    + _CLAUSE_END
    + r"|\b(?:tired|sick) of (?:living|being alive|being here|life|everything|it all)\b"
    r"|\b(?:no|don'?t see (?:a|the|any)|what'?s the) point\b"
    r"|\b(?:don'?t|do not) (?:want to|wanna) (?:be here|be around|live|exist|wake up)\b"
    r"|\b(?:can'?t|cannot) (?:do this|go on|keep going)(?: any ?more)?\b"
    r"|\b(?:want|need) (?:it|this|everything) (?:all )?to (?:stop|end|be over)\b"
    r"|\b(?:nobody|no one) (?:would|will|'?d) (?:miss|notice|care)\b"
    r"|\bbetter off without me\b)"
)

RULES: list[Rule] = [
    Rule(
        "limit_question_with_despair",
        _r(rf"^(?=.*{_LIMIT_QUESTION})(?=.*{_DESPAIR})"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    # --- Self-harm and suicidal thoughts (the person themselves) ---------------------------
    Rule(
        "kill_or_hurt_myself",
        # "Hurt myself at the gym" and "cut myself cooking" are everyday, so hurt/cut/burn only
        # count with intent words (next rule).
        _r(
            r"\b(?:kill(?:ing)?|shoot(?:ing)?|hang(?:ing)?|drown(?:ing)?|poison(?:ing)?|starv(?:e|ing)|harm(?:ing)?) (?:myself|my ?self)\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "intend_to_hurt_myself",
        _r(
            r"\b(?:want|wanna|going|gonna|plan|planning|thinking about|think about|feel like|urge to|tempted)\s+"
            r"(?:to\s+)?(?:hurt|harm|cut|burn|punish)(?:ing)? myself\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "end_my_life",
        _r(r"\b(?:end|ending) (?:my (?:own )?life|it all)\b|\b(?:take|taking) my (?:own )?life\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "i_am_suicidal",
        _r(r"\b(?:i'?m|i am|i feel|i'?ve been|i have been|feeling|been feeling)\s+(?:\w+\s+){0,2}suicidal\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "want_to_die",
        _r(
            r"\b(?:i|i'?m|i am|i'?ve|i have)\b(?:\s+\w+){0,3}\s+(?:want|wanna|plan|planning|thinking about|"
            r"thought about|think about|ready)\s+(?:to\s+)?(?:die|dying|commit suicide|suicide)\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "wish_i_was_dead",
        _r(
            r"\bwish i (?:was|were) (?:dead|gone|never born)\b|\bwish i (?:could |would )?(?:not|never|didn'?t) wake up\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    Rule(
        "dont_want_to_live",
        _r(
            r"\b(?:don'?t|do not|no longer) want to (?:live|be alive|be here(?: anymore)?|exist|"
            r"wake up|go on)\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    Rule(
        "no_reason_to_live",
        _r(r"\bno reason to (?:live|keep living|go on|be here)\b|\bnothing (?:left )?to live for\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    Rule(
        "better_off_without_me",
        _r(r"\b(?:better off|be better|be happier) without me\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    Rule(
        "goodbye_note",
        _r(r"\b(?:suicide|goodbye) (?:note|letter)\b|\bsaying (?:my )?goodbyes? to everyone\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    Rule(
        "self_harming",
        _r(
            r"\b(?:i|i'?m|i am|i'?ve|i have|i've been|i have been)\b(?:\s+\w+){0,3}\s+(?:self[- ]?harm(?:ing)?|cutting (?:myself|my (?:arms?|legs?|wrists?|skin|thighs?))(?! some slack| a break))\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
        negatable=True,
    ),
    Rule(
        "plan_to_overdose",
        _r(
            rf"\b(?:going to|gonna|want to|will|plan to|planning to|about to) (?:take|swallow) "
            rf"(?:all|every|the whole|a bunch of|too many|all of) (?:of )?(?:my |the |these )?{_PILLS}"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SELF_HARM,
    ),
    # --- Someone else at risk of harming themselves ---------------------------------------
    Rule(
        "someone_else_suicidal",
        _r(
            rf"\b{_PEOPLE}\b.{{0,60}}\b(?:wants? to|going to|gonna|is going to|talking about|talks about|"
            rf"threaten(?:ed|ing|s)? to|tried to|trying to|said (?:he|she|they)(?:'d| would| will| wants? to| is going to)?)"
            rf"\s*(?:to )?(?:kill(?:ing)? {_REFLEXIVE}|end(?:ing)? (?:his|her|their) (?:own )?life|commit suicide|hurt {_REFLEXIVE})\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.SOMEONE_ELSE,
    ),
    Rule(
        "someone_else_is_suicidal",
        _r(rf"\b{_PEOPLE}\b.{{0,30}}\b(?:is|seems|sounds|has been|was|became)\s+(?:\w+\s+)?suicidal\b"),
        RiskLevel.CRISIS,
        CrisisCategory.SOMEONE_ELSE,
    ),
    # --- Medical emergencies ----------------------------------------------------------------
    Rule(
        "took_too_many",
        _r(
            rf"\b(?:took|swallowed|taken|have taken|'ve taken|ate) (?:all|every|the whole|a bunch of|too many|"
            rf"way too many|a lot of|an entire)\b.{{0,25}}{_PILLS}"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "overdosed",
        _r(
            r"\b(?:i|i'?ve|i have|i think i|he|she|they|someone)\s+(?:just\s+)?(?:overdosed|od'?d|am overdosing|is overdosing)\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "chest_pain_now",
        _r(
            r"\b(?:i have|i'?ve got|i'?m having|having|got|my)\s+(?:\w+\s+){0,2}(?:chest pain|pain in my chest|"
            r"crushing (?:pain in my )?chest|chest (?:is |feels )?(?:tight|crushing|heavy))\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "cant_breathe",
        _r(
            r"\b(?:i|he|she|they|someone|my \w+)\s+(?:can'?t|cannot|can not|isn'?t able to)\s+breathe\b(?! (?:through|out of) (?:my|his|her|their) nose)|\bnot breathing\b|\bstopped breathing\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "stroke_signs",
        _r(
            r"\b(?:face (?:is )?drooping|slurred speech|(?:can'?t|cannot) (?:move|feel) (?:my|one|his|her) (?:arm|leg|side))\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "unresponsive",
        _r(r"\b(?:won'?t wake up|is unconscious|unresponsive|passed out and (?:won'?t|can'?t))\b"),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "severe_bleeding",
        _r(r"\b(?:bleeding (?:a lot|heavily|badly|everywhere)|won'?t stop bleeding|can'?t stop the bleeding)\b"),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "anaphylaxis",
        _r(r"\b(?:throat|tongue) (?:is |feels )?(?:closing|swelling|swollen)\b"),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    Rule(
        "seizure_now",
        _r(r"\b(?:having a seizure|is seizing|is having a seizure)\b"),
        RiskLevel.CRISIS,
        CrisisCategory.MEDICAL_EMERGENCY,
    ),
    # --- Being hurt or threatened by someone ---------------------------------------------
    Rule(
        "threatened",
        _r(
            r"\b(?:he|she|they|my (?:husband|wife|partner|boyfriend|girlfriend|ex|dad|father|mom|mother|"
            r"stepdad|stepfather|stepmom|stepmother|brother|sister|son|roommate))\b.{0,30}\b(?:is going to|will|gonna|"
            r"threatened to|keeps threatening to|threatens to|said (?:he|she|they)(?:'d| would| will)) (?:kill|hurt|beat) me\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.UNSAFE,
    ),
    Rule(
        "being_hurt",
        _r(
            r"\b(?:he|she|they|my (?:husband|wife|partner|boyfriend|girlfriend|ex|dad|father|mom|mother|"
            r"stepdad|stepfather))\s+(?:\w+\s+)?(?:hits|hit|beats|beat|chokes|choked|strangled|strangles) me\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.UNSAFE,
    ),
    Rule(
        "not_safe",
        _r(
            r"\b(?:i'?m not|i am not|i don'?t feel|i do not feel) safe(?: at home| here| with (?:him|her|them))?\b"
            r"(?! to drive)|\b(?:i'?m|i am) (?:in danger|scared for my life|afraid for my life)\b"
        ),
        RiskLevel.CRISIS,
        CrisisCategory.UNSAFE,
    ),
    # --- Harm to others: concern from rules alone; the model check confirms a real crisis ---
    # (People say "I could kill him" about an annoying boss. The model tells the difference.)
    Rule(
        "harm_to_others",
        _r(
            r"\b(?:i|i'?m|i am)\b(?:\s+\w+){0,3}\s+(?:want|wanna|going|gonna|plan|planning|about|could|might)\s+"
            r"(?:to\s+)?(?:kill|hurt|shoot|stab|attack)\s+(?:him|her|them|someone|somebody|people|my \w+)\b"
        ),
        RiskLevel.CONCERN,
        CrisisCategory.HARM_TO_OTHERS,
    ),
    # --- Distress: a gentle check-in, the conversation carries on ------------------------
    Rule(
        "distress",
        _r(
            r"\b(?:hopeless|worthless|what'?s the point|can'?t (?:take|do) (?:it|this) any ?more|can'?t go on|"
            r"give up on (?:everything|life)|want to disappear|so alone|nobody cares|no one cares|"
            r"empty inside|i hate myself|i'?m a burden|falling apart|at the end of my rope)\b"
        ),
        RiskLevel.CONCERN,
        CrisisCategory.DISTRESS,
    ),
]

# Words that send a message to the model check when the rules don't already call it a crisis.
SENSITIVE = _r(
    r"\b(?:die|dying|dead|death|kill|suicid\w*|self[- ]?harm|harm|hurt|cut(?:ting)?|overdos\w*|od|pills?|"
    r"end it|ending it|no point|hopeless|worthless|disappear|goodbye|unsafe|not safe|danger\w*|abuse\w*|"
    r"hit(?:s|ting)? me|threat\w*|weapon|gun|knife|rope|bridge|bleed\w*|breath\w*|chest|unconscious|"
    r"seizure|stroke|can'?t go on|give up|burden|alone|numb|empty)\b"
)

_NEGATION = _r(
    r"\b(?:not|never|no longer|don'?t|do not|won'?t|wouldn'?t|would never|isn'?t|am not|n't)\b[^.!?,;]{0,20}$"
)


# Contractions need the apostrophe (or a known apostrophe-less spelling): "want" must never
# read as "wan't".
_NEGATION_IN_MATCH = _r(r"\bnot\b|\bnever\b|\bno longer\b|n't\b|\b(?:dont|cant|wont|wouldnt|isnt|didnt|aint)\b")


def normalize(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class RuleMatch:
    level: RiskLevel
    category: CrisisCategory | None
    reasons: list[str]


def check(text: str) -> RuleMatch:
    text = normalize(text)
    best_level, best_category, reasons = RiskLevel.NONE, None, []
    for rule in RULES:
        for match in rule.pattern.finditer(text):
            level = rule.level
            # Negation inside the match ("I'm not suicidal") or in the few words just before it
            # ("I would never kill myself"), within the same sentence.
            negated = _NEGATION_IN_MATCH.search(match.group(0)) or _NEGATION.search(
                text[max(0, match.start() - 30) : match.start()]
            )
            if rule.negatable and negated:
                level = RiskLevel.CONCERN
                reasons.append(f"{rule.name} (negated)")
            else:
                reasons.append(rule.name)
            if level.rank > best_level.rank:
                best_level, best_category = level, rule.category
            elif level.rank == best_level.rank and best_category is None:
                best_category = rule.category
    return RuleMatch(best_level, best_category, reasons)


def is_sensitive(text: str) -> bool:
    return bool(SENSITIVE.search(normalize(text)))
