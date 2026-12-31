package karaoke.mic

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.AudioTrack
import android.media.MediaRecorder
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.Process
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Base64
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow
import kotlin.math.sin
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * The microphone, streamed to the karaoke server (protocol: karaoke/live/__init__.py on the server).
 *
 * A foreground service, so singing goes on with the screen off. 16 kHz mono 16-bit PCM in 40 ms messages, each
 * with the stream index of its first sample; the server answers pings and we tell it which sample is being captured
 * right now, which lets it place every sample in time. The voice is not played back anywhere.
 *
 * Or a spectator (Live.fan): no microphone, no slot — the same connection carries reactions, a shaker's hits, a
 * lighter's sway and applause by shaking (FanActivity) to the karaoke screen.
 */
class MicService : Service() {

    companion object {
        const val RATE = 16000
        const val TONE_RATE = 22050      // the race's note from the speaker
        const val TONE_S = 0.9
        const val CHUNK = 640                 // 40 ms
        const val PROTO = 1
        const val MAX_QUEUE = 32_000L         // bytes waiting for the network (~1 s): beyond that, audio is dropped
        private const val NOTE_ID = 1
        private const val CHANNEL = "mic"

        @Volatile var current: MicService? = null

        /** fan: as a spectator (no microphone); a running service switches over. */
        fun start(c: Context, fan: Boolean = false) {
            val i = Intent(c, MicService::class.java).putExtra("fan", fan)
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
    @Volatile private var rec: AudioRecord? = null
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
        val fan = intent?.getBooleanExtra("fan", false) ?: false
        foreground(fan)
        current = this
        when {
            !Live.running -> begin(fan)
            fan == Live.fan -> reconnectNow()
            fan -> { stopMic(); Live.fan = true; reconnectNow() }          // the microphone off: a spectator now
            startMic() -> { Live.fan = false; reconnectNow() }
            else -> { Live.error = getString(R.string.mic_failed); foreground(true); Live.changed() }
        }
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

    /** The app's versionCode: the karaoke screen knows from it what this app can do (the race wheel: 6+). */
    @Suppress("DEPRECATION")
    private fun appVersion(): Int = try {
        val info = packageManager.getPackageInfo(packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode.toInt() else info.versionCode
    } catch (e: Exception) {
        0
    }

    /** The race: the wheel (-1 left … 1 right) and the gear (1 forward, -1 back). */
    fun steer(a: Float, dir: Int) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "steer").put("a", (a * 1000).toInt() / 1000.0).put("dir", dir).toString())
    }

    private var lastTone = -1L
    private var toneTrack: AudioTrack? = null

