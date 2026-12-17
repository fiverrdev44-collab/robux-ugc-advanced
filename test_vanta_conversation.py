"""Pure tests for the conversational router. No Discord connection required."""
import asyncio
from types import SimpleNamespace
from unittest import mock

import command_security as cs
import vanta_conversation as vc
from vanta_conversation import (
    ConversationState, ConversationStore, classify_intent, clean_concept,
    extract_item_id, _intent, INTENTS, _run_registry,
    thread_name, parse_thread_name, parse_sales_window,
)


def test_item_extraction():
    assert extract_item_id("check this https://www.roblox.com/catalog/121930221694467/x") == 121930221694467
    assert extract_item_id("item 92364796546749 please") == 92364796546749
    assert extract_item_id("no id here") is None
    print("PASS item extraction")


def test_core_intents():
    cases = [
        ("yo check this item 121930221694467", "inspect_item"),
        ("chek this item 121930221694467", "inspect_item"),
        ("why is this item doing so badly? 121930221694467", "diagnose_item"),
        ("what went wrong with 121930221694467", "diagnose_item"),
        ("revive this item 121930221694467", "revive_item"),
        ("find me a niche with low competition", "find_opportunities"),
        ("what's trending and where is there a gap?", "find_opportunities"),
        ("give me ideas for a kawaii cat beanie", "create_ideas"),
        ("fix the title and description 121930221694467", "improve_metadata"),
        ("how much have i made recently?", "check_sales"),
        ("show my experiment results", "check_experiments"),
        ("show my search visibility", "check_visibility"),
        ("run a data audit", "data_audit"),
    ]
    for text, expected in cases:
        got = classify_intent(text, use_ai=False)["intent"]
        assert got == expected, (text, got, expected)
    print("PASS core intent routing")


def test_conversational_glue():
    assert classify_intent("hi", use_ai=False)["intent"] == "greeting"
    assert classify_intent("Did u disconnect?", use_ai=False)["intent"] == "presence"
    assert classify_intent("thanks", use_ai=False)["intent"] == "ack"
    assert classify_intent("yo check this item 121930221694467",
                           use_ai=False)["intent"] == "inspect_item"
    assert classify_intent("check my item", use_ai=False)["intent"] == "list_my_items"
    assert classify_intent("tags", use_ai=False)["intent"] == "tags"
    assert classify_intent("tags cute beanie", use_ai=False)["concept"] == "cute beanie"
    assert classify_intent("tags", use_ai=False)["intent"] == "tags"
    assert classify_intent("tags cute beanie", use_ai=False)["concept"] == "cute beanie"
    bare = classify_intent("99610366014241", use_ai=False)
    assert bare["intent"] == "inspect_item" and bare["item_id"] == 99610366014241
    state = ConversationState(user_id=1)
    state.last_item_id = 99610366014241
    assert classify_intent("check", state=state, use_ai=False)["item_id"] == 99610366014241
    assert classify_intent("change title of my old item",
                           use_ai=False)["intent"] == "list_my_items"
    route = classify_intent("I want to inspect or change title of my item",
                            use_ai=False)
    assert route["intent"] == "list_my_items"
    print("PASS conversational glue")


def test_image_and_help():
    assert classify_intent("yo i made this, how does it look?",
                           has_attachment=True, use_ai=False)["intent"] == "analyze_image"
    assert classify_intent("what can you do?", use_ai=False)["intent"] == "help"
    print("PASS image and help routing")


