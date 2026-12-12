package mg.gestionlocative.core

import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import kotlinx.serialization.json.*

internal fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

private fun File.writeAtomically(text: String) {
    parentFile?.mkdirs()
    val temporary = File(parentFile, ".$name-${UUID.randomUUID()}")
    try {
        temporary.writeText(text)
        if (!temporary.renameTo(this)) {
            delete()
            if (!temporary.renameTo(this)) throw IOException("Impossible d’enregistrer le fichier.")
        }
    } finally {
        temporary.delete()
    }
}

internal data class Reply(
        val code: Int,
        val body: String,
        val etag: String? = null,
        val token: String? = null,
        val cached: Boolean = false,
        val loadedAt: Long? = null
)

internal data class Attachment(val file: File, val mime: String)

internal fun MutableMap<String, Attachment>.setAttachment(key: String, attachment: Attachment?) {
    if (attachment == null) remove(key) else put(key, attachment)
}

internal data class Patch(val path: String, val value: JsonElement)

internal data class Submission(
        val endpoint: String,
        val method: String,
        val values: JsonObject,
        val files: Map<String, Attachment> = emptyMap(),
        val optimistic: List<Patch> = emptyList(),
        val screen: String? = null
)

internal data class QueueItem(
        val id: String,
        val label: String,
        val created: Long,
        val state: String,
        val message: String?,
        val endpoint: String = "",
        val screen: String? = null
)

internal fun queueLabel(endpoint: String): String =
        when {
            endpoint.contains("cin/recto") -> "Photo de CIN (recto)"
            endpoint.contains("cin/verso") -> "Photo de CIN (verso)"
            endpoint.contains("declarer") -> "Déclaration de loyer"
            endpoint.contains("conge/accepter") -> "Acceptation du congé"
            endpoint.contains("conge/refuser") -> "Refus du congé"
            endpoint.contains("refuser-tout") -> "Refus groupé des paiements"
            endpoint.contains("accepter-tout") -> "Acceptation des paiements"
            endpoint.contains("confirmer") -> "Confirmation du paiement"
            endpoint.contains("paiements/") && endpoint.contains("/refuser") -> "Refus du paiement"
            endpoint.contains("/accepter") -> "Acceptation de paiement"
            endpoint.contains("archiver") -> "Archivage du bien"
            endpoint.contains("inventaire") -> "État des lieux"
            endpoint.contains("renouveler") -> "Renouvellement du contrat"
            endpoint.endsWith("/send") -> "Envoi du contrat"
            endpoint.contains("/valider") -> "Validation du dossier"
            endpoint.contains("/refuser") -> "Refus du dossier"
            endpoint.contains("garant") -> "Garant"
            endpoint.contains("mon-dossier") -> "Dossier locataire"
            endpoint.contains("/biens/") -> "Modification du bien"
            endpoint.contains("/baux/") -> "Modification du contrat"
            else -> "Modification"
        }

private const val STATUS = "statut.json"

private fun replyMessage(body: String): String {
    val root = runCatching { Json.parseToJsonElement(body).jsonObject }.getOrNull()
    val title =
            (root?.get("message") as? JsonPrimitive)?.contentOrNull
                    ?: (root?.get("detail") as? JsonPrimitive)?.contentOrNull
    val errors =
            (root?.get("errors") as? JsonObject)?.values.orEmpty().mapNotNull {
                (it as? JsonPrimitive)?.contentOrNull
            }
    return (listOfNotNull(title) + errors).filter(String::isNotBlank).joinToString(" ").ifBlank {
        "Refusé par le serveur."
    }
}

private fun accepted(body: String): Boolean {
    val root = runCatching { Json.parseToJsonElement(body).jsonObject }.getOrNull() ?: return true
    return (root["ok"] as? JsonPrimitive)?.booleanOrNull != false
}

internal const val SCREEN_LIMIT = 400

internal data class Reach(val explored: Int, val pending: List<String>, val complete: Boolean)

internal fun nextPercent(previous: Int, done: Int, total: Int): Int {
    val value = if (total <= 0) 0 else (done.toLong() * 100 / total).toInt().coerceIn(0, 100)
    return if (value > previous) value else previous
}

