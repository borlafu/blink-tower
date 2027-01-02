package blinktower.core

import java.io.File
import java.io.IOException
import java.security.MessageDigest
import okhttp3.OkHttpClient
import okhttp3.Request

/** The same pinned and checksummed files as `backend/intel/models.py`. */
enum class Model(internal val path: String, internal val sha256: String) {
    OBJECTS(
        "object_detection_yolox/object_detection_yolox_2022nov.onnx",
        "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063",
    ),
    FACES(
        "face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    FACE_MATCH(
        "face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}

const val MODEL_HOST = "https://media.githubusercontent.com/media/opencv/opencv_zoo/" +
    "48b10fa505aeb51fbd127fc60a5c660040e823b7/models/"

class Models(
    private val directory: File,
    private val host: String = MODEL_HOST,
    private val http: OkHttpClient = OkHttpClient(),
) {
    private val verified = mutableSetOf<Model>()

    /** The local file, downloaded and verified once. */
    fun fetch(model: Model): File {
        val target = File(directory, model.path.substringAfterLast('/'))
        if (model in verified && target.exists()) return target
        if (!target.exists() || sha256(target) != model.sha256) download(model, target)
        verified += model
        return target
    }

    private fun download(model: Model, target: File) {
        directory.mkdirs()
        val partial = File(directory, target.name + ".part")
        try {
            http.newCall(Request.Builder().url(host + model.path).build()).execute().use {
                if (!it.isSuccessful) throw IOException("status ${it.code}")
                partial.outputStream().use { out -> it.body.byteStream().copyTo(out) }
            }
            if (sha256(partial) != model.sha256) throw IOException("the checksum was wrong")
            if (!partial.renameTo(target)) throw IOException("it could not be saved")
        } catch (error: IOException) {
            throw IOException("Could not download a model: ${error.message}", error)
        } finally {
            partial.delete()
        }
    }
}

private fun sha256(file: File): String {
    val digest = MessageDigest.getInstance("SHA-256")
    file.inputStream().use { input ->
        val buffer = ByteArray(1 shl 16)
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            digest.update(buffer, 0, read)
        }
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
}
