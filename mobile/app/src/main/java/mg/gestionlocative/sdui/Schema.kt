package mg.gestionlocative.sdui

import java.net.URLEncoder
import kotlinx.serialization.json.*
import mg.gestionlocative.core.Attachment
import mg.gestionlocative.core.Patch
import mg.gestionlocative.core.Submission

internal fun JsonObject.string(key: String) = (this[key] as? JsonPrimitive)?.contentOrNull

internal fun JsonObject.obj(key: String) = this[key] as? JsonObject

internal fun JsonObject.array(key: String) = (this[key] as? JsonArray).orEmpty()

internal fun JsonObject.objects(key: String) = array(key).filterIsInstance<JsonObject>()

internal fun JsonObject.flag(key: String) = (this[key] as? JsonPrimitive)?.booleanOrNull == true

internal fun JsonObject.patches(): List<Patch> =
        array("optimistic").mapNotNull { element ->
                val patch = element as? JsonObject ?: return@mapNotNull null
                val path = patch.string("path") ?: return@mapNotNull null
                Patch(path, patch["value"] ?: JsonNull)
        }

internal fun JsonObject.type() = string("type")

private val elementTypes =
        setOf(
                "container",
                "text",
                "button",
                "card",
                "list",
                "image",
                "divider",
                "progress",
                "menu",
                "form",
                "signature_pad",
                "photo_picker",
                "pdf_viewer",
                "steps",
                "switcher",
                "link",
                "alert",
                "bar_chart",
                "stacked_bar",
                "table",
                "filters",
                "sort",
                "row"
        )

internal fun List<JsonElement>.elements() =
        filterIsInstance<JsonObject>().filter { it.type() in elementTypes }

internal sealed interface Action {
        data class Navigate(val target: String, val reset: Boolean = false) : Action
        data class Back(val count: Int = 1) : Action
        data object Refresh : Action
        data class OpenPdf(val url: String) : Action
        data class Confirm(val message: String, val then: Action) : Action
        data class Submit(
                val endpoint: String,
                val offline: Boolean = false,
                val optimistic: List<Patch> = emptyList()
        ) : Action
        data class Share(val text: String) : Action
        data class Call(val phone: String) : Action
        data class Sms(val phone: String, val text: String) : Action
        data object Logout : Action
}

internal fun JsonObject.action(): Action? =
        when (type()) {
                "navigate" -> string("target")?.let { Action.Navigate(it, flag("reset")) }
                "back" -> Action.Back(string("count")?.toIntOrNull()?.coerceAtLeast(1) ?: 1)
                "refresh" -> Action.Refresh
                "open_pdf" -> string("url")?.let(Action::OpenPdf)
                "share" -> string("text")?.let(Action::Share)
                "call" -> string("phone")?.takeIf { contactUri(it) != null }?.let(Action::Call)
                "sms" ->
                        string("phone")?.takeIf { contactUri(it) != null }?.let {
                                Action.Sms(it, string("text").orEmpty())
                        }
                "logout" -> Action.Logout
                "submit" ->
                        string("endpoint")
                                ?.takeIf { it.startsWith("/api/") && string("method") == "POST" }
                                ?.let { Action.Submit(it, flag("offline_queue"), patches()) }
                "confirm" -> {
                        val then = obj("then")?.action()
                        val message = string("message")
                        if (then != null && message != null) Action.Confirm(message, then) else null
                }
                else -> null
        }

internal fun List<String>.navigate(action: Action.Navigate): List<String> =
        when {
                action.reset -> listOf(action.target)
                lastOrNull() == action.target -> this
                else -> this + action.target
        }

internal fun List<String>.pop(count: Int): List<String> =
        take((size - count.coerceAtLeast(1)).coerceAtLeast(1))

internal fun JsonObject.preparedValue(raw: String): String =
        if (flag("strip_spaces")) raw.filterNot(Char::isWhitespace) else raw

internal fun JsonObject.patternError(raw: String): String? {
        val pattern = string("pattern") ?: return null
        val value = preparedValue(raw).let { if (type() == "password") it else it.trim() }
        if (value.isEmpty()) return null
        return if (runCatching { Regex(pattern).matches(value) }.getOrDefault(true)) null
        else string("pattern_message") ?: "Vérifiez cette valeur."
}

internal fun JsonObject.uploadEndpoint(): String? =
        obj("upload")?.takeIf { it.string("method") == "POST" }?.string("endpoint")?.takeIf {
                it.startsWith("/api/")
        }

internal fun photoSubmission(endpoint: String, photo: Attachment) =
        Submission(endpoint, "POST", JsonObject(emptyMap()), mapOf("file" to photo))

