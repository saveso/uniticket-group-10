import { useRef, useEffect, useMemo, useState, type ReactNode } from "react";
import { AssistantRuntimeProvider, AuiConfig, Tools } from "@assistant-ui/react";
import { useAgUiRuntime } from "@assistant-ui/react-ag-ui";
import { HttpAgent } from "@ag-ui/client";

import { createI18n, I18nContext, useI18n } from "./i18n";
import { createDjangoFetch } from "./django/fetch";
import { MemoryContext, memoryApi } from "./django/memory";
import { currentValues } from "./django/table-rows";
import { createThread, startThread, threadHistory } from "./django/thread";
import {
  DocumentContext,
  readDocument,
  sendToAgent,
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
  /** Chi risponde alle richieste del widget al posto di Django, per esempio l'estensione del browser. */
  request?: typeof fetch;
  /** Se la chat parte aperta, per chi rimonta il widget a ogni pagina. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** Tiene da parte il file dell'ultimo documento mandato, per chi rimonta il widget a ogni pagina. */
  sentFile?: { load: () => Promise<File | null>; save: (file: File) => Promise<void> };
  /** Una frase in più nelle impostazioni della memoria, per chi salva i dati in un altro posto. */
  memoryNote?: string;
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

function AssistantSession({
  apiUrl = "/api/assistant",
  csrfToken = "",
  request: ownRequest,
  open,
  onOpenChange,
  sentFile,
  memoryNote,
  children,
}: AssistantProps) {
  const t = useI18n();
  const request = useMemo(
    () => ownRequest ?? createDjangoFetch(csrfToken),
    [ownRequest, csrfToken],
  );

  const url = useMemo(() => new URL(apiUrl, window.location.href), [apiUrl]);

  if (url.origin !== window.location.origin) {
    throw new Error("Expected a same-origin Django endpoint");
  }

  const [threadId, setThreadId] = useState<string | null>(null);

  const [error, setError] = useState(false);

  useEffect(() => {
    let active = true;

    // riprende l'ultima conversazione recente, altrimenti ne apre una nuova
    startThread(request)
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
        open={open}
        onOpenChange={onOpenChange}
        sentFile={sentFile}
        memoryNote={memoryNote}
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
  open,
  onOpenChange,
  sentFile,
  memoryNote,
  children,
}: {
  url: string;
  request: typeof fetch;
  initialThreadId: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  sentFile?: AssistantOptions["sentFile"];
  memoryNote?: string;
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

  useEffect(() => {
    sentFile?.load().then(
      (file) => (sentFileRef.current ??= file),
      () => {},
    );
  }, [sentFile]);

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
          const { category_id, form_fields } = formStateRef.current;
          // senza un modulo aperto nella pagina ci sono altri campi, come quelli per cercare tra le richieste
          const page = category_id && document.getElementById("assistant-page-content");
          const form = { category_id, form_fields: currentValues(form_fields, page || null) };
          return sendToAgent(request, input, init, form, attachedRef.current, (sent) => {
            sentFileRef.current = sent.file;
            sentFile?.save(sent.file).catch(() => {});
            // intanto l'utente può averne allegato un altro: quello resta
            if (attachedRef.current !== sent) return;
            attachedRef.current = null;
            setAttached(null);
          });
        },
        threadId,
      }),
    [url, request, threadId, sentFile],
  );

  const suggestions = useFollowUpSuggestions(agent, selectedCategory);
  const memory = useMemo(() => memoryApi(request), [request]);
  // i messaggi della conversazione ripresa: senza, dopo aver ricaricato la pagina la chat sembrerebbe vuota
  const history = useMemo(() => threadHistory(request, threadId), [request, threadId]);

  const runtime = useAgUiRuntime({
    agent,
    suggestions,
    joinStrategy: "concat-content",
    adapters: {
      history,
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
        <MemoryContext.Provider value={memory}>
          {children}
          <Widget initiallyOpen={open} onOpenChange={onOpenChange} memoryNote={memoryNote} />
        </MemoryContext.Provider>
      </DocumentContext.Provider>
    </AssistantRuntimeProvider>
  );
}

function TicketForm({ children }: { children?: ReactNode }) {
  const form = useTicketForm();

  return <TicketFormContext.Provider value={form}>{children}</TicketFormContext.Provider>;
}
