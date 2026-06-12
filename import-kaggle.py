"""
Script : Import du CSV Kaggle vers PostgreSQL source (local WSL).

Usage :
    python import_kaggle.py                            # télécharge via kaggle API
    python import_kaggle.py --csv ./data/anime.csv     # chemin explicite
    python import_kaggle.py --csv ./data/anime.csv --host localhost --port 5433

PostgreSQL tourne dans Podman sur WSL (port 5433 exposé sur Windows).
Node-RED lira ensuite cette base pour pousser dans MongoDB Bastion.
"""
import argparse
import sys
import os
import hashlib
import subprocess
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

# ============================================================
# SIGNATURES ANTIVIRUS (heuristiques simples)
# ============================================================
SIGNATURES_MALVEILLANTES = [
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR",  # EICAR test
    b"eval(base64_decode",
    b"exec(base64_decode",
    b"shell_exec",
    b"/bin/bash -i",
    b"nc -e /bin/sh",
    b"rm -rf /",
    b"dd if=/dev/zero",
    b"mkfs.",
    b":(){:|:&};:",  # fork bomb
]

EXTENSIONS_DANGEREUSES = {
    ".exe", ".bat", ".cmd", ".sh", ".ps1", ".vbs",
    ".js", ".jar", ".dll", ".so", ".py", ".rb",
    ".php", ".pl", ".com", ".scr", ".pif"
}

EXTENSIONS_ATTENDUES = {".csv", ".zip", ".gz"}

def calculer_hash(filepath):
    """Calcule SHA256 du fichier."""
    sha256 = hashlib.sha256()
    with open(filepath, "rb") as f:
        for bloc in iter(lambda: f.read(8192), b""):
            sha256.update(bloc)
    return sha256.hexdigest()

