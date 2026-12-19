import { useRef, useEffect, useMemo, useState, type ReactNode } from "react";
import { AssistantRuntimeProvider, AuiConfig, Tools } from "@assistant-ui/react";
import { useAgUiRuntime } from "@assistant-ui/react-ag-ui";
import { HttpAgent } from "@ag-ui/client";

import { createI18n, I18nContext, useI18n } from "./i18n";
import { createDjangoFetch } from "./django/fetch";
import {
  DocumentContext,
  readDocument,
  type PendingDocument,
  type DocumentState,
} from "./django/document";
import {
  FIELD_UPDATE_EVENT,
  reduceFieldUpdate,
  TicketFormContext,
  useTicketForm,
  useTicketFormContext,
  type FieldUpdateDetail,
  type FormSyncState,
} from "./django/use-ticket-form";
import { assistantToolkit } from "./tools";
import { Widget } from "./components/widget";
import { useFollowUpSuggestions } from "./components/follow-up-suggestions";
import "./styles/widget.css";

export interface AssistantOptions {
  apiUrl?: string;
  csrfToken?: string;
  language?: string;
}

type AssistantProps = AssistantOptions & {
  children?: ReactNode;
};

export function Assistant({ language = "it", children, ...options }: AssistantProps) {
  const t = useMemo(() => createI18n(language), [language]);

  return (
    <I18nContext.Provider value={t}>
      <AssistantSession {...options}>{children}</AssistantSession>
    </I18nContext.Provider>
  );
}

// Django is responsible for creating thread IDs.
async function createThread(request: typeof fetch): Promise<string> {
  const response = await request("/api/assistant/thread/new/", { method: "POST" });

  if (!response.ok) {
    throw new Error("Failed to create assistant thread");
  }

  const data: { thread_id: string } = await response.json();

  if (!data.thread_id) {
    throw new Error("Missing thread_id");
  }

  return data.thread_id;
}

function AssistantSession({ apiUrl = "/api/assistant", csrfToken = "", children }: AssistantProps) {
  const t = useI18n();
  const request = useMemo(() => createDjangoFetch(csrfToken), [csrfToken]);

  const url = useMemo(() => new URL(apiUrl, window.location.href), [apiUrl]);

  if (url.origin !== window.location.origin) {
    throw new Error("Expected a same-origin Django endpoint");
  }

  const [threadId, setThreadId] = useState<string | null>(null);

  const [error, setError] = useState(false);

  // Create the initial thread through Django.
  useEffect(() => {
    let active = true;

    createThread(request)
      .then((id) => {
        if (active) setThreadId(id);
      })
      .catch(() => {
        if (active) setError(true);
      });

    return () => {
      active = false;
    };
  }, [request]);

  if (error) {
    return <div role="alert">{t("Non riesco ad avviare l'assistente. Ricarica la pagina.")}</div>;
  }

  if (!threadId) {
    return <div>{t("Caricamento dell'assistente…")}</div>;
  }

  return (
    <TicketForm>
      <ActiveAssistantSession
        key={url.href}
        url={url.href}
        request={request}
        initialThreadId={threadId}
      >
        {children}
      </ActiveAssistantSession>
    </TicketForm>
  );
}

function ActiveAssistantSession({
  url,
  request,
  initialThreadId,
  children,
}: {
  url: string;
  request: typeof fetch;
  initialThreadId: string;
  children?: ReactNode;
}) {
  const [threadId, setThreadId] = useState(initialThreadId);

  const { selectedCategory, formFields } = useTicketFormContext();

  // Il documento letto da Django parte con il messaggio successivo, una volta sola: l'agente lo ricorda.
  const [attached, setAttached] = useState<PendingDocument | null>(null);
  const [reading, setReading] = useState(false);
  const [documentError, setDocumentError] = useState("");
  const attachedRef = useRef<PendingDocument | null>(null);
  attachedRef.current = attached;
  // Il file del documento già mandato: l'agente può chiedere di allegarlo al modulo, dopo il sì dell'utente.
  const sentFileRef = useRef<File | null>(null);

  const documentState = useMemo<DocumentState>(
    () => ({
      attached,
      reading,
      error: documentError,
      attach: (file) => {
        setReading(true);
        setDocumentError("");
        readDocument(request, file)
          .then((read) => setAttached({ ...read, file }))
          .catch((error: unknown) =>
            setDocumentError(error instanceof Error ? error.message : String(error)),
          )
          .finally(() => setReading(false));
      },
      remove: () => setAttached(null),
      sentFile: () => sentFileRef.current,
    }),
    [attached, reading, documentError, request],
  );

  const formStateRef = useRef<FormSyncState>({
    category_id: selectedCategory ? Number(selectedCategory) : null,
    form_fields: formFields,
  });

  // useTicketForm sends an event for every field and a reset when another form opens.
  useEffect(() => {
    const onFieldUpdate = (event: Event) => {
      const detail = (event as CustomEvent<FieldUpdateDetail>).detail;
      if (!detail) return;
      formStateRef.current = reduceFieldUpdate(formStateRef.current, detail);
    };

    document.addEventListener(FIELD_UPDATE_EVENT, onFieldUpdate);
    return () => document.removeEventListener(FIELD_UPDATE_EVENT, onFieldUpdate);
  }, []);

  const agent = useMemo(
    () =>
      new HttpAgent({
        url,
        // useAgUiRuntime sends its own state, not agent.state, and refills it from the server's
        // STATE_SNAPSHOT: the form state is written into the request here, as it leaves.
        fetch: (input, init) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          const attachedNow = attachedRef.current;
          const document = attachedNow
            ? {
                document: {
                  name: attachedNow.name,
                  text: attachedNow.text,
                  ...(attachedNow.ocr ? { ocr: true } : {}),
                },
              }
            : {};
          if (attachedNow) {
            sentFileRef.current = attachedNow.file;
            attachedRef.current = null;
            setAttached(null);
          }
          return request(input, {
            ...init,
            body: JSON.stringify({
              ...body,
              state: { ...body.state, ...formStateRef.current, ...document },
            }),
          });
        },
        threadId,
      }),
    [url, request, threadId],
  );

  const suggestions = useFollowUpSuggestions(agent);

  const runtime = useAgUiRuntime({
    agent,
    suggestions,
    joinStrategy: "concat-content",
    adapters: {
      threadList: {
        threadId,

        onSwitchToNewThread: async () => {
          const next = await createThread(request);
          agent.threadId = next;
          setThreadId(next);
        },
      },
    },
  });

  return (
    <AssistantRuntimeProvider
      runtime={runtime}
      config={AuiConfig({
        tools: Tools({
          toolkit: assistantToolkit,
        }),
      })}
    >
      <DocumentContext.Provider value={documentState}>
        {children}
        <Widget />
      </DocumentContext.Provider>
    </AssistantRuntimeProvider>
  );
}

function TicketForm({ children }: { children?: ReactNode }) {
  const form = useTicketForm();

  return <TicketFormContext.Provider value={form}>{children}</TicketFormContext.Provider>;
}
