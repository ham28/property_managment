package mg.gestionlocative.sdui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.compose.AsyncImage
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import mg.gestionlocative.core.Attachment
import mg.gestionlocative.core.Http
import mg.gestionlocative.core.Submission
import mg.gestionlocative.core.setAttachment
import mg.gestionlocative.native.PdfViewer
import mg.gestionlocative.native.PhotoPicker
import mg.gestionlocative.native.SignaturePad

internal class ScreenFooter {
    val forms = mutableStateMapOf<String, @Composable () -> Unit>()
}

internal enum class UploadState {
    SENDING,
    QUEUED,
    FAILED
}

internal class FormDraft {
    val values = mutableStateMapOf<String, String>()
    val lists = mutableStateMapOf<String, List<String>>()
    val checks = mutableStateMapOf<String, Set<JsonElement>>()
    val files = mutableStateMapOf<String, Attachment>()

    fun reset() {
        values.clear()
        lists.clear()
        checks.clear()
        files.clear()
    }
}

internal class FormDrafts {
    private val drafts = mutableStateMapOf<String, FormDraft>()
    fun get(endpoint: String) = drafts.getOrPut(endpoint) { FormDraft() }
    fun clear(endpoint: String) {
        drafts.remove(endpoint)?.reset()
    }
}

internal class RenderContext(
        val http: Http,
        val session: String?,
        val act: (Action?) -> Unit,
        val replace: (String) -> Unit,
        val submit: suspend (Submission, Boolean) -> FormResult,
        val finish: (FormResult) -> Unit,
        val footer: ScreenFooter,
        val drafts: FormDrafts,
        val queued: (String, String) -> Set<String>,
        val pinForms: Boolean,
        val viewportHeight: Dp,
        val path: String
)

internal fun List<JsonObject>.formCount() = descendants().count { it.type() == "form" }

internal class ScreenAttachments {
    var fields: List<JsonObject> = emptyList()
    val files = mutableStateMapOf<String, Attachment>()
    val errors = mutableStateMapOf<String, String>()
    val uploads = mutableStateMapOf<String, UploadState>()
    val previews = mutableStateMapOf<String, String>()
}

@Composable
internal fun RenderElements(elements: List<JsonObject>, context: RenderContext) {
    val files = remember { ScreenAttachments() }
    files.fields =
            elements.descendants().filter { it.type() in captureTypes }.distinctBy {
                it.string("key")
            }
    RenderChildren(elements, context, files)
}

@Composable
private fun RenderChildren(
        elements: List<JsonObject>,
        context: RenderContext,
        files: ScreenAttachments
) {
    elements.forEachIndexed { index, element ->
        key(index, element.type(), element.string("id"), element.string("key")) {
            RenderElement(element, context, files, index == 0)
        }
    }
}

@Composable
internal fun RenderButton(
        node: JsonObject,
        act: (Action?) -> Unit,
        modifier: Modifier = Modifier.fillMaxWidth(),
        enabled: Boolean = true
) {
    val action = node.obj("action")?.action() ?: return
    ActionButton(node.string("label").orEmpty(), node.string("variant"), enabled, modifier) {
        act(action)
    }
}

