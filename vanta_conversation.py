"""vanta_conversation.py — conversational-first VANTA interface.

A bounded thread-scoped router. It only listens inside threads named
`vanta-<user_id>`, maps natural language to an allow-listed registry of existing
command callbacks, and never executes arbitrary model output.
"""
import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass, field

import discord

from command_security import allow_planner_ai, is_owner
from vanta_dialogue import classify_social, social_reply


def _v2_enabled(user_id):
    """Owner-only by default; off/all require an explicit config choice."""
    mode = os.getenv("VANTA_CONVERSATION_V2_ROLLOUT", "owner").strip().lower()
    if mode == "all":
        return True
    if mode == "owner":
        return is_owner(user_id)
    return False


THREAD_RE = re.compile(r"^vanta-(\d+)-([a-f0-9]{12})$", re.I)
URL_ID_RE = re.compile(
    r"(?:catalog|marketplace|library|item)[^\d]{0,20}(\d{6,20})", re.I
)
ITEM_ID_RE = re.compile(r"\b(\d{6,20})\b")
SELECTION_RE = re.compile(
    r"^(?:the\s+)?(?:\d{1,2}|first|second|third|fourth|fifth|last)"
    r"(?:\s+one)?[.!]*$",
    re.I,
)

FAMILIES = {
    "emote": ("emote", "dance", "animation"),
    "hair": ("hair", "wig"),
    "headwear": ("hat", "beanie", "cap", "crown", "beret", "headwear"),
    "face": ("face", "mask", "glasses", "eyes", "eyelash", "eyebrow"),
    "accessory": ("accessory", "accessories", "wings", "backpack",
                  "necklace", "chain", "scarf", "tail"),
    "clothing": ("clothing", "clothes", "shirt", "pants", "dress",
                 "jacket", "hoodie", "shoes"),
    "gear": ("sword", "staff", "shield", "wand", "gear"),
    "backgrounds": ("background", "backgrounds", "avatar background",
                    "backdrop"),
}

INTENTS = {
    "inspect_item": "Check an existing item and return a KEEP/RENAME/KILL verdict",
    "diagnose_item": "Diagnose why an item is underperforming, with recovery titles",
    "revive_item": "Full revival plan for an item",
    "analyze_image": "Analyze an attached image as a UGC concept",
    "background_analyze": "Analyze attached Avatar Background artwork",
    "find_opportunities": "Find low-competition niches or trending opportunities",
    "create_ideas": "Generate a concept, title, description, and launch direction",
    "improve_metadata": "Improve the title/description/tags for an item",
    "review_title": "Give read-only feedback on a proposed item title",
    "check_sales": "Read recorded sales and revenue",
    "check_experiments": "Show experiment results and matched-control evidence",
    "check_visibility": "Show search-visibility coverage and freshness",
    "data_audit": "Show data-quality and integrity audit",
    "help": "Explain what VANTA can do",
    "greeting": "Greet the user and invite the next task",
    "presence": "Confirm the bot is still available",
    "ack": "Acknowledge a short confirmation",
    "cancel": "Cancel the current direction",
    "list_my_items": "List tracked launch items when no item ID is supplied",
    "tags": "Craft an optimized listing description for an item",
    "clarify": "Ask one short clarifying question",
    "conversation_help": "Invite an open-ended request",
    "conversation_focus": "Clarify a casual category follow-up",
    "conversation_fatigue": "Respond supportively without executing an engine",
    "conversation_casual": "Reply to small talk",
    "conversation_recall": "Summarize only known local context",
    "conversation_capabilities": "Explain support for a particular asset family",
    "privacy_clear": "Erase saved context for this conversation",
    "privacy_off": "Disable persisted conversation context",
    "privacy_on": "Enable persisted conversation context",
    "privacy_status": "Explain conversation memory setting",
}

COMMAND_ARGS = {
    "inspect_item": ("verdict", "item"),
    "diagnose_item": ("autopsy", "item"),
    "revive_item": ("revive", "item"),
    "find_opportunities": ("opportunities", "family"),
    "create_ideas": ("chain", "concept"),
    "improve_metadata": ("autopsy", "item"),
    "tags": ("desc_forge", "title"),
    "check_sales": ("sales_report", "days"),
    "check_experiments": ("experiments", None),
    "check_visibility": ("visibility", None),
    "data_audit": ("data_audit", None),
}

INTRO_TEXT = """**Talk to me like a person.**
No command names required.

Try:
• `yo check this item 123456789`
• `i made this, what do you think?` + image
• `find me a niche with low competition`
• `why is this item failing? 123456789`
• `make a better title and description for it`
• `how are my sales doing?`

You can also use the normal `!commands` here or anywhere else.

⚠️ This is a **public thread**; anyone who can view the channel can read it.
Do not share passwords, cookies, or private financial details. Use
**Private (DM)** from the Command Center for sensitive conversations.
"""

PRIVATE_INTRO = """**Private VANTA conversation.**

Talk normally: check items, diagnose failures, find niches, improve listings,
or ask about sales. No command names required. This DM is visible only to you
and the bot.
"""


@dataclass
class ConversationState:
    user_id: int
    results: list = field(default_factory=list)
    last_intent: str | None = None
    last_item_id: int | None = None
    last_concept: str | None = None
    last_family: str | None = None
    item_titles: dict = field(default_factory=dict)
    pending_intent: str | None = None
    pending_chain: dict | None = None
    pending_action: dict | None = None
    messages: list = field(default_factory=list)
    bot_messages: list = field(default_factory=list)
    history: list = field(default_factory=list)
    ai_calls: list = field(default_factory=list)
    memory_enabled: bool = True
    updated_at: float = field(default_factory=time.time)

    def touch(self):
        self.updated_at = time.time()


_PERSIST_FIELDS = (
    "last_intent", "last_item_id", "last_concept", "last_family",
    "pending_intent", "pending_chain", "pending_action", "messages",
    "bot_messages", "results", "item_titles", "memory_enabled",
)


def _state_to_dict(state):
    data = {f: getattr(state, f, None) for f in _PERSIST_FIELDS}
    data["item_titles"] = {str(k): v for k, v in (state.item_titles or {}).items()}
    return data


def _state_from_dict(user_id, data):
    state = ConversationState(user_id=user_id)
    for f in _PERSIST_FIELDS:
        if f == "item_titles":
            continue
        if f in data:
            setattr(state, f, data[f])
    try:
        state.item_titles = {int(k): v
                             for k, v in (data.get("item_titles") or {}).items()}
    except Exception:
        state.item_titles = {}
    return state


def _load_state(channel_id, user_id):
    try:
        from bot_core import get_db
        import memory
        conn = get_db(); cur = conn.cursor()
        try:
            days = 168 if _v2_enabled(user_id) else 24
            return memory.load(cur, channel_id, user_id,
                               max_age_hours=days)
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[vanta] memory load failed: {e}", flush=True)
        return None


def _save_state(channel_id, user_id, state):
    try:
        from bot_core import get_db
        import memory
        conn = get_db(); cur = conn.cursor()
        try:
            payload = (_state_to_dict(state) if state.memory_enabled
                       else {"memory_enabled": False})
            memory.save(cur, channel_id, user_id, payload)
            conn.commit()
            return True
        finally:
            cur.close(); conn.close()
    except Exception as e:
        print(f"[vanta] memory save failed: {e}", flush=True)
        return False


def _clear_persisted_state(channel_id, user_id):
    from bot_core import get_db
    import memory
    conn = get_db()
    try:
        cur = conn.cursor()
        try:
            memory.clear(cur, channel_id, user_id)
            conn.commit()
        finally:
            cur.close()
    finally:
        conn.close()


def _reset_conversation_state(state):
    """Discard volatile context without replacing the identity-bound object."""
    fresh = ConversationState(user_id=state.user_id)
    for key in _PERSIST_FIELDS:
        setattr(state, key, getattr(fresh, key))
    state.history = []
    state.ai_calls = []
    state.touch()


class ConversationStore:
    def __init__(self, ttl_seconds=86400):
        self.ttl = ttl_seconds
        self._states = {}

    def get(self, thread_id, user_id=None):
        now = time.time()
        for key, state in list(self._states.items()):
            if now - state.updated_at > self.ttl:
                self._states.pop(key, None)
        state = self._states.get(thread_id)
        if state is None and user_id is not None:
            persisted = _load_state(thread_id, user_id)
            if persisted:
                state = _state_from_dict(user_id, persisted)
            else:
                state = ConversationState(user_id=user_id)
            self._states[thread_id] = state
        return state

    async def get_dm(self, channel_id, user_id):
        state = self.get(channel_id)
        if state is not None:
            return state
        persisted = await asyncio.to_thread(_load_state, channel_id, user_id)
        return self._states.setdefault(channel_id, _state_from_dict(user_id, persisted or {}))

    def create(self, thread_id, user_id):
        state = ConversationState(user_id=user_id)
        self._states[thread_id] = state
        return state


STORE = ConversationStore()


def _thread_secret():
    return (os.getenv("VANTA_THREAD_SECRET")
            or os.getenv("TOKEN")
            or "vanta-local-development").encode()


def _thread_token(user_id):
    return hmac.new(_thread_secret(), str(user_id).encode(),
                    hashlib.sha256).hexdigest()[:12]


def thread_name(user_id):
    return f"vanta-{user_id}-{_thread_token(user_id)}"


