package blinktower.core

import java.io.File
import java.io.IOException
import java.net.URLDecoder
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.time.Instant
import java.time.OffsetDateTime
import java.time.LocalDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeParseException
import java.util.Base64
import java.util.UUID
import java.util.concurrent.TimeUnit
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.FormBody
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import org.json.JSONException
import org.json.JSONObject

/** Something Blink refused or could not do. The message is fit to show. */
open class BlinkException(message: String, cause: Throwable? = null) : IOException(message, cause)

/** The saved sign-in no longer works. */
class SignedOut : BlinkException("Blink ended this sign-in. Sign in again.")

/** What keeps someone signed in. Never holds the password. */
data class BlinkSession(
    val refreshToken: String,
    val hardwareId: String,
    val region: String,
    val accountId: String,
)

data class ClipRef(
    val key: String,
    val camera: String,
    val recordedAt: Long,
    internal val path: String,
    internal val onSyncModule: Boolean,
)

/** [problem] is set when only part of the list could be read. */
data class ClipList(val clips: List<ClipRef>, val problem: String?)

/** Where Blink lives. Replaced in tests. */
class BlinkHosts(
    val auth: String = "https://api.oauth.blink.com",
    val start: String = "https://rest-prod.immedia-semi.com",
    val region: (String) -> String = { "https://rest-$it.immedia-semi.com" },
)

/**
 * The few Blink calls this app needs, ported from blinkpy 0.25.9 (MIT). Blink has no public
 * API, so this can break whenever Blink changes something; compare with blinkpy when it does.
 * Every call blocks.
 */
