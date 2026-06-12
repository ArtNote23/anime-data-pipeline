"""
Script : Génération des fichiers de ventes JSON + XML.

Usage :
    python generate_ventes.py                  # année courante
    python generate_ventes.py --annee 2023     # année spécifique
    python generate_ventes.py --annee 2024 --nb 1000  # 1000 ventes par fichier

Les fichiers générés sont placés dans ./data/staging/
et sont automatiquement copiés dans le conteneur Node-RED.
"""
import argparse
import json
import os
import random
import subprocess
import xml.etree.ElementTree as ET
from xml.dom import minidom
from datetime import datetime
from pathlib import Path

# ============================================================
# CONFIGURATION
# ============================================================
STAGING_DIR = Path(os.environ.get("STAGING_DIR", "./data/staging"))
NODE_RED_CONTAINER = os.environ.get("NODE_RED_CONTAINER", "anime-node-red-local-node-red-1")
NODE_RED_STAGING = os.environ.get("NODE_RED_STAGING", "/data/staging/")

ANIME_ID_MIN = 1
ANIME_ID_MAX = 4259

CATEGORIES_PRODUITS = [
    "Figurines", "Mangas_Papier", "Vetements", "Posters",
    "DVD_BluRay", "Goodies", "Artbooks", "Peluches",
    "Cartes_Collection", "Cosplay"
]

REGIONS_AMERIQUES = ["USA", "Canada", "Mexique", "Bresil", "Argentine", "Chili"]
REGIONS_EURASIE = [
    "France", "Allemagne", "Japon", "Coree_Sud", "Royaume_Uni",
    "Italie", "Espagne", "Russie", "Chine", "Pays_Bas"
]


# ============================================================
# ARGUMENTS
# ============================================================
def parse_args():
    parser = argparse.ArgumentParser(
        description="Génère les fichiers de ventes JSON (Amériques) et XML (Eurasie)"
    )
    parser.add_argument(
        "--annee",
        type=int,
        default=datetime.now().year,
        help=f"Année fiscale des ventes (défaut : {datetime.now().year})"
    )
    parser.add_argument(
        "--nb",
        type=int,
        default=500,
        help="Nombre de ventes par fichier (défaut : 500)"
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Seed aléatoire pour reproductibilité (défaut : aléatoire)"
    )
    parser.add_argument(
        "--ca-min",
        type=int,
        default=15000,
        help="CA minimum par vente en USD (défaut : 15000)"
    )
    parser.add_argument(
        "--ca-max",
        type=int,
        default=5000000,
        help="CA maximum par vente en USD (défaut : 5000000)"
    )
    parser.add_argument(
        "--no-copy",
        action="store_true",
        help="Ne pas copier dans le conteneur Node-RED"
    )
    return parser.parse_args()


