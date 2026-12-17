# UniTicket assistant

L'assistente virtuale di UniTicket che ti aiuta a trovare il ticket giusto senza bestemmiare troppo (si spera). Un giorno, forse, ti aiuterà anche a compilare i form.

## Overview
<p align="center">
  <img src="_images/flusso.png" alt="Overview" width="800">
</p>


## Struttura e avvio locale

- `agent/`: microservizio dell'agente
- `widget/`: sorgenti del widget, compilati negli static di UniTicket.
- `uniticket/`: applicazione UniTicket, configurazione ed estensioni Django.

Clona la repo con tutti i suoi submodule:

```bash
git clone --recurse-submodules https://github.com/Agile-Software-Development-2026-2027/uniticket-group-10
```

Se hai già clonato la repo, inizializza i submodule prima di avviare Docker:

```bash
git submodule update --init --recursive
```

Il `docker-compose.yml` nella root compila il widget e avvia UniTicket e "agente":

```bash
docker compose up --build
```

La ricerca sui siti ufficiali dell'ateneo è opzionale: per abilitarla, imposta `TAVILY_API_KEY` nell'ambiente
o nel file `.env` root. Senza chiave, o se la ricerca non risponde, l'assistente risponde lo stesso, senza
consultare i siti.

Per l'arresto:

```bash
docker compose down
```

### Ollama dell'università (opzionale)

Di default l'agente usa l'Ollama locale (`host.docker.internal:11434`). Per usare quello
dell'università, con Docker acceso, lancia una volta:

```bash
python scripts/setup_unical_tunnel.py
```

Lo script chiede utente@IP e porta del server (te li passa il team), crea una chiave SSH per il tuo
computer dentro il volume `ollama-tunnel-ssh` e la autorizza sul server: la password dell'account
la chiede solo la prima volta e non la salva. Poi scrive il `.env` e controlla che Ollama risponda.
Da lì basta `docker compose up --build`: il tunnel parte con il progetto e si riavvia da solo
quando cade. Su Windows lancialo da PowerShell. Dopo `docker compose down -v` la chiave non c'è
più: rilancia lo script, che sostituisce sul server la chiave vecchia del tuo computer.

## How we work

- `main` is protected: nobody can push to it, every change goes through a pull request.
- Branches are short-lived (less than a day) and pull requests are small (less than 200 lines).
- A pull request needs the approval of a teammate and a green CI, and must be up to date with
  `main`. It is merged with a squash merge.
- The backlog and the sprints are on the Jira board of the team, not in this repository.
- The title of a pull request follows `SCRUM-12 Add the login form`: the key of the Jira issue
  it implements, one space, a description that starts with a capitalized verb in the imperative,
  no final period, at most 72 characters. With the squash merge it becomes the commit on `main`.
- The body fills in the pull request template: `Jira issue:` with the same key as the title, and
  the sections "What changed" and "How to check", none of them empty.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `feat: add the login form`, `fix(api): reject empty queries`, at most 72 characters. The types
  are **build**, **chore**, **ci**, **docs**, **feat**, **fix**, **perf**, **refactor**,
  **revert**, **style** and **test**. The Jira key goes in the branch name and in the pull request
  title, not in each commit.
- The git hook rejects commit messages in the wrong format. In a pull request they only get a
  warning, since the squash merge leaves only the pull request title on `main`. Merge, revert and
  fixup commits made by git are exempt, and so are the commits written before 1 November 2026.
- If `main` is red, fixing it comes before anything else.

## Git hooks

The native Git hooks in `.githooks/` check commit message formatting and run the uniTicket Docker
tests before every commit, including documentation-only commits. Git, Python 3, Docker Compose
v2, and `make` must be available in `PATH`. Enable the hooks once per clone:

```bash
git config core.hooksPath .githooks
```

Git tracks the hook files as executable. If Git reports that a hook is not executable on Linux or
macOS, restore the permission with:

```bash
chmod +x .githooks/commit-msg .githooks/pre-commit
```


## CI

- `.github/workflows/ci.yml` runs on every pull request, builds the uniTicket Docker image, and
  runs its tests in the required `test` job.
- `.github/workflows/pr-format.yml` checks that the title of every pull request follows the
  format above and that the body fills in the pull request template. It also warns about the
  commit messages of the pull request that do not follow the format, without failing.
