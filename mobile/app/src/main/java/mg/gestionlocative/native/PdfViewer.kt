package mg.gestionlocative.native

import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mg.gestionlocative.MainActivity
import mg.gestionlocative.core.Http
import mg.gestionlocative.sdui.ActionButton

private inline fun <T> readPdf(file: File, read: (PdfRenderer) -> T): T {
    val descriptor = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
    val renderer = try { PdfRenderer(descriptor) } catch (failure: Exception) {
        descriptor.close()
        throw failure
    }
    return renderer.use(read)
}

@Composable
internal fun PdfViewer(
    http: Http, url: String, session: String?, checksum: String? = null,
    filename: String? = null, exportable: Boolean = false, height: Dp
) = key(url, session, checksum) {
    val context = LocalContext.current as MainActivity
    val scope = rememberCoroutineScope()
    var pdf by remember { mutableStateOf<File?>(null) }
    var pages by remember { mutableIntStateOf(0) }
    var failure by remember { mutableStateOf<String?>(null) }
    var exporting by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        val output = File.createTempFile("document-", ".pdf", context.cacheDir)
        try {
            val count = withContext(Dispatchers.IO) {
                http.pdf(url, session, output)
                if (checksum != null) {
                    val digest = MessageDigest.getInstance("SHA-256")
                    output.inputStream().use { input ->
                        val buffer = ByteArray(8192)
                        var size = input.read(buffer)
                        while (size != -1) {
                            digest.update(buffer, 0, size)
                            size = input.read(buffer)
                        }
                    }
                    require(digest.digest().joinToString("") { "%02x".format(it) }.equals(checksum, ignoreCase = true))
                }
                readPdf(output) { it.pageCount }.also { require(it > 0) }
            }
            pages = count
            pdf = output
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failure = "Impossible d’ouvrir le document. Il n’est disponible qu’en ligne."
        } finally {
            if (pdf != output) output.delete()
        }
    }

    val document = pdf
    DisposableEffect(document) { onDispose { document?.delete() } }

    fun export(share: Boolean) {
        if (document == null || exporting) return
        exporting = true
        failure = null
        scope.launch {
            var transfer: File? = null
            try {
                transfer = withContext(Dispatchers.IO) {
                    val exports = File(context.cacheDir, "pdf-exports")
                    val cutoff = System.currentTimeMillis() - 24 * 60 * 60 * 1000L
                    exports.listFiles().orEmpty().filter { it.lastModified() < cutoff }.forEach { it.deleteRecursively() }
                    val folder = File(exports, UUID.randomUUID().toString())
                    check(folder.mkdirs())
                    val name = filename.orEmpty().map { if (it == '/' || it == '\\' || it.isISOControl()) '_' else it }
                        .joinToString("").trim().take(140)
                    val safeName = name.ifBlank { "contrat.pdf" }.let { if (it.endsWith(".pdf")) it else "$it.pdf" }
                    document.copyTo(File(folder, safeName))
                }
                if (share) {
                    val uri = mediaUri(context, "pdf-exports", requireNotNull(transfer.parentFile).name, transfer.name)
                    val intent = Intent(Intent.ACTION_SEND).setType("application/pdf")
                        .putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    intent.clipData = ClipData.newRawUri("PDF", uri)
                    context.startActivity(Intent.createChooser(intent, "Partager le PDF"))
                } else {
                    context.createPdfDocument(transfer)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                transfer?.delete()
                failure = "Impossible d’exporter le PDF."
            } finally {
                exporting = false
            }
        }
    }

    failure?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    if (document == null) {
        if (failure == null) CircularProgressIndicator()
    } else {
        if (exportable) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ActionButton("Enregistrer le PDF", "secondary", !exporting, Modifier.weight(1f)) { export(false) }
            ActionButton("Partager", "secondary", !exporting, Modifier.weight(1f)) { export(true) }
        }
        LazyColumn(Modifier.fillMaxWidth().height(height.coerceAtLeast(1.dp)),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            items(pages) { page -> PdfPage(document, page) }
        }
    }
}

@Composable
private fun PdfPage(document: File, page: Int) {
    var bitmap by remember(document, page) { mutableStateOf<Bitmap?>(null) }
    var failed by remember(document, page) { mutableStateOf(false) }
    LaunchedEffect(document, page) {
        try {
            bitmap = withContext(Dispatchers.IO) {
                readPdf(document) { renderer ->
                    renderer.openPage(page).use { sheet ->
                        val scale = 1440f / maxOf(sheet.width, sheet.height)
                        Bitmap.createBitmap((sheet.width * scale).toInt().coerceAtLeast(1),
                            (sheet.height * scale).toInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888).also { pixels ->
                            pixels.eraseColor(android.graphics.Color.WHITE)
                            sheet.render(pixels, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                        }
                    }
                }
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        }
    }
    val image = bitmap
    when {
        failed -> Text("Impossible d’afficher la page ${page + 1}.", color = MaterialTheme.colorScheme.error)
        image != null -> Image(image.asImageBitmap(), "Page ${page + 1}",
            Modifier.fillMaxWidth().aspectRatio(image.width.toFloat() / image.height))
        else -> Box(Modifier.fillMaxWidth().aspectRatio(0.707f), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        }
    }
}