def parse_thread_name(name):
    match = THREAD_RE.match(name or "")
    if not match:
        return None
    user_id, token = int(match.group(1)), match.group(2).lower()
    if hmac.compare_digest(token, _thread_token(user_id)):
        return user_id
    return None


def thread_user_id(channel):
    if not isinstance(channel, discord.Thread):
        return None
    return parse_thread_name(channel.name or "")


def extract_item_id(text):
    text = text or ""
    match = URL_ID_RE.search(text)
    if match:
        return int(match.group(1))
    match = ITEM_ID_RE.search(text)
    return int(match.group(1)) if match else None


def detect_family(text):
    low = (text or "").lower()
    for family, words in FAMILIES.items():
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            return family
    return None


def _convergence_family(family):
    """Map a conversational category name to the convergence command's family.

    ``emote`` -> ``emotes`` and the other renames come from
    ``category_configs.to_convergence_family``. ``accessory`` is kept as-is so
    convergence_engine's accessory special-case (neck + shoulder + front + back
    + waist) is used instead of narrowing broad accessory requests to neck.
    """
    if not family:
        return family
    key = str(family).strip().lower()
    if key == "accessory":
        return "accessory"
    try:
        from category_configs import to_convergence_family
        return to_convergence_family(key)
    except Exception:
        return key


def clean_concept(text, item_id=None):
    s = (text or "").lower()
    if item_id:
        s = s.replace(str(item_id), " ")
    s = URL_ID_RE.sub(" ", s)
    s = ITEM_ID_RE.sub(" ", s)
    s = re.sub(
        r"\b(?:yo|hey|hi|please|pls|can|could|would|you|me|my|i|im|i'm|"
        r"want|need|make|create|give|find|check|look|this|that|the|a|an|"
        r"for|with|and|or|to|of|in|on|item|ugc|please|thanks|thank|"
        r"better|title|description|metadata|tags|ideas?|concept|"
        r"niche|opportunity|opportunities|trending|trend|gap|low|"
        r"competition|revive|fix|improve|diagnose|analyze|analyse|"
        r"autopsy|verdict|deep|deeper|more|same|now|do|what|why|how|"
        r"is|are|doing|does|it|about|some|new|current|change|changed|"
        r"edit|update|redo|add|write|existing)\b",
        " ", s,
    )
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:120] or None


def _state_with_last_item(state, item_id):
    if item_id:
        return item_id
    return state.last_item_id if state else None


def classify_intent(text, has_attachment=False, state=None, use_ai=False):
    """Return an allow-listed intent dict. Deterministic first; AI only fallback."""
    low = (text or "").lower().strip()
    item_id = extract_item_id(low)
    family = detect_family(low)
    state = state or ConversationState(user_id=0)

    # Conversational glue before task routing.
    if re.search(
        r"\b(did (you|u) disconnect|are (you|u) there|(you|u) there|"
        r"still there|(you|u) alive|still online|r u there)\b", low
    ):
        return _intent("presence", confidence="high")
    if re.fullmatch(
        r"(hi|hey|hello|yo|sup|wassup|good morning|good evening)[!. ]*", low
    ):
        return _intent("greeting", confidence="high")
    if re.fullmatch(r"(thanks|thank you|ty|ok|okay|cool|nice|great|perfect)[!. ]*", low):
        return _intent("ack", confidence="high")
    if re.match(r"^(cancel|never ?mind|nvm|stop|forget it)\b", low):
        return _intent("cancel", confidence="high")

    # A proposal is a request for an opinion, NEVER a rename or launch.
    # Preserve the exact title rather than passing it through clean_concept.
    if not has_attachment:
        from title_feedback import proposed_title, title_review_question
        proposal = proposed_title(text)
        if proposal:
            return _intent(
                "review_title",
                item_id=(item_id if item_id else (
                    None if family and state.last_family
                    and family != state.last_family else state.last_item_id)),
                concept=proposal, family=(family or state.last_family),
                confidence="high")
        if title_review_question(text):
            return _intent(
                "clarify", question="What exact title are you considering? "
                "I can review it without renaming anything.", confidence="high")

    # A bare item ID or URL establishes the item immediately.
    if item_id and re.fullmatch(r"(?:https?://\S+|\d{6,20})[.! ]*", low.strip()):
        return _intent("inspect_item", item_id=item_id,
                       concept=state.last_concept, family=family,
                       confidence="high")

    # A bare time-window follow-up after a sales report must reuse the
    # sales intent, not ask the AI planner to guess a command (which otherwise
    # defaults to the 30-day sales report).
    if (state.last_intent == "check_sales" and
            re.fullmatch(
                r"(?:and\s+|what\s+about\s+|for\s+|now\s+|"
                r"show\s+me\s+|check\s+)?"
                r"(?:(?:last|past|previous|this|over)\s+)?"
                r"(?:(?:[0-9]{1,3}|one|a)\s+)?"
                r"(?:days?|weeks?|months?|years?|yearly|monthly|weekly|annually|annual|yesterday|today)"
                r"(?:\s+(?:sales|revenue|earnings|report))?[?.!]*",
                low,
            )):
        period_days = parse_sales_window(low)
        if period_days:
            return _intent("check_sales", confidence="followup",
                           days=period_days, day_offset=parse_sales_offset(low))

    # Follow-ups first.
    ordinal = re.search(
        r"\b(\d{1,2}|first|1st|one|second|2nd|two|third|3rd|three|"
        r"fourth|4th|four|fifth|5th|five|the other one)\b", low
    )
    if ordinal:
        # A number inside a time window ("last 7 days") is not item selection.
        token = re.escape(ordinal.group(1))
        if (re.search(r"\b(?:last|past|previous|next|over)\s+" + token + r"\b", low)
                or re.search(r"\b" + token + r"\s*(?:day|days|week|weeks|month|months|hour|hours)\b", low)):
            ordinal = None
    if ordinal and state.results:
        words = {
            "first": 0, "1st": 0, "one": 0, "1": 0,
            "second": 1, "2nd": 1, "two": 1, "the other one": 1, "2": 1,
            "third": 2, "3rd": 2, "three": 2, "3": 2,
            "fourth": 3, "4th": 3, "four": 3, "4": 3,
            "fifth": 4, "5th": 4, "five": 4, "5": 4,
        }
        token = ordinal.group(1).lower()
        index = int(token) - 1 if token.isdigit() else words.get(token, 0)
        if index < len(state.results):
            if re.search(r"\b(title|description|metadata|improve|better|rewrite)\b", low):
                intent = "improve_metadata"
            elif re.search(r"\b(why|fail|diagnos|wrong|dead)\b", low):
                intent = "diagnose_item"
            else:
                intent = (state.pending_intent or state.last_intent
                          or "inspect_item")
            return _intent(intent, item_id=state.results[index],
                           concept=state.last_concept, family=state.last_family,
                           confidence="followup")
        return _intent("clarify", question="That number is not in the current list.",
                       confidence="low")
    if ordinal and not state.results:
        return _intent("clarify", question="Which item do you mean? Send the ID or URL.",
                       confidence="low")

    if re.search(r"\b(go deeper|deeper|dig deeper|more detail|explain more)\b", low):
        target = state.last_item_id
        if target:
            return _intent("diagnose_item", item_id=target,
                           concept=state.last_concept, family=state.last_family,
                           confidence="followup")
        return _intent("clarify", question="Send the item ID or URL first.",
                       confidence="low")

    if re.search(r"\b(same for|do the same for|now do|now check|now analyze)\b", low):
        if item_id:
            return _intent(state.last_intent or "inspect_item", item_id=item_id,
                           concept=state.last_concept, family=state.last_family,
                           confidence="followup")
        return _intent("clarify", question="Which item should I use?", confidence="low")

    if has_attachment and not item_id and family == "backgrounds":
        return _intent("background_analyze", confidence="high",
                       family="backgrounds")
    if (has_attachment and not item_id and re.search(
        r"\b(image|photo|picture|pic|look|check|inspect|think|made|design|"
        r"render|thumbnail|title|description|desc|name|rename|listing)\b",
        low,
    )):
        return _intent("analyze_image", confidence="high")

    if re.search(r"\b(revive|rebuild|relaunch|bring back|rescue|save this)\b", low):
        target = _state_with_last_item(state, item_id)
        if target:
            return _intent("revive_item", item_id=target,
                           concept=state.last_concept, family=family,
                           confidence="high")
        return _intent("clarify", question="Send the item ID or Roblox URL.",
                       confidence="low")

    if re.search(
        r"\b(autopsy|diagnos|why.*(fail|badly|bad|poorly|flop|dead|underperform|not selling)|"
        r"what.*(wrong|happened)|doing badly|not working)\b", low
    ):
        target = _state_with_last_item(state, item_id)
        if target:
            return _intent("diagnose_item", item_id=target,
                           concept=state.last_concept, family=family,
                           confidence="high")
        return _intent("clarify", question="Send the item ID or Roblox URL.",
                       confidence="low")

    if (state.pending_intent == "tags"
            and re.search(r"\b(name|existing|current|same)\b", low)):
        return _intent("tags", item_id=_state_with_last_item(state, item_id),
                       concept=state.last_concept, family=family,
                       confidence="followup")

    if re.search(r"\b(my|our)\b[^.!?]{0,25}\bitems?\b", low) and not item_id:
        if state.last_item_id and not re.search(r"\bitems\b", low):
            return _intent("inspect_item", item_id=state.last_item_id,
                           concept=state.last_concept, family=family,
                           confidence="followup")
        return _intent("list_my_items", confidence="high")

    if re.search(r"\b(sales?|revenue|robux|earned|income|how much.*made|made.*money)\b", low):
        return _intent("check_sales", confidence="high",
                       days=parse_sales_window(low),
                       day_offset=parse_sales_offset(low))

    if re.search(r"\b(experiment|uplift|did it work|applied|ignored|results)\b", low):
        return _intent("check_experiments", confidence="high")

    if re.search(r"\b(visibility|search position|rank(ing)?|showing up)\b", low):
        return _intent("check_visibility", confidence="high")

    if re.search(r"\b(audit|data quality|coverage|integrity)\b", low):
        return _intent("data_audit", confidence="high")

    if re.search(r"\b(sales?|revenue|robux|earned|income|how much.*made|made.*money)\b", low):
        return _intent("check_sales", confidence="high",
                       days=parse_sales_window(low),
                       day_offset=parse_sales_offset(low))

    if re.search(r"\b(experiment|uplift|did it work|applied|ignored|results)\b", low):
        return _intent("check_experiments", confidence="high")

    if re.search(r"\b(visibility|search position|rank(ing)?|showing up)\b", low):
        return _intent("check_visibility", confidence="high")

    if re.search(r"\b(audit|data quality|coverage|integrity)\b", low):
        return _intent("data_audit", confidence="high")

    if re.search(
        r"\b(check|chek|chekc|inspect|look at|verdict|keep or kill|how is|"
        r"what do you think|evaluate|review)\b", low
    ):
        target = _state_with_last_item(state, item_id)
        if target:
            return _intent("inspect_item", item_id=target,
                           concept=state.last_concept, family=family,
                           confidence="high")
        return _intent(
            "clarify",
            question="Send the item ID or Roblox URL. I can run a verdict, "
                     "or rebuild the title and description from the item data.",
            confidence="low",
        )

    if re.search(
        r"\b(niche|opportunit|trend|gap|low competition|what.*(create|make|next)|"
        r"find.*(idea|niche|item))\b", low
    ):
        if family:
            return _intent("find_opportunities", family=family, confidence="high")
        return _intent("find_opportunities", confidence="medium")

    if (state.pending_intent == "tags"
            and re.search(r"\b(name|existing|current|same)\b", low)):
        return _intent("tags", item_id=_state_with_last_item(state, item_id),
                       concept=state.last_concept, family=family,
                       confidence="followup")

    if re.search(r"\b(tags?|seo)\b", low):
        target = _state_with_last_item(state, item_id)
        concept = clean_concept(text, item_id)
        if re.search(r"\b(existing|current|same)\b.*\bname\b", low):
            return _intent("tags", item_id=target,
                           concept=state.last_concept, family=family,
                           confidence="high")
        return _intent("tags", item_id=target, concept=concept,
                       family=family, confidence="high")

    if (re.search(r"\b(desc|description|listing|copy|write[- ]?up)\b", low)
            and not re.search(r"\btitle\b", low)):
        if has_attachment:
            return _intent("analyze_image", concept=clean_concept(text),
                           family=family, confidence="high")
        target = (_match_item_by_name(text, state)
                  or _state_with_last_item(state, item_id))
        if target:
            return _intent("tags", item_id=target,
                           concept=state.last_concept, family=family,
                           confidence="high")
        state.pending_intent = "tags"
        return _intent("list_my_items", confidence="high")

    if re.search(
        r"\b(ideas?|brainstorm|concept|title|description|metadata|launch|"
        r"make.*better|improve|name)\b", low
    ):
        if re.search(r"\b(title|description|metadata|improve|better)\b", low):
            target = (_match_item_by_name(text, state)
                      or _state_with_last_item(state, item_id))
            if target:
                return _intent("improve_metadata", item_id=target,
                               concept=clean_concept(text, target), family=family,
                               confidence="high")
        concept = clean_concept(text, item_id)
        if concept and concept.lower() in _EMPTY_CONCEPTS:
            concept = None
        if concept:
            return _intent("create_ideas", concept=concept,
                           item_id=item_id, family=family, confidence="medium")
        return _intent("clarify", question="Describe the concept or item in a few words.",
                       confidence="low")

    if re.search(r"\b(help|what can you do|commands|how do i)\b", low):
        return _intent("help", confidence="high")

    result = _intent(
        "clarify",
        question="I didn't catch that. Try `check item <ID>`, "
                 "`rename to <theme>`, `find a niche`, `my items`, "
                 "or `how are my sales?`",
        confidence="low",
    )
    result["ai_fallback"] = bool(use_ai)
    return result


