import { defineToolkit } from "@assistant-ui/react";
import { AttachDocumentTool } from "./components/tools/attach-document";
import { SetFieldTool } from "./components/tools/set-field";
import { TicketSuggestions } from "./components/tools/ticket-suggestions";

// Tools execute on the agent; these entries only register their UI.
export const assistantToolkit = defineToolkit({
  suggest_tickets: { type: "backend", render: TicketSuggestions },
  set_field: { type: "backend", render: SetFieldTool },
  attach_document: { type: "backend", render: AttachDocumentTool },
});