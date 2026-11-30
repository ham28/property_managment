package mg.gestionlocative.core

import android.content.Context
import coil.ImageLoader
import coil.request.CachePolicy
import coil.request.ImageRequest
import java.io.File
import java.io.IOException
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import mg.gestionlocative.BuildConfig
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody

internal class Http(private val context: Context) {
    private val base = BuildConfig.BASE_URL.trimEnd('/').plus("/").toHttpUrl()
    private val preferences = context.getSharedPreferences("session-${scope(null)}", Context.MODE_PRIVATE)
    var token: String?
        get() = preferences.getString("token", null)
        set(value) { preferences.edit().putString("token", value).apply() }

    private val client = OkHttpClient.Builder().followRedirects(false).retryOnConnectionFailure(false).build()
    val images = ImageLoader.Builder(context).okHttpClient { client }.build()
    private val cache = ScreenCache(File(context.filesDir, "ecrans"))
    private val queues = mutableMapOf<String, OfflineQueue>()

    private fun scope(session: String?) = sha256("${BuildConfig.MOCK}|${base}|${session.orEmpty()}".toByteArray())

    @Synchronized
    fun queue(session: String?) = queues.getOrPut(scope(session)) {
        OfflineQueue(File(context.filesDir, "file/${scope(session)}"))
    }

    fun mediaUrl(path: String): HttpUrl? = base.resolve(path)

    fun imageRequest(context: Context, url: HttpUrl, session: String?): ImageRequest =
        ImageRequest.Builder(context).data(url.toString()).apply {
            if (session != null && sameOrigin(url)) {
                addHeader("Authorization", "Token $session")
                diskCachePolicy(CachePolicy.DISABLED)
                memoryCachePolicy(CachePolicy.DISABLED)
            }
        }.build()

    private fun sameOrigin(url: HttpUrl) = url.scheme == base.scheme && url.host == base.host && url.port == base.port

    private fun api(path: String, session: String?): Request.Builder {
        val url = requireNotNull(base.resolve(path))
        require(sameOrigin(url)) { "Adresse de serveur inattendue." }
        return request(url, session).header("X-Schema", "1")
    }

    private fun request(url: HttpUrl, session: String?) = Request.Builder().url(url).apply {
        if (session != null && sameOrigin(url) && url.encodedPath !in setOf("/api/ui/login", "/api/ui/register")) {
            header("Authorization", "Token $session")
        }
    }

    private fun exchange(request: Request): Reply = client.newCall(request).execute().use {
        Reply(it.code, it.body?.string().orEmpty(), it.header("ETag"),
            it.header("Authorization")?.takeIf { value -> value.startsWith("Token ") }?.removePrefix("Token "))
    }

    fun screen(path: String, session: String?): Reply = cache.read("${scope(session)}|$path") { etag ->
        if (BuildConfig.MOCK) {
            val name = path.substringAfterLast('/')
            if (name !in setOf("login", "home", "biens", "photo", "signature", "pdf")) {
                Reply(404, "")
            } else {
                val text = context.assets.open("mock/$name.json").bufferedReader().use { it.readText() }
                val tag = "\"${sha256(text.toByteArray())}\""
                if (tag == etag) Reply(304, "", tag) else Reply(200, text, tag)
            }
        } else {
            val builder = api(path, session)
            if (etag != null) builder.header("If-None-Match", etag)
            exchange(builder.build())
        }
    }

    fun submit(form: Submission, session: String?): Reply {
        require(form.method in setOf("POST", "PUT")) { "Méthode de soumission invalide." }
        if (BuildConfig.MOCK) {
            return if (form.endpoint == "/mock/login") {
                Reply(200, """{"ok":true,"message":"Connexion réussie.","token":"demo","next":{"type":"navigate","target":"/api/ui/home"}}""")
            } else {
                Reply(200, """{"ok":true,"message":"Enregistrement simulé.","next":null}""")
            }
        }
        val body = if (form.files.isEmpty()) {
            form.values.toString().toRequestBody("application/json".toMediaType())
        } else {
            MultipartBody.Builder().setType(MultipartBody.FORM).apply {
                form.values.forEach { (key, value) ->
                    addFormDataPart(key, (value as? JsonPrimitive)?.contentOrNull ?: value.toString())
                }
                form.files.forEach { (key, attachment) ->
                    addFormDataPart(key, attachment.file.name, attachment.file.asRequestBody(attachment.mime.toMediaType()))
                }
            }.build()
        }
        return exchange(api(form.endpoint, session).method(form.method, body).build())
    }

    fun pdf(path: String, session: String?, output: File) {
        if (BuildConfig.MOCK && path == "/mock/exemple.pdf") {
            context.assets.open("mock/exemple.pdf").use { input ->
                output.outputStream().use { input.copyTo(it) }
            }
            return
        }
        val url = requireNotNull(mediaUrl(path))
        client.newCall(request(url, session).build()).execute().use { response ->
            if (!response.isSuccessful) throw IOException("Le PDF est indisponible.")
            val body = response.body ?: throw IOException("Le PDF est vide.")
            body.byteStream().use { input -> output.outputStream().use { input.copyTo(it) } }
        }
    }
}