def test_followups():
    state = ConversationState(user_id=1)
    state.results = [111111111111, 222222222222]
    state.last_intent = "inspect_item"
    state.last_item_id = 111111111111
    assert classify_intent("the second one", state=state, use_ai=False)["item_id"] == 222222222222
    assert classify_intent("the first one", state=state, use_ai=False)["item_id"] == 111111111111
    changed = classify_intent("change the title of the first one",
                              state=state, use_ai=False)
    assert changed["intent"] == "improve_metadata" and changed["item_id"] == 111111111111
    state.pending_intent = "tags"
    state.item_titles = {111111111111: "Aura Dance Emote"}
    picked = classify_intent("1", state=state, use_ai=False)
    assert picked["intent"] == "tags" and picked["item_id"] == 111111111111
    existing = classify_intent("can i use my existing name of item?",
                               state=state, use_ai=False)
    assert existing["intent"] == "tags"
    state.pending_intent = "tags"
    state.item_titles = {111111111111: "Aura Dance Emote"}
    picked = classify_intent("1", state=state, use_ai=False)
    assert picked["intent"] == "tags" and picked["item_id"] == 111111111111
    existing = classify_intent("can i use my existing name of item?",
                               state=state, use_ai=False)
    assert existing["intent"] == "tags"
    assert classify_intent("go deeper", state=state, use_ai=False)["intent"] == "diagnose_item"
    same = classify_intent("same for this item 333333333333", state=state, use_ai=False)
    assert same["intent"] == "inspect_item" and same["item_id"] == 333333333333
    better = classify_intent("make a better title and description", state=state, use_ai=False)
    assert better["intent"] == "improve_metadata" and better["item_id"] == 111111111111
    print("PASS follow-up context")


def test_family_and_concept():
    route = classify_intent("find a low competition beanie niche", use_ai=False)
    assert route["intent"] == "find_opportunities" and route["family"] == "headwear"
    assert clean_concept("give me ideas for a kawaii cat beanie") == "kawaii cat beanie"
    assert clean_concept("i want to change tags") is None
    change_tags = classify_intent("i want to change tags", use_ai=False)
    assert change_tags["intent"] == "tags" and change_tags["concept"] is None
    item_tags = classify_intent("change tags of item 121930221694467", use_ai=False)
    assert item_tags["intent"] == "tags" and item_tags["concept"] is None
    assert item_tags["item_id"] == 121930221694467
    print("PASS family and concept extraction")


def test_sales_window_parsing_and_routing():
    assert parse_sales_window("Whats the sales today") == 1
    assert parse_sales_window("what are today's sales?") == 1
    assert parse_sales_window("sales last 7 days") == 7
    assert parse_sales_window("revenue past 14 days") == 14
    assert parse_sales_window("how are my sales") is None

    route = classify_intent("Whats the sales today", use_ai=False)
    assert route["intent"] == "check_sales" and route["days"] == 1
    route_week = classify_intent("show me sales for the last 7 days", use_ai=False)
    assert route_week["intent"] == "check_sales" and route_week["days"] == 7

    class _SalesCmd:
        def __init__(self):
            self.called = None
        async def callback(self, ctx, **kwargs):
            self.called = kwargs
            await ctx.send("Sales report")

    class _SalesBot:
        def __init__(self):
            self.cmd = _SalesCmd()
        def get_command(self, name):
            return self.cmd if name == "sales_report" else None

    channel = _FakeChannel()
    message = _FakeMessage(channel)
    bot = _SalesBot()
    state = ConversationState(user_id=1)
    asyncio.run(_run_registry(bot, message, route, state))
    assert bot.cmd.called == {"days": 1}, bot.cmd.called

    # Default (no window phrase) must not force a 1-day window.
    channel2 = _FakeChannel()
    message2 = _FakeMessage(channel2)
    bot2 = _SalesBot()
    route_default = classify_intent("how are my sales", use_ai=False)
    asyncio.run(_run_registry(bot2, message2, route_default, state))
    assert bot2.cmd.called == {}, bot2.cmd.called
    print("PASS sales window parsing and routing")


def test_convergence_family_normalization():
    assert vc._convergence_family("emote") == "emotes"
    assert vc._convergence_family("hair") == "hair"
    assert vc._convergence_family("headwear") == "headwear"
    assert vc._convergence_family("face") == "face"
    assert vc._convergence_family("accessory") == "accessory"
    assert vc._convergence_family("clothing") == "clothing"
    assert vc._convergence_family("gear") == "gear"
    assert vc._convergence_family(None) is None
    print("PASS convergence family normalization")


