package blinktower.core

import java.io.File
import java.nio.file.Files
import java.time.Instant
import java.util.concurrent.ConcurrentLinkedQueue
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest

/** Talks to a stand-in for Blink that answers the way blinkpy expects. */
class BlinkTest {
    private val requests = ConcurrentLinkedQueue<String>()
    private val answers = mutableMapOf<String, ArrayDeque<MockResponse>>()
    private val server = MockWebServer().apply {
        dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val name = "${request.method} ${request.url.encodedPath}"
                requests += "$name ${request.url.encodedQuery ?: ""} " +
                    "${request.headers["Authorization"] ?: ""} ${request.headers["Cookie"] ?: ""} " +
                    (request.body?.utf8() ?: "")
                val queue = answers[name] ?: return MockResponse(code = 500, body = "{}")
                return if (queue.size > 1) queue.removeFirst() else queue.first()
            }
        }
        start()
    }
    private val address = server.url("").toString().trimEnd('/')
    private val saved = mutableListOf<BlinkSession>()
    private val known = BlinkSession("refresh-1", "HARDWARE", "u011", "42")
    private val since = Instant.parse("2026-01-01T00:00:00Z")

    private fun blink(session: BlinkSession? = null) =
        Blink(BlinkHosts(address, address) { address }, session, saved::add) {}

    private fun on(name: String, vararg responses: MockResponse) {
        answers[name] = ArrayDeque(responses.toList())
    }

    private fun ok(body: String) = MockResponse(body = body)
    private fun sent(name: String) = requests.filter { it.startsWith("$name ") }

    private fun tokens(number: Int, seconds: Int = 3600) = ok(
        """{"access_token":"access-$number","refresh_token":"refresh-$number","expires_in":$seconds}""",
    )

    private fun signInPages() {
        on(
            "GET /oauth/v2/authorize",
            MockResponse.Builder().addHeader("Set-Cookie", "flow=abc; Path=/").build(),
            MockResponse.Builder().code(302)
                .addHeader("Location", "immedia-blink://applinks.blink.com/signin/callback?code=C%2F1&state=x")
                .build(),
        )
        on("GET /oauth/v2/signin", ok(
            """<script id="oauth-args" type="application/json">{"csrf-token":"csrf-1"}</script>""",
        ))
        on("POST /oauth/token", tokens(1))
        on("GET /api/v1/users/tier_info", ok("""{"tier":"u011","account_id":42}"""))
    }

    @AfterTest fun stop() = server.close()

    @Test fun `signs in with a code`() {
        signInPages()
        on("POST /oauth/v2/signin", MockResponse(code = 412))
        on("POST /oauth/v2/2fa/verify", MockResponse(code = 201, body = """{"status":"auth-completed"}"""))
        val blink = blink()
        assertFalse(blink.signIn("me@example.com", "p&ss"))
        assertTrue(saved.isEmpty())
        blink.enterCode(" 123456 ")
        assertEquals(listOf("refresh-1", "u011", "42"),
            saved.single().let { listOf(it.refreshToken, it.region, it.accountId) })
        val form = sent("POST /oauth/v2/signin").single()
        assertTrue("flow=abc" in form && "password=p%26ss" in form && "csrf-token=csrf-1" in form)
        assertTrue("2fa_code=123456&" in sent("POST /oauth/v2/2fa/verify").single())
        assertTrue("code=C%2F1&" in sent("POST /oauth/token").single())
    }

    @Test fun `signs in without a code`() {
        signInPages()
        on("POST /oauth/v2/signin", MockResponse(code = 302))
        assertTrue(blink().signIn("me@example.com", "secret"))
        assertEquals(1, saved.size)
    }

    @Test fun `says when the password is wrong`() {
        signInPages()
        on("POST /oauth/v2/signin", MockResponse(code = 401, body = "{}"))
        val error = assertFailsWith<BlinkException> { blink().signIn("me@example.com", "secret") }
        assertEquals("Blink did not accept that email and password.", error.message)
    }

    @Test fun `never builds an address from an odd region`() {
        signInPages()
        on("POST /oauth/v2/signin", MockResponse(code = 302))
        on("GET /api/v1/users/tier_info", ok("""{"tier":"x.evil.example/","account_id":42}"""))
        assertFailsWith<BlinkException> { blink().signIn("me@example.com", "secret") }
        assertTrue(saved.isEmpty())
    }

    private fun clipPages() {
        on("POST /oauth/token", tokens(2))
        on(
            "GET /api/v1/accounts/42/media/changed",
            ok("""{"media":[
                {"id":1,"device_name":"Door","created_at":"2026-01-02T10:00:00+00:00","media":"/clip/1.mp4"},
                {"id":2,"device_name":"Door","created_at":"2025-12-30T10:00:00+00:00","media":"/clip/2.mp4"},
                {"id":3,"device_name":"Door","created_at":"2026-01-02T11:00:00+00:00","media":"/clip/3.mp4","deleted":true}
            ]}"""),
            ok("""{"media":[]}"""),
        )
        on("GET /api/v3/accounts/42/homescreen", ok("""{
            "cameras":[{"name":"Back Garden"}],
            "sync_modules":[
                {"id":7,"network_id":5,"local_storage_status":"active"},
                {"id":8,"network_id":6,"local_storage_status":"unavailable"}
            ]}"""))
        val storage = "/api/v1/accounts/42/networks/5/sync_modules/7/local_storage/manifest"
        on("POST $storage/request", ok("""{"id":11,"network_id":5}"""))
        on("GET /network/5/command/11",
            ok("""{"status_code":908,"complete":false}"""), ok("""{"status_code":908,"complete":true}"""))
        on("GET $storage/request/11",
            MockResponse(code = 400, body = """{"message":"busy"}"""),
            ok("""{"manifest_id":"99","clips":[
                {"id":"3","camera_name":"BackGarden","created_at":"2026-01-02T12:00:00+00:00","size":"1"}]}"""))
        on("POST $storage/99/clip/request/3", ok("""{"id":12,"network_id":5}"""))
        on("GET /network/5/command/12", ok("""{"status_code":908,"complete":true}"""))
        on("GET $storage/99/clip/request/3", MockResponse(code = 404), ok("usb video"))
        on("GET /clip/1.mp4", ok("cloud video"))
    }

    @Test fun `lists and downloads cloud and USB clips`() {
        clipPages()
        val blink = blink(known)
        val list = blink.clips(since)
        assertEquals(null, list.problem)
        assertEquals(listOf("Back Garden", "Door"), list.clips.map { it.camera })
        assertEquals("refresh-2", saved.single().refreshToken)
        val query = sent("GET /api/v1/accounts/42/media/changed").first()
        assertTrue("since=2026-01-01T00:00:00+0000&page=1" in query && "Bearer access-2" in query)

        val target = File(Files.createTempDirectory("clips").toFile(), "clip.mp4")
        blink.download(list.clips[0], target)
        assertEquals("usb video", target.readText())
        blink.download(list.clips[1], target)
        assertEquals("cloud video", target.readText())
    }

    @Test fun `a broken USB drive does not hide cloud clips`() {
        clipPages()
        on("GET /api/v3/accounts/42/homescreen", MockResponse(code = 503))
        val list = blink(known).clips(since)
        assertEquals(1, list.clips.size)
        assertNotNull(list.problem)
    }

    @Test fun `a failed cloud list is an error, not an empty list`() {
        clipPages()
        on("GET /api/v1/accounts/42/media/changed", MockResponse(code = 500, body = "{}"))
        assertFailsWith<BlinkException> { blink(known).clips(since) }
    }

    @Test fun `asks for a new token when the old one is refused`() {
        clipPages()
        on("POST /oauth/token", tokens(2), tokens(3))
        on("GET /clip/1.mp4", MockResponse(code = 401), ok("cloud video"))
        val blink = blink(known)
        val clip = blink.clips(since).clips.last()
        blink.download(clip, File(Files.createTempDirectory("clips").toFile(), "clip.mp4"))
        assertTrue("Bearer access-3" in sent("GET /clip/1.mp4").last())
        assertEquals("refresh-3", saved.last().refreshToken)
    }

    @Test fun `an ended sign-in is reported as such`() {
        on("POST /oauth/token", MockResponse(code = 401, body = "{}"))
        assertFailsWith<SignedOut> { blink(known).clips(since) }
    }

    @Test fun `never sends the token to another host`() {
        clipPages()
        on("GET /api/v1/accounts/42/media/changed",
            ok("""{"media":[{"id":1,"device_name":"Door","created_at":"2026-01-02T10:00:00+00:00","media":"https://evil.example/1.mp4"}]}"""),
            ok("""{"media":[]}"""))
        val blink = blink(known)
        val clip = blink.clips(since).clips.last()
        assertFailsWith<BlinkException> { blink.download(clip, File("unused")) }
    }
}
