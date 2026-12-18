package karaoke.mic

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioAttributes
import android.media.SoundPool
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Random
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sqrt

/**
 * The spectator's screen (also open to a microphone waiting for its song): the reactions, and the phone itself as
 *  - a shaker: shaken to the beat it sounds like maracas here, and each hit goes to the karaoke screen, which places
 *    it on the song's notes (on the beat or not);
 *  - a lighter: held up, the flashlight on (or the screen, without one), its sway goes to the screen, where its
 *    flame sways the same way among the others;
 *  - applause by shaking: how hard it is shaken goes to the screen, where the whole room's shaking fills a meter and
 *    sounds an ovation.
 * One at a time: the shaker and the applause read the same motion.
 */
class FanActivity : Activity(), SensorEventListener {

    companion object {
        const val HIT = 13f             // m/s² of jolt that sounds the shaker…
        const val REARM = 5f            // … and the calm under which the next jolt counts
        const val REFRACTORY = 90L      // ms: one jolt, one hit
        const val CHEER_QUIET = 2f      // m/s² of shaking (RMS) that is just holding the phone
        const val CHEER_FULL = 16f      // … and a full ovation
        const val CHEER_MS = 200L       // how often the shaking goes to the screen
        const val LIGHT_MS = 66L        // … and the lighter's sway (15 a second)
        const val SWAY_MAX = 80f        // degrees either way
    }

    private enum class Mode { NONE, SHAKER, LIGHTER, CHEER }

    private lateinit var status: TextView
    private lateinit var big: TextView
    private lateinit var level: ProgressBar
    private lateinit var hint: TextView
    private lateinit var gameButton: Button
    private lateinit var tiles: Map<Mode, TextView>
    private lateinit var sm: SensorManager
    private var accel: Sensor? = null
    private var linear: Sensor? = null
    private var gravity: Sensor? = null
    private var mode = Mode.NONE
    private var resumed = false
    private lateinit var vote: VotePrompt      // the room's rating of the song that just ended
    private val render: () -> Unit = { showStatus(); vote.update() }

    // the motion
    private val gLp = FloatArray(3)      // gravity from the accelerometer, when there is no gravity sensor
    private var gReady = false
    private var armed = true
    private var lastHit = 0L
    private var sum2 = 0f
    private var n = 0
    private var windowAt = 0L
    private var sentE = 0f
    private var sway = 0f
    private var swayReady = false
    private var lightAt = 0L

    // the sound and the light
    private var pool: SoundPool? = null
    private var maraca = 0
    private val rnd = Random()
    private var torch: String? = null
    private var torchOn = false