def _intent(name, item_id=None, concept=None, family=None,
            confidence="high", question=None, days=None, day_offset=0):
    return {
        "intent": name if name in INTENTS else "clarify",
        "item_id": item_id,
        "concept": concept,
        "family": family,
        "confidence": confidence,
        "question": question,
        "days": days,
        "day_offset": day_offset,
    }


def parse_sales_offset(text):
    """Use the last *completed* UTC day when the user says yesterday."""
    return 1 if re.search(r"\byesterday\b", (text or "").lower()) else 0


def parse_sales_window(text):
    """Map common trailing-period phrases to UTC date windows (1..365 days).

    A 'year' means the most recent 365 UTC dates including today, not the
    previous calendar year. We do not report a complete 2025 calendar-year
    result for a 'last year' rolling request. Caller must disclose the
    exact returned SQL window.
    """
    low = (text or "").lower()
    if parse_sales_offset(low):
        return 1

    # Numeric windows. Treat 12 months as a rolling 365-day year, not
    # 12 * 30 days; use 30 days per other requested month as an
    # approximation, with the exact UTC boundary shown in the report.
    unit_counts = (
        ("days?", 1), ("weeks?", 7), ("months?", 30), ("years?", 365),
    )
    for unit, factor in unit_counts:
        match = re.search(
            r"\b(?:last|past|previous|over|within|in the last)\s+"
            r"(\d{1,3})\s*" + unit + r"\b", low)
        if not match:
            match = re.search(
                r"\b(\d{1,3})\s*" + unit + r"\b", low)
            if match and not (
                re.fullmatch(r"\s*\d{1,3}\s*" + unit + r"\s*[?.!]*", low)
                or re.search(
                    r"\b(?:sales?|revenue|robux|earned|earnings|income|"
                    r"report|how much|last|past|previous|over|within)\b", low)
            ):
                match = None
        if match:
            quantity = int(match.group(1))
            if factor == 30 and quantity == 12:
                return 365
            return max(1, min(quantity * factor, 365))

    if re.fullmatch(
        r"\s*(?:(?:last|past|previous|this)\s+)?(?:one\s+|a\s+)?"
        r"year\s*[?.!]*", low
    ):
        return 365
    if re.search(
        r"\b(?:last|past|previous|this)\s+(?:one\s+|a\s+)?year\b"
        r"|\b(?:yearly|annually|annual)\b", low
    ):
        return 365
    if re.search(r"\b(?:last|past|previous)\s+12\s+months?\b", low):
        return 365
    if re.search(r"\btoday\b|\bso far\b|\btonight\b", low):
        return 1
    if re.search(r"\bthis week\b|\blast week\b|\bpast week\b|\bweekly\b", low):
        return 7
    if re.search(r"\bthis month\b|\blast month\b|\bpast month\b|\bmonthly\b", low):
        return 30
    return None

def _ai_route(text):
    started = time.time()
    try:
        from gemini_brain import _generate, get_last_usage, is_available
        if not is_available():
            return None
        prompt = f"""Classify the user's Roblox UGC request.
Allowed intents:
- inspect_item
- diagnose_item
- revive_item
- find_opportunities
- create_ideas
- improve_metadata
- check_sales
- check_experiments
- check_visibility
- data_audit
- help
- clarify
Return ONLY JSON:
{{"intent":"...", "item_id": 123 or null, "concept": "short phrase or null", "family": "emote|hair|headwear|face|accessory|clothing|gear|backgrounds|null"}}
Never invent a command or an ID. If unclear, use clarify.
USER: {text[:600]}
"""
        raw = _generate(prompt, json_mode=True, temperature=0.1, max_tokens=250)
        usage = get_last_usage()
        if not raw:
            return None
        import json
        data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        name = str(data.get("intent", "")).strip()
        if name not in INTENTS or name == "clarify":
            return _intent("clarify", question="Can you rephrase that in one sentence?",
                           confidence="low")
        item_id = data.get("item_id")
        try:
            item_id = int(item_id) if item_id else None
        except (TypeError, ValueError):
            item_id = None
        concept = clean_concept(str(data.get("concept") or ""))
        family = str(data.get("family") or "").strip().lower() or None
        if family not in FAMILIES:
            family = None
        print(f"[vanta-router] ai fallback chars={len(prompt)} "
              f"usage={usage or {'estimated_input': round(len(prompt)/4)}} "
              f"intent={name} elapsed={time.time()-started:.2f}s", flush=True)
        route = _intent(name, item_id=item_id, concept=concept, family=family,
                        confidence="ai")
        route["usage"] = usage or {"estimated_input": round(len(prompt) / 4)}
        return route
    except Exception as e:
        print(f"[vanta-router] ai fallback failed: {type(e).__name__}: {e}",
              flush=True)
        return None


class ProxyCtx:
    """Minimal context compatible with existing command callbacks."""
    def __init__(self, message, state=None):
        self.message = message
        self.channel = message.channel
        self.author = message.author
        self.vanta_state = state
        self.sent = []

    async def send(self, content=None, **kwargs):
        self.sent.append({
            "content": content or "",
            "embed": kwargs.get("embed"),
            "embeds": kwargs.get("embeds"),
        })
        return await self.channel.send(content=content, **kwargs)

    def typing(self):
        return self.channel.typing()