internal fun reach(
        seeds: List<String>,
        cap: Int,
        links: (String) -> Pair<List<String>, List<String>>,
        report: (Int, Int) -> Unit = { _, _ -> },
        load: (String) -> String?
): Reach {
    val seen = LinkedHashSet<String>()
    val primary = ArrayDeque<String>()
    val secondary = ArrayDeque<String>()
    for (seed in seeds) if (seen.add(seed)) primary.add(seed)
    var explored = 0
    while (explored < cap && (primary.isNotEmpty() || secondary.isNotEmpty())) {
        val target = if (primary.isNotEmpty()) primary.removeFirst() else secondary.removeFirst()
        val body = load(target)
        if (body == null)
                return Reach(
                        explored,
                        listOf(target) + primary.toList() + secondary.toList(),
                        false
                )
        explored++
        val (high, low) = links(body)
        for (next in high) if (seen.add(next)) primary.add(next)
        for (next in low) if (seen.add(next)) secondary.add(next)
        report(explored, primary.size + secondary.size)
    }
    val remaining = primary.toList() + secondary.toList()
    return Reach(explored, remaining, remaining.isEmpty())
}

internal class ScreenCache(
        private val directory: File,
        private val limit: Int = SCREEN_LIMIT,
        private val clock: () -> Long = System::currentTimeMillis
) {
    private var protectedHashes: Set<String> = emptySet()

    fun protect(paths: Set<String>) {
        protectedHashes = paths.map { sha256(it.toByteArray()) }.toSet()
    }

    @Synchronized
    fun read(path: String, available: () -> Boolean = { true }, fetch: (String?) -> Reply): Reply {
        if (!available()) throw IOException("La session a changé.")
        val file = File(directory, sha256(path.toByteArray()))
        val saved = runCatching { Json.parseToJsonElement(file.readText()).jsonObject }.getOrNull()
        val body = (saved?.get("body") as? JsonPrimitive)?.contentOrNull
        val etag = (saved?.get("etag") as? JsonPrimitive)?.contentOrNull
        val response =
                try {
                    fetch(etag)
                } catch (failure: IOException) {
                    if (body == null) throw failure
                    return Reply(200, body, etag, cached = true, loadedAt = loadedAt(file))
                }
        if (response.code == 304 && body != null) {
            store(file, body, etag ?: response.etag)
            return Reply(200, body, etag)
        }
        if (response.code == 200 && available()) {
            runCatching {
                store(file, response.body, response.etag)
                prune()
            }
        }
        return response
    }

    private fun store(file: File, body: String, etag: String?) {
        file.writeAtomically(
                buildJsonObject {
                            put("body", body)
                            put("etag", etag)
                            put("loaded_at", clock())
                        }
                        .toString()
        )
    }

    internal fun loadedAt(path: String): Long? =
            loadedAt(File(directory, sha256(path.toByteArray())))

    private fun loadedAt(file: File): Long? {
        val saved = runCatching { Json.parseToJsonElement(file.readText()).jsonObject }.getOrNull()
        return (saved?.get("loaded_at") as? JsonPrimitive)?.longOrNull
    }

    private fun prune() {
        val files = directory.listFiles().orEmpty().filter { it.isFile }
        if (files.size <= limit) return
        files.sortedWith(
                        compareByDescending<File> { it.name in protectedHashes }.thenByDescending {
                            loadedAt(it) ?: it.lastModified()
                        }
                )
                .drop(limit)
                .forEach(File::delete)
    }

    @Synchronized
    fun clear() {
        directory.deleteRecursively()
    }
}

internal class OfflineQueue(private val directory: File, private val log: (String) -> Unit = {}) {
    private var closed = false

    @Synchronized
    fun enqueue(submission: Submission) {
        check(!closed) { "La session est fermée." }
        val folder = File(directory, "${System.currentTimeMillis()}-${UUID.randomUUID()}")
        check(folder.mkdirs()) { "Impossible de créer la demande hors ligne." }
        try {
            val files = buildJsonObject {
                submission.files.entries.forEachIndexed { index, (key, attachment) ->
                    val name = "$index-${attachment.file.name}"
                    attachment.file.copyTo(File(folder, name))
                    put(
                            key,
                            buildJsonObject {
                                put("name", name)
                                put("mime", attachment.mime)
                            }
                    )
                }
            }
            File(folder, "demande.json")
                    .writeAtomically(
                            buildJsonObject {
                                        put("endpoint", submission.endpoint)
                                        put("method", submission.method)
                                        put("values", submission.values)
                                        put("files", files)
                                        submission.screen?.let { put("screen", it) }
                                        if (submission.optimistic.isNotEmpty())
                                                put(
                                                        "optimistic",
                                                        JsonArray(
                                                                submission.optimistic.map { patch ->
                                                                    buildJsonObject {
                                                                        put("path", patch.path)
                                                                        put("value", patch.value)
                                                                    }
                                                                }
                                                        )
                                                )
                                    }
                                    .toString()
                    )
            log("enqueue ${submission.method} ${submission.endpoint}")
        } catch (failure: Exception) {
            folder.deleteRecursively()
            throw failure
        }
    }

