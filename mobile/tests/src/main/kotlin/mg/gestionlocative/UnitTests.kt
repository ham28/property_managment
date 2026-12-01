package mg.gestionlocative

import java.io.IOException
import kotlin.io.path.createTempDirectory
import kotlinx.serialization.json.*
import mg.gestionlocative.core.*
import mg.gestionlocative.sdui.*

private fun parser() {
    val screen = parseScreen("""{"schema_version":1,"elements":[false,{"type":"nouveau"},{"type":"card","title":"Un bien"}]}""")
    check(screen.tabs.isEmpty() && screen.title.isEmpty())
    check(screen.elements.size == 1 && screen.elements.first().string("subtitle") == null)
    val nested = Json.parseToJsonElement("""[{"type":"nouveau"},{"type":"text","value":"Bonjour"}]""").jsonArray
    check(nested.elements().single().string("value") == "Bonjour")
    check(Json.parseToJsonElement("""{"type":"inconnue"}""").jsonObject.action() == null)
}

private fun formErrors() {
    val failure = parseFormResult("""{"ok":false,"message":"Vérifiez le formulaire.","errors":{"phone":"Téléphone invalide."}}""")
    check(!failure.ok && failure.errors == mapOf("phone" to "Téléphone invalide.") && failure.next == null)
    val success = parseFormResult("""{"ok":true,"message":"Enregistré.","next":{"type":"refresh"}}""")
    check(success.ok && success.errors.isEmpty() && success.next == Action.Refresh)
}

private fun versionEleven() {
    val screen = parseScreen("""{
        "schema_version":1,"title":"Ajouter un bien","subtitle":"Exemple","layout":"centered",
        "elements":[{"type":"steps"},{"type":"switcher"},{"type":"inconnu"},
          {"type":"form","fields":[{"type":"row","fields":[
            {"key":"amount","type":"money"},{"key":"furnished","type":"switch"},{"key":"bad","type":"inconnu"}]},
            {"key":"reason","type":"textarea"},{"type":"chips","fills":"reason","items":["Preuve illisible"]},
            {"key":"bad","type":"inconnu"}]}]}""")
    check(screen.centered && screen.subtitle == "Exemple")
    check(screen.elements.map { it.type() } == listOf("steps", "switcher", "form"))
    val fields = screen.elements.last().formFields()
    check(fields.map { it.type() } == listOf("row", "textarea", "chips"))
    val inputs = fields.inputFields()
    check(inputs.map { it.type() } == listOf("money", "switch", "textarea"))
    check(inputs[0].inputValue("650 000") == JsonPrimitive(650000))
    check(inputs[1].inputValue("false") == JsonPrimitive(false))
    val values = mutableMapOf<String, String>()
    check(fillChip(inputs, fields.last(), "Preuve illisible", values) == "reason")
    check(values == mapOf("reason" to "Preuve illisible"))
    check(fillChip(inputs, fields.last(), "Valeur inconnue", values) == null)
    check(Json.parseToJsonElement("""{"type":"logout"}""").jsonObject.action() == Action.Logout)
    check(Json.parseToJsonElement("""{"type":"share","text":"Code 482913"}""").jsonObject.action()
        == Action.Share("Code 482913"))
}

private fun versionThirteen() {
    val screen = parseScreen("""{
        "schema_version":1,
        "navigation":{"type":"tabs","items":[
          {"target":"/api/ui/loyers","badge":{"label":"2","tone":"error"}},
          {"target":"/api/ui/compte","badge":{"label":"","tone":"neutral"}}]},
        "elements":[
          {"type":"alert","tone":"error","title":"Paiement refusé","text":"Preuve illisible",
           "action":{"type":"navigate","target":"/api/ui/loyers/5/declarer","label":"Déclarer à nouveau"}},
          {"type":"card","tone":"warning"},{"type":"text","tone":"success"},{"type":"inconnu"},
          {"type":"form","fields":[{"type":"checklist","key":"rent_dues","required":true,
            "value":[5],"total_label":"Total à payer","options":[
              {"value":5,"label":"Novembre","amount":650000},{"value":"6","label":"Décembre","amount":650000}]}]}]}""")
    val (alert, card, text, form) = screen.elements
    check(screen.elements.map { it.type() } == listOf("alert", "card", "text", "form"))
    check(alert.string("title") == "Paiement refusé" && alert.string("text") == "Preuve illisible")
    check(alert.string("tone") == "error" && alert.obj("action")?.action() == Action.Navigate("/api/ui/loyers/5/declarer"))
    check(card.string("tone") == "warning" && text.string("tone") == "success")
    check(screen.tabs[0].obj("badge")?.string("label") == "2")
    check(screen.tabs[0].obj("badge")?.string("tone") == "error")
    check(screen.tabs[1].obj("badge")?.string("label") == "")

    val field = form.formFields().inputFields().single()
    check(field.type() == "checklist" && field.flag("required") && field.string("total_label") == "Total à payer")
    val options = field.checkOptions()
    val initial = field.array("value").toSet()
    check(checklistTotal(options, initial) == "650 000 Ar")
    val checked = initial + JsonPrimitive("6")
    check(checklistTotal(options, checked) == "1 300 000 Ar")
    check(checklistValue(options, checked).toString() == """[5,"6"]""")
    val unchecked = checked - JsonPrimitive(5)
    check(checklistTotal(options, unchecked) == "650 000 Ar")
    check(checklistValue(options, unchecked).toString() == """["6"]""")
    check(checklistTotal(options, emptySet()) == "0 Ar")
    check(checklistValue(options, setOf(JsonPrimitive(99))).isEmpty())
}