@Composable
internal fun RenderElement(
        node: JsonObject,
        context: RenderContext,
        files: ScreenAttachments,
        first: Boolean = true
) {
    val type = MaterialTheme.typography
    when (node.type()) {
        "container" ->
                Box(
                        Modifier.fillMaxWidth()
                                .then(if (first) Modifier else Modifier.padding(top = 20.dp))
                                .clip(CardShape)
                                .background(
                                        MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.6f)
                                )
                                .border(1.dp, Border, CardShape)
                                .padding(8.dp)
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        RenderChildren(node.children(), context, files)
                    }
                }
        "row" ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    node.children().take(2).forEach { child ->
                        Box(Modifier.weight(1f)) { RenderElement(child, context, files) }
                    }
                }
        "bar_chart" -> BarChart(node)
        "stacked_bar" -> StackedBar(node)
        "table" -> DataTable(node, context.act)
        "filters" -> Filters(node, context.replace)
        "sort" -> Sort(node, context.replace)
        "text" -> {
            val variant = node.string("variant")
            val style =
                    when (variant) {
                        "title" -> type.headlineSmall
                        "subtitle" -> type.bodyMedium
                        "caption" -> type.bodySmall
                        "label" -> type.labelMedium
                        else -> type.bodyLarge
                    }
            val color =
                    when (val tone = node.string("tone")) {
                        "error", "success" -> badgeColors(tone).second
                        else ->
                                if (variant in setOf("subtitle", "caption", "label")) SecondaryText
                                else LocalContentColor.current
                    }
            Text(node.string("value").orEmpty(), style = style, color = color)
        }
        "alert" -> {
            val (background, foreground) = badgeColors(node.string("tone"))
            OutlinedCard(
                    Modifier.fillMaxWidth(),
                    shape = CardShape,
                    border = BorderStroke(1.dp, foreground),
                    colors =
                            CardDefaults.outlinedCardColors(
                                    containerColor = background,
                                    contentColor = foreground
                            )
            ) {
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    icon("warning")?.let { Icon(it, null) }
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        node.string("title")?.let {
                            Text(it, style = type.titleMedium, fontWeight = FontWeight.Bold)
                        }
                        node.string("text")?.let { Text(it, style = type.bodyLarge) }
                        val button = node.obj("action")
                        val action = button?.action()
                        val label = button?.string("label")
                        if (action != null && !label.isNullOrBlank()) {
                            OutlinedButton(
                                    onClick = { context.act(action) },
                                    modifier = Modifier.heightIn(min = 48.dp),
                                    colors =
                                            ButtonDefaults.outlinedButtonColors(
                                                    contentColor = foreground
                                            ),
                                    border = BorderStroke(1.dp, foreground)
                            ) { Text(label) }
                        }
                    }
                }
            }
        }
        "button" ->
                if (!node.flag("pinned"))
                        RenderButton(
                                node,
                                context.act,
                                enabled = files.uploads.values.none { it == UploadState.SENDING }
                        )
        "link" ->
                node.obj("action")?.action()?.let { action ->
                    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                        TextButton(
                                onClick = { context.act(action) },
                                modifier = Modifier.heightIn(min = 48.dp)
                        ) {
                            Text(
                                    node.string("label").orEmpty(),
                                    color = MaterialTheme.colorScheme.primary
                            )
                        }
                    }
                }
        "card" -> {
            val action = node.obj("action")?.action()
            val modifier =
                    if (action == null) Modifier else Modifier.clickable { context.act(action) }
            val tint =
                    node.string("tone")
                            ?.takeIf { it in setOf("error", "warning", "success", "neutral") }
                            ?.let(::badgeColors)
            val detailColor = tint?.second ?: SecondaryText
            OutlinedCard(
                    modifier.fillMaxWidth(),
                    shape = CardShape,
                    border = BorderStroke(1.dp, tint?.second ?: Border),
                    colors =
                            CardDefaults.outlinedCardColors(
                                    containerColor = tint?.first
                                                    ?: MaterialTheme.colorScheme.surface,
                                    contentColor = tint?.second
                                                    ?: MaterialTheme.colorScheme.onSurface
                            )
            ) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    node.string("image_url")?.let { RemoteImage(context, it, null) }
                    Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text(
                                node.string("title").orEmpty(),
                                Modifier.weight(1f),
                                style = type.titleMedium
                        )
                        if (action != null)
                                icon("chevron")?.let { Icon(it, null, tint = detailColor) }
                    }
                    node.string("subtitle")?.let {
                        Text(it, style = type.bodyMedium, color = detailColor)
                    }
                    node.string("amount")?.let { Text(it, style = AmountStyle) }
                    node.labels("lines").forEach {
                        Text(it, style = type.bodyMedium, color = detailColor)
                    }
                    node.obj("progress")?.let { progress ->
                        LinearProgressIndicator(
                                progress = { progress.percent() / 100f },
                                modifier = Modifier.fillMaxWidth().clip(CircleShape)
                        )
                    }
                    node.obj("badge")?.let { badge ->
                        val (background, foreground) = badgeColors(badge.string("tone"))
                        Surface(color = background, contentColor = foreground, shape = CardShape) {
                            Text(
                                    badge.string("label").orEmpty(),
                                    Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                    style = type.labelMedium
                            )
                        }
                    }
                    val buttons = node.cardButtons()
                    if (buttons.isNotEmpty()) {
                        Row(
                                Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) { buttons.forEach { RenderButton(it, context.act, Modifier.weight(1f)) } }
                    }
                }
            }
        }
        "list" -> {
            val items = node.children()
            if (items.isEmpty()) Text(node.string("empty_text").orEmpty(), color = SecondaryText)
            else
                    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        RenderChildren(items, context, files)
                    }
        }
        "image" -> node.string("url")?.let { RemoteImage(context, it, node.string("alt")) }
        "divider" -> HorizontalDivider(color = Border)
        "progress" -> {
            node.string("label")?.let { Text(it, style = type.bodySmall, color = SecondaryText) }
            val percent = (node.string("value")?.toIntOrNull() ?: 0).coerceIn(0, 100)
            LinearProgressIndicator(
                    progress = { percent / 100f },
                    modifier = Modifier.fillMaxWidth()
            )
        }
        "menu" ->
                node.objects("items").forEach { item ->
                    val label = item.string("label").orEmpty()
                    val image = icon(item.string("icon"))
                    val action = item.obj("action")?.action()
                    if (label.isBlank() && image != null) {
                        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                            Surface(
                                    color = MaterialTheme.colorScheme.primaryContainer,
                                    shape = CardShape
                            ) {
                                Icon(
                                        image,
                                        null,
                                        Modifier.padding(14.dp).size(28.dp),
                                        tint = MaterialTheme.colorScheme.primary
                                )
                            }
                        }
                    } else if (action != null) {
                        TextButton(onClick = { context.act(action) }) {
                            image?.let { Icon(it, null, Modifier.padding(end = 8.dp)) }
                            Text(label)
                        }
                    }
                }
        "steps" ->
                OutlinedCard(
                        Modifier.fillMaxWidth(),
                        shape = CardShape,
                        border = BorderStroke(1.dp, Border),
                        colors =
                                CardDefaults.outlinedCardColors(
                                        containerColor = MaterialTheme.colorScheme.surface
                                )
                ) {
                    Column(
                            Modifier.padding(16.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Text(node.string("title").orEmpty(), style = type.titleMedium)
                        node.labels("items").forEach {
                            Text(it, style = type.bodyMedium, color = SecondaryText)
                        }
                    }
                }
        "switcher" ->
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(node.string("label").orEmpty(), style = type.labelLarge)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        node.objects("options").forEach { option ->
                            option.string("target")?.let { target ->
                                FilterChip(
                                        selected = option.flag("selected"),
                                        onClick = { context.replace(target) },
                                        label = { Text(option.string("label").orEmpty()) },
                                        modifier = Modifier.weight(1f).heightIn(min = 48.dp),
                                        shape = FieldShape
                                )
                            }
                        }
                    }
                }
        "form" -> RenderForm(node, context, files)
        "signature_pad", "photo_picker" ->
                node.string("key")?.let { name ->
                    CaptureField(node, context, files, files.files[name], files.errors[name]) {
                            attachment ->
                        files.files.setAttachment(name, attachment)
                        files.errors.remove(name)
                    }
                }
        "pdf_viewer" ->
                node.string("url")?.let {
                    PdfViewer(
                            context.http,
                            it,
                            context.session,
                            node.string("sha256"),
                            node.string("filename"),
                            node.flag("exportable"),
                            context.viewportHeight
                    )
                }
    }
}

