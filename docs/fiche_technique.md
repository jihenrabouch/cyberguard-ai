# Fiche technique — CyberGuard AI

**Projet :** assistant RAG de recherche documentaire en sécurité des applications web
**Équipe :** Hela Kchouk, Yassmine Nouira, Jihen Ben Rabouche — **Encadrant :** Haithem Ghazouani
**Cadre :** projet fédérateur « IA & Big Data BI » (M2), Polytech Intl
**Dépôt :** <https://github.com/jihenrabouch/cyberguard-ai>
**État décrit :** 26 décembre 2026

---

## 1. Le système en bref

L'utilisateur pose une question en français ou en anglais. Le système cherche les passages utiles dans 20 guides OWASP, puis un modèle de langage local rédige une réponse qui cite ses sources. Si le corpus ne contient pas la réponse, il le dit au lieu d'inventer.

```mermaid
flowchart LR
    Q[Question] --> T[Traduction FR vers EN]
    T --> D[Dense : BGE-M3 + Qdrant]
    T --> B[Lexical : BM25]
    D --> R[Fusion RRF]
    B --> R
    R --> C[Cross-Encoder]
    C -->|score suffisant| L[Qwen 3.5 4B]
    C -->|score trop bas| A[Abstention]
    L --> S[Réponse en streaming + sources]
```

## 2. Technologies et modèles du système livré

| Couche | Outil ou modèle | Rôle |
|---|---|---|
| Corpus | OWASP Cheat Sheet Series, 20 guides Markdown (CC BY-SA 4.0) | Source documentaire |
| Embeddings | `bge-m3` (1024 dimensions, multilingue), via Ollama | Transforme le texte en vecteurs |
| Base vectorielle | Qdrant v1.10.1, distance cosinus | Recherche par le sens |
| Recherche lexicale | BM25 (`rank-bm25`) | Recherche par les mots exacts |
| Fusion | RRF, k = 60 | Combine les deux classements |
| Reranking | `bge-reranker-base`, ONNX int8, `onnxruntime` sur CPU | Relit et reclasse les passages |
| LLM | `qwen3.5:4b`, via Ollama, sur GPU | Rédige la réponse et traduit les questions |
| API | FastAPI, Pydantic v2, Uvicorn | Service asynchrone et streaming SSE |
| Base relationnelle | PostgreSQL 16, SQLAlchemy 2 async, asyncpg | Historique et journal d'audit |
| Interface | Next.js 14, React 18, TypeScript, Tailwind CSS | Chat, sources, télémétrie |
| Évaluation | Ragas 0.4.4, Recall@5, NDCG@5 | Mesure de la qualité |
| Qualité | Pytest, Ruff, Mypy, GitHub Actions | Tests et intégration continue |
| Déploiement | Docker multi-stage, Docker Compose, Kubernetes (Kustomize) | Livraison |

Machine de mesure : Windows 10, GPU NVIDIA RTX 3060 Laptop (6 Go).

---

## 3. Travail réalisé par séance

Les dates sont celles des commits du dépôt.

### Séance 1 — Idéation et cadrage

**Objectif :** choisir un problème réel et cadrer le projet avant de coder.

**Réalisé**
- Persona : un développeur junior qui doit sécuriser une application web et cherche une réponse fiable et sourcée.
- Fiche de cadrage : problème, données, architecture, métriques visées, risques et garde-fous.
- Backlog MoSCoW de 20 user stories, dont 10 « Must Have », avec critères d'acceptation et répartition des points.
- Pitch « Flash-Audit » de 3 minutes, à trois voix.
- Choix du corpus : 20 guides OWASP, avec attribution et licence.

**Outils :** Git, GitHub, Markdown, Mermaid.
**Fichiers :** `docs/fiche_cadrage_projet.md`, `docs/matrice_moscow_backlog.md`, `docs/pitch_flash_audit.md`, `docs/CORPUS_MANIFEST.md`, `docs/OWASP_ATTRIBUTION.md`
**Commits :** équipe, déposés par Jihen.

### Séance 2 — Ingestion et base vectorielle

**Objectif :** transformer les documents en index interrogeables.

**Réalisé**
- Téléchargement reproductible du corpus.
- Pile Docker de développement : Qdrant et PostgreSQL.
- Premier pipeline d'ingestion : découpage récursif, métadonnées, vectorisation par lots, collection Qdrant.
- Index dense et index BM25, avec un premier moteur hybride et la fusion RRF.
- Script de recherche Top-5, métriques Recall@5 et NDCG@5, contrôle « nombre de points = nombre de chunks ».

