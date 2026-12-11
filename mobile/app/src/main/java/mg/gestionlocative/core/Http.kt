package mg.gestionlocative.core

import android.content.Context
import android.util.Log
import coil.ImageLoader
import coil.annotation.ExperimentalCoilApi
import coil.request.CachePolicy
import coil.request.ImageRequest
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.serialization.json.JsonNull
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
    private val preferences =
            context.getSharedPreferences("session-${scope(null)}", Context.MODE_PRIVATE)
    private val storage =
            SessionStorage(
                    context.filesDir,
                    { preferences.getString("token", null) },
                    { preferences.edit().putString("token", it).apply() },
                    ::scope,
                    { Log.d("Queue", it) }
            )
    var token: String?
        get() = storage.token
        set(value) {
            storage.token = value
        }

    private val client =
            OkHttpClient.Builder()
                    .followRedirects(false)
                    .retryOnConnectionFailure(false)
                    .connectTimeout(90, TimeUnit.SECONDS)
                    .readTimeout(90, TimeUnit.SECONDS)
                    .writeTimeout(90, TimeUnit.SECONDS)
                    .build()
    val images = ImageLoader.Builder(context).okHttpClient { client }.build()
    internal val work = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private fun scope(session: String?) =
            sha256("${BuildConfig.MOCK}|${base}|${session.orEmpty()}".toByteArray())

    fun queue(session: String?) = storage.queue(session)

    fun protect(session: String?, paths: Set<String>) = storage.protect(session, paths)

    fun offlineReady(session: String?) = storage.offlineReady(session)

    fun markOfflineReady(session: String?) = storage.markOfflineReady(session)

    fun pendingExplore(session: String?) = storage.pendingExplore(session)

    fun rememberExplore(session: String?, pending: List<String>) =
            storage.rememberExplore(session, pending)

    @OptIn(ExperimentalCoilApi::class)
    fun logout(session: String?) {
        storage.logout()
        runCatching { images.memoryCache?.clear() }
        runCatching { images.diskCache?.clear() }
        context.cacheDir
                .listFiles()
                .orEmpty()
                .filter {
                    it.name in setOf("captures", "pdf-exports") ||
                            it.name.startsWith("signature-") ||
                            it.name.startsWith("document-") ||
                            it.name.startsWith("retour-")
                }
                .forEach { it.deleteRecursively() }
        if (session != null && !BuildConfig.MOCK) {
            try {
                val request =
                        api("/api/auth/logout", session).post(ByteArray(0).toRequestBody()).build()
                client.newBuilder()
                        .callTimeout(4, TimeUnit.SECONDS)
                        .build()
                        .newCall(request)
                        .execute()
                        .close()
            } catch (_: IOException) {}
        }
    }

    fun mediaUrl(path: String): HttpUrl? = base.resolve(path)

    fun imageRequest(context: Context, path: String, session: String?): ImageRequest? {
        if (BuildConfig.MOCK &&
                        path.startsWith("/mock/") &&
                        path.substringAfterLast('/').matches(Regex("[a-z0-9-]+\\.png"))
        ) {
            return ImageRequest.Builder(context)
                    .data("file:///android_asset/mock/${path.substringAfterLast('/')}")
                    .build()
        }
        val url = mediaUrl(path) ?: return null
        return ImageRequest.Builder(context)
                .data(url.toString())
                .apply {
                    if (session != null && sameOrigin(url)) {
                        addHeader("Authorization", "Token $session")
                        diskCachePolicy(CachePolicy.DISABLED)
                        memoryCachePolicy(CachePolicy.DISABLED)
                    }
                }
                .build()
    }

    private fun sameOrigin(url: HttpUrl) =
            url.scheme == base.scheme && url.host == base.host && url.port == base.port

    private fun api(path: String, session: String?): Request.Builder {
        val url = requireNotNull(base.resolve(path))
        require(sameOrigin(url)) { "Adresse de serveur inattendue." }
        return request(url, session).header("X-Schema", "1")
    }

    private fun request(url: HttpUrl, session: String?) =
            Request.Builder().url(url).apply {
                if (session != null &&
                                sameOrigin(url) &&
                                url.encodedPath !in
                                        setOf(
                                                "/api/ui/login",
                                                "/api/ui/register",
                                                "/api/ui/register/locataire"
                                        )
                ) {
                    header("Authorization", "Token $session")
                }
            }

    private fun exchange(request: Request): Reply =
            client.newCall(request).execute().use {
                Reply(
                        it.code,
                        it.body?.string().orEmpty(),
                        it.header("ETag"),
                        it.header("Authorization")
                                ?.takeIf { value -> value.startsWith("Token ") }
                                ?.removePrefix("Token ")
                )
            }

    fun screen(path: String, session: String?): Reply =
            storage.screen(path, session) fetch@{ etag ->
                if (BuildConfig.MOCK) {
                    val name = path.removePrefix("/api/ui/")
                    if (!name.matches(Regex("[a-z0-9-]+(/[a-z0-9-]+)*")))
                            return@fetch Reply(404, "")
                    try {
                        val text =
                                context.assets.open("mock/$name.json").bufferedReader().use {
                                    it.readText()
                                }
                        val tag = "\"${sha256(text.toByteArray())}\""
                        if (tag == etag) Reply(304, "", tag) else Reply(200, text, tag)
                    } catch (_: FileNotFoundException) {
                        Reply(404, "")
                    }
                } else {
                    val builder = api(path, session)
                    if (etag != null) builder.header("If-None-Match", etag)
                    exchange(builder.build())
                }
            }

    fun submit(form: Submission, session: String?): Reply {
        if (token != session) throw IOException("La session a changé.")
        require(form.method in setOf("POST", "PUT")) { "Méthode de soumission invalide." }
        if (BuildConfig.MOCK) {
            val side = form.endpoint.removePrefix("/api/mon-dossier/cin/")
            if (side in setOf("recto", "verso") && form.files.containsKey("file")) {
                return Reply(200, """{"ok":true,"preview_url":"/mock/cin-$side.png"}""")
            }
            return if (form.endpoint in setOf("/mock/login", "/mock/register")) {
                Reply(
                        200,
                        """{"ok":true,"message":"Connexion réussie.","token":"demo","next":{"type":"navigate","target":"/api/ui/home"}}"""
                )
            } else if (form.endpoint == "/mock/dossier") {
                Reply(
                        200,
                        """{"ok":true,"message":"Dossier envoyé.","next":{"type":"navigate","target":"/api/ui/mon-loyer","reset":true}}"""
                )
            } else if (form.endpoint == "/mock/garant") {
                Reply(
                        200,
                        """{"ok":true,"message":"Garant enregistré.","next":{"type":"back","count":1}}"""
                )
            } else {
                Reply(200, """{"ok":true,"message":"Enregistrement simulé.","next":null}""")
            }
        }
        val body =
                if (form.files.isEmpty()) {
                    form.values.toString().toRequestBody("application/json".toMediaType())
                } else {
                    MultipartBody.Builder()
                            .setType(MultipartBody.FORM)
                            .apply {
                                form.values.forEach { (key, value) ->
                                    if (value != JsonNull)
                                            addFormDataPart(
                                                    key,
                                                    (value as? JsonPrimitive)?.contentOrNull
                                                            ?: value.toString()
                                            )
                                }
                                form.files.forEach { (key, attachment) ->
                                    addFormDataPart(
                                            key,
                                            attachment.file.name,
                                            attachment.file.asRequestBody(
                                                    attachment.mime.toMediaType()
                                            )
                                    )
                                }
                            }
                            .build()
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