@Composable
private fun RemoteImage(context: RenderContext, path: String, alt: String?) {
    val android = LocalContext.current
    val request =
            remember(android, path, context.session) {
                context.http.imageRequest(android, path, context.session)
            }
                    ?: return
    var open by remember(path) { mutableStateOf(false) }
    AsyncImage(
            model = request,
            contentDescription = alt,
            imageLoader = context.http.images,
            modifier =
                    Modifier.fillMaxWidth().heightIn(max = 260.dp).clickable(
                                    onClickLabel = "Agrandir l’image"
                            ) { open = true },
            contentScale = ContentScale.Fit
    )
    if (open)
            Dialog(
                    onDismissRequest = { open = false },
                    properties = DialogProperties(usePlatformDefaultWidth = false)
            ) {
                var scale by remember { mutableFloatStateOf(1f) }
                var offset by remember { mutableStateOf(Offset.Zero) }
                val transform = rememberTransformableState { zoom, pan, _ ->
                    scale = (scale * zoom).coerceIn(1f, 5f)
                    offset = if (scale > 1f) offset + pan else Offset.Zero
                }
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
                        TextButton(
                                onClick = { open = false },
                                modifier = Modifier.align(Alignment.End).heightIn(min = 48.dp)
                        ) { Text("Fermer") }
                        Box(
                                Modifier.fillMaxWidth()
                                        .weight(1f)
                                        .clipToBounds()
                                        .transformable(transform),
                                contentAlignment = Alignment.Center
                        ) {
                            AsyncImage(
                                    request,
                                    alt,
                                    imageLoader = context.http.images,
                                    contentScale = ContentScale.Fit,
                                    modifier =
                                            Modifier.fillMaxSize().graphicsLayer {
                                                scaleX = scale
                                                scaleY = scale
                                                translationX = offset.x
                                                translationY = offset.y
                                            }
                            )
                        }
                    }
                }
            }
}

