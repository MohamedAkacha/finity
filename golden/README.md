# Jeu de test « golden » — mesurer la précision de l'IA

Chaque document est accompagné d'un fichier `.json` du même nom avec les valeurs attendues.
Seuls les champs écrits dans le JSON sont vérifiés.

```json
{ "doc_type": "utility_bill", "fields": { "number": "…", "date": "2026-11-10", "total_ttc": "214.600" } }
```

Types : `invoice`, `credit_note`, `withholding`, `bank_statement`, `utility_bill`, `receipt`.

**Règles :** uniquement des documents fictifs ou anonymisés (noms, matricules, RIB masqués) ;
viser 20 à 50 documents par type, de qualités différentes (PDF, photo de téléphone, scan penché, arabe).

Lancer (dans le dossier du projet) :

```
docker compose cp golden worker:/tmp/golden
docker compose exec worker python -m app.cli eval --dir /tmp/golden --out /tmp/rapport.json
docker compose cp worker:/tmp/rapport.json rapport-gemini.json
```

## La précision d'abord

Toute modification de la lecture (réglages OCR `OCR_DPI`, `OCR_ANGLE_CLS`, changement de modèle…) se mesure
**avant et après** avec ce jeu de test. Si la précision baisse, on garde l'ancien réglage et on agrandit le serveur.

Comparer les niveaux de modèle (fast = Haiku, main = Sonnet, strong = Opus) :

```
docker compose exec worker python -m app.cli eval --dir /tmp/golden --tier fast --out /tmp/haiku.json
docker compose exec worker python -m app.cli eval --dir /tmp/golden --tier main --out /tmp/sonnet.json
```

Les fichiers D1–D7 et B1 sont les documents fictifs du scénario de test (`FINITY-scenarios-test.xlsx`).
