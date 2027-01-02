package blinktower.core

/** Battery charge (microamp-hours) and time at one moment. */
data class Charge(val microAmpHours: Long, val millis: Long)

/**
 * What [clips] clips cost on top of a phone that only keeps its screen on.
 * [full] is the charge of a full battery, or null if the phone does not say.
 */
fun batteryReport(
    idleStart: Charge, busyStart: Charge, end: Charge, clips: Int, full: Double?,
): String {
    val idle = (idleStart.microAmpHours - busyStart.microAmpHours).toDouble()
    val busy = (busyStart.microAmpHours - end.microAmpHours).toDouble()
    val idleMillis = busyStart.millis - idleStart.millis
    val busyMillis = end.millis - busyStart.millis
    val extra = busy - idle * busyMillis / idleMillis
    if (clips == 0 || extra <= 0) {
        return "Battery: the phone's battery gauge did not move enough to tell."
    }
    val perHundred = extra / 1000 / clips * 100
    val share = full?.let { " (%.1f%% of a full battery)".format(perHundred * 1000 / it * 100) }
    return "Battery: about %.0f mAh per 100 clips%s, on top of the screen."
        .format(perHundred, share ?: "")
}
