import { createContext, useContext, useEffect, useState } from "react";
import { useI18n } from "../i18n";
import { dropLoadedScripts, registerTicketSwap, releaseModalLock } from "./htmx";
import { rememberFiles, restoreFiles, type SentFiles } from "./keep-files";
import { datePickerOptions, loadMissingAssets, setUpDatePickers } from "./page-assets";

export const FIELD_UPDATE_EVENT = "FIELD_UPDATE_EVENT";

export type FieldUpdateDetail = {
  category_id: number | null;
  field_id: string | null;
  value: unknown;
  reset?: boolean;
};

export type FormSyncState = {
  category_id: number | null;
  form_fields: Record<string, unknown>;
};

type Detail = {
  target?: HTMLElement;
  elt?: HTMLElement;
  xhr?: XMLHttpRequest;
  failed?: boolean;
  successful?: boolean;
  error?: unknown;
  serverResponse?: unknown;
};

type FieldElement = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

export function readFieldValue(el: FieldElement, root: ParentNode): unknown {
  // Di un allegato si manda il nome del file, o vuoto se non c'è: il file resta nella pagina. Senza, l'agente
  // crederebbe che manchi ancora e lo allegherebbe di nuovo a ogni messaggio.
  if (el instanceof HTMLInputElement && el.type === "file") {
    return Array.from(el.files ?? [], (file) => file.name).join(", ");
  }
  if (el instanceof HTMLInputElement && el.type === "checkbox") {
    const group = el.name
      ? Array.from(root.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')).filter(
          (item) => item.name === el.name,
        )
      : [];
    return group.length > 1
      ? group.filter((item) => item.checked).map((item) => item.value)
      : el.checked;
  }
  if (el instanceof HTMLSelectElement && el.multiple) {
    return Array.from(el.selectedOptions, (opt) => opt.value);
  }
  return el.value;
}

export function reduceFieldUpdate(state: FormSyncState, detail: FieldUpdateDetail): FormSyncState {
  const switched =
    Boolean(detail.reset) ||
    detail.category_id === null ||
    detail.category_id !== state.category_id;
  const baseFields = switched ? {} : state.form_fields;

  if (detail.category_id !== null && detail.field_id) {
    return {
      category_id: detail.category_id,
      form_fields: { ...baseFields, [detail.field_id]: detail.value },
    };
  }

  return {
    category_id: detail.category_id,
    form_fields: baseFields,
  };
}

/** Se nella pagina è ancora aperto il modulo per cui l'agente ha dato un valore. */
export function isFormOpen(categoryId: number | null | undefined, root: ParentNode = document) {
  const marker = root.querySelector<HTMLElement>("[data-assistant-module]");
  return categoryId == null || marker?.dataset.categoryId === String(categoryId);
}