def scan_antivirus(filepath):
    """
    Scan antivirus en deux passes :
    1. Vérification extension et taille
    2. Analyse du contenu (signatures malveillantes)
    3. ClamAV si disponible
    """
    path = Path(filepath)
    print(f"\n🛡️  Scan antivirus : {path.name}")
    print(f"   {'─'*50}")

    alertes = []
    ok = True

    # ── Vérification extension ──────────────────────────────
    ext = path.suffix.lower()
    if ext in EXTENSIONS_DANGEREUSES:
        alertes.append(f"❌ Extension dangereuse : {ext}")
        ok = False
    elif ext not in EXTENSIONS_ATTENDUES:
        alertes.append(f"⚠️  Extension inattendue : {ext} (attendu : .csv, .zip, .gz)")
    else:
        print(f"   ✅ Extension OK : {ext}")

    # ── Vérification taille ─────────────────────────────────
    taille_mb = path.stat().st_size / 1024**2
    print(f"   ✅ Taille : {taille_mb:.2f} Mo")
    if taille_mb > 500:
        alertes.append(f"⚠️  Fichier très volumineux ({taille_mb:.1f} Mo) — vérifier le contenu")
    if taille_mb == 0:
        alertes.append("❌ Fichier vide")
        ok = False

    # ── Hash SHA256 ─────────────────────────────────────────
    hash_sha256 = calculer_hash(filepath)
    print(f"   ✅ SHA256 : {hash_sha256}")

    # ── Scan signatures malveillantes ───────────────────────
    print(f"   🔍 Scan signatures malveillantes...")
    with open(filepath, "rb") as f:
        contenu = f.read(1024 * 1024)  # Lire les premiers 1 Mo

    signatures_trouvees = []
    for sig in SIGNATURES_MALVEILLANTES:
        if sig in contenu:
            signatures_trouvees.append(sig.decode("utf-8", errors="replace")[:40])

    if signatures_trouvees:
        for sig in signatures_trouvees:
            alertes.append(f"❌ Signature malveillante détectée : {sig}...")
        ok = False
    else:
        print(f"   ✅ Aucune signature malveillante détectée")

    # ── Vérification que c'est bien du CSV ──────────────────
    if ext == ".csv":
        print(f"   🔍 Vérification structure CSV...")
        try:
            with open(filepath, "r", encoding="utf-8", errors="replace") as f:
                premiere_ligne = f.readline().strip()
            if "," in premiere_ligne or ";" in premiere_ligne:
                print(f"   ✅ Structure CSV valide : {premiere_ligne[:80]}")
            else:
                alertes.append(f"⚠️  Première ligne suspecte (pas de virgule/point-virgule)")
        except Exception as e:
            alertes.append(f"⚠️  Impossible de lire comme texte : {e}")

    # ── ClamAV (si disponible) ──────────────────────────────
    clamav_dispo = subprocess.run(
        ["which", "clamscan"], capture_output=True
    ).returncode == 0

    if clamav_dispo:
        print(f"   🔍 ClamAV détecté — scan en cours...")
        result = subprocess.run(
            ["clamscan", "--no-summary", str(filepath)],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            print(f"   ✅ ClamAV : PROPRE")
        elif result.returncode == 1:
            alertes.append(f"❌ ClamAV : VIRUS DÉTECTÉ — {result.stdout.strip()}")
            ok = False
        else:
            print(f"   ⚠️  ClamAV : erreur scan ({result.stderr.strip()[:80]})")
    else:
        print(f"   ℹ️  ClamAV non installé (optionnel)")
        print(f"       → sudo apt install clamav && sudo freshclam")

    # ── Résultat final ──────────────────────────────────────
    print(f"   {'─'*50}")
    if alertes:
        print(f"   ⚠️  Alertes ({len(alertes)}) :")
        for a in alertes:
            print(f"      {a}")

    if not ok:
        print(f"   ❌ SCAN ÉCHOUÉ — fichier potentiellement dangereux")
        print(f"   SHA256 : {hash_sha256}")
        sys.exit(1)
    elif alertes:
        print(f"   ⚠️  Scan terminé avec avertissements")
    else:
        print(f"   ✅ Scan OK — fichier sûr")

    print(f"   {'─'*50}")
    return hash_sha256


# ============================================================
# TÉLÉCHARGEMENT KAGGLE
# ============================================================
def telecharger_kaggle(output_dir="./data"):
    """
    Télécharge le dataset via l'API Kaggle.
    Nécessite : pip install kaggle + ~/.kaggle/kaggle.json OU ~/.kaggle/access_token
    """
    print(f"\n📥 Téléchargement via Kaggle API...")

    # Vérifier que kaggle est installé
    result = subprocess.run(["which", "kaggle"], capture_output=True)
    if result.returncode != 0:
        print("   ❌ kaggle CLI non installé")
        print("      → pip install kaggle")
        print("      → Placer kaggle.json ou access_token dans ~/.kaggle/")
        sys.exit(1)

    # Vérifier les credentials (kaggle.json OU access_token)
    kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
    access_token = Path.home() / ".kaggle" / "access_token"

    if kaggle_json.exists():
        print("   ✅ Credentials trouvés : ~/.kaggle/kaggle.json")
    elif access_token.exists() and access_token.stat().st_size > 0:
        print("   ✅ Credentials trouvés : ~/.kaggle/access_token")
    else:
        print("   ❌ Aucun credentials Kaggle trouvé")
        print("      Attendu : ~/.kaggle/kaggle.json  OU  ~/.kaggle/access_token")
        print("      → Télécharger depuis https://www.kaggle.com/settings")
        print("      → Account → API → Create New Token")
        sys.exit(1)

    Path(output_dir).mkdir(parents=True, exist_ok=True)

    print("   Kernel : hasibalmuzdadid/anime-ratings-analysis-recommender-system")
    result = subprocess.run(
        [
            "kaggle", "kernels", "pull",
            "hasibalmuzdadid/anime-ratings-analysis-recommender-system",
            "--path", output_dir
        ],
        capture_output=True, text=True
    )

    if result.returncode != 0:
        print(f"   ❌ Erreur téléchargement : {result.stderr[:300]}")
        sys.exit(1)

    print(f"   ✅ Téléchargement OK dans {output_dir}/")

    # Trouver le CSV téléchargé
    data_dir = Path(output_dir)
    csv_files = list(data_dir.glob("*.csv"))

    if not csv_files:
        # Chercher dans les sous-dossiers
        csv_files = list(data_dir.rglob("anime*.csv"))

    if not csv_files:
        print(f"   ⚠️  Aucun CSV trouvé dans {output_dir}/")
        print(f"   Fichiers présents : {list(data_dir.iterdir())}")
        # Essayer de trouver le fichier input du kernel
        result2 = subprocess.run(
            [
                "kaggle", "datasets", "download",
                "CooperUnion/anime-recommendations-database",
                "--path", output_dir, "--unzip"
            ],
            capture_output=True, text=True
        )
        csv_files = list(data_dir.glob("anime.csv"))

    if csv_files:
        csv_path = csv_files[0]
        print(f"   ✅ CSV trouvé : {csv_path}")
        return str(csv_path)
    else:
        print(f"   ❌ CSV introuvable après téléchargement")
        print(f"      Essaie manuellement :")
        print(f"      kaggle kernels pull hasibalmuzdadid/anime-ratings-analysis-recommender-system --path {output_dir}")
        sys.exit(1)


# ============================================================
# ARGUMENTS
# ============================================================
def parse_args():
    parser = argparse.ArgumentParser(
        description="Importe le CSV Kaggle Anime dans PostgreSQL source (WSL/Podman)"
    )
    parser.add_argument(
        "--csv",
        type=str,
        default=None,
        help="Chemin vers le fichier anime.csv (si absent : téléchargement automatique via Kaggle API)"
    )
    parser.add_argument(
        "--kaggle-dir",
        type=str,
        default="./data",
        help="Dossier de téléchargement Kaggle (défaut : ./data)"
    )
    parser.add_argument(
        "--host",
        type=str,
        default=os.environ.get("POSTGRES_HOST", "localhost"),
        help="Hôte PostgreSQL (défaut : $POSTGRES_HOST ou 'localhost')"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("POSTGRES_PORT", "5433")),
        help="Port PostgreSQL (défaut : $POSTGRES_PORT ou 5433)"
    )
    parser.add_argument(
        "--user",
        type=str,
        default=os.environ.get("POSTGRES_USER", "admin"),
        help="Utilisateur PostgreSQL (défaut : $POSTGRES_USER ou 'admin')"
    )
    parser.add_argument(
        "--password",
        type=str,
        default=os.environ.get("POSTGRES_PASSWORD", ""),
        help="Mot de passe PostgreSQL (défaut : $POSTGRES_PASSWORD)"
    )
    parser.add_argument(
        "--db",
        type=str,
        default=os.environ.get("POSTGRES_DB", "anime_source"),
        help="Nom de la base (défaut : $POSTGRES_DB ou 'anime_source')"
    )
    parser.add_argument(
        "--skip-antivirus",
        action="store_true",
        help="Ignorer le scan antivirus (déconseillé)"
    )
    return parser.parse_args()


