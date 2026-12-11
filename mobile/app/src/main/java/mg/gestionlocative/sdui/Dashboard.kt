package mg.gestionlocative.sdui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonObject

private fun chartColor(tone: String?) =
        when (tone) {
            "success" -> Color(0xFF15803D)
            "warning" -> Color(0xFFB45309)
            "error" -> Color(0xFFB91C1C)
            else -> FieldBorder
        }

internal fun JsonObject.percent() = (string("value")?.toIntOrNull() ?: 0).coerceIn(0, 100)

@Composable
internal fun BarChart(node: JsonObject) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        node.string("title")?.let { Text(it, style = MaterialTheme.typography.titleMedium) }
        node.string("subtitle")?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = SecondaryText)
        }
        Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            node.objects("bars").forEach { bar ->
                val value = bar.percent()
                val label = bar.string("label").orEmpty()
                Column(
                        Modifier.width(54.dp).clearAndSetSemantics {
                            contentDescription = "$label : $value pour cent"
                        },
                        horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Column(
                            Modifier.height(94.dp),
                            verticalArrangement = Arrangement.Bottom,
                            horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Text("$value%", style = MaterialTheme.typography.labelSmall)
                        Box(
                                Modifier.width(26.dp)
                                        .height((70 * value / 100f).dp)
                                        .background(chartColor(bar.string("tone")), FieldShape)
                        )
                    }
                    Text(label, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}

@Composable
internal fun StackedBar(node: JsonObject) {
    val segments =
            node.objects("segments").mapNotNull { item ->
                item.string("value")?.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 }?.let {
                    item to it
                }
            }
    val scale = segments.maxOfOrNull { it.second } ?: 0.0
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        node.string("title")?.let { Text(it, style = MaterialTheme.typography.titleMedium) }
        Row(
                Modifier.fillMaxWidth()
                        .height(12.dp)
                        .clip(CircleShape)
                        .background(MaterialTheme.colorScheme.secondaryContainer)
        ) {
            if (scale > 0)
                    segments.forEach { (segment, value) ->
                        val weight = (value / scale).toFloat()
                        if (weight > 0f)
                                Box(
                                        Modifier.weight(weight)
                                                .fillMaxHeight()
                                                .background(chartColor(segment.string("tone")))
                                )
                    }
        }
        Text(
                segments.joinToString(" · ") { (segment, _) ->
                    "${segment.string("label").orEmpty()} ${segment.string("value")}"
                },
                style = MaterialTheme.typography.bodySmall
        )
    }
}

@Composable
internal fun DataTable(node: JsonObject, act: (Action?) -> Unit) {
    val (tenantHeading, headings) = node.tableColumnLayout()
    val rows = node.objects("rows")
    val scroll = rememberScrollState()
    val density = LocalDensity.current
    val focus = node.tableFocusColumn()?.takeIf { it in headings.indices }
    LaunchedEffect(Unit) {
        if (focus != null && focus > 0)
                scroll.scrollTo(with(density) { (68.dp * focus).roundToPx() })
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
            Column(Modifier.width(148.dp)) {
                Text(
                        tenantHeading,
                        Modifier.fillMaxWidth()
                                .height(38.dp)
                                .wrapContentHeight(Alignment.CenterVertically),
                        style = MaterialTheme.typography.labelMedium
                )
                rows.forEach { line ->
                    val action = line.obj("action")?.action()
                    Column(
                            Modifier.fillMaxWidth()
                                    .height(58.dp)
                                    .then(
                                            if (action == null) Modifier
                                            else
                                                    Modifier.clickable(
                                                            onClickLabel =
                                                                    "Ouvrir la fiche de ${line.string("title").orEmpty()}"
                                                    ) { act(action) }
                                    )
                                    .padding(end = 6.dp),
                            verticalArrangement = Arrangement.Center
                    ) {
                        Text(
                                line.string("title").orEmpty(),
                                style = MaterialTheme.typography.labelMedium,
                                maxLines = 1
                        )
                        line.string("subtitle")?.let {
                            Text(
                                    it,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = SecondaryText,
                                    maxLines = 1
                            )
                        }
                    }
                    HorizontalDivider(color = Border)
                }
            }
            Column(Modifier.weight(1f).horizontalScroll(scroll)) {
                val width = 68.dp * headings.size
                Row(
                        Modifier.width(width).height(38.dp),
                        verticalAlignment = Alignment.CenterVertically
                ) {
                    headings.forEach { label ->
                        Box(Modifier.width(68.dp), contentAlignment = Alignment.Center) {
                            Text(label, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
                rows.forEach { line ->
                    val action = line.obj("action")?.action()
                    val target =
                            if (action == null) Modifier
                            else
                                    Modifier.clickable(
                                            onClickLabel =
                                                    "Ouvrir la fiche de ${line.string("title").orEmpty()}"
                                    ) { act(action) }
                    Row(
                            Modifier.width(width).height(58.dp).then(target),
                            verticalAlignment = Alignment.CenterVertically
                    ) {
                        val cells = line.objects("cells")
                        headings.indices.forEach { index ->
                            Box(Modifier.width(68.dp), contentAlignment = Alignment.Center) {
                                Mark(tableMark(cells.getOrNull(index)?.string("symbol")))
                            }
                        }
                    }
                    HorizontalDivider(color = Border)
                }
            }
        }
        val legend = node.tableLegend()
        if (legend.isNotEmpty())
                Text(
                        legend.joinToString(" · ") { (mark, label) -> "${mark.symbol} $label" },
                        style = MaterialTheme.typography.bodySmall,
                        color = SecondaryText
                )
    }
}

@Composable
private fun Mark(mark: TableMark) {
    val (background, foreground) = badgeColors(mark.tone)
    Box(
            Modifier.size(24.dp).background(background, CircleShape).clearAndSetSemantics {
                contentDescription = mark.label
            },
            contentAlignment = Alignment.Center
    ) { Text(mark.symbol, color = foreground, style = MaterialTheme.typography.labelMedium) }
}

@Composable
internal fun Filters(node: JsonObject, replace: (String) -> Unit) {
    Row(
            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        node.objects("options").forEach { option ->
            option.string("target")?.let { target ->
                FilterChip(
                        option.flag("selected"),
                        { replace(target) },
                        { Text(option.string("label").orEmpty()) },
                        modifier = Modifier.heightIn(min = 48.dp),
                        shape = FieldShape,
                        colors =
                                FilterChipDefaults.filterChipColors(
                                        selectedContainerColor = MaterialTheme.colorScheme.primary,
                                        selectedLabelColor = MaterialTheme.colorScheme.onPrimary
                                )
                )
            }
        }
    }
}

@Composable
internal fun Sort(node: JsonObject, replace: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(
                onClick = { expanded = true },
                modifier = Modifier.heightIn(min = 48.dp),
                shape = FieldShape
        ) { Text(node.string("label").orEmpty()) }
        DropdownMenu(expanded, { expanded = false }) {
            node.objects("options").forEach { option ->
                option.string("target")?.let { target ->
                    DropdownMenuItem(
                            text = { Text(option.string("label").orEmpty()) },
                            onClick = {
                                expanded = false
                                replace(target)
                            }
                    )
                }
            }
        }
    }
}
