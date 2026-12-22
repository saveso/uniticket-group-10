"""Le richieste già inviate dall'utente, perché l'assistente possa dirgli a che punto sono.

uniTicket ha già `api/ticket/user/list/` e `api/ticket/<codice>/`, ma l'elenco non dice né lo stato né
il modulo, e il dettaglio va in errore appena il ticket ha un messaggio: `TicketReply.serialize`
restituisce il metodo `created.timestamp` e il file allegato, che non si possono scrivere in JSON.
Qui gli stessi dati, letti dagli stessi modelli. Solo lettura: rispondere o chiudere si fa dalla pagina del ticket.
"""

from api_rest.authorizations import AuthorizationToken
from django.db.models import Q
from django.http import Http404
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from uni_ticket.models import Ticket, TicketReply

MAX_TICKETS = 20
# L'ultimo messaggio dell'ufficio nell'elenco: abbastanza per rispondere a "mi hanno risposto?".
MAX_EXCERPT = 300
# Una conversazione lunga non deve riempire il contesto del modello: gli ultimi messaggi, ognuno accorciato.
MAX_MESSAGES = 20
MAX_TEXT = 2000


def _date(value):
    return value.isoformat() if value else None


def status(ticket):
    if ticket.is_closed:
        return "chiuso"
    if ticket.has_been_taken():
        return "in lavorazione"
    return "in attesa di presa in carico"


def summary(ticket):
    category = ticket.get_category()
    replies = TicketReply.objects.filter(ticket=ticket)
    last = replies.order_by("-created").first()
    office = replies.filter(structure__isnull=False).order_by("-created").first()
    data = {
        "code": ticket.code,
        "subject": ticket.subject,
        "category": category.name,
        "structure": category.organizational_structure.name,
        "created": _date(ticket.created),
        "status": status(ticket),
        "url": ticket.get_url(),
        "last_message": _date(last.created) if last else None,
        "unread_from_office": replies.filter(structure__isnull=False, read_date__isnull=True).count(),
    }
    if office is not None:
        data["last_office_message"] = {"date": _date(office.created), "text": office.text[:MAX_EXCERPT]}
    if ticket.is_closed:
        data["closed"] = _date(ticket.closed_date)
        data["closing_status"] = ticket.get_closing_status_display()
        data["closing_reason"] = ticket.closing_reason or ""
    return data


def user_tickets(user):
    """Solo i ticket che l'utente ha aperto o compilato: gli altri per l'assistente non esistono."""
    return Ticket.objects.filter(Q(created_by=user) | Q(compiled_by=user)).distinct().order_by("-created")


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
        replies = TicketReply.objects.filter(ticket=ticket)
        data = summary(ticket)
        data["description"] = (ticket.description or "")[:MAX_TEXT]
        data["offices"] = [office.name for office in ticket.get_assigned_to_offices()]
        data["messages_count"] = replies.count()
        data["messages"] = [{
            "from": "ufficio" if reply.structure_id else "utente",
            "subject": reply.subject,
            "text": reply.text[:MAX_TEXT],
            "date": _date(reply.created),
        } for reply in list(replies.order_by("-created", "-pk")[:MAX_MESSAGES])[::-1]]
        return Response(data)
