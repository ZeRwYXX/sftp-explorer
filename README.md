<div align="center">

# SFTP Explorer

**Montez vos serveurs SFTP, FTP et FTPS comme des lecteurs Windows (`P:`, `Q:`…), en un clic.**

![version](https://img.shields.io/badge/version-3.0.0-7c3aed)
![platform](https://img.shields.io/badge/plateforme-Windows%2010%20%2F%2011-0078d4)
![python](https://img.shields.io/badge/python-3.12-3776ab)
![qt](https://img.shields.io/badge/UI-PyQt5%20%2B%20WebEngine-41cd52)

</div>

---

## ✨ Fonctionnalités

- 🗂️ **Lecteurs réseau natifs** : chaque session est montée sur une lettre de lecteur via [rclone](https://rclone.org) + [WinFsp](https://winfsp.dev), utilisable depuis l'Explorateur et n'importe quel logiciel.
- 🔌 **SFTP, FTP et FTPS** (TLS implicite sur le port 990, explicite sinon), avec authentification par mot de passe ou **clé privée SSH**.
- 🔁 **Reconnexion automatique** avec délais progressifs (5 s → 60 s, 10 tentatives) et détection des connexions perdues.
- 🚀 **Démarrage avec Windows**, réduit dans la zone de notification, avec connexion automatique des sessions choisies.
- 🧪 **Test de connexion** avant d'enregistrer : joignabilité, latence, type de serveur (SSH ou FTP), identifiants.
- 🔐 **Mots de passe chiffrés** avec DPAPI Windows ; ils ne sont jamais écrits en clair, même pour rclone (passés par variables d'environnement).
- 🖥️ **Interface moderne** sans bordure (HTML/CSS/JS dans Qt WebEngine) : connexions, journal d'activité, paramètres.
- 🧹 **Maintenance** : purge de tous les lecteurs réseau fantômes, migration des anciennes configurations.
- ♻️ **Reprise des montages** encore actifs après un redémarrage de l'application.

## 📦 Prérequis

| Composant | Rôle | Installation |
|---|---|---|
| Windows 10/11 | — | — |
| [WinFsp](https://winfsp.dev) | Système de fichiers en espace utilisateur | Installé automatiquement via `winget` au premier lancement |
| [rclone](https://rclone.org) | Moteur de montage SFTP/FTP | Installé automatiquement via `winget` au premier lancement |
| Python 3.12 | Uniquement pour lancer depuis les sources | [python.org](https://www.python.org) |

## 🚀 Lancer depuis les sources

```powershell
git clone https://github.com/ZeRwYXX/sftp-explorer.git
cd sftp-explorer
py -3.12 -m pip install -r requirements.txt
py -3.12 main.py
```

Options :

| Argument / variable | Effet |
|---|---|
| `--startup` | Mode « démarrage Windows » : fenêtre masquée, connexion auto après `startupDelay` secondes |
| `SFTPX_DATA_DIR` | Dossier de données personnalisé (par défaut `%APPDATA%\SFTP Explorer`) |
| `SFTPX_DEBUG=1` | Affiche les logs JavaScript de l'interface dans la console |

## 🛠️ Compiler l'exécutable

```powershell
py -3.12 -m PyInstaller --noconsole --name "SFTP Explorer" --add-data "ui;ui" main.py
```

Le résultat se trouve dans `dist\SFTP Explorer\`.

## 🗃️ Structure du projet

```
├─ main.py             Fenêtre, icône de notification, pont JS ↔ Python (QWebChannel), instance unique
├─ sftpx/
│  ├─ __init__.py      Nom et version
│  ├─ core.py          rclone / WinFsp : montage, test, démontage, purge, démarrage Windows
│  ├─ manager.py       État des sessions, reconnexion, journal, événements vers l'UI
│  ├─ store.py         Persistance JSON + chiffrement DPAPI
│  └─ icons.py         Icône dessinée en code (avec pastille d'état)
└─ ui/
   ├─ index.html
   ├─ app.js
   └─ style.css
```

## 💾 Données

Tout est stocké dans `%APPDATA%\SFTP Explorer\` :

| Fichier | Contenu |
|---|---|
| `sessions.json` | Sessions (mots de passe chiffrés `dpapi:…`) |
| `settings.json` | Préférences |
| `mounts.json` | Montages actifs (pour la reprise) |
| `activity.log` | Journal d'activité (rotation à 1 Mo) |

## 📄 Licence

© ZOX. Tous droits réservés.