**Outils et modèles :** Qdrant, PostgreSQL, Docker Compose, `sentence-transformers`, `all-MiniLM-L6-v2` (384 dimensions) pour le premier pipeline, `BAAI/bge-m3` pour le moteur hybride, `rank-bm25`.
**Fichiers :** `scripts/ingest.py`, `scripts/index_chunks.py`, `scripts/search_test.py`, `backend/retrieval/hybrid.py`, `backend/retrieval/evaluate.py`
**Commits :** Jihen.

### Séance 3 — RAG hybride et MLOps

**Objectif :** améliorer la pertinence et mesurer la qualité.

**Réalisé**
- Moteur RAG complet : dense, BM25, RRF, Cross-Encoder, puis génération.
- Golden dataset de 17 questions : 14 dans le corpus et 3 hors corpus.
- Évaluation Ragas : Faithfulness, Answer Relevance, Context Recall.
- Mesure de la latence étape par étape et comparaison dense contre hybride.
- Première fiche d'évaluation.

**Modèles :** `all-MiniLM-L6-v2`, `BAAI/bge-reranker-base` (PyTorch), Gemini (`gemini-3.5-flash` et `gemini-3.5-flash-lite`) comme générateur et comme juge.
**Limites constatées :** quotas de l'offre gratuite Gemini, donc 3 questions évaluées sur 14 ; questions françaises mal traitées ; Cross-Encoder lent (environ 3,2 s pour 20 candidats).
**Fichiers :** `app/services/rag_engine.py`, `data/benchmark_golden.json`, `scripts/eval_ragas.py`, `docs/fiche_evaluation_ia.md` (partie B)
**Commits :** Yassmine.

### Séance 4 — Backend FastAPI

**Objectif :** exposer le moteur par une API asynchrone.

**Réalisé**
- Endpoints : `/health`, `/api/v1/chat/stream` (SSE), `/api/v1/chat/sync`, `/api/v1/history`.
- Validation stricte des entrées avec Pydantic v2 : question de 3 à 500 caractères, champs inconnus refusés.
- Streaming SSE : événements `status`, `sources`, `token`, `done` et `error`.
- Appels bloquants exécutés dans un thread, avec un nombre limité de recherches simultanées.
- Persistance des échanges et des citations ; format d'erreur unique, sans détail technique exposé.
- Correctif : la question et la réponse partielle sont conservées même si le flux est coupé ; journal d'audit ; erreur 503.

**Outils :** FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2 async, asyncpg, httpx, PostgreSQL.
**Fichiers :** `backend/app/`, `backend/migrations/add_ttft_ms.sql`, `backend/api_tests.http`
**Commits :** Hela (API), Jihen (migration, documentation SSE, correctif).

### Séance 5 — Frontend et streaming

**Objectif :** offrir une interface fluide et transparente.

**Réalisé**
- Chat avec affichage de la réponse au fil de la génération.
- Bouton Stop, qui annule la requête en cours.
- Citations `[1]`, `[2]` cliquables, et volet « Preuve documentaire » : extrait, guide, section, score, lien.
- Tableau de bord : temps avant le premier token, latence totale, débit, confiance.

**Outils :** Next.js 14, React 18, TypeScript, Tailwind CSS, `@microsoft/fetch-event-source`, `lucide-react`.
**Fichiers :** `frontend/components/` (`ChatWindow`, `SourceDrawer`, `AnalyticsDashboard`, `useChatStream`)
**Commits :** Hela.

### Séance 6 — Qualité, tests et CI/CD

**Objectif :** garantir que le code reste correct à chaque modification.

**Réalisé**
- Tests asynchrones de l'API, du pipeline et des services, sans dépendance externe.
- Analyse statique avec Ruff et vérification des types avec Mypy.
- Workflow GitHub Actions en trois tâches : Ruff, Mypy, puis Pytest avec 80 % de couverture minimum.

**Outils :** Pytest, `pytest-asyncio`, `pytest-cov`, Ruff 0.17.8, Mypy, GitHub Actions.
**Fichiers :** `tests/`, `.github/workflows/ci.yml`, `pyproject.toml`, `pytest.ini`
**Commits :** Jihen.

### Séance 7 — Conteneurisation, Kubernetes et soutenance

**Objectif :** livrer une pile complète, prête pour la démonstration.