class Blink(
    private val hosts: BlinkHosts = BlinkHosts(),
    session: BlinkSession? = null,
    private val onSession: (BlinkSession) -> Unit = {},
    private val pause: (Long) -> Unit = Thread::sleep,
) {
    private val cookies = MemoryCookies()
    private val http = OkHttpClient.Builder()
        .cookieJar(cookies)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(90, TimeUnit.SECONDS)
        .build()
    private val direct = http.newBuilder().followRedirects(false).build()

    private var session: BlinkSession? = session
    private var accessToken: String? = null
    private var expiresAt = 0L
    private var hardwareId = session?.hardwareId ?: UUID.randomUUID().toString().uppercase()
    private var csrf = ""
    private var verifier = ""

    // Signing in

    /** Returns true when signed in, false when Blink sent a code for [enterCode]. */
    fun signIn(email: String, password: String): Boolean {
        cookies.clear()
        verifier = randomUrlSafe()
        val challenge = urlSafe(
            MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()),
        )
        val query = encode(
            "app_brand" to "blink", "app_version" to "50.1", "client_id" to CLIENT_ID,
            "code_challenge" to challenge, "code_challenge_method" to "S256",
            "device_brand" to "Apple", "device_model" to "iPhone16,1",
            "device_os_version" to "26.1", "hardware_id" to hardwareId,
            "redirect_uri" to REDIRECT, "response_type" to "code", "scope" to "client",
        )
        page("${hosts.auth}/oauth/v2/authorize?$query")
        csrf = csrfToken(page("${hosts.auth}/oauth/v2/signin"))
            ?: throw BlinkException("Blink's sign-in page has changed, so this app needs an update.")

        val form = form("username" to email, "password" to password, "csrf-token" to csrf)
        return direct.send(signInRequest("/oauth/v2/signin").post(form)).use { response ->
            when (response.code) {
                412 -> false
                202 -> {
                    val answer = json(response)
                    if (TWO_STEP_HINTS.none(answer::has)) throw refused(response.code)
                    false
                }
                in REDIRECTS -> {
                    finishSignIn()
                    true
                }
                400, 401, 403 -> throw BlinkException("Blink did not accept that email and password.")
                429 -> throw BlinkException("Too many attempts. Wait a while, then try again.")
                else -> throw refused(response.code)
            }
        }
    }

    /** Finishes signing in with the code Blink sent. */
    fun enterCode(code: String) {
        val form = form("2fa_code" to code.trim(), "csrf-token" to csrf, "remember_me" to "false")
        http.send(signInRequest("/oauth/v2/2fa/verify").post(form)).use { response ->
            val accepted = response.code == 201 &&
                json(response).optString("status") == "auth-completed"
            if (!accepted) throw BlinkException("Blink did not accept that code.")
        }
        finishSignIn()
    }

    private fun finishSignIn() {
        val request = signInRequest("/oauth/v2/authorize")
        val location = direct.send(request).use { it.header("Location") }
        val code = location?.let(::codeFrom)
            ?: throw BlinkException("Blink did not finish the sign-in. Try again.")
        val tokens = token(
            "app_brand" to "blink", "client_id" to CLIENT_ID, "code" to code,
            "code_verifier" to verifier, "grant_type" to "authorization_code",
            "hardware_id" to hardwareId, "redirect_uri" to REDIRECT, "scope" to "client",
        )
        val access = tokens.getString("access_token")
        val tier = http.send(
            Request.Builder().url("${hosts.start}/api/v1/users/tier_info")
                .header("Authorization", "Bearer $access"),
        ).use { if (it.isSuccessful) json(it) else throw refused(it.code) }
        val region = tier.getString("tier")
        // It becomes part of the address the token is sent to.
        if (!REGION.matches(region)) throw BlinkException("Blink sent an unexpected region.")
        keep(tokens, region, tier.get("account_id").toString())
    }

    private fun keep(tokens: JSONObject, region: String, accountId: String) {
        accessToken = tokens.getString("access_token")
        expiresAt = System.currentTimeMillis() + tokens.optLong("expires_in", 3600) * 1000
        session = BlinkSession(tokens.getString("refresh_token"), hardwareId, region, accountId)
            .also(onSession)
    }

    private fun refresh() {
        val current = session ?: throw SignedOut()
        val tokens = token(
            "grant_type" to "refresh_token", "refresh_token" to current.refreshToken,
            "client_id" to CLIENT_ID, "scope" to "client", "hardware_id" to hardwareId,
        )
        keep(tokens, current.region, current.accountId)
    }

    private fun token(vararg fields: Pair<String, String>): JSONObject {
        val request = Request.Builder().url("${hosts.auth}/oauth/token")
            .header("User-Agent", TOKEN_AGENT).header("Accept", "*/*")
            .post(form(*fields))
        return http.send(request).use {
            when {
                it.code == 200 -> json(it)
                it.code in listOf(400, 401, 403) -> throw SignedOut()
                else -> throw refused(it.code)
            }
        }
    }

    private fun page(address: String): String {
        val request = Request.Builder().url(address)
            .header("User-Agent", BROWSER_AGENT)
            .header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
            .header("Accept-Language", "en-US,en;q=0.9")
        return http.send(request).use {
            if (it.code != 200) throw refused(it.code)
            it.body.string()
        }
    }

    private fun signInRequest(path: String) = Request.Builder().url(hosts.auth + path)
        .header("User-Agent", BROWSER_AGENT).header("Accept", "*/*")
        .header("Origin", "https://api.oauth.blink.com")
        .header("Referer", "https://api.oauth.blink.com/oauth/v2/signin")

    // Clips

    /** Cloud clips, then clips on a sync module's USB drive, recorded after [since]. */
    fun clips(since: Instant): ClipList {
        val clips = cloudClips(since).toMutableList()
        var problem: String? = null
        try {
            val home = get("/api/v3/accounts/{account}/homescreen")
            val cameras = listOf("cameras", "owls", "doorbells")
                .flatMap { home.optJSONArray(it)?.objects().orEmpty() }
                .map { it.getString("name") }
            for (module in home.optJSONArray("sync_modules")?.objects().orEmpty()) {
                if (module.optString("local_storage_status") == "active") {
                    clips += usbClips(module, cameras, since)
                }
            }
        } catch (error: SignedOut) {
            throw error
        } catch (error: Exception) {
            if (error !is IOException && error !is JSONException) throw error
            problem = "Clips on the sync module's USB drive could not be listed: ${error.message}"
        }
        return ClipList(clips.sortedByDescending { it.recordedAt }, problem)
    }

    private fun cloudClips(since: Instant): List<ClipRef> {
        val from = CLOUD_TIME.format(since.atOffset(ZoneOffset.UTC))
        val clips = mutableListOf<ClipRef>()
        for (page in 1..MAX_PAGES) {
            val answer = get("/api/v1/accounts/{account}/media/changed?since=$from&page=$page")
            val media = answer.optJSONArray("media")?.objects().orEmpty()
            if (media.isEmpty()) break
            for (entry in media) {
                val path = entry.optString("media")
                if (entry.optBoolean("deleted") || path.isEmpty() || path == "null") continue
                val recordedAt = parseTime(entry.getString("created_at"))
                // Blink filters on update time, so older clips can show up.
                if (recordedAt < since.epochSecond) continue
                val key = "cloud:${entry.opt("id") ?: path}"
                clips += ClipRef(key, entry.getString("device_name"), recordedAt, path, false)
            }
        }
        return clips.distinctBy { it.key }
    }

    private fun usbClips(module: JSONObject, cameras: List<String>, since: Instant): List<ClipRef> {
        val sync = module.get("id").toString()
        val storage = "/api/v1/accounts/{account}/networks/${module.get("network_id")}" +
            "/sync_modules/$sync/local_storage/manifest"
        // The module may be busy saving a clip, so ask more than once.
        val request = retry { post("$storage/request").also(::awaitCommand).takeIf { it.has("id") } }
            ?: throw BlinkException("the sync module is busy")
        val manifest = retry { get("$storage/request/${request.get("id")}", patient = true).takeIf { it.has("clips") } }
            ?: throw BlinkException("the sync module did not answer")
        return manifest.getJSONArray("clips").objects().mapNotNull { item ->
            val recordedAt = parseTime(item.getString("created_at"))
            if (recordedAt < since.epochSecond) return@mapNotNull null
            val raw = item.getString("camera_name")
            ClipRef(
                // Ids restart when the drive is formatted, so the time is needed.
                "sync:$sync:${item.get("id")}:$recordedAt",
                cameras.find { plain(it) == plain(raw) } ?: raw,
                recordedAt,
                "$storage/${manifest.get("manifest_id")}/clip/request/${item.get("id")}",
                true,
            )
        }
    }

    fun download(clip: ClipRef, target: File) {
        // The sync module first has to upload the clip to Blink.
        if (clip.onSyncModule && !awaitCommand(post(clip.path))) {
            throw BlinkException("the sync module did not send the clip")
        }
        val attempt = { open("GET", clip.path).use { if (it.isSuccessful) save(it, target) else it.code } }
        var status = attempt()
        if (clip.onSyncModule) {
            for (round in 0 until RETRIES - 1) {
                if (status == 0) break
                pause(backoff(round))
                status = attempt()
            }
        }
        if (status != 0) throw refused(status)
    }

    /** Returns 0, where a failed attempt returns the status code. */
    private fun save(response: Response, target: File): Int {
        val partial = File(target.path + ".part")
        try {
            partial.outputStream().use { out ->
                val input = response.body.byteStream()
                val buffer = ByteArray(1 shl 16)
                var size = 0L
                while (true) {
                    val read = input.read(buffer)
                    if (read < 0) break
                    size += read
                    if (size > MAX_CLIP_BYTES) throw BlinkException("the clip is too large")
                    out.write(buffer, 0, read)
                }
            }
            if (!partial.renameTo(target)) throw BlinkException("the clip could not be saved")
        } catch (error: BlinkException) {
            throw error
        } catch (error: IOException) {
            throw BlinkException("the download was interrupted", error)
        } finally {
            partial.delete()
        }
        return 0
    }

    private fun <T : Any> retry(action: () -> T?): T? {
        for (round in 0 until RETRIES) {
            action()?.let { return it }
            if (round < RETRIES - 1) pause(backoff(round))
        }
        return null
    }

    private fun backoff(round: Int) = 3000L shl round

    private fun awaitCommand(command: JSONObject): Boolean {
        val network = command.opt("network_id") ?: return false
        val id = command.opt("id") ?: return false
        repeat(COMMAND_POLLS) {
            val status = get("/network/$network/command/$id")
            if (status.optInt("status_code") != IN_PROGRESS) return false
            if (status.optBoolean("complete")) return true
            pause(1000)
        }
        return false
    }

    // Requests with the account token

    /** [patient] callers look inside the answer, because a busy sync module sends an error. */
    private fun get(path: String, patient: Boolean = false) = open("GET", path).use {
        if (it.isSuccessful || patient) json(it) else throw refused(it.code)
    }

    private fun post(path: String) = open("POST", path).use(::json)

    private fun open(method: String, path: String): Response {
        // The token goes along, so never leave Blink's own host.
        if (!path.startsWith("/")) throw BlinkException("Blink sent an unexpected address.")
        if (accessToken == null || System.currentTimeMillis() > expiresAt - 60_000) refresh()
        val response = http.send(authorised(method, path))
        if (response.code != 401) return response
        response.close()
        refresh()
        return http.send(authorised(method, path)).also {
            if (it.code == 401) {
                it.close()
                throw SignedOut()
            }
        }
    }

    private fun authorised(method: String, path: String): Request.Builder {
        val current = session ?: throw SignedOut()
        val address = hosts.region(current.region) + path.replace("{account}", current.accountId)
        val body: RequestBody? = if (method == "POST") ByteArray(0).toRequestBody() else null
        return Request.Builder().url(address).method(method, body)
            .header("Authorization", "Bearer $accessToken")
            .header("Content-Type", "application/json")
    }
}

