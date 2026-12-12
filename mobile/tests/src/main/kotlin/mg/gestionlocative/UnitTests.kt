package mg.gestionlocative

import java.io.File
import java.io.IOException
import kotlin.io.path.createTempDirectory
import kotlinx.serialization.json.*
import mg.gestionlocative.core.*
import mg.gestionlocative.sdui.*

private fun parser() {
        val screen =
                parseScreen(
                        """{"schema_version":1,"elements":[false,{"type":"nouveau"},{"type":"card","title":"Un bien"}]}"""
                )
        check(screen.tabs.isEmpty() && screen.title.isEmpty())
        check(screen.elements.size == 1 && screen.elements.first().string("subtitle") == null)
        val nested =
                Json.parseToJsonElement(
                                """[{"type":"nouveau"},{"type":"text","value":"Bonjour"}]"""
                        )
                        .jsonArray
        check(nested.elements().single().string("value") == "Bonjour")
        check(Json.parseToJsonElement("""{"type":"inconnue"}""").jsonObject.action() == null)
}

private fun formErrors() {
        val failure =
                parseFormResult(
                        """{"ok":false,"message":"Vérifiez le formulaire.","errors":{"phone":"Téléphone invalide."}}"""
                )
        check(
                !failure.ok &&
                        failure.errors == mapOf("phone" to "Téléphone invalide.") &&
                        failure.next == null
        )
        val success =
                parseFormResult("""{"ok":true,"message":"Enregistré.","next":{"type":"refresh"}}""")
        check(success.ok && success.errors.isEmpty() && success.next == Action.Refresh)
}

private fun serverMessages() {
        check(
                formMessage("""{"ok":false,"message":"Vérifiez le formulaire."}""") ==
                        "Vérifiez le formulaire."
        )
        check(formMessage("""{"ok":false,"detail":"Accès refusé."}""") == "Accès refusé.")
        check(
                formMessage("""{"ok":false,"errors":{"phone":"Téléphone invalide."}}""") ==
                        "Téléphone invalide."
        )
        check(
                formMessage("""{"ok":false,"errors":{"a":"Premier.","b":"Second."}}""") ==
                        "Premier. Second."
        )
        check(formMessage("""{"ok":false}""") == "La demande n’a pas abouti.")
        check(formMessage("Bad Gateway") == "La demande n’a pas abouti.")
        check(formMessage("") == "La demande n’a pas abouti.")
}

private fun versionEleven() {
        val screen =
                parseScreen(
                        """{
        "schema_version":1,"title":"Ajouter un bien","subtitle":"Exemple","layout":"centered",
        "elements":[{"type":"steps"},{"type":"switcher"},{"type":"inconnu"},
          {"type":"form","fields":[{"type":"row","fields":[
            {"key":"amount","type":"money"},{"key":"furnished","type":"switch"},{"key":"bad","type":"inconnu"}]},
            {"key":"reason","type":"textarea"},{"type":"chips","fills":"reason","items":["Preuve illisible"]},
            {"key":"bad","type":"inconnu"}]}]}"""
                )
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
        check(
                Json.parseToJsonElement("""{"type":"share","text":"Code 482913"}""")
                        .jsonObject
                        .action() == Action.Share("Code 482913")
        )
}

