/**
 * La memoria dell'assistente, con le stesse regole e le stesse risposte del nostro Django
 * (uniticket/extensions/assistant/memory.py), ma salvata nel browser: qui non c'è un server a cui affidarla. È spenta
 * finché l'utente non dice di sì, e spegnerla cancella tutto.
 */
export interface SavedMemory {
  enabled: boolean;
  /** L'assistente ha già chiesto se ricordare i dati: non lo chiede più. */
  asked: boolean;
  values: Record<string, string>;
  usedAt: number;
}

/** Una memoria per persona: sullo stesso browser può entrare qualcun altro. */
export type Memories = Record<string, SavedMemory>;

export interface MemoryStorage {
  load: () => Promise<Memories | null>;
  save: (memories: Memories) => Promise<void>;
}

// le stesse chiavi di Django e dell'agente: lo controlla tests/memory.test.mjs
export const KEYS: Record<string, string> = {
  cellulare: "Numero di cellulare",
  email_personale: "Email personale",
  indirizzo: "Indirizzo di residenza",
  corso: "Corso di studio",
  dipartimento: "Dipartimento",
  carriera_precedente: "Carriera precedente (corso e ateneo)",
  matricola: "Matricola",
  codice_fiscale: "Codice fiscale",
  data_di_nascita: "Data di nascita",
  luogo_di_nascita: "Luogo di nascita",
  struttura_di_afferenza: "Struttura o ufficio di afferenza",
  qualifica: "Qualifica o ruolo",
};
const MAX_VALUE = 300;
export const RETENTION = 365 * 24 * 60 * 60 * 1000;
const EMPTY: SavedMemory = { enabled: false, asked: false, values: {}, usedAt: 0 };
// di chi non si riconosce: spenta, e l'assistente non chiede di accenderla perché non saprebbe di chi è
const NOBODY: SavedMemory = { ...EMPTY, asked: true };

type Answer = { status: number; body: object };

export function createMemory(
  storage: MemoryStorage,
  owner: () => Promise<string | null>,
  now: () => number,
) {
  /** Le memorie di tutti: quelle non usate da un anno si cancellano qui, anche se la persona non torna più. */
  const read = async () => {
    const saved = Object.entries((await storage.load()) ?? {});
    const all: Memories = Object.fromEntries(
      saved.filter(([, { usedAt }]) => now() - usedAt < RETENTION),
    );
    const mine = await owner();
    return { mine, all, memory: mine === null ? NOBODY : (all[mine] ?? EMPTY) };
  };
  const write = async (change: (memory: SavedMemory) => Partial<SavedMemory>): Promise<Answer> => {
    const { mine, all, memory } = await read();
    if (mine === null) return { status: 503, body: { detail: "Non riesco a leggere chi sei." } };
    const changed = { ...memory, ...change(memory), usedAt: now() };
    await storage.save({ ...all, [mine]: changed });
    return shown(changed);
  };
  const shown = ({ enabled, asked, values }: SavedMemory): Answer => ({
    status: 200,
    body: {
      enabled,
      asked,
      values: Object.keys(KEYS)
        .filter((key) => key in values)
        .map((key) => ({ key, label: KEYS[key], value: values[key] })),
    },
  });

  const remember = async ({ key, value }: { key?: unknown; value?: unknown }): Promise<Answer> => {
    const text = typeof value === "string" ? value.trim() : "";
    // il codice fiscale lo ha già controllato l'agente, l'unico che chiede di ricordare un dato
    if (typeof key !== "string" || !Object.hasOwn(KEYS, key) || !text || text.length > MAX_VALUE)
      return { status: 400, body: { detail: "Dato non valido." } };
    if (!(await read()).memory.enabled) return { status: 409, body: { detail: "La memoria è spenta." } };
    return write(({ values }) => ({ values: { ...values, [key]: text } }));
  };

  return {
    /** Quello che l'agente sa della memoria. Mandare un messaggio conta come usarla. */
    async context() {
      const { enabled, asked, values } = (await read()).memory;
      if (enabled) await write(() => ({}));
      return { enabled, asked, values: enabled ? values : {} };
    },

    /** Risponde al widget come /api/assistant/memory/: `path` è quello che viene dopo. */
    async answer(path: string, method: string, body: string): Promise<Answer> {
      const data = body ? JSON.parse(body) : {};
      if (path === "" && method === "GET") return shown((await read()).memory);
      if (path === "" && method === "POST")
        return write(({ values }) => ({
          enabled: data.enabled === true,
          asked: true,
          values: data.enabled === true ? values : {},
        }));
      if (path === "" && method === "DELETE") return write(() => ({ values: {} }));
      if (path === "values/" && method === "POST") return remember(data);
      const forgotten = /^values\/(\w+)\/$/.exec(path)?.[1];
      if (forgotten && method === "DELETE")
        return write(({ values }) => {
          const { [forgotten]: _, ...others } = values;
          return { values: others };
        });
      return { status: 404, body: { detail: "Non trovato." } };
    },
  };
}
