# CyberGuard AI

**CyberGuard AI** est un assistant intelligent de recherche documentaire basé sur le Retrieval-Augmented Generation (RAG) avancé, consacré à la sécurité des applications web. Il répond à des questions en langage naturel à partir du corpus OWASP Cheat Sheet Series, avec des sources vérifiables.

## Contexte académique

Projet fédérateur « IA & Big Data BI » (M2), réalisé à Polytech Intl dans le cadre de notre cursus en ingénierie informatique, pour mettre en pratique nos connaissances en Intelligence Artificielle, RAG et développement d'applications.

## Problème

Les étudiants en informatique et les développeurs juniors doivent souvent consulter plusieurs guides techniques pour trouver des recommandations de sécurité fiables. Une recherche par mots-clés peut manquer une recommandation formulée différemment, et un LLM seul peut produire des réponses plausibles mais non sourcées.

CyberGuard AI permet de poser des questions en langage naturel et retourne des réponses appuyées par des extraits et des références documentaires.

**Persona cible :** un développeur junior qui doit sécuriser l'authentification ou le stockage des mots de passe d'une application web et veut une réponse fiable, avec la source.

## Fonctionnalités prévues

- Recherche documentaire dans un corpus initial de 20 guides OWASP.
- Recherche hybride (sémantique + lexicale), fusion RRF et reranking.
- Réponses générées à partir des passages retrouvés.
- Affichage des sources, sections, liens et extraits.
- Abstention lorsque le corpus ne permet pas de répondre.

## Périmètre

Le projet traite de la sécurité défensive des applications web : authentification, autorisation, injections, validation des entrées, sessions, API, secrets, journalisation et autres bonnes pratiques.

CyberGuard AI est un outil pédagogique. Il ne réalise pas de pentest, n'exécute pas d'exploit et ne remplace pas un audit de sécurité.

## Architecture

```mermaid
flowchart LR
    A[Corpus OWASP<br/>Markdown] --> B[Ingestion<br/>parsing + chunking]
    B --> C[Embeddings<br/>BAAI/bge-m3]
    C --> D[(Qdrant)]
    D --> E[Index BM25]
    U[Question utilisateur] --> F[API FastAPI]
    F --> G[Recherche hybride<br/>dense + BM25]
    D --> G
    E --> G
    G --> H[Fusion RRF]
    H --> I[Cross-Encoder<br/>bge-reranker-base ONNX]
    I --> J[LLM<br/>Qwen 3.5 via Ollama]
    J --> K[Réponse + sources]
    K --> L[Frontend Next.js]
```

### Choix techniques

| Couche | Choix |
|---|---|
| Frontend | Next.js 14 (React, TypeScript, Tailwind) |
| Backend | Python + FastAPI + Pydantic v2 |
| Ingestion | Python, documents Markdown |
| Embeddings | BAAI/bge-m3, servi par Ollama |
| Vector store | Qdrant |
| Recherche lexicale | BM25 |
| Reranking | BAAI/bge-reranker-base, quantifié int8, exécuté avec onnxruntime |
| LLM | Qwen 3.5 4B via Ollama (local, sans clé API) ; fournisseur compatible OpenAI configurable |
| Déploiement | Docker Compose (production locale), manifests Kubernetes |

## Métriques de qualité visées

| Dimension | Métrique | Cible |
|---|---|---|
| Retrieval | Recall@5, NDCG@5 | Recall@5 $\ge 0.85$, NDCG@5 $\ge 0.70$ |
| Génération | Ragas Faithfulness | $\ge 0.85$ |
| Retrieval | Ragas Context Recall | $\ge 0.80$ |
| Performance | Latence First-Token | $< 3\text{ s}$ (à mesurer) |

L'évaluation compare une baseline (recherche vectorielle seule) à la version complète (hybride + RRF + reranking).

## Garde-fous et sécurité

- Réponses fondées uniquement sur le contexte récupéré, avec citations obligatoires.
- Abstention explicite si aucun passage ne soutient la réponse.
- Contenu documentaire traité comme donnée non fiable (protection contre le prompt injection).
- Aucune clé API dans le dépôt : les secrets vont dans un fichier `.env`, ignoré par Git (voir `.env.example`).

## Structure du dépôt