private fun versionThirteen() {
        val screen =
                parseScreen(
                        """{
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
              {"value":5,"label":"Novembre","amount":650000},{"value":"6","label":"Décembre","amount":650000}]}]}]}"""
                )
        val (alert, card, text, form) = screen.elements
        check(screen.elements.map { it.type() } == listOf("alert", "card", "text", "form"))
        check(
                alert.string("title") == "Paiement refusé" &&
                        alert.string("text") == "Preuve illisible"
        )
        check(
                alert.string("tone") == "error" &&
                        alert.obj("action")?.action() ==
                                Action.Navigate("/api/ui/loyers/5/declarer")
        )
        check(card.string("tone") == "warning" && text.string("tone") == "success")
        check(screen.tabs[0].obj("badge")?.string("label") == "2")
        check(screen.tabs[0].obj("badge")?.string("tone") == "error")
        check(screen.tabs[1].obj("badge")?.string("label") == "")

        val field = form.formFields().inputFields().single()
        check(
                field.type() == "checklist" &&
                        field.flag("required") &&
                        field.string("total_label") == "Total à payer"
        )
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
        val card =
                Json.parseToJsonElement(
                                """{
        "type":"card","action":{"type":"navigate","target":"/api/ui/biens/1"},
        "buttons":[
          {"type":"button","label":"Confirmer","variant":"primary",
           "action":{"type":"confirm","message":"Confirmer ce paiement ?","then":
                     {"type":"submit","endpoint":"/api/paiements/3/confirmer","method":"POST"}}},
          {"type":"button","label":"Refuser","variant":"danger_outline",
           "action":{"type":"navigate","target":"/api/ui/paiements/3/refuser"}},
          {"type":"button","action":{"type":"inconnue"}}]}"""
                        )
                        .jsonObject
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

private fun versionFifteen() {
        val screen =
                parseScreen(
                        """{
      "schema_version":1,"elements":[
        {"type":"bar_chart","bars":[{"label":"Mars","value":80,"tone":"success"}]},
        {"type":"stacked_bar","segments":[{"label":"Payé","value":3,"tone":"success"}]},
        {"type":"table","columns":["Mars"],"rows":[{"title":"Hery","cells":[{"symbol":"paid"}]}],
         "legend":[{"symbol":"paid","label":"Payé"},{"symbol":"late","label":"En retard"}]},
        {"type":"filters","options":[{"label":"Tous","target":"/api/ui/home","selected":true}]},
        {"type":"sort","options":[{"label":"Nom","target":"/api/ui/home"}]},
        {"type":"card","progress":{"value":60}},
        {"type":"row","children":[{"type":"image","url":"/api/dossiers/1/cin/recto"}]},
        {"type":"form","fields":[
          {"type":"segmented","key":"duration","value":"fixed","options":[{"value":"fixed"},{"value":"open"}]},
          {"type":"date","key":"end_date","value":"2027-01-01","required":true,
           "visible_when":{"key":"duration","equals":"fixed"}},
          {"type":"row","visible_when":{"key":"duration","equals":"open"},"fields":[
            {"type":"select","key":"months","value":2,"options":[{"value":2}]},
            {"type":"photo_picker","key":"photo","visible_when":{"key":"months","equals":2}}]},
          {"type":"text","value":"Renouvellement","visible_when":{"key":"duration","equals":"open"}}]},
        {"type":"inconnu"}]}"""
                )
        check(
                screen.elements.map { it.type() } ==
                        listOf(
                                "bar_chart",
                                "stacked_bar",
                                "table",
                                "filters",
                                "sort",
                                "card",
                                "row",
                                "form"
                        )
        )
        check(screen.elements[0].objects("bars").single().string("value") == "80")
        check(screen.elements[1].objects("segments").single().string("label") == "Payé")
        check(
                screen.elements[2].tableLegend() ==
                        listOf(TableMark.PAID to "Payé", TableMark.LATE to "En retard")
        )
        check(
                listOf("paid", "pending", "late", "none", "inconnu").map { tableMark(it).symbol } ==
                        listOf("✓", "…", "!", "–", "–")
        )
        check(screen.elements[3].objects("options").single().flag("selected"))
        check(screen.elements[4].objects("options").single().string("target") == "/api/ui/home")
        check(screen.elements[5].obj("progress")?.string("value") == "60")
        check(screen.elements[6].children().single().type() == "image")
        val fields = screen.elements.last().formFields()
        val fixed = fields.visibleFormFields(emptyMap())
        check(fixed.inputFields().map { it.string("key") } == listOf("duration", "end_date"))
        check(fixed.first().type() == "segmented")
        check(fixed.last().obj("visible_when")?.string("equals") == "fixed")
        val open = fields.visibleFormFields(mapOf("duration" to "open", "end_date" to "2028-01-01"))
        check(open.last().string("value") == "Renouvellement")
        check(open.inputFields().map { it.string("key") } == listOf("duration", "months", "photo"))
        val payload = buildJsonObject {
                open.inputFields().filter { it.type() !in captureTypes }.forEach { field ->
                        put(
                                requireNotNull(field.string("key")),
                                field.inputValue(field.string("value").orEmpty())
                        )
                }
        }
        check(!payload.containsKey("end_date") && payload["months"] == JsonPrimitive(2))
        check(
                fields.visibleFormFields(mapOf("duration" to "open", "months" to "1"))
                        .inputFields()
                        .none { it.string("key") == "photo" }
        )
}

private fun contactAndPinned() {
        val action =
                Json.parseToJsonElement("""{"type":"call","phone":"034 00 000 02"}""")
                        .jsonObject
                        .action()
        check(action == Action.Call("034 00 000 02"))
        check(contactUri("034 00 000 02") == "tel:0340000002")
        val sms =
                Json.parseToJsonElement(
                                """{"type":"sms","phone":"+261 34 00 000 02","text":"À payer & bientôt ?"}"""
                        )
                        .jsonObject
                        .action() as
                        Action.Sms
        check(
                contactUri(sms.phone, sms.text) ==
                        "smsto:+261340000002?body=%C3%80%20payer%20%26%20bient%C3%B4t%20%3F"
        )
        check(contactUri("034?body=x") == null)
        val screen =
                parseScreen(
                        """{"schema_version":1,"elements":[
      {"type":"button","label":"Valider","pinned":true,"action":{"type":"confirm","message":"Valider ?",
       "then":{"type":"submit","method":"POST","endpoint":"/api/dossiers/1/valider"}}},
      {"type":"button","label":"Refuser","pinned":true,"action":{"type":"navigate","target":"/api/ui/refuser"}},
      {"type":"text","value":"Séparation"},
      {"type":"button","label":"Fermer","pinned":true,"action":{"type":"back"}}]}"""
                )
        val rows = screen.elements.pinnedRows()
        check(
                rows.map { row -> row.map { it.string("label") } } ==
                        listOf(listOf("Valider", "Refuser"), listOf("Fermer"))
        )
        check(rows[0][0].obj("action")?.action() is Action.Confirm)
        check(rows[0][1].obj("action")?.action() == Action.Navigate("/api/ui/refuser"))
}

private fun money() {
        check(formatMoney("650000") == "650 000")
        check(formatMoney("-1234567") == "-1 234 567" && formatMoney("") == "")
        check(parseMoney("650 000") == 650000L && parseMoney("650\u202f000") == 650000L)
        check(parseMoney("6,50") == null && parseMoney("9223372036854775808") == null)
}

private fun activeTabs() {
        val root =
                parseScreen(
                        """{"schema_version":1,"navigation":{"type":"tabs","items":[
        {"target":"/api/ui/biens"},{"target":"/api/ui/loyers"},{"label":"Incomplet"}]}}"""
                )
        check(activeTab(HOME, root.tabs) == "/api/ui/biens")
        check(activeTab("/api/ui/loyers", root.tabs) == "/api/ui/loyers")
        check(
                activeTab("/api/ui/biens/1", root.tabs) == null &&
                        activeTab(HOME, emptyList()) == null
        )
        val tenant =
                parseScreen(
                        """{"schema_version":1,"navigation":{"type":"tabs","items":[{"target":"/api/ui/mon-loyer"}]}}"""
                )
        check(activeTab(HOME, tenant.tabs) == "/api/ui/mon-loyer")
}

private fun versionTwelve() {
        val screen =
                parseScreen(
                        """{
        "schema_version":1,"layout":"focused",
        "navigation":{"type":"tabs","active":"/api/ui/biens","items":[{"target":"/api/ui/biens"}]},
        "elements":[
          {"type":"link","label":"Voir le contrat","action":{"type":"navigate","target":"/api/ui/biens"}},
          {"type":"form","fields":[{"type":"list","key":"clauses","value":["Une clause"]}]},
          {"type":"pdf_viewer","url":"/api/leases/1/pdf","filename":"contrat-bail-1.pdf","exportable":true},
          {"type":"inconnu"}]}"""
                )
        check(screen.focused)
        check(screen.elements.map { it.type() } == listOf("link", "form", "pdf_viewer"))
        check(screen.elements.first().obj("action")?.action() == Action.Navigate("/api/ui/biens"))
        check(
                screen.elements[1].formFields().inputFields().single().labels("value") ==
                        listOf("Une clause")
        )
        check(
                screen.elements.last().flag("exportable") &&
                        screen.elements.last().string("filename") == "contrat-bail-1.pdf"
        )
        check(activeTab("/api/ui/biens/1/modifier", screen.tabs, screen.active) == "/api/ui/biens")
        check(activeTab("/api/ui/biens", screen.tabs, "/api/ui/inconnu") == "/api/ui/biens")
        check(
                listValue(listOf("  Première clause ", "", "  ", "Deuxième clause")).toString() ==
                        """["Première clause","Deuxième clause"]"""
        )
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
                val storage =
                        SessionStorage(directory, { token }, { token = it }, { it ?: "public" })
                storage.screen(HOME, token) { Reply(200, "Écran privé", "v1") }
                val oldQueue = storage.queue(token)
                val photo = directory.resolve("photo.png").apply { writeText("preuve") }
                val pending =
                        Submission(
                                "/paiement",
                                "POST",
                                buildJsonObject {},
                                mapOf("preuve" to Attachment(photo, "image/png"))
                        )
                oldQueue.enqueue(pending)
                storage.logout()
                check(
                        token == null &&
                                !directory.resolve("ecrans").exists() &&
                                !directory.resolve("file").exists()
                )
                check(runCatching { oldQueue.enqueue(pending) }.isFailure)
                check(runCatching { storage.queue("ancienne") }.isFailure)
                check(
                        runCatching {
                                        storage.screen(HOME, "ancienne") {
                                                error("Ancienne session")
                                        }
                                }
                                .isFailure
                )
                storage.token = "ancienne"
                storage.queue(token).replay({ error("Ancienne soumission") })
                storage.screen(HOME, token) { etag ->
                        check(etag == null)
                        Reply(200, "Nouvelle session")
                }
        } finally {
                directory.deleteRecursively()
        }
}