internal fun requestId(): String = java.util.UUID.randomUUID().toString()

internal fun uploadPreview(code: Int, body: String): String? {
        if (code != 200) return null
        val result = runCatching { Json.parseToJsonElement(body) as? JsonObject }.getOrNull()
        return result?.takeIf { it.flag("ok") }?.string("preview_url")?.takeIf(String::isNotBlank)
}

internal fun contactUri(phone: String, message: String? = null): String? {
        val number = phone.filterNot { it.isWhitespace() || it in "().-" }
        if (!number.removePrefix("+").let {
                        it.isNotEmpty() && it.all { digit -> digit in '0'..'9' }
                }
        )
                return null
        if (message == null) return "tel:$number"
        val body = URLEncoder.encode(message, "UTF-8").replace("+", "%20")
        return "smsto:$number?body=$body"
}

internal fun JsonObject.children() =
        when (type()) {
                "container", "row" -> array("children").elements()
                "list" -> objects("items").filter { it.type() == "card" }
                else -> emptyList()
        }

internal fun List<JsonObject>.descendants(): List<JsonObject> = flatMap {
        listOf(it) + it.children().descendants()
}

internal fun List<JsonObject>.pinnedRows(): List<List<JsonObject>> = buildList {
        val run = mutableListOf<JsonObject>()
        for (node in descendants()) {
                if (node.type() == "button" &&
                                node.flag("pinned") &&
                                node.obj("action")?.action() != null
                ) {
                        run.add(node)
                } else {
                        addAll(run.chunked(2))
                        run.clear()
                }
        }
        addAll(run.chunked(2))
}

internal enum class TableMark(val symbol: String, val tone: String, val label: String) {
        PAID("✓", "success", "Payé"),
        PENDING("…", "warning", "À valider"),
        LATE("!", "error", "En retard"),
        NONE("–", "neutral", "Sans échéance"),
}

internal fun tableMark(value: String?) =
        TableMark.entries.firstOrNull { it.name.equals(value, true) } ?: TableMark.NONE

internal fun JsonObject.tableLegend() =
        objects("legend").mapNotNull { item ->
                item.string("label")?.let { tableMark(item.string("symbol")) to it }
        }

internal fun JsonObject.tableColumnLayout(): Pair<String, List<String>> {
        val columns = labels("columns")
        val firstColumn = columns.firstOrNull().orEmpty().ifBlank { "Locataire" }
        val rows = objects("rows")
        val firstIsTenant =
                columns.size > 1 &&
                        (columns.first() == "Locataire" ||
                                rows.isNotEmpty() &&
                                        rows.all { it.objects("cells").size == columns.size - 1 })
        return if (firstIsTenant) firstColumn to columns.drop(1) else "Locataire" to columns
}

internal fun JsonObject.tableFocusColumn() = (this["focus_column"] as? JsonPrimitive)?.intOrNull

internal fun Action.Confirm.resolve(accepted: Boolean) = then.takeIf { accepted }

internal fun JsonObject.cardButtons() =
        objects("buttons").filter { it.type() == "button" && it.obj("action")?.action() != null }

internal const val LOGIN = "/api/ui/login"
internal const val HOME = "/api/ui/home"
internal const val PENDING = "/app/pending"

internal fun JsonElement.screenTargets(): List<String> {
        val targets = mutableListOf<String>()
        fun walk(element: JsonElement) {
                when (element) {
                        is JsonObject -> {
                                (element["target"] as? JsonPrimitive)
                                        ?.contentOrNull
                                        ?.takeIf { it.startsWith("/api/ui/") }
                                        ?.let(targets::add)
                                element.values.forEach(::walk)
                        }
                        is JsonArray -> element.forEach(::walk)
                        else -> Unit
                }
        }
        walk(this)
        return targets.distinct()
}

private val deferredTargetTypes = setOf("filters", "sort", "switcher")

internal fun JsonElement.screenLinks(): Pair<List<String>, List<String>> {
        val primary = mutableListOf<String>()
        val deferred = mutableListOf<String>()
        fun walk(element: JsonElement, secondary: Boolean) {
                when (element) {
                        is JsonObject -> {
                                (element["target"] as? JsonPrimitive)?.contentOrNull
                                        ?.takeIf { it.startsWith("/api/ui/") }
                                        ?.let {
                                                if (secondary) deferred.add(it) else primary.add(it)
                                        }
                                val nested = secondary || element.type() in deferredTargetTypes
                                element.values.forEach { walk(it, nested) }
                        }
                        is JsonArray -> element.forEach { walk(it, secondary) }
                        else -> Unit
                }
        }
        walk(this, false)
        return primary.distinct() to deferred.distinct()
}

