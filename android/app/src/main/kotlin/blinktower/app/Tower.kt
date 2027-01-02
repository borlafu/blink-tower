package blinktower.app

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.os.BatteryManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import blinktower.core.Blink
import blinktower.core.Charge
import blinktower.core.Clip
import blinktower.core.ClipRef
import blinktower.core.Library
import blinktower.core.Models
import blinktower.core.Person
import blinktower.core.SignedOut
import blinktower.core.batteryReport
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.time.Duration
import java.time.Instant
import java.util.Locale
import java.util.concurrent.Executors

/** The app's work, one job at a time on a background thread. Lives as long as the app does. */
class Tower private constructor(private val context: Context) {
    private val vault = Vault(context)
    private val worker = Executors.newSingleThreadExecutor()
    private val screen = Handler(Looper.getMainLooper())
    private val clipsDir = File(context.filesDir, "clips").apply { mkdirs() }
    private val analyzer by lazy { Analyzer(Models(File(context.filesDir, "models"))) }

    val library = Library(File(context.filesDir, "library.json"))

    // Only touched on the main thread.
    var signedIn = false
        private set
    var busy = false
        private set
    var status: String? = null
        private set
    var speedReport: String? = null
        private set
    var onChange: () -> Unit = {}

    @Volatile private var stopping = false
    @Volatile private var blink: Blink

    init {
        val session = vault.load()
        blink = Blink(session = session, onSession = vault::save)
        signedIn = session != null
    }

    /** Runs [job] unless another is running. [done] gets its result on the main thread. */
    private fun <T> run(message: String, done: (T) -> Unit, job: () -> T) {
        if (busy) return
        busy = true
        stopping = false
        status = message
        onChange()
        worker.execute {
            val result = runCatching(job)
            screen.post {
                busy = false
                status = null
                result.onSuccess(done).onFailure { error ->
                    if (error is SignedOut) forgetSession()
                    status = error.message ?: "Something went wrong (${error.javaClass.simpleName})."
                }
                onChange()
            }
        }
    }

    private fun say(message: String) {
        screen.post {
            if (busy) status = message
            onChange()
        }
    }

    fun stop() {
        stopping = true
        status = "Stopping after this clip…"
        onChange()
    }

    // Signing in

    /** [needsCode] is called when Blink sent a code to enter. */
    fun signIn(email: String, password: String, needsCode: () -> Unit) =
        run("Signing in…", { done: Boolean -> if (done) signedIn = true else needsCode() }) {
            blink.signIn(email, password)
        }

    fun enterCode(code: String) =
        run("Checking the code…", { _: Unit -> signedIn = true }) { blink.enterCode(code) }

    private fun forgetSession() {
        vault.clear()
        blink = Blink(onSession = vault::save)
        signedIn = false
    }

    /** Signs out and deletes the clips, results and faces on this phone. */
    fun signOut() = run("Signing out…", { _: Unit -> forgetSession() }) {
        clipsDir.listFiles()?.forEach(File::delete)
        library.clear()
    }

    // Clips

    fun video(clip: Clip) = File(clipsDir, fileName(clip.key) + ".mp4")
    fun picture(clip: Clip) = File(clipsDir, fileName(clip.key) + ".jpg")

    fun check() = run("Asking Blink for clips…", { summary: String -> status = summary }) {
        val list = blink.clips(Instant.now().minus(LOOKBACK))
        val newest = list.clips.take(MAX_CLIPS)
        for (gone in library.keepOnly(newest.map { it.key }.toSet())) {
            video(gone).delete()
            picture(gone).delete()
        }
        val waiting = newest.filter { library.clip(it.key)?.scene == null }
        if (waiting.isNotEmpty()) {
            say("Getting the models ready. The first time this downloads about 75 MB…")
            analyzer.prepare(library.people().isNotEmpty())
        }
        var looked = 0
        for (clip in waiting) {
            if (stopping) break
            say("Clip ${looked + 1} of ${waiting.size}: ${clip.camera}")
            library.save(process(clip))
            looked++
        }
        buildString {
            append(
                when {
                    newest.isEmpty() -> "No clips in the last ${LOOKBACK.toDays()} days."
                    stopping -> "Stopped after $looked of ${waiting.size} clips."
                    waiting.isEmpty() -> "No new clips."
                    else -> "Looked at $looked ${if (looked == 1) "clip" else "clips"}."
                },
            )
            if (list.clips.size > newest.size) {
                append(" Only the newest $MAX_CLIPS of ${list.clips.size} are shown.")
            }
            list.problem?.let { append(" $it") }
        }
    }