private fun etag() {
        val directory = createTempDirectory("sdui-cache").toFile()
        try {
                val cache = ScreenCache(directory)
                check(
                        cache
                                .read("/api/ui/home") {
                                        check(it == null)
                                        Reply(200, "Écran initial", "v1")
                                }
                                .body == "Écran initial"
                )
                check(
                        ScreenCache(directory).read("/api/ui/home") {
                                check(it == "v1")
                                Reply(304, "")
                        } == Reply(200, "Écran initial", "v1")
                )
                check(cache.read("/api/ui/home") { throw IOException() }.body == "Écran initial")
        } finally {
                directory.deleteRecursively()
        }
}

private fun queue() {
        val directory = createTempDirectory("sdui-file").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                val photo =
                        directory.resolve("photo.jpg").apply {
                                writeText("Exemple de pièce jointe")
                        }
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "PUT",
                                buildJsonObject {
                                        put("titre", "Photo")
                                        put("request_id", "cle-1")
                                },
                                mapOf("photo" to Attachment(photo, "image/jpeg"))
                        )
                )
                check(queue.pendingCount() == 1)
                photo.delete()
                queue.replay({ throw IOException() })
                check(queue.pendingCount() == 1)
                var sent = 0
                val restored = OfflineQueue(directory.resolve("file"))
                restored.replay({
                        check(it.method == "PUT" && it.endpoint == "/api/exemple")
                        check(it.values.string("titre") == "Photo")
                        check(it.values.string("request_id") == "cle-1")
                        check(it.files.getValue("photo").file.extension == "jpg")
                        check(
                                it.files.getValue("photo").file.readText() ==
                                        "Exemple de pièce jointe"
                        )
                        sent++
                        Reply(200, "{}")
                })
                check(restored.pendingCount() == 0)
                restored.replay({ error("La demande a déjà été rejouée.") })
                check(sent == 1)
        } finally {
                directory.deleteRecursively()
        }
}

