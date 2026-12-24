"""Le richieste già inviate dall'utente, come le legge l'assistente: solo le sue, solo in lettura."""

from datetime import UTC, datetime

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from organizational_area.models import OrganizationalStructure, OrganizationalStructureOffice
from rest_framework.test import APIClient
from uni_ticket.models import Ticket, TicketAssignment, TicketCategory, TicketCategoryModule, TicketReply

from assistant.tickets import CUT, MAX_EXCERPT, MAX_MESSAGES, MAX_TEXT


@override_settings(ROOT_URLCONF="assistant.urls")
class UserTicketsTests(TestCase):
    def setUp(self):
        self.structure = OrganizationalStructure.objects.create(
            name="DiBEST", slug="dibest", unique_code="dibest", is_active=True,
        )
        self.office = OrganizationalStructureOffice.objects.create(
            name="Didattica", slug="didattica", organizational_structure=self.structure, is_active=True,
        )
        self.category = TicketCategory.objects.create(
            name="Rimborso tasse", slug="rimborso-tasse", description="Rimborso di tasse pagate due volte.",
            organizational_structure=self.structure, organizational_office=self.office,
            is_active=True, allow_guest=True, allow_user=True, allow_employee=False,
        )
        self.module = TicketCategoryModule.objects.create(name="Modulo", ticket_category=self.category, is_active=True)
        self.user = get_user_model().objects.create_user(username="student")
        self.other = get_user_model().objects.create_user(username="someone-else")
        self.client = APIClient()
        self.client.force_login(self.user)

    def ticket(self, user, code, **fields):
        return Ticket.objects.create(code=code, subject="Rimborso seconda rata", description="Pagata due volte.",
                                     created_by=user, input_module=self.module, **fields)

    def test_only_the_tickets_of_the_user(self):
        self.ticket(self.user, "mine")
        self.ticket(self.other, "theirs")

        response = self.client.get("/api/assistant/tickets/").json()

        self.assertEqual(response["count"], 1)
        self.assertEqual([t["code"] for t in response["tickets"]], ["mine"])

    def test_a_ticket_compiled_by_the_user_for_someone_else_is_theirs_too(self):
        # come nelle pagine di uniTicket: chi compila il ticket lo vede
        self.ticket(self.other, "compiled", compiled_by=self.user)

        self.assertEqual(self.client.get("/api/assistant/tickets/").json()["count"], 1)

    def test_without_login_nothing(self):
        self.ticket(self.user, "mine")
        self.client.logout()

        self.assertIn(self.client.get("/api/assistant/tickets/").status_code, (401, 403))
        self.assertIn(self.client.get("/api/assistant/tickets/mine/").status_code, (401, 403))

    def test_a_ticket_summary_says_status_form_and_unread_replies(self):
        ticket = self.ticket(self.user, "mine")
        TicketReply.objects.create(ticket=ticket, owner=self.other, structure=self.structure,
                                   subject="Presa in carico", text="Serve la ricevuta.")

        summary = self.client.get("/api/assistant/tickets/").json()["tickets"][0]

        self.assertEqual(summary["status"], "in attesa di presa in carico")
        self.assertEqual(summary["category"], "Rimborso tasse")
        self.assertEqual(summary["structure"], "DiBEST")
        self.assertEqual(summary["unread_from_office"], 1)
        self.assertEqual(summary["last_office_message"]["text"], "Serve la ricevuta.")
        self.assertEqual(summary["url"], "/tickets/mine/")

    def test_a_ticket_taken_by_an_office_is_in_progress(self):
        ticket = self.ticket(self.user, "mine")
        TicketAssignment.objects.create(ticket=ticket, office=self.office, taken_date=timezone.now())

        self.assertEqual(self.client.get("/api/assistant/tickets/").json()["tickets"][0]["status"], "in lavorazione")

    def test_an_assignment_the_office_no_longer_follows_does_not_count(self):
        ticket = self.ticket(self.user, "mine")
        TicketAssignment.objects.create(ticket=ticket, office=self.office, taken_date=timezone.now(), follow=False)

        self.assertFalse(ticket.has_been_taken())
        self.assertEqual(self.client.get("/api/assistant/tickets/").json()["tickets"][0]["status"],
                         "in attesa di presa in carico")

    def test_more_tickets_do_not_need_more_queries(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.client.get("/api/assistant/tickets/")
            return len(captured)

        def fill(codes):
            for code in codes:
                TicketReply.objects.create(ticket=self.ticket(self.user, code), owner=self.other,
                                           structure=self.structure, subject="Risposta", text="Ok.")

        fill("a")
        one = queries()
        fill("bcdef")
        self.assertEqual(queries(), one)

    def test_a_closed_ticket_says_when_and_why(self):
        self.ticket(self.user, "closed", is_closed=True, closed_date=timezone.now(), closing_status=-1,
                    closing_reason="Manca la ricevuta del pagamento.")

        summary = self.client.get("/api/assistant/tickets/").json()["tickets"][0]

        self.assertEqual(summary["status"], "chiuso")
        self.assertEqual(summary["closing_reason"], "Manca la ricevuta del pagamento.")
        self.assertTrue(summary["closing_status"])
        self.assertTrue(summary["closed"])

    @override_settings(TIME_ZONE="Europe/Rome")
    def test_the_dates_are_in_italian_time(self):
        # a mezzanotte e mezza in Italia in UTC è ancora il giorno prima; d'estate le ore sono due
        for code, moment, shown in (("winter", datetime(2026, 12, 23, 23, 30, tzinfo=UTC), "24/12/2026 00:30"),
                                    ("summer", datetime(2026, 7, 1, 22, 30, tzinfo=UTC), "02/07/2026 00:30")):
            Ticket.objects.filter(pk=self.ticket(self.user, code).pk).update(created=moment)

            self.assertEqual(self.client.get(f"/api/assistant/tickets/{code}/").json()["created"], shown)

    def test_only_open_tickets_on_request(self):
        self.ticket(self.user, "open")
        self.ticket(self.user, "closed", is_closed=True)

        codes = [t["code"] for t in self.client.get("/api/assistant/tickets/?open=1").json()["tickets"]]

        self.assertEqual(codes, ["open"])

    def test_the_detail_has_the_messages_in_order_and_who_wrote_them(self):
        ticket = self.ticket(self.user, "mine")
        TicketReply.objects.create(ticket=ticket, owner=self.user, subject="Sollecito", text="Novità?")
        TicketReply.objects.create(ticket=ticket, owner=self.other, structure=self.structure,
                                   subject="Risposta", text="Rimborso approvato.")

        detail = self.client.get("/api/assistant/tickets/mine/").json()

        self.assertEqual([(m["from"], m["text"]) for m in detail["messages"]],
                         [("utente", "Novità?"), ("ufficio", "Rimborso approvato.")])
        self.assertEqual(detail["description"], "Pagata due volte.")

    def test_a_long_conversation_gives_the_last_messages_shortened(self):
        ticket = self.ticket(self.user, "mine")
        for number in range(MAX_MESSAGES + 5):
            TicketReply.objects.create(ticket=ticket, owner=self.user, subject="Sollecito",
                                       text=f"{number} " + "x" * MAX_TEXT)

        detail = self.client.get("/api/assistant/tickets/mine/").json()

        self.assertEqual(detail["messages_count"], MAX_MESSAGES + 5)
        self.assertEqual(len(detail["messages"]), MAX_MESSAGES)
        self.assertTrue(detail["messages"][-1]["text"].startswith(f"{MAX_MESSAGES + 4} "))
        self.assertEqual(len(detail["messages"][0]["text"]), MAX_TEXT + len(CUT))

    def test_a_cut_message_says_it_is_cut(self):
        ticket = self.ticket(self.user, "mine")
        text = "x" * MAX_EXCERPT + " entro il 15 gennaio."
        TicketReply.objects.create(ticket=ticket, owner=self.other, structure=self.structure, subject="Ricevuta", text=text)

        detail = self.client.get("/api/assistant/tickets/mine/").json()

        self.assertEqual(detail["last_office_message"]["text"], "x" * MAX_EXCERPT + CUT)
        self.assertEqual(detail["messages"][0]["text"], text)

    def test_the_ticket_of_someone_else_does_not_exist(self):
        self.ticket(self.other, "theirs")

        self.assertEqual(self.client.get("/api/assistant/tickets/theirs/").status_code, 404)
