# Rapport d'audit : fonctionnement et sécurité

**Version auditée :** 0.1.0 · **Date :** 14/12/2026 · **Résultat final :** 187 tests automatisés réussis, aucune vulnérabilité connue dans les dépendances.

## 1. Méthode

| Volet | Démarche |
|---|---|
| Balayage fonctionnel | Chacun des 42 outils est lancé sur 8 types d'entrées : PDF valide, page pivotée, page unique, fichier tronqué, faux PDF, fichier vide, PDF chiffré et PDF restreint par son propriétaire. Nom de fichier Unicode (`Été 2026 – ñ 文档 (copie).pdf`). |
| Documents réels | Fichiers Word (avec tableau), Excel et PowerPoint convertis en PDF par LibreOffice, puis reconvertis, puis passés par une chaîne fusion → compression → numérotation → protection. |
| Sécurité | Tests d'attaque ciblés : fuites après caviardage, solidité du chiffrement, contournement des restrictions, falsification d'un PDF signé, HTML malveillant, injection SQL et FTS, bombes de décompression, pages géantes, métadonnées piégées affichées dans l'interface. |
| Dépendances | `pip-audit` sur la base de vulnérabilités PyPI : aucune vulnérabilité connue. |
| Analyse statique | `bandit` : 9 alertes de sévérité faible ou moyenne, toutes examinées (voir § 4). |
| Interface | Pilotage de l'application réelle en mode hors écran : navigation, lecteur, lancement d'outil, fermeture pendant un traitement, affichage des avertissements. |
| Exécutable | Reconstruction PyInstaller, puis nouvelle exécution des scénarios critiques avec le binaire packagé. |

## 2. Failles de sécurité trouvées et corrigées

| # | Gravité | Problème constaté | Correction |
|---|---|---|---|
| S1 | **Critique** | **Une modification faite après la signature n'était pas détectée.** En ajoutant une mise à jour incrémentale (par exemple « MONTANT : 1 000 000 EUR ») à un PDF signé, le rapport indiquait toujours « intégrité ✓ ». | Analyse des révisions postérieures à la signature (couverture et niveau de modification via pyHanko). Le rapport distingue désormais « signature cryptographique valide » de « document non modifié ». |
| S2 | **Critique** | **Le caviardage laissait des traces** dans les commentaires, les signets, les valeurs de champs de formulaire et les pièces jointes. La valeur d'un champ restait même visible sur la page. | Les annotations, champs, signets, pièces jointes, métadonnées et l'XMP sont désormais traités. Un test vérifie qu'il ne reste **aucun octet** de la donnée dans le fichier, flux décompressés compris. |
| S3 | Élevée | **Les restrictions de « Protéger » étaient sans effet** si aucun mot de passe propriétaire n'était saisi : le mot de passe d'ouverture servait aussi de mot de passe propriétaire. | Un mot de passe propriétaire aléatoire de 256 bits est généré et n'est jamais stocké. Des mots de passe d'ouverture et propriétaire identiques sont refusés. Un avertissement s'affiche pour un mot de passe court. |
| S4 | Élevée | **Les restrictions du propriétaire étaient contournées.** Tous les outils retiraient silencieusement les interdictions de modification ou de copie d'un PDF, et « Déverrouiller » les levait sans le mot de passe propriétaire. | Chaque outil vérifie la permission nécessaire (modifier ou extraire). Lever des restrictions exige désormais le mot de passe propriétaire (« déverrouillage autorisé »). |
| S5 | Moyenne | Après « Supprimer les métadonnées », les clés `/Producer` et `/Info` restaient dans le fichier. | Passe de nettoyage finale avec pikepdf (Info, XMP, PieceInfo). |
| S6 | Moyenne | **Injection de texte riche dans l'interface** : le titre ou l'auteur d'un PDF, ainsi que les noms de fichiers, étaient affichés comme du HTML. Un PDF piégé pouvait y insérer des liens ou des images. | Échappement systématique, et toutes les boîtes de message passent en texte brut (`ui/dialogs.py`). |
| S7 | Moyenne | **Déni de service** : rendre une page géante (5 m × 5 m) à 600 DPI demandait environ 160 Go de mémoire, et une image PNG de 400 Mpx tient en quelques Ko. | Rendu plafonné à 120 Mpx avec une baisse automatique de la résolution, plafond identique dans le lecteur, et rejet des images démesurées. |
| S8 | Faible | Un nom de fichier commençant par `-` pouvait être interprété comme une option de LibreOffice. | Chemin absolu passé à LibreOffice, dans un profil jetable où la sécurité des macros est au niveau « élevé ». |

