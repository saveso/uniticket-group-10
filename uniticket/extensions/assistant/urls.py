from django.urls import include, path

from .thread import CreateThreadView, CurrentThreadView, ThreadMessagesView

from .api import AgentProxyView
from .catalog import AvailableCategoriesView, AvailableStructuresView
from .document_api import DocumentTextView
from .memory import MemoryValueView, MemoryView

from .search import CategorySearchView
from .tickets import UserTicketDetailView, UserTicketsView
from .form_schema_api import CategoryFormSchemaView
from .form_validation_api import CategoryFormValidationView

urlpatterns = [
    path("api/assistant", AgentProxyView.as_view(), name="assistant_agent"),
    path("api/assistant/structures/", AvailableStructuresView.as_view(), name="assistant_structures"),
    path("api/assistant/categories/", AvailableCategoriesView.as_view(), name="assistant_categories"),
    path("api/assistant/categories/<int:category_id>/form-schema/", CategoryFormSchemaView.as_view(), name="assistant_form_schema"),
    path("api/assistant/categories/<int:category_id>/form-validation/", CategoryFormValidationView.as_view(), name="assistant_form_validation"),
    path("api/assistant/search/", CategorySearchView.as_view(), name="assistant_search"),
    path("api/assistant/document/", DocumentTextView.as_view(), name="assistant_document"),
    path("api/assistant/tickets/", UserTicketsView.as_view(), name="assistant_tickets"),
    path("api/assistant/tickets/<str:code>/", UserTicketDetailView.as_view(), name="assistant_ticket"),
    path("api/assistant/memory/", MemoryView.as_view(), name="assistant-memory"),
    path("api/assistant/memory/values/", MemoryValueView.as_view(), name="assistant-memory-values"),
    path("api/assistant/memory/values/<str:key>/", MemoryValueView.as_view(), name="assistant-memory-value"),
    path("api/assistant/thread/new/", CreateThreadView.as_view(), name="assistant-thread-new"),
    path("api/assistant/thread/current/", CurrentThreadView.as_view(), name="assistant-thread-current"),
    path("api/assistant/thread/<uuid:thread_id>/messages/", ThreadMessagesView.as_view(),
         name="assistant-thread-messages"),
    path("", include("uni_ticket_project.urls")),
]