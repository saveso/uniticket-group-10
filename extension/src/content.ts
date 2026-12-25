import { agentFetch } from "./agent";
import { accountUrl, markForm, readOpenForm, readUser, type PageUser } from "./page";
import { createBackend, type SavedThread } from "./server";
import { mountAssistantWidget } from "./widget";

const THREAD = "thread";
const account = accountUrl();

// Senza accesso non c'è niente da compilare; se c'è già il widget è il nostro uniTicket, e non ne servono due.
if (account && !document.getElementById("assistant-widget")) {
  let user: Promise<PageUser> | null = null;
  const loadUser = async () => {
    const response = await fetch(account, { credentials: "same-origin" });
    if (!response.ok) throw new Error(`Pagina dell'utente non disponibile: ${response.status}`);
    return readUser(new DOMParser().parseFromString(await response.text(), "text/html"));
  };

  const request = createBackend({
    agent: agentFetch,
    form: () => readOpenForm(),
    user: () => {
      user ??= loadUser().catch((error: unknown) => {
        user = null;
        throw error;
      });
      return user;
    },
    loadThread: async () =>
      ((await chrome.storage.local.get(THREAD))[THREAD] as SavedThread | undefined) ?? null,
    saveThread: (thread) => chrome.storage.local.set({ [THREAD]: thread }),
  });

  markForm();
  const root = document.createElement("div");
  root.id = "assistant-widget";
  root.className = "assistant-widget";
  document.body.append(root);
  mountAssistantWidget(root, { request, language: document.documentElement.lang || "it" });
}