private fun cardActions() {
    val card = Json.parseToJsonElement("""{
        "type":"card","action":{"type":"navigate","target":"/api/ui/biens/1"},
        "buttons":[
          {"type":"button","label":"Confirmer","variant":"primary",
           "action":{"type":"confirm","message":"Confirmer ce paiement ?","then":
                     {"type":"submit","endpoint":"/api/paiements/3/confirmer","method":"POST"}}},
          {"type":"button","label":"Refuser","variant":"danger_outline",
           "action":{"type":"navigate","target":"/api/ui/paiements/3/refuser"}},
          {"type":"button","action":{"type":"inconnue"}}]}""").jsonObject
    val buttons = card.cardButtons()
    check(buttons.map { it.string("label") } == listOf("Confirmer", "Refuser"))
    check(buttons.map { it.string("variant") } == listOf("primary", "danger_outline"))
    val confirm = buttons[0].obj("action")?.action() as Action.Confirm
    check(confirm.message == "Confirmer ce paiement ?")
    check(confirm.resolve(false) == null)
    check(confirm.resolve(true) == Action.Submit("/api/paiements/3/confirmer"))
    check(buttons[1].obj("action")?.action() == Action.Navigate("/api/ui/paiements/3/refuser"))
    check(card.obj("action")?.action() == Action.Navigate("/api/ui/biens/1"))
}

private fun money() {
    check(formatMoney("650000") == "650 000")
    check(formatMoney("-1234567") == "-1 234 567" && formatMoney("") == "")
    check(parseMoney("650 000") == 650000L && parseMoney("650\u202f000") == 650000L)
    check(parseMoney("6,50") == null && parseMoney("9223372036854775808") == null)
}

private fun activeTabs() {
    val root = parseScreen("""{"schema_version":1,"navigation":{"type":"tabs","items":[
        {"target":"/api/ui/biens"},{"target":"/api/ui/loyers"},{"label":"Incomplet"}]}}""")
    check(activeTab(HOME, root.tabs) == "/api/ui/biens")
    check(activeTab("/api/ui/loyers", root.tabs) == "/api/ui/loyers")
    check(activeTab("/api/ui/biens/1", root.tabs) == null && activeTab(HOME, emptyList()) == null)
    val tenant = parseScreen("""{"schema_version":1,"navigation":{"type":"tabs","items":[{"target":"/api/ui/mon-loyer"}]}}""")
    check(activeTab(HOME, tenant.tabs) == "/api/ui/mon-loyer")
}

private fun versionTwelve() {
    val screen = parseScreen("""{
        "schema_version":1,"layout":"focused",
        "navigation":{"type":"tabs","active":"/api/ui/biens","items":[{"target":"/api/ui/biens"}]},
        "elements":[
          {"type":"link","label":"Voir le contrat","action":{"type":"navigate","target":"/api/ui/biens"}},
          {"type":"form","fields":[{"type":"list","key":"clauses","value":["Une clause"]}]},
          {"type":"pdf_viewer","url":"/api/leases/1/pdf","filename":"contrat-bail-1.pdf","exportable":true},
          {"type":"inconnu"}]}""")
    check(screen.focused)
    check(screen.elements.map { it.type() } == listOf("link", "form", "pdf_viewer"))
    check(screen.elements.first().obj("action")?.action() == Action.Navigate("/api/ui/biens"))
    check(screen.elements[1].formFields().inputFields().single().labels("value") == listOf("Une clause"))
    check(screen.elements.last().flag("exportable") && screen.elements.last().string("filename") == "contrat-bail-1.pdf")
    check(activeTab("/api/ui/biens/1/modifier", screen.tabs, screen.active) == "/api/ui/biens")
    check(activeTab("/api/ui/biens", screen.tabs, "/api/ui/inconnu") == "/api/ui/biens")
    check(listValue(listOf("  Première clause ", "", "  ", "Deuxième clause")).toString()
        == """["Première clause","Deuxième clause"]""")
}