## 3. Défauts fonctionnels trouvés et corrigés

| # | Problème | Correction |
|---|---|---|
| F1 | **13 plantages bruts** (exceptions techniques) sur des PDF endommagés : fusion, division, OCR, extraction d'images, protection, déverrouillage, linéarisation et vérification de signature. | Les PDF réparables sont réparés automatiquement. Pour les autres, toute erreur de bibliothèque devient un message clair. |
| F2 | En traitement par lots, **un seul fichier défectueux interrompait tout le lot**. | Les autres fichiers sont traités, et les fichiers ignorés sont listés en avertissement (interface, CLI et historique). |
| F3 | **La recherche dans la bibliothèque échouait** sur « ABC-321 », « 12/05 » ou « jean.dupont » (ponctuation). | La requête est découpée comme le fait l'index FTS5. |
| F4 | Fermer la fenêtre d'un outil (Échap) pendant un traitement abandonnait le thread. Les fenêtres d'outils n'étaient jamais libérées (fuite mémoire). | Annulation propre avant fermeture, et libération des fenêtres. |
| F5 | Excel → PDF → Excel : sur un tableau sans bordures, les colonnes étaient décalées. | Fusion des colonnes complémentaires. |
| F6 | PDF → Word affichait des journaux `[INFO]` dans la console. | Journalisation de pdf2docx rendue silencieuse. |

## 4. Points vérifiés et conformes

- **Chiffrement :** AES-256 (révision 6). Le contenu et les métadonnées sont illisibles sans mot de passe, et l'ouverture sans mot de passe est refusée.
- **SQL :** toutes les valeurs sont paramétrées. Les colonnes modifiables et le tri sont limités à des listes blanches, et la syntaxe FTS est neutralisée. 11 charges malveillantes ont été testées. Les alertes B608 de bandit sont des faux positifs.
- **Mots de passe :** ils ne sont jamais écrits sur disque. L'historique les masque, et un test le vérifie octet par octet sur la base SQLite.
- **Documents chiffrés :** leur texte n'est pas indexé dans la base.
- **HTML → PDF :** aucun accès réseau, ni aux fichiers situés hors du dossier de la page (chemins `../`, absolus et `file://` testés).
- **Fichiers de sortie :** jamais écrasés, et toujours écrits dans le dossier de destination (`../../evil` et `/etc/evil` testés).
- **Hors ligne :** aucun appel réseau, y compris pour la vérification des signatures (`allow_fetching=False`).
- **Lecteur :** MuPDF n'exécute pas le JavaScript contenu dans les PDF.

## 5. Performances (document de 500 pages, 3,5 Mo)

| Opération | Durée |
|---|---|
| Fusion (1 000 pages) | 0,15 s |
| Rotation | 0,05 s |
| Numérotation | 0,24 s |
| Caviardage | 0,22 s |
| Protection AES-256 | 0,04 s |
| Recherche | 0,03 s |
| Filigrane | 1,5 s |
| Compression | 1,7 s |
| PDF → images (50 p.) | 1,2 s |
| PDF → Word (50 p.) | 0,4 s |
| Division en 10 fichiers | 4,7 s |
| Import et indexation | 0,05 s |
| Recherche dans la bibliothèque | < 1 ms |

## 6. Limites restantes, à connaître

1. **Révocation des certificats :** la vérification d'une signature ne contrôle pas la révocation (OCSP/CRL), car il faudrait Internet. Le rapport l'indique, et un certificat auto-signé est signalé « non reconnu ».
2. **Index de la bibliothèque :** la base SQLite contient le texte des PDF non chiffrés, pour permettre la recherche. Elle se trouve dans le profil utilisateur et n'est pas chiffrée. Il faut en tenir compte sur un poste partagé.
3. **Ligne de commande :** un mot de passe passé avec `-p user_password=…` est visible dans la liste des processus et dans l'historique du shell. Pour les documents sensibles, utilisez l'interface graphique.
4. **Caviardage d'images scannées :** seul le texte reconnu est caviardé. Sur un scan, lancez d'abord l'OCR.
5. **Suppression « corbeille » :** le fichier est récupérable depuis la corbeille du système. Ce n'est pas un effacement sécurisé.

## 7. Rejouer l'audit

```bash
pytest                              # 187 tests
pytest tests/test_security.py       # sécurité uniquement
pip-audit -r requirements.txt       # vulnérabilités des dépendances
bandit -r pdf_tools                # analyse statique
```
