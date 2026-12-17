# PDF Tools Desktop

Application desktop de gestion PDF complète, **100 % hors ligne**. Aucun document n'est envoyé sur Internet.
Elle couvre l'organisation, la modification, la conversion, l'optimisation, la sécurité, l'OCR et l'extraction,
ainsi qu'une bibliothèque documentaire (catalogue SQLite).

- **Interface** : Qt (PySide6), compatible Windows, macOS et Linux.
- **Moteurs PDF** : PyMuPDF, pikepdf, pyHanko (signatures), pdf2docx.
- **Optionnels** : LibreOffice ou Microsoft Office (Office → PDF) et Tesseract (OCR), installés localement.
  Sous Windows, l'OCR intégré au système prend le relais si Tesseract est absent.

![Bibliothèque](docs/captures/1_bibliotheque.png)

![Fenêtre d'un outil](docs/captures/4_dialogue.png)

![Éditeur : modification d'un texte existant](docs/captures/5_editeur.png)

## Démarrage rapide

```bash
python -m venv .venv
# Windows : .venv\Scripts\activate    —    macOS/Linux : source .venv/bin/activate
pip install -r requirements.txt
python -m pdf_tools
```

### Windows (.exe)

**Option 1 : sur votre PC Windows.** Installez Python 3.12 (64 bits) depuis python.org en cochant
« Add python.exe to PATH », puis double-cliquez sur **`build_windows.bat`**. Le script produit :
- `dist\PDF-Tools-Desktop-Setup-0.1.0.exe` : l'installateur (si Inno Setup 6 est installé :
  `winget install JRSoftware.InnoSetup`) ;
- `dist\PDF-Tools-Desktop-Portable-0.1.0.zip` : la version sans installation, à décompresser entièrement ;
- `dist\PDF Tools Desktop\` : l'application, pour l'essayer sur place.

**Pour un autre PC**, copiez l'installateur ou le `.zip`. Ne copiez pas `PDF Tools Desktop.exe` seul : il a besoin du
dossier `_internal` placé à côté de lui et ne démarre pas sans. Python n'est pas nécessaire sur l'autre PC, qui doit
être sous Windows 10 (1809) ou 11, en 64 bits. L'application n'étant pas signée, Windows peut afficher « Windows a
protégé votre ordinateur » : cliquez sur « Informations complémentaires », puis « Exécuter quand même ».

**Option 2 : automatiquement, avec GitHub Actions.** Poussez le projet sur GitHub : le workflow
`.github/workflows/build-windows.yml` compile sur une vraie machine Windows, lance les tests, vérifie
l'exécutable, puis publie l'installateur et une version portable `.zip`
(onglet Actions > Artifacts). Un tag `v0.1.0` crée aussi une Release téléchargeable.

L'installateur propose un raccourci sur le Bureau et l'entrée « Ouvrir avec PDF Tools Desktop » pour les PDF. Il ne
demande pas de droits administrateur et ne remplace pas le lecteur PDF par défaut.

Les conversions Office → PDF utilisent LibreOffice ou Microsoft Office ; l'OCR, Tesseract ou Windows
(voir « Dépendances externes optionnelles »).

### Autres systèmes

Exécutable autonome (à construire sur le système cible) :

```bash
pip install -r requirements-dev.txt
python packaging/build.py        # → dist/PDF Tools Desktop/
```

Ligne de commande (automatisation, traitements par lots) :

```bash
python -m pdf_tools.cli list
python -m pdf_tools.cli info watermark
python -m pdf_tools.cli run compress dossier/*.pdf -o compresses -p "level=Recommandée"
python -m pdf_tools.cli run merge a.pdf b.pdf -o sortie -p output_name=dossier_complet
```

## Fonctionnalités (42 outils)

| Catégorie | Outils |
|---|---|
| **A. Organiser** | Fusionner · Diviser (par plages / toutes les N pages / page par page) · Supprimer des pages · Extraire des pages · Réorganiser · Inverser · Faire pivoter · Dupliquer |
| **B. Modifier** | Ajouter du texte · Ajouter une image · Filigrane (texte ou image) · Numéroter les pages · Surligner/souligner/barrer · Commentaires (note ou zone de texte) · Recadrer |
| **C. Convertir** | PDF → Word, Excel (détection des tableaux), PowerPoint, JPG/PNG, TXT · Word/Excel/PowerPoint → PDF · Images → PDF · HTML → PDF |
| **D. Optimiser** | Compresser (3 niveaux) · Optimiser/réduire la résolution des images · Supprimer les objets inutilisés · Linéariser (affichage web rapide) |
| **E. Sécuriser** | Protéger (AES-256 et permissions) · Déverrouiller · Caviarder définitivement (termes, regex, e-mails, IBAN, téléphones…) · Signature visuelle · Signature numérique PAdES (.p12/.pfx) · Vérifier les signatures · Modifier/supprimer les métadonnées |
| **F. OCR et extraction** | OCR (PDF scanné rendu consultable) · Extraire images, tableaux (Excel/CSV), métadonnées (JSON) · Rechercher dans un ou plusieurs PDF |
| **G. Gestion documentaire** | Importer (fichiers, dossiers, glisser-déposer) · Créer · Ouvrir (lecteur intégré) · Renommer · Copier · Supprimer (catalogue ou corbeille) · Recherche plein texte dans le contenu · Filtres · Récents · Favoris · Tags · Catégories · Notes · Import/export du catalogue · Historique des opérations |

### Éditeur intégré

Menu **Éditeur** (ou clic droit sur un document › « Modifier dans l'éditeur intégré », ou bouton **Modifier** du
lecteur).

**Modifier le texte du PDF** : survolez un texte, il s'encadre ; cliquez dessus et tapez. Sélectionnez quelques mots
pour changer seulement leur style (police, taille, gras, italique, couleur), glissez un texte pour le déplacer, ou
faites Échap puis Suppr pour l'effacer. L'ancien texte est réellement retiré du fichier ; le fond, les images, les liens
et les lignes voisines ne bougent pas. Sous Windows, les polices courantes installées (Calibri, Cambria, Arial, Times…)
sont reconnues et réutilisées ; sinon, la plus proche est choisie.

**Ajouter** du texte (accents, symboles comme €, arabe et cyrillique pris en charge), des **images**, des **cadres** et
des **caches** blancs. Ctrl+Z annule, Ctrl+Y rétablit. Le premier enregistrement crée une copie (`_modifie.pdf`) sans
toucher à l'original ; Ctrl+S met ensuite cette copie à jour. Les pages pivotées sont gérées. Un masque blanc couvre
visuellement une zone sans supprimer ce qu'il y a en dessous : pour effacer définitivement une information, utilisez
l'outil **Caviarder**.

Après chaque traitement, la case « Modifier le PDF produit dans l'éditeur à la fin » ouvre le résultat dans l'éditeur
choisi (Fichier › Choisir l'éditeur PDF : éditeur intégré, application par défaut ou autre programme).

Chaque outil accepte plusieurs fichiers : en mode lot, il traite chaque fichier tour à tour. Les fichiers produits
peuvent être ajoutés automatiquement à la bibliothèque. Les traitements tournent en arrière-plan et peuvent être annulés.

### Syntaxe des pages
`1-3, 5, 8-` · `fin` (dernière page) · `fin-1` (ordre inversé) · `pair` / `impair` · champ vide = toutes les pages.

## CRUD : catalogue et contenu

Le **catalogue** (base SQLite) et le **contenu** des PDF sont deux choses distinctes :

| Opération | Catalogue (`services/library.py`) | Contenu PDF (`core/tools/`) |
|---|---|---|
| Create | Importer un PDF, un dossier, créer un PDF vierge | Fusion, conversion vers PDF |
| Read | Ouvrir dans le lecteur, rechercher, filtrer | Extraction de texte, d'images, de tableaux |
| Update | Renommer, tags, catégorie, notes, favori, relocaliser | Édition, filigrane, rotation, métadonnées… |
| Delete | Retirer du catalogue ou envoyer à la corbeille | Supprimer des pages, caviarder |

Les fichiers restent à leur emplacement d'origine ; la base n'enregistre que leur chemin et leurs informations.
Emplacement de la base :
- Windows : `%APPDATA%\PDFTools`
- macOS : `~/Library/Application Support/PDFTools`
- Linux : `~/.local/share/pdf-tools-desktop`

La variable `PDF_TOOLS_HOME` permet de choisir un autre emplacement.

### Schéma SQLite (migrations versionnées dans `data/database.py`)
- `documents` : chemin, nom, taille, pages, titre, auteur, chiffré, favori, catégorie, notes, empreinte SHA-256, dates.
- `categories` et `tags` (relation n-n via `document_tags`).
- `document_text` : index plein texte FTS5, insensible aux accents.
- `operations` : historique (les mots de passe sont masqués).
- `settings` : préférences.

## Architecture

```
pdf_tools/
├── core/                 # Moteur PDF, sans dépendance à l'interface (testable, réutilisable en CLI)
│   ├── tool.py           # Tool, Param, registre, contexte (progression, annulation), mode lot
│   ├── pages.py          # Analyse des plages de pages
│   ├── pdfio.py          # Ouverture et enregistrement sûrs
│   ├── editor.py         # Éditeur intégré : lecture et remplacement du texte existant, éléments ajoutés
│   ├── fonts.py          # Reconnaissance et incorporation des polices
│   └── tools/            # Un module par catégorie : organize, edit, convert, optimize, security, extract
├── data/                 # SQLite : schéma, migrations, dépôt (repository)
├── services/library.py   # Bibliothèque : fichiers ↔ catalogue
├── ui/                   # PySide6 : fenêtre, bibliothèque, lecteur, éditeur, outils, dialogue générique
└── cli.py                # Ligne de commande
```

**Ajouter un outil** se fait en une seule fonction, sans toucher à l'interface : le formulaire est généré
automatiquement à partir des `Param`.

```python
@tool("mon_outil", "Mon outil", EDIT, "Description.",
      params=[Param("pages", "Pages", "pages", ""), Param("opacity", "Opacité", "float", 0.5, minimum=0, maximum=1)])
def mon_outil(ctx, inputs, pages, opacity):
    with open_pdf(inputs[0]) as doc:
        ...
        return [save_pdf(doc, ctx.output_path(inputs[0], "resultat"))]
```

## Dépendances externes optionnelles
- **LibreOffice** (Word, Excel, PowerPoint → PDF) : https://www.libreoffice.org, détecté automatiquement.
  Sans LibreOffice, Word, Excel et PowerPoint sont utilisés sous Windows s'ils sont installés.
- **Tesseract** (OCR) :
  - Windows : installeur UB-Mannheim
  - macOS : `brew install tesseract tesseract-lang`
  - Linux : `apt install tesseract-ocr tesseract-ocr-fra`
  - Sans Tesseract, Windows 10/11 reconnaît le texte dans les langues installées sur le PC (une langue à la fois).

Sans aucun de ces logiciels, les outils concernés affichent un message expliquant comment les installer.

## Tests

```bash
pip install -r requirements-dev.txt
pytest          # 276 tests : outils, sécurité, robustesse, base de données, CLI, interface
```

## Sécurité

Un audit de sécurité et de fonctionnement a été réalisé : voir [docs/AUDIT.md](docs/AUDIT.md). En résumé :
- le caviardage est vérifié octet par octet ;
- les modifications faites après une signature sont détectées ;
- les restrictions des propriétaires sont respectées ;
- la mémoire utilisée est plafonnée ;
- les contenus non fiables sont échappés dans l'interface.

## Limites actuelles et feuille de route
- **Édition du texte existant** : elle se fait ligne par ligne ; le paragraphe ne se recompose pas si une ligne
  s'allonge (Entrée permet d'aller à la ligne). Le texte des pages scannées, vertical ou incliné n'est pas modifiable.
- **PDF → PowerPoint** : les diapositives sont des images fidèles et le texte est placé dans les notes.
  Elles ne sont pas encore modifiables élément par élément.
- **Vérification des signatures** : l'intégrité est vérifiée hors ligne. La révocation (OCSP/CRL) n'est pas
  contrôlée, car elle nécessite Internet.
- **Taille de l'exécutable** : environ 570 Mo, à cause d'OpenCV (requis par pdf2docx) et de Qt. Cette taille peut
  être réduite.
- **À venir** : thème sombre, annotations à la souris dans le lecteur, formulaires PDF, comparaison de deux PDF,
  installateurs (MSI/DMG/AppImage) et traduction en anglais et en arabe.