async def _fetch_my_items():
    def _fetch():
        from bot_core import get_db
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("""
                SELECT l.item_id, COALESCE(l.title, i.name),
                       COALESCE(i.favorite_count, l.favs_launch, 0)
                FROM launch_ledger l
                LEFT JOIN items i ON i.id = l.item_id
                ORDER BY l.launched_at DESC NULLS LAST
                LIMIT 8
            """)
            rows = cur.fetchall()
            if not rows:
                names = [x.strip() for x in
                         (os.getenv("MY_GROUP_NAMES") or "").split(",")
                         if x.strip()]
                if names:
                    cur.execute("""
                        SELECT id, name, COALESCE(favorite_count, 0)
                        FROM items WHERE lower(creator_name) = ANY(%s)
                        ORDER BY favorite_count DESC NULLS LAST LIMIT 8
                    """, ([n.lower() for n in names],))
                    rows = cur.fetchall()
            return rows
        finally:
            cur.close(); conn.close()

    try:
        return await asyncio.to_thread(_fetch)
    except Exception as e:
        print(f"[vanta] my items failed: {type(e).__name__}: {e}", flush=True)
        return []


async def _fetch_item_title(item_id):
    def _fetch():
        from bot_core import get_db
        conn = get_db(); cur = conn.cursor()
        try:
            cur.execute("SELECT name FROM items WHERE id = %s", (item_id,))
            row = cur.fetchone()
            return row[0] if row else None
        finally:
            cur.close(); conn.close()

    try:
        return await asyncio.to_thread(_fetch)
    except Exception:
        return None


async def _run_registry(bot, message, route, state):
    intent = route["intent"]
    if intent.startswith("conversation_"):
        if intent == "conversation_help":
            state.pending_action = {"intent": "open_help"}
        elif intent == "conversation_focus":
            state.pending_action = None
        await message.channel.send(social_reply(intent, state, message.content or ""))
        return
    if intent.startswith("privacy_"):
        if intent == "privacy_status":
            setting = "on" if state.memory_enabled else "off"
            await message.channel.send(
                "Conversation context storage for this thread/DM is " + setting +
                ". I keep only bounded context, not a full permanent chat archive. "
                "Use 'clear conversation' or 'turn off memory' to change this."
            )
        elif intent == "privacy_clear":
            try:
                await asyncio.to_thread(
                    _clear_persisted_state, message.channel.id, state.user_id
                )
            except Exception:
                await message.channel.send(
                    "I couldn't verify the saved conversation was deleted. "
                    "Please try again; nothing has been confirmed erased."
                )
                return
            _reset_conversation_state(state)
            # Do not immediately store the clear request back in memory.
            state._skip_persist_once = True
            await message.channel.send(
                "Cleared this conversation's saved context. "
                "This does not delete Discord message history."
            )
        elif intent == "privacy_off":
            _reset_conversation_state(state)
            state.memory_enabled = False
            saved = await asyncio.to_thread(
                _save_state, message.channel.id, state.user_id, state
            )
            state._skip_persist_once = True
            if saved:
                await message.channel.send(
                    "Conversation memory is off for this thread/DM. "
                    "I saved only an opt-out marker, not conversation content. "
                    "Existing Discord messages are unaffected."
                )
            else:
                await message.channel.send(
                    "I stopped retaining context in this session, but "
                    "couldn't confirm the database opt-out was saved. "
                    "Please retry later; prior saved context may still exist."
                )
        elif intent == "privacy_on":
            state.memory_enabled = True
            saved = await asyncio.to_thread(
                _save_state, message.channel.id, state.user_id, state
            )
            state._skip_persist_once = True
            if saved:
                await message.channel.send(
                    "Conversation memory is on for this thread/DM. "
                    "I'll save bounded context for follow-up requests."
                )
            else:
                state.memory_enabled = False
                await message.channel.send(
                    "I couldn't confirm memory was enabled in the database. "
                    "It remains off for this session."
                )
        return
    item_id = route.get("item_id")
    switched_item = False
    concept = route.get("concept")
    family = route.get("family")
    days = route.get("days")
    day_offset = int(route.get("day_offset") or 0)
    if intent == "check_sales":
        # Explicit user periods take precedence even if a planner supplied
        # an otherwise valid default for the registered command.
        content = getattr(message, "content", "")
        explicit_days = parse_sales_window(content)
        if explicit_days is not None:
            days = explicit_days
            day_offset = parse_sales_offset(content)
        if day_offset:
            days = 1

    from command_security import (
        CommandNotAuthorized,
        denial_message,
        require_authorized,
    )

    async def _authorized_target(name):
        try:
            require_authorized(name, message.author.id)
            return True
        except CommandNotAuthorized as denied:
            await message.channel.send(denial_message(str(denied)))
            return False

    if intent == "greeting":
        await message.channel.send(
            "Hey — what are we working on? Send an item ID/URL, describe a "
            "concept, or attach an image."
        )
        return
    if intent == "presence":
        await message.channel.send(
            "I'm here. Send an item ID/URL, a concept, or an image and I'll "
            "route it to the right engine."
        )
        return
    if intent == "ack":
        await message.channel.send(
            "Anytime. Send the next item or ask for a follow-up."
        )
        return
    if intent == "cancel":
        state.last_item_id = None
        state.results = []
        await message.channel.send("Stopped. Tell me the next thing you want to do.")
        return
    if intent == "review_title":
        if not await _authorized_target("autopsy"):
            return
        title = (concept or "").strip()
        if not title:
            await message.channel.send("Tell me the exact proposed title.")
            return
        from title_feedback import review_proposal
        try:
            report = await asyncio.wait_for(asyncio.to_thread(
                review_proposal, title, family=family or state.last_family,
                item_id=item_id), timeout=75)
        except asyncio.TimeoutError:
            await message.channel.send(
                "Title review timed out. No listing was modified.")
            return
        except Exception as exc:
            print("[vanta-router] review_title " + type(exc).__name__, flush=True)
            await message.channel.send(
                "The title reviewer is unavailable. No listing was modified.")
            return
        await message.channel.send(report[:1900])
        state.last_intent = "review_title"
        if item_id and item_id != state.last_item_id:
            state.last_item_id = item_id
            state.last_family = family
            state.results = []
        state.pending_intent = None
        state.pending_action = None
        state.last_concept = title
        if family:
            state.last_family = family
        # A speculative name question does not establish an item identity.
        # In particular an inherited old emote ID must not become the active
        # background item merely because it was in previous context.
        if item_id and not family:
            state.last_item_id = item_id
        state.bot_messages.append(report[:500])
        state.bot_messages = state.bot_messages[-6:]
        state.touch()
        return
    if intent == "list_my_items":
        rows = await _fetch_my_items()
        if not rows:
            await message.channel.send(
                "I don't have a tracked launch list yet. Send an item ID/URL, "
                "or run `!launch_sync`."
            )
            return
        state.results = [int(r[0]) for r in rows]
        state.item_titles = {int(r[0]): (r[1] or "") for r in rows}
        state.last_intent = "inspect_item"
        state.pending_action = {
            "intent": state.pending_intent or "inspect_item",
            "items": state.results[:20],
            "created_at": time.time(),
        }
        state.history.append({"intent": "list_my_items", "at": time.time()})
        lines = ["**Your tracked items:**"]
        for index, (item_id, title, favs) in enumerate(rows, 1):
            lines.append(
                f"**{index}.** `{item_id}` — {(title or '?')[:60]} · {int(favs or 0):,}♥"
            )
        lines.append(
            "\nReply with a number or ID. For a title rewrite, say "
            "`change the title of the first one`."
        )
        await message.channel.send("\n".join(lines)[:1900])
        return

    if intent in ("analyze_image", "background_analyze"):
        name = intent
        if not await _authorized_target(name):
            return
        kwargs = ({"notes": (route.get("concept") or message.content or "")[:400]}
                  if intent == "background_analyze" else {})
    elif intent == "help":
        await message.channel.send(
            "I can inspect items, diagnose failures, find niches, generate "
            "titles/descriptions, check sales, and show experiment evidence.\n"
            "Try: `check item 123456789`, `find a low-competition niche`, "
            "or attach an image and say `what do you think?`."
        )
        return
    elif intent in COMMAND_ARGS:
        name, arg_kind = COMMAND_ARGS[intent]
        kwargs = {}
        if intent == "find_opportunities" and family:
            name, arg_kind = "converge", "family"
        if intent == "improve_metadata" and not item_id:
            if concept:
                name, arg_kind = "chain", "concept"
            else:
                await message.channel.send(
                    "Send the item ID or describe the listing you want improved."
                )
                return
        # Authorization must precede title/item-context DB reads.
        if not await _authorized_target(name):
            return
        if name=="autopsy" and "omega_target" in route:
            from omega_command import resolve, clean
            from bot_core import get_db
            target=route["omega_target"]
            if getattr(message.channel,"guild",None):
                return await message.channel.send("Use a direct message for private analysis.")
            if isinstance(target,str):
                try:
                    matches=await asyncio.to_thread(resolve,get_db,target)
                except Exception as exc:
                    print("[omega] resolve failed",type(exc).__name__,flush=True)
                    return await message.channel.send("Portfolio evidence unavailable. Send the asset ID.")
                if len(matches)!=1:
                    if target=="priority":
                        return await message.channel.send("No supported recovery priority among the latest 30 verified group backgrounds.")
                    return await message.channel.send("Which asset ID? "+", ".join(
                        f"{clean(n)} ({i})" for i,n,_ in matches))
                item_id=matches[0][0]
            else:
                item_id=target
        if arg_kind == "item":
            if not item_id:
                await message.channel.send("Send the item ID or Roblox URL first.")
                return
            kwargs = {"item_id": item_id}
            if name=="autopsy" and "omega_mode" in route:
                kwargs["notes"]=route["omega_mode"]
            # Establish active context BEFORE awaiting a long revive/autopsy
            # callback; follow-up turns must not accidentally target an old
            # item. Only do this after command authorization succeeds.
            if intent in ITEM_ACTIONS and state.last_item_id != item_id:
                switched_item = True
                state.last_item_id = item_id
                state.results = []
                state.last_concept = None
                state.pending_intent = None
                state.pending_action = None
                if family:
                    state.last_family = family
                else:
                    state.last_family = None
                state.touch()
            elif family:
                state.last_family = family
        elif arg_kind == "concept":
            if not concept:
                await message.channel.send("Describe the concept in a few words.")
                return
            kwargs = {"args": concept}
        elif arg_kind == "title":
            title = concept or (state.item_titles.get(item_id)
                                if item_id else None)
            if not title and item_id:
                title = await _fetch_item_title(item_id)
            if not title:
                rows = await _fetch_my_items()
                if rows:
                    state.results = [int(r[0]) for r in rows]
                    state.item_titles = {int(r[0]): (r[1] or "") for r in rows}
                    state.pending_intent = "tags"
                    lines = ["**Which item?**"]
                    for i, (iid, name, favs) in enumerate(rows, 1):
                        lines.append(f"**{i}.** `{iid}` — {(name or '?')[:60]}")
                    lines.append("\nReply with a number.")
                    await message.channel.send("\n".join(lines)[:1900])
                else:
                    await message.channel.send(
                        "Send the item name you want tags for."
                    )
                return
            kwargs = {"args": title}
        elif arg_kind == "family":
            if family:
                kwargs = {"family": _convergence_family(family)}
        elif arg_kind == "days":
            if days:
                kwargs = {"days": int(days)}
            if day_offset:
                kwargs = {"days": 1, "day_offset": day_offset}
    else:
        await message.channel.send("I didn't catch that. Try naming the task.")
        return

    command = bot.get_command(name)
    if not command:
        await message.channel.send(f"That engine is unavailable right now (`{name}`).")
        return

    label = {
        "inspect_item": "Checking the item",
        "diagnose_item": "Running a full diagnosis",
        "revive_item": "Building a revival plan",
        "find_opportunities": "Scanning for open niches",
        "create_ideas": "Building a launch direction",
        "improve_metadata": "Rebuilding the listing",
        "check_sales": "Reading recorded sales",
        "check_experiments": "Reading experiment evidence",
        "check_visibility": "Reading visibility coverage",
        "data_audit": "Running the data audit",
        "analyze_image": "Analyzing the image",
        "background_analyze": "Reading your Avatar Background artwork",
    }.get(intent, "Working")
    if name not in ("background_analyze","autopsy"):
        await message.channel.send(f"_{label}…_")

    proxy = ProxyCtx(message, state)
    started = time.time()
    try:
        await asyncio.wait_for(
            command.callback(proxy, **kwargs), timeout=600
        )
    except asyncio.TimeoutError:
        await message.channel.send(
            "_That engine took too long. The legacy command still works: "
            f"`!{name}`._"
        )
        return
    except Exception as e:
        print(f"[vanta-router] {name} failed: {type(e).__name__}: {e}", flush=True)
        await message.channel.send(
            f"_That engine failed (`{type(e).__name__}`). Try `!{name}`._"
        )
        return

    captured = []
    for item in proxy.sent:
        captured.append(item.get("content") or "")
        embed = item.get("embed")
        if embed:
            captured.extend([embed.title or "", embed.description or ""])
            for field in embed.fields:
                captured.extend([field.name, field.value])
    ids = []
    for text in captured:
        ids.extend(int(x) for x in ITEM_ID_RE.findall(text or ""))
    bot_text = " ".join(t for t in captured if t).strip()
    if bot_text and name!="autopsy":
        state.bot_messages.append(bot_text[:500])
        state.bot_messages = state.bot_messages[-6:]
    if ids:
        state.results = list(dict.fromkeys(ids))[:8]
    state.last_intent = intent
    state.last_item_id = item_id or (state.results[0] if state.results else None)
    # A prior emote's concept must never be reattached after successfully
    # selecting an entirely different background item, even when the route
    # carried an inherited concept before the callback ran.
    state.last_concept = None if switched_item else (concept or state.last_concept)
    state.last_family = family or state.last_family
    state.pending_intent = None
    state.history.append({"intent": intent, "item_id": item_id,
                          "concept": concept, "at": time.time()})
    state.history = state.history[-20:]
    state.touch()
    print(f"[vanta-router] intent={intent} cmd={name} "
          f"elapsed={time.time()-started:.2f}s", flush=True)


