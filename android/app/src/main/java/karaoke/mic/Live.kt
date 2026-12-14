package karaoke.mic

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.util.UUID

/** What the screen shows. The service writes it (any thread), the screen reads it on the main thread. */
object Live {
    @Volatile var running = false          // the microphone is on (the person pressed "Подключиться")
    @Volatile var connected = false        // the karaoke server took this phone
    @Volatile var slot = 0
    @Volatile var color = 0xFFFFFFFF.toInt()
    @Volatile var error: String? = null    // from the server or the network, ready for the screen
    @Volatile var playing = false
    @Volatile var song: String? = null
    @Volatile var warmup = false           // the warm-up page on the computer is listening to this phone
    @Volatile var synced = false           // the server hears the music through this phone: the voice line is exact
    @Volatile var levelDb = -100f          // the microphone right now, measured here

    private val main = Handler(Looper.getMainLooper())
    private val listeners = mutableListOf<() -> Unit>()

    fun listen(f: () -> Unit) { listeners += f }
    fun unlisten(f: () -> Unit) { listeners -= f }
    fun changed() { main.post { listeners.toList().forEach { it() } } }
}

/** Settings kept on the phone. */
object Prefs {
    private fun of(c: Context) = c.getSharedPreferences("mic", Context.MODE_PRIVATE)

    /** Stable per install: the server keeps this phone's slot and colour across reconnects. */
    fun id(c: Context): String {
        val p = of(c)
        return p.getString("id", null) ?: UUID.randomUUID().toString().also { p.edit().putString("id", it).apply() }
    }

    fun name(c: Context): String = of(c).getString("name", "") ?: ""
    fun setName(c: Context, v: String) = of(c).edit().putString("name", v.trim()).apply()
    fun server(c: Context): String = of(c).getString("server", "") ?: ""
    fun setServer(c: Context, v: String) = of(c).edit().putString("server", v.trim()).apply()
}
