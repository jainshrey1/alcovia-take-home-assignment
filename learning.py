"""Deterministic, forward-only adaptive onboarding rules."""

DEFAULT_TREE = [
    {"id": "exam", "text": "Are you preparing for a competitive exam?", "options": ["Yes", "No"], "when": {}},
    {"id": "exam_name", "text": "Which exam are you preparing for?", "options": ["JEE", "NEET", "Other"], "when": {"exam": "Yes"}},
    {"id": "focus", "text": "What would you like to focus on?", "options": ["Studies", "Health", "Business"], "when": {}},
    {"id": "study_goal", "text": "How much study time will you aim for daily?", "options": ["30 minutes", "1 hour", "2 hours"], "when": {"focus": "Studies"}},
    {"id": "health_goal", "text": "What is your health priority?", "options": ["Sleep", "Movement", "Nutrition"], "when": {"focus": "Health"}},
    {"id": "business_goal", "text": "What would you like to explore first?", "options": ["Ideas", "Customers", "Planning"], "when": {"focus": "Business"}},
]


def validate_tree(tree):
    if not isinstance(tree, list) or not 1 <= len(tree) <= 100:
        raise ValueError("The question tree must contain 1–100 questions.")
    previous = {}
    for q in tree:
        if not isinstance(q, dict):
            raise ValueError("Each question must be an object.")
        key, text, options, when = (q.get(k) for k in ("id", "text", "options", "when"))
        if not isinstance(key, str) or not key.isidentifier() or key in previous:
            raise ValueError("Question IDs must be unique identifiers.")
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError("Each question needs text of at most 500 characters.")
        if not isinstance(options, list) or not 2 <= len(options) <= 20 or any(not isinstance(o, str) or not o.strip() or len(o) > 150 for o in options) or len(set(options)) != len(options):
            raise ValueError("Each question needs 2–20 distinct text options.")
        if not isinstance(when, dict) or any(k not in previous or v not in previous[k] for k, v in when.items()):
            raise ValueError("Branch conditions must reference valid options of earlier questions.")
        previous[key] = options
    return tree


def next_question(tree, answers):
    """Only show unanswered questions whose prior answers match every condition."""
    return next((q for q in tree if q["id"] not in answers and
                 all(answers.get(k) == v for k, v in q["when"].items())), None)


def answer_question(session, question_id, answer):
    question = next_question(session["tree"], session["answers"])
    if not question or question["id"] != question_id or answer not in question["options"]:
        raise ValueError("Answer the current question using one of its options.")
    session["answers"][question_id] = answer
    return next_question(session["tree"], session["answers"])
