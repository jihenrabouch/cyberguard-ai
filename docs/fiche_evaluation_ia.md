# Fiche d'Évaluation MLOps & Benchmark RAG — Séance 3
## Mesure Quantitative de la Qualité du Retrieval & de la Génération

---

### 1. Fiche d'Identité de l'Évaluation

- **Nom du Projet :** CyberGuard AI — assistant de cybersécurité RAG avancé sur le corpus OWASP Cheat Sheet Series (20 guides, 1167 chunks)
- **Membres de l'Équipe :** Yassmine, Jihen, Hela
- **Modèle d'Embeddings (Bi-Encoder) :** `all-MiniLM-L6-v2` (vecteurs de dimension 384, collection Qdrant `rag_enterprise_docs`)
- **Modèle de Reranking (Cross-Encoder) :** `BAAI/bge-reranker-base`
- **LLM Évaluateur (Judge) :** `Gemini` via Google AI Studio (offre gratuite) : `gemini-3.5-flash` pour Faithfulness et Context Recall ; `gemini-3.5-flash-lite` pour la génération des réponses et pour Answer Relevance 

---

### 2. Tableau Comparatif : Impact du Reranker sur le Retrieval

*Sélectionner une question test complexe avec entité rare ou mot-clé précis.*

**Question de Test :** « What is a nonce in a Content Security Policy? »

| Rang | Document / Chunk ID (Recherche Dense Seule) | Score Cosine | Document / Chunk ID (Après Reranker Cross-Encoder) | Score Cross-Encoder |
| :-: | :--- | :-: | :--- | :-: |
| **1** | HTTP_Headers_Cheat_Sheet#22 | 0.591 | Content_Security_Policy_Cheat_Sheet#18 | 0.996 |
| **2** | Content_Security_Policy_Cheat_Sheet#18 | 0.551 | HTTP_Headers_Cheat_Sheet#22 | 0.735 |
| **3** | Content_Security_Policy_Cheat_Sheet#17 | 0.548 | Content_Security_Policy_Cheat_Sheet#20 | 0.369 |
| **4** | Content_Security_Policy_Cheat_Sheet#35 | 0.524 | Content_Security_Policy_Cheat_Sheet#17 | 0.299 |
| **5** | HTTP_Headers_Cheat_Sheet#23 | 0.516 | Content_Security_Policy_Cheat_Sheet#19 | 0.192 |

**Étape intermédiaire (fusion RRF, k = 60, avant le reranker) :** CSP#18 (0.0323) → CSP#35 (0.0320) → CSP#17 (0.0317) → CSP#12 (0.0303) → HTTP_Headers#22 (0.0301).
**BM25 seul (top 5) :** CSP#35 (20.72) → CSP#18 (19.52) → CSP#17 (17.93) → CSP#20 (16.81) → CSP#12 (16.70).

**Analyse qualitative :**
En recherche dense seule, le chunk classé premier (`HTTP_Headers_Cheat_Sheet#22`) est une introduction générale à la CSP (rôle de la politique, attaques atténuées) : il traite du même sujet, mais ne définit pas le nonce. Le chunk qui répond réellement à la question (`Content_Security_Policy_Cheat_Sheet#18`, qui définit les nonces comme des valeurs aléatoires à usage unique générées pour chaque réponse HTTP) n'arrive qu'en 2e position (cosinus 0.551).

La correction du rang 1 vient d'abord de la **fusion hybride RRF** : `CSP#18` est classé 2e à la fois par la voie dense et par la voie BM25, alors que `HTTP_Headers#22` n'est bon qu'en dense et n'apparaît pas dans le top 5 BM25. Le RRF récompense ce consensus et place `CSP#18` en tête. Le **Cross-Encoder** confirme ce classement avec un score de 0.996, écarte du top 5 final le chunk `CSP#35` (2e après RRF) et replace `HTTP_Headers#22` en 2e position (0.735), ce qui est cohérent avec son contenu (introduction pertinente à la CSP). Le Cross-Encoder n'a donc pas changé le rang 1 à lui seul sur ce cas : il l'a validé et a affiné la suite du classement.

*Limite : ce cas a été retenu parmi 5 questions de test en anglais (`data/eval/questions_en.jsonl`). Sur ces 5 questions, le bon guide était en rang 1 dès la recherche dense pour 4 d'entre elles ; ce cas est le seul où le rang 1 a changé.*

