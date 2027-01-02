package blinktower.core

import java.io.File
import kotlin.math.exp
import kotlin.math.roundToInt
import org.opencv.core.Core
import org.opencv.core.CvType
import org.opencv.core.Mat
import org.opencv.core.Rect
import org.opencv.core.Scalar
import org.opencv.core.Size
import org.opencv.dnn.Dnn
import org.opencv.imgproc.Imgproc

/** YOLOX-S through OpenCV, as in `backend/intel/detector.py`. Slow: never on the UI thread. */
class Detector(model: File) {
    private val net = Dnn.readNetFromONNX(model.path)

    /** [image] is 8-bit BGR, the order this model was trained on. */
    fun detect(image: Mat): List<Box> {
        val scale = INPUT_SIZE.toFloat() / maxOf(image.cols(), image.rows())
        val width = (image.cols() * scale).roundToInt()
        val height = (image.rows() * scale).roundToInt()
        val canvas = Mat(INPUT_SIZE, INPUT_SIZE, CvType.CV_8UC3, Scalar.all(PADDING_GREY))
        val target = canvas.submat(Rect(0, 0, width, height))
        Imgproc.resize(image, target, target.size())
        val blob = Dnn.blobFromImage(
            canvas, 1.0, Size(), Scalar.all(0.0), false, false, CvType.CV_32F,
        )
        net.setInput(blob)
        val output = net.forward()
        val values = FloatArray(output.total().toInt())
        output.reshape(1, 1).also { it.get(0, 0, values); it.release() }
        listOf(target, canvas, blob, output).forEach(Mat::release)
        return decode(values, scale)
    }
}

internal const val INPUT_SIZE = 640
internal const val ROW = 85 // x, y, width, height, objectness, then 80 class scores.
private const val PADDING_GREY = 114.0
private const val NMS_THRESHOLD = 0.5f
private val STRIDES = listOf(8, 16, 32)

/** Turns the model's raw rows, one per grid cell, into boxes in image pixels. */
internal fun decode(values: FloatArray, scale: Float): List<Box> {
    val found = mutableListOf<Box>()
    var row = 0
    for (stride in STRIDES) {
        val side = INPUT_SIZE / stride
        for (cellY in 0 until side) for (cellX in 0 until side) {
            val at = row++ * ROW
            val objectness = values[at + 4]
            if (objectness < POSSIBLE) continue // Class scores never exceed 1.
            val kind = (0 until ROW - 5).maxBy { values[at + 5 + it] }
            val score = objectness * values[at + 5 + kind]
            val label = LABELS[kind]
            if (score < POSSIBLE || label == null) continue
            val width = exp(values[at + 2]) * stride
            val height = exp(values[at + 3]) * stride
            found += Box(
                label,
                score,
                ((values[at] + cellX) * stride - width / 2) / scale,
                ((values[at + 1] + cellY) * stride - height / 2) / scale,
                width / scale,
                height / scale,
            )
        }
    }
    val kept = mutableListOf<Box>()
    for (box in found.sortedByDescending { it.score }) {
        if (kept.none { it.label == box.label && overlap(it, box) > NMS_THRESHOLD }) kept += box
    }
    return kept
}

/** Faces, as in `backend/intel/faces.py`. Faces that match nobody are not kept. */
class Faces(detector: File, recogniser: File) {
    private val finder = org.opencv.objdetect.FaceDetectorYN.create(
        detector.path, "", Size(320.0, 320.0), 0.8f, 0.3f, 50,
    )
    private val reader = org.opencv.objdetect.FaceRecognizerSF.create(recogniser.path, "")

    /** A unit-length template for every face that is large enough to trust. */
    fun templates(image: Mat): List<FloatArray> {
        val scale = MAX_IMAGE_SIDE / maxOf(image.cols(), image.rows())
        val picture = Mat()
        if (scale < 1) Imgproc.resize(image, picture, Size(), scale, scale)
        else image.copyTo(picture)
        val faces = Mat()
        finder.inputSize = picture.size()
        finder.detect(picture, faces)
        val templates = (0 until faces.rows()).mapNotNull { index ->
            val face = faces.row(index)
            val size = FloatArray(4).also { face.get(0, 0, it) }
            if (minOf(size[2], size[3]) < MIN_FACE_PIXELS) return@mapNotNull null
            val aligned = Mat()
            val feature = Mat()
            reader.alignCrop(picture, face, aligned)
            reader.feature(aligned, feature)
            Core.normalize(feature, feature)
            FloatArray(feature.total().toInt()).also {
                feature.get(0, 0, it)
                aligned.release()
                feature.release()
            }
        }
        picture.release()
        faces.release()
        return templates
    }
}

private const val MAX_IMAGE_SIDE = 1920.0
private const val MIN_FACE_PIXELS = 40
// Calling a stranger family is the expensive mistake, so stricter than OpenCV's 0.363.
private const val FACE_THRESHOLD = 0.45f
private const val MIN_MATCHING_FRAMES = 2 // One lucky frame is not enough.

/** Names of [people] whose face was seen in enough frames. */
fun matchFaces(frames: List<List<FloatArray>>, people: List<Person>): List<String> {
    if (people.isEmpty()) return emptyList()
    val sightings = frames.flatMap { faces ->
        // Each face counts for its best match only, so it never stands in for two people.
        faces.map { face -> people.map { it to likeness(it.template, face) }.maxBy { it.second } }
            .filter { it.second >= FACE_THRESHOLD }
            .map { it.first }
            .distinct()
    }
    return people.filter { person -> sightings.count { it === person } >= MIN_MATCHING_FRAMES }
        .map { it.name }
}

private fun likeness(a: FloatArray, b: FloatArray): Float {
    var sum = 0f
    for (i in a.indices) sum += a[i] * b[i]
    return sum
}
