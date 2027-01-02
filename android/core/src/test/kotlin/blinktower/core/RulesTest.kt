package blinktower.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue
import org.json.JSONArray
import org.json.JSONObject

class RulesTest {
    private val cases =
        JSONObject(javaClass.getResource("/rule_cases.json")!!.readText())

    private fun JSONArray.texts() = (0 until length()).map(::getString)

    private fun scene(case: JSONObject) = Scene(
        case.getInt("people"), case.getBoolean("unsure"), case.getJSONArray("animals").texts(),
        case.getJSONArray("vehicles").texts(), case.optString("summary"),
    )

    @Test fun `risk levels and reasons match the Python rules`() {
        val risks = cases.getJSONArray("risks").objects()
        assertTrue(risks.isNotEmpty())
        for (case in risks) {
            val result = assess(
                scene(case), case.getJSONArray("known").texts(),
                Zone.valueOf(case.getString("zone")), case.getBoolean("night"),
            )
            val expected =
                Assessment(Risk.valueOf(case.getString("risk")), case.getJSONArray("reasons").texts())
            assertEquals(expected, result, case.toString())
        }
    }

    @Test fun `summaries match the Python rules`() {
        val summaries = cases.getJSONArray("summaries").objects()
        assertTrue(summaries.isNotEmpty())
        for (case in summaries) {
            val frames = case.getJSONArray("frames").let { frames ->
                (0 until frames.length()).map { f ->
                    val boxes = frames.getJSONArray(f)
                    (0 until boxes.length()).map { b ->
                        val box = boxes.getJSONArray(b)
                        Box(
                            box.getString(0), box.getFloat(1), box.getFloat(2),
                            box.getFloat(3), box.getFloat(4), box.getFloat(5),
                        )
                    }
                }
            }
            assertEquals(scene(case), summarize(frames), case.toString())
        }
    }

    @Test fun `night runs from ten to seven`() {
        assertEquals(listOf(true, true, false, false), listOf(22, 6, 7, 21).map(::isNight))
    }

    @Test fun `decoding keeps the best of two overlapping boxes`() {
        val values = FloatArray(8400 * ROW)
        fun put(row: Int, kind: Int, score: Float) {
            values[row * ROW + 2] = 2f // Width and height are logarithms.
            values[row * ROW + 3] = 2f
            values[row * ROW + 4] = 1f
            values[row * ROW + 5 + kind] = score
        }
        put(82, 0, 0.9f) // Cell (2, 1) of the finest grid.
        put(83, 0, 0.6f) // Its neighbour sees the same person.
        put(4000, 15, 0.8f)
        put(5000, 60, 0.9f) // A dining table, which is of no interest.
        val boxes = decode(values, 0.5f)
        assertEquals(listOf("person", "cat"), boxes.map { it.label })
        // Centre 16, 8 and side 8 * e^2, then scaled back to the full picture.
        assertEquals((16 - 59.1124f / 2) / 0.5f, boxes[0].x, 0.01f)
        assertEquals(59.1124f / 0.5f, boxes[0].width, 0.01f)
    }

    @Test fun `a face has to match in two frames`() {
        val ana = Person("Ana", floatArrayOf(1f, 0f))
        val leo = Person("Leo", floatArrayOf(0f, 1f))
        val face = floatArrayOf(0.9f, 0.4f)
        val none = emptyList<FloatArray>()
        val people = listOf(ana, leo)
        assertEquals(listOf("Ana"), matchFaces(listOf(listOf(face), none, listOf(face)), people))
        assertEquals(emptyList(), matchFaces(listOf(listOf(face), none), people))
        assertEquals(emptyList(), matchFaces(listOf(listOf(face, face), none), people))
        val stranger = floatArrayOf(0.3f, 0.3f)
        assertEquals(emptyList(), matchFaces(List(3) { listOf(stranger) }, people))
    }

    @Test fun `battery use leaves out the screen`() {
        // Idle 1 mAh in a minute; then 12 mAh in three minutes for 30 clips.
        val report = batteryReport(
            Charge(3_000_000, 0), Charge(2_999_000, 60_000), Charge(2_987_000, 240_000), 30, 4e6,
        )
        assertEquals(
            "Battery: about 30 mAh per 100 clips (0.8% of a full battery), on top of the screen.",
            report,
        )
        val still = Charge(3_000_000, 0)
        assertTrue("did not move" in batteryReport(
            still, still.copy(millis = 60_000), still.copy(millis = 240_000), 30, null,
        ))
    }
}
