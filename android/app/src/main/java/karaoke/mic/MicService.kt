package karaoke.mic

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.MediaRecorder
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.Process
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONException
import org.json.JSONObject

/**
 * The microphone, streamed to the karaoke server (protocol: karaoke/live/__init__.py on the server).
 *
 * A foreground service, so singing goes on with the screen off. 16 kHz mono 16-bit PCM in 40 ms messages, each
 * with the stream index of its first sample; the server answers pings and we tell it which sample is being captured
 * right now, which lets it place every sample in time. The voice is not played back anywhere.
 */
class MicService : Service() {

    companion object {
        const val RATE = 16000
        const val CHUNK = 640                 // 40 ms
        const val PROTO = 1
        const val MAX_QUEUE = 32_000L         // bytes waiting for the network (~1 s): beyond that, audio is dropped
        private const val NOTE_ID = 1
        private const val CHANNEL = "mic"

        @Volatile var current: MicService? = null

        fun start(c: Context) {
            val i = Intent(c, MicService::class.java)
            if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i) else c.startService(i)
        }

        fun stop(c: Context) {
            c.startService(Intent(c, MicService::class.java).setAction("stop"))
        }

        /** "karaoke.d", "192.168.1.36:8080", "http://karaoke.d" → http://…/ws/phone (OkHttp speaks ws over it). */
        fun phoneUrl(server: String): String? {
            var s = server.trim().trimEnd('/')
            if (s.isEmpty()) return null
            if (!s.contains("://")) s = "http://$s"
            val u = s.toHttpUrlOrNull() ?: return null
            return u.newBuilder().encodedPath("/ws/phone").query(null).build().toString()
        }
    }

    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .build()
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var ws: WebSocket? = null
    @Volatile private var stopping = false
    @Volatile private var refused = false
    private var retryMs = 1000L
    private var rec: AudioRecord? = null
    private var thread: Thread? = null
    @Volatile private var samples = 0L    // stream index of the next sample to be read
    @Volatile private var lastReadNs = 0L
    private val stamp = AudioTimestamp()
    private var wake: PowerManager.WakeLock? = null
    private var wifi: WifiManager.WifiLock? = null
    private var server = ""
    private var name = ""
    private var id = ""

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "stop") {
            shutdown()
            return START_NOT_STICKY
        }
        foreground()
        current = this
        if (rec == null) begin() else reconnectNow()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        if (!stopping) shutdown()
        super.onDestroy()
    }

    /** The name changed on the screen while connected. */
    fun rename(n: String) {
        name = n
        ws?.send(JSONObject().put("type", "name").put("name", n).toString())
    }

    // --- start / stop ------------------------------------------------------------------------------------------------

    private fun begin() {
        server = Prefs.server(this)
        name = Prefs.name(this)
        id = Prefs.id(this)
        stopping = false
        Live.error = null
        if (!startMic()) {
            Live.error = getString(R.string.mic_failed)
            Live.changed()
            shutdown()
            return
        }
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "karaoke:mic").apply { acquire() }
        val wm = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        @Suppress("DEPRECATION")
        val mode = if (Build.VERSION.SDK_INT >= 29) WifiManager.WIFI_MODE_FULL_LOW_LATENCY else WifiManager.WIFI_MODE_FULL_HIGH_PERF
        wifi = wm.createWifiLock(mode, "karaoke:mic").apply { acquire() }
        Live.running = true
        Live.changed()
        connect()
    }

    private fun shutdown() {
        stopping = true
        current = null
        main.removeCallbacksAndMessages(null)
        ws?.close(1000, null)
        ws = null
        thread?.join(500)
        thread = null
        rec?.let {
            try { it.stop() } catch (_: IllegalStateException) {}
            it.release()
        }
        rec = null
        wake?.let { if (it.isHeld) it.release() }
        wifi?.let { if (it.isHeld) it.release() }
        wake = null
        wifi = null
        Live.running = false
        Live.connected = false
        Live.playing = false
        Live.synced = false
        Live.levelDb = -100f
        Live.changed()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    // --- the microphone ----------------------------------------------------------------------------------------------

    private fun startMic(): Boolean {
        val am = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        // the raw microphone: no automatic gain, no noise suppression (they would bend the voice and hide the music
        // the server listens for); "voice recognition" is the next best where the raw one is not offered
        val raw = am.getProperty(AudioManager.PROPERTY_SUPPORT_AUDIO_SOURCE_UNPROCESSED) == "true"
        val source = if (raw) MediaRecorder.AudioSource.UNPROCESSED else MediaRecorder.AudioSource.VOICE_RECOGNITION
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = try {
            AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, max(min, RATE))
        } catch (e: SecurityException) {
            return false
        } catch (e: IllegalArgumentException) {
            return false
        }
        if (r.state != AudioRecord.STATE_INITIALIZED) {
            r.release()
            return false
        }
        r.startRecording()
        rec = r
        samples = 0
        lastReadNs = System.nanoTime()
        thread = Thread({ capture(r) }, "karaoke-mic").apply { start() }
        return true
    }

    private fun capture(r: AudioRecord) {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        val buf = ShortArray(CHUNK)
        val bytes = ByteArray(8 + CHUNK * 2)
        val out = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        var lastUi = 0L
        var failures = 0
        while (!stopping) {
            val n = r.read(buf, 0, CHUNK)
            if (n <= 0) {
                if (++failures > 50) {           // ~ a second of errors: the microphone is gone
                    Live.error = getString(R.string.mic_stopped)
                    main.post { shutdown() }
                    return
                }
                Thread.sleep(20)
                continue
            }
            failures = 0
            val k0 = samples
            samples += n
            lastReadNs = System.nanoTime()
            var e = 0.0
            for (i in 0 until n) {
                val v = buf[i] / 32768.0
                e += v * v
            }
            val db = (10 * log10(e / n + 1e-12)).toFloat()
            val w = ws
            if (w != null && Live.connected && w.queueSize() < MAX_QUEUE) {
                out.clear()
                out.putLong(k0)
                for (i in 0 until n) out.putShort(buf[i])
                w.send(bytes.toByteString(0, 8 + n * 2))
            }
            Live.levelDb = max(db, Live.levelDb - 1.5f)      // a meter that falls back smoothly
            val now = System.nanoTime()
            if (now - lastUi > 100_000_000L) {
                lastUi = now
                Live.changed()
            }
        }
    }

    /** Index of the sample being captured right now (for the server's clock). */
    private fun kNow(): Double {
        val r = rec
        if (r != null && r.getTimestamp(stamp, AudioTimestamp.TIMEBASE_MONOTONIC) == AudioRecord.SUCCESS) {
            return stamp.framePosition + (System.nanoTime() - stamp.nanoTime) * RATE / 1e9
        }
        return samples + (System.nanoTime() - lastReadNs) * RATE / 1e9
    }

    // --- the server --------------------------------------------------------------------------------------------------

    private fun connect() {
        if (stopping) return
        val url = phoneUrl(server)
        if (url == null) {
            Live.error = getString(R.string.no_address)
            Live.changed()
            return
        }
        refused = false
        // the server's messages (a refused hello…) come in the phone's language: karaoke/i18n on the server
        val req = Request.Builder().url(url)
            .header("Accept-Language", java.util.Locale.getDefault().toLanguageTag()).build()
        ws = http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                webSocket.send(
                    JSONObject().put("type", "hello").put("proto", PROTO).put("id", id)
                        .put("name", name).put("rate", RATE).toString()
                )
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                if (webSocket === ws) handle(webSocket, text)
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                lost(webSocket, null)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                lost(webSocket, t)
            }
        })
    }

    private fun reconnectNow() {
        server = Prefs.server(this)
        name = Prefs.name(this)
        val old = ws
        ws = null
        Live.connected = false
        old?.close(1000, null)
        main.removeCallbacksAndMessages(null)
        retryMs = 1000L
        connect()
    }

    private fun handle(w: WebSocket, text: String) {
        val m = try { JSONObject(text) } catch (e: JSONException) { return }
        when (m.optString("type")) {
            "ping" -> w.send(JSONObject().put("type", "pong").put("s", m.get("s")).put("k", kNow()).toString())
            "welcome" -> {
                Live.connected = true
                Live.slot = m.optInt("slot")
                Live.color = parseColor(m.optString("color"))
                Live.error = null
                retryMs = 1000L
                main.post { notifyStatus() }
                Live.changed()
            }
            "error" -> {
                Live.error = m.optString("error")
                refused = true
                Live.changed()
            }
            "status" -> {
                Live.playing = m.optBoolean("playing")
                Live.song = if (m.isNull("song")) null else m.optString("song")
                Live.synced = m.optBoolean("synced")
                Live.warmup = m.optBoolean("warmup")
                Live.changed()
            }
        }
    }

    private fun lost(w: WebSocket, t: Throwable?) {
        if (w !== ws) return
        ws = null
        Live.connected = false
        Live.playing = false
        Live.warmup = false
        Live.synced = false
        if (t != null && !refused) Live.error = getString(R.string.lost, server, why(t))
        Live.changed()
        main.post { notifyStatus() }
        if (!stopping) {
            val delay = if (refused) 10_000L else retryMs
            retryMs = min(retryMs * 2, 8_000L)
            main.postDelayed({ if (!stopping && ws == null) connect() }, delay)
        }
    }

    /** The network error in words, with the system's own text for whatever is not recognised. */
    private fun why(t: Throwable): String {
        val msg = generateSequence(t) { it.cause }.mapNotNull { it.message }.joinToString(" / ")
        return when {
            t is SecurityException || "EPERM" in msg || "not permitted" in msg ->
                getString(R.string.why_permission)
            t is java.net.UnknownHostException -> getString(R.string.why_unknown_host)
            t is java.net.NoRouteToHostException -> getString(R.string.why_no_route)
            t is java.net.SocketTimeoutException -> getString(R.string.why_timeout)
            t is java.net.ConnectException -> getString(R.string.why_refused, msg)
            else -> "${t.javaClass.simpleName}: $msg"
        }
    }

    private fun parseColor(s: String): Int = try {
        android.graphics.Color.parseColor(s)
    } catch (e: IllegalArgumentException) {
        0xFFFFFFFF.toInt()
    }

    // --- the notification that keeps it running ----------------------------------------------------------------------

    private fun foreground() {
        val n = note()
        if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        else startForeground(NOTE_ID, n)
    }

    private fun notifyStatus() {
        if (stopping) return
        (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).notify(NOTE_ID, note())
    }

    private fun note(): Notification {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26 && nm.getNotificationChannel(CHANNEL) == null) {
            nm.createNotificationChannel(NotificationChannel(CHANNEL, getString(R.string.channel), NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, MicService::class.java).setAction("stop"),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val b = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else @Suppress("DEPRECATION") Notification.Builder(this)
        val text = if (Live.connected) getString(R.string.note_connected, Live.slot) else getString(R.string.note_connecting)
        @Suppress("DEPRECATION")
        return b.setSmallIcon(R.drawable.ic_mic)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, getString(R.string.stop), stop).build())
            .build()
    }
}
