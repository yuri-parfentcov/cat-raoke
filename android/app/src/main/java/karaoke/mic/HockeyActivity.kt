package karaoke.mic

import android.app.Activity
import android.content.res.Configuration
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.view.HapticFeedbackConstants
import android.view.Surface
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import kotlin.math.abs
import kotlin.math.asin
import kotlin.math.sqrt

/**
 * The air hockey (the /hockey page on the karaoke screen): the phone is a paddle. Held sideways and turned like a
 * steering wheel it slides the paddle along the player's side of the arena — the right edge down sends the paddles at
 * the top and bottom to the right and those on the left and right down ("Reverse" turns it round; "Level" takes the
 * hold of the moment as the middle). The round button on the right is the puck: a finger on it as the puck reaches the
 * paddle catches it, the finger's place on it is where the strike goes (to a side: it curves; above: harder; below:
 * softer), lifting it strikes. The microphone keeps streaming: a raspberry blown into it speeds up the player's puck
 * (the screen works the sound out; the meter under the little map shows how hard it hears it).
 */
class HockeyActivity : Activity(), SensorEventListener {

    companion object {
        const val SEND_MS = 33L          // at most ~30 messages a second …
        const val KEEP_MS = 200L         // … and at least 5 (the screen lets go of a silent paddle)
        const val TICK_MS = 16L
        const val SMOOTH = 0.35f         // the roll's low-pass, a step a reading
        const val HOLD_MAX = 2.5f        // as on the page: the puck is held this long at most
        const val PREFS = "hockey"
    }

    private lateinit var map: HockeyMapView
    private lateinit var grip: GripView
    private lateinit var status: TextView
    private lateinit var hint: TextView
    private lateinit var start: Button
    private lateinit var vibroBtn: Button
    private lateinit var flipBtn: Button

    private var sm: SensorManager? = null
    private var sensor: Sensor? = null
    private var raw = false                  // the accelerometer: smoothed here (the gravity sensor already is)
    private var rotation = Surface.ROTATION_90
    private val g = FloatArray(3)            // "up" in the screen's axes: x right, y up, z out of the glass
    private var haveG = false
    private var level = 0f                   // the roll counted as the middle
    private var roll = 0f                    // the right edge down (degrees), smoothed
    private var flip = false                 // "Reverse": the other way round

    private var sentTilt: Float? = null
    private var sentAt = 0L
    private var gripAt = 0L

    private var vibro = true
    private var lastHits = -1
    private var lastLives = -1
    private var lastGoals = -1
    private var lastHold = false
    private var lastId: String? = null       // the game the counts above are of (another page: they start over)