ITEM_ACTIONS = {"inspect_item", "diagnose_item", "revive_item",
                "improve_metadata"}
CONCEPT_ACTIONS = {"create_ideas"}


def _owner_ids():
    ids = set()
    try:
        from commands_supercomputer import BOT_OWNERS
        ids.update(int(x) for x in BOT_OWNERS)
    except Exception:
        pass
    for key in ("BOT_OWNER_ID", "DISCORD_OWNER_ID"):
        for part in (os.getenv(key) or "").replace(",", " ").split():
            try:
                ids.add(int(part))
            except (TypeError, ValueError):
                continue
    return ids


def build_tool_registry(bot):
    """Names + first-line descriptions of every registered command."""
    if bot is None:
        return []
    cached = getattr(bot, "_vanta_tool_cache", None)
    if cached is not None:
        return cached
    tools = []
    for name, cmd in sorted(bot.all_commands.items()):
        if cmd.aliases and name in cmd.aliases:
            continue  # alias row
        desc = (cmd.help or getattr(cmd.callback, "__doc__", "") or "").strip()
        desc = desc.splitlines()[0][:120] if desc else ""
        tools.append({"command": "!" + name, "description": desc})
    try:
        bot._vanta_tool_cache = tools
    except Exception:
        pass
    return tools


def _planner_prompt(text, has_attachment, state, bot=None):
    last_title = state.item_titles.get(state.last_item_id, "")
    candidates = [
        {"id": i, "name": state.item_titles.get(i, "")}
        for i in (state.results or [])[:6]
    ]
    recent = [m for m in state.messages[-12:] if m]
    recent_bot = [m for m in state.bot_messages[-6:] if m]
    tools_json = json.dumps(build_tool_registry(bot), separators=(",", ":"))
    pending = json.dumps(state.pending_action or {}, default=str)
    return f"""You are VANTA, an elite, witty, brutally honest UGC strategy AI.
You understand slang, jokes, typos, vague descriptions and multi-step requests.
You choose one action that uses real bot data; you never invent item IDs.

TOOL REGISTRY (registered bot commands; use as capability reference, not as actions)
{tools_json}

ALLOWED ACTIONS
- inspect_item: check/verdict/keep-or-kill/performance of one existing item
- diagnose_item: why an item is failing or underperforming
- revive_item: revive/rebuild/relaunch an item
- find_opportunities: niches, trends, gaps, what to create next
- create_ideas: new concept, title ideas, brainstorm for a new item
- improve_metadata: change/improve title, description, or listing of an item
- review_title: critique the exact title suggested by the user without changing it
- tags: craft an optimized description (no tag lists; Roblox removed tags)
- analyze_image: attached image critique
- check_sales: recorded sales/revenue
- check_experiments: experiment results/uplift
- check_visibility: search visibility coverage
- data_audit: data quality/integrity
- help: explain capabilities
- clarify: ask one short question when a required target is unclear

CAPABILITIES BEHIND THESE ACTIONS (choose the closest action; never output a
command name as the action)
- inspect_item -> verdict on an item (keep/rename/kill)
- diagnose_item -> autopsy: why it failed, what to change
- revive_item -> full relaunch plan for a dead item
- improve_metadata -> rebuild an existing listing's title/description
- review_title -> read-only critique of a specific candidate name; no rename
- create_ideas -> chain/brainstorm: new concept, verified titles, launch plan
- find_opportunities -> niches, gaps, rising keywords, what to make next
- tags -> keyword ideas for a name/item
- analyze_image -> attached image feedback
- check_sales -> recorded sales, revenue, per-item sales
- check_experiments -> applied/ignored advice, measured outcomes
- check_visibility -> search visibility coverage
- data_audit -> data quality and coverage
- help -> what the bot can do, command names, how to use it
If the user names a specific command (xray, playbook, whale, revsim, etc.),
map it to the closest action above and let the system run it; do not invent.

RULES
- Resolve "it", "this", "that", "my item", "the listing" to last_item when available.
- Resolve "the second one"/"number 2"/"that one" from candidates.
- Inherit last_concept when the user says "same", "again", "that", or omits the theme but clearly means it.
- Never invent an item ID or a command. Only use IDs present in context or explicit in the message.
- If the user asks to use their existing/current item name, use last_item.
- If the action needs an item and none is known, use clarify.
- If the action needs a concept and none is given or inherited, use clarify.
- A rename/retitle/rebrand toward a theme is create_ideas with that theme — never diagnose_item for a rename.
- If asked "what if I call/name it X", "is X a good title", "can I rename as X",
  "should I rename it to X", or "review the title X", review_title; preserve
  exact spelling; do not interpret a rename QUESTION as an instruction to rename.
- If a rename question has no proposed name, ask for the title; never run chain.
- "why is it dead / what went wrong / fix it" about an item is diagnose_item, not create_ideas.
- Tags/SEO/keywords requests are tags; use last_item when the user implies their own item.
- Small talk ("thanks", "lol", "ok") is ack; capability questions are help. Do not invent work for small talk.
- Prefer the user's wording for concept; do not translate or embellish it.
- A message that is only an item name or partial name refers to that existing item;
  use the pending action (or inspect_item), never create_ideas from a name fragment.
- For tags with no known item, item_id may be null; the system will list their items.
- Return JSON ONLY, no markdown.

EXAMPLES
"rename viral russian" -> {{"action":"create_ideas","concept":"viral russian"}}
"call it russian dance instead" -> {{"action":"create_ideas","concept":"russian dance"}}
"what if I call it Russian Dance Emote?" -> {{"action":"review_title","concept":"Russian Dance Emote"}}
"can I rename as Haunted Security Office?" -> {{"action":"review_title","concept":"Haunted Security Office"}}
"make my listing cuter" -> {{"action":"improve_metadata"}} (last_item)
"i need a description for it" -> {{"action":"improve_metadata"}} (last_item)
"why is it flopping" -> {{"action":"diagnose_item"}} (last_item)
"what about the first one" -> {{"action":"inspect_item"}} (candidates[0])
"same but for hair" -> create_ideas with last_concept + family hair
"how are sales" -> check_sales
"thanks" -> ack

CONTEXT
last_item: {state.last_item_id} ({last_title})
last_concept: {state.last_concept}
last_intent: {state.last_intent}
candidates: {candidates}
pending_action: {pending}
recent_user_messages: {recent}
recent_bot_messages: {recent_bot}
has_attachment: {has_attachment}

JSON SCHEMA
{{"action": "one_allowed_action", "item_id": 123 or null,
  "concept": "short phrase or null", "family": "emote|hair|headwear|face|accessory|clothing|gear|backgrounds|null",
  "confidence": 0.0, "clarify": "one short question or null"}}

USER MESSAGE
{text[:800]}
"""


