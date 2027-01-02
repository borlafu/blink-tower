package blinktower.app

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Log
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import blinktower.core.BlinkSession
import blinktower.core.Clip
import blinktower.core.Models
import blinktower.core.Person
import blinktower.core.Risk
import blinktower.core.Zone
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.FixMethodOrder
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.runners.MethodSorters

/**
 * Runs the real models on an emulated phone. Unlike the other tests it downloads them.
 * The pictures are a NASA portrait (public domain) and "Chelsea" (CC0), from scikit-image.
 */
@RunWith(AndroidJUnit4::class)
@FixMethodOrder(MethodSorters.NAME_ASCENDING)
class PhoneTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    private fun asset(name: String) = instrumentation.context.assets.open(name)
    private fun copy(name: String, target: File) =
        asset(name).use { input -> target.outputStream().use(input::copyTo) }

    private fun <T> onMain(action: () -> T): T {
        var result: Result<T>? = null
        instrumentation.runOnMainSync { result = runCatching(action) }
        return result!!.getOrThrow()
    }

    @Test fun aSessionIsKeptEncrypted() {
        val vault = Vault(context)
        val session = BlinkSession("secret-token", "HARDWARE", "u011", "42")
        vault.save(session)
        assertEquals(session, Vault(context).load())
        val stored = String(File(context.filesDir, "session.bin").readBytes(), Charsets.ISO_8859_1)
        assertTrue("secret-token" !in stored)
        vault.clear()
        assertNull(vault.load())
    }

    @Test fun bClipsAreAnalysedAndShown() {
        val analyzer = Analyzer(Models(File(context.filesDir, "models")))
        val portrait = asset("face.jpg").use(BitmapFactory::decodeStream)
        val people = listOf(Person("Eileen", analyzer.learn(portrait)))

        // Signed in with a token that is never used: nothing here talks to Blink.
        Vault(context).save(BlinkSession("unused", "HARDWARE", "u011", "42"))
        val tower = onMain { Tower.get(context) }
        val noon = 1_767_268_800L
        fun add(key: String, camera: String, video: String, people: List<Person>) {
            val clip = Clip(key, camera, noon, null)
            copy(video, tower.video(clip))
            val found = analyzer.look(tower.video(clip), people)
            Log.i("PhoneTest", "$key: ${found.scene} ${found.known} ${found.timing}")
            tower.picture(clip).outputStream().use {
                found.picture.compress(Bitmap.CompressFormat.JPEG, 80, it)
            }
            tower.library.save(clip.copy(scene = found.scene, known = found.known, timing = found.timing))
        }
        add("stranger", "Front door", "person.mp4", emptyList())
        add("friend", "Hall", "person.mp4", people)
        add("cat", "Back garden", "cat.mp4", people)
        tower.library.save(Clip("broken", "Garage", noon, null, problem = "not analysed: the download was interrupted"))

        assertEquals("1 person.", tower.library.clip("stranger")!!.scene!!.summary)
        assertEquals(listOf("Eileen"), tower.library.clip("friend")!!.known)
        assertEquals("1 cat.", tower.library.clip("cat")!!.scene!!.summary)

        val activity = instrumentation.startActivitySync(
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
        )
        val window = activity.window.decorView
        assertNotNull(find(window, "Your clips"))
        shoot("clips", window)
        press(window, "Front door")
        assertNotNull(find(window, "a person was not recognised"))
        shoot("clip", window)
        press(window, "A private area")
        assertEquals(Zone.PRIVATE, tower.library.zone("Front door"))
        assertEquals(Risk.HIGH, tower.library.assess(tower.library.clip("stranger")!!).risk)
        assertNotNull(find(window, "High"))
        instrumentation.uiAutomation.performGlobalAction(1) // Android's own back gesture.
        instrumentation.waitForIdleSync()
        Thread.sleep(1000)
        assertNotNull(find(window, "Your clips"))
        press(window, "People you know")
        shoot("people", window)
        press(window, "Back")
        press(window, "Speed and battery test")
        shoot("speed", window)
        press(window, "Back")
        onMain { tower.signOut() }
        Thread.sleep(2000)
        assertNotNull(find(window, "Sign in to Blink"))
        shoot("sign-in", window)
        assertNull(tower.library.clip("cat"))
    }

    private fun find(view: View, words: String): View? = onMain { search(view, words) }

    private fun search(view: View, words: String): View? = when {
        !view.isShown -> null
        view is TextView && words in view.text -> view
        view is ViewGroup -> (0 until view.childCount).firstNotNullOfOrNull { search(view.getChildAt(it), words) }
        else -> null
    }

    /** Presses the view with these words, or the row around it. */
    private fun press(window: View, words: String) {
        onMain {
            var view = search(window, words) ?: error("$words is not on the screen")
            while (!view.isClickable) view = view.parent as View
            view.performClick()
        }
        instrumentation.waitForIdleSync()
    }

    /** Every word has to fit its box, and every box has to fit the screen. */
    private fun checkLayout(name: String, view: View, screen: Int) {
        if (!view.isShown) return
        if (view is TextView && view.text.isNotEmpty()) {
            val left = IntArray(2).also(view::getLocationInWindow)[0]
            assertTrue("$name: '${view.text}' is off the screen", left >= 0 && left + view.width <= screen)
            val room = view.height - view.compoundPaddingTop - view.compoundPaddingBottom
            assertTrue("$name: '${view.text}' is cut off", view.layout.height <= room)
        }
        if (view.isClickable && view !is ViewGroup) {
            val smallest = 44 * view.resources.displayMetrics.density
            assertTrue("$name: a button is too small to tap", view.height >= smallest)
        }
        if (view is ViewGroup) {
            for (i in 0 until view.childCount) checkLayout(name, view.getChildAt(i), screen)
        }
    }

    private fun shoot(name: String, window: View) {
        Thread.sleep(1500)
        onMain { checkLayout(name, window, window.width) }
        val target = File(context.getExternalFilesDir(null), "$name.png")
        target.outputStream().use {
            instrumentation.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }
}