    @Synchronized
    fun replay(send: (Submission) -> Reply, result: (Reply) -> Unit = {}): Boolean {
        if (closed) return false
        var retry = false
        var started = false
        for (folder in directory.listFiles().orEmpty().sortedBy { it.name }) {
            val manifest = File(folder, "demande.json")
            if (!manifest.isFile) {
                folder.deleteRecursively()
                continue
            }
            if (File(folder, STATUS).isFile) continue
            if (!started) {
                log("replay")
                started = true
            }
            val json = Json.parseToJsonElement(manifest.readText()).jsonObject
            val files =
                    json.getValue("files").jsonObject.mapValues { (_, value) ->
                        val info = value.jsonObject
                        Attachment(
                                File(folder, info.getValue("name").jsonPrimitive.content),
                                info.getValue("mime").jsonPrimitive.content
                        )
                    }
            val submission =
                    Submission(
                            json.getValue("endpoint").jsonPrimitive.content,
                            json.getValue("method").jsonPrimitive.content,
                            json.getValue("values").jsonObject,
                            files
                    )
            val reply =
                    try {
                        send(submission)
                    } catch (failure: IOException) {
                        log("échec réseau ${failure.javaClass.simpleName}")
                        return true
                    }
            log("code ${reply.code}")
            when {
                reply.code == 200 && accepted(reply.body) -> {
                    if (!manifest.delete()) {
                        retry = true
                        continue
                    }
                    folder.deleteRecursively()
                    log("delete")
                    result(reply)
                }
                reply.code == 401 -> continue
                reply.code >= 500 || reply.code in setOf(408, 429) -> retry = true
                else -> {
                    runCatching {
                        File(folder, STATUS)
                                .writeAtomically(
                                        buildJsonObject {
                                                    put("state", "error")
                                                    put("message", replyMessage(reply.body))
                                                }
                                                .toString()
                                )
                    }
                    result(reply)
                }
            }
        }
        return retry
    }

    @Synchronized
    fun items(): List<QueueItem> =
            directory
                    .listFiles()
                    .orEmpty()
                    .mapNotNull { folder ->
                        val manifest = File(folder, "demande.json")
                        if (!manifest.isFile) return@mapNotNull null
                        val json =
                                runCatching {
                                            Json.parseToJsonElement(manifest.readText()).jsonObject
                                        }
                                        .getOrNull()
                                        ?: return@mapNotNull null
                        val endpoint =
                                (json["endpoint"] as? JsonPrimitive)?.contentOrNull
                                        ?: return@mapNotNull null
                        val status =
                                runCatching {
                                            Json.parseToJsonElement(File(folder, STATUS).readText())
                                                    .jsonObject
                                        }
                                        .getOrNull()
                        QueueItem(
                                folder.name,
                                queueLabel(endpoint),
                                folder.name.substringBefore('-').toLongOrNull()
                                        ?: folder.lastModified(),
                                (status?.get("state") as? JsonPrimitive)?.contentOrNull
                                        ?: "pending",
                                (status?.get("message") as? JsonPrimitive)?.contentOrNull,
                                endpoint,
                                (json["screen"] as? JsonPrimitive)?.contentOrNull
                        )
                    }
                    .sortedBy(QueueItem::created)

    @Synchronized
    fun values(id: String): JsonObject? {
        if (id.contains("..") || id.any { it == '/' || it == '\\' }) return null
        val manifest = File(File(directory, id), "demande.json")
        if (!manifest.isFile) return null
        return runCatching {
                    Json.parseToJsonElement(manifest.readText()).jsonObject["values"] as? JsonObject
                }
                .getOrNull()
    }

    @Synchronized
    fun discardRefused(endpoint: String): Int {
        var removed = 0
        for (folder in directory.listFiles().orEmpty()) {
            if (!File(folder, STATUS).isFile) continue
            val manifest = File(folder, "demande.json")
            if (!manifest.isFile) continue
            val stored =
                    runCatching {
                                (Json.parseToJsonElement(manifest.readText()).jsonObject[
                                                "endpoint"] as?
                                                JsonPrimitive)
                                        ?.contentOrNull
                            }
                            .getOrNull()
            if (stored == endpoint && folder.deleteRecursively()) removed++
        }
        return removed
    }

    @Synchronized
    fun delete(id: String): Boolean {
        if (id.contains("..") || id.any { it == '/' || it == '\\' }) return false
        val folder = File(directory, id)
        return folder.exists() && folder.deleteRecursively()
    }