def _validate_plan(plan, state, has_attachment):
    if not isinstance(plan, dict):
        return None
    action = str(plan.get("action") or "").strip()
    if action == "clarify":
        question = str(plan.get("clarify") or "").strip()
        return _intent("clarify", confidence="ai",
                       question=(question or "Can you tell me a bit more?")[:200])
    # Only exact user text may request privacy changes; model plans cannot.
    if action.startswith(("privacy_", "conversation_")):
        return None
    if action not in INTENTS or action == "review_title":
        # Title reviews are extracted from literal user text by a deterministic
        # parser so that AI planning cannot invent or alter the proposed name.
        return None
    item_id = plan.get("item_id")
    try:
        item_id = int(item_id) if item_id else None
    except (TypeError, ValueError):
        item_id = None
    concept = clean_concept(str(plan.get("concept") or ""))
    if concept and concept.lower() in _EMPTY_CONCEPTS:
        concept = None
    family = str(plan.get("family") or "").strip().lower() or None
    if family not in FAMILIES:
        family = None
    if action in CONCEPT_ACTIONS and not concept:
        concept = state.last_concept
    if not family:
        family = state.last_family
    confidence = plan.get("confidence")
    try:
        confidence = float(confidence) if confidence is not None else 0.5
    except (TypeError, ValueError):
        confidence = 0.5

    if action in ITEM_ACTIONS:
        item_id = item_id or state.last_item_id
        if not item_id:
            return _intent("clarify", question="Which item? Send the ID or URL.",
                           confidence="low")
    if action == "tags":
        item_id = item_id or state.last_item_id
    if action in CONCEPT_ACTIONS and not concept:
        return _intent("clarify",
                       question="Describe the concept or theme in a few words.",
                       confidence="low")
    if action == "improve_metadata" and not item_id and not concept:
        return _intent("clarify",
                       question="Send the item ID or describe the listing you want improved.",
                       confidence="low")
    if action in ("analyze_image", "background_analyze") and not has_attachment:
        return _intent("clarify",
                       question="Attach the image you want me to analyze.",
                       confidence="low")
    if confidence < 0.40 and not item_id and not concept:
        return _intent("clarify", question="Can you say that another way?",
                       confidence="low")
    return _intent(action, item_id=item_id, concept=concept, family=family,
                   confidence="ai")


def _planner_ai(text, has_attachment, state):
    started = time.time()
    bot = getattr(state, "_planner_bot", None)
    try:
        from gemini_brain import _generate, get_last_usage, is_available
        if not is_available():
            return None
        prompt = _planner_prompt(text, has_attachment, state, bot)
        raw = _generate(prompt, json_mode=True, temperature=0.0, max_tokens=400)
        usage = get_last_usage()
        if not raw:
            return None
        data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        print(f"[vanta-planner] usage={usage or {'estimated_input': round(len(prompt)/4)}} "
              f"elapsed={time.time()-started:.2f}s", flush=True)
        return data
    except Exception as e:
        print(f"[vanta-planner] failed: {type(e).__name__}: {e}", flush=True)
        return None


def _is_selection(text):
    return bool(SELECTION_RE.fullmatch((text or "").strip()))


def _match_item_by_name(text, state):
    """Resolve a phrase like 'revive viral russian kick' to a known item by
    token overlap with tracked titles, instead of defaulting to last_item."""
    if not text:
        return None
    given = set(re.findall(r"[a-z0-9]+", (text or "").lower()))
    titles = {}
    for i in (state.results or []):
        t = state.item_titles.get(i)
        if t:
            titles[i] = t.lower()
    for i, t in state.item_titles.items():
        if i not in titles and t:
            titles[i] = t.lower()
    best_id, best_score = None, 0.0
    for i, t in titles.items():
        toks = set(re.findall(r"[a-z0-9]+", t))
        if not toks:
            continue
        overlap = given & toks
        score = len(overlap) / len(toks)
        if score > best_score and len(overlap) >= 2:
            best_id, best_score = i, score
    return best_id if best_score >= 0.5 else None


RENAME_RE = re.compile(
    r"\b(?:re-?name|retitle|re-?title|rebrand|re-?brand|"
    r"change\s+(?:its\s+|the\s+)?name)\b(.*)$", re.I)

# Concepts that are just the request itself; they must never seed a chain.
_EMPTY_CONCEPTS = {
    "an item", "the item", "item", "my item", "this", "that", "it",
    "thing", "something", "an item please", "a listing", "listing",
}

FILLER_RE = re.compile(
    r"^(?:alr|alright|ok|okay|so|hey|yo|hi|hello|um|uh|pls|please|"
    r"can you|can u|could you|would you|i wanna|i want to|i want|"
    r"i need to|i need|need to|let'?s|help me|i'd like to|id like to|"
    r"gonna|quick question|question)[\s,]+", re.I)

REPLACE_RE = re.compile(
    r"^(?:to|into|as|it|this|that|my item|the item|an item|the listing|"
    r"my listing|please|pls)\b[\s,]*", re.I)


def _strip_fillers(text):
    """Drop conversational lead-ins so `alr i wanna rename x` behaves like
    `rename x`."""
    cleaned = (text or "").strip()
    while True:
        nxt = FILLER_RE.sub("", cleaned, count=1).strip()
        if nxt == cleaned:
            break
        cleaned = nxt
    return cleaned or (text or "").strip()


def _rename_concept(text):
    """Extract the new theme from any rename phrasing."""
    m = RENAME_RE.search((text or "").strip())
    if not m:
        return None
    rest = m.group(1).strip(" ,.!?-")
    while True:
        nxt = REPLACE_RE.sub("", rest, count=1).strip(" ,.!?-")
        if nxt == rest:
            break
        rest = nxt
    return rest or None


_BARE_RENAME_RE = re.compile(
    r"^(?:re-?name|re-?title|retitle)"
    r"(?:\s+(?:it|this|that|an item|my item|my background|the background|"
    r"my emote|the emote|the item))?"
    r"(?:\s+(?:to|as|into))?\s*[.?!]*$", re.I
)


def _bare_rename_request(text):
    """A rename request with NO proposed name must not call autopsy/chain.

    Works on casual phrases after stripping conversational filler, while
    leaving explicit imperative rename-to-X legacy behavior unchanged.
    """
    return bool(_BARE_RENAME_RE.fullmatch(_strip_fillers(text).strip()))


_RENAME_ACTION_RE = re.compile(
    r"^(?:re-?name|re-?title|retitle|rebrand|"
    r"change\s+(?:(?:the|my|its)\s+)?(?:name|title))\b",
    re.I,
)


