package mg.gestionlocative.sdui

import kotlinx.serialization.json.*

internal fun JsonObject.string(key: String) = (this[key] as? JsonPrimitive)?.contentOrNull
internal fun JsonObject.obj(key: String) = this[key] as? JsonObject
internal fun JsonObject.array(key: String) = (this[key] as? JsonArray).orEmpty()
internal fun JsonObject.objects(key: String) = array(key).filterIsInstance<JsonObject>()
internal fun JsonObject.flag(key: String) = (this[key] as? JsonPrimitive)?.booleanOrNull == true
internal fun JsonObject.type() = string("type")

private val elementTypes = setOf(
    "container", "text", "button", "card", "list", "image", "divider", "progress", "menu",
    "form", "signature_pad", "photo_picker", "pdf_viewer"
)

internal fun List<JsonElement>.elements() = filterIsInstance<JsonObject>().filter { it.type() in elementTypes }

internal sealed interface Action {
    data class Navigate(val target: String) : Action
    data object Back : Action
    data object Refresh : Action
    data class OpenPdf(val url: String) : Action
    data class Confirm(val message: String, val then: Action) : Action
}

internal fun JsonObject.action(): Action? = when (type()) {
    "navigate" -> string("target")?.let(Action::Navigate)
    "back" -> Action.Back
    "refresh" -> Action.Refresh
    "open_pdf" -> string("url")?.let(Action::OpenPdf)
    "confirm" -> {
        val then = obj("then")?.action()
        val message = string("message")
        if (then != null && message != null) Action.Confirm(message, then) else null
    }
    else -> null
}

internal data class Screen(val title: String, val elements: List<JsonObject>, val tabs: List<JsonObject>)
internal fun parseScreen(body: String): Screen {
    val root = Json.parseToJsonElement(body) as? JsonObject ?: error("Écran invalide.")
    require(root.string("schema_version") == "1") { "Version d’écran non prise en charge." }
    val tabs = root.obj("navigation")?.takeIf { it.type() == "tabs" }?.objects("items").orEmpty()
    return Screen(root.string("title").orEmpty(), root.array("elements").elements(), tabs)
}

internal data class FormResult(
    val ok: Boolean, val message: String, val errors: Map<String, String>,
    val next: Action?, val token: String?
)

internal fun parseFormResult(body: String): FormResult {
    val root = runCatching { Json.parseToJsonElement(body) as? JsonObject }.getOrNull()
    return FormResult(
        root?.flag("ok") == true,
        root?.string("message") ?: "La demande n’a pas abouti.",
        root?.obj("errors").orEmpty().mapNotNull { (key, value) ->
            (value as? JsonPrimitive)?.contentOrNull?.let { key to it }
        }.toMap(),
        root?.obj("next")?.action(), root?.string("token")
    )
}