---

### 3. Métriques d'Évaluation Ragas (Golden Dataset Benchmark)

| ID Question | Question Posée | Faithfulness (Fidélité) $\ge 0.85$ | Answer Relevance $\ge 0.80$ | Context Recall $\ge 0.80$ | Latence E2E (ms) |
| :-: | :--- | :---: | :---: | :---: | :---: |
| **Q1** (g01) | How should passwords be stored securely? | 1.00 | 0.90 | 0.33 | 7788 |
| **Q2** (g07) | What is a nonce in a Content Security Policy? | 1.00 | **0.78** (sous le seuil) | 1.00 | 5798 |
| **Q3** (g09) | How do I protect against SSRF using an allow-list? | 1.00 | 1.00 | non mesuré | 7296 |
| **Q4** | — | non évalué | non évalué | non évalué | — |
| **Q5** | — | non évalué | non évalué | non évalué | — |
| **MOYENNE** | **Score Global du Moteur** | **1.00 / 1.00** (3 questions) | **0.89 / 1.00** (3 questions) | **0.67 / 1.00** (2 questions) | **6960 ms** (3 questions) |

**Conditions de mesure et limites (à lire avant d'interpréter) :**
- Seules **3 questions sur les 14 du golden dataset** ont été évaluées (`data/benchmark_golden.json`, 14 triplets dans le corpus + 3 hors corpus), à cause des quotas du plan gratuit Gemini : limite de 20 requêtes par jour et par modèle, et 5 à 15 requêtes par minute selon le modèle. Les scores sont donc indicatifs, pas statistiquement significatifs.
- **Deux séries de mesures :** *Faithfulness* et *Context Recall* proviennent d'une première série (juge `gemini-3.5-flash`, ancienne version du prompt système en français). *Answer Relevance* et les latences E2E proviennent d'une seconde série, avec la version finale du prompt (en anglais) et le juge `gemini-3.5-flash-lite`, `strictness = 1` (une seule question générée par réponse au lieu de trois, donc un score plus bruité). Les deux séries n'ont pas pu être réalisées avec le même modèle à cause des quotas.
- **Answer Relevance de Q2 = 0.78**, sous le seuil de 0.80 ; la moyenne (0.89) est conforme. L'écart n'a pas été analysé ; avec 3 questions et un juge « lite », il ne suffit pas à conclure à un défaut du système.
- **Context Recall de Q3 non mesuré** : appel du juge rejeté par le quota (429). La moyenne de 0.67 porte sur 2 questions seulement et reste **sous le seuil de 0.80**.
- Les scores de *Faithfulness* et de *Context Recall* ont été obtenus avec une **première version du prompt système rédigée en français** (les réponses étaient générées en français pour des questions en anglais). Le prompt a été corrigé ensuite (voir section 5) ; ces deux métriques restent à refaire avec la version finale.
- Latence E2E = retrieval complet (encodage, dense, BM25, RRF, reranking) + durée totale de génération Gemini, avec 20 candidats transmis au reranker ; valeurs de la seconde série. Elles varient d'une exécution à l'autre (les mêmes questions ont donné 8190, 3929 et 7483 ms lors de la première série).

---

### 4. Décomposition Budgétaire de la Latence

| Étape Technique du Pipeline RAG | Latence Mesurée (ms) | Seuil de Tolérance SLA (ms) | Statut |
| :--- | :---: | :---: | :---: |
| 1. Encodage de la requête (Bi-Encoder) | ≈ 12 ms (médiane de 12 mesures ; max. 30 ms) | $< 30$ ms | [x] Validé [ ] Hors SLA |
| 2. Recherche Dense Qdrant (HNSW Top-20) | ≈ 8 ms (médiane de 12 mesures ; max. 30 ms) | $< 40$ ms | [x] Validé [ ] Hors SLA |
| 3. Recherche Sparse BM25 (Top-20) | ≈ 2 ms (1 à 3 ms) | $< 15$ ms | [x] Validé [ ] Hors SLA |
| 4. Fusion par Rangs RRF | < 0,1 ms | $< 5$ ms | [x] Validé [ ] Hors SLA |
| 5. Reranking Cross-Encoder (Top-5) | 3237 ms avec 20 candidats ; 1124 ms avec 10 ; 584 ms avec 5 (médianes de 5 mesures, CPU) | $< 150$ ms | [ ] Validé [x] Hors SLA |
| 6. Time-to-First-Token (TTFT) LLM | ≈ 1040 ms (médiane de 10 mesures : 554 à 2670 ms, offre gratuite Gemini) | $< 600$ ms | [ ] Validé [x] Hors SLA |
| **LATENCE TOTALE AVANT AFFICHAGE** | 3956 ms (une mesure complète, 20 candidats : retrieval 2743 ms + TTFT 1214 ms) | **$< 1 000$ ms** | [ ] CONFORME — **non conforme** |

*Mesures effectuées sur CPU (PyTorch version `+cpu`) : le Cross-Encoder est le principal poste de latence, et le GPU n'est pas utilisé. Les valeurs varient d'une exécution à l'autre (le reranking à 20 candidats a été mesuré entre 2,7 s et 6,5 s selon la charge de la machine).*

---

### 5. Analyse des Échecs & Décisions MLOps

1. **Cas d'hallucination détecté (si Faithfulness $< 0.85$) :**
   Aucune hallucination détectée sur l'échantillon évalué : Faithfulness = 1.00 sur les 3 questions mesurées (g01, g07, g09). Cet échantillon est trop petit pour conclure à l'absence générale d'hallucinations.

   Deux défauts réels ont en revanche été observés et corrigés ou documentés :
   - **Réponse dans la mauvaise langue :** pour la question « Why use a salt for passwords? » (en anglais), le modèle répondait en français alors que le corpus est en anglais. Cause : le prompt système et le gabarit étaient rédigés en français. **Modification apportée :** prompt système réécrit en anglais, avec une règle explicite (« réponds dans la langue de la question »), la consigne de ne s'appuyer que sur le contexte, de citer les extraits `[1]`, `[2]`, et une phrase d'abstention fixe quand le contexte ne contient pas la réponse. Avec cette version, *Answer Relevance* a été mesurée (moyenne 0.89 sur 3 questions) ; *Faithfulness* et *Context Recall* n'ont pas encore été refaites.
   - **Context Recall faible sur Q1 (0.33) :** seul un tiers de la réponse de référence est couvert par les 5 chunks récupérés. Il s'agit d'un manque de couverture du contexte, et non d'une hallucination. La cause n'a pas été tranchée : retrieval incomplet ou réponse de référence plus détaillée qu'un chunk unique. *À vérifier lors de la validation humaine du golden dataset.*

2. **Décision d'architecture prise :**
   - **Réduction du nombre de candidats transmis au Cross-Encoder de 20 à 10** *(décision proposée, à confirmer par l'équipe)* : la latence médiane du reranking passe de 3237 ms à 1124 ms (mesure sur une question), tandis que le bon guide reste classé en rang 1 sur 5 questions de test pour 20, 10 et 5 candidats. L'option à 5 candidats (584 ms) a été écartée par prudence : le reranker ne ferait plus que réordonner la liste fusionnée sans pouvoir la filtrer, et l'échantillon de 5 questions est trop petit pour la valider. Le SLA de 150 ms n'est tenu dans aucune configuration ; pistes non testées : exécution sur GPU, modèle de reranking plus léger, troncature des chunks.
   - **Retrieval en langue anglaise :** les questions en français sur le corpus anglais échouent (le bon guide n'apparaît pas dans les candidats : cosinus de 0.13 à 0.34, scores du Cross-Encoder proches de 0, et le BM25 ne peut pas associer « mots de passe » à « password »). Le jeu de test d'évaluation est donc en anglais. Pistes non testées : traduction de la requête avant la recherche, ou modèle d'embedding multilingue (`BAAI/bge-m3`, qui demande de refaire l'ingestion).
   - **Fusion et BM25 :** le BM25 est reconstruit à partir des mêmes points que Qdrant (chunk identifié par `doc_id#chunk_index`), et la fusion RRF utilise l'identifiant du chunk pour éviter les doublons.
   - **Contraintes du juge :** le plan gratuit de Gemini limite le débit (5 à 15 requêtes par minute selon le modèle, 20 requêtes par jour et par modèle) ; un limiteur de débit a été ajouté au script d'évaluation et le nombre de questions évaluées par session est volontairement réduit.