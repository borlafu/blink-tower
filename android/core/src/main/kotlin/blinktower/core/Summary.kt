package blinktower.core

/** Combines the detections of all frames. Same logic as `backend/intel/detector.py`. */

const val PERSON = "person"
const val POSSIBLE = 0.3f // Between the two a detection is only a "maybe".
const val CERTAIN = 0.5f
private const val SAME_PLACE_IOU = 0.6f
private const val PARKED_SHARE = 0.5

// COCO class numbers. Large wild animals are usually a misread pet or fox.
internal val ANIMALS = mapOf(
    14 to "bird", 15 to "cat", 16 to "dog", 17 to "horse", 18 to "sheep", 19 to "cow",
    20 to "animal", 21 to "animal", 22 to "animal", 23 to "animal",
)
internal val VEHICLES =
    mapOf(1 to "bicycle", 2 to "car", 3 to "motorcycle", 5 to "bus", 7 to "truck")
internal val LABELS = mapOf(0 to PERSON) + ANIMALS + VEHICLES

data class Box(
    val label: String,
    val score: Float,
    val x: Float,
    val y: Float,
    val width: Float,
    val height: Float,
)

internal fun overlap(a: Box, b: Box): Float {
    val width = minOf(a.x + a.width, b.x + b.width) - maxOf(a.x, b.x)
    val height = minOf(a.y + a.height, b.y + b.height) - maxOf(a.y, b.y)
    if (width <= 0 || height <= 0) return 0f
    val shared = width * height
    return shared / (a.width * a.height + b.width * b.height - shared)
}

private fun isVehicle(box: Box) = box.label in VEHICLES.values

/** A vehicle found in the same place in most frames is parked, whatever its label. */
private fun isParked(box: Box, frames: List<List<Box>>): Boolean {
    val places = frames.count { frame ->
        frame.any { isVehicle(it) && overlap(box, it) >= SAME_PLACE_IOU }
    }
    return places > frames.size * PARKED_SHARE
}

private fun count(number: Int, noun: String, plural: String = noun + "s") =
    if (number == 1) "1 $noun" else "$number $plural"

fun summarize(frames: List<List<Box>>): Scene {
    fun certain(label: String) =
        frames.maxOfOrNull { f -> f.count { it.label == label && it.score >= CERTAIN } } ?: 0

    var people = certain(PERSON)
    val unsure = people == 0 && frames.any { f -> f.any { it.label == PERSON } }
    if (unsure) people = 1

    val animals = ANIMALS.values.distinct().filter { certain(it) > 0 }
    val moving = linkedMapOf<String, Int>()
    for (box in frames.flatten()) {
        if (isVehicle(box) && box.score >= CERTAIN && !isParked(box, frames)) {
            moving.merge(box.label, 1, Int::plus)
        }
    }
    val vehicles = moving.entries.sortedByDescending { it.value }.map { it.key }

    val seen = mutableListOf<String>()
    if (people > 0) {
        seen += if (unsure) "possibly a person" else count(people, PERSON, "people")
    }
    seen += animals.map { count(certain(it), it, if (it == "sheep") it else it + "s") }
    seen += vehicles.map { "a moving $it" }
    val text = seen.joinToString(", ").ifEmpty { "nothing recognised" }
    return Scene(
        people, unsure, animals, vehicles, text.replaceFirstChar(Char::uppercase) + ".",
    )
}
