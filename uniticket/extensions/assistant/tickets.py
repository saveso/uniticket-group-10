"""Le richieste già inviate dall'utente, perché l'assistente possa dirgli a che punto sono.

uniTicket ha già `api/ticket/user/list/` e `api/ticket/<codice>/`, ma l'elenco non dice né lo stato né
il modulo, e il dettaglio va in errore appena il ticket ha un messaggio: `TicketReply.serialize`
restituisce il metodo `created.timestamp` e il file allegato, che non si possono scrivere in JSON.
Qui gli stessi dati, letti dagli stessi modelli. Solo lettura: rispondere o chiudere si fa dalla pagina del ticket.
"""

from api_rest.authorizations import AuthorizationToken
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.utils import timezone
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from uni_ticket.models import Ticket, TicketAssignment

MAX_TICKETS = 20
# L'ultimo messaggio dell'ufficio nell'elenco: abbastanza per rispondere a "mi hanno risposto?".
MAX_EXCERPT = 300
# Una conversazione lunga non deve riempire il contesto del modello: gli ultimi messaggi, ognuno accorciato.
MAX_MESSAGES = 20
MAX_TEXT = 2000
# Senza un segno il modello prende un testo tagliato per intero, e all'utente manca la fine: per esempio una scadenza.
CUT = " […]"


def _date(value):
    """In ora italiana e già da scrivere: dall'ora UTC il modello diceva un'ora in meno, e a volte il giorno prima."""
    return timezone.localtime(value).strftime("%d/%m/%Y %H:%M") if value else None


def _cut(text, limit):
    return text if len(text) <= limit else text[:limit] + CUT


def status(ticket):
    if ticket.is_closed:
        return "chiuso"
    if ticket.taken:
        return "in lavorazione"
    return "in attesa di presa in carico"


def summary(ticket):
    """Un ticket di `user_tickets`, che ha già letto tutto quello che serve qui: nessuna query in più per ticket."""
    category = ticket.get_category()
    replies = list(ticket.ticketreply_set.all())  # dal più vecchio, come li ordina uniTicket
    from_office = [reply for reply in replies if reply.structure_id]
    data = {
        "code": ticket.code,
        "subject": ticket.subject,
        "category": category.name,
        "structure": category.organizational_structure.name,
        "created": _date(ticket.created),
        "status": status(ticket),
        "url": ticket.get_url(),
        "last_message": _date(replies[-1].created) if replies else None,
        "unread_from_office": sum(reply.read_date is None for reply in from_office),
    }
    if from_office:
        data["last_office_message"] = {"date": _date(from_office[-1].created), "text": _cut(from_office[-1].text, MAX_EXCERPT)}
    if ticket.is_closed:
        data["closed"] = _date(ticket.closed_date)
        data["closing_status"] = ticket.get_closing_status_display()
        data["closing_reason"] = ticket.closing_reason or ""
    return data


def user_tickets(user):
    """Solo i ticket che l'utente ha aperto o compilato: gli altri per l'assistente non esistono."""
    # la stessa regola di Ticket.has_been_taken(), che farebbe una query per ticket
    taken = TicketAssignment.objects.filter(ticket=OuterRef("pk"), taken_date__isnull=False, follow=True)
    return (Ticket.objects.filter(Q(created_by=user) | Q(compiled_by=user)).distinct().order_by("-created")
            .annotate(taken=Exists(taken))
            .select_related("input_module__ticket_category__organizational_structure")
            .prefetch_related("ticketreply_set"))


class UserTicketsView(APIView):
    """I ticket dell'utente, dal più recente. Con `?open=1` solo quelli non chiusi."""

    authentication_classes = [AuthorizationToken, SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        tickets = user_tickets(request.user)
        if request.query_params.get("open") == "1":
            tickets = tickets.filter(is_closed=False)
        return Response({
            "count": tickets.count(),
            "tickets": [summary(ticket) for ticket in tickets[:MAX_TICKETS]],
        })


class UserTicketDetailView(APIView):
    """Un ticket dell'utente con la descrizione, gli uffici a cui è assegnato e gli ultimi messaggi."""

    authentication_classes = [AuthorizationToken, SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, code):
        ticket = user_tickets(request.user).filter(code=code).first()
        if ticket is None:
            raise Http404
        replies = list(ticket.ticketreply_set.all())
        data = summary(ticket)
        data["description"] = _cut(ticket.description or "", MAX_TEXT)
        data["offices"] = [office.name for office in ticket.get_assigned_to_offices()]
        data["messages_count"] = len(replies)
        data["messages"] = [{
            "from": "ufficio" if reply.structure_id else "utente",
            "subject": reply.subject,
            "text": _cut(reply.text, MAX_TEXT),
            "date": _date(reply.created),
        } for reply in replies[-MAX_MESSAGES:]]
        return Response(data)