private const val CLIENT_ID = "ios"
private const val REDIRECT = "immedia-blink://applinks.blink.com/signin/callback"
private const val BROWSER_AGENT = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) " +
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1"
private const val TOKEN_AGENT = "Blink/2511191620 CFNetwork/3860.200.71 Darwin/25.1.0"
private const val MAX_PAGES = 9
private const val RETRIES = 4
private const val COMMAND_POLLS = 120
private const val IN_PROGRESS = 908
private const val MAX_CLIP_BYTES = 200L * 1024 * 1024
private val REDIRECTS = listOf(301, 302, 303, 307, 308)
private val TWO_STEP_HINTS = listOf("tsv_state", "tsv_methods", "next_time_in_secs")
private val REGION = Regex("[a-z0-9-]{1,20}")
private val CLOUD_TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'+0000'")
private val CSRF_SCRIPT =
    Regex("<script\\b(?=[^>]*\\bid=[\"']oauth-args[\"'])[^>]*>(.*?)</script>", RegexOption.DOT_MATCHES_ALL)

private fun refused(status: Int) = BlinkException("Blink answered with status $status.")

internal fun csrfToken(html: String): String? = try {
    CSRF_SCRIPT.find(html)?.let { JSONObject(it.groupValues[1]).getString("csrf-token") }
} catch (_: JSONException) {
    null
}

