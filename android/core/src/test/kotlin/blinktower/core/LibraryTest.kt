package blinktower.core

import java.io.File
import java.nio.file.Files
import java.time.ZoneOffset
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNull

class LibraryTest {
    private val file = File(Files.createTempDirectory("library").toFile(), "library.json")
    private val noon = 1_767_268_800L // 2026-01-01 12:00 UTC

    private fun clip(key: String, people: Int, at: Long = noon, problem: String? = null) = Clip(
        key, "Door", at,
        if (problem == null) Scene(people, false, emptyList(), emptyList(), "x") else null,
        problem = problem, timing = Timing(1, 2, 3),
    )

    private fun ranked(library: Library) =
        library.ranked(ZoneOffset.UTC).map { it.first.key to it.second.risk }

    @Test fun `remembers everything and ranks the riskiest first`() {
        val library = Library(file)
        library.save(clip("empty", 0))
        library.save(clip("stranger", 1))
        library.save(clip("broken", 0, noon + 1, "could not be read"))
        val expected =
            listOf("broken" to Risk.MEDIUM, "stranger" to Risk.MEDIUM, "empty" to Risk.INFO)
        assertEquals(expected, ranked(library))
        assertEquals(expected, ranked(Library(file)))
        assertEquals(Timing(1, 2, 3), Library(file).clip("stranger")?.timing)
    }

    @Test fun `a new zone ranks old clips again`() {
        val library = Library(file)
        library.save(clip("stranger", 1))
        library.setZone("Door", Zone.PRIVATE)
        assertEquals(listOf("stranger" to Risk.HIGH), ranked(Library(file)))
    }

    @Test fun `a new person sends clips with people back`() {
        val library = Library(file)
        library.save(clip("stranger", 1))
        library.save(clip("empty", 0))
        library.addPerson(Person("Ana", floatArrayOf(0.5f, -0.25f)))
        assertNull(library.clip("stranger")?.scene)
        assertEquals(0, library.clip("empty")?.scene?.people)
        assertEquals(Risk.MEDIUM, ranked(library).first().second)
        assertContentEquals(floatArrayOf(0.5f, -0.25f), Library(file).people().single().template)
        library.removePerson(library.people().single())
        assertEquals(emptyList(), Library(file).people())
    }

    @Test fun `forgets clips that are gone`() {
        val library = Library(file)
        library.save(clip("a", 0))
        library.save(clip("b", 0))
        assertEquals(listOf("a"), library.keepOnly(setOf("b")).map { it.key })
        assertEquals(listOf("b"), ranked(Library(file)).map { it.first })
    }
}
