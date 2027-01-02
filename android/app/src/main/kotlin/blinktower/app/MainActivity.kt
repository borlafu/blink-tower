package blinktower.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.ImageDecoder
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.view.WindowManager
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.MediaController
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.ScrollView
import android.widget.TextView
import android.widget.VideoView
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import blinktower.core.Assessment
import blinktower.core.Clip
import blinktower.core.Risk
import blinktower.core.Zone
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale

/** Every screen of the app, built in code from a handful of helpers at the bottom. */
class MainActivity : Activity() {
    private enum class Page { CLIPS, CLIP, PEOPLE, SPEED }

    private lateinit var tower: Tower
    private lateinit var scroller: ScrollView
    private lateinit var content: LinearLayout
    private val pixel by lazy { Typeface.createFromAsset(assets, "jersey-10.ttf") }

    private var page = Page.CLIPS
    private var openClip: String? = null
    private var waitingForCode = false
    private var newPerson = ""
    private var statusView: TextView? = null
    private var shownWhileBusy = false
    private var backCallback: Any? = null

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        tower = Tower.get(this)
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(16), dp(20), dp(32))
        }
        scroller = ScrollView(this).apply {
            isFillViewport = true
            addView(content)
            setOnApplyWindowInsetsListener { view, insets ->
                if (Build.VERSION.SDK_INT >= 30) {
                    val bars = insets.getInsets(
                        WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or
                            WindowInsets.Type.ime(),
                    )
                    view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                } else {
                    @Suppress("DEPRECATION")
                    view.setPadding(
                        insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                        insets.systemWindowInsetRight, insets.systemWindowInsetBottom,
                    )
                }
                insets
            }
        }
        setContentView(scroller)
        draw()
    }

    override fun onStart() {
        super.onStart()
        tower.onChange = ::changed
        changed()
    }

    override fun onStop() {
        tower.onChange = {}
        super.onStop()
    }

    /** A status update changes one line. Anything else draws the page again. */
    private fun changed() {
        if (tower.busy && shownWhileBusy) {
            statusView?.text = tower.status
            if (page == Page.CLIPS && tower.signedIn) draw(keepPlace = true)
        } else {
            draw(keepPlace = true)
        }
    }

    private fun go(target: Page, clip: String? = null) {
        page = target
        openClip = clip
        draw()
    }

    private fun goBack() = go(Page.CLIPS)

    @Deprecated("Only called before Android 13; see updateBack for newer versions")
    @SuppressLint("GestureBackNavigation")
    override fun onBackPressed() {
        @Suppress("DEPRECATION")
        if (page == Page.CLIPS) super.onBackPressed() else goBack()
    }

    /** On the first page Android's own back gesture should leave the app. */
    private fun updateBack() {
        if (Build.VERSION.SDK_INT < 33) return
        val wanted = tower.signedIn && page != Page.CLIPS
        if (wanted && backCallback == null) {
            val callback = OnBackInvokedCallback { goBack() }
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback,
            )
            backCallback = callback
        } else if (!wanted) {
            (backCallback as? OnBackInvokedCallback)
                ?.let(onBackInvokedDispatcher::unregisterOnBackInvokedCallback)
            backCallback = null
        }
    }

    private fun draw(keepPlace: Boolean = false) {
        val place = scroller.scrollY
        statusView = null
        shownWhileBusy = tower.busy
        // Android slows an app down or stops it once the screen is off.
        if (tower.busy) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        content.removeAllViews()
        when {
            !tower.signedIn && waitingForCode -> codePage()
            !tower.signedIn -> signInPage()
            page == Page.CLIP -> clipPage()
            page == Page.PEOPLE -> peoplePage()
            page == Page.SPEED -> speedPage()
            else -> clipsPage()
        }
        updateBack()
        scroller.post { scroller.scrollTo(0, if (keepPlace) place else 0) }
    }

    // Pages

    private fun signInPage() {
        heading("Blink Tower", 52f)
        text("Sign in to Blink and this phone will sort your recent clips by risk. Nothing is sent to an AI service.")
        val email = field(
            "Blink email", InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS, View.AUTOFILL_HINT_EMAIL_ADDRESS,
        )
        val password = field(
            "Blink password", InputType.TYPE_TEXT_VARIATION_PASSWORD, View.AUTOFILL_HINT_PASSWORD,
        )
        status()
        button("Sign in") {
            if (email.text.isNotBlank() && password.text.isNotEmpty()) {
                // Kept on screen, so a typing mistake can be corrected.
                typedEmail = email.text.toString()
                tower.signIn(email.text.toString().trim(), password.text.toString()) {
                    waitingForCode = true
                }
            }
        }
        email.setText(typedEmail)
        text("Your password goes only to Blink and is not saved. The app keeps a sign-in token, encrypted on this phone.", small = true)
    }

    private var typedEmail = ""

    private fun codePage() {
        heading("Enter the code", 44f)
        text("Blink sent you a code by email or text message.")
        val code = field("Code", InputType.TYPE_CLASS_NUMBER, null)
        status()
        button("Continue") {
            if (code.text.isNotBlank()) tower.enterCode(code.text.toString())
        }
        button("Start again", quiet = true) {
            waitingForCode = false
            draw()
        }
    }

    private fun clipsPage() {
        waitingForCode = false
        heading("Your clips", 48f)
        status()
        if (tower.busy) button("Stop", always = true) { tower.stop() }
        else button("Check for clips") { tower.check() }

        val ranked = tower.library.ranked()
        if (ranked.isEmpty() && !tower.busy) {
            text("The app looks at up to ${Tower.MAX_CLIPS} clips from the last 3 days. Keep it open while it works.")
        }
        for ((clip, result) in ranked) clipRow(clip, result)

        gap(20)
        button("People you know", quiet = true) { go(Page.PEOPLE) }
        button("Speed and battery test", quiet = true) { go(Page.SPEED) }
        button("Sign out", quiet = true) {
            AlertDialog.Builder(this)
                .setMessage("Sign out and delete the clips, results and faces kept on this phone? Your clips stay in Blink.")
                .setPositiveButton("Sign out") { _, _ -> tower.signOut() }
                .setNegativeButton("Cancel", null)
                .show()
        }
        text("A help for sorting clips, not an alarm. Keep Blink's own notifications on.", small = true)
    }

    private fun clipRow(clip: Clip, result: Assessment) {
        val row = LinearLayout(this).apply {
            background = ripple(Color.WHITE)
            setPadding(dp(4), dp(4), dp(12), dp(4))
            gravity = Gravity.CENTER_VERTICAL
            setOnClickListener { go(Page.CLIP, clip.key) }
        }
        row.addView(picture(clip, 4), LinearLayout.LayoutParams(dp(112), dp(72)))
        val words = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(8), 0, dp(8))
        }
        words.addView(pill(result.risk), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        words.addView(label(clip.scene?.summary ?: "Not analysed", 17f, bold = true))
        words.addView(label("${clip.camera}, ${time(clip)}", 14f, MUTED))
        row.addView(words, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        content.addView(row, block(10))
    }

    private fun clipPage() {
        val clip = openClip?.let(tower.library::clip) ?: return goBack()
        val result = tower.library.assess(clip)
        button("Back", quiet = true, always = true) { goBack() }
        val video = tower.video(clip)
        if (video.exists()) {
            val player = VideoView(this).apply {
                setMediaController(MediaController(this@MainActivity).also { it.setAnchorView(this) })
                setVideoPath(video.path)
                setOnPreparedListener { it.start() }
                setOnErrorListener { _, _, _ -> true }
                contentDescription = "Clip from ${clip.camera}"
            }
            content.addView(player, block(8).apply { height = dp(210) })
        }
        content.addView(pill(result.risk), block(12).apply { width = WRAP_CONTENT })
        heading(clip.camera, 36f)
        text(time(clip), small = true)
        text(clip.scene?.summary ?: "Not analysed")
        text("Why: ${result.reasons.joinToString(", ")}.")
        clip.timing?.let {
            text("Looking at it took %.1f seconds on this phone.".format(it.total / 1000.0), small = true)
        }

        heading("What this camera sees", 28f)
        val zones = RadioGroup(this)
        for (zone in Zone.entries) {
            zones.addView(RadioButton(this).apply {
                id = zone.ordinal + 1
                text = when (zone) {
                    Zone.ENTRY -> "An entrance, where strangers may turn up"
                    Zone.PRIVATE -> "A private area, where no stranger belongs"
                    Zone.STREET -> "A street, where people pass by"
                }
                textSize = 17f
                setTextColor(INK)
                minHeight = dp(48)
            })
        }
        zones.check(tower.library.zone(clip.camera).ordinal + 1)
        zones.setOnCheckedChangeListener { _, id ->
            tower.library.setZone(clip.camera, Zone.entries[id - 1])
            draw(keepPlace = true)
        }
        content.addView(zones, block(4))
    }

    private fun peoplePage() {
        button("Back", quiet = true, always = true) { goBack() }
        heading("People you know", 44f)
        text("Clips with only these people rank Low. Photos are not kept: the app stores a description of the face in numbers, on this phone only.")
        for (person in tower.library.people()) {
            val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
            row.addView(label(person.name, 19f, bold = true), LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
            row.addView(pixelButton("Remove", quiet = true) {
                tower.library.removePerson(person)
                draw(keepPlace = true)
            }.apply {
                contentDescription = "Remove ${person.name}"
                isEnabled = !tower.busy
            })
            content.addView(row, block(8))
        }
        val name = field("Name", InputType.TYPE_TEXT_VARIATION_PERSON_NAME, null)
        status()
        button("Choose a photo") {
            newPerson = name.text.toString().trim()
            if (newPerson.isEmpty()) {
                name.error = "Enter a name first"
            } else {
                val pick = Intent(Intent.ACTION_GET_CONTENT).setType("image/*")
                    .addCategory(Intent.CATEGORY_OPENABLE)
                @Suppress("DEPRECATION")
                startActivityForResult(Intent.createChooser(pick, "Photo of $newPerson"), PHOTO)
            }
        }
        name.setText(newPerson)
        text("Use a clear photo of that person alone. The first time, this downloads the face models.", small = true)
    }

    @Deprecated("The replacement needs the AndroidX libraries, which this app does without")
    override fun onActivityResult(request: Int, result: Int, data: Intent?) {
        val photo = data?.data
        if (request != PHOTO || result != RESULT_OK || photo == null) return
        tower.addPerson(newPerson) { readPhoto(photo) }
        newPerson = ""
    }

    private fun readPhoto(photo: Uri): Bitmap {
        val source = ImageDecoder.createSource(contentResolver, photo)
        return ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            val largest = maxOf(info.size.width, info.size.height)
            if (largest > 1920) decoder.setTargetSampleSize(largest / 1920 + 1)
        }
    }

    private fun speedPage() {
        button("Back", quiet = true, always = true) { goBack() }
        heading("Speed and battery", 44f)
        text("This repeats the analysis on clips already on the phone. It takes about 4 minutes.")
        text("Unplug the phone, close other apps and leave this screen open.")
        status()
        if (tower.busy) button("Stop", always = true) { tower.stop() }
        else button("Start the test") { tower.measure() }
        tower.speedReport?.let { report ->
            val view = label(report, 16f).apply {
                setTextIsSelectable(true)
                background = framed(Color.WHITE)
                setPadding(dp(16), dp(16), dp(16), dp(16))
            }
            content.addView(view, block(16))
            button("Share the result") {
                val share = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, report)
                startActivity(Intent.createChooser(share, "Share the result"))
            }
        }
    }

    // Building blocks

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    private fun block(top: Int) =
        LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(top) }

    private fun label(words: String, size: Float, color: Int = INK, bold: Boolean = false) =
        TextView(this).apply {
            text = words
            textSize = size
            setTextColor(color)
            if (bold) setTypeface(typeface, Typeface.BOLD)
        }

    private fun heading(words: String, size: Float) {
        val view = label(words, size).apply {
            typeface = pixel
            setLineSpacing(0f, 0.85f)
            if (Build.VERSION.SDK_INT >= 28) isAccessibilityHeading = true
        }
        content.addView(view, block(12))
    }

    private fun text(words: String, small: Boolean = false) {
        content.addView(label(words, if (small) 14f else 17f, if (small) MUTED else INK), block(8))
    }

    private fun gap(height: Int) = content.addView(View(this), block(0).apply { this.height = dp(height) })

    private fun status() {
        statusView = label(tower.status.orEmpty(), 17f, bold = true).apply {
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            visibility = if (tower.status == null) View.GONE else View.VISIBLE
        }
        content.addView(statusView, block(12))
    }

    private fun field(name: String, type: Int, autofill: String?): EditText {
        content.addView(label(name, 15f, bold = true), block(16))
        val input = EditText(this).apply {
            inputType = if (type == InputType.TYPE_CLASS_NUMBER) type else InputType.TYPE_CLASS_TEXT or type
            textSize = 18f
            contentDescription = name
            isEnabled = !tower.busy
            autofill?.let { setAutofillHints(it) }
            background = framed(Color.WHITE)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
        content.addView(input, block(4))
        return input
    }

    /** [always] keeps a button working while a job runs. */
    private fun button(words: String, quiet: Boolean = false, always: Boolean = false, action: () -> Unit) {
        val view = pixelButton(words, quiet, action).apply {
            isEnabled = always || !tower.busy
            alpha = if (isEnabled) 1f else 0.5f
        }
        content.addView(view, block(12))
    }

    private fun pixelButton(words: String, quiet: Boolean, action: () -> Unit) = Button(this).apply {
        text = words
        isAllCaps = false
        typeface = pixel
        textSize = 24f
        stateListAnimator = null
        minHeight = dp(52)
        setPadding(dp(16), 0, dp(16), 0)
        setTextColor(if (quiet) INK else Color.WHITE)
        background = if (quiet) framed(WALL) else ripple(RED)
        setOnClickListener { action() }
    }

    private fun pill(risk: Risk) = label(risk.name.lowercase().replaceFirstChar(Char::uppercase), 18f, Color.WHITE).apply {
        typeface = pixel
        setBackgroundColor(RISK_COLORS.getValue(risk))
        setPadding(dp(8), 0, dp(8), dp(1))
    }

    private fun picture(clip: Clip, shrink: Int) = ImageView(this).apply {
        scaleType = ImageView.ScaleType.CENTER_CROP
        setBackgroundColor(INK)
        val options = BitmapFactory.Options().apply { inSampleSize = shrink }
        setImageBitmap(BitmapFactory.decodeFile(tower.picture(clip).path, options))
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
    }

    private fun framed(fill: Int) = RippleDrawable(ColorStateList.valueOf(SHADE), frame(fill), null)
    private fun ripple(fill: Int) =
        RippleDrawable(ColorStateList.valueOf(SHADE), GradientDrawable().apply { setColor(fill) }, null)

    private fun frame(fill: Int) = GradientDrawable().apply {
        setColor(fill)
        setStroke(dp(3), INK)
    }

    private fun time(clip: Clip): String =
        DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT)
            .withLocale(Locale.getDefault())
            .format(Instant.ofEpochSecond(clip.recordedAt).atZone(ZoneId.systemDefault()))

    private companion object {
        const val PHOTO = 1
        const val WALL = 0xFFEFEDE8.toInt()
        const val INK = 0xFF1B191F.toInt()
        const val MUTED = 0xFF5F5B67.toInt()
        const val SHADE = 0xFFC9C5BE.toInt()
        const val RED = 0xFFD5261C.toInt()
        val RISK_COLORS = mapOf(
            Risk.HIGH to 0xFFC8261B.toInt(),
            Risk.MEDIUM to 0xFF94600A.toInt(),
            Risk.LOW to 0xFF1F7A70.toInt(),
            Risk.INFO to 0xFF5F5B67.toInt(),
        )
    }
}
