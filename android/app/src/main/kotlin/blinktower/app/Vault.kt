package blinktower.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import blinktower.core.BlinkSession
import java.io.File
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

/** Keeps the Blink sign-in encrypted with a key that never leaves the phone's key store. */
class Vault(context: Context) {
    private val file = File(context.filesDir, "session.bin")

    fun save(session: BlinkSession) {
        val text = JSONObject()
            .put("refreshToken", session.refreshToken)
            .put("hardwareId", session.hardwareId)
            .put("region", session.region)
            .put("accountId", session.accountId)
            .toString()
        val cipher = Cipher.getInstance(CIPHER).apply { init(Cipher.ENCRYPT_MODE, key()) }
        val partial = File(file.path + ".part")
        partial.writeBytes(cipher.iv + cipher.doFinal(text.toByteArray()))
        check(partial.renameTo(file)) { "Could not save the sign-in." }
    }

    fun load(): BlinkSession? {
        if (!file.exists()) return null
        return try {
            val bytes = file.readBytes()
            val cipher = Cipher.getInstance(CIPHER)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV_BYTES))
            val saved = JSONObject(String(cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES)))
            BlinkSession(
                saved.getString("refreshToken"), saved.getString("hardwareId"),
                saved.getString("region"), saved.getString("accountId"),
            )
        } catch (_: GeneralSecurityException) {
            null // The key is gone, for instance after a reset: sign in again.
        }
    }

    fun clear() {
        file.delete()
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(STORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val purposes = KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).run {
            init(
                KeyGenParameterSpec.Builder(ALIAS, purposes)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .build(),
            )
            generateKey()
        }
    }
}

private const val STORE = "AndroidKeyStore"
private const val ALIAS = "blink-session"
private const val CIPHER = "AES/GCM/NoPadding"
private const val IV_BYTES = 12