internal data class Screen(
        val title: String,
        val subtitle: String?,
        val centered: Boolean,
        val elements: List<JsonObject>,
        val tabs: List<JsonObject>,
        val focused: Boolean,
        val active: String?
)

internal fun activeTab(path: String, tabs: List<JsonObject>, active: String? = null): String? {
        val targets = tabs.mapNotNull { it.string("target") }
        return active?.takeIf { it in targets }
                ?: path.takeIf { it in targets } ?: targets.firstOrNull().takeIf { path == HOME }
}

internal fun parseScreen(body: String): Screen {
        val root = Json.parseToJsonElement(body) as? JsonObject ?: error("Écran invalide.")
        require(root.string("schema_version") == "1") { "Version d’écran non prise en charge." }
        val navigation = root.obj("navigation")?.takeIf { it.type() == "tabs" }
        val layout = root.string("layout")
        return Screen(
                root.string("title").orEmpty(),
                root.string("subtitle"),
                root.string("layout") == "centered",
                root.array("elements").elements(),
                navigation?.objects("items").orEmpty(),
                layout == "focused",
                navigation?.string("active")
        )
}

internal fun applyPatches(body: String, patches: List<Patch>): String {
        if (patches.isEmpty()) return body
        var root = runCatching { Json.parseToJsonElement(body) }.getOrNull() ?: return body
        for (patch in patches) root = root.patched(patch.path, patch.value)
        return root.toString()
}

private fun JsonElement.patched(path: String, value: JsonElement): JsonElement {
        if (!path.startsWith("/")) return this
        val tokens = path.substring(1).split('/').map { it.replace("~1", "/").replace("~0", "~") }
        fun walk(node: JsonElement?, index: Int): JsonElement? {
                return when (val current = node) {
                        is JsonObject -> {
                                val token = tokens[index]
                                if (index == tokens.lastIndex)
                                        JsonObject(current + (token to value))
                                else
                                        walk(current[token], index + 1)?.let { updated ->
                                                JsonObject(current + (token to updated))
                                        }
                        }
                        is JsonArray -> {
                                val position = tokens[index].toIntOrNull() ?: return null
                                if (position !in current.indices) return null
                                if (index == tokens.lastIndex)
                                        JsonArray(
                                                current.toMutableList().apply {
                                                        this[position] = value
                                                }
                                        )
                                else
                                        walk(current[position], index + 1)?.let { updated ->
                                                JsonArray(
                                                        current.toMutableList().apply {
                                                                this[position] = updated
                                                        }
                                                )
                                        }
                        }
                        else -> null
                }
        }
        return walk(this, 0) ?: this
}

internal val captureTypes = setOf("photo_picker", "signature_pad")
private val inputTypes =
        captureTypes +
                setOf(
                        "text",
                        "number",
                        "money",
                        "date",
                        "select",
                        "textarea",
                        "phone",
                        "password",
                        "switch",
                        "list",
                        "checklist",
                        "segmented"
                )

internal fun JsonObject.formFields() =
        objects("fields").filter {
                when (it.type()) {
                        "row" -> it.objects("fields").any { child -> child.isInput() }
                        "chips" -> !it.string("fills").isNullOrBlank()
                        else ->
                                it.isInput() ||
                                        (it.type() in elementTypes &&
                                                it.type() !in captureTypes &&
                                                it.type() != "form")
                }
        }

private fun JsonObject.isInput() = type() in inputTypes && !string("key").isNullOrBlank()

internal fun JsonObject.rowFields() = objects("fields").filter { it.isInput() }.take(2)

internal fun List<JsonObject>.inputFields() = flatMap {
        if (it.type() == "row") it.rowFields() else listOf(it).filter { child -> child.isInput() }
}

internal fun JsonObject.visibleWhen(value: (String) -> String?): Boolean {
        val condition = obj("visible_when") ?: return true
        val key = condition.string("key") ?: return false
        val expected = condition.string("equals") ?: return false
        return value(key) == expected
}