def test_signed_thread_names():
    name = thread_name(121930221694467)
    assert parse_thread_name(name) == 121930221694467
    assert parse_thread_name("vanta-121930221694467-000000000000") is None
    assert parse_thread_name("random-thread") is None
    print("PASS signed thread ownership")


def test_store_isolation():
    store = ConversationStore()
    a = store.create(1, 100)
    b = store.create(2, 200)
    a.last_item_id = 111
    assert store.get(1).last_item_id == 111
    assert store.get(2).last_item_id is None
    assert b.user_id == 200
    print("PASS conversation isolation")


class _FakeChannel:
    def __init__(self):
        self.messages = []
    async def send(self, content=None, **kwargs):
        self.messages.append(content or "")
    def typing(self):
        class _Ctx:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
        return _Ctx()


class _FakeMessage:
    def __init__(self, channel):
        self.channel = channel
        self.author = type("U", (), {"id": 1, "bot": False})()
        self.content = ""
        self.attachments = []
        self.id = 1


class _FakeCommand:
    def __init__(self):
        self.called = None
    async def callback(self, ctx, **kwargs):
        self.called = kwargs
        await ctx.send("Checked item 121930221694467")


class _FakeBot:
    def __init__(self):
        self.cmd = _FakeCommand()
    def get_command(self, name):
        return self.cmd if name == "verdict" else None


class _FakeConvergeCommand:
    def __init__(self):
        self.called = None
    async def callback(self, ctx, **kwargs):
        self.called = kwargs
        await ctx.send("Convergence scan")


class _FakeConvergeBot:
    def __init__(self):
        self.cmd = _FakeConvergeCommand()
    def get_command(self, name):
        return self.cmd if name == "converge" else None


def test_registry_execution_and_context():
    channel = _FakeChannel()
    message = _FakeMessage(channel)
    bot = _FakeBot()
    state = ConversationState(user_id=1)
    route = {"intent": "inspect_item", "item_id": 121930221694467,
             "concept": None, "family": None}
    with mock.patch.object(cs, "_owner_ids", return_value={1}):
        asyncio.run(_run_registry(bot, message, route, state))
    assert bot.cmd.called == {"item_id": 121930221694467}
    assert 121930221694467 in state.results
    assert state.last_intent == "inspect_item"
    assert any("Checked item" in m for m in channel.messages)
    print("PASS registry execution and context capture")


def test_find_opportunities_family_normalization_end_to_end():
    cases = [
        ("Find me a profitable Roblox emote niche with low competition.",
         "emote", "emotes"),
        ("Find me a low competition beanie niche", "headwear", "headwear"),
        ("Find me a low competition accessory niche", "accessory", "accessory"),
        ("Find me a low competition clothing niche", "clothing", "clothing"),
    ]
    for text, expected_detected, expected_convergence in cases:
        route = classify_intent(text, use_ai=False)
        assert route["intent"] == "find_opportunities", (text, route)
        assert route["family"] == expected_detected, (text, route)

        channel = _FakeChannel()
        message = _FakeMessage(channel)
        bot = _FakeConvergeBot()
        state = ConversationState(user_id=1)
        asyncio.run(_run_registry(bot, message, route, state))

        assert bot.cmd.called == {"family": expected_convergence}, (
            text, bot.cmd.called)
        assert any("Scanning for open niches" in m for m in channel.messages)
        assert any("Convergence scan" in m for m in channel.messages)
    print("PASS find_opportunities family normalization end-to-end")