    private fun process(ref: ClipRef): Clip {
        val clip = Clip(ref.key, ref.camera, ref.recordedAt, null)
        return try {
            val file = video(clip)
            if (!file.exists()) blink.download(ref, file)
            val found = analyzer.look(file, library.people())
            picture(clip).outputStream().use {
                found.picture.compress(Bitmap.CompressFormat.JPEG, 80, it)
            }
            clip.copy(scene = found.scene, known = found.known, timing = found.timing)
        } catch (error: SignedOut) {
            throw error
        } catch (error: IOException) {
            // Stays in the list as Medium and is tried again on the next check.
            clip.copy(problem = "not analysed: ${error.message}")
        }
    }

    // People

    /** Only the numbers that describe the face are kept, never the photo. */
    fun addPerson(name: String, photo: () -> Bitmap) =
        run("Learning the face…", { _: Unit -> status = "Added $name. Check clips again to use it." }) {
            val picture = photo()
            library.addPerson(Person(name, analyzer.learn(picture)))
            picture.recycle()
        }

    // Speed and battery

    fun measure() = run("Getting ready…", { report: String -> speedReport = report }) {
        val people = library.people()
        val clips = clipsDir.listFiles { file -> file.extension == "mp4" }.orEmpty().sorted()
        require(clips.isNotEmpty()) { "Check your clips first, so there is something to measure." }
        analyzer.prepare(people.isNotEmpty())
        analyzer.look(clips.first(), people) // The first run is always slower.

        val idleStart = charge()
        waitFor(IDLE_TIME, "Step 1 of 2: resting, to measure the screen alone.")
        val busyStart = charge()
        val end = SystemClock.elapsedRealtime() + BUSY_TIME.toMillis()
        val times = mutableListOf<Long>()
        var decode = 0L
        var detect = 0L
        while (SystemClock.elapsedRealtime() < end) {
            stopIfAsked()
            val left = (end - SystemClock.elapsedRealtime()) / 1000
            say("Step 2 of 2: analysing clips, $left seconds left.")
            val timing = analyzer.look(clips[times.size % clips.size], people).timing
            times += timing.total
            decode += timing.decode
            detect += timing.detect
        }
        val finish = charge()
        val frames = times.size * DETECTOR_FRAMES
        buildString {
            appendLine("${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE}")
            appendLine("%.1f seconds a clip, %d clips in %d minutes"
                .format(Locale.US, times.average() / 1000, times.size, BUSY_TIME.toMinutes()))
            appendLine("First clip %.1f s, last clip %.1f s"
                .format(Locale.US, times.first() / 1000.0, times.last() / 1000.0))
            appendLine("Each of the $DETECTOR_FRAMES frames: ${decode / frames} ms to read, ${detect / frames} ms to search")
            append(batteryLine(idleStart, busyStart, finish, times.size))
        }
    }

    private fun batteryLine(idle: Charge?, busy: Charge?, end: Charge?, clips: Int): String {
        if (idle == null || busy == null || end == null) {
            return "Battery: not measured, because the phone was charging or has no battery gauge."
        }
        val percent = battery().getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        val full = if (percent in 1..100) end.microAmpHours * 100.0 / percent else null
        return batteryReport(idle, busy, end, clips, full)
    }

    private fun battery() = context.getSystemService(BatteryManager::class.java)

    private fun charge(): Charge? {
        val state = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val plugged = state?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
        val left = battery().getLongProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER)
        if (plugged != 0 || left <= 0) return null
        return Charge(left, SystemClock.elapsedRealtime())
    }

    private fun waitFor(time: Duration, message: String) {
        val end = SystemClock.elapsedRealtime() + time.toMillis()
        say(message)
        while (SystemClock.elapsedRealtime() < end) {
            stopIfAsked()
            Thread.sleep(500)
        }
    }

    private fun stopIfAsked() {
        if (stopping) throw IOException("Stopped.")
    }

    companion object {
        private var instance: Tower? = null

        /** Call on the main thread. */
        fun get(context: Context): Tower =
            instance ?: Tower(context.applicationContext).also { instance = it }

        const val MAX_CLIPS = 20
        private val LOOKBACK = Duration.ofDays(3)
        private val IDLE_TIME = Duration.ofMinutes(1)
        private val BUSY_TIME = Duration.ofMinutes(3)
    }
}

/** Clip keys come from Blink, so they never become a path as they are. */
private fun fileName(key: String) = MessageDigest.getInstance("SHA-256")
    .digest(key.toByteArray()).joinToString("") { "%02x".format(it) }.take(32)
