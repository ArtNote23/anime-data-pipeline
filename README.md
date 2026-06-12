# Script IoT — Pipeline Anime Data

Scripts Python pour alimenter un pipeline de données anime :
- Import du catalogue Kaggle → PostgreSQL
- Génération de fichiers de ventes simulées (JSON + XML) → Node-RED → MongoDB

## Architecture

```
Kaggle CSV ──► PostgreSQL (Podman/WSL)
                     │
                     ▼
             Node-RED (port 1881)
             ├── import catalogue → MongoDB Bastion
             └── ventes JSON/XML → MongoDB Bastion

generate-ventes.py ──► data/staging/
                              │
                              ▼
                       Node-RED staging → MongoDB
```

## Prérequis

- Python 3.10+
- Podman + WSL (PostgreSQL exposé sur le port 5433)
- Node-RED lancé sur `http://localhost:1881`
- Kaggle CLI (`pip install kaggle`) + credentials dans `~/.kaggle/`

```bash
pip install -r requirements.txt
```

## Configuration

Copier `.env.example` en `.env` et renseigner les valeurs :

```bash
cp .env.example .env
```

```env
POSTGRES_USER=admin
POSTGRES_PASSWORD=your_password_here
POSTGRES_DB=anime_source
```

## Scripts

### `import-kaggle.py` — Import catalogue Kaggle → PostgreSQL

```bash
# Téléchargement automatique via Kaggle API
python import-kaggle.py

# Depuis un fichier CSV local
python import-kaggle.py --csv ./data/anime.csv

# Options avancées
python import-kaggle.py --csv ./data/anime.csv --host localhost --port 5433
```

| Option | Défaut | Description |
|---|---|---|
| `--csv` | *(auto)* | Chemin vers le CSV (sinon téléchargé via Kaggle) |
| `--host` | `localhost` | Hôte PostgreSQL |
| `--port` | `5433` | Port PostgreSQL |
| `--user` | `$POSTGRES_USER` | Utilisateur |
| `--password` | `$POSTGRES_PASSWORD` | Mot de passe |
| `--db` | `$POSTGRES_DB` | Base de données |
| `--skip-antivirus` | *(non)* | Ignorer le scan antivirus |

Le script effectue un scan antivirus (extension, taille, signatures, ClamAV si disponible) avant tout import.

---

### `generate-ventes.py` — Génération de ventes simulées

Génère deux fichiers :
- `ventes_ameriques_<année>.json` — régions USA, Canada, Mexique, Brésil, Argentine, Chili
- `ventes_eurasie_<année>.xml` — régions France, Allemagne, Japon, Corée du Sud, etc.

```bash
# Année courante, 500 ventes par fichier
python generate-ventes.py

# Année spécifique
python generate-ventes.py --annee 2023

# 1000 ventes, résultats reproductibles
python generate-ventes.py --annee 2024 --nb 1000 --seed 42

# Sans copie automatique dans Node-RED
python generate-ventes.py --no-copy
```

| Option | Défaut | Description |
|---|---|---|
| `--annee` | année courante | Année fiscale des ventes |
| `--nb` | `500` | Nombre de ventes par fichier |
| `--seed` | *(aléatoire)* | Seed pour résultats reproductibles |
| `--ca-min` | `15000` | CA minimum par vente (USD) |
| `--ca-max` | `5000000` | CA maximum par vente (USD) |
| `--no-copy` | *(non)* | Ne pas copier dans le conteneur Node-RED |

Les fichiers sont déposés dans `./data/staging/` et copiés automatiquement dans le conteneur Node-RED via `podman cp`.

## Lancer le pipeline complet

```bash
# 1. Importer le catalogue anime dans PostgreSQL
python import-kaggle.py

# 2. Générer les fichiers de ventes et les pousser vers Node-RED
python generate-ventes.py --annee 2024 --nb 500

# 3. Déclencher les flows Node-RED
#    → http://localhost:1881
```
