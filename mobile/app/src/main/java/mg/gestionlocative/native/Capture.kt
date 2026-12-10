package mg.gestionlocative.native

import android.content.ClipData
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.ext.SdkExtensions
import android.provider.MediaStore
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.request.ImageRequest
import java.io.File
import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mg.gestionlocative.MainActivity
import mg.gestionlocative.core.Attachment
import mg.gestionlocative.core.PhotoMaxSide
import mg.gestionlocative.core.PhotoQuality
import mg.gestionlocative.core.photoSampleSize
import mg.gestionlocative.sdui.ActionButton
import mg.gestionlocative.sdui.ButtonHeight
import mg.gestionlocative.sdui.FieldBorder
import mg.gestionlocative.sdui.FieldShape

@Composable
internal fun PhotoPicker(
        label: String,
        current: Attachment?,
        compact: Boolean,
        previous: ImageRequest?,
        imageLoader: ImageLoader,
        uploading: Boolean,
        change: (Attachment?) -> Unit
) {
    val context = LocalContext.current as MainActivity
    val scope = rememberCoroutineScope()
    val folder = remember { File(context.cacheDir, "captures").apply { mkdirs() } }
    val picker = rememberSaveable { UUID.randomUUID().toString() }
    var failure by remember { mutableStateOf(false) }
    var importing by remember { mutableStateOf(false) }
    val enabled = !importing && !uploading
    var replacing by rememberSaveable { mutableStateOf(false) }
    var savedPath by rememberSaveable { mutableStateOf<String?>(null) }
    var savedMime by rememberSaveable { mutableStateOf<String?>(null) }
    fun select(attachment: Attachment?) {
        savedPath = attachment?.file?.absolutePath
        savedMime = attachment?.mime
        replacing = false
        change(attachment)
    }
    LaunchedEffect(picker) {
        val path = savedPath
        val mime = savedMime
        if (current == null && path != null && mime != null && File(path).isFile)
                change(Attachment(File(path), mime))
    }
    fun importImage(uri: Uri?, file: File?, thumbnail: File?) {
        if (uri == null && file == null) {
            if (thumbnail?.isFile == true) select(Attachment(thumbnail, "image/jpeg"))
            else failure = true
            return
        }
        failure = false
        importing = true
        scope.launch {
            try {
                val attachment =
                        withContext(Dispatchers.IO) {
                            val source: () -> java.io.InputStream? =
                                    if (file != null) ({ file.inputStream() })
                                    else
                                            ({
                                                context.contentResolver.openInputStream(
                                                        requireNotNull(uri)
                                                )
                                            })
                            compressImage(source, folder)
                        }
                file?.delete()
                thumbnail?.delete()
                select(attachment)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (thumbnail?.isFile == true) select(Attachment(thumbnail, "image/jpeg"))
                else failure = true
            } finally {
                importing = false
            }
        }
    }
    val listener by
            rememberUpdatedState<(MainActivity.PhotoResult) -> Unit> { result ->
                val image = result.file?.let(::File)
                val thumbnail = result.thumbnail?.let(::File)
                when {
                    !result.accepted -> {
                        image?.delete()
                        thumbnail?.delete()
                    }
                    image != null && image.length() > 0 -> importImage(null, image, thumbnail)
                    else -> {
                        image?.delete()
                        importImage(result.uri, null, thumbnail)
                    }
                }
            }
    DisposableEffect(context, picker) {
        context.listenForPhoto(picker) { listener(it) }
        onDispose { context.stopListeningForPhoto(picker) }
    }
    fun takePhoto() {
        failure = false
        var capture: File? = null
        var output: Uri? = null
        try {
            folder.mkdirs()
            capture =
                    File(folder, "photo-${UUID.randomUUID()}.jpg").apply { check(createNewFile()) }
            val image = capture
            val uri = mediaUri(context, "captures", image.name)
            output = uri
            val grants =
                    Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
            val intent =
                    Intent(MediaStore.ACTION_IMAGE_CAPTURE)
                            .putExtra(MediaStore.EXTRA_OUTPUT, uri)
                            .addFlags(grants)
            intent.clipData = ClipData.newRawUri("Photo", uri)
            intent.resolveActivity(context.packageManager)
                    ?.packageName
                    ?.takeUnless { it == "android" }
                    ?.let { context.grantUriPermission(it, uri, grants) }
            context.pickPhoto(picker, intent, image.absolutePath, uri)
        } catch (_: Exception) {
            output?.let {
                context.revokeUriPermission(
                        it,
                        Intent.FLAG_GRANT_READ_URI_PERMISSION or
                                Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                )
            }
            capture?.delete()
            failure = true
        }
    }
    fun choosePhoto() {
        failure = false
        try {
            val documents =
                    Intent(Intent.ACTION_OPEN_DOCUMENT)
                            .addCategory(Intent.CATEGORY_OPENABLE)
                            .setType("image/*")
            val pickerAvailable =
                    Build.VERSION.SDK_INT >= 33 ||
                            (Build.VERSION.SDK_INT >= 30 &&
                                    SdkExtensions.getExtensionVersion(30) >= 2)
            if (pickerAvailable) {
                try {
                    context.pickPhoto(
                            picker,
                            Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/*")
                    )
                } catch (_: android.content.ActivityNotFoundException) {
                    context.pickPhoto(picker, documents)
                }
            } else {
                context.pickPhoto(picker, documents)
            }
        } catch (_: Exception) {
            failure = true
        }
    }
    Text(label, style = MaterialTheme.typography.labelLarge)
    val preview = current?.file ?: previous
    if (preview != null) {
        AsyncImage(
                preview,
                "Aperçu de la photo",
                imageLoader = imageLoader,
                modifier =
                        Modifier.fillMaxWidth()
                                .height(if (compact) 76.dp else 160.dp)
                                .clip(FieldShape),
                contentScale = ContentScale.Fit
        )
        if (compact) {
            TextButton(
                    onClick = { replacing = !replacing },
                    enabled = enabled,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) { Text("Changer la photo") }
            if (current != null)
                    TextButton(
                            onClick = { select(null) },
                            enabled = enabled,
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                    ) { Text("Retirer") }
        } else
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ActionButton("Changer la photo", "secondary", enabled, Modifier.weight(1f)) {
                        replacing = !replacing
                    }
                    if (current != null)
                            TextButton(
                                    onClick = { select(null) },
                                    enabled = enabled,
                                    modifier = Modifier.heightIn(min = ButtonHeight)
                            ) { Text("Retirer") }
                }
    } else if (compact) {
        Box(
                Modifier.fillMaxWidth().height(76.dp).clip(FieldShape).clickable(
                                enabled = enabled
                        ) { replacing = !replacing },
                contentAlignment = Alignment.Center
        ) {
            Canvas(Modifier.matchParentSize()) {
                val inset = 1.dp.toPx()
                drawRoundRect(
                        FieldBorder,
                        Offset(inset, inset),
                        Size(size.width - 2 * inset, size.height - 2 * inset),
                        CornerRadius(12.dp.toPx()),
                        style =
                                Stroke(
                                        inset,
                                        pathEffect =
                                                PathEffect.dashPathEffect(
                                                        floatArrayOf(5.dp.toPx(), 4.dp.toPx())
                                                )
                                )
                )
            }
            Text(
                    "Ajouter une photo",
                    Modifier.padding(horizontal = 8.dp),
                    style = MaterialTheme.typography.labelSmall
            )
        }
    }
    if (compact && replacing) {
        TextButton(
                onClick = ::takePhoto,
                enabled = enabled,
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) { Text("Prendre une photo") }
        TextButton(
                onClick = ::choosePhoto,
                enabled = enabled,
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
        ) { Text("Choisir") }
    } else if (!compact && (preview == null || replacing)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ActionButton(
                    "Prendre une photo",
                    "secondary",
                    enabled,
                    Modifier.weight(1f),
                    click = ::takePhoto
            )
            ActionButton(
                    "Choisir",
                    "secondary",
                    enabled,
                    Modifier.weight(1f),
                    click = ::choosePhoto
            )
        }
    }
    if (failure)
            Text(
                    "Aucune photo n’a été reçue. Vous pouvez la choisir dans la galerie.",
                    color = MaterialTheme.colorScheme.error
            )
}

@Composable
internal fun SignaturePad(label: String, current: Attachment?, change: (Attachment?) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val strokes = remember { mutableStateListOf<List<Offset>>() }
    var size by remember { mutableStateOf(androidx.compose.ui.unit.IntSize.Zero) }
    var failure by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    Text(label, style = MaterialTheme.typography.labelLarge)
    Canvas(
            Modifier.fillMaxWidth()
                    .height(150.dp)
                    .clip(FieldShape)
                    .background(Color.White)
                    .border(1.dp, FieldBorder, FieldShape)
                    .pointerInput(Unit) {
                        awaitEachGesture {
                            val down = awaitFirstDown(requireUnconsumed = false)
                            down.consume()
                            size = this.size
                            val index = strokes.size
                            strokes.add(listOf(down.position))
                            do {
                                val event = awaitPointerEvent()
                                val point = event.changes.firstOrNull { it.id == down.id } ?: break
                                if (point.position != point.previousPosition && index < strokes.size
                                ) {
                                    strokes[index] = strokes[index] + point.position
                                }
                                point.consume()
                            } while (point.pressed)
                        }
                    }
    ) {
        strokes.forEach { stroke ->
            if (stroke.size == 1) drawCircle(Color.Black, 2f, stroke.first())
            stroke.zipWithNext().forEach { (a, b) ->
                drawLine(Color.Black, a, b, 4f, StrokeCap.Round)
            }
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(
                enabled = !saving,
                modifier = Modifier.heightIn(min = ButtonHeight),
                onClick = {
                    strokes.clear()
                    change(null)
                }
        ) { Text("Effacer") }
        ActionButton(
                "Valider la signature",
                "secondary",
                strokes.isNotEmpty() && !saving,
                Modifier.weight(1f)
        ) {
            val snapshot = strokes.toList()
            val dimensions = size
            failure = false
            saving = true
            scope.launch {
                try {
                    val attachment =
                            withContext(Dispatchers.IO) {
                                val output =
                                        File.createTempFile("signature-", ".png", context.cacheDir)
                                val bitmap =
                                        Bitmap.createBitmap(
                                                dimensions.width,
                                                dimensions.height,
                                                Bitmap.Config.ARGB_8888
                                        )
                                try {
                                    val canvas = android.graphics.Canvas(bitmap)
                                    canvas.drawColor(android.graphics.Color.WHITE)
                                    val paint =
                                            android.graphics.Paint(
                                                            android.graphics.Paint.ANTI_ALIAS_FLAG
                                                    )
                                                    .apply {
                                                        strokeWidth = 4f
                                                        strokeCap = android.graphics.Paint.Cap.ROUND
                                                    }
                                    snapshot.forEach { stroke ->
                                        if (stroke.size == 1)
                                                canvas.drawCircle(
                                                        stroke.first().x,
                                                        stroke.first().y,
                                                        2f,
                                                        paint
                                                )
                                        stroke.zipWithNext().forEach { (a, b) ->
                                            canvas.drawLine(a.x, a.y, b.x, b.y, paint)
                                        }
                                    }
                                    output.outputStream().use {
                                        check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
                                    }
                                    Attachment(output, "image/png")
                                } catch (error: Exception) {
                                    output.delete()
                                    throw error
                                } finally {
                                    bitmap.recycle()
                                }
                            }
                    change(attachment)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    failure = true
                } finally {
                    saving = false
                }
            }
        }
    }
    if (current != null) Text("Signature jointe.")
    if (failure)
            Text("Impossible d’enregistrer la signature.", color = MaterialTheme.colorScheme.error)
}

private fun compressImage(source: () -> java.io.InputStream?, folder: File): Attachment {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    source()?.use { BitmapFactory.decodeStream(it, null, bounds) }
    val options =
            BitmapFactory.Options().apply {
                inSampleSize = photoSampleSize(bounds.outWidth, bounds.outHeight)
            }
    val decoded =
            source()?.use { BitmapFactory.decodeStream(it, null, options) }
                    ?: throw IOException("Image illisible.")
    val largest = maxOf(decoded.width, decoded.height)
    val scaled =
            if (largest > PhotoMaxSide) {
                val ratio = PhotoMaxSide.toFloat() / largest
                Bitmap.createScaledBitmap(
                        decoded,
                        (decoded.width * ratio).toInt().coerceAtLeast(1),
                        (decoded.height * ratio).toInt().coerceAtLeast(1),
                        true
                )
            } else decoded
    val output = File.createTempFile("photo-", ".jpg", folder)
    try {
        output.outputStream().use {
            check(scaled.compress(Bitmap.CompressFormat.JPEG, PhotoQuality, it))
        }
    } catch (error: Exception) {
        output.delete()
        throw error
    } finally {
        if (scaled !== decoded) scaled.recycle()
        decoded.recycle()
    }
    return Attachment(output, "image/jpeg")
}