@Composable
internal fun CaptureField(
        node: JsonObject,
        context: RenderContext,
        captures: ScreenAttachments,
        current: Attachment?,
        error: String?,
        compact: Boolean = false,
        change: (Attachment?) -> Unit
) {
    val label = node.string("label").orEmpty() + if (node.flag("required")) " *" else ""
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        if (node.type() == "photo_picker") {
            val android = LocalContext.current
            val name = node.string("key").orEmpty()
            val endpoint = node.uploadEndpoint()
            val state = captures.uploads[name]
            val path =
                    captures.previews[name]
                            ?: node.string("preview_url") ?: node.string("image_url")
            val preview =
                    remember(android, path, context.session) {
                        path?.let { context.http.imageRequest(android, it, context.session) }
                    }
            fun queue(submission: Submission) {
                captures.uploads[name] =
                        try {
                            context.http.queue(context.session).enqueue(submission)
                            UploadState.QUEUED
                        } catch (_: Exception) {
                            UploadState.FAILED
                        }
            }
            fun upload(attachment: Attachment) {
                if (endpoint == null || attachment.file.length() == 0L) return
                captures.uploads[name] = UploadState.SENDING
                val submission = photoSubmission(endpoint, attachment)
                context.http.work.launch {
                    try {
                        val reply = context.http.submit(submission, context.session)
                        val url = uploadPreview(reply.code, reply.body)
                        when {
                            url != null -> {
                                captures.previews[name] = url
                                captures.uploads.remove(name)
                            }
                            reply.code >= 500 || reply.code in setOf(408, 429) -> queue(submission)
                            else -> captures.uploads[name] = UploadState.FAILED
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: IOException) {
                        queue(submission)
                    } catch (_: Exception) {
                        captures.uploads[name] = UploadState.FAILED
                    }
                }
            }
            PhotoPicker(
                    label,
                    current,
                    compact,
                    preview,
                    context.http.images,
                    state == UploadState.SENDING
            ) { attachment ->
                change(attachment)
                if (attachment != null) upload(attachment) else captures.uploads.remove(name)
            }
            when (state) {
                UploadState.SENDING -> LinearProgressIndicator(Modifier.fillMaxWidth())
                UploadState.QUEUED ->
                        Text(
                                "Envoi différé : la photo partira dès le retour du réseau.",
                                style = MaterialTheme.typography.bodySmall,
                                color = SecondaryText
                        )
                UploadState.FAILED ->
                        TextButton(onClick = { current?.let(::upload) }) {
                            Text("Envoi impossible. Réessayez.")
                        }
                null -> Unit
            }
        } else SignaturePad(label, current, change)
        FieldMessage(error, node.string("hint"))
    }
}