```text
cyberguard-ai/
├── backend/
│   ├── app/                      # API FastAPI (routes, schémas, services, persistance)
│   ├── retrieval/                # dense + BM25 + RRF + Cross-Encoder, métriques
│   └── Dockerfile.backend
├── frontend/                     # interface Next.js + Dockerfile.frontend
├── app/services/rag_engine.py    # même pipeline, en synchrone, pour les scripts d'évaluation
├── k8s/                          # manifests Kubernetes (kustomize)
├── k8s-local/                    # variante pour le cluster local de Docker Desktop
├── data/raw/                     # corpus OWASP (Markdown)
├── data/processed/chunks.jsonl   # corpus découpé (scripts/build_chunks.py)
├── scripts/                      # ingestion, indexation, évaluation
├── tests/
├── docs/
├── docker-compose.yml            # développement : Qdrant + PostgreSQL
└── docker-compose.prod.yml       # production locale : pile complète
```

## Démarrage rapide : pile complète

Prérequis : Docker et [Ollama](https://ollama.com). Ollama tourne sur la machine hôte pour utiliser le GPU.

```bash
ollama pull qwen3.5:4b
ollama pull bge-m3
cp .env.example .env              # puis changer POSTGRES_PASSWORD
docker compose -f docker-compose.prod.yml up --build -d
docker compose -f docker-compose.prod.yml ps
```

Au premier lancement, le service `bootstrap` télécharge le Cross-Encoder (≈ 280 Mo, dans `models/`) puis indexe le corpus ; il s'arrête ensuite avec le code 0, c'est normal.

- Interface : <http://localhost:3000>
- Swagger : <http://localhost:8000/docs>
- Sondes : `/health` (vie, avec le détail des services) et `/health/ready` (503 si PostgreSQL ou Qdrant est indisponible)

L'API charge les modèles à son démarrage, mais Ollama les décharge après 5 minutes d'inactivité ; le rechargement peut prendre plus de 30 s. Avant une démonstration, définir la variable d'environnement `OLLAMA_KEEP_ALIVE=-1` puis redémarrer Ollama.

## Développement et tests

Python 3.11 ou plus récent est nécessaire.

```bash
python -m venv .venv                          # puis activer l'environnement
pip install -r backend/requirements-ci.txt pytest pytest-asyncio pytest-cov ruff==0.17.8 mypy
docker compose up -d                          # Qdrant et PostgreSQL de développement
python scripts/download_reranker.py
python scripts/index_chunks.py
uvicorn backend.app.main:app --reload --port 8000
cd frontend && npm ci && npm run dev
```

`pytest -v` n'a besoin d'aucun service externe. Pour une démo sans corpus ni LLM : `RETRIEVER_MODE=mock` et `LLM_PROVIDER=mock` dans `.env`.

Le corpus se régénère avec `python scripts/download_owasp_corpus.py` puis `python scripts/build_chunks.py`.

**Évaluation :** `python scripts/eval_retrieval.py --questions data/eval/questions_en.jsonl` (Recall@5, NDCG@5) et `python scripts/eval_ragas.py` (après `pip install -r scripts/requirements-eval.txt`). Résultats : `docs/fiche_evaluation_ia.md`.

## Kubernetes

```bash
docker build -f backend/Dockerfile.backend -t cyberguard-backend:latest .
docker build -f frontend/Dockerfile.frontend --build-arg NEXT_PUBLIC_API_URL= -t cyberguard-frontend:k8s frontend
cp k8s/secret.env.example k8s/secret.env      # puis changer le mot de passe
kubectl apply -k k8s/
kubectl -n cyberguard get pods,svc,ingress,hpa
```

Le cluster doit avoir un contrôleur Ingress NGINX et metrics-server (pour le HPA), et `cyberguard.local` doit pointer vers l'Ingress.

### Cluster local (Docker Desktop)

`k8s-local/` réutilise `k8s/` avec quelques différences : Ollama reste sur la machine pour utiliser le GPU, l'API a 1 à 2 réplicas et des limites de ressources plus hautes, le Cross-Encoder est gardé sur un volume persistant, et l'application répond sur `http://cyberguard.localhost`.

1. Activer Kubernetes dans Docker Desktop, puis construire les deux images et créer `k8s/secret.env` comme ci-dessus.
2. Installer les composants du cluster (une seule fois) :

```bash
kubectl config use-context docker-desktop
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.14.5/deploy/static/provider/cloud/deploy.yaml
kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/download/v0.7.2/components.yaml
kubectl -n kube-system patch deployment metrics-server --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
```

3. Arrêter la pile Docker Compose pour libérer la mémoire, puis déployer :

```bash
docker compose -f docker-compose.prod.yml stop
kubectl apply -k k8s-local/
kubectl -n cyberguard get pods -w
```

`--kubelet-insecure-tls` ne convient qu'à un cluster de développement. Pour tout retirer, données comprises : `kubectl delete -k k8s-local/`.

## Documentation de l'API

| Méthode | Endpoint | Description |
|---|---|---|
| GET | `/health` | État de l'API, de PostgreSQL, de Qdrant et du LLM (`healthy` ou `degraded`) |
| GET | `/health/ready` | 200 si l'API peut répondre, 503 sinon |
| POST | `/api/v1/chat/stream` | Réponse RAG en streaming SSE (`text/event-stream`) |
| POST | `/api/v1/chat/sync` | Réponse RAG complète, sans streaming |
| GET | `/api/v1/history?limit=10&offset=0&session_id=…` | Historique paginé des messages et de leurs citations |

**Corps des requêtes `POST`** (`QueryRequest`, tout champ inconnu est refusé) :

| Champ | Type | Contraintes |
|---|---|---|
| `prompt` | string | obligatoire, 3 à 500 caractères |
| `session_id` | string | optionnel, UUID généré si absent, 64 caractères max (`[A-Za-z0-9_-]`) |
| `top_k` | int | optionnel, 1 à 20, défaut 5 |
| `filters` | objet | optionnel, égalité sur les métadonnées, ex. `{"title": "Password Storage"}` |

**Format des événements SSE** : chaque événement est une ligne `data: {JSON}` suivie d'une ligne vide. Le champ `type` détermine le contenu.

| `type` | Champs | Rôle |
|---|---|---|
| `status` | `message` | Étape en cours (recherche, génération) |
| `sources` | `citations[]` | Passages retenus : `chunk_id`, `document_id`, `title`, `section`, `url`, `score`, `score_type`, `content_snippet` |
| `token` | `content` | Fragment de la réponse |
| `done` | `session_id`, `total_latency_ms`, `ttft_ms` | Fin du flux |
| `error` | `message` | Erreur survenue pendant le flux |

```text
data: {"type":"status","message":"Recherche hybride (dense + BM25) dans le corpus OWASP…"}

data: {"type":"sources","citations":[{"chunk_id":"Password_Storage_Cheat_Sheet-0003","document_id":"Password_Storage_Cheat_Sheet.md","title":"Password Storage","section":"Argon2id","url":"https://cheatsheetseries.owasp.org/…","score":0.9731,"score_type":"cross_encoder","content_snippet":"…"}]}

data: {"type":"token","content":"Utilisez "}

data: {"type":"done","session_id":"test-123","total_latency_ms":1728.38,"ttft_ms":81.63}
```

**Erreurs** : toutes au format `{"error": {"code": "…", "message": "…", "details": […]}}` (422 validation, 503 service indisponible, 500 erreur interne sans détail technique). Des requêtes prêtes à l'emploi sont dans `backend/api_tests.http`.

## Licence et attribution des données

Le corpus OWASP Cheat Sheet Series est annoncé sous **Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)**. CyberGuard AI conserve les documents sources séparément du code de l'application et doit préserver les attributions, les liens vers les sources, la référence à la licence et les indications de modification.

