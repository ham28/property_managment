package mg.gestionlocative.core

import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import kotlinx.serialization.json.*

internal fun sha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256")
    .digest(bytes).joinToString("") { "%02x".format(it) }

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

internal data class Reply(val code: Int, val body: String, val etag: String? = null, val token: String? = null)
internal data class Attachment(val file: File, val mime: String)
internal data class Submission(
    val endpoint: String, val method: String, val values: JsonObject,
    val files: Map<String, Attachment> = emptyMap()
)

internal class ScreenCache(private val directory: File) {
    @Synchronized
    fun read(path: String, fetch: (String?) -> Reply): Reply {
        val file = File(directory, sha256(path.toByteArray()))
        val saved = runCatching { Json.parseToJsonElement(file.readText()).jsonObject }.getOrNull()
        val body = (saved?.get("body") as? JsonPrimitive)?.contentOrNull
        val etag = (saved?.get("etag") as? JsonPrimitive)?.contentOrNull
        val response = try {
            fetch(etag)
        } catch (failure: IOException) {
            if (body == null) throw failure
            return Reply(200, body, etag)
        }
        if (response.code == 304 && body != null) return Reply(200, body, etag)
        if (response.code == 200) {
            runCatching {
                file.writeAtomically(buildJsonObject {
                    put("body", response.body)
                    put("etag", response.etag)
                }.toString())
            }
        }
        return response
    }
}

internal class OfflineQueue(private val directory: File) {
    @Synchronized
    fun enqueue(submission: Submission) {
        val folder = File(directory, "${System.currentTimeMillis()}-${UUID.randomUUID()}")
        check(folder.mkdirs()) { "Impossible de créer la demande hors ligne." }
        try {
            val files = buildJsonObject {
                submission.files.entries.forEachIndexed { index, (key, attachment) ->
                    val name = "$index-${attachment.file.name}"
                    attachment.file.copyTo(File(folder, name))
                    put(key, buildJsonObject { put("name", name); put("mime", attachment.mime) })
                }
            }
            File(folder, "demande.json").writeAtomically(buildJsonObject {
                put("endpoint", submission.endpoint)
                put("method", submission.method)
                put("values", submission.values)
                put("files", files)
            }.toString())
        } catch (failure: Exception) {
            folder.deleteRecursively()
            throw failure
        }
    }

    @Synchronized
    fun replay(send: (Submission) -> Reply, result: (Reply) -> Unit = {}) {
        for (folder in directory.listFiles().orEmpty().sortedBy { it.name }) {
            val manifest = File(folder, "demande.json")
            if (!manifest.isFile) {
                folder.deleteRecursively()
                continue
            }
            val json = Json.parseToJsonElement(manifest.readText()).jsonObject
            val files = json.getValue("files").jsonObject.mapValues { (_, value) ->
                val info = value.jsonObject
                Attachment(File(folder, info.getValue("name").jsonPrimitive.content),
                    info.getValue("mime").jsonPrimitive.content)
            }
            val submission = Submission(
                json.getValue("endpoint").jsonPrimitive.content,
                json.getValue("method").jsonPrimitive.content, json.getValue("values").jsonObject, files
            )
            val reply = try { send(submission) } catch (_: IOException) { return }
            if (reply.code >= 500 || reply.code in setOf(401, 408, 429)) return
            if (!manifest.delete()) return
            folder.deleteRecursively()
            result(reply)
        }
    }
}
