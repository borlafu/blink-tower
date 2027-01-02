package blinktower.core

/**
 * Turns what was seen in a clip into a risk level. Same rules as `backend/intel/risk.py`,
 * minus the parts that need a second model (uniforms, behaviour) or care alerts.
 * `tests/test_android_rules.py` checks that both give the same answers.
 */

enum class Risk { INFO, LOW, MEDIUM, HIGH }

/** What a camera looks at, which decides how odd a stranger there is. */
enum class Zone { ENTRY, PRIVATE, STREET }

/** What the detector saw. [unsure] means the only person was a faint "maybe". */
data class Scene(
    val people: Int,
    val unsure: Boolean,
    val animals: List<String>,
    val vehicles: List<String>,
    val summary: String,
)

data class Assessment(val risk: Risk, val reasons: List<String>)

private const val NIGHT_START = 22
private const val NIGHT_END = 7

fun isNight(hour: Int): Boolean = hour >= NIGHT_START || hour < NIGHT_END

private fun strangerRisk(zone: Zone, night: Boolean): Risk = when (zone) {
    Zone.PRIVATE -> Risk.HIGH
    Zone.STREET -> if (night) Risk.MEDIUM else Risk.LOW
    Zone.ENTRY -> if (night) Risk.HIGH else Risk.MEDIUM
}

private fun place(zone: Zone, night: Boolean): String {
    if (zone == Zone.PRIVATE) return "in a private zone"
    val where = if (zone == Zone.STREET) "on a street camera" else "at an entrance"
    return "$where ${if (night) "at night" else "by day"}"
}

/** [known] are names matched by face matching on the phone. */
fun assess(scene: Scene, known: List<String>, zone: Zone, night: Boolean): Assessment {
    val reasons = mutableListOf<String>()
    val strangers = maxOf(0, scene.people - known.size)
    val names = known.joinToString(", ")
    var risk: Risk
    if (strangers > 0) {
        risk = strangerRisk(zone, night)
        reasons += if (strangers == 1) "a person was not recognised"
        else "$strangers people were not recognised"
        reasons += place(zone, night)
        if (known.isNotEmpty()) reasons += "$names also present"
    } else if (known.isNotEmpty()) {
        risk = Risk.LOW
        reasons += "recognised $names"
    } else if (scene.animals.isNotEmpty()) {
        risk = Risk.LOW
        reasons += "only animals: ${scene.animals.joinToString(", ")}"
    } else if (scene.vehicles.isNotEmpty()) {
        risk = Risk.LOW
        reasons += "only vehicles: ${scene.vehicles.joinToString(", ")}"
    } else {
        risk = Risk.INFO
        reasons += "nothing of interest visible"
    }
    if (scene.unsure && risk < Risk.MEDIUM) {
        risk = Risk.MEDIUM
        reasons += "the picture was too unclear to be sure"
    }
    return Assessment(risk, reasons)
}

/** A clip nobody looked at is not a safe clip: ask a human to check it. */
fun unanalyzed(reason: String) = Assessment(Risk.MEDIUM, listOf(reason))