def _rename_action_route(text, state):
    """Route rename intent deterministically, respecting explicit item IDs.

    Deliberately distinguishes explicit asset rename requests from unspecified
    creative ideas. No Roblox calls or edits, autopsies or AI planning here.
    """
    raw = (text or "").strip()
    cleaned = _strip_fillers(raw)
    conversational = bool(re.match(
        r"^(?:(?:can|could|should|would)\s+i\b|what\s+if\s+i\b|"
        r"i\s+(?:want|wanna|need|would\s+like|plan)\b)",
        raw, re.I))
    cleaned = re.sub(
        r"^(?:(?:can|could|should|would)\s+i\s+|"
        r"what\s+if\s+i\s+)", "", cleaned, count=1, flags=re.I)
    verb = _RENAME_ACTION_RE.match(cleaned)
    if not verb:
        return None

    explicit_id = extract_item_id(raw)
    requested_family = detect_family(raw)
    selected_id = explicit_id or state.last_item_id
    if (not explicit_id and requested_family and state.last_family
            and requested_family != state.last_family):
        selected_id = None

    rest = cleaned[verb.end():].strip()
    # Only an explicit delimiter constitutes an actual proposed title.
    # An item ID, asset family or "it" alone is NOT a title.
    candidate_match = re.search(r"\b(?:to|as|into|like)\s+(.+)$", rest, re.I)
    candidate = candidate_match.group(1).strip(" \t\r\n,.'\"!?") if candidate_match else None
    if candidate and (not 3 <= len(candidate) <= 80
                      or len(candidate.split()) > 12
                      or not re.search(r"[a-zA-Z]", candidate)
                      or candidate.casefold() in {"my item", "this", "it", "something"}):
        candidate = None

    no_title = not candidate and bool(
        explicit_id or _bare_rename_request(raw)
        or re.fullmatch(
            r"\s*(?:(?:my|the|this|an)\s+)?"
            r"(?:(?:item|background|emote|animation|accessory|"
            r"clothing|hat|beanie|listing|it))?"
            r"\s*[?.!]*", rest, re.I)
    )
    if not no_title and not (candidate and (explicit_id or conversational)):
        return None

    if selected_id and explicit_id and state.last_item_id != explicit_id:
        # Explicit target switches all older item context.
        state.last_item_id = selected_id
        state.last_family = requested_family
        state.last_concept = None
        state.results = []
        state.pending_chain = None
        state.pending_intent = None
        state.pending_action = None
    elif selected_id and requested_family:
        state.last_family = requested_family

    family = requested_family or (state.last_family if selected_id else None)
    if not selected_id:
        if re.search(r"\ban item\b", raw, re.I) and not explicit_id:
            return _intent("list_my_items", confidence="high")
        return _intent("clarify", question="Which item should I rename? "
                       "Send its asset ID or catalog URL.", confidence="high")

    if candidate:
        state.pending_intent = None
        state.pending_action = None
        state.touch()
        return _intent("review_title", item_id=selected_id, family=family,
                       concept=candidate, confidence="high")

    state.pending_intent = "review_title"
    state.pending_action = {
        "intent": "review_title", "item_id": selected_id,
        "family": family, "created_at": time.time(),
    }
    state.touch()
    return _intent(
        "clarify", item_id=selected_id, family=family,
        question=("I selected item " + str(selected_id) +
                  (" (" + family + ")" if family else "") +
                  ". What exact new title do you want me to review? "
                  "I won't change the listing."),
        confidence="high",
    )


def _pending_title_reply(text, state):
    """Accept a bare candidate only after VANTA asked for a title."""
    action = state.pending_action if isinstance(state.pending_action, dict) else {}
    if state.pending_intent != "review_title" or action.get("intent") != "review_title":
        return None
    candidate = (text or "").strip().strip(" \t\r\n\"'“”‘’")
    if not 3 <= len(candidate) <= 80 or len(candidate.split()) > 12:
        return None
    low = candidate.lower().strip(" .!?")
    if low in {"yes", "no", "ok", "cancel", "stop", "never mind", "skip",
               "rename", "rename it", "help", "thanks"}:
        return None
    if (candidate.startswith("!") or extract_item_id(candidate)
            or re.match(
                r"^(?:(?:can|could|should|would)\s+i\b|what\s+if\b|"
                r"i\s+(?:want|wanna|need|would)\b)", low)
            or re.match(
                r"^(?:rename|re-?name|retitle|rebrand|"
                r"change\s+(?:the\s+)?name)\b", low)
            or re.search(r"\b(?:please|can you|could you|check my|show me|"
                         r"find me|revive|autopsy|sales|report)\b", low)):
        return None
    if not re.search(r"[a-zA-Z]", candidate):
        return None
    return candidate


async def plan_message(text, has_attachment, state, bot=None):
    if not has_attachment:
        scene = re.fullmatch(r"(?i)(?:please )?(?:research|analyze|analyse|review) (?:my |the |a )?(?:avatar )?background[: ]+(.+)",text.strip())
        if scene and not extract_item_id(text):
            return _intent("background_analyze",concept=scene[1],family="backgrounds")
        from omega_command import dm_route
        request = dm_route(text,state.last_item_id)
        if request:
            target, mode = request
            route = _intent("diagnose_item",item_id=target if isinstance(target,int) else None,
                            family="backgrounds")
            route.update(omega_target=target,omega_mode=mode)
            return route
    # Deterministic item/action understanding precedes memory inference,
    # generic creative routing and the AI planner.
    if not has_attachment:
        direct_rename = _rename_action_route(text, state)
        if direct_rename:
            return direct_rename
    # An explicit title-selection follow-up must use the item and family
    # previously requested, not a stale autopsy target or unrelated concept.
    if not has_attachment:
        if _bare_rename_request(text):
            target = extract_item_id(text) or state.last_item_id
            if target:
                state.pending_intent = "review_title"
                state.pending_action = {
                    "intent": "review_title", "item_id": target,
                    "family": state.last_family, "created_at": time.time(),
                }
                return _intent(
                    "clarify", item_id=target, family=state.last_family,
                    question=("What exact new title should I review for item `" +
                              str(target) + "`" +
                              (" (" + state.last_family + ")" if state.last_family else "") +
                              "? I won't rename or publish it."),
                    confidence="high")
            # Preserve the useful existing picker for an explicitly
            # unspecified item; do not guess the previously selected emote.
            if re.search(r"\ban item\b", text, re.I):
                return _intent("list_my_items", confidence="high")
            return _intent(
                "clarify", question="Which item do you want to rename? "
                "Send its ID or Roblox catalog URL.", confidence="high")
        reply = _pending_title_reply(text, state)
        if reply:
            action = state.pending_action
            return _intent(
                "review_title", concept=reply,
                item_id=action.get("item_id"),
                family=action.get("family"),
                confidence="high")
    # Recognize casual/privacy turns before filler removal or AI planning.
    # Full-match semantics prevent "hi, analyze this item" from becoming small talk.
    social = (classify_social(text, state=state)
              if not has_attachment and _v2_enabled(state.user_id) else None)
    if social:
        return _intent(social, confidence="high")
    # Drop conversational lead-ins ("alr", "i wanna", "can you") first.
    text = _strip_fillers(text)
    # Title questions must bypass rename heuristics and the AI planner.
    from title_feedback import proposed_title, title_review_question
    proposal = proposed_title(text) if not has_attachment else None
    if proposal:
        return _intent("review_title",
                       item_id=(extract_item_id(text) or (
                           None if detect_family(text) and state.last_family
                           and detect_family(text) != state.last_family
                           else state.last_item_id)),
                       concept=proposal,
                       family=(detect_family(text) or state.last_family),
                       confidence="high")
    if not has_attachment and title_review_question(text):
        return _intent(
            "clarify", question="What exact title are you considering? "
            "I'll critique it without changing your item.", confidence="high")

    # A pending chain offer from image analysis accepts yes/no.
    pending_chain = getattr(state, "pending_chain", None)
    if pending_chain and not has_attachment:
        low = (text or "").strip().lower()
        if re.fullmatch(r"(yes|y|yeah|yep|ok|okay|sure|do it|start|go|run it|run)[.!]*", low):
            state.pending_chain = None
            concept = pending_chain.get("concept")
            fam = pending_chain.get("family")
            if concept and fam and not concept.lower().startswith(f"{fam}:"):
                concept = f"{fam}:{concept}"
            return _intent("create_ideas", concept=concept,
                           family=fam, confidence="high")
        if re.fullmatch(r"(no|n|nah|nope|skip|not now|later|never mind)[.!]*", low):
            state.pending_chain = None
            return _intent("ack", confidence="high")
    # Deterministic fast path for bare IDs/URLs and small talk.
    fast = classify_intent(text, has_attachment=has_attachment, state=state,
                          use_ai=False)
    if fast["intent"] in ("greeting", "presence", "ack", "cancel", "help"):
        return fast
    # Explicit user-supplied IDs are authoritative for item actions. Never
    # let the AI planner inherit a different remembered item or UGC family.
    if extract_item_id(text) and fast["intent"] in ITEM_ACTIONS:
        return fast
    if extract_item_id(text) and fast["intent"] in ("create_ideas", "clarify"):
        # Ambiguous ID-bearing prompts must never launch chain by accident.
        return _intent(
            "clarify", item_id=extract_item_id(text),
            family=detect_family(text),
            question="I see item " + str(extract_item_id(text)) +
                     ". Do you want a revival, a diagnosis, or a title "
                     "review? Tell me the task; I won't launch a chain.",
            confidence="high")
    if fast["intent"] in ("check_sales", "check_experiments",
                          "check_visibility", "data_audit", "list_my_items",
                          "improve_metadata", "tags", "analyze_image",
                           "background_analyze"):
        return fast
    if extract_item_id(text) and re.fullmatch(
        r"(?:https?://\S+|\d{6,20})[.! ]*", (text or "").strip().lower()
    ):
        return fast
    if (text or "").strip().startswith("!"):
        return fast
    # Resolve an item by name, and derive the intent from the verb.
    matched = _match_item_by_name(text, state)
    if matched:
        low = (text or "").lower()
        if re.search(r"\breviv", low):
            intent = "revive_item"
        elif re.search(r"\b(autopsy|diagnos|why|fail|wrong|dead)\b", low):
            intent = "diagnose_item"
        elif re.search(r"\btags?\b", low):
            intent = "tags"
        elif re.search(r"\b(title|description|desc|listing|metadata|rename|improve|rewrite)\b", low):
            intent = "improve_metadata"
        elif re.search(r"\b(check|inspect|verdict|look at|how is)\b", low):
            intent = "inspect_item"
        else:
            intent = (state.pending_intent or state.last_intent
                      or fast.get("intent"))
        if intent in ITEM_ACTIONS or intent == "tags":
            return _intent(intent, item_id=matched, concept=fast.get("concept"),
                           family=fast.get("family"), confidence="high")
    # "rename to <theme>" is a new-concept request, never a diagnosis.
    if RENAME_RE.search((text or "").strip()):
        concept = _rename_concept(text)
        target = state.last_item_id
        if concept:
            pick = re.match(
                r"^(?:item\s+)?(\d{6,20}|[1-5]|first|second|third|fourth|fifth)"
                r"\s*(?:to|into|as)?\s*(.+)$", concept, re.I)
            if pick:
                token, concept = pick.group(1).lower(), pick.group(2).strip()
                index = {"1": 0, "first": 0, "2": 1, "second": 1, "3": 2,
                         "third": 2, "4": 3, "fourth": 3, "5": 4,
                         "fifth": 4}.get(token)
                if index is not None and index < len(state.results or []):
                    target = state.results[index]
                elif token.isdigit() and len(token) >= 6:
                    target = int(token)
        if concept:
            state.last_concept = concept
            if fast.get("family"):
                state.last_family = fast["family"]
            return _intent("create_ideas", concept=concept,
                           family=fast.get("family"),
                           item_id=target, confidence="high")
        if state.last_item_id:
            return _intent("improve_metadata", item_id=state.last_item_id,
                           confidence="high")
        # Listing for a rename request: remember what to do with the choice.
        state.pending_intent = "improve_metadata"
        state.pending_action = {"intent": "improve_metadata",
                                "created_at": time.time()}
        return _intent("list_my_items", confidence="high")
    # Ordinals/numbers are already resolved against pending context.
    if _is_selection(text) and fast["intent"] != "clarify":
        return fast

    now = time.time()
    owner = is_owner(state.user_id)
    state.ai_calls = [t for t in state.ai_calls if now - t < 3600]
    allowed, _reason = allow_planner_ai(state.user_id, owner=owner)
    if not allowed:
        # Deterministic routing remains available; no provider call is made.
        return fast
    # Count the attempt even if the provider fails, times out, or returns an
    # invalid plan. The process-global limiter is keyed by user, so new
    # threads/sessions cannot reset the allowance.
    state.ai_calls.append(now)
    state._planner_bot = bot
    try:
        plan = await asyncio.wait_for(
            asyncio.to_thread(_planner_ai, text, has_attachment, state),
            timeout=30,
        )
    except asyncio.TimeoutError:
        print("[vanta-planner] timeout", flush=True)
        plan = None
    except Exception as exc:
        print(f"[vanta-planner] failed: {type(exc).__name__}", flush=True)
        plan = None
    # ReAct plans may arrive as {"actions":[{command,args}], "chat_response"}.
    if isinstance(plan, dict) and plan.get("actions") and not plan.get("action"):
        first = plan["actions"][0] or {}
        cmd = str(first.get("command") or "").lstrip("!").lower()
        mapped = {
            "autopsy": "diagnose_item", "verdict": "inspect_item",
            "revive": "revive_item", "revive_item": "revive_item",
            "chain": "create_ideas", "brainstorm": "create_ideas",
            "tags": "tags", "desc_forge": "tags",
            "analyze_image": "analyze_image", "sales_report": "check_sales",
            "experiments": "check_experiments", "visibility": "check_visibility",
            "data_audit": "data_audit", "converge": "find_opportunities",
        }.get(cmd, "clarify")
        plan = dict(plan)
        plan["action"] = mapped
    route = _validate_plan(plan, state, has_attachment)
    if route and isinstance(plan, dict):
        route["chat_response"] = str(plan.get("chat_response") or "")[:200]
    if route:
        if route.get("concept"):
            state.last_concept = route["concept"]
        if route.get("family"):
            state.last_family = route["family"]
        return route
    return fast


