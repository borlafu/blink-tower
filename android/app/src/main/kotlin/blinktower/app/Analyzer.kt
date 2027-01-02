package blinktower.app

import android.graphics.Bitmap
import android.media.MediaMetadataRetriever
import android.os.SystemClock
import blinktower.core.Detector
import blinktower.core.Faces
import blinktower.core.Model
import blinktower.core.Models
import blinktower.core.Person
import blinktower.core.Scene
import blinktower.core.Timing
import blinktower.core.matchFaces
import blinktower.core.summarize
import java.io.File
import java.io.IOException
import org.opencv.android.OpenCVLoader
import org.opencv.android.Utils
import org.opencv.core.Mat
import org.opencv.imgproc.Imgproc

class Findings(
    val scene: Scene,
    val known: List<String>,
    val timing: Timing,
    val picture: Bitmap,
)

/** Looks at one clip on this phone, in the same steps as the Raspberry Pi version. */
class Analyzer(private val models: Models) {
    init {
        check(OpenCVLoader.initLocal()) { "OpenCV could not be loaded on this phone." }
    }

    private val detector by lazy { Detector(models.fetch(Model.OBJECTS)) }
    private val faces by lazy { Faces(models.fetch(Model.FACES), models.fetch(Model.FACE_MATCH)) }

    /** Downloads and loads what is needed, so that it does not count as analysis time. */
    fun prepare(withFaces: Boolean) {
        detector
        if (withFaces) faces
    }

    fun look(clip: File, people: List<Person>): Findings = ClipReader(clip).use { reader ->
        var decode = 0L
        var detect = 0L
        var picture: Bitmap? = null
        val boxes = (0 until DETECTOR_FRAMES).map { index ->
            val (frame, decoding) = timed { reader.frame(index, DETECTOR_FRAMES, SCENE_SIDE) }
            val (found, detecting) = timed { frame.withMat(detector::detect) }
            decode += decoding
            detect += detecting
            if (index == DETECTOR_FRAMES / 2) picture = frame else frame.recycle()
            found
        }
        val scene = summarize(boxes)
        var known = emptyList<String>()
        var matching = 0L
        if (scene.people > 0 && people.isNotEmpty()) {
            val count = (reader.seconds * 2).toInt().coerceIn(MIN_FACE_FRAMES, MAX_FACE_FRAMES)
            val (names, time) = timed {
                val seen = (0 until count).map { index ->
                    val frame = reader.frame(index, count, null)
                    frame.withMat(faces::templates).also { frame.recycle() }
                }
                matchFaces(seen, people)
            }
            known = names
            matching = time
        }
        Findings(scene, known, Timing(decode, detect, matching), picture!!)
    }

    /** The template of a photo that shows exactly one clear face. */
    fun learn(photo: Bitmap): FloatArray {
        val found = photo.withMat(faces::templates)
        require(found.isNotEmpty()) { "No clear face found. Use a sharper, closer photo." }
        require(found.size == 1) { "More than one face found. Use a photo of one person." }
        return found.single()
    }
}

/** Still frames spread over a whole clip. */
private class ClipReader(clip: File) : AutoCloseable {
    private val media = MediaMetadataRetriever()
    private val width: Int
    private val height: Int
    val seconds: Double

    init {
        try {
            media.setDataSource(clip.path)
            fun number(key: Int) = media.extractMetadata(key)?.toIntOrNull() ?: 0
            width = number(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)
            height = number(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)
            seconds = number(MediaMetadataRetriever.METADATA_KEY_DURATION) / 1000.0
            if (width <= 0 || height <= 0 || seconds <= 0) throw IOException("it has no video")
        } catch (error: Exception) {
            media.release()
            throw IOException("the clip could not be read", error)
        }
    }

    fun frame(index: Int, count: Int, longestSide: Int?): Bitmap {
        val at = ((index + 0.5) * seconds * 1_000_000 / count).toLong()
        val closest = MediaMetadataRetriever.OPTION_CLOSEST
        val scale = longestSide?.let { it.toFloat() / maxOf(width, height) } ?: 1f
        val frame = if (scale < 1) {
            media.getScaledFrameAtTime(
                at, closest, (width * scale).toInt(), (height * scale).toInt(),
            )
        } else {
            media.getFrameAtTime(at, closest)
        }
        return frame ?: throw IOException("the clip could not be read")
    }

    override fun close() = media.release()
}

/** Runs [use] on the picture in the colour order the models expect. */
private fun <T> Bitmap.withMat(use: (Mat) -> T): T {
    val rgba = Mat()
    val bgr = Mat()
    try {
        Utils.bitmapToMat(this, rgba)
        Imgproc.cvtColor(rgba, bgr, Imgproc.COLOR_RGBA2BGR)
        return use(bgr)
    } finally {
        rgba.release()
        bgr.release()
    }
}

private inline fun <T> timed(action: () -> T): Pair<T, Long> {
    val start = SystemClock.elapsedRealtime()
    return action() to SystemClock.elapsedRealtime() - start
}

const val DETECTOR_FRAMES = 12
private const val SCENE_SIDE = 960
private const val MIN_FACE_FRAMES = 2
private const val MAX_FACE_FRAMES = 30