def test_ai_planner_validation():
    state = ConversationState(user_id=1)
    state.last_item_id = 99610366014241
    state.item_titles = {99610366014241: "Anime Battle Fighting Stance"}
    original = vc._planner_ai

    def fake(text, has_attachment, st):
        return {"action": "tags", "item_id": None, "concept": None,
                "family": "emotes", "confidence": 0.92, "clarify": None}

    vc._planner_ai = fake
    try:
        route = asyncio.run(vc.plan_message("hmm interesting", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "tags"
    assert route["item_id"] == 99610366014241

    def fake_bad(text, has_attachment, st):
        return {"action": "run_shell", "confidence": 0.99}

    vc._planner_ai = fake_bad
    try:
        route = asyncio.run(vc.plan_message("do the thing", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "clarify"

    vc._planner_ai = fake
    try:
        route = asyncio.run(vc.plan_message("hi", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "greeting"

    def fake_clarify(text, has_attachment, st):
        return {"action": "clarify", "confidence": 0.8,
                "clarify": "Which item do you mean?"}

    vc._planner_ai = fake_clarify
    try:
        route = asyncio.run(vc.plan_message("do the thing", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "clarify"
    assert route["question"] == "Which item do you mean?"

    state.ai_calls = []
    vc._planner_ai = fake
    try:
        asyncio.run(vc.plan_message("hmm interesting", False, state))
    finally:
        vc._planner_ai = original
    assert len(state.ai_calls) == 1
    print("PASS AI planner validation and fast paths")


def test_selection_skips_ai():
    state = ConversationState(user_id=1)
    state.pending_intent = "tags"
    state.results = [111111111111]
    state.item_titles = {111111111111: "Aura Dance Emote"}
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("planner should not run for selections")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("1", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "tags" and route["item_id"] == 111111111111
    print("PASS selection fast path")


def test_rename_routing():
    state = ConversationState(user_id=1)
    state.last_item_id = 121930221694467
    state.item_titles = {121930221694467: "Cute Hip Sway Emote"}
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("rename should not need the AI planner")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("Rename viral russian", False, state))
        assert route["intent"] == "create_ideas", route
        assert route["concept"] == "viral russian", route

        route = asyncio.run(vc.plan_message("retitle it to cute hip sway", False, state))
        assert route["intent"] == "create_ideas", route
        assert route["concept"] == "cute hip sway", route

        route = asyncio.run(vc.plan_message("rename it", False, state))
        assert route["intent"] == "clarify", route
        assert route["item_id"] == 121930221694467, route
        assert "What exact new title" in route["question"]
        assert state.pending_intent == "review_title"
        route = asyncio.run(vc.plan_message("Rename viral russian", False, state))
        assert route["intent"] == "create_ideas", route
        assert state.last_concept == "viral russian", state.last_concept
    finally:
        vc._planner_ai = original
    print("PASS rename routing")


def test_explicit_background_revive_then_rename_targets_same_item():
    """Reported failure: old emote must never replace explicit background."""
    background = 125628794109589
    old_emote = 92364796546749
    state = ConversationState(user_id=1)
    state.last_item_id = old_emote
    state.last_family = "emote"
    state.results = [old_emote]
    state.item_titles = {old_emote: "Smooth 360 flip Rizz"}
    state.last_concept = "smooth flip"
    state.pending_intent = "improve_metadata"
    state.pending_action = {"intent": "improve_metadata"}
    class _ReviveCommand:
        def __init__(self):
            self.called = None
        async def callback(self, ctx, **kwargs):
            self.called = kwargs
            # In-flight lookups or generated output must not override the ID.
            assert state.last_item_id == background
            assert state.last_family == "backgrounds"
            await ctx.send("Background recovery analysis completed")
    class _ReviveBot:
        def __init__(self):
            self.cmd = _ReviveCommand()
        def get_command(self, name):
            return self.cmd if name == "revive" else None

    with mock.patch.object(vc, "_planner_ai",
                           side_effect=AssertionError("explicit IDs never use planner")):
        route = asyncio.run(vc.plan_message(
            "revive 125628794109589 Background", False, state))
    assert route["intent"] == "revive_item", route
    assert route["item_id"] == background, route
    assert route["family"] == "backgrounds", route
    bot = _ReviveBot()
    channel = _FakeChannel()
    channel.id = 8891
    msg = _FakeMessage(channel)
    msg.content = "revive 125628794109589 Background"
    with mock.patch.object(cs, "require_authorized", return_value=None):
        asyncio.run(_run_registry(bot, msg, route, state))
    assert bot.cmd.called == {"item_id": background}
    assert state.last_item_id == background
    assert state.last_family == "backgrounds"
    assert state.results == []
    assert state.pending_intent is None
    assert state.last_concept is None

    with mock.patch.object(vc, "_planner_ai",
                           side_effect=AssertionError("bare rename never uses planner")):
        pending = asyncio.run(vc.plan_message("I want to rename", False, state))
    assert pending["intent"] == "clarify", pending
    assert str(background) in pending["question"]
    assert "backgrounds" in pending["question"]
    assert state.pending_intent == "review_title"
    assert state.pending_action["item_id"] == background
    assert state.pending_action["family"] == "backgrounds"
    # Incomplete rename questions should never invoke autopsy on the old emote.
    msg.content = "I want to rename"
    with mock.patch("vanta_conversation._save_state", return_value=True):
        asyncio.run(vc.handle_message(bot, msg, state))
    assert any("What exact new title" in x for x in msg.channel.messages)
    assert not any("Rebuilding the listing" in x for x in msg.channel.messages)

    proposed = "Haunted Pizzeria Security Office Background"
    with mock.patch.object(vc, "_planner_ai",
                           side_effect=AssertionError("pending title must bypass planner")):
        review = asyncio.run(vc.plan_message(proposed, False, state))
    assert review["intent"] == "review_title", review
    assert review["concept"] == proposed
    assert review["item_id"] == background
    assert review["family"] == "backgrounds"
    with mock.patch.object(cs, "require_authorized", return_value=None), \
         mock.patch("title_feedback.review_proposal",
                    return_value="Background-only title feedback") as mocked:
        msg.content = proposed
        asyncio.run(_run_registry(bot, msg, review, state))
    mocked.assert_called_once()
    args, kwargs = mocked.call_args
    assert args[0] == proposed
    assert kwargs["item_id"] == background
    assert kwargs["family"] == "backgrounds"
    assert state.pending_intent is None
    assert state.pending_action is None
    assert state.last_item_id == background
    assert "Background-only title feedback" in msg.channel.messages
    assert bot.cmd.called == {"item_id": background}


def test_bare_rename_without_selected_item_prompts_for_id():
    state = ConversationState(user_id=1)
    for phrase in ("I want to rename", "rename it", "I wanna rename",
                   "please rename", "rename my background"):
        with mock.patch.object(vc, "_planner_ai",
                               side_effect=AssertionError("no planner")):
            route = asyncio.run(vc.plan_message(phrase, False, state))
        assert route["intent"] == "clarify", (phrase, route)
        assert "Which item" in route["question"]
        assert state.pending_intent is None


def test_planner_context_inheritance():
    state = ConversationState(user_id=1)
    state.last_concept = "viral russian"
    state.last_family = "emote"
    original = vc._planner_ai

    def fake(text, has_attachment, st):
        return {"action": "create_ideas", "confidence": 0.8}

    vc._planner_ai = fake
    try:
        route = asyncio.run(vc.plan_message("do another one like that", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] == "create_ideas", route
    assert route["concept"] == "viral russian", route
    assert route["family"] == "emote", route
    print("PASS planner context inheritance")


def test_casual_leadins():
    state = ConversationState(user_id=1)
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("casual lead-ins should resolve deterministically")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("Alr i wanna rename an item", False, state))
        assert route["intent"] == "list_my_items", route

        route = asyncio.run(vc.plan_message("alr rename it to viral russian", False, state))
        assert route["intent"] == "create_ideas", route
        assert route["concept"] == "viral russian", route

        route = asyncio.run(vc.plan_message("i wanna check my sales", False, state))
        assert route["intent"] == "check_sales", route
    finally:
        vc._planner_ai = original
    print("PASS casual lead-ins and rename anywhere")


def test_selection_digit_8_and_revive_by_name():
    state = ConversationState(user_id=1)
    ids = [92364796546749, 121930221694467, 136684068885192, 99610366014241,
           90568160524259, 108675634543142, 86973415376933, 130928797494687]
    state.results = list(ids)
    state.item_titles = {
        ids[0]: "Smooth 360 flip Rizz",
        ids[1]: "Trendy Kpop Hip Sway Emote",
        ids[2]: "Viral Russian Kick Dance",
        ids[3]: "Anime Battle Fighting Stance",
        ids[7]: "Cute Kitty Fluffy Beanie",
    }
    state.pending_intent = "tags"
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("should resolve deterministically")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("8", False, state))
        assert route["intent"] == "tags", route
        assert route["item_id"] == ids[7], route

        route = asyncio.run(vc.plan_message("Revive Viral russian kick", False, state))
        assert route["intent"] == "revive_item", route
        assert route["item_id"] == ids[2], route
    finally:
        vc._planner_ai = original
    print("PASS selection 8 and revive by name")


def test_description_requests():
    state = ConversationState(user_id=1)
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("description requests should be deterministic")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("I need a desc for an item", False, state))
        assert route["intent"] == "list_my_items", route

        state.last_item_id = 130928797494687
        state.item_titles = {130928797494687: "Cute Kitty Fluffy Beanie"}
        route = asyncio.run(vc.plan_message("I need a desc for an item", False, state))
        assert route["intent"] == "tags", route
        assert route["item_id"] == 130928797494687, route

        # Naming a specific item must beat last_item.
        state.last_item_id = 92364796546749
        state.results = [92364796546749, 130928797494687, 108675634543142]
        state.item_titles = {
            92364796546749: "Smooth 360 flip Rizz",
            130928797494687: "Cute Kitty Fluffy Beanie",
            108675634543142: "Cute Kawaii Kitty Chibi Beanie",
        }
        route = asyncio.run(vc.plan_message(
            "description of the Cute Kitty Fluffy Beanie", False, state))
        assert route["intent"] == "tags", route
        assert route["item_id"] == 130928797494687, route

        route = asyncio.run(vc.plan_message(
            "Cute Kitty Fluffy Beanie description new", False, state))
        assert route["intent"] == "tags", route
        assert route["item_id"] == 130928797494687, route

        # Name-only follow-up after a description listing keeps the pending
        # action instead of falling into chain.
        state.last_item_id = None
        state.pending_intent = "tags"
        route = asyncio.run(vc.plan_message("cute kitty fluffy", False, state))
        assert route["intent"] == "tags", route
        assert route["item_id"] == 130928797494687, route

        # An attached image must use the vision path, not the text miner.
        route = asyncio.run(vc.plan_message("description for this", True, state))
        assert route["intent"] == "analyze_image", route

        route = asyncio.run(vc.plan_message(
            "new title and description for this", True, state))
        assert route["intent"] == "analyze_image", route
    finally:
        vc._planner_ai = original
    print("PASS description requests")


def test_planner_prompt_renders():
    state = ConversationState(user_id=1)
    prompt = vc._planner_prompt("test", False, state)
    assert "EXAMPLES" in prompt and "ALLOWED ACTIONS" in prompt
    print("PASS planner prompt renders")


def test_pending_chain_offer():
    state = ConversationState(user_id=1)
    state.pending_chain = {"concept": "wooden fence personal space", "family": "waist"}
    original = vc._planner_ai

    def boom(*args, **kwargs):
        raise AssertionError("pending chain yes/no must not call the AI")

    vc._planner_ai = boom
    try:
        route = asyncio.run(vc.plan_message("yes", False, state))
        assert route["intent"] == "create_ideas", route
        assert route["concept"] == "waist:wooden fence personal space", route
        assert state.pending_chain is None

        state.pending_chain = {"concept": "wooden fence", "family": "waist"}
        route = asyncio.run(vc.plan_message("no", False, state))
        assert route["intent"] == "ack", route
        assert state.pending_chain is None
    finally:
        vc._planner_ai = original
    print("PASS pending chain yes/no")


def test_empty_concept_not_chain():
    state = ConversationState(user_id=1)
    original = vc._planner_ai

    def fake(text, has_attachment, st):
        return {"action": "create_ideas", "concept": "an item",
                "confidence": 0.9}

    vc._planner_ai = fake
    try:
        route = asyncio.run(vc.plan_message("do the thing", False, state))
    finally:
        vc._planner_ai = original
    assert route["intent"] != "create_ideas", route
    print("PASS filler-only concept never starts chain")


def test_invalid_intent_rejected():
    assert _intent("run_shell")["intent"] == "clarify"
    assert "run_shell" not in INTENTS
    pending = classify_intent("flurbo glimbo zorp", use_ai=True)
    assert pending["intent"] == "clarify" and pending.get("ai_fallback") is True
    print("PASS invalid intent rejection and AI fallback flag")


def test_private_dm_acknowledges_before_network_and_reports_delivery():
    async def exercise(send_error=None, create_error=None):
        events = []

        async def defer(**kwargs):
            assert kwargs == {"ephemeral": True, "thinking": True}
            events.append("acknowledged")

        async def send(content):
            assert content == vc.PRIVATE_INTRO
            events.append("send")
            if send_error:
                raise send_error

        async def create_dm():
            assert events == ["acknowledged"]
            events.append("create")
            if create_error:
                raise create_error
            return SimpleNamespace(send=send)

        interaction = SimpleNamespace(
            response=SimpleNamespace(defer=defer),
            user=SimpleNamespace(create_dm=create_dm),
            edit_original_response=mock.AsyncMock(),
        )
        with mock.patch.object(vc.STORE, "get", side_effect=AssertionError("unexpected database read")):
            await vc.start_dm_conversation(interaction)
        return events, interaction.edit_original_response.call_args.kwargs["content"]

    events, status = asyncio.run(exercise())
    assert events == ["acknowledged", "create", "send"]
    assert "opened" in status

    blocked = vc.discord.Forbidden(
        SimpleNamespace(status=403, reason="Forbidden"),
        {"code": 50007, "message": "Cannot send messages to this user"},
    )
    events, status = asyncio.run(exercise(send_error=blocked))
    assert events == ["acknowledged", "create", "send"]
    assert "Allow direct messages" in status and "opened" not in status

    events, status = asyncio.run(exercise(create_error=asyncio.TimeoutError()))
    assert events == ["acknowledged", "create"]
    assert "Try Private (DM) again" in status


def test_dm_commands_skip_database_and_free_text_preserves_opt_out():
    channel = mock.Mock(spec=vc.discord.DMChannel)
    channel.id = 51
    message = SimpleNamespace(channel=channel, author=SimpleNamespace(bot=False, id=99),
                              content="!chain backgrounds:arcade")
    store = ConversationStore()
    with (mock.patch.object(vc, "STORE", store),
          mock.patch.object(vc, "_load_state", return_value={"memory_enabled": False}) as load,
          mock.patch.object(vc, "handle_message", new_callable=mock.AsyncMock) as handle):
        assert asyncio.run(vc.maybe_handle(None, message)) is False
        load.assert_not_called()
        message.content = "check this background"
        assert asyncio.run(vc.maybe_handle(None, message)) is True
        load.assert_called_once_with(51, 99)
        assert handle.call_args.args[2].memory_enabled is False


if __name__ == "__main__":
    test_item_extraction()
    test_core_intents()
    test_conversational_glue()
    test_image_and_help()
    test_followups()
    test_family_and_concept()
    test_sales_window_parsing_and_routing()
    test_convergence_family_normalization()
    test_signed_thread_names()
    test_store_isolation()
    test_registry_execution_and_context()
    test_find_opportunities_family_normalization_end_to_end()
    test_ai_planner_validation()
    test_selection_skips_ai()
    test_explicit_background_revive_then_rename_targets_same_item()
    test_bare_rename_without_selected_item_prompts_for_id()
    test_rename_routing()
    test_planner_context_inheritance()
    test_casual_leadins()
    test_selection_digit_8_and_revive_by_name()
    test_description_requests()
    test_planner_prompt_renders()
    test_pending_chain_offer()
    test_empty_concept_not_chain()
    test_invalid_intent_rejected()
    test_private_dm_acknowledges_before_network_and_reports_delivery()
    test_dm_commands_skip_database_and_free_text_preserves_opt_out()
    print("ALL TESTS PASSED")