async def handle_message(bot, message, state):
    text = (message.content or "").strip()
    has_attachment = bool(message.attachments)
    if not text and not has_attachment:
        await message.channel.send("Send a message, an item ID, or an image.")
        return
    # Don't retain privacy-control messages or content when opted out.
    privacy_request = (
        (classify_social(text, state) or "").startswith("privacy_")
        if not has_attachment and _v2_enabled(state.user_id) else False
    )
    if state.memory_enabled and not privacy_request:
        state.messages.append(text[:400])
        state.messages = state.messages[-12:]
    route = await plan_message(text, has_attachment, state, bot=bot)
    if route["intent"] == "clarify":
        names = [t for t in list(state.item_titles.values())[:2] if t]
        if route.get("question"):
            question = route["question"]
        elif len(names) == 2:
            question = (f"I didn't catch that. Did you mean **{names[0]}** or "
                        f"**{names[1]}**? Or type `!guide` for the tool list.")
        else:
            question = ("I didn't catch that. Did you mean one of your "
                        "tracked items? Or type `!guide` for the tool list.")
        await message.channel.send(question)
        if not getattr(state, "_skip_persist_once", False):
            await asyncio.to_thread(_save_state, message.channel.id,
                                    state.user_id, state)
        else:
            state._skip_persist_once = False
        return
    # Optional short ReAct acknowledgement before the command output.
    ack = (route.get("chat_response") or "").strip()
    if ack and len(ack) <= 200:
        await message.channel.send(ack)
    await _run_registry(bot, message, route, state)
    if not state.memory_enabled:
        _reset_conversation_state(state)
        state.memory_enabled = False
    if not getattr(state, "_skip_persist_once", False):
        await asyncio.to_thread(_save_state, message.channel.id,
                                state.user_id, state)
    else:
        state._skip_persist_once = False


async def maybe_handle(bot, message):
    if isinstance(message.channel, discord.DMChannel):
        if message.author.bot:
            return True
        if (message.content or "").startswith("!"):
            return False
        try:
            state = await STORE.get_dm(message.channel.id, message.author.id)
            await handle_message(bot, message, state)
        except Exception as e:
            print(f"[vanta] DM handling failed: {type(e).__name__}: {e}",
                  flush=True)
        return True

    expected_user = thread_user_id(message.channel)
    if expected_user is None:
        return False
    if message.author.bot or message.author.id != expected_user:
        return True
    if (message.content or "").startswith("!"):
        return False
    state = STORE.get(message.channel.id, expected_user)
    if state is not None and state.user_id != expected_user:
        print("[vanta] thread ownership mismatch — ignored", flush=True)
        return True
    try:
        await handle_message(bot, message, state)
    except Exception as e:
        print(f"[vanta] message handling failed: {type(e).__name__}: {e}", flush=True)
        try:
            await message.channel.send("_Something went wrong. Try `!help`._")
        except Exception:
            pass
    return True


class _SyntheticMessage:
    def __init__(self, channel, author, content):
        self.channel = channel
        self.author = author
        self.content = content
        self.attachments = []
        self.id = 0
        self.created_at = None


async def start_conversation(interaction, bot, starter=None):
    channel = interaction.channel
    if not isinstance(channel, discord.TextChannel):
        return await interaction.response.send_message(
            "Start me from a normal text channel so I can create your thread.",
            ephemeral=True,
        )
    try:
        thread = await channel.create_thread(
            name=thread_name(interaction.user.id),
            type=discord.ChannelType.public_thread,
            auto_archive_duration=1440,
            reason="VANTA conversation",
        )
    except Exception as e:
        print(f"[vanta] thread create failed: {type(e).__name__}: {e}", flush=True)
        return await interaction.response.send_message(
            "I need **Create Public Threads** permission here.",
            ephemeral=True,
        )
    STORE.create(thread.id, interaction.user.id)
    await thread.send(INTRO_TEXT)
    await interaction.response.send_message(
        f"Your conversation is open: {thread.mention}", ephemeral=True
    )
    if starter:
        state = STORE.get(thread.id, interaction.user.id)
        await handle_message(
            bot, _SyntheticMessage(thread, interaction.user, starter), state
        )


async def start_dm_conversation(interaction):
    # Acknowledge the click before either Discord DM request can take time.
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        dm = await asyncio.wait_for(interaction.user.create_dm(), timeout=12)
        await asyncio.wait_for(dm.send(PRIVATE_INTRO), timeout=12)
    except discord.Forbidden as exc:
        print(f"[vanta] DM blocked by Discord (code {exc.code})", flush=True)
        status = ("Discord blocked my DM. Allow direct messages from this server, "
                  "check that the bot is unblocked, then try again.")
    except (discord.HTTPException, asyncio.TimeoutError) as exc:
        print(f"[vanta] DM delivery failed: {type(exc).__name__}", flush=True)
        status = "Discord couldn't deliver the DM right now. Try Private (DM) again."
    else:
        status = "🔒 Private conversation opened in your DMs."
    await interaction.edit_original_response(content=status)