private fun offlineFailure() {
        val directory = createTempDirectory("sdui-file").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("titre", "Unique") }
                        )
                )
                check(queue.pendingCount() == 1)
                check(queue.replay({ Reply(500, "") }) && queue.pendingCount() == 1)
                check(!queue.replay({ Reply(409, "") }) && queue.pendingCount() == 1)
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("mois", JsonArray(listOf(JsonPrimitive(5)))) }
                        )
                )
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("mois", JsonArray(listOf(JsonPrimitive(6)))) }
                        )
                )
                check(queue.pendingCount() == 3)
                check(queue.queued()["/api/exemple"]?.get("mois") == setOf("5", "6"))
                var calls = 0
                check(
                        !queue.replay({
                                calls++
                                Reply(400, """{"ok":false}""")
                        })
                )
                check(calls == 2 && queue.pendingCount() == 3)
        } finally {
                directory.deleteRecursively()
        }
}

private fun queueRejected() {
        val directory = createTempDirectory("sdui-refuse").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/loyers/declarer",
                                "POST",
                                buildJsonObject { put("request_id", "a") }
                        )
                )
                var calls = 0
                check(
                        !queue.replay({
                                calls++
                                Reply(400, """{"ok":false,"message":"Preuve illisible."}""")
                        })
                )
                check(calls == 1 && queue.pendingCount() == 1)
                val item = queue.items().single()
                check(item.state == "error" && item.message == "Preuve illisible.")
                check(
                        !queue.replay({
                                calls++
                                Reply(200, "{}")
                        }) && calls == 1
                )
                check(queue.pendingCount() == 1)
                check(queue.delete(item.id) && queue.pendingCount() == 0)
        } finally {
                directory.deleteRecursively()
        }
}

private fun queueItems() {
        val directory = createTempDirectory("sdui-items").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                val photo = directory.resolve("cin.jpg").apply { writeText("recto") }
                queue.enqueue(
                        Submission(
                                "/api/loyers/declarer",
                                "POST",
                                buildJsonObject { put("request_id", "a") }
                        )
                )
                queue.enqueue(
                        Submission(
                                "/api/mon-dossier/cin/recto",
                                "POST",
                                JsonObject(emptyMap()),
                                mapOf("file" to Attachment(photo, "image/jpeg"))
                        )
                )
                val labels = queue.items().map(QueueItem::label).toSet()
                check(labels == setOf("Déclaration de loyer", "Photo de CIN (recto)"))
                check(
                        queue.items().all {
                                it.state == "pending" && it.message == null && it.created > 0
                        }
                )
                val declarer = queue.items().first { it.label == "Déclaration de loyer" }
                check(queue.delete(declarer.id) && queue.pendingCount() == 1)
                check(queue.items().single().label == "Photo de CIN (recto)")
                check(!queue.delete("inconnu"))
        } finally {
                directory.deleteRecursively()
        }
}

private fun cacheLimit() {
        val directory = createTempDirectory("sdui-limit").toFile()
        try {
                val cache = ScreenCache(directory, limit = 2)
                listOf("/api/ui/ecran1", "/api/ui/ecran2", "/api/ui/ecran3", "/api/ui/ecran4")
                        .forEachIndexed { index, path ->
                                val file = File(directory, sha256(path.toByteArray()))
                                file.writeText("""{"body":"$path","etag":"v1"}""")
                                check(file.setLastModified(1000L * (index + 1)))
                        }
                check(directory.listFiles().orEmpty().count { it.isFile } == 4)
                cache.read("/api/ui/nouveau") { Reply(200, "Nouveau", "v1") }
                val names =
                        directory.listFiles().orEmpty().filter { it.isFile }.map { it.name }.toSet()
                check(
                        names ==
                                setOf(
                                        sha256("/api/ui/nouveau".toByteArray()),
                                        sha256("/api/ui/ecran4".toByteArray())
                                )
                )
        } finally {
                directory.deleteRecursively()
        }
}

private fun preloadTargets() {
        val body =
                """{"schema_version":1,"navigation":{"type":"tabs","items":[
        {"target":"/api/ui/biens"},{"target":"/api/ui/compte"}]},
        "elements":[
          {"type":"card","action":{"type":"navigate","target":"/api/ui/biens/1"},
           "buttons":[{"type":"button","label":"Voir",
             "action":{"type":"navigate","target":"/api/ui/biens/1/locataires"}}]},
          {"type":"button","label":"Valider",
           "action":{"type":"submit","endpoint":"/api/dossiers/1/valider","method":"POST"}},
          {"type":"filters","options":[{"label":"Tous","target":"/api/ui/home"}]},
          {"type":"text","value":"/api/ui/inconnu"}]}"""
        val targets = Json.parseToJsonElement(body).screenTargets()
        check(
                targets.toSet() ==
                        setOf(
                                "/api/ui/biens",
                                "/api/ui/compte",
                                "/api/ui/biens/1",
                                "/api/ui/biens/1/locataires",
                                "/api/ui/home"
                        )
        )
        check("/api/dossiers/1/valider" !in targets)
}

private fun freshRequestId() {
        val first = requestId()
        val second = requestId()
        check(first != second && first.isNotBlank())
}

