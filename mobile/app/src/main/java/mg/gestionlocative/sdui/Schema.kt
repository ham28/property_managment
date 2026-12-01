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
    "form", "signature_pad", "photo_picker", "pdf_viewer", "steps", "switcher", "link", "alert"
)

internal fun List<JsonElement>.elements() = filterIsInstance<JsonObject>().filter { it.type() in elementTypes }

internal sealed interface Action {
    data class Navigate(val target: String) : Action
    data object Back : Action
    data object Refresh : Action
    data class OpenPdf(val url: String) : Action
    data class Confirm(val message: String, val then: Action) : Action
    data class Submit(val endpoint: String) : Action
    data class Share(val text: String) : Action
    data object Logout : Action
}

internal fun JsonObject.action(): Action? = when (type()) {
    "navigate" -> string("target")?.let(Action::Navigate)
    "back" -> Action.Back
    "refresh" -> Action.Refresh
    "open_pdf" -> string("url")?.let(Action::OpenPdf)
    "share" -> string("text")?.let(Action::Share)
    "logout" -> Action.Logout
    "submit" -> string("endpoint")?.takeIf {
        it.startsWith("/api/") && string("method") == "POST"
    }?.let(Action::Submit)
    "confirm" -> {
        val then = obj("then")?.action()
        val message = string("message")
        if (then != null && message != null) Action.Confirm(message, then) else null
    }
    else -> null
}

internal fun Action.Confirm.resolve(accepted: Boolean) = then.takeIf { accepted }

internal fun JsonObject.cardButtons() = objects("buttons").filter {
    it.type() == "button" && it.obj("action")?.action() != null
}

internal const val LOGIN = "/api/ui/login"
internal const val HOME = "/api/ui/home"

internal data class Screen(
    val title: String, val subtitle: String?, val centered: Boolean,
    val elements: List<JsonObject>, val tabs: List<JsonObject>,
    val focused: Boolean, val active: String?
)

internal fun activeTab(path: String, tabs: List<JsonObject>, active: String? = null): String? {
    val targets = tabs.mapNotNull { it.string("target") }
    return active?.takeIf { it in targets } ?: path.takeIf { it in targets }
        ?: targets.firstOrNull().takeIf { path == HOME }
}

internal fun parseScreen(body: String): Screen {
    val root = Json.parseToJsonElement(body) as? JsonObject ?: error("Écran invalide.")
    require(root.string("schema_version") == "1") { "Version d’écran non prise en charge." }
    val navigation = root.obj("navigation")?.takeIf { it.type() == "tabs" }
    val layout = root.string("layout")
    return Screen(root.string("title").orEmpty(), root.string("subtitle"), root.string("layout") == "centered",
        root.array("elements").elements(), navigation?.objects("items").orEmpty(),
        layout == "focused", navigation?.string("active"))
}

internal val captureTypes = setOf("photo_picker", "signature_pad")
private val inputTypes = captureTypes + setOf(
    "text", "number", "money", "date", "select", "textarea", "phone", "password", "switch", "list", "checklist"
)

internal fun JsonObject.formFields() = objects("fields").filter {
    when (it.type()) {
        "row" -> it.objects("fields").any { child -> child.isInput() }
        "chips" -> !it.string("fills").isNullOrBlank()
        else -> it.isInput()
    }
}

private fun JsonObject.isInput() = type() in inputTypes && !string("key").isNullOrBlank()
internal fun JsonObject.rowFields() = objects("fields").filter { it.isInput() }.take(2)
internal fun List<JsonObject>.inputFields() = flatMap {
    if (it.type() == "row") it.rowFields() else listOf(it).filter { child -> child.isInput() }
}

internal fun JsonObject.labels(key: String) = array(key)
    .mapNotNull { (it as? JsonPrimitive)?.takeIf(JsonPrimitive::isString)?.content }

internal fun fillChip(fields: List<JsonObject>, chip: JsonObject, value: String, values: MutableMap<String, String>): String? {
    val key = chip.string("fills") ?: return null
    if (value !in chip.labels("items") || fields.none { it.string("key") == key && it.type() !in captureTypes }) return null
    values[key] = value
    return key
}

internal fun compactMoney(value: String) = value.filterNot { it.isWhitespace() }
internal fun parseMoney(value: String): Long? = compactMoney(value).toLongOrNull()

internal fun formatMoney(value: String): String {
    val raw = compactMoney(value)
    val digits = raw.removePrefix("-").removePrefix("+")
    if (digits.any { it !in '0'..'9' }) return raw
    return raw.take(raw.length - digits.length) + digits.reversed().chunked(3).joinToString(" ").reversed()
}

internal fun JsonObject.inputValue(raw: String): JsonElement = when (type()) {
    "switch" -> JsonPrimitive(raw == "true")
    "money" -> parseMoney(raw)?.let(::JsonPrimitive) ?: JsonNull
    "number" -> raw.toBigDecimalOrNull()?.let(::JsonPrimitive) ?: JsonNull
    "select" -> objects("options").firstOrNull { it.string("value") == raw }?.get("value") ?: JsonPrimitive(raw)
    else -> JsonPrimitive(raw)
}

internal fun listValue(lines: List<String>) = JsonArray(lines.mapNotNull {
    it.trim().takeIf(String::isNotEmpty)?.let(::JsonPrimitive)
})

internal data class CheckOption(val value: JsonPrimitive, val label: String, val amount: Long)

internal fun JsonObject.checkOptions() = objects("options").mapNotNull {
    val value = it["value"] as? JsonPrimitive
    if (value == null || value == JsonNull) null
    else CheckOption(value, it.string("label").orEmpty(), it.string("amount")?.toLongOrNull() ?: 0)
}.distinctBy(CheckOption::value)

internal fun checklistValue(options: List<CheckOption>, checked: Set<JsonElement>) =
    JsonArray(options.filter { it.value in checked }.map(CheckOption::value))

internal fun checklistTotal(options: List<CheckOption>, checked: Set<JsonElement>): String {
    val total = options.asSequence().filter { it.value in checked }
        .fold(java.math.BigInteger.ZERO) { sum, option -> sum + option.amount.toBigInteger() }
    return "${formatMoney(total.toString())} Ar"
}

internal data class FormResult(
    val ok: Boolean, val message: String, val errors: Map<String, String>,
    val next: Action?, val token: String?
)

internal fun parseFormResult(body: String): FormResult {
    val root = runCatching { Json.parseToJsonElement(body) as? JsonObject }.getOrNull()
    return FormResult(
        root?.flag("ok") == true,
        root?.string("message") ?: root?.string("detail") ?: "La demande n’a pas abouti.",
        root?.obj("errors").orEmpty().mapNotNull { (key, value) ->
            (value as? JsonPrimitive)?.contentOrNull?.let { key to it }
        }.toMap(),
        root?.obj("next")?.action(), root?.string("token")
    )
}
