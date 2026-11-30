package mg.gestionlocative.sdui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import androidx.compose.ui.platform.LocalContext
import kotlinx.serialization.json.JsonObject
import mg.gestionlocative.core.Attachment
import mg.gestionlocative.core.Http
import mg.gestionlocative.core.Submission
import mg.gestionlocative.native.PhotoPicker
import mg.gestionlocative.native.SignaturePad
import mg.gestionlocative.native.PdfViewer

internal class RenderContext(
    val http: Http, val session: String?, val act: (Action?) -> Unit,
    val submit: suspend (Submission, Boolean) -> FormResult, val finish: (FormResult) -> Unit
)

internal fun icon(name: String?) = when (name) {
    "home" -> "⌂"
    "building" -> "▦"
    "user" -> "●"
    "file" -> "▤"
    "money" -> "¤"
    "camera" -> "📷"
    "plus" -> "+"
    "check" -> "✓"
    "warning" -> "⚠"
    else -> null
}

@Composable
internal fun RenderElements(elements: List<JsonObject>, context: RenderContext) {
    val captures = elements.flatMap(::standaloneCaptures).associateBy { it.string("key") }
    val files = remember { ScreenAttachments() }
    files.fields = captures.values
    RenderChildren(elements, context, files)
}

private fun standaloneCaptures(node: JsonObject): List<JsonObject> = when (node.type()) {
    "container" -> node.objects("children").flatMap(::standaloneCaptures)
    "photo_picker", "signature_pad" -> listOf(node)
    else -> emptyList()
}

internal class ScreenAttachments {
    var fields: Collection<JsonObject> = emptyList()
    val files = mutableStateMapOf<String, Attachment>()
    val errors = mutableStateMapOf<String, String>()
}

@Composable
private fun RenderChildren(
    elements: List<JsonObject>, context: RenderContext, files: ScreenAttachments
) {
    elements.forEachIndexed { index, element ->
        key(index, element.type(), element.string("id"), element.string("key")) {
            RenderElement(element, context, files)
        }
    }
}

@Composable
private fun RenderElement(node: JsonObject, context: RenderContext, files: ScreenAttachments) {
    val label = node.string("label").orEmpty()
    val action = node.obj("action")?.action()
    when (node.type()) {
        "container" -> Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            RenderChildren(node.array("children").elements(), context, files)
        }
        "text" -> Text(node.string("value").orEmpty(), style = when (node.string("variant")) {
            "title" -> MaterialTheme.typography.headlineSmall
            "subtitle" -> MaterialTheme.typography.titleMedium
            "caption" -> MaterialTheme.typography.bodySmall
            else -> MaterialTheme.typography.bodyMedium
        })
        "button" -> if (action != null) {
            val click = { context.act(action) }
            when (node.string("variant")) {
                "secondary" -> OutlinedButton(onClick = click) { Text(label) }
                "danger" -> Button(
                    onClick = click,
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                ) { Text(label) }
                else -> Button(onClick = click) { Text(label) }
            }
        }
        "card" -> {
            val modifier = if (action == null) Modifier else Modifier.clickable { context.act(action) }
            Card(modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    node.string("image_url")?.let { RemoteImage(context, it, null) }
                    Text(node.string("title").orEmpty(), style = MaterialTheme.typography.titleMedium)
                    node.string("subtitle")?.let { Text(it) }
                    node.array("lines").filterIsInstance<kotlinx.serialization.json.JsonPrimitive>()
                        .forEach { Text(it.content) }
                    node.obj("badge")?.let { badge ->
                        val tone = when (badge.string("tone")) {
                            "success" -> MaterialTheme.colorScheme.tertiaryContainer
                            "warning" -> MaterialTheme.colorScheme.secondaryContainer
                            "error" -> MaterialTheme.colorScheme.errorContainer
                            else -> MaterialTheme.colorScheme.surfaceVariant
                        }
                        Surface(color = tone, shape = MaterialTheme.shapes.small) {
                            Text(badge.string("label").orEmpty(), Modifier.padding(horizontal = 8.dp, vertical = 4.dp))
                        }
                    }
                }
            }
        }
        "list" -> {
            val items = node.objects("items").filter { it.type() == "card" }
            if (items.isEmpty()) Text(node.string("empty_text").orEmpty())
            else Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { RenderChildren(items, context, files) }
        }
        "image" -> node.string("url")?.let { RemoteImage(context, it, node.string("alt")) }
        "divider" -> HorizontalDivider()
        "progress" -> {
            node.string("label")?.let { Text(it) }
            val percent = (node.string("value")?.toIntOrNull() ?: 0).coerceIn(0, 100)
            LinearProgressIndicator(progress = { percent / 100f }, modifier = Modifier.fillMaxWidth())
        }
        "menu" -> node.objects("items").forEach { item ->
            item.obj("action")?.action()?.let { target ->
                TextButton(onClick = { context.act(target) }) {
                    icon(item.string("icon"))?.let { Text("$it  ") }
                    Text(item.string("label").orEmpty())
                }
            }
        }
        "form" -> RenderForm(node, context, files)
        "signature_pad", "photo_picker" -> node.string("key")?.let { name ->
            CaptureField(node, files.files[name], files.errors[name]) { attachment ->
                if (attachment == null) files.files.remove(name) else files.files[name] = attachment
                files.errors.remove(name)
            }
        }
        "pdf_viewer" -> node.string("url")?.let { PdfViewer(context.http, it, context.session, node.string("sha256")) }
    }
}

@Composable
private fun RemoteImage(context: RenderContext, path: String, alt: String?) {
    val android = LocalContext.current
    val url = context.http.mediaUrl(path) ?: return
    val request = remember(android, url, context.session) { context.http.imageRequest(android, url, context.session) }
    AsyncImage(model = request, contentDescription = alt, imageLoader = context.http.images,
        modifier = Modifier.fillMaxWidth().heightIn(max = 260.dp))
}

@Composable
internal fun CaptureField(node: JsonObject, current: Attachment?, error: String?, change: (Attachment?) -> Unit) {
    val label = node.string("label").orEmpty() + if (node.flag("required")) " *" else ""
    if (node.type() == "photo_picker") PhotoPicker(label, current, change) else SignaturePad(label, current, change)
    error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
}
