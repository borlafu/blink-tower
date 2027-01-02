package blinktower.core

import java.io.IOException
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer

class ModelsTest {
    @Test fun `refuses a model with the wrong checksum`() {
        val directory = Files.createTempDirectory("models").toFile()
        MockWebServer().use { server ->
            server.enqueue(MockResponse(body = "not a model"))
            server.start()
            val models = Models(directory, server.url("/").toString())
            assertFailsWith<IOException> { models.fetch(Model.OBJECTS) }
            assertEquals(emptyList(), directory.list()!!.toList())
        }
    }
}