    /**
     * The race: the note to hold, from this phone's speaker — the screen asks when it changes, a tap on it repeats it.
     * Overtones carry the pitch on a small speaker. The server is told where it falls in the microphone's stream: the
     * phone hears itself, and that is not the singer.
     */
    fun playTone(midi: Int) {
        val f = 440.0 * 2.0.pow((midi - 69) / 12.0)
        val n = (TONE_RATE * TONE_S).toInt()
        val att = TONE_RATE * 0.02
        val rel = TONE_RATE * 0.15
        val pcm = ShortArray(n)
        for (i in 0 until n) {
            val w = 2 * PI * f * i / TONE_RATE
            val s = 0.5 * sin(w) + 0.3 * sin(2 * w) + 0.15 * sin(3 * w) + 0.05 * sin(4 * w)
            val env = min(1.0, min(i / att, (n - i) / rel))
            pcm[i] = (s * env * 0.85 * 32767).toInt().toShort()
        }
        toneTrack?.release()
        toneTrack = null
        val tr = try {
            AudioTrack.Builder()
                .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
                .setAudioFormat(AudioFormat.Builder().setSampleRate(TONE_RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(n * 2)
                .build()
        } catch (_: Exception) {
            return
        }
        if (tr.write(pcm, 0, n) != n) {
            tr.release()
            return
        }
        toneTrack = tr
        val k = kNow().toLong()
        tr.play()
        ws?.send(JSONObject().put("type", "tone").put("k", k).put("n", (TONE_S * RATE).toLong()).toString())
    }

    private var engineRpm = 0
    private var engineSaidAt = 0L

    /**
     * The race: the phone vibrates like an engine at these revs — one pulse a revolution (1000 rpm idling = 60 ms),
     * stronger and longer as they rise; 0 stops it. The server is told it runs (on change and every second): the
     * phone's own microphone hears the motor, so meanwhile a voice must be clearly above that hum.
     */
    fun engine(rpm: Int) {
        val v = vibrator
        val now = SystemClock.uptimeMillis()
        if (rpm <= 0 || v == null) {
            if (engineRpm > 0) {
                v?.cancel()
                engineRpm = 0
                ws?.send(JSONObject().put("type", "engine").put("on", false).toString())
            }
            return
        }
        if (engineRpm == 0 || now - engineSaidAt >= 1000) {
            engineSaidAt = now
            ws?.send(JSONObject().put("type", "engine").put("on", true).toString())
        }
        if (engineRpm > 0 && abs(rpm - engineRpm) < engineRpm * 0.03) return   // the same revs: let it run
        engineRpm = rpm
        val r = ((rpm - 1000) / 5000f).coerceIn(0f, 1f)
        val period = (60000L / rpm).coerceAtLeast(12L)
        val on = (period * (0.45f + 0.25f * r)).toLong().coerceIn(5L, period - 4L)
        if (Build.VERSION.SDK_INT >= 26) {
            val a = if (v.hasAmplitudeControl()) (70 + 185 * r).toInt() else VibrationEffect.DEFAULT_AMPLITUDE
            v.vibrate(VibrationEffect.createWaveform(longArrayOf(on, period - on), intArrayOf(a, 0), 0))
        } else {
            @Suppress("DEPRECATION") v.vibrate(longArrayOf(0, on, period - on), 1)
        }
    }

    private val vibrator: Vibrator? by lazy {
        if (Build.VERSION.SDK_INT >= 31) (getSystemService(VIBRATOR_MANAGER_SERVICE) as? VibratorManager)?.defaultVibrator
        else @Suppress("DEPRECATION") (getSystemService(VIBRATOR_SERVICE) as? Vibrator)
    }

    /** The hunt: which way the gun points ([w, x, y, z]: the phone → the world), many times a second; or a shot. */
    fun gunAim(q: FloatArray, shot: Boolean) {
        if (!Live.connected) return
        val a = JSONArray()
        q.forEach { a.put(Math.round(it * 100000.0) / 100000.0) }
        ws?.send(JSONObject().put("type", if (shot) "shot" else "aim").put("q", a).toString())
    }

    /** The hunt: the phone's sense of direction started over — the server forgets this gun's aim. */
    fun gunReset() {
        Live.huntCal = false
        Live.huntC = null
        if (Live.connected) ws?.send(JSONObject().put("type", "gun_reset").toString())
    }

    /** The hunt: a reload — a still frame of the back camera turned to the TV, how the phone was turned, the camera. */
    fun gunFrame(jpeg: ByteArray, q: FloatArray, cam: JSONObject) {
        if (!Live.connected) return
        val a = JSONArray()
        q.forEach { a.put(Math.round(it * 100000.0) / 100000.0) }
        ws?.send(JSONObject().put("type", "gun_frame").put("q", a).put("cam", cam)
            .put("jpeg", Base64.encodeToString(jpeg, Base64.NO_WRAP)).toString())
    }

    /** The race: the "Start" button. */
    fun raceStart() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "race").put("cmd", "start").toString())
    }

    /**
     * The planets: the joystick (x right, y up, -1…1) while driving; while aiming the tilt from the level hold (degrees:
     * the right edge down, the top edge away: which way the mark lies) and the knob (0…1: how far; 0 when let go), and
     * whether the next shot is an asteroid. Null: not that now.
     */
    fun planetsTank(j: FloatArray?, tilt: FloatArray?, charge: Float?, rock: Boolean = false) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "tank")
            .put("j", j?.let { pair(it, 1000.0) } ?: JSONObject.NULL)
            .put("tilt", tilt?.let { pair(it, 10.0) } ?: JSONObject.NULL)
            .put("charge", charge?.let { Math.round(it * 1000.0) / 1000.0 } ?: JSONObject.NULL)
            .put("rock", rock).toString())
    }

    /** The planets: a shot — the tilt it was aimed with, the power it was let go at; a shell or an asteroid. */
    fun planetsFire(tilt: FloatArray, power: Float, rock: Boolean) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "fire").put("tilt", pair(tilt, 10.0))
            .put("power", Math.round(power * 1000.0) / 1000.0).put("what", if (rock) "rock" else "shell").toString())
    }

    /** The hunt: the "Start" button (the page starts when it is in the lobby or the hunt is over). */
    fun huntStart() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "hunt").put("cmd", "start").toString())
    }

    /** The turkey race: the "Start" button. */
    fun turkeysStart() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "turkeys").put("cmd", "start").toString())
    }

    /** The turkey race: the 🎚️ button — the screen learns this player's voice afresh (the note, then the jump). */
    fun turkeysTune() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "turkeys").put("cmd", "tune").toString())
    }

    /** The air hockey: the paddle's tilt (degrees from the level hold: the right edge down; already turned if reversed). */
    fun hockeyPaddle(tilt: Float) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "paddle").put("tilt", Math.round(tilt * 10.0) / 10.0).toString())
    }

    /**
     * The air hockey: the round button — held or let go, and where the finger is on it: x right, y up, -1…1 from the
     * middle (the point of the puck the strike goes into: off to a side it curves, above harder, below softer).
     */
    fun hockeyGrip(on: Boolean, x: Float, y: Float) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "grip").put("on", on).put("at", pair(floatArrayOf(x, y), 100.0)).toString())
    }

    /** The air hockey: the "Start" button. */
    fun hockeyStart() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "hockey").put("cmd", "start").toString())
    }

    /** The planets: the "Start" button. */
    fun planetsStart() {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "planets").put("cmd", "start").toString())
    }

    /** A reaction on the karaoke screen: "heart", "clap" (an ovation sounds), "fire", "laugh", "wow", "boo". */
    fun react(kind: String) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "react").put("kind", kind).toString())
    }

    /** A shaker's hit (the phone shaken like maracas), s: how hard 0..1. */
    fun shake(s: Float) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "shake").put("s", Math.round(s * 100) / 100.0).toString())
    }

    /** Applause by shaking: how hard the phone is shaken now, 0..1 (0: stopped). */
    fun cheer(e: Float) {
        if (!Live.connected) return
        ws?.send(JSONObject().put("type", "cheer").put("e", Math.round(e * 100) / 100.0).toString())
    }

    /** A lighter held up: a: the phone's sway, degrees (its top to the right: +); null: put down. */
    fun light(a: Float?) {
        if (!Live.connected) return
        val m = JSONObject().put("type", "light").put("on", a != null)
        if (a != null) m.put("a", Math.round(a * 10) / 10.0)
        ws?.send(m.toString())
    }

    /** The room's rating of the song that just ended: this phone's stars, 1..5 (again: changes them). */
    fun vote(stars: Int) {
        val id = Live.voteId ?: return
        if (!Live.connected || Live.voteSang) return
        Live.voteMine = stars
        ws?.send(JSONObject().put("type", "vote").put("id", id).put("stars", stars).toString())
        Live.changed()
    }

    /** A vote opens (the phone buzzes twice: look at me) or ends with its result. Protocol: karaoke/live/__init__.py. */
    private fun voteMsg(m: JSONObject) {
        val id = m.optString("id")
        when (m.optString("phase")) {
            "open" -> {
                val fresh = id != Live.voteId
                Live.voteTitle = m.optString("title")
                val s = m.optJSONArray("singers")
                Live.voteSingers = if (s == null) "" else (0 until s.length()).joinToString(", ") { s.optString(it) }
                Live.voteSang = m.optBoolean("sang")
                if (fresh || m.optInt("mine", 0) > 0) Live.voteMine = m.optInt("mine", 0)
                Live.voteUntil = SystemClock.uptimeMillis() + (m.optDouble("left", 20.0) * 1000).toLong()
                Live.voteId = id
                if (fresh && !Live.voteSang) buzz()
            }
            "closed" -> {
                if (Live.voteId == id) Live.voteId = null
                Live.voteResultId = id
                Live.voteN = m.optInt("n", 0)
                Live.voteAvg = if (m.isNull("avg")) 0f else m.optDouble("avg", 0.0).toFloat()
            }
        }
    }

    private fun buzz() {
        val v = vibrator ?: return
        if (engineRpm > 0) return                                  // the race's engine is running: not now
        if (Build.VERSION.SDK_INT >= 26) v.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 40, 70, 40), -1))
        else @Suppress("DEPRECATION") v.vibrate(longArrayOf(0, 40, 70, 40), -1)
    }

    private fun pair(v: FloatArray, k: Double) = JSONArray().put(Math.round(v[0] * k) / k).put(Math.round(v[1] * k) / k)

    // --- start / stop ------------------------------------------------------------------------------------------------

    private fun begin(fan: Boolean) {
        server = Prefs.server(this)
        name = Prefs.name(this)
        id = Prefs.id(this)
        stopping = false
        Live.error = null
        Live.fan = fan
        if (!fan && !startMic()) {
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
        toneTrack?.release()
        toneTrack = null
        wake?.let { if (it.isHeld) it.release() }
        wifi?.let { if (it.isHeld) it.release() }
        wake = null
        wifi = null
        Live.running = false
        Live.connected = false
        Live.fan = false
        Live.playing = false
        Live.synced = false
        Live.levelDb = -100f
        Live.voteId = null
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

    /** The microphone off (a spectator now); the connection stays. */
    private fun stopMic() {
        val r = rec ?: return
        rec = null                                   // the capture loop sees it and ends
        thread?.join(500)
        thread = null
        try { r.stop() } catch (_: IllegalStateException) {}
        r.release()
        Live.levelDb = -100f
    }

    private fun capture(r: AudioRecord) {
        Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
        val buf = ShortArray(CHUNK)
        val bytes = ByteArray(8 + CHUNK * 2)
        val out = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
        var lastUi = 0L
        var failures = 0
        while (!stopping && rec === r) {
            val n = r.read(buf, 0, CHUNK)
            if (n <= 0) {
                if (rec !== r) return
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
        Live.refused = false
        // the server's messages (a refused hello…) come in the phone's language: karaoke/i18n on the server
        val req = Request.Builder().url(url)
            .header("Accept-Language", java.util.Locale.getDefault().toLanguageTag()).build()
        ws = http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val hello = JSONObject().put("type", "hello").put("proto", PROTO).put("id", id)
                    .put("name", name).put("rate", RATE).put("app", appVersion())
                if (Live.fan) hello.put("fan", true)        // a spectator: no microphone, no slot
                webSocket.send(hello.toString())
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
                Live.fanNum = m.optInt("num")
                Live.color = parseColor(m.optString("color"))
                Live.error = null
                retryMs = 1000L
                main.post { notifyStatus() }
                Live.changed()
            }
            "error" -> {
                Live.error = m.optString("error")
                refused = true
                Live.refused = true
                Live.changed()
            }
            "games" -> if (Live.fan) {                 // a spectator: which games are open (a player gets their state)
                Live.raceId = gameId(m, "race")
                Live.huntId = gameId(m, "hunt")
                Live.planetsId = gameId(m, "planets")
                Live.turkeysId = gameId(m, "turkeys")
                Live.hockeyId = gameId(m, "hockey")
                Live.changed()
            }
            "status" -> {
                Live.playing = m.optBoolean("playing")
                Live.song = if (m.isNull("song")) null else m.optString("song")
                Live.synced = m.optBoolean("synced")
                Live.warmup = m.optBoolean("warmup")
                Live.changed()
            }
            "race" -> {
                race(m)
                Live.changed()
            }
            "hunt" -> {
                hunt(m)
                Live.changed()
            }
            "planets" -> {
                Planets.read(m)
                Live.changed()
            }
            "turkeys" -> {
                turkeys(m)
                Live.changed()
            }
            "hockey" -> {
                hockey(m)
                Live.changed()
            }
            "vote" -> {
                voteMsg(m)
                Live.changed()
            }
            "gun_cal" -> {
                val c = m.optJSONArray("c")
                if (m.optBoolean("ok") && c != null && c.length() == 3) {
                    Live.huntCal = true
                    Live.huntC = DoubleArray(3) { c.optDouble(it, 0.0) }
                }
                Live.huntLastOk = m.optBoolean("ok")
                Live.huntSeen = m.optInt("seen", 0)
                Live.huntReplies++
                Live.changed()
            }
        }
    }

    private fun gameId(m: JSONObject, key: String): String? = if (m.isNull(key)) null else m.optString(key, key)

    /** The air hockey page's state (protocol: karaoke/live/__init__.py). */
    private fun hockey(m: JSONObject) {
        val phase = m.optString("phase", "off")
        if (phase == "off") {
            Live.hockeyId = null
            Live.hockeyPhase = "off"
            Live.hockeyIn = false
            return
        }
        Live.hockeyId = m.optString("id", "hockey")
        Live.hockeyPhase = phase
        Live.hockeyA = m.optDouble("a", 1.778).toFloat()
        Live.hockeyStartLives = m.optInt("lives", 5)
        Live.hockeyTilt = m.optDouble("tilt", 30.0).toFloat().coerceAtLeast(5f)
        Live.hockeyGoal = m.optDouble("goal", 0.3).toFloat().coerceIn(0.1f, 0.8f)
        Live.hockeyN = m.optInt("n", 0)
        val me = m.optJSONObject("me")
        Live.hockeyIn = me != null && !me.isNull("side")
        if (me != null) {
            Live.hockeySide = if (me.isNull("side")) null else me.optString("side")
            Live.hockeyLives = me.optInt("lives", 0)
            Live.hockeyAlive = me.optBoolean("alive", true)
            Live.hockeyGoals = me.optInt("goals", 0)
            Live.hockeyLost = me.optInt("lost", 0)
            Live.hockeyPlace = me.optInt("place", 0)
            Live.hockeyHold = if (me.isNull("hold")) -1f else me.optDouble("hold", -1.0).toFloat()
            Live.hockeyOwn = me.optBoolean("own")
            Live.hockeyPuff = me.optDouble("puff", 0.0).toFloat()
            Live.hockeyHits = me.optInt("hits", 0)
        } else {
            Live.hockeySide = null
            Live.hockeyHold = -1f
            Live.hockeyOwn = false
            Live.hockeyPuff = 0f
        }
    }

    /** The turkey race page's state (protocol: karaoke/live/__init__.py). */
    private fun turkeys(m: JSONObject) {
        val phase = m.optString("phase", "off")
        if (phase == "off") {
            Live.turkeysId = null
            Live.turkeysPhase = "off"
            return
        }
        Live.turkeysId = m.optString("id", "turkeys")
        Live.turkeysPhase = phase
        Live.turkeysN = m.optInt("n", 0)
        val me = m.optJSONObject("me")
        Live.turkeysIn = me != null
        if (me != null) {
            Live.turkeysNeed = me.optString("need", "wait")
            Live.turkeysZone = if (me.isNull("zone")) null else me.optString("zone")
            Live.turkeysNote = if (me.isNull("note")) -1f else me.optDouble("note", -1.0).toFloat()
            Live.turkeysJump = if (me.isNull("jump")) -1f else me.optDouble("jump", -1.0).toFloat()
            Live.turkeysTune = if (me.isNull("tune")) null else me.optString("tune")
            Live.turkeysPlace = me.optInt("place", 0)
            Live.turkeysFlock = me.optInt("flock", 0)
            Live.turkeysStrays = me.optInt("strays", 0)
            Live.turkeysHome = me.optInt("in", 0)
            Live.turkeysDone = me.optBoolean("done")
            Live.turkeysTime = if (me.isNull("time")) -1f else me.optDouble("time", -1.0).toFloat()
        }
    }

    /** The hunt page's state (protocol: karaoke/live/__init__.py). */
    private fun hunt(m: JSONObject) {
        val phase = m.optString("phase", "off")
        if (phase == "off") {
            Live.huntId = null
            Live.huntPhase = "off"
            Live.huntCal = false
            Live.huntC = null
            return
        }
        Live.huntId = m.optString("id", "hunt")
        Live.huntPhase = phase
        Live.huntCal = m.optBoolean("cal")
        if (!Live.huntCal) Live.huntC = null
        val me = m.optJSONObject("me")
        Live.huntIn = me != null
        if (me != null) {
            Live.huntAmmo = me.optInt("ammo", 0)
            Live.huntMax = me.optInt("max", 3).coerceIn(1, 9)
            Live.huntScore = me.optInt("score", 0)
            Live.huntHits = me.optInt("hits", 0)
            Live.huntPlace = me.optInt("place", 0)
        }
    }

    /** The race page's state (protocol: karaoke/live/__init__.py). */
    private fun race(m: JSONObject) {
        val phase = m.optString("phase", "off")
        if (phase == "off") {
            Live.raceId = null
            Live.racePhase = "off"
            return
        }
        Live.raceId = m.optString("id", "race")
        Live.racePhase = phase
        Live.raceNote = if (m.isNull("note")) -1 else m.optInt("note", -1)
        Live.raceNext = if (m.isNull("next")) -1 else m.optInt("next", -1)
        Live.raceNextIn = if (m.isNull("next_in")) -1f else m.optDouble("next_in", -1.0).toFloat()
        Live.raceLaps = m.optInt("laps", 3)
        val me = m.optJSONObject("me")
        Live.raceIn = me != null
        if (me != null) {
            Live.raceLap = me.optInt("lap", 1)
            Live.racePlace = me.optInt("place", 0)
            Live.raceGas = me.optDouble("gas", 0.0).toFloat()
            Live.raceCents = if (me.isNull("cents")) Live.NO_CENTS else me.optInt("cents", 0)
            Live.raceDone = me.optBoolean("done")
            Live.raceRpm = if (me.isNull("rpm")) 0 else me.optInt("rpm", 0)
        } else {
            Live.raceRpm = 0
        }
        val tone = m.optJSONArray("tone")              // the screen asks the phones to play the note (once a number)
        if (tone != null && tone.length() == 2 && Live.raceIn) {
            val id = tone.optLong(0, -1)
            val midi = tone.optInt(1, -1)
            if (id != lastTone && midi in 0..127) {
                lastTone = id
                main.post { playTone(midi) }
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
        Live.raceGas = 0f
        Live.raceCents = Live.NO_CENTS
        Live.raceRpm = 0
        Live.huntCal = false
        Live.huntC = null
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

    private fun foreground(fan: Boolean) {
        val n = note()
        when {      // a spectator records nothing: no microphone service (Android 14+ checks the permission for it)
            Build.VERSION.SDK_INT >= 34 && fan -> startForeground(NOTE_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            Build.VERSION.SDK_INT >= 29 && !fan -> startForeground(NOTE_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
            else -> startForeground(NOTE_ID, n)
        }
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
        val text = when {
            !Live.connected -> getString(R.string.note_connecting)
            Live.fan -> getString(R.string.note_fan)
            else -> getString(R.string.note_connected, Live.slot)
        }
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
