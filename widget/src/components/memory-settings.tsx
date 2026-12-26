import { useEffect, useState } from "react";
import { ArrowLeft } from "lucide-react";
import { useI18n } from "../i18n";
import { useMemoryApi, type MemoryState } from "../django/memory";

/**
 * Le impostazioni della chat: la memoria dell'assistente. L'interruttore per accenderla o spegnerla (spegnerla
 * cancella tutto), i dati ricordati con il pulsante per dimenticarne uno, e "Dimentica tutto". `note` è una frase in più.
 */
export function MemorySettings({ note, onClose }: { note?: string; onClose: () => void }) {
  const t = useI18n();
  const api = useMemoryApi();
  const [state, setState] = useState<MemoryState | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!api) return;
    api
      .read()
      .then(setState, () => setError(t("Non riesco a leggere la memoria. Riprova tra poco.")));
  }, [api, t]);

  const run = (action: () => Promise<MemoryState>) => {
    setBusy(true);
    setError("");
    action()
      .then(setState, () => setError(t("Non sono riuscito a salvare. Riprova tra poco.")))
      .finally(() => setBusy(false));
  };

  return (
    <section className="assistant-settings" aria-label={t("Impostazioni")}>
      <button type="button" className="assistant-settings-back" onClick={onClose}>
        <ArrowLeft aria-hidden="true" />
        {t("Torna alla chat")}
      </button>
      <h3>{t("Memoria")}</h3>
      <label className="assistant-switch">
        <input
          type="checkbox"
          role="switch"
          checked={state?.enabled ?? false}
          disabled={!api || !state || busy}
          onChange={(event) => {
            const enabled = event.currentTarget.checked;
            if (api) run(() => api.setEnabled(enabled));
          }}
        />
        <span>{t("Ricorda i miei dati per i prossimi moduli")}</span>
      </label>
      <p className="assistant-settings-hint">
        {t(
          "Cellulare, email personale, indirizzo, corso di studio e gli altri dati che i moduli chiedono spesso: li uso per compilare i moduli e ti dico quando lo faccio. Se spegni la memoria, dimentico tutto.",
        )}
      </p>
      {note && <p className="assistant-settings-hint">{note}</p>}
      {state?.enabled && (
        <>
          <h4>{t("Cosa ricordo di te")}</h4>
          {state.values.length ? (
            <>
              <ul className="assistant-memory-list">
                {state.values.map((item) => (
                  <li key={item.key}>
                    <span>
                      <strong>{t(item.label)}</strong> {item.value}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`${t("Dimentica")}: ${t(item.label)}`}
                      onClick={() => api && run(() => api.forget(item.key))}
                    >
                      {t("Dimentica")}
                    </button>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className="assistant-memory-forget-all"
                disabled={busy}
                onClick={() => api && run(api.forgetAll)}
              >
                {t("Dimentica tutto")}
              </button>
            </>
          ) : (
            <p className="assistant-settings-hint">{t("Non ricordo ancora niente di te.")}</p>
          )}
        </>
      )}
      {error && (
        <p className="assistant-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
