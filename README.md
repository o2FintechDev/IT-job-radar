# IT Job Radar

[![CI](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml)

Agent IA de veille des offres informatiques en France : ingestion, nettoyage,
catégorisation, extraction de compétences, analyse de CV et matching explicable.

**Statut : Étape 5a (profil maître, 5 offres du jour, suivi des candidatures).**

## Démarrage rapide

    cp .env.example .env
    make up
    curl http://localhost:8000/health
    curl http://localhost:8000/health/db

Au démarrage, le service `api` applique automatiquement les migrations
(`RUN_MIGRATIONS=1` dans `docker-compose.yml`).

Interface (offres du jour et profil) : http://localhost:8000/ · documentation de l'API : http://localhost:8000/docs

PostgreSQL est exposé sur `localhost:5433` (port 5432 dans le réseau Docker).

## Commandes

| Commande               | Rôle                                                         |
|------------------------|--------------------------------------------------------------|
| `make run`             | Lance l'API sur le PC (nécessaire pour `claude_code`)        |
| `make up` / `make down` | Démarre / arrête la stack                                   |
| `make logs`            | Suit les logs de l'API                                       |
| `make test`            | Lance pytest (base dédiée `jobradar_test`, recréée à chaque run) |
| `make lint`            | `ruff check` + vérification du formatage                     |
| `make format`          | Corrige le lint et reformate (venv local, `requirements-dev.txt`) |
| `make migrate`         | `alembic upgrade head`                                       |
| `make migration-check` | Vérifie que les modèles et les migrations sont synchronisés  |
| `make seed`            | Charge les offres fictives de `data/sample_jobs.json`        |
| `make sync-jobs`       | Collecte les offres de toutes les sources de `data/companies.yaml` |

Nouvelle migration après modification de `app/db/models.py` :

    alembic revision --autogenerate -m "description"   # venv local, base sur localhost:5433

(avec `POSTGRES_PORT=5433` et `POSTGRES_HOST=localhost` dans `.env`)

## Collecte des offres

    make seed                       # offres d'exemple, sans réseau
    make sync-jobs                  # toutes les sources de data/companies.yaml
    curl "http://localhost:8000/jobs?contract_type=CDI&region=Île-de-France"

Options de `python -m app.jobs.sync_jobs` : `--source scalian`, `--tag public`
(`gros_recruteur`, `croissance`, `leader`, `public`), `--days 30`, `--max 1000`, `--list`.

### Sources (`data/companies.yaml`)

Aucun compte ni clé d'API n'est nécessaire : uniquement des données publiques.

| Connecteur | Sources |
|---|---|
| Flux RSS Talentsoft | **Choisir le service public** (famille « Numérique » : État, collectivités territoriales, hôpitaux, y compris les offres d'emploi-territorial), groupe Crédit Agricole (portail du groupe, LCL, Crédit Agricole CIB, Amundi, Indosuez ; métiers IT et gestion de projet en France), Air France, EDF, Dassault Aviation, CEA, Arkéa, Geodis, MAIF, Matmut, MNT, Sanef |
| Open data (Licence Ouverte) | Groupe BPCE (filières Informatique et Digital) |
| SmartRecruiters | Scalian, Alten, Sopra Steria, Devoteam, Inetum, Talan, Wavestone, Meritis, CITECH, Sia, Everience, Septeo, Free, Sewan, Sogetrel, Ubisoft, Believe |
| Ashby | Mistral AI, Doctolib, Qonto, Alan, Back Market, Ledger |
| Greenhouse | Datadog, Mirakl, Dataiku |
| Lever | Contentsquare, Pigment, Swile, BlaBlaCar, Scaleway |
| Plan du site (`sitemap`) | Vinci, Sanofi, L'Oréal, Veolia, Decathlon, AXA France, Société Générale, Engie, Worldline, Servier |
| SAP SuccessFactors | Atos, Alstom, Arkema, Idemia, Ingenico, EssilorLuxottica, Eutelsat, OVHcloud |
| Phenom | Orange, Thales |
| Conseil et cabinets (`consulting_sites.py`) | Astek, Smile, Viveris, Synanto, PwC (sans le texte des offres), Michael Page, LHH |
| Opérateurs télécoms (`telecom_sites.py`) | Bouygues Telecom, SFR |
| Avature, Talentry, lecteurs dédiés | TotalEnergies, SNCF, Capgemini, Accenture, Schneider Electric |

Les sites sont lus en parallèle, chacun avec son propre délai entre deux appels, et leur
fichier robots.txt est respecté. La première collecte est longue ; ensuite, seules les
nouvelles offres sont lues (`skipped_offers` retient celles qui ont été écartées). Une offre
qui n'est plus dans la liste complète d'un site est fermée automatiquement.

Ajouter une entreprise : une entrée dans `data/companies.yaml` (l'identifiant `board`
figure dans l'adresse de sa page carrière, par exemple `jobs.lever.co/<board>`).

Non couverts : les sites qui refusent l'accès automatique (Cadremploi, Airbus, Air Liquide,
Safran, BNP Paribas, CGI, Néosoft, Valeo) et O2MAX, qui ne publie aucune offre. LinkedIn, Indeed, Welcome to
the Jungle et HelloWork ne sont pas collectés : ils interdisent ou bloquent la collecte
automatisée. Pour eux : alertes e-mail du site, puis bouton **Ajouter une offre**.

### Traitement de chaque offre

1. **filtrée** (`app/processing/categorize.py`) : seules les offres IT sont gardées, classées
   par famille (`developpement`, `data_ia`, `devops_cloud`, `infra_reseau`, `cybersecurite`,
   `support`, `gestion_projet_si`, `qa_test`) ;
2. **normalisée** (`app/processing/clean_jobs.py`) : HTML retiré, mentions (H/F) supprimées,
   contrat (CDI, CDD, Freelance, Stage, Alternance, Intérim, Fonction publique), expérience
   en années, télétravail (`full`, `hybrid`, `on_site`), région ;
3. **contrôlée** (`app/quality/checks.py`) : `valid`, `incomplete` ou `invalid`, anomalies
   dans `data_quality_issues` ;
4. **dédupliquée** (`app/processing/deduplicate.py`) : la même offre vue sur plusieurs sources
   pointe vers la première via `duplicate_of_id`.

Aucune donnée personnelle n'est stockée (noms et e-mails des recruteurs sont retirés).
`GET /jobs` masque par défaut les doublons et les offres invalides
(`include_duplicates=true`, `include_invalid=true` pour les voir).

## Profil maître (Étape 4)

Interface web : http://localhost:8000/ (HTML/JS servis par l'API, dossier `app/web/`).

1. **Import du CV** (PDF, Word `.docx` ou texte, 5 Mo max). Il est analysé **une seule
   fois** : son empreinte SHA-256 est conservée, un même fichier n'est pas réanalysé
   (sauf « Réanalyser »). Un nouveau CV conserve ce que tu as ajouté toi-même.
2. **Profil structuré** (`app/profile/schema.py`), stocké en JSON dans `candidates.profile` :
   identité et coordonnées, titre et accroche, expériences, formations, projets,
   certifications, compétences techniques (niveau, années, où elles ont servi),
   savoir-être, langues, bénévolat, centres d'intérêt, critères de recherche. Chaque
   élément indique sa source : CV, utilisateur ou suggestion confirmée. Tout reste
   modifiable dans le formulaire.
3. **Chatbot guidé** (`app/profile/assistant.py`, sans LLM) : il repère les champs vides
   et pose une question à la fois. Exemples :
   - « As-tu des certifications ? » Non : le profil affiche « Aucune certification ».
     Oui : formulaire, puis « en as-tu une autre ? ».
   - Une certification sans lien avec l'informatique ni les postes visés est **conservée
     mais marquée `relevant: false`** (non mise en avant dans les CV adaptés), avec la
     raison. L'utilisateur peut forcer le choix.
   - Compétences liées (`data/skills.yaml`) : « Tu as Python et Excel : as-tu aussi fait
     du VBA, de Power Query… ? ». Rien n'est ajouté sans confirmation ; les refus ne sont
     plus proposés.
4. **Chat libre** (Claude) : « j'ai aussi fait un stage chez X » ajoute l'expérience.
   Claude n'ajoute que ce que l'utilisateur affirme, sans rien supprimer.
5. **Progresser** (`app/profile/training.py`) : compare les compétences du profil à
   celles citées dans les offres collectées pour les postes visés, puis propose des
   formations et certifications (`data/training.yaml`, liens officiels, financement CPF).

### LLM : fournisseurs et bascule automatique

`LLM_PROVIDER` accepte une liste essayée dans l'ordre, par exemple `claude_code,mock`.
Si un fournisseur échoue (quota dépassé, crédits épuisés, service arrêté, réponse
invalide), le suivant prend le relais ; l'interface indique lequel a analysé le CV.

| Fournisseur | Coût | Remarques |
|-------------|------|-----------|
| `claude_code` | inclus dans l'abonnement Claude | `claude -p` sur le PC où tu es connecté à Claude Code (exécutable de l'extension VS Code accepté). Lancer l'API avec `run.cmd` (ou `make run`), pas dans Docker. Usage strictement personnel. PDF scannés non lus. |
| `ollama` | gratuit | Modèle local (https://ollama.com, puis `ollama pull qwen2.5:3b`). Le CV ne quitte pas le PC. Lent sur processeur ; PDF scannés non lus. |
| `mistral` | crédits requis | L'offre gratuite de Mistral n'inclut pas l'API (erreur 402) : ignoré sans `MISTRAL_API_KEY`, sauté en cas de 402/429. |
| `anthropic` | payant à l'usage | Claude (`claude-opus-5-5` par défaut) ; lit aussi les PDF scannés. |
| `mock` | gratuit | Hors ligne : coordonnées et compétences connues, pas de chat libre. À mettre en dernier. |

Les questions guidées et le formulaire fonctionnent sans LLM. Avec un fournisseur en
ligne, le CV est envoyé à ce service ; le profil reste dans la base PostgreSQL locale.

## Offres du jour (Étape 5a)

Onglet « Offres du jour » de l'interface, ou en ligne de commande :

    python -m app.jobs.daily_offers             # collecte puis sélection
    python -m app.jobs.daily_offers --no-sync   # sélection parmi les offres déjà en base

1. **Lecture de l'annonce** (`app/matching/requirements.py`) : expérience, contrat et région
   sont cherchés dans le texte quand la source ne les donne pas.
2. **Élimination** : contrat refusé, lieu refusé, entreprise exclue, autre métier, ou plus de
   2,5 ans d'expérience manquants. Une information absente n'élimine jamais l'offre : elle
   apparaît dans « À vérifier ».
3. **Note sur 100** (`app/matching/scorer.py`), sans LLM : compétences 40, métier 25,
   expérience 15 (stages compris), lieu 15, contrat 5.
4. **Sélection** (`app/matching/selection.py`) : 5 offres par jour au plus, note minimum 60,
   2 par entreprise, jamais deux fois la même, liens fermés écartés. Réglages :
   `DAILY_OFFERS`, `DAILY_MIN_SCORE`, `DAILY_MAX_PER_COMPANY`.
5. **Réponse** : « Ça m'intéresse », « J'ai postulé » ou « Pas pour moi » avec une raison
   (`job_matches.status`). Les offres des jours précédents restent consultables.
6. **Erreur** : si le lien ne mène pas à l'offre, ce bouton la retire définitivement et la
   remplace par la suivante. Un second clic, dans « Autres offres », annule le signalement.

Les intitulés équivalents (« Data Analyst » = « analyste BI »...) sont dans `data/roles.yaml`.

Le site de BPCE répond toujours que la page existe : une offre retirée y est repérée à son
absence de leur liste publique, à la collecte suivante.

## Ajouter une offre vue ailleurs

Bouton **Ajouter une offre** de l'onglet « Offres du jour » : donne le lien, le texte de
l'annonce ou les deux. Les informations sont remplies automatiquement, tu les vérifies, puis
l'offre est notée selon ton profil. Si la candidature est déjà envoyée, indique sa date : l'offre
va directement dans **Candidatures**.

| Ce que tu donnes | Ce qui se passe |
|---|---|
| Lien d'un site carrière au format standard (schema.org/JobPosting) | Tout est lu dans la page, sans IA |
| Lien d'un autre site lisible | L'IA remplit les champs à partir du texte de la page |
| Lien LinkedIn, Indeed, Welcome to the Jungle, HelloWork, Glassdoor, Cadremploi | Le site n'est jamais appelé : colle aussi le texte |
| Texte collé | L'IA remplit les champs (sans IA : intitulé et contrat seulement) |

- Une offre ajoutée ne compte pas dans les 5 du jour. Incompatible avec tes critères, elle est
  quand même notée, avec la raison dans « À vérifier ».
- Ajouter de nouveau le même lien corrige l'offre précédente.
- Le fichier robots.txt des sites est respecté et les adresses du réseau local sont refusées.
- API : `POST /offers/draft` (lecture) puis `POST /offers` (enregistrement).

## Candidatures et analyse

« J'ai postulé » copie l'offre (texte de l'annonce, note, compétences) dans la table
`applications` : le suivi reste complet même si l'annonce disparaît. L'offre n'est plus
proposée et passe dans l'onglet **Candidatures**, trié de la plus ancienne à la plus récente.

- **Suivi** (`app/applications/service.py`) : étape, date de candidature, date de la première
  réponse, date d'entretien, notes. Changer d'étape remplit la date du jour si elle manque.
  « Retirer » annule une erreur : l'offre redevient « Ça m'intéresse ».
- **À relancer** : sans réponse depuis `FOLLOW_UP_DAYS` jours (10 par défaut).
- **Analyse** (`app/applications/analytics.py`) : nombre de candidatures, taux et délai de
  réponse, entretiens, note moyenne globale et par critère, répartition par semaine, étape,
  métier, entreprise, région et contrat, compétences manquantes ou demandées.

## Modèle de données

`candidates`, `candidate_skills`, `jobs`, `job_skills`, `job_matches`, `applications`, `agent_runs`,
`data_quality_issues` (voir `app/db/models.py` et `alembic/versions/`).

## Backlog Jira (optionnel)

Le backlog est décrit dans `tools/backlog.yaml`. Les scripts lisent les variables
d'environnement `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` et `JIRA_PROJECT_KEY`
(défaut `ITJR`), et nécessitent `pip install -r requirements-dev.txt`.

    python tools/jira_seed.py --dry-run   # plan, sans contacter Jira
    python tools/jira_seed.py             # crée les tickets manquants (idempotent)
    python tools/jira_export.py           # exporte les tickets vers tools/jira_export.yaml

`tools/.jira_state.json` mémorise la correspondance backlog → clés Jira : il est
versionné pour que le seed reste idempotent.

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, PostgreSQL 16, Docker Compose.