private fun photoPreview() {
    val files = mutableMapOf<String, Attachment>()
    val original = Attachment(java.io.File("camera.jpg"), "image/jpeg")
    val replacement = Attachment(java.io.File("galerie.png"), "image/png")
    files.setAttachment("photo", original)
    check(files["photo"] == original)
    files.setAttachment("photo", replacement)
    check(files["photo"] == replacement)
    files.setAttachment("photo", null)
    check("photo" !in files)
}

private fun logout() {
    val directory = createTempDirectory("sdui-session").toFile()
    try {
        var token: String? = "ancienne"
        val storage = SessionStorage(directory, { token }, { token = it }, { it ?: "public" })
        storage.screen(HOME, token) { Reply(200, "Écran privé", "v1") }
        val oldQueue = storage.queue(token)
        val photo = directory.resolve("photo.png").apply { writeText("preuve") }
        val pending = Submission("/paiement", "POST", buildJsonObject {},
            mapOf("preuve" to Attachment(photo, "image/png")))
        oldQueue.enqueue(pending)
        storage.logout()
        check(token == null && !directory.resolve("ecrans").exists() && !directory.resolve("file").exists())
        check(runCatching { oldQueue.enqueue(pending) }.isFailure)
        check(runCatching { storage.queue("ancienne") }.isFailure)
        check(runCatching { storage.screen(HOME, "ancienne") { error("Ancienne session") } }.isFailure)
        storage.token = "ancienne"
        storage.queue(token).replay({ error("Ancienne soumission") })
        storage.screen(HOME, token) { etag -> check(etag == null); Reply(200, "Nouvelle session") }
    } finally {
        directory.deleteRecursively()
    }
}

private fun etag() {
    val directory = createTempDirectory("sdui-cache").toFile()
    try {
        val cache = ScreenCache(directory)
        check(cache.read("/api/ui/home") {
            check(it == null)
            Reply(200, "Écran initial", "v1")
        }.body == "Écran initial")
        check(ScreenCache(directory).read("/api/ui/home") {
            check(it == "v1")
            Reply(304, "")
        } == Reply(200, "Écran initial", "v1"))
        check(cache.read("/api/ui/home") { throw IOException() }.body == "Écran initial")
    } finally {
        directory.deleteRecursively()
    }
}

private fun queue() {
    val directory = createTempDirectory("sdui-file").toFile()
    try {
        val queue = OfflineQueue(directory.resolve("file"))
        val photo = directory.resolve("photo.jpg").apply { writeText("Exemple de pièce jointe") }
        queue.enqueue(Submission("/api/exemple", "PUT", buildJsonObject { put("titre", "Photo") },
            mapOf("photo" to Attachment(photo, "image/jpeg"))))
        photo.delete()
        queue.replay({ throw IOException() })
        var sent = 0
        val restored = OfflineQueue(directory.resolve("file"))
        restored.replay({
            check(it.method == "PUT" && it.endpoint == "/api/exemple")
            check(it.values.string("titre") == "Photo")
            check(it.files.getValue("photo").file.extension == "jpg")
            check(it.files.getValue("photo").file.readText() == "Exemple de pièce jointe")
            sent++
            Reply(200, "{}")
        })
        restored.replay({ error("La demande a déjà été rejouée.") })
        check(sent == 1)
    } finally {
        directory.deleteRecursively()
    }
}

fun main() {
    val tests = listOf("Parseur" to ::parser, "SDUI v1.1 et puces" to ::versionEleven,
        "SDUI v1.2 et listes" to ::versionTwelve, "SDUI v1.3 et checklist" to ::versionThirteen,
        "Actions de carte et confirmation" to ::cardActions, "Aperçu photo" to ::photoPreview,
        "Montants" to ::money, "Onglet actif" to ::activeTabs, "Déconnexion" to ::logout,
        "Erreurs de formulaire" to ::formErrors, "Cache ETag" to ::etag, "File hors ligne" to ::queue)
    tests.forEach { (name, run) ->
        run()
        println("$name — OK")
    }
    println("${tests.size} tests réussis.")
}