private fun photoSizing() {
        check(photoSampleSize(4000, 3000) == 2)
        check(photoSampleSize(3200, 1600) == 2)
        check(photoSampleSize(1600, 1200) == 1)
        check(photoSampleSize(200, 100) == 1)
}

private fun versionSixteen() {
        val field =
                Json.parseToJsonElement(
                                """{"type":"text","pattern":"[0-9]{12}",
        "pattern_message":"Douze chiffres.","strip_spaces":true}"""
                        )
                        .jsonObject
        check(field.preparedValue("012 345\u00a0678 901") == "012345678901")
        check(field.patternError("012 345 678 901") == null)
        check(field.patternError("012 345") == "Douze chiffres.")
        val photo =
                Json.parseToJsonElement(
                                """{"type":"photo_picker","key":"cin_recto",
        "upload":{"endpoint":"/api/mon-dossier/cin/recto","method":"POST"}}"""
                        )
                        .jsonObject
        val attachment = Attachment(java.io.File("recto.png"), "image/png")
        val send: (Submission) -> String = { request ->
                check(request.method == "POST" && request.endpoint == "/api/mon-dossier/cin/recto")
                check(request.files == mapOf("file" to attachment) && request.values.isEmpty())
                """{"ok":true,"preview_url":"/api/dossiers/1/cin/recto"}"""
        }
        val reply = send(photoSubmission(checkNotNull(photo.uploadEndpoint()), attachment))
        check(uploadPreview(200, reply) == "/api/dossiers/1/cin/recto")
        check(uploadPreview(400, reply) == null && uploadPreview(200, """{"ok":false}""") == null)
        val stack = listOf("/api/ui/home", "/api/ui/fiche", "/api/ui/dossier", "/api/ui/refuser")
        val reset =
                parseFormResult(
                        """{"ok":true,"next":{"type":"navigate","target":"/api/ui/mon-loyer","reset":true}}"""
                )
        check(stack.navigate(reset.next as Action.Navigate) == listOf("/api/ui/mon-loyer"))
        val back =
                parseFormResult("""{"ok":true,"next":{"type":"back","count":2}}""").next as
                        Action.Back
        check(stack.pop(back.count) == stack.take(2))
        check(stack.pop(99) == stack.take(1))
        check(parseFormResult("""{"ok":true,"next":{"type":"back"}}""").next == Action.Back())
}

private fun fixedTenantTableColumns() {
        val table =
                Json.parseToJsonElement(
                                """{"type":"table","columns":["Locataire","Déc 26","Nov 26"],
        "rows":[{"title":"Mina R.","cells":[{"symbol":"paid"},{"symbol":"late"}]}]}"""
                        )
                        .jsonObject
        val (tenant, months) = table.tableColumnLayout()
        check(tenant == "Locataire" && months == listOf("Déc 26", "Nov 26"))
        val older =
                Json.parseToJsonElement("""{"type":"table","columns":["Déc","Nov"],"rows":[]}""")
                        .jsonObject
        check(older.tableColumnLayout() == ("Locataire" to listOf("Déc", "Nov")))
}

private fun tableFocusColumn() {
        val table =
                Json.parseToJsonElement(
                                """{"type":"table","columns":["Locataire","Janv 26","Déc 26"],
        "focus_column":1,"rows":[]}"""
                        )
                        .jsonObject
        check(table.tableFocusColumn() == 1)
        val legacy =
                Json.parseToJsonElement("""{"type":"table","columns":["Locataire"],"rows":[]}""")
                        .jsonObject
        check(legacy.tableFocusColumn() == null)
}

private fun exploration() {
        val graph =
                mapOf(
                        "/a" to (listOf("/b", "/c") to listOf("/f")),
                        "/b" to (listOf("/d") to emptyList()),
                        "/c" to (emptyList<String>() to listOf("/e")),
                        "/d" to (emptyList<String>() to emptyList()),
                        "/e" to (emptyList<String>() to emptyList()),
                        "/f" to (emptyList<String>() to emptyList())
                )
        val loaded = mutableListOf<String>()
        val bounded =
                reach(
                        seeds = listOf("/a"),
                        cap = 3,
                        links = { graph.getValue(it) },
                        load = {
                                loaded.add(it)
                                it
                        }
                )
        check(bounded.explored == 3 && !bounded.complete)
        check(loaded == listOf("/a", "/b", "/c"))
        check(bounded.pending == listOf("/d", "/f", "/e"))
        val resumed =
                reach(
                        seeds = bounded.pending,
                        cap = 10,
                        links = { graph.getValue(it) },
                        load = { it }
                )
        check(resumed.complete && resumed.pending.isEmpty())
        val stopped =
                reach(
                        seeds = listOf("/a"),
                        cap = 10,
                        links = { graph.getValue(it) },
                        load = { if (it == "/c") null else it }
                )
        check(!stopped.complete && stopped.explored == 2)
        check(stopped.pending.first() == "/c")
}

private fun deferredLinks() {
        val body =
                """{"schema_version":1,"elements":[
        {"type":"button","action":{"type":"navigate","target":"/api/ui/biens"}},
        {"type":"filters","options":[{"label":"Tous","target":"/api/ui/home"}]},
        {"type":"sort","options":[{"label":"Nom","target":"/api/ui/tri"}]}]}"""
        val (primary, deferred) = Json.parseToJsonElement(body).screenLinks()
        check(primary == listOf("/api/ui/biens"))
        check(deferred == listOf("/api/ui/home", "/api/ui/tri"))
}

