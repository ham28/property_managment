package mg.gestionlocative.native

import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import mg.gestionlocative.core.Http
import mg.gestionlocative.sdui.ButtonHeight

@Composable
internal fun PdfViewer(http: Http, url: String, session: String?, checksum: String? = null) {
    val context = LocalContext.current
    var page by remember(url, checksum, session) { mutableIntStateOf(0) }
    var total by remember(url, checksum, session) { mutableIntStateOf(0) }
    var pdf by remember(url, checksum, session) { mutableStateOf<File?>(null) }
    var bitmap by remember(url, checksum, session, page) { mutableStateOf<Bitmap?>(null) }
    var error by remember(url, checksum, session, page) { mutableStateOf<String?>(null) }

    LaunchedEffect(url, checksum, session) {
        val output = File.createTempFile("document-", ".pdf", context.cacheDir)
        try {
            withContext(Dispatchers.IO) {
                http.pdf(url, session, output)
                if (checksum != null) {
                    val digest = MessageDigest.getInstance("SHA-256")
                    output.inputStream().use { input ->
                        val buffer = ByteArray(8192)
                        while (true) {
                            val size = input.read(buffer)
                            if (size == -1) break
                            digest.update(buffer, 0, size)
                        }
                    }
                    val actual = digest.digest().joinToString("") { "%02x".format(it) }
                    require(actual.equals(checksum, ignoreCase = true))
                }
            }
            pdf = output
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            error = "Impossible d’ouvrir le document."
        } finally {
            if (pdf != output) output.delete()
        }
    }

    val document = pdf
    DisposableEffect(document) { onDispose { document?.delete() } }
    LaunchedEffect(document, page) {
        if (document != null) {
            try {
                val (rendered, count) = withContext(Dispatchers.IO) {
                    val descriptor = ParcelFileDescriptor.open(document, ParcelFileDescriptor.MODE_READ_ONLY)
                    val renderer = try { PdfRenderer(descriptor) } catch (failure: Exception) {
                        descriptor.close()
                        throw failure
                    }
                    renderer.use {
                        val image = it.openPage(page).use { sheet ->
                            val scale = 1440f / maxOf(sheet.width, sheet.height)
                            Bitmap.createBitmap((sheet.width * scale).toInt().coerceAtLeast(1),
                                (sheet.height * scale).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888).also { pixels ->
                                pixels.eraseColor(android.graphics.Color.WHITE)
                                sheet.render(pixels, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                            }
                        }
                        image to it.pageCount
                    }
                }
                bitmap = rendered
                total = count
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                error = "Impossible d’afficher la page."
            }
        }
    }

    val image = bitmap
    when {
        error != null -> Text(error.orEmpty())
        image == null -> CircularProgressIndicator()
        else -> Image(image.asImageBitmap(), contentDescription = "Page ${page + 1}", modifier = Modifier.fillMaxWidth())
    }
    if (total > 1) {
        Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
            TextButton(enabled = page > 0, modifier = Modifier.heightIn(min = ButtonHeight), onClick = { page-- }) {
                Text("Précédente")
            }
            Text("${page + 1} / $total")
            TextButton(enabled = page + 1 < total, modifier = Modifier.heightIn(min = ButtonHeight), onClick = { page++ }) {
                Text("Suivante")
            }
        }
    }
}
