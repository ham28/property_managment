# Contrat SDUI v1

Principe : le serveur dit QUOI afficher, jamais le style (aucune couleur, taille ni police dans le JSON). Le client associe chaque type à un composable. Toute la logique métier reste côté serveur.

## Requêtes
- GET /api/ui/<chemin> renvoie un écran. En-têtes : Authorization: Token <t> (sauf /api/ui/login et /api/ui/register), X-Schema: 1, If-None-Match (ETag, 304 si inchangé).
- Soumission : POST ou PUT sur form.submit.endpoint (JSON, ou multipart si fichier).
  - 200 : {"ok":true,"message":"...","next":<action>|null}
  - 400 : {"ok":false,"message":"...","errors":{"<key>":"msg"}}

## Écran
{"schema_version":1,"screen":"id","title":"...","navigation":{"type":"tabs","items":[{"label":"","icon":"","target":"/api/ui/..."}]}|null,"elements":[...]}

## Éléments (champ "type")
- container {children[]}
- text {value, variant: title|subtitle|body|caption}
- button {label, variant: primary|secondary|danger, action}
- card {title, subtitle?, lines[]?, badge?{label,tone: success|warning|error|neutral}, image_url?, action?}
- list {items[card], empty_text}
- image {url, alt}
- divider {}
- progress {value 0-100, label?}
- menu {items[{label,icon,action}]}
- form {id, fields[], submit{label,endpoint,method,offline_queue:bool}}
- signature_pad {key,label,required}   (natif)
- photo_picker {key,label,required}    (natif)
- pdf_viewer {url, sha256?}            (natif)

Champ de formulaire : {key,label,type: text|number|date|select|textarea|phone|password, required, options?[{value,label}], value?, hint?}

## Actions (champ "type")
navigate {target}, back, refresh, open_pdf {url}, confirm {message, then:<action>}

## Règles
- Élément ou action inconnu : ignorer sans erreur. schema_version n'augmente qu'en cas de rupture.
- Icônes symboliques : home, building, user, file, money, camera, plus, check, warning. Inconnue : aucune icône.
- Hors-ligne : GET servi depuis le cache si pas de réseau ; un form avec offline_queue=true est mis en file locale puis rejoué.
- Dates ISO 8601, montants entiers (devise unique configurable, Ariary par défaut à confirmer), libellés en français.