private fun cacheProtection() {
        val directory = createTempDirectory("sdui-protect").toFile()
        try {
                val cache = ScreenCache(directory, limit = 2)
                cache.protect(setOf("/api/ui/home"))
                val home = File(directory, sha256("/api/ui/home".toByteArray()))
                home.writeText("""{"body":"Accueil","etag":"v1"}""")
                home.setLastModified(1000L)
                val other = File(directory, sha256("/api/ui/autre".toByteArray()))
                other.writeText("""{"body":"Autre","etag":"v1"}""")
                other.setLastModified(9000L)
                cache.read("/api/ui/nouveau") { Reply(200, "Nouveau", "v1") }
                val names =
                        directory.listFiles().orEmpty().filter { it.isFile }.map { it.name }.toSet()
                check(
                        names ==
                                setOf(
                                        sha256("/api/ui/home".toByteArray()),
                                        sha256("/api/ui/nouveau".toByteArray())
                                )
                )
        } finally {
                directory.deleteRecursively()
        }
}

private fun cacheDate() {
        val directory = createTempDirectory("sdui-date").toFile()
        try {
                var now = 1000L
                val cache = ScreenCache(directory, clock = { now })
                cache.read("/api/ui/home") { Reply(200, "Écran", "v1") }
                check(cache.loadedAt("/api/ui/home") == 1000L)
                now = 5000L
                val offline = cache.read("/api/ui/home") { throw IOException() }
                check(offline.cached && offline.loadedAt == 1000L && offline.body == "Écran")
                check(cache.read("/api/ui/home") { Reply(304, "") }.code == 200)
                check(cache.loadedAt("/api/ui/home") == 5000L)
        } finally {
                directory.deleteRecursively()
        }
}

private fun explorationPercent() {
        var percent = 0
        percent = nextPercent(percent, 1, 10)
        check(percent == 10)
        percent = nextPercent(percent, 2, 100)
        check(percent == 10)
        percent = nextPercent(percent, 50, 100)
        check(percent == 50)
        percent = nextPercent(percent, 60, 60)
        check(percent == 100)
        percent = nextPercent(percent, 0, 0)
        check(percent == 100)
        val graph: Map<String, Pair<List<String>, List<String>>> =
                mapOf(
                        "/a" to (listOf("/b", "/c", "/d", "/e") to emptyList()),
                        "/b" to (emptyList<String>() to emptyList()),
                        "/c" to (emptyList<String>() to emptyList()),
                        "/d" to (emptyList<String>() to emptyList()),
                        "/e" to (emptyList<String>() to emptyList())
                )
        var seen = 0
        val emitted = mutableListOf<Int>()
        reach(
                seeds = listOf("/a"),
                cap = 10,
                links = { graph.getValue(it) },
                report = { done, left ->
                        seen = nextPercent(seen, done, done + left)
                        emitted.add(seen)
                },
                load = { it }
        )
        check(emitted == emitted.sorted() && emitted.last() == 100)
}

private fun refusedElements() {
        val directory = createTempDirectory("sdui-refuse").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "a") }
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Refusée."}""") }))
                check(queue.pendingCount() == 1 && queue.refusedCount() == 1)
                check(queue.items().single().state == "error")
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "b") }
                        )
                )
                check(queue.pendingCount() == 2 && queue.refusedCount() == 1)
                val refused = queue.items().single { it.state == "error" }
                check(queue.delete(refused.id) && queue.refusedCount() == 0)
                check(queue.pendingCount() == 1)
        } finally {
                directory.deleteRecursively()
        }
}

private fun refusedWithScreen() {
        val directory = createTempDirectory("sdui-corriger").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/biens/1/modifier",
                                "PUT",
                                buildJsonObject {
                                        put("request_id", "a")
                                        put("titre", "Bien A")
                                },
                                screen = "/api/ui/biens/1/modifier"
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Titre invalide."}""") }))
                val item = queue.items().single()
                check(item.state == "error" && item.endpoint == "/api/biens/1/modifier")
                check(item.screen == "/api/ui/biens/1/modifier")
                check(item.message == "Titre invalide.")
                check(queue.values(item.id)?.get("titre") == JsonPrimitive("Bien A"))
        } finally {
                directory.deleteRecursively()
        }
}

private fun refusedWithoutScreen() {
        val directory = createTempDirectory("sdui-sans-ecran").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "a") }
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Refusée."}""") }))
                val item = queue.items().single()
                check(item.state == "error" && item.screen == null)
                check(queue.delete(item.id) && queue.pendingCount() == 0)
        } finally {
                directory.deleteRecursively()
        }
}

private fun discardAfterCorrection() {
        val directory = createTempDirectory("sdui-correction").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/biens/1/modifier",
                                "PUT",
                                buildJsonObject {
                                        put("request_id", "a")
                                        put("titre", "Bien A")
                                },
                                screen = "/api/ui/biens/1/modifier"
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Refusée."}""") }))
                check(queue.refusedCount() == 1)
                queue.enqueue(
                        Submission(
                                "/api/biens/1/modifier",
                                "PUT",
                                buildJsonObject {
                                        put("request_id", "b")
                                        put("titre", "Bien B")
                                },
                                screen = "/api/ui/biens/1/modifier"
                        )
                )
                check(queue.discardRefused("/api/biens/1/modifier") == 1)
                check(queue.refusedCount() == 0 && queue.pendingCount() == 1)
                val kept = queue.items().single()
                check(kept.state == "pending" && kept.endpoint == "/api/biens/1/modifier")
                check(queue.values(kept.id)?.get("titre") == JsonPrimitive("Bien B"))
        } finally {
                directory.deleteRecursively()
        }
}