    @Synchronized
    fun pendingCount(): Int =
            directory.listFiles().orEmpty().count { File(it, "demande.json").isFile }

    @Synchronized
    fun refusedCount(): Int =
            directory.listFiles().orEmpty().count {
                File(it, "demande.json").isFile && File(it, STATUS).isFile
            }

    @Synchronized
    fun queued(): Map<String, Map<String, Set<String>>> {
        val result = mutableMapOf<String, MutableMap<String, MutableSet<String>>>()
        for (folder in directory.listFiles().orEmpty()) {
            if (File(folder, STATUS).isFile) continue
            val manifest =
                    runCatching {
                                Json.parseToJsonElement(File(folder, "demande.json").readText())
                                        .jsonObject
                            }
                            .getOrNull()
                            ?: continue
            val endpoint = (manifest["endpoint"] as? JsonPrimitive)?.contentOrNull ?: continue
            val values = manifest["values"] as? JsonObject ?: continue
            val keys = result.getOrPut(endpoint) { mutableMapOf() }
            for ((key, element) in values) {
                val items =
                        (element as? JsonArray)?.mapNotNull {
                            (it as? JsonPrimitive)?.contentOrNull
                        }
                if (!items.isNullOrEmpty()) keys.getOrPut(key) { mutableSetOf() }.addAll(items)
            }
        }
        return result
    }

    @Synchronized
    fun patches(screen: String): List<Patch> =
            directory.listFiles().orEmpty().sortedBy { it.name }.flatMap { folder ->
                if (File(folder, STATUS).isFile) return@flatMap emptyList()
                val manifest = File(folder, "demande.json")
                if (!manifest.isFile) return@flatMap emptyList()
                val json =
                        runCatching { Json.parseToJsonElement(manifest.readText()).jsonObject }
                                .getOrNull()
                                ?: return@flatMap emptyList()
                if ((json["screen"] as? JsonPrimitive)?.contentOrNull != screen)
                        return@flatMap emptyList()
                (json["optimistic"] as? JsonArray).orEmpty().mapNotNull { element ->
                    val patch = element as? JsonObject ?: return@mapNotNull null
                    val path =
                            (patch["path"] as? JsonPrimitive)?.contentOrNull
                                    ?: return@mapNotNull null
                    Patch(path, patch["value"] ?: JsonNull)
                }
            }

    @Synchronized
    fun clear() {
        closed = true
        directory.deleteRecursively()
    }
}

internal class SessionStorage(
        directory: File,
        private val readToken: () -> String?,
        private val writeToken: (String?) -> Unit,
        private val scope: (String?) -> String,
        private val log: (String) -> Unit = {}
) {
    private val root = directory
    private val cache = ScreenCache(File(root, "ecrans"))
    private val queueDirectory = File(root, "file")
    private val queues = mutableMapOf<String, OfflineQueue>()
    var token: String?
        get() = readToken()
        set(value) = writeToken(value)

    fun screen(path: String, session: String?, fetch: (String?) -> Reply) =
            cache.read("${scope(session)}|$path", { token == session }, fetch)

    fun protect(session: String?, paths: Set<String>) =
            cache.protect(paths.map { "${scope(session)}|$it" }.toSet())

    private fun meta(name: String, session: String?) = File(root, "$name-${scope(session)}")

    fun offlineReady(session: String?): Boolean = meta("pret", session).isFile

    fun markOfflineReady(session: String?) {
        runCatching { meta("pret", session).writeAtomically("1") }
    }

    fun pendingExplore(session: String?): List<String> =
            runCatching {
                        Json.parseToJsonElement(meta("exploration", session).readText())
                                .jsonArray
                                .mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                    }
                    .getOrDefault(emptyList())

    fun rememberExplore(session: String?, pending: List<String>) {
        val file = meta("exploration", session)
        runCatching {
            if (pending.isEmpty()) file.delete()
            else file.writeAtomically(JsonArray(pending.map(::JsonPrimitive)).toString())
        }
    }

    @Synchronized
    fun queue(session: String?): OfflineQueue {
        check(token == session) { "La session a changé." }
        return queues.getOrPut(scope(session)) {
            OfflineQueue(File(queueDirectory, scope(session)), log)
        }
    }

    @Synchronized
    fun logout() {
        token = null
        queues.values.forEach(OfflineQueue::clear)
        queues.clear()
        queueDirectory.deleteRecursively()
        cache.clear()
        root.listFiles()
                .orEmpty()
                .filter {
                    it.isFile && (it.name.startsWith("pret-") || it.name.startsWith("exploration-"))
                }
                .forEach(File::delete)
    }
}