    // the shaker's emoji: the maracas only on Android 14+ (Unicode 15), notes before that
    private val shakerEmoji = if (Build.VERSION.SDK_INT >= 34) "🪇" else "🎶"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.fan)
        Bars.fit(findViewById(R.id.fan_root))    // the status bar and Android's buttons stay, the screen keeps clear
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)   // the sensors stop with the screen
        status = findViewById(R.id.fan_status)
        big = findViewById(R.id.fan_big)
        level = findViewById(R.id.fan_level)
        hint = findViewById(R.id.fan_hint)
        gameButton = findViewById(R.id.fan_game)
        gameButton.setOnClickListener {          // the main screen takes the player's place and opens the game
            val g = openGame() ?: return@setOnClickListener
            startActivity(Intent(this, MainActivity::class.java).putExtra(MainActivity.PLAY, g.first))
        }
        bindReacts(this)
        vote = VotePrompt(this)
        tiles = mapOf(
            Mode.SHAKER to findViewById(R.id.fan_shaker),
            Mode.LIGHTER to findViewById(R.id.fan_lighter),
            Mode.CHEER to findViewById(R.id.fan_cheer),
        )
        tiles[Mode.SHAKER]!!.text = shakerEmoji + "\n" + getString(R.string.fan_shaker)
        tiles[Mode.LIGHTER]!!.text = "🔥\n" + getString(R.string.fan_lighter)
        tiles[Mode.CHEER]!!.text = "👏\n" + getString(R.string.fan_cheer)
        for ((m, v) in tiles) v.setOnClickListener { pick(if (mode == m) Mode.NONE else m) }

        sm = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        accel = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        linear = sm.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)
        gravity = sm.getDefaultSensor(Sensor.TYPE_GRAVITY)
        torch = findTorch()
        pool = SoundPool.Builder().setMaxStreams(6).setAudioAttributes(
            AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_GAME)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
        ).build().also { maraca = it.load(maracaWav().path, 1) }
        show()
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        Live.listen(render)
        start()
        showStatus()
        vote.update()
    }

    override fun onPause() {
        resumed = false
        Live.unlisten(render)
        vote.pause()
        stop()
        super.onPause()
    }

    override fun onDestroy() {
        pool?.release()
        pool = null
        super.onDestroy()
    }

    private fun pick(m: Mode) {
        stop()
        mode = m
        if (resumed) start()
        show()
    }

    /** The chosen mode's sensors (and the light) on. */
    private fun start() {
        armed = true; n = 0; sum2 = 0f; windowAt = SystemClock.uptimeMillis(); sentE = 0f
        swayReady = false; gReady = false
        when (mode) {
            Mode.NONE -> return
            Mode.SHAKER, Mode.CHEER -> {
                val s = linear ?: accel ?: return noSensor()
                // the shaker as fast as the phone gives (a late hit is off the beat), the applause at a game's pace
                sm.registerListener(this, s, if (mode == Mode.SHAKER) SensorManager.SENSOR_DELAY_FASTEST else SensorManager.SENSOR_DELAY_GAME)
            }
            Mode.LIGHTER -> {
                val s = gravity ?: accel ?: return noSensor()
                sm.registerListener(this, s, SensorManager.SENSOR_DELAY_GAME)
                setTorch(true)
                window.attributes = window.attributes.apply { screenBrightness = 1f }
            }
        }
    }

    /** Everything off; the screen hears the end (the lighter down, the shaking stopped). */
    private fun stop() {
        sm.unregisterListener(this)
        when (mode) {
            Mode.LIGHTER -> {
                setTorch(false)
                window.attributes = window.attributes.apply { screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE }
                MicService.current?.light(null)
                big.rotation = 0f
            }
            Mode.CHEER -> if (sentE > 0f) { MicService.current?.cheer(0f); sentE = 0f }
            else -> {}
        }
        level.visibility = View.INVISIBLE
    }

    private fun noSensor() {
        hint.text = getString(R.string.fan_no_sensor)
    }

    private fun show() {
        for ((m, v) in tiles) v.isActivated = m == mode
        big.text = when (mode) {
            Mode.NONE -> "🎉"
            Mode.SHAKER -> shakerEmoji
            Mode.LIGHTER -> "🔥"
            Mode.CHEER -> "👏"
        }
        big.scaleX = 1f; big.scaleY = 1f; big.rotation = 0f
        level.visibility = if (mode == Mode.CHEER) View.VISIBLE else View.INVISIBLE
        level.progress = 0
        hint.text = getString(when (mode) {
            Mode.NONE -> R.string.fan_hint_none
            Mode.SHAKER -> R.string.fan_hint_shaker
            Mode.LIGHTER -> if (torch != null) R.string.fan_hint_lighter else R.string.fan_hint_lighter_screen
            Mode.CHEER -> R.string.fan_hint_cheer
        })
        showStatus()
    }

    /** The game open on the karaoke screen, if any: its key for MainActivity.PLAY and its button's text. */
    private fun openGame(): Pair<String, Int>? = when {
        !Live.connected || !Live.fan -> null
        Live.raceId != null -> "race" to R.string.fan_play_race
        Live.huntId != null -> "hunt" to R.string.fan_play_hunt
        Live.planetsId != null -> "planets" to R.string.fan_play_planets
        Live.turkeysId != null -> "turkeys" to R.string.fan_play_turkeys
        else -> null
    }

    private fun showStatus() {
        val g = openGame()
        gameButton.visibility = if (g != null) View.VISIBLE else View.GONE
        if (g != null) gameButton.setText(g.second)
        if (!Live.connected) {
            status.text = getString(R.string.fan_offline)
            status.setTextColor(0xFFE8EAF0.toInt())
            return
        }
        status.text = if (Live.fan) getString(R.string.you_are_fan, Live.fanNum) else getString(R.string.you_are_mic, Live.slot)
        status.setTextColor(Live.color)
    }

    // ---- the motion ----

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    override fun onSensorChanged(e: SensorEvent) {
        val v = e.values
        when (e.sensor.type) {
            Sensor.TYPE_LINEAR_ACCELERATION -> moved(v[0], v[1], v[2])
            Sensor.TYPE_GRAVITY -> tilted(v[0], v[1])
            Sensor.TYPE_ACCELEROMETER -> {
                // no fused sensors: gravity is the slow part of the accelerometer, the motion the rest
                if (!gReady) { v.copyInto(gLp, 0, 0, 3); gReady = true }
                for (i in 0..2) gLp[i] += (v[i] - gLp[i]) * 0.1f
                if (mode == Mode.LIGHTER) tilted(gLp[0], gLp[1])
                else moved(v[0] - gLp[0], v[1] - gLp[1], v[2] - gLp[2])
            }
        }
    }

    private fun moved(x: Float, y: Float, z: Float) {
        val mag = sqrt(x * x + y * y + z * z)
        val now = SystemClock.uptimeMillis()
        if (mode == Mode.SHAKER) {
            if (armed && mag > HIT && now - lastHit > REFRACTORY) {
                armed = false
                lastHit = now
                hit(((mag - HIT) / 20f + 0.3f).coerceIn(0.2f, 1f))
            } else if (mag < REARM) armed = true
        } else if (mode == Mode.CHEER) {
            sum2 += mag * mag; n++
            if (now - windowAt >= CHEER_MS) {
                val rms = sqrt(sum2 / n.coerceAtLeast(1))
                val en = ((rms - CHEER_QUIET) / (CHEER_FULL - CHEER_QUIET)).coerceIn(0f, 1f)
                sum2 = 0f; n = 0; windowAt = now
                if (en >= 0.05f) { MicService.current?.cheer(en); sentE = en }
                else if (sentE > 0f) { MicService.current?.cheer(0f); sentE = 0f }
                level.progress = (en * 100).toInt()
                val sc = 1f + 0.5f * en
                big.animate().cancel()
                big.animate().scaleX(sc).scaleY(sc).setDuration(CHEER_MS).start()
            }
        }
    }

    /** A shaker's hit: the maracas here, the hit on the screen. */
    private fun hit(s: Float) {
        val vol = 0.6f + 0.4f * s                        // a light shake is still heard in a loud room
        pool?.play(maraca, vol, vol, 1, 0, 0.9f + rnd.nextFloat() * 0.25f)
        MicService.current?.shake(s)
        big.animate().cancel()
        big.scaleX = 1.25f; big.scaleY = 1.25f
        big.rotation = if (rnd.nextBoolean()) 12f else -12f
        big.animate().scaleX(1f).scaleY(1f).rotation(0f).setDuration(140).start()
    }

    /** The lighter: the phone's sway from upright (its top to the right: +), the flame on this screen kept upright. */
    private fun tilted(gx: Float, gy: Float) {
        if (hypot(gx, gy) < 3f) return                   // lying flat: no sway to read
        val a = Math.toDegrees(atan2(-gx, gy).toDouble()).toFloat().coerceIn(-SWAY_MAX, SWAY_MAX)
        sway = if (swayReady) sway + (a - sway) * 0.3f else a
        swayReady = true
        big.rotation = -sway
        val now = SystemClock.uptimeMillis()
        if (now - lightAt >= LIGHT_MS) {
            lightAt = now
            MicService.current?.light(sway)
        }
    }

    // ---- the light ----

    private fun findTorch(): String? = try {
        val cm = getSystemService(Context.CAMERA_SERVICE) as CameraManager
        cm.cameraIdList.firstOrNull { id ->
            val c = cm.getCameraCharacteristics(id)
            c.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true &&
                c.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        }
    } catch (e: Exception) { null }

    private fun setTorch(on: Boolean) {
        val id = torch ?: return
        if (on == torchOn) return
        try {
            (getSystemService(Context.CAMERA_SERVICE) as CameraManager).setTorchMode(id, on)
            torchOn = on
        } catch (e: Exception) {                         // the camera busy elsewhere: the screen still shines
            torchOn = false
        }
    }

    // ---- the maracas' sound: beads hitting a gourd (PhISEM, after Perry Cook's shakers), made once ----
    // the same shake as the karaoke screen's (static/crowd.js): bead collisions while the shake lasts, each a burst of
    // noise, through the gourd's resonance near 3 kHz — where a phone's speaker is loudest — normalized to full scale

    private fun maracaWav(): File {
        val f = File(cacheDir, "maraca2.wav")
        if (f.length() > 44) return f
        val rate = 44100
        val len = (rate * 0.16).toInt()
        val r = Random(77)
        val fc = 2900.0 + r.nextDouble() * 900
        val rad = exp(-PI * 1100 / rate)
        val a1 = -2 * rad * cos(2 * PI * fc / rate)
        val a2 = rad * rad
        val fall = exp(-1.0 / (rate * 0.0015))
        val y = DoubleArray(len)
        var sound = 0.0
        var x1 = 0.0
        var x2 = 0.0
        var y1 = 0.0
        var y2 = 0.0
        var peak = 1e-9
        for (i in 0 until len) {
            val t = i / rate.toDouble()
            val energy = if (t < 0.01) t / 0.01 else exp(-(t - 0.01) / 0.032)
            if (r.nextDouble() < 2600 * energy / rate) sound += 0.35 + 0.65 * r.nextDouble()   // a bead hits
            sound *= fall
            val x = sound * (r.nextDouble() * 2 - 1)
            val v = x - x2 - a1 * y1 - a2 * y2
            x2 = x1; x1 = x; y2 = y1; y1 = v
            y[i] = v
            peak = max(peak, abs(v))
        }
        val pcm = ShortArray(len) { (y[it] / peak * 0.97 * 32767).toInt().coerceIn(-32768, 32767).toShort() }
        val b = ByteBuffer.allocate(44 + len * 2).order(ByteOrder.LITTLE_ENDIAN)
        b.put("RIFF".toByteArray()).putInt(36 + len * 2).put("WAVE".toByteArray())
        b.put("fmt ".toByteArray()).putInt(16).putShort(1).putShort(1).putInt(rate).putInt(rate * 2)
            .putShort(2).putShort(16)
        b.put("data".toByteArray()).putInt(len * 2)
        for (v in pcm) b.putShort(v)
        FileOutputStream(f).use { it.write(b.array()) }
        return f
    }
}
