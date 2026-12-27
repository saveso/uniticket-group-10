from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch
from uuid import uuid4

from ag_ui.core import EventType, RunAgentInput, RunFinishedEvent, RunStartedEvent
from ag_ui_langgraph import LangGraphAgent
from fastapi.testclient import TestClient
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app import graph as graph_module
from app import main
from app.ag_ui.agent import UniTicketAgent
from app.client.api import UniTicketAPI
from app.client.context import UserContext, ConversationContext
from app.graph import synchronization_node


def make_graph():
    builder = StateGraph(dict)
    builder.add_node("respond", lambda state: {})
    builder.add_edge(START, "respond")
    builder.add_edge("respond", END)
    return builder.compile()


def make_conversation_context(uniticket=None):
    return ConversationContext(
        uniticket=uniticket or Mock(spec=UniTicketAPI),
        user=UserContext(
            first_name="Mario",
            last_name="Rossi",
            email="mario@unical.it",
            identifier=1,
            is_employee=False,
        ),
    )


class FakeFormFillerModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "fake-form-filler"

    def bind_tools(self, tools, **kwargs):
        assert "get_form_schema" not in {tool.name for tool in tools}
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        assert any("#Form schema#" in str(message.content)
                   and '"subject"' in str(message.content) for message in messages)
        if any(isinstance(m, ToolMessage) for m in messages):
            msg = AIMessage(content="Campo compilato.")
        else:
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "set_field",
                        "args": {"field_id": "subject", "value": "Acquisto cavi HDMI"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class UniTicketAgentTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.agent = UniTicketAgent(name="uniticket", graph=make_graph())
        self.context = make_conversation_context()
        self.agent._runtime_context = self.context

    def test_clone_does_not_copy_runtime_context(self):
        cloned = self.agent.clone()

        self.assertIsNone(cloned._runtime_context)
        self.assertIs(self.agent._runtime_context, self.context)

    def test_for_request_uses_new_context_without_changing_original(self):
        context = make_conversation_context()

        request_agent = self.agent.for_request(context)

        self.assertIs(request_agent._runtime_context, context)
        self.assertIs(self.agent._runtime_context, self.context)
        self.assertIsNot(request_agent._runtime_context, self.agent._runtime_context)

    async def test_clone_preserves_allowed_events_and_filters_stream(self):
        self.agent.allow_events = {EventType.RUN_FINISHED}
        cloned = self.agent.clone()
        self.assertEqual(cloned.allow_events, {EventType.RUN_FINISHED})

        input_data = RunAgentInput(
            thread_id="thread-1", run_id="run-1", messages=[],
            state={}, tools=[], context=[], forwarded_props={},
        )
        started = RunStartedEvent(type=EventType.RUN_STARTED, thread_id="thread-1", run_id="run-1")
        finished = RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1")

        async def events(agent, input):
            yield started
            yield finished

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in cloned.run(input_data)]

        self.assertEqual(received, [finished])

    async def test_custom_follow_up_event_is_forwarded_to_the_client(self):
        payload = {"suggestions": [{"title": "Studente", "prompt": "Sono uno studente."}]}

        async def respond(state):
            await adispatch_custom_event("follow_up_suggestions", payload)
            return {}

        builder = StateGraph(dict)
        builder.add_node("respond", respond)
        builder.add_edge(START, "respond")
        builder.add_edge("respond", END)
        agent = UniTicketAgent(
            name="uniticket", graph=builder.compile(checkpointer=InMemorySaver()),
        ).for_request(self.context)
        input_data = RunAgentInput(
            thread_id="thread-1", run_id="run-1", messages=[],
            state={}, tools=[], context=[], forwarded_props={},
        )

        events = [event async for event in agent.run(input_data)]

        custom_events = [event for event in events if event.type == EventType.CUSTOM]
        self.assertEqual(len(custom_events), 1)
        self.assertEqual(custom_events[0].name, "follow_up_suggestions")
        self.assertEqual(custom_events[0].value, payload)
        self.assertEqual(events[-1].type, EventType.RUN_FINISHED)

    async def test_synchronization_node_syncs_clears_and_resets_form_fields(self):
        uniticket = AsyncMock(spec=UniTicketAPI)
        uniticket.get_form_schema.return_value = SimpleNamespace(
            model_dump=lambda **kwargs: {"fields": []}
        )

        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 12})

        initial = await synchronization_node(
            state={"category_id": 12, "form_fields": {"subject": "Test"}},
            runtime=Runtime(context=context),
        )
        self.assertEqual(
            initial,
            {
                "current_agent" : "form_filler_agent",
                "category_id": 12,
                "form_schema": {"fields": []}, "form_fields": {"subject": "Test"},
            },
        )

        cleared = await synchronization_node(
            state={"category_id": 12, "form_fields": {"subject": ""}},
            runtime=Runtime(context=context),
        )
        self.assertEqual(
            cleared,
            {
                "current_agent": "form_filler_agent",
                "category_id": 12,
                "form_schema": {"fields": []},
                "form_fields": {"subject": ""},
            },
        )

        context = ConversationContext(**{**vars(context), "category_id": 99})
        switched = await synchronization_node(
            state={
                "category_id": 12,
                "form_fields": {"new_subject": "Valore nuovo"},
            },
        runtime=Runtime(context=context),
        )
        self.assertEqual(
            switched,
        {
            "current_agent": "form_filler_agent",
            "category_id": 99,
            "form_schema": {"fields": []},
            "form_fields": {"new_subject": "Valore nuovo"},
        },
    )

    async def test_synchronization_node_syncs_current_agent(self):
        uniticket = AsyncMock(spec=UniTicketAPI)
        uniticket.get_form_schema.return_value = SimpleNamespace(
            model_dump=lambda **kwargs: {"fields": []}
        )

        # Default without category id: triage agent
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": None})
        default_without_category_id = await synchronization_node(
            state={"category_id": None},
            runtime=Runtime(context=context),
        )

        self.assertEqual(
            default_without_category_id,
            {
                "current_agent" : "triage_agent",
                "category_id": None,
                "form_schema": None,
                "form_fields": {}
            },
        )

        # Default with category id: form filler agent
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 67})
        default_with_category_id = await synchronization_node(
            state={"category_id": None},
            runtime=Runtime(context=context),
        )

        self.assertEqual(
            default_with_category_id,
            {
                "current_agent" : "form_filler_agent",
                "category_id": 67,
                "form_schema": {'fields': []},
                "form_fields": {}
            },
        )

        # A form opened from triage must activate the form filler.
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 67})
        form_opened_from_triage = await synchronization_node(
        state={
            "current_agent": "triage_agent",
            "category_id": None,
        },
        runtime=Runtime(context=context),
        )

        self.assertEqual(
        form_opened_from_triage["current_agent"],
        "form_filler_agent",
        )

        # An intentional triage handoff must be preserved while the category stays open.
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 67})
        triage_handoff = await synchronization_node(
        state={
            "current_agent": "triage_agent",
            "category_id": 67,
        },
        runtime=Runtime(context=context),
    )

        self.assertEqual(triage_handoff["current_agent"], "triage_agent")

        # Form selected: form filler agent
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 67})

        form_selected = await synchronization_node(
            state={"category_id": None},
            runtime=Runtime(context=context),
        )

        self.assertEqual(
            form_selected,
            {
                "current_agent" : "form_filler_agent",
                "category_id": 67,
                "form_schema": {'fields': []},
                "form_fields": {}
            },
        )

        # Form dismissed: triage agent
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": None})

        form_dismissed = await synchronization_node(
            state={
                "current_agent" : "form_filler_agent",
                "category_id": 67
                },
            runtime=Runtime(context=context),
        )

        self.assertEqual(
            form_dismissed,
            {
                "current_agent" : "triage_agent",
                "category_id": None,
                "form_schema": None,
                "form_fields": {}
            },
        )

        # Form changed: form filler agent
        context = make_conversation_context(uniticket)
        context = ConversationContext(**{**vars(context), "category_id": 67})

        form_changed = await synchronization_node(
            state={
                "current_agent" : "form_filler_agent",
                "category_id": 420
                },
            runtime=Runtime(context=context),
        )

        self.assertEqual(
            form_changed,
            {
                "current_agent" : "form_filler_agent",
                "category_id": 67,
                "form_schema": {'fields': []},
                "form_fields": {}
            },
        )


    async def test_a_new_document_goes_to_the_form_filler_even_after_a_triage_handoff(self):
        uniticket = AsyncMock(spec=UniTicketAPI)
        uniticket.get_form_schema.return_value = SimpleNamespace(model_dump=lambda **kwargs: {"fields": []})
        context = ConversationContext(**{**vars(make_conversation_context(uniticket)), "category_id": 67})
        state = {"current_agent": "triage_agent", "category_id": 67,
                 "document": {"name": "esami.jpg", "text": "Analisi 1 - 9 CFU"}}

        arrived = await synchronization_node(state=state, runtime=Runtime(context=context))
        self.assertEqual(arrived["current_agent"], "form_filler_agent")

        # nei turni dopo lo stesso documento non toglie la parola al triage
        later = await synchronization_node(state={**state, "document_routed": arrived["document_routed"]},
                                           runtime=Runtime(context=context))
        self.assertEqual(later["current_agent"], "triage_agent")

    async def test_create_graph_propagates_context_and_preserves_user_fields(self):
        uniticket = AsyncMock(spec=UniTicketAPI)

        fields = [
            SimpleNamespace(
                id="subject",
                disabled=False,
                label="Oggetto",
                type="text",
                required=True,
            ),
            SimpleNamespace(
                id="notes",
                disabled=False,
                label="Note",
                type="text",
                required=False,
            ),
        ]

        uniticket.get_form_schema.return_value = SimpleNamespace(
            fields=fields,
            model_dump=lambda **kwargs: {
                "fields": [vars(field) for field in fields]
            },
        )

        ctx = make_conversation_context(uniticket=uniticket)
        ctx = ConversationContext(**{**vars(ctx), "category_id": 12})

        with patch.object(graph_module, "llm", FakeFormFillerModel()):
            compiled = graph_module.create_graph()

        result = await compiled.ainvoke(
            {
                "category_id": 12,
                "form_fields": {"notes": "Nota utente"},
                "messages": [
                    HumanMessage(content="Imposta oggetto Acquisto cavi HDMI")
                ],
            },
            context=ctx,
        )

        uniticket.get_form_schema.assert_has_awaits([
            unittest.mock.call(12),
            unittest.mock.call(12),
        ])

        self.assertEqual(result["category_id"], 12)
        self.assertEqual(result["form_fields"], {"notes": "Nota utente", "subject": "Acquisto cavi HDMI"})

        self.assertTrue(
            any(
                isinstance(msg, ToolMessage)
                and "Form fields successfully updated." in msg.content
                for msg in result["messages"]
            )
        )

        self.assertEqual(result["messages"][-1].content, "Campo compilato.")

    async def test_create_graph_preserves_already_filled_field_without_overwrite(self):
        uniticket = AsyncMock(spec=UniTicketAPI)
        fields = [
            SimpleNamespace(
                id="subject",
                disabled=False,
                label="Oggetto",
                type="text",
                required=True,
            ),
        ]
        uniticket.get_form_schema.return_value = SimpleNamespace(
            fields=fields,
            model_dump=lambda **kwargs: {"fields": [vars(field) for field in fields]},
        )

        ctx = make_conversation_context(uniticket=uniticket)
        ctx = ConversationContext(**{**vars(ctx), "category_id": 12})

        with patch.object(graph_module, "llm", FakeFormFillerModel()):
            compiled = graph_module.create_graph()

        result = await compiled.ainvoke(
            {
                "category_id": 12,
                "form_fields": {"subject": "Valore utente"},
                "messages": [HumanMessage(content="Compila il modulo")],
            },
            context=ctx,
        )

        self.assertEqual(result["form_fields"], {"subject": "Valore utente"})
        self.assertTrue(
            any(
                isinstance(msg, ToolMessage)
                and "ha già un valore nel modulo" in msg.content
                for msg in result["messages"]
            )
        )

    def test_conversation_injects_form_fields_updates_clears_and_resets_into_context(self):
        thread_id = str(uuid4())
        captured = []
        captured_states = []

        def fake_for_request(ctx):
            captured.append(ctx)
            fake = MagicMock()

            async def fake_run(input_data):
                captured_states.append(input_data.state)
                yield RunFinishedEvent(
                    type=EventType.RUN_FINISHED,
                    thread_id=input_data.thread_id,
                    run_id=input_data.run_id,
                )

            fake.run = fake_run
            return fake

        mock_client = AsyncMock(spec=main.UniTicketClient)
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None

        base_payload = {
            "threadId": thread_id,
            "runId": str(uuid4()),
            "messages": [{"id": "m1", "role": "user", "content": "Aiuto"}],
            "tools": [],
            "context": [],
            "state": {},
            "forwardedProps": {},
            "user": {
                "first_name": "Mario",
                "last_name": "Rossi",
                "email": "mario@unical.it",
                "taxpayer_data": {
                    "taxpayer_id": "CCCFBA85D03L219P", "date": "1985-04-03",
                    "gender": "male", "province": "TO", "city": "Torino", "country": "Italia",
                },
                "identifier": 1,
                "is_employee": False,
            },
        }

        with (
            patch.object(main, "UniTicketClient", return_value=mock_client),
            patch.object(main.agent, "for_request", side_effect=fake_for_request),
        ):
            client = TestClient(main.app)
            headers = {"Cookie": "sessionid=test"}

            res1 = client.post(
            "/conversation",
            json={
                **base_payload,
                "category_id": 999,
                "form_fields": {"subject": "VALORE_LEGACY"},
                "state": {
                    "category_id": 12,
                    "form_fields": {"subject": "Ciao"},
                },
            },
            headers=headers,
            )
            self.assertEqual(res1.status_code, 200)
            self.assertEqual(captured[0].user.taxpayer_data.model_dump(), base_payload["user"]["taxpayer_data"])
            self.assertEqual(captured[0].category_id, 12)
            self.assertEqual(captured_states[0]["form_fields"], {"subject": "Ciao"})

            res2 = client.post(
                "/conversation",
                json={
                    **base_payload,
                    "state": {
                        "category_id": 12,
                        "form_fields": {"subject": ""},
                    },
                },
                headers=headers,
            )
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(captured_states[1]["form_fields"], {"subject": ""})

            res3 = client.post(
            "/conversation",
            json={
                **base_payload,
                "state": {
                    "category_id": 99,
                    "form_fields": {},
                },
            },
            headers=headers,
            )
            self.assertEqual(res3.status_code, 200)
            self.assertEqual(captured[2].category_id, 99)
            self.assertEqual(captured_states[2]["form_fields"], {})