# ============================================================
# TEST CONNEXION
# ============================================================
def tester_connexion(uri):
    print(f"\n🔌 Test de connexion PostgreSQL...")
    try:
        engine = create_engine(uri, connect_args={"connect_timeout": 10})
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version()")).scalar()
        print(f"   ✅ Connecté : {version.split(',')[0]}")
        return engine
    except OperationalError as e:
        print(f"   ❌ Connexion échouée : {str(e)[:200]}")
        print(f"\n   💡 Vérifications :")
        print(f"      1. Podman tourne ? → podman ps")
        print(f"      2. Pod démarré ?   → podman kube play k8s.yml")
        print(f"      3. Port correct ?  → par défaut 5433 (Podman expose 5433→5432)")
        sys.exit(1)


# ============================================================
# LECTURE CSV
# ============================================================
def lire_csv(csv_path):
    path = Path(csv_path)
    print(f"\n📂 Lecture du CSV : {path}")

    if not path.exists():
        print(f"   ❌ Fichier introuvable : {path}")
        sys.exit(1)

    df = pd.read_csv(path)
    print(f"   {len(df):,} lignes chargées")
    print(f"   Colonnes : {list(df.columns)}")

    # Nettoyage des noms de colonnes
    df.columns = [
        c.lower().strip().replace(" ", "_").replace("-", "_")
        for c in df.columns
    ]

    # Nettoyage des types
    if "episodes" in df.columns:
        df["episodes"] = pd.to_numeric(df["episodes"], errors="coerce").astype("Int64")
    if "anime_id" in df.columns:
        df["anime_id"] = pd.to_numeric(df["anime_id"], errors="coerce").astype("Int64")
    if "rating" in df.columns:
        df["rating"] = pd.to_numeric(df["rating"], errors="coerce")
    if "members" in df.columns:
        df["members"] = pd.to_numeric(df["members"], errors="coerce").astype("Int64")

    print(f"   Mémoire : {df.memory_usage(deep=True).sum() / 1024**2:.1f} Mo")
    print(f"   Colonnes après nettoyage : {list(df.columns)}")
    return df


