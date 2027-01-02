package blinktower.core

import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.util.Base64
import java.nio.ByteBuffer
import org.json.JSONArray
import org.json.JSONObject

class Person(val name: String, val template: FloatArray)

/** How long each step took, in milliseconds. */
data class Timing(val decode: Long, val detect: Long, val faces: Long) {
    val total get() = decode + detect + faces
}

/** One looked-at clip. Without a [scene] it could not be analysed, and [problem] says why. */
data class Clip(
    val key: String,
    val camera: String,
    val recordedAt: Long, // Seconds since 1970.
    val scene: Scene?,
    val known: List<String> = emptyList(),
    val problem: String? = null,
    val timing: Timing? = null,
)

/** Everything the app remembers, in one small file. Safe to use from several threads. */
class Library(private val file: File) {
    private val clips = linkedMapOf<String, Clip>()
    private val zones = mutableMapOf<String, Zone>()
    private val people = mutableListOf<Person>()

    init {
        if (file.exists()) load(JSONObject(file.readText()))
    }

    @Synchronized fun clip(key: String): Clip? = clips[key]
    @Synchronized fun people(): List<Person> = people.toList()
    @Synchronized fun zone(camera: String): Zone = zones[camera] ?: Zone.ENTRY

    /** The level follows from the current zone, so changing a zone re-ranks old clips. */
    fun assess(clip: Clip, timezone: ZoneId = ZoneId.systemDefault()): Assessment {
        val scene = clip.scene ?: return unanalyzed(clip.problem ?: "not analysed")
        val hour = Instant.ofEpochSecond(clip.recordedAt).atZone(timezone).hour
        return assess(scene, clip.known, zone(clip.camera), isNight(hour))
    }

    /** Riskiest first, then newest. */
    @Synchronized fun ranked(timezone: ZoneId = ZoneId.systemDefault()): List<Pair<Clip, Assessment>> =
        clips.values.map { it to assess(it, timezone) }
            .sortedWith(compareByDescending<Pair<Clip, Assessment>> { it.second.risk }
                .thenByDescending { it.first.recordedAt })

    @Synchronized fun save(clip: Clip) {
        clips[clip.key] = clip
        store()
    }

    /** Forgets every clip that is not in [keys] and returns what was forgotten. */
    @Synchronized fun keepOnly(keys: Set<String>): List<Clip> {
        val gone = clips.values.filter { it.key !in keys }
        gone.forEach { clips.remove(it.key) }
        store()
        return gone
    }

    @Synchronized fun setZone(camera: String, zone: Zone) {
        zones[camera] = zone
        store()
    }

    /** Clips with a person are looked at again, since the answer may now differ. */
    @Synchronized fun addPerson(person: Person) {
        people += person
        recheckPeople()
    }

    @Synchronized fun removePerson(person: Person) {
        people.removeAll { it === person }
        recheckPeople()
    }

    private fun recheckPeople() {
        clips.replaceAll { _, clip ->
            if (clip.scene == null || clip.scene.people == 0) clip
            else clip.copy(scene = null, known = emptyList(), problem = WAITING)
        }
        store()
    }

    @Synchronized fun clear() {
        clips.clear()
        zones.clear()
        people.clear()
        store()
    }

    private fun store() {
        val root = JSONObject()
            .put("clips", JSONArray(clips.values.map(::clipToJson)))
            .put("zones", JSONObject(zones.mapValues { it.value.name }))
            .put("people", JSONArray(people.map {
                JSONObject().put("name", it.name).put("template", encode(it.template))
            }))
        val partial = File(file.path + ".part")
        partial.writeText(root.toString())
        check(partial.renameTo(file)) { "Could not save ${file.name}." }
    }

    private fun load(root: JSONObject) {
        for (item in root.getJSONArray("clips").objects()) {
            clipFromJson(item).let { clips[it.key] = it }
        }
        val saved = root.getJSONObject("zones")
        for (camera in saved.keys()) zones[camera] = Zone.valueOf(saved.getString(camera))
        for (item in root.getJSONArray("people").objects()) {
            people += Person(item.getString("name"), decodeTemplate(item.getString("template")))
        }
    }

    companion object {
        const val WAITING = "waiting to be looked at again"
    }
}

private fun clipToJson(clip: Clip) = JSONObject().apply {
    put("key", clip.key)
    put("camera", clip.camera)
    put("recordedAt", clip.recordedAt)
    put("known", JSONArray(clip.known))
    clip.problem?.let { put("problem", it) }
    clip.scene?.let {
        put("scene", JSONObject()
            .put("people", it.people)
            .put("unsure", it.unsure)
            .put("animals", JSONArray(it.animals))
            .put("vehicles", JSONArray(it.vehicles))
            .put("summary", it.summary))
    }
    clip.timing?.let { put("timing", JSONArray(listOf(it.decode, it.detect, it.faces))) }
}

private fun clipFromJson(item: JSONObject) = Clip(
    item.getString("key"),
    item.getString("camera"),
    item.getLong("recordedAt"),
    item.optJSONObject("scene")?.let {
        Scene(
            it.getInt("people"), it.getBoolean("unsure"), it.getJSONArray("animals").strings(),
            it.getJSONArray("vehicles").strings(), it.getString("summary"),
        )
    },
    item.getJSONArray("known").strings(),
    if (item.has("problem")) item.getString("problem") else null,
    item.optJSONArray("timing")?.let { Timing(it.getLong(0), it.getLong(1), it.getLong(2)) },
)

internal fun JSONArray.objects() = (0 until length()).map(::getJSONObject)
private fun JSONArray.strings() = (0 until length()).map(::getString)

private fun encode(template: FloatArray): String {
    val bytes = ByteBuffer.allocate(template.size * 4)
    template.forEach(bytes::putFloat)
    return Base64.getEncoder().encodeToString(bytes.array())
}

private fun decodeTemplate(text: String): FloatArray {
    val bytes = ByteBuffer.wrap(Base64.getDecoder().decode(text))
    return FloatArray(bytes.remaining() / 4) { bytes.getFloat() }
}