export function useTicketForm() {
  const [selectedCategory, select] = useState("");
  const [formFields, setFormFields] = useState<Record<string, unknown>>({});
  const [loadingCategory, loading] = useState("");
  const [error, setError] = useState("");
  const t = useI18n();

  useEffect(() => {
    registerTicketSwap();
    let request: XMLHttpRequest | undefined;
    let disposed = false;
    let formState: FormSyncState = { category_id: null, form_fields: {} };

    const emit = (detail: FieldUpdateDetail) =>
      document.dispatchEvent(new CustomEvent<FieldUpdateDetail>(FIELD_UPDATE_EVENT, { detail }));

    const onFieldUpdate = (event: Event) => {
      const detail = (event as CustomEvent<FieldUpdateDetail>).detail;
      if (!detail) return;
      formState = reduceFieldUpdate(formState, detail);
      setFormFields(formState.form_fields);
    };

    const loaded = (event?: Event) => {
      const page = document.getElementById("assistant-page-content");
      if (
        event?.type === "htmx:afterSwap" &&
        !(event as CustomEvent<Detail>).detail?.target?.contains(page)
      )
        return;
      const marker = page?.querySelector<HTMLElement>("[data-assistant-module]");
      const form = page?.querySelector<HTMLFormElement>(
        'form[method="post"][enctype="multipart/form-data"]',
      );
      if (form && marker?.dataset.url) {
        const url = new URL(marker.dataset.url, window.location.href);
        if (url.origin === window.location.origin) form.action = url.href;
      }

      const rawCategory = marker?.dataset.categoryId || "";
      const nextCategory =
        rawCategory && Number.isFinite(Number(rawCategory)) && Number(rawCategory) > 0
          ? Number(rawCategory)
          : null;
      select(rawCategory);

      if (nextCategory !== formState.category_id) {
        emit({ category_id: nextCategory, field_id: null, value: null, reset: true });
      }
    };

    const onFieldChange = (event: Event) => {
      const page = document.getElementById("assistant-page-content");
      const target = event.target;
      if (
        !page ||
        !(
          target instanceof HTMLInputElement ||
          target instanceof HTMLTextAreaElement ||
          target instanceof HTMLSelectElement
        ) ||
        !page.contains(target)
      ) {
        return;
      }

      const fieldId = (target.name || target.id || "").trim();
      if (!fieldId || fieldId === "csrfmiddlewaretoken") return;

      emit({
        category_id: formState.category_id,
        field_id: fieldId,
        value: readFieldValue(target, page),
      });
    };

    const finished = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail ?? {};
      if (disposed || !request || detail.xhr !== request) return;
      if (detail.failed || detail.error || request.status === 0 || request.status >= 400)
        setError(t("Il caricamento del modulo non è riuscito. Riprova."));
      request = undefined;
      loading("");
    };

    const start = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail ?? {};
      if (detail.target?.id !== "assistant-page-content") return;
      setError("");
      request = detail.xhr;
      loading(detail.elt?.closest<HTMLElement>("a[data-ticket-id]")?.dataset.ticketId || "");
      request?.addEventListener("loadend", () => finished(event), { once: true });
    };

    // il modulo mandato con i suoi file: se uniTicket lo rimanda indietro con gli errori i file tornano nei campi
    let sent: SentFiles | null = null;
    const pageUrl = () =>
      document
        .getElementById("assistant-page-content")
        ?.querySelector<HTMLElement>("[data-assistant-module]")?.dataset.url || "";

    const sending = (event: Event) => {
      const form = (event as CustomEvent<Detail>).detail?.elt;
      sent =
        form instanceof HTMLFormElement && form.method.toLowerCase() === "post"
          ? rememberFiles(form, pageUrl())
          : null;
    };

    const answered = (event: Event) => {
      if ((event as CustomEvent<Detail>).detail?.successful === false) sent = null;
    };

    // la pagina appena arrivata con HTMX, e se l'ha aperta l'assistente (solo il contenuto) o la navigazione
    let arrived: { html: string; content: boolean } | null = null;

    const arriving = (event: Event) => {
      const detail = (event as CustomEvent<Detail>).detail;
      if (!detail || typeof detail.serverResponse !== "string") return;
      const html = dropLoadedScripts(detail.serverResponse);
      detail.serverResponse = html;
      arrived = {
        html,
        content: detail.target?.id === "assistant-page-content",
      };
    };

    // gli script e gli stili dei campi del modulo, poi il calendario dei campi data e ora
    const setUpFields = async (page: HTMLElement, html: string, content: boolean) => {
      if (content) await loadMissingAssets(html);
      if (!disposed)
        await setUpDatePickers(
          page,
          datePickerOptions(html, document.documentElement.lang || "it"),
        );
    };

    const settled = () => {
      // dopo l'invio dalla finestra di conferma il body resterebbe senza scroll
      releaseModalLock();
      const page = document.getElementById("assistant-page-content");
      if (sent && page) restoreFiles(sent, page, pageUrl());
      sent = null;
      if (arrived && page) void setUpFields(page, arrived.html, arrived.content);
      arrived = null;
    };

    const events: Record<string, EventListener> = {
      [FIELD_UPDATE_EVENT]: onFieldUpdate,
      "htmx:afterSwap": loaded,
      "htmx:beforeRequest": sending,
      "htmx:beforeSwap": arriving,
      "htmx:afterSettle": settled,
      "htmx:historyRestore": loaded,
      "htmx:beforeSend": start,
      "htmx:afterRequest": (event) => {
        answered(event);
        finished(event);
      },
      "htmx:onLoadError": finished,
      input: onFieldChange,
      change: onFieldChange,
    };

    Object.entries(events).forEach(([name, handler]) => document.addEventListener(name, handler));
    loaded();

    return () => {
      disposed = true;
      Object.entries(events).forEach(([name, handler]) =>
        document.removeEventListener(name, handler),
      );
    };
  }, [t]);

  return { selectedCategory, formFields, loadingCategory, error };
}

export const TicketFormContext = createContext<{
  selectedCategory: string;
  formFields: Record<string, unknown>;
  loadingCategory: string;
  error: string;
}>({
  selectedCategory: "",
  formFields: {},
  loadingCategory: "",
  error: "",
});

export const useTicketFormContext = () => useContext(TicketFormContext);