# ============================================================
# IMPORT DANS POSTGRESQL
# ============================================================
def importer(df, engine):
    print(f"\n📤 Import dans PostgreSQL (table : anime_catalog)...")
    print(f"   (Insertion par batch de 500 lignes)")

    df.to_sql(
        "anime_catalog",
        engine,
        if_exists="replace",
        index=False,
        chunksize=500,
        method="multi"
    )

    with engine.connect() as conn:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS idx_anime_id ON anime_catalog(anime_id)"
        ))
        conn.commit()

    with engine.connect() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM anime_catalog")).scalar()

    print(f"   ✅ {count:,} lignes importées dans anime_catalog")
    print(f"   ✅ Index créé sur anime_id")

    # ── Normalisation : table de référence anime_type_ref ───
    print(f"\n📤 Normalisation : table anime_type_ref...")

    with engine.connect() as conn:
        # Recréer la table de référence (idempotent)
        conn.execute(text("DROP TABLE IF EXISTS anime_type_ref CASCADE"))
        conn.execute(text("""
            CREATE TABLE anime_type_ref (
                type_id SERIAL PRIMARY KEY,
                type_name VARCHAR(50) UNIQUE NOT NULL
            )
        """))

        # Peupler avec les valeurs distinctes de anime_catalog.type
        conn.execute(text("""
            INSERT INTO anime_type_ref (type_name)
            SELECT DISTINCT type
            FROM anime_catalog
            WHERE type IS NOT NULL
            ON CONFLICT DO NOTHING
        """))

        # Ajouter la colonne FK dans anime_catalog
        conn.execute(text(
            "ALTER TABLE anime_catalog ADD COLUMN IF NOT EXISTS type_id INTEGER"
        ))
        conn.execute(text("""
            ALTER TABLE anime_catalog
            ADD CONSTRAINT anime_catalog_type_id_fkey
            FOREIGN KEY (type_id) REFERENCES anime_type_ref(type_id)
        """))

        # Mettre à jour la FK
        conn.execute(text("""
            UPDATE anime_catalog a
            SET type_id = r.type_id
            FROM anime_type_ref r
            WHERE a.type = r.type_name
        """))

        conn.commit()

        nb_types = conn.execute(text("SELECT COUNT(*) FROM anime_type_ref")).scalar()
        nb_lies = conn.execute(text(
            "SELECT COUNT(*) FROM anime_catalog WHERE type_id IS NOT NULL"
        )).scalar()

    print(f"   ✅ {nb_types} types distincts dans anime_type_ref")
    print(f"   ✅ {nb_lies:,} / {count:,} lignes liées via type_id")

    return count


# ============================================================
# MAIN
# ============================================================
def main():
    args = parse_args()

    print("=" * 60)
    print(f"  Import CSV Kaggle → PostgreSQL source (WSL/Podman)")
    print("=" * 60)

    # ── Trouver ou télécharger le CSV ───────────────────────
    if args.csv:
        csv_path = args.csv
        print(f"  CSV    : {csv_path} (fourni manuellement)")
    else:
        print(f"  CSV    : téléchargement automatique via Kaggle API")
        csv_path = telecharger_kaggle(args.kaggle_dir)

    print(f"  Cible  : {args.host}:{args.port}/{args.db}")
    print("=" * 60)

    # ── Scan antivirus ───────────────────────────────────────
    if args.skip_antivirus:
        print(f"\n⚠️  Scan antivirus ignoré (--skip-antivirus)")
        hash_fichier = calculer_hash(csv_path)
        print(f"   SHA256 : {hash_fichier}")
    else:
        hash_fichier = scan_antivirus(csv_path)

    # ── Connexion et import ──────────────────────────────────
    uri = f"postgresql://{args.user}:{args.password}@{args.host}:{args.port}/{args.db}"
    engine = tester_connexion(uri)
    df = lire_csv(csv_path)
    count = importer(df, engine)

    print(f"\n{'=' * 60}")
    print(f"  ✅ Import terminé : {count:,} animes dans PostgreSQL")
    print(f"  ✅ Tables créées : anime_catalog (données brutes) + anime_type_ref (référentiel types)")
    print(f"  🔑 SHA256 du fichier importé : {hash_fichier}")
    print(f"\n  ➡️  Lance maintenant Node-RED WSL pour pousser vers MongoDB")
    print(f"     http://localhost:1881")
    print(f"     → Onglet 'WSL -> MongoDB Bastion'")
    print(f"     → Bouton 'Push Kaggle -> MongoDB'")
    print("=" * 60)


if __name__ == "__main__":
    main()