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
        if (!temporary.renameTo(this)) throw IOException("Impossible d’enregistrer le fichier.")
    } finally {
        temporary.delete()
    }
}

internal data class Reply(
        val code: Int,
        val body: String,
        val etag: String? = null,
        val token: String? = null
)

internal data class Attachment(val file: File, val mime: String)

internal fun MutableMap<String, Attachment>.setAttachment(key: String, attachment: Attachment?) {
    if (attachment == null) remove(key) else put(key, attachment)
}

internal data class Submission(
        val endpoint: String,
        val method: String,
        val values: JsonObject,
        val files: Map<String, Attachment> = emptyMap()
)

internal class ScreenCache(private val directory: File) {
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
                    return Reply(200, body, etag)
                }
        if (response.code == 304 && body != null) return Reply(200, body, etag)
        if (response.code == 200 && available()) {
            runCatching {
                file.writeAtomically(
                        buildJsonObject {
                                    put("body", response.body)
                                    put("etag", response.etag)
                                }
                                .toString()
                )
            }
        }
        return response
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
        log("replay")
        var retry = false
        for (folder in directory.listFiles().orEmpty().sortedBy { it.name }) {
            val manifest = File(folder, "demande.json")
            if (!manifest.isFile) {
                folder.deleteRecursively()
                continue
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
                    } catch (_: IOException) {
                        return true
                    }
            log("code ${reply.code}")
            if (reply.code == 401) continue
            if (reply.code >= 500 || reply.code in setOf(408, 429)) {
                retry = true
                continue
            }
            if (!manifest.delete()) {
                retry = true
                continue
            }
            folder.deleteRecursively()
            log("delete")
            result(reply)
        }
        return retry
    }

    @Synchronized
    fun pendingCount(): Int =
            directory.listFiles().orEmpty().count { File(it, "demande.json").isFile }

    @Synchronized
    fun queued(): Map<String, Map<String, Set<String>>> {
        val result = mutableMapOf<String, MutableMap<String, MutableSet<String>>>()
        for (folder in directory.listFiles().orEmpty()) {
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
    private val cache = ScreenCache(File(directory, "ecrans"))
    private val queueDirectory = File(directory, "file")
    private val queues = mutableMapOf<String, OfflineQueue>()
    var token: String?
        get() = readToken()
        set(value) = writeToken(value)

    fun screen(path: String, session: String?, fetch: (String?) -> Reply) =
            cache.read("${scope(session)}|$path", { token == session }, fetch)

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
    }
}