internal fun List<JsonObject>.visibleFormFields(values: Map<String, String>): List<JsonObject> {
        val inputs = inputFields().associateBy { it.string("key") }
        val parents =
                filter { it.type() == "row" }
                        .flatMap { row -> row.rowFields().map { it.string("key") to row } }
                        .toMap()
        fun visible(node: JsonObject, chain: Set<String>): Boolean =
                node.visibleWhen { key ->
                        val field = inputs[key]
                        if (field == null ||
                                        key in chain ||
                                        !visible(field, chain + key) ||
                                        parents[key]?.let { !visible(it, chain + key) } == true
                        )
                                null
                        else values[key] ?: field.string("value")
                }
        fun filterNodes(nodes: List<JsonObject>): List<JsonObject> =
                nodes.mapNotNull { node ->
                        if (!visible(node, emptySet())) null
                        else if (node.type() == "row" || node.type() == "container") {
                                val key = if (node.type() == "row") "fields" else "children"
                                val children =
                                        filterNodes(
                                                if (key == "fields") node.rowFields()
                                                else node.children()
                                        )
                                if (children.isEmpty()) null
                                else JsonObject(node + (key to JsonArray(children)))
                        } else node
                }
        return filterNodes(this)
}

internal fun JsonObject.labels(key: String) =
        array(key).mapNotNull { (it as? JsonPrimitive)?.takeIf(JsonPrimitive::isString)?.content }

internal fun fillChip(
        fields: List<JsonObject>,
        chip: JsonObject,
        value: String,
        values: MutableMap<String, String>
): String? {
        val key = chip.string("fills") ?: return null
        if (value !in chip.labels("items") ||
                        fields.none { it.string("key") == key && it.type() !in captureTypes }
        )
                return null
        values[key] = value
        return key
}

internal fun compactMoney(value: String) = value.filterNot { it.isWhitespace() }

internal fun parseMoney(value: String): Long? = compactMoney(value).toLongOrNull()

internal fun formatMoney(value: String): String {
        val raw = compactMoney(value)
        val digits = raw.removePrefix("-").removePrefix("+")
        if (digits.any { it !in '0'..'9' }) return raw
        return raw.take(raw.length - digits.length) +
                digits.reversed().chunked(3).joinToString(" ").reversed()
}

internal fun JsonObject.inputValue(raw: String): JsonElement =
        when (type()) {
                "switch" -> JsonPrimitive(raw == "true")
                "money" -> parseMoney(raw)?.let(::JsonPrimitive) ?: JsonNull
                "number" -> raw.toBigDecimalOrNull()?.let(::JsonPrimitive) ?: JsonNull
                "select", "segmented" ->
                        objects("options").firstOrNull { it.string("value") == raw }?.get("value")
                                ?: JsonPrimitive(raw)
                else -> JsonPrimitive(raw)
        }

internal fun listValue(lines: List<String>) =
        JsonArray(lines.mapNotNull { it.trim().takeIf(String::isNotEmpty)?.let(::JsonPrimitive) })

internal data class CheckOption(val value: JsonPrimitive, val label: String, val amount: Long)

internal fun JsonObject.checkOptions() =
        objects("options")
                .mapNotNull {
                        val value = it["value"] as? JsonPrimitive
                        if (value == null || value == JsonNull) null
                        else
                                CheckOption(
                                        value,
                                        it.string("label").orEmpty(),
                                        it.string("amount")?.toLongOrNull() ?: 0
                                )
                }
                .distinctBy(CheckOption::value)

internal fun checklistValue(options: List<CheckOption>, checked: Set<JsonElement>) =
        JsonArray(options.filter { it.value in checked }.map(CheckOption::value))

internal fun checklistTotal(options: List<CheckOption>, checked: Set<JsonElement>): String {
        val total =
                options.asSequence().filter { it.value in checked }.fold(
                                java.math.BigInteger.ZERO
                        ) { sum, option -> sum + option.amount.toBigInteger() }
        return "${formatMoney(total.toString())} Ar"
}

internal data class FormResult(
        val ok: Boolean,
        val message: String,
        val errors: Map<String, String>,
        val next: Action?,
        val token: String?
)

internal fun formMessage(body: String): String {
        val root = runCatching { Json.parseToJsonElement(body) as? JsonObject }.getOrNull()
        val title = root?.string("message") ?: root?.string("detail")
        val errors =
                root?.obj("errors")
                        .orEmpty()
                        .values
                        .mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                        .filter(String::isNotBlank)
        return title?.takeIf(String::isNotBlank)
                ?: errors.joinToString(" ").ifBlank { "La demande n’a pas abouti." }
}

internal fun parseFormResult(body: String): FormResult {
        val root = runCatching { Json.parseToJsonElement(body) as? JsonObject }.getOrNull()
        return FormResult(
                root?.flag("ok") == true,
                formMessage(body),
                root?.obj("errors")
                        .orEmpty()
                        .mapNotNull { (key, value) ->
                                (value as? JsonPrimitive)?.contentOrNull?.let { key to it }
                        }
                        .toMap(),
                root?.obj("next")?.action(),
                root?.string("token")
        )
}