**Réalisé**
- Fusion des branches de l'équipe dans `main`.
- Remplacement de Gemini par un LLM local : `qwen2.5:3b`, puis `qwen3.5:4b` après comparaison.
- Embeddings servis par Ollama : le backend n'a plus besoin de PyTorch.
- Cross-Encoder converti au format ONNX int8 et **branché dans l'API**, où il n'était pas encore utilisé.
- Traduction des questions françaises avant la recherche, et abstention sous un seuil de score.
- Corpus complet redécoupé par section : 975 chunks.
- Dockerfiles multi-stage sans root ; `docker-compose.prod.yml` avec sondes de santé.
- Manifestes Kubernetes : Ingress, StatefulSets, Job d'indexation, HPA de 2 à 8 réplicas.
- Déploiement testé sur un cluster local à un nœud (Docker Desktop, Kubernetes 1.30) avec `k8s-local/` : 19 questions sur 19 réussies, premier mot en 1,51 s (médiane), ajout automatique d'un second réplica sous charge, données conservées après recréation des pods.
- Nouvelle évaluation Ragas, entièrement locale, sur les 17 questions.

**Outils et modèles :** Docker, Docker Compose, Kubernetes, Kustomize, Ollama, `qwen3.5:4b`, `bge-m3`, `onnxruntime`, Ragas. Assistance au développement : Claude Code.
**Fichiers :** `backend/Dockerfile.backend`, `frontend/Dockerfile.frontend`, `docker-compose.prod.yml`, `k8s/`, `k8s-local/`, `backend/retrieval/reranker.py`, `scripts/build_chunks.py`, `tests/test_seance7.py`
**Commits :** Yassmine.

---

## 4. Évolution des modèles

| Composant | Séances 2 et 3 | Système livré | Raison du changement |
|---|---|---|---|
| Embeddings | `all-MiniLM-L6-v2`, 384 dim. | `bge-m3`, 1024 dim. | Multilingue : utile pour les questions en français |
| Cross-Encoder | PyTorch, 20 candidats | ONNX int8, 10 candidats | Image Docker plus légère et latence réduite |
| LLM | Gemini (API en ligne) | `qwen3.5:4b` (local) | Ni quota, ni clé API, ni envoi de données à l'extérieur |
| Juge Ragas | Gemini | `qwen3.5:4b` | Les 14 questions du corpus ont pu être évaluées |

## 5. Résultats mesurés

| Mesure | Résultat | Objectif | Statut |
|---|:-:|:-:|:-:|
| Recall@5 (14 questions en anglais) | 1,00 | ≥ 0,85 | atteint |
| NDCG@5 (14 questions en anglais) | 0,93 | ≥ 0,70 | atteint |
| Faithfulness | 0,97 | ≥ 0,85 | atteint |
| Answer Relevance | 0,85 | ≥ 0,80 | atteint |
| Context Recall | 0,87 | ≥ 0,80 | atteint |
| Abstention hors corpus | 3 sur 3 | ≥ 90 % | atteint, petit échantillon |
| Premier mot affiché (médiane) | 1,46 s | < 1 s | **non atteint** |
| Tests | 65 réussis en 2,5 s environ | < 3 s | atteint |
| Couverture de tests | 91,6 % | ≥ 80 % | atteint |
| Image backend | 344 Mo | < 350 Mo | atteint |

Le détail et les conditions de mesure sont dans [fiche_evaluation_ia.md](fiche_evaluation_ia.md).

## 6. Limites connues

- Le juge Ragas est le même modèle que le générateur : les scores sont indicatifs, pas une preuve indépendante.
- Le golden dataset compte 17 questions, alors que le cadrage en prévoyait 80 à 120.
- Le Cross-Encoder prend environ 1 s sur CPU, pour un objectif de 150 ms.
- Kubernetes a été testé sur un cluster local à un seul nœud, avec Ollama hors du cluster. Ni un cluster à plusieurs nœuds, ni le StatefulSet Ollama de `k8s/` n'ont été testés.
- Il n'y a ni authentification des utilisateurs ni limitation de débit.

## 7. Lancer le projet

```bash
ollama pull qwen3.5:4b
ollama pull bge-m3
cp .env.example .env        # puis changer POSTGRES_PASSWORD
docker compose -f docker-compose.prod.yml up --build -d
```

Interface : <http://localhost:3000> — Documentation de l'API : <http://localhost:8000/docs>