private fun refusedKeptAfterNewRefusal() {
        val directory = createTempDirectory("sdui-nouveau-refus").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "a") },
                                screen = "/api/ui/exemple"
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Refusée."}""") }))
                check(queue.refusedCount() == 1)
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "b") },
                                screen = "/api/ui/exemple"
                        )
                )
                check(!queue.replay({ Reply(400, """{"ok":false,"message":"Encore refusée."}""") }))
                check(queue.refusedCount() == 2)
                check(queue.items().single { it.message == "Refusée." }.state == "error")
        } finally {
                directory.deleteRecursively()
        }
}

private fun forcedReplay() {
        val directory = createTempDirectory("sdui-force").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "a") }
                        )
                )
                queue.enqueue(
                        Submission(
                                "/api/exemple",
                                "POST",
                                buildJsonObject { put("request_id", "b") }
                        )
                )
                var calls = 0
                val retry =
                        queue.replay({
                                calls++
                                if (it.values.string("request_id") == "a") Reply(500, "")
                                else Reply(200, "{}")
                        })
                check(retry && calls == 2 && queue.pendingCount() == 1)
        } finally {
                directory.deleteRecursively()
        }
}

private fun queueLabels() {
        check(queueLabel("/api/ui/quittances/1/declarer") == "Déclaration de loyer")
        check(queueLabel("/api/ui/locataires/3/cin/recto") == "Photo de CIN (recto)")
        check(queueLabel("/api/ui/locataires/3/cin/verso") == "Photo de CIN (verso)")
        check(queueLabel("/api/ui/baux/9/accepter-tout") == "Acceptation des paiements")
        check(queueLabel("/api/ui/baux/9/conge/accepter") == "Acceptation du congé")
        check(queueLabel("/api/ui/baux/9/conge/refuser") == "Refus du congé")
        check(queueLabel("/api/ui/paiements/3/confirmer") == "Confirmation du paiement")
        check(queueLabel("/api/ui/paiements/9/refuser") == "Refus du paiement")
        check(queueLabel("/api/ui/paiements/9/refuser-tout") == "Refus groupé des paiements")
        check(queueLabel("/api/dossiers/1/refuser") == "Refus du dossier")
        check(queueLabel("/api/ui/locataires/5/garant") == "Garant")
        check(queueLabel("/api/inconnu/xyz") == "Modification")
}

private fun optimisticPatches() {
        val body =
                """{"schema_version":1,"elements":[
        {"type":"card","badge":{"label":"À payer"}},{"type":"card"}]}"""
        val patched =
                applyPatches(
                        body,
                        listOf(
                                Patch(
                                        "/elements/0/badge",
                                        buildJsonObject {
                                                put("label", "En attente d’envoi")
                                                put("tone", "warning")
                                        }
                                ),
                                Patch(
                                        "/elements/1/badge",
                                        buildJsonObject { put("label", "En attente") }
                                )
                        )
                )
        val cards = parseScreen(patched).elements
        check(cards[0].obj("badge")?.string("label") == "En attente d’envoi")
        check(cards[0].obj("badge")?.string("tone") == "warning")
        check(cards[1].obj("badge")?.string("label") == "En attente")
        val removed = applyPatches(patched, listOf(Patch("/elements/0/badge", JsonNull)))
        check(parseScreen(removed).elements[0].obj("badge") == null)
        check(parseScreen(removed).elements[1].obj("badge")?.string("label") == "En attente")
        check(applyPatches(body, emptyList()) == body)
        check(
                Json.parseToJsonElement(
                        applyPatches(
                                body,
                                listOf(Patch("/elements/5/badge", JsonObject(emptyMap())))
                        )
                ) == Json.parseToJsonElement(body)
        )
        check(
                Json.parseToJsonElement(
                        applyPatches(body, listOf(Patch("/manquant/badge", JsonObject(emptyMap()))))
                ) == Json.parseToJsonElement(body)
        )
}

private fun optimisticQueue() {
        val directory = createTempDirectory("sdui-opt").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                val patch =
                        Patch(
                                "/elements/0/badge",
                                buildJsonObject {
                                        put("label", "En attente d’envoi")
                                        put("tone", "warning")
                                }
                        )
                queue.enqueue(
                        Submission(
                                "/api/paiements/3/confirmer",
                                "POST",
                                buildJsonObject { put("request_id", "a") },
                                optimistic = listOf(patch),
                                screen = "/api/ui/paiements/3"
                        )
                )
                check(queue.patches("/api/ui/paiements/3") == listOf(patch))
                check(queue.patches("/api/ui/autre").isEmpty())
                check(!queue.replay({ Reply(200, """{"ok":false,"message":"Déjà confirmé."}""") }))
                check(queue.patches("/api/ui/paiements/3").isEmpty())
                check(queue.refusedCount() == 1)
                check(queue.items().single().message == "Déjà confirmé.")
                queue.enqueue(
                        Submission(
                                "/api/paiements/4/confirmer",
                                "POST",
                                buildJsonObject { put("request_id", "b") },
                                optimistic = listOf(patch),
                                screen = "/api/ui/paiements/4"
                        )
                )
                val pending = queue.items().single { it.state == "pending" }
                check(queue.patches("/api/ui/paiements/4") == listOf(patch))
                check(queue.delete(pending.id))
                check(queue.patches("/api/ui/paiements/4").isEmpty())
        } finally {
                directory.deleteRecursively()
        }
}

