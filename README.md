# Gestion locative (POC)

Application de gestion locative entre propriétaire et locataire : contrat de bail signé au doigt (PDF), état des lieux avec photos, suivi des loyers (déclaration puis validation), historique des paiements. Interface pilotée par le serveur (SDUI).

## Structure
- `backend/` : Django 6 + DRF (API et écrans SDUI)
- `mobile/` : Android Kotlin Compose, minSdk 24 (Android 7)
- `docs/SDUI_CONTRACT.md` : contrat entre le serveur et l'application

## Backend
```bash
cd backend
python -m venv .venv
source .venv/Scripts/activate   # Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
DJANGO_DEBUG=1 DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1 python manage.py runserver 0.0.0.0:8000
python manage.py test
```
La clé secrète se lit dans une variable d'environnement (voir `config/settings.py`) : à définir en production.

## Mobile
L'application est **connectée au serveur réel par défaut**. Lancer d'abord le backend (section précédente), puis :
```bash
cd mobile
./gradlew :app:assembleDebug -PbaseUrl=http://localhost:8000/
adb reverse tcp:8000 tcp:8000
adb install -r app/build/outputs/apk/debug/app-debug.apk
```
- Le port de `-PbaseUrl` et d'`adb reverse` doit être celui de `runserver` (8000 dans cet exemple).
- Depuis Android Studio sur un émulateur, l'adresse par défaut est `http://10.0.2.2:8000/` (aucune option nécessaire). Sur un téléphone branché en USB, utiliser les commandes ci-dessus.
- Les écrans simulés ne servent qu'aux démonstrations sans serveur : ajouter `-Pmock=true`.
- Un APK construit avant le commit « Debug : serveur réel par défaut » est en mode simulé : faire `git pull`, puis reconstruire et réinstaller l'application.
- Message « Écran introuvable » : un autre programme occupe le port, ou l'adresse ne correspond pas au serveur lancé.

Tests de l'application : `./gradlew :tests:unitTest`.

## Parcours de test
1. Créer un compte propriétaire, ajouter un bien et son état des lieux.
2. Ajouter un locataire (nom, téléphone, mot de passe) et créer le contrat.
3. Faire signer le propriétaire puis le locataire (déconnexion entre les deux).
4. Côté locataire : déclarer un ou plusieurs loyers. Côté propriétaire : confirmer ou refuser.

## Limites du POC
Pas de paiement en ligne, pas de mot de passe oublié, texte du contrat à faire relire par un juriste avant tout usage réel, configuration de développement uniquement.
