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
## Ajouts v1.1 (compatibles : un client ignore ce qu'il ne connaît pas)

Écran : "subtitle" (sous le titre) ; "layout":"centered" (contenu centré verticalement : connexion, code d'invitation).
Navigation : "navigation":{"type":"tabs","items":[{label,icon,target}]} uniquement sur les écrans racine des onglets ; tous les autres écrans ont "navigation":null et AUCUN bouton retour dans le contenu (retour = geste ou bouton retour du téléphone). Un formulaire a "cancel".
Éléments :
- text.variant : + label (titre de section en petit)
- button : + variant danger ; "pinned":true = bouton fixé en bas de l'écran
- card : + amount (montant affiché en grand) ; "buttons":[button] ; badge.tone = success|warning|error|neutral
- steps {title, items[]}
- switcher {label, options:[{label,target,selected}]} : choisir une option remplace l'écran par target
- chips {fills:"<key>", items[]} (dans form.fields) : toucher une puce écrit son texte dans le champ <key>
Champs (form.fields) : + placeholder ; types + money (entier, affiché "650 000", envoyé entier), switch (booléen), row {fields:[2 champs côte à côte]}
Formulaire : "cancel":{"label":"Annuler"} (action retour) ; submit.tone = primary|danger ; submit et cancel sont fixés en bas de l'écran.
Actions : + logout (efface jeton, cache et file locale, puis remplace tout par /api/ui/login) ; share {text} (partage système).
Icônes : home, money, user, file, building, camera, plus, check, warning.

## Ajouts v1.2 (remplacent la règle « navigation null » de la v1.1)

Navigation : "navigation":{"type":"tabs","active":"<target de l'onglet courant>","items":[...]} sur TOUS les écrans connectés, formulaires compris. "layout":"focused" = écran sans barre d'onglets (connexion, inscription, signature). La barre se masque quand le clavier est ouvert.
Éléments : link {label, action} (lien texte discret, pas un bouton) ; pdf_viewer {url, filename, exportable} : toutes les pages affichées comme images défilantes + boutons « Enregistrer le PDF » et « Partager » ; photo_picker : aperçu de la photo (capturée ou choisie) avec « Changer la photo » et « Retirer ».
Champ list : {"type":"list","key","label","item_placeholder","add_label","suggestions":[...],"value":[...]} lignes de texte (ajouter, supprimer, toucher une suggestion ajoute une ligne) ; envoyé comme tableau JSON de chaînes, lignes vides ignorées.
Réponse de soumission : "message" affiché en bandeau bref.

## Ajouts v1.3

Éléments : alert {tone: error|warning|success|neutral, title, text, action?} = bandeau coloré bien visible avec icône (rouge pour error) ; card.tone (mêmes valeurs) = bordure et fond teintés ; text.tone = error|success colore un texte.
Champ checklist : {"type":"checklist","key","label","options":[{"value","label","amount"}],"value":[valeurs cochées],"total_label":"Total à payer"} = cases à cocher ; avec total_label, affiche en direct la somme des amount cochés (format « 1 300 000 Ar ») ; envoyé comme tableau JSON des value cochées ; au moins une case si required.
Navigation : items[].badge = {"label":"2","tone":"error"} = pastille sur l'onglet (label vide = simple point).

## Ajouts v1.4

Les boutons `card.buttons` occupent une seule rangée à largeurs égales dans la carte. Une carte avec `action` affiche un chevron. `button.variant: danger_outline` utilise un contour et un libellé de couleur danger. L'action `submit {endpoint, method: POST}` envoie un objet JSON vide et traite la réponse comme celle d'un formulaire. Si elle est placée dans `confirm.then`, elle est exécutée après validation du dialogue.

## Ajouts v1.5

Éléments :
- bar_chart {title, subtitle?, bars:[{label, value (0-100), tone: success|warning|error|neutral}]} : barres verticales, valeur en % au-dessus de chaque barre.
- stacked_bar {title, segments:[{label, value, tone}]} : une barre proportionnelle + légende « label valeur · … ».
- table {columns:[texte], rows:[{title, subtitle?, cells:[{symbol: paid|pending|late|none}], action?}], legend:[{symbol,label}]} : une pastille par case (✓ paid, … pending, ! late, – none), ligne touchable.
- filters {options:[{label,target,selected}]} : puces de filtre ; toucher une puce remplace l'écran par target.
- sort {label, options:[{label,target,selected}]} : menu de tri ; choisir remplace l'écran par target.
- card.progress {value 0-100} : barre de progression dans la carte.
Champs (form.fields) : segmented {key,label,options:[{value,label}],value} ; visible_when {"key":"<champ>","equals":"<valeur>"} sur n'importe quel champ ou élément de formulaire (masqué et non envoyé quand la condition est fausse) ; photo_picker utilisable dans une row (version compacte avec aperçu).
Actions : call {phone} (ouvre le numéroteur), sms {phone, text} (ouvre les SMS avec le texte prérempli).
Boutons : deux boutons pinned consécutifs forment une rangée fixée en bas, de largeur égale.
Image : image {url} avec jeton ; toucher ouvre l'image en plein écran avec zoom.
Une rangée d’images dans le contenu utilise row {children:[image, image]}. Un photo_picker peut fournir image_url pour l’aperçu de la photo enregistrée, à charger avec le jeton du serveur.
Icône : + chart.

## Ajouts v1.6
Champs (form.fields) : pattern (expression régulière appliquée à la valeur sans espaces superflus) et pattern_message (texte d'erreur), vérifiés par le client avant l'envoi et toujours par le serveur ; strip_spaces:true retire les espaces avant vérification et envoi.
photo_picker : upload {"endpoint","method"} : dès que la photo est choisie, le client l'envoie tout de suite (multipart, champ « file ») et garde l'aperçu ; preview_url : aperçu fourni par le serveur au retour sur l'écran. La clé n'est plus envoyée avec le formulaire.
Actions : navigate accepte "reset":true (vide la pile et affiche target comme écran racine) ; back accepte "count":n (revient de n écrans).

## Ajouts v1.7
table : la première colonne (nom + sous-titre) reste fixe à gauche ; les autres colonnes (et leur en-tête) défilent horizontalement ensemble. L'ordre des colonnes est celui envoyé par le serveur.

## Ajouts v1.8
Toute action de type submit (form.submit ou button.action) peut porter :
- offline_queue:true : hors réseau, l'action est mise en file locale puis rejouée au retour du réseau ; les actions sans cet indicateur échouent normalement.
- request_id : UUID que le client ajoute au corps de la requête ; le serveur ignore toute répétition du même request_id (rejeu sans doublon). Il est ajouté automatiquement, pas dans le formulaire.
- optimistic : liste d'opérations {"path":"<JSON Pointer>","value":<valeur>} appliquées au JSON de l'écran en cache dès la mise en file, pour un affichage immédiat. Le client les retire si le serveur répond 4xx, et les remplace par les données serveur après synchronisation. Le serveur reste seul juge de l'état réel.
Statut d'un élément en file : en attente, envoyé, refusé (avec le message serveur). L'écran « Modifications en attente » liste ces éléments et propose « Corriger » ou « Supprimer ».
Interdit hors ligne : première connexion, inscription (aucun écran en cache).

## Ajouts v1.9
table : colonnes en ordre chronologique croissant (mois passés à gauche, mois courant, puis mois futurs ayant un paiement en attente ou confirmé ; jamais de mois futur vide).
focus_column : index (base 0) de la colonne de données du mois courant, la première colonne après la colonne fixe. Au premier affichage du tableau, le client fait défiler horizontalement pour amener cette colonne juste après la colonne fixe ; il ne ré-ancre ni à chaque recomposition ni après un défilement manuel. Champ optionnel : un client qui l'ignore conserve le comportement de la v1.7.