# ============================================================
# COPIE DANS LE CONTENEUR NODE-RED
# ============================================================
def copier_dans_nodered(filepath):
    """Copie le fichier généré dans le conteneur Node-RED via podman cp."""
    print(f"\n📦 Copie dans le conteneur Node-RED...")
    try:
        result = subprocess.run(
            ["podman", "cp", str(filepath), f"{NODE_RED_CONTAINER}:{NODE_RED_STAGING}"],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            print(f"   ✅ Copié : {filepath.name} → {NODE_RED_CONTAINER}:{NODE_RED_STAGING}")
        else:
            print(f"   ⚠️  Erreur podman cp : {result.stderr.strip()}")
            print(f"   💡 Lance manuellement : podman cp {filepath} {NODE_RED_CONTAINER}:{NODE_RED_STAGING}")
    except FileNotFoundError:
        print(f"   ⚠️  podman non trouvé — copie manuelle requise")
        print(f"   💡 podman cp {filepath} {NODE_RED_CONTAINER}:{NODE_RED_STAGING}")


# ============================================================
# GÉNÉRATION DES PAIRES UNIQUES (sans doublons)
# ============================================================
def generate_unique_pairs(anime_ids, regions, n):
    all_pairs = [(aid, reg) for aid in anime_ids for reg in regions]
    if n > len(all_pairs):
        print(f"⚠️  Max possible : {len(all_pairs)} paires. Ajustement.")
        n = len(all_pairs)
    return random.sample(all_pairs, n)


def generate_record(anime_id, region, annee, ca_min, ca_max):
    return {
        "anime_id": anime_id,
        "region_vente": region,
        "type_produit": random.choice(CATEGORIES_PRODUITS),
        "chiffre_affaire_usd": random.randint(ca_min, ca_max),
        "annee_fiscale": annee
    }


# ============================================================
# GÉNÉRATION JSON — Amériques
# ============================================================
def generate_json(annee, nb, ca_min, ca_max):
    print(f"\n📄 Génération JSON — Amériques — Année {annee}")

    anime_ids = list(range(ANIME_ID_MIN, ANIME_ID_MAX + 1))
    pairs = generate_unique_pairs(anime_ids, REGIONS_AMERIQUES, nb)
    records = [generate_record(aid, reg, annee, ca_min, ca_max) for aid, reg in pairs]

    ca_total = sum(r["chiffre_affaire_usd"] for r in records)
    print(f"   {len(records)} ventes générées")
    print(f"   Régions : {REGIONS_AMERIQUES}")
    print(f"   CA total simulé : ${ca_total:,}")

    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    outfile = STAGING_DIR / f"ventes_ameriques_{annee}.json"

    with open(outfile, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)

    print(f"   ✅ Fichier : {outfile} ({outfile.stat().st_size / 1024:.1f} Ko)")
    return outfile


# ============================================================
# GÉNÉRATION XML — Eurasie
# ============================================================
def generate_xml(annee, nb, ca_min, ca_max):
    print(f"\n📄 Génération XML — Eurasie — Année {annee}")

    anime_ids = list(range(ANIME_ID_MIN, ANIME_ID_MAX + 1))
    pairs = generate_unique_pairs(anime_ids, REGIONS_EURASIE, nb)
    records = [generate_record(aid, reg, annee, ca_min, ca_max) for aid, reg in pairs]

    ca_total = sum(r["chiffre_affaire_usd"] for r in records)
    print(f"   {len(records)} ventes générées")
    print(f"   Régions : {REGIONS_EURASIE}")
    print(f"   CA total simulé : ${ca_total:,}")

    # Construction XML
    racine = ET.Element("RapportsVentes")
    racine.set("region_globale", "Eurasie")
    racine.set("annee_fiscale", str(annee))
    racine.set("date_generation", datetime.now().isoformat())

    for record in records:
        vente = ET.SubElement(racine, "Vente")
        for key, value in record.items():
            ET.SubElement(vente, key).text = str(value)

    xml_str = ET.tostring(racine, encoding="unicode")
    xml_pretty = minidom.parseString(xml_str).toprettyxml(indent="    ")

    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    outfile = STAGING_DIR / f"ventes_eurasie_{annee}.xml"

    with open(outfile, "w", encoding="utf-8") as f:
        f.write(xml_pretty)

    print(f"   ✅ Fichier : {outfile} ({outfile.stat().st_size / 1024:.1f} Ko)")
    return outfile


# ============================================================
# VÉRIFICATION STRUCTURELLE
# ============================================================
def verify_structure(json_file, xml_file):
    print(f"\n🔍 Vérification de la structure identique JSON / XML...")

    with open(json_file) as f:
        json_keys = set(json.load(f)[0].keys())

    tree = ET.parse(xml_file)
    xml_keys = set(child.tag for child in tree.getroot().find("Vente"))

    if json_keys == xml_keys:
        print(f"   ✅ Structure identique : {sorted(json_keys)}")
    else:
        print(f"   ❌ Différence détectée !")
        print(f"   JSON uniquement : {json_keys - xml_keys}")
        print(f"   XML uniquement  : {xml_keys - json_keys}")


# ============================================================
# MAIN
# ============================================================
def main():
    args = parse_args()

    print("=" * 60)
    print(f"  Génération des fichiers de ventes")
    print("=" * 60)
    print(f"  Année fiscale     : {args.annee}")
    print(f"  Nb ventes/fichier : {args.nb}")
    print(f"  CA range          : ${args.ca_min:,} → ${args.ca_max:,}")
    print(f"  Seed              : {args.seed if args.seed else 'aléatoire'}")
    print(f"  Copie Node-RED    : {'Non' if args.no_copy else 'Oui'}")
    print("=" * 60)

    if args.seed:
        random.seed(args.seed)
        print(f"  (Seed {args.seed} activé : résultats reproductibles)")

    json_file = generate_json(args.annee, args.nb, args.ca_min, args.ca_max)
    xml_file = generate_xml(args.annee, args.nb, args.ca_min, args.ca_max)

    verify_structure(json_file, xml_file)

    # Copie automatique dans le conteneur Node-RED
    if not args.no_copy:
        copier_dans_nodered(json_file)
        copier_dans_nodered(xml_file)

    print(f"\n{'=' * 60}")
    print(f"  ✅ Fichiers générés dans {STAGING_DIR}/")
    print(f"  📁 {json_file.name}")
    print(f"  📁 {xml_file.name}")
    print(f"\n  ➡️  Lance maintenant Node-RED pour les pousser vers MongoDB")
    print(f"     http://localhost:1881")
    print("=" * 60)


if __name__ == "__main__":
    main() 