private fun codeFrom(location: String): String? = location.substringAfter('?', "")
    .substringBefore('#').split('&')
    .firstOrNull { it.startsWith("code=") }
    ?.let { URLDecoder.decode(it.removePrefix("code="), "UTF-8") }

internal fun parseTime(raw: String): Long = try {
    OffsetDateTime.parse(raw).toEpochSecond()
} catch (_: DateTimeParseException) {
    try {
        LocalDateTime.parse(raw).toEpochSecond(ZoneOffset.UTC)
    } catch (error: DateTimeParseException) {
        throw BlinkException("Blink sent a date this app cannot read.", error)
    }
}

/** The USB drive drops spaces and symbols from camera names. */
private fun plain(name: String) = name.filter(Char::isLetterOrDigit).lowercase()

private fun json(response: Response): JSONObject = try {
    JSONObject(response.body.string())
} catch (error: JSONException) {
    throw BlinkException("Blink sent an answer this app cannot read (status ${response.code}).", error)
}

private fun OkHttpClient.send(request: Request.Builder): Response = try {
    newCall(request.build()).execute()
} catch (error: IOException) {
    throw BlinkException("Could not reach Blink. Check the internet connection.", error)
}

private fun form(vararg fields: Pair<String, String>) =
    FormBody.Builder().apply { fields.forEach { (name, value) -> add(name, value) } }.build()

private fun encode(vararg fields: Pair<String, String>) =
    fields.joinToString("&") { (name, value) -> "$name=${URLEncoder.encode(value, "UTF-8")}" }

private fun urlSafe(bytes: ByteArray) = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
private fun randomUrlSafe() = urlSafe(ByteArray(32).also(SecureRandom()::nextBytes))

/** Sign-in cookies, kept in memory only. */
private class MemoryCookies : CookieJar {
    private val kept = mutableListOf<Cookie>()

    @Synchronized fun clear() = kept.clear()

    @Synchronized override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
        for (cookie in cookies) {
            kept.removeAll {
                it.name == cookie.name && it.domain == cookie.domain && it.path == cookie.path
            }
            kept += cookie
        }
    }

    @Synchronized override fun loadForRequest(url: HttpUrl): List<Cookie> =
        kept.filter { it.matches(url) && it.expiresAt > System.currentTimeMillis() }
}
