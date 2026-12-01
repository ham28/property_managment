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
```bash
cd mobile
./gradlew :app:assembleDebug -Pmock=false -PbaseUrl=http://localhost:8000/
adb reverse tcp:8000 tcp:8000
adb install -r app/build/outputs/apk/debug/app-debug.apk
./gradlew :tests:unitTest
```
Par défaut, le debug utilise des écrans simulés (`-Pmock=true`), sans serveur.

## Parcours de test
1. Créer un compte propriétaire, ajouter un bien et son état des lieux.
2. Ajouter un locataire (nom, téléphone, mot de passe) et créer le contrat.
3. Faire signer le propriétaire puis le locataire (déconnexion entre les deux).
4. Côté locataire : déclarer un ou plusieurs loyers. Côté propriétaire : confirmer ou refuser.

## Limites du POC
Pas de paiement en ligne, pas de mot de passe oublié, texte du contrat à faire relire par un juriste avant tout usage réel, configuration de développement uniquement.