private fun replayOrder() {
        val directory = createTempDirectory("sdui-order").toFile()
        try {
                val queue = OfflineQueue(directory.resolve("file"))
                for (id in listOf("a", "b", "c")) {
                        queue.enqueue(
                                Submission(
                                        "/api/exemple",
                                        "POST",
                                        buildJsonObject { put("request_id", id) }
                                )
                        )
                        Thread.sleep(20)
                }
                val order = mutableListOf<String>()
                val retry =
                        queue.replay({ item ->
                                val id = item.values.string("request_id").orEmpty()
                                order.add(id)
                                if (id == "b") Reply(200, """{"ok":false,"message":"Refusée."}""")
                                else Reply(200, """{"ok":true}""")
                        })
                check(!retry)
                check(order == listOf("a", "b", "c"))
                check(queue.pendingCount() == 1 && queue.refusedCount() == 1)
                val refused = queue.items().single()
                check(refused.state == "error" && refused.message == "Refusée.")
        } finally {
                directory.deleteRecursively()
        }
}

private fun silentEmptyReplay() {
        val directory = createTempDirectory("sdui-silent").toFile()
        try {
                val logs = mutableListOf<String>()
                val queue = OfflineQueue(directory.resolve("file")) { logs.add(it) }
                check(!queue.replay({ error("File vide") }) && logs.isEmpty())
                queue.enqueue(Submission("/api/exemple", "POST", buildJsonObject { put("a", "b") }))
                logs.clear()
                check(!queue.replay({ Reply(200, "{}") }))
                check(logs.count { it == "replay" } == 1)
        } finally {
                directory.deleteRecursively()
        }
}

private fun preparationMonotonic() {
        var value = 0
        val emitted = mutableListOf<Int>()
        fun advance(done: Int, total: Int) {
                value = nextPercent(value, done, total)
                emitted.add(value)
        }
        for (step in listOf(0, 15, 40, 80, 120)) advance(step, 120)
        for (step in listOf(0, 20, 60, 90, 120)) advance(step, 120)
        check(emitted == emitted.sorted())
        check(emitted.first() == 0 && emitted.last() == 100)
}

fun main() {
        val tests =
                listOf(
                        "Parseur" to ::parser,
                        "SDUI v1.1 et puces" to ::versionEleven,
                        "SDUI v1.2 et listes" to ::versionTwelve,
                        "SDUI v1.3 et checklist" to ::versionThirteen,
                        "Actions de carte et confirmation" to ::cardActions,
                        "Aperçu photo" to ::photoPreview,
                        "SDUI v1.5 et champs conditionnels" to ::versionFifteen,
                        "Contact et boutons fixés" to ::contactAndPinned,
                        "SDUI v1.6, photo et navigation" to ::versionSixteen,
                        "Montants" to ::money,
                        "Onglet actif" to ::activeTabs,
                        "Déconnexion" to ::logout,
                        "Erreurs de formulaire" to ::formErrors,
                        "Message serveur" to ::serverMessages,
                        "Cache ETag" to ::etag,
                        "File hors ligne" to ::queue,
                        "Échec hors ligne" to ::offlineFailure,
                        "Élément refusé conservé" to ::queueRejected,
                        "Liste des éléments en file" to ::queueItems,
                        "Plafond du cache" to ::cacheLimit,
                        "Cibles de préchargement" to ::preloadTargets,
                        "Identifiant de rejeu" to ::freshRequestId,
                        "Colonne focale du tableau" to ::tableFocusColumn,
                        "Compression photo" to ::photoSizing,
                        "Exploration hors ligne" to ::exploration,
                        "Liens différés" to ::deferredLinks,
                        "Protection des racines" to ::cacheProtection,
                        "Date de chargement du cache" to ::cacheDate,
                        "Pourcentage d’exploration" to ::explorationPercent,
                        "Compte des éléments refusés" to ::refusedElements,
                        "Refusé avec écran" to ::refusedWithScreen,
                        "Refusé sans écran" to ::refusedWithoutScreen,
                        "Suppression après correction" to ::discardAfterCorrection,
                        "Conservation après nouveau refus" to ::refusedKeptAfterNewRefusal,
                        "Rejeu forcé immédiat" to ::forcedReplay,
                        "Libellés de la file" to ::queueLabels,
                        "Patchs optimistes" to ::optimisticPatches,
                        "Patchs en file" to ::optimisticQueue,
                        "Ordre et refus du rejeu" to ::replayOrder,
                        "Rejeu silencieux" to ::silentEmptyReplay,
                        "Préparation non décroissante" to ::preparationMonotonic
                )
        val allTests = tests + ("Colonnes récapitulatives" to ::fixedTenantTableColumns)
        allTests.forEach { (name, run) ->
                run()
                println("$name — OK")
        }
        println("${allTests.size} tests réussis.")
}
