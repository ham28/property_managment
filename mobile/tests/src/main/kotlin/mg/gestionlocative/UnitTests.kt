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
    val tests = listOf("Parseur" to ::parser, "Erreurs de formulaire" to ::formErrors,
        "Cache ETag" to ::etag, "File hors ligne" to ::queue)
    tests.forEach { (name, run) ->
        run()
        println("$name — OK")
    }
    println("${tests.size} tests réussis.")
}