- Source : https://github.com/OWASP/CheatSheetSeries
- Site : https://cheatsheetseries.owasp.org/
- Licence : https://creativecommons.org/licenses/by-sa/4.0/

Cette indication concerne le corpus OWASP retenu. Les ressources tierces éventuellement incluses dans un document doivent être vérifiées séparément.

## Équipe et responsabilités

| Membre | Rôle | Responsabilités principales |
|---|---|---|
| Hela Kchouk | Lead Data & Frontend | Collecte du corpus, parsing, chunking, métadonnées, interface de chat, Docker Compose |
| Yassmine Nouira | Lead Backend, LLM & Évaluation | API FastAPI, intégration du LLM, citations et abstention, pipeline Ragas, tracing |
| Jihen Ben Rabouche | Lead RAG & Retrieval | Embeddings BGE-M3, indexation Qdrant et BM25, recherche hybride RRF, reranking, dépôt Git |

Encadrant : Haithem Ghazouani.

## Conventions de travail

- Une branche par fonctionnalité (`feat/...`), fusion dans `main` après relecture.
- Messages de commit au format Conventional Commits : `feat:`, `fix:`, `docs:`.
## API FastAPI & Streaming SSE (Séance 4)

- **Endpoints** : `GET /health`, `POST /api/v1/chat/sync`, `POST /api/v1/chat/stream` (`text/event-stream`), `GET /api/v1/history` (`limit`, `offset`, `session_id`)
- **Événements SSE** : `status` → `sources` → `token` → `done` (avec `total_latency_ms` et `ttft_ms`)
- **Erreurs** : validation Pydantic v2 (`422`) et erreurs internes normalisées (`500`) sans stack trace brute

## Frontend (Séance 5)
![Accueil](docs/screenshots/accueil.png)
![Streaming](docs/screenshots/streaming.png)
![Drawer des sources](docs/screenshots/source.png)