    private val render: () -> Unit = { show() }
    private val handler = Handler(Looper.getMainLooper())
    private val ticker = object : Runnable {
        override fun run() {
            send(false)
            handler.postDelayed(this, TICK_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT in 30..34) {          // 35+: always edge to edge
            @Suppress("DEPRECATION") window.setDecorFitsSystemWindows(false)
        }
        setContentView(R.layout.hockey)
        map = findViewById(R.id.hockey_map)
        grip = findViewById(R.id.hockey_grip)
        status = findViewById(R.id.hockey_status)
        hint = findViewById(R.id.hockey_hint)
        start = findViewById(R.id.hockey_start)
        vibroBtn = findViewById(R.id.hockey_vibro)
        flipBtn = findViewById(R.id.hockey_flip)
        findViewById<View>(R.id.hockey_close).setOnClickListener { finish() }
        grip.labels = arrayOf(getString(R.string.hockey_harder), getString(R.string.hockey_softer), "↶", "↷")
        map.puffLabel = "💨"
        grip.onPress = {
            MicService.current?.hockeyGrip(true, grip.fx, grip.fy)
            gripAt = SystemClock.uptimeMillis()
            grip.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        }
        grip.onMove = {
            val t = SystemClock.uptimeMillis()
            if (t - gripAt >= SEND_MS) {
                MicService.current?.hockeyGrip(true, grip.fx, grip.fy)
                gripAt = t
            }
        }
        grip.onRelease = { MicService.current?.hockeyGrip(false, grip.fx, grip.fy) }
        findViewById<View>(R.id.hockey_level).setOnClickListener {
            if (haveG) level = roll
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            Toast.makeText(this, R.string.hockey_level_done, Toast.LENGTH_SHORT).show()
            send(true)
        }
        val prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
        flip = prefs.getBoolean("flip", false)
        flipBtn.setOnClickListener {
            flip = !flip
            prefs.edit().putBoolean("flip", flip).apply()
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            Toast.makeText(this, if (flip) R.string.hockey_flip_on else R.string.hockey_flip_off, Toast.LENGTH_SHORT).show()
            send(true)
            show()
        }
        start.setOnClickListener { MicService.current?.hockeyStart() }
        vibro = prefs.getBoolean("vibro", true)
        vibroBtn.setOnClickListener {
            vibro = !vibro
            prefs.edit().putBoolean("vibro", vibro).apply()
            Toast.makeText(this, if (vibro) R.string.hockey_vibro_on else R.string.race_vibro_off, Toast.LENGTH_SHORT).show()
            show()
        }
        sm = getSystemService(SENSOR_SERVICE) as SensorManager
        sensor = sm?.getDefaultSensor(Sensor.TYPE_GRAVITY)
        if (sensor == null) {
            sensor = sm?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
            raw = true
        }
        rotation = displayRotation()
        if (sensor == null) Toast.makeText(this, R.string.hockey_no_sensor, Toast.LENGTH_LONG).show()
    }

    override fun onResume() {
        super.onResume()
        Live.listen(render)
        level = 0f
        haveG = false
        lastHits = -1; lastLives = -1; lastGoals = -1; lastHold = false
        sensor?.let { sm?.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME) }
        show()
        immersive()
        handler.post(ticker)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) immersive()
    }

    /** The whole screen is the paddle: Android's buttons and status bar hidden (a swipe from the edge shows them). */
    private fun immersive() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.insetsController?.let {
                it.hide(WindowInsets.Type.systemBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN)
        }
    }

    override fun onPause() {
        Live.unlisten(render)
        handler.removeCallbacks(ticker)
        sm?.unregisterListener(this)
        if (grip.held) MicService.current?.hockeyGrip(false, 0f, 0f)   // a finger on the button: let the puck go
        sentTilt = null
        super.onPause()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        rotation = displayRotation()               // turned the other way round: still sideways
    }

    @Suppress("DEPRECATION")
    private fun displayRotation(): Int =
        if (Build.VERSION.SDK_INT >= 30) display?.rotation ?: Surface.ROTATION_90 else windowManager.defaultDisplay.rotation

    // --- the tilt ----------------------------------------------------------------------------------------------------

    /** The phone's roll: its right edge down, degrees (the long edge's slope — however far the top leans away). */
    private fun rollNow(): Float {
        val n = sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]).coerceAtLeast(0.01f)
        return Math.toDegrees(asin((-g[0] / n).coerceIn(-1f, 1f).toDouble())).toFloat()
    }

    /** What the paddle is told: the roll from the middle, turned round if "Reverse" is on. */
    private fun tilt(): Float = (roll - level) * (if (flip) -1f else 1f)

    override fun onSensorChanged(e: SensorEvent) {
        val (x, y) = when (rotation) {
            Surface.ROTATION_90 -> -e.values[1] to e.values[0]
            Surface.ROTATION_180 -> -e.values[0] to -e.values[1]
            Surface.ROTATION_270 -> e.values[1] to -e.values[0]
            else -> e.values[0] to e.values[1]
        }
        val z = e.values[2]
        if (raw && haveG) {
            g[0] += (x - g[0]) * 0.25f; g[1] += (y - g[1]) * 0.25f; g[2] += (z - g[2]) * 0.25f
        } else {
            g[0] = x; g[1] = y; g[2] = z
        }
        val r = rollNow()
        roll = if (haveG) roll + (r - roll) * SMOOTH else r
        haveG = true
        send(false)
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun send(now: Boolean) {
        val s = MicService.current ?: return
        if (!haveG) return
        val t = SystemClock.uptimeMillis()
        val tl = tilt()
        val changed = sentTilt == null || abs(tl - sentTilt!!) > 0.2f
        if (now || (changed && t - sentAt >= SEND_MS) || t - sentAt >= KEEP_MS) {
            s.hockeyPaddle(tl)
            sentTilt = tl
            sentAt = t
            map.aim = (tl / Live.hockeyTilt).coerceIn(-1f, 1f)
            map.update()
        }
    }

    // --- the vibration -----------------------------------------------------------------------------------------------

    private val vibrator: Vibrator? by lazy {
        if (Build.VERSION.SDK_INT >= 31) (getSystemService(VIBRATOR_MANAGER_SERVICE) as? VibratorManager)?.defaultVibrator
        else @Suppress("DEPRECATION") (getSystemService(VIBRATOR_SERVICE) as? Vibrator)
    }

    private fun buzz(pattern: LongArray, amp: Int) {
        val v = vibrator ?: return
        if (!vibro) return
        if (Build.VERSION.SDK_INT >= 26) {
            val a = IntArray(pattern.size) { if (it % 2 == 1) (if (v.hasAmplitudeControl()) amp.coerceIn(1, 255) else VibrationEffect.DEFAULT_AMPLITUDE) else 0 }
            v.vibrate(VibrationEffect.createWaveform(pattern, a, -1))
        } else {
            @Suppress("DEPRECATION") v.vibrate(pattern, -1)
        }
    }

    // --- the screen --------------------------------------------------------------------------------------------------

    private fun show() {
        if (!Live.running || Live.hockeyPhase == "off") {    // the air hockey page closed on the karaoke screen
            finish()
            return
        }
        val phase = Live.hockeyPhase
        val playing = Live.connected && Live.hockeyIn
        if (Live.hockeyId != lastId) {                       // another game (or page): nothing to compare with
            lastId = Live.hockeyId
            lastHits = -1; lastLives = -1; lastGoals = -1; lastHold = false
        }
        if (playing && phase != "done") {                    // the paddle feels the game (over: quiet)
            val held = Live.hockeyHold >= 0f
            when {
                lastLives >= 0 && Live.hockeyLives < lastLives ->
                    buzz(if (!Live.hockeyAlive) longArrayOf(0, 300, 120, 450) else longArrayOf(0, 260), 255)
                lastGoals >= 0 && Live.hockeyGoals > lastGoals -> buzz(longArrayOf(0, 60, 80, 60), 200)
                held && !lastHold -> buzz(longArrayOf(0, 45), 220)          // caught
                lastHits >= 0 && Live.hockeyHits > lastHits -> buzz(longArrayOf(0, 18), 140)
            }
            lastHits = Live.hockeyHits; lastLives = Live.hockeyLives; lastGoals = Live.hockeyGoals; lastHold = held
        }
        grip.color = Live.color
        grip.ready = playing && Live.hockeyAlive && (phase == "lobby" || phase == "run")
        grip.hold = if (Live.hockeyHold >= 0f) Live.hockeyHold / HOLD_MAX else -1f
        map.a = Live.hockeyA
        map.goal = Live.hockeyGoal
        map.n = Live.hockeyN
        map.side = Live.hockeySide
        map.color = Live.color
        map.out = !Live.hockeyAlive
        map.puff = Live.hockeyPuff
        map.own = Live.hockeyOwn
        if (haveG) map.aim = (tilt() / Live.hockeyTilt).coerceIn(-1f, 1f)
        map.update()
        val where = when (Live.hockeySide) {
            "left" -> getString(R.string.hockey_side_left)
            "right" -> getString(R.string.hockey_side_right)
            "top" -> getString(R.string.hockey_side_top)
            "bottom" -> getString(R.string.hockey_side_bottom)
            else -> "—"
        }
        status.text = when {
            !Live.connected -> getString(R.string.race_no_link)
            !Live.hockeyIn -> getString(R.string.hockey_next_one)
            phase == "lobby" -> getString(R.string.hockey_lobby, where)
            phase == "count" -> getString(R.string.hockey_count)
            phase == "done" -> getString(R.string.hockey_done, Live.hockeyPlace)
            !Live.hockeyAlive -> getString(R.string.hockey_out)
            else -> getString(R.string.hockey_run, hearts(Live.hockeyLives), Live.hockeyGoals)
        }
        hint.text = getString(when {
            Live.hockeyHold >= 0f -> R.string.hockey_hint_held
            Live.hockeyOwn -> R.string.hockey_hint_own
            else -> R.string.hockey_hint
        })
        start.visibility = if (phase == "lobby" || phase == "done") View.VISIBLE else View.GONE
        start.text = getString(if (phase == "done") R.string.race_again else R.string.race_start)
        vibroBtn.alpha = if (vibro) 1f else 0.35f
        flipBtn.alpha = if (flip) 1f else 0.6f
    }

    private fun hearts(n: Int): String = if (n <= 0) "0" else "❤".repeat(n.coerceAtMost(9))
}
