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
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.sign

/**
 * The race (the /race page on the karaoke screen): the phone is the steering wheel. Held sideways in both hands,
 * tilting it turns the car; the buttons by the thumbs choose forward or back. The car goes while the singer holds the
 * note shown here and on the screen — the microphone keeps streaming in MicService, the screen judges the voice.
 * The phone vibrates like the car's engine: idling, and faster as the car speeds up (the screen sends the revs).
 */
class RaceActivity : Activity(), SensorEventListener {

    companion object {
        const val FULL_TURN = 40f        // degrees of tilt for the full lock
        const val DEAD = 3f              // degrees that count as straight
        const val SEND_MS = 33L          // at most ~30 wheel messages a second …
        const val KEEP_MS = 200L         // … and at least 5 (the screen lets go of a silent wheel)
        const val ENGINE_MS = 100L       // the vibration follows the revs this often
        const val PREFS = "race"
    }

    private lateinit var wheel: WheelView
    private lateinit var status: TextView
    private lateinit var note: TextView
    private lateinit var noteEn: TextView
    private lateinit var next: TextView
    private lateinit var back: Button
    private lateinit var fwd: Button
    private lateinit var start: Button
    private var sm: SensorManager? = null
    private var sensor: Sensor? = null
    private var raw = false                   // the accelerometer: smoothed here (the gravity sensor already is)
    private var gx = 0f
    private var gy = 0f
    private var rotation = Surface.ROTATION_90
    private var steer = 0f
    private var dir = 1
    private var sentA = 99f
    private var sentAt = 0L
    private val render: () -> Unit = { show() }
    private lateinit var vibroBtn: Button
    private var vibro = true
    private var rpm = 0f
    private val handler = Handler(Looper.getMainLooper())
    private val engine = object : Runnable {
        override fun run() {
            handler.postDelayed(this, engineTick())
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT in 30..34) {          // 35+: always edge to edge
            @Suppress("DEPRECATION") window.setDecorFitsSystemWindows(false)
        }
        setContentView(R.layout.race)
        wheel = findViewById(R.id.wheel)
        status = findViewById(R.id.race_status)
        note = findViewById(R.id.race_note)
        noteEn = findViewById(R.id.race_note_en)
        next = findViewById(R.id.race_next)
        back = findViewById(R.id.race_back)
        fwd = findViewById(R.id.race_fwd)
        start = findViewById(R.id.race_start)
        findViewById<View>(R.id.race_close).setOnClickListener { finish() }
        findViewById<View>(R.id.race_note_box).setOnClickListener {   // hear the note again (not while racing:
            val n = Live.raceNote                                       // the others' phones would hear it too)
            if (Live.racePhase == "run") Toast.makeText(this, R.string.race_tone_run, Toast.LENGTH_SHORT).show()
            else if (n >= 0) MicService.current?.playTone(n)
        }
        back.setOnClickListener { gear(-1, it) }
        fwd.setOnClickListener { gear(1, it) }
        start.setOnClickListener { MicService.current?.raceStart() }
        vibroBtn = findViewById(R.id.race_vibro)
        vibro = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean("vibro", true)
        vibroBtn.setOnClickListener {
            vibro = !vibro
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean("vibro", vibro).apply()
            Toast.makeText(this, if (vibro) R.string.race_vibro_on else R.string.race_vibro_off, Toast.LENGTH_SHORT).show()
            show()
        }
        sm = getSystemService(SENSOR_SERVICE) as SensorManager
        sensor = sm?.getDefaultSensor(Sensor.TYPE_GRAVITY)
        if (sensor == null) {
            sensor = sm?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
            raw = true
        }
        rotation = displayRotation()
    }

    override fun onResume() {
        super.onResume()
        Live.listen(render)
        sensor?.let { sm?.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME) }
        show()
        immersive()
        handler.post(engine)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) immersive()                  // back after a dialog, the shade, a swipe that showed the bars
    }

    /** The whole screen is the wheel: Android's buttons and status bar hidden (a swipe from the edge shows them). */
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
        handler.removeCallbacks(engine)
        rpm = 0f
        MicService.current?.engine(0)
        sm?.unregisterListener(this)
        MicService.current?.steer(0f, dir)        // let go of the wheel
        super.onPause()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        rotation = displayRotation()               // turned the other way round: still sideways
    }

    @Suppress("DEPRECATION")
    private fun displayRotation(): Int =
        if (Build.VERSION.SDK_INT >= 30) display?.rotation ?: Surface.ROTATION_90 else windowManager.defaultDisplay.rotation

    private fun gear(d: Int, v: View) {
        if (dir != d) v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        dir = d
        send(true)
        show()
    }

    // --- the wheel ---------------------------------------------------------------------------------------------------

    override fun onSensorChanged(e: SensorEvent) {
        // the sensor's axes are the phone's own; turned into the screen's (x right, y up) for how it is held now
        val (x, y) = when (rotation) {
            Surface.ROTATION_90 -> -e.values[1] to e.values[0]
            Surface.ROTATION_180 -> -e.values[0] to -e.values[1]
            Surface.ROTATION_270 -> e.values[1] to -e.values[0]
            else -> e.values[0] to e.values[1]
        }
        if (raw) {
            gx += (x - gx) * 0.2f
            gy += (y - gy) * 0.2f
        } else {
            gx = x
            gy = y
        }
        if (hypot(gx, gy) < 2.5f) return          // lying flat: no "up" to steer against, keep the last turn
        // turned clockwise by θ, the screen sees "up" turned back by θ: atan2 gives −θ
        val deg = -Math.toDegrees(atan2(gx.toDouble(), gy.toDouble())).toFloat()
        val a = ((abs(deg) - DEAD) / (FULL_TURN - DEAD)).coerceIn(0f, 1f) * sign(deg)
        steer = a
        wheel.angle = deg.coerceIn(-90f, 90f)
        send(false)
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun send(now: Boolean) {
        val t = SystemClock.uptimeMillis()
        if (now || (abs(steer - sentA) > 0.02f && t - sentAt >= SEND_MS) || t - sentAt >= KEEP_MS) {
            MicService.current?.steer(steer, dir)
            sentA = steer
            sentAt = t
        }
    }

    // --- the engine: the vibration follows the car's revs ----------------------------------------------------------

    /** One step: the revs the screen sends, followed smoothly (they come 5 times a second); the time to the next. */
    private fun engineTick(): Long {
        val on = Live.racePhase == "lobby" || Live.racePhase == "count" || Live.racePhase == "run"
        val want = if (vibro && on && Live.connected && Live.raceIn && !Live.raceDone) Live.raceRpm else 0
        rpm = if (want <= 0) 0f else if (rpm <= 0f) want.toFloat() else rpm + (want - rpm) * 0.35f
        MicService.current?.engine(rpm.toInt())
        return ENGINE_MS
    }

    // --- the screen --------------------------------------------------------------------------------------------------

    private fun show() {
        if (!Live.running || Live.racePhase == "off") {   // the race page closed on the karaoke screen
            finish()
            return
        }
        wheel.color = Live.color
        wheel.gas = if (Live.raceIn) Live.raceGas else 0f
        wheel.cents = if (Live.raceIn) Live.raceCents else Live.NO_CENTS
        val n = Live.raceNote
        if (n >= 0) {
            val names = resources.getStringArray(R.array.note_names)
            val letters = resources.getStringArray(R.array.note_letters)
            note.text = names[n % 12].uppercase()
            noteEn.text = letters[n % 12]
            noteEn.visibility = if (names[0] == letters[0]) View.GONE else View.VISIBLE
        } else {
            note.text = "—"
            noteEn.visibility = View.GONE
        }
        next.text = if (Live.raceNext >= 0 && Live.raceNextIn >= 0) {
            val names = resources.getStringArray(R.array.note_names)
            getString(R.string.race_next, names[Live.raceNext % 12].uppercase(), maxOf(1, Math.ceil(Live.raceNextIn.toDouble()).toInt()))
        } else if (Live.racePhase == "lobby" || Live.racePhase == "count") getString(R.string.race_any_octave) else ""
        status.text = when {
            !Live.connected -> getString(R.string.race_no_link)
            !Live.raceIn -> getString(R.string.race_next_one)
            Live.racePhase == "lobby" -> getString(R.string.race_lobby)
            Live.racePhase == "count" -> getString(R.string.race_count)
            Live.racePhase == "run" && Live.raceDone -> getString(R.string.race_finished, Live.racePlace)
            Live.racePhase == "run" -> getString(R.string.race_lap, Live.raceLap, Live.raceLaps, Live.racePlace)
            Live.raceDone -> getString(R.string.race_finished, Live.racePlace)
            else -> getString(R.string.race_over)
        }
        start.visibility = if (Live.racePhase == "lobby" || Live.racePhase == "done") View.VISIBLE else View.GONE
        start.text = getString(if (Live.racePhase == "done") R.string.race_again else R.string.race_start)
        back.isSelected = dir < 0
        fwd.isSelected = dir > 0
        vibroBtn.alpha = if (vibro) 1f else 0.35f
        back.alpha = if (dir < 0) 1f else 0.55f
        fwd.alpha = if (dir > 0) 1f else 0.55f
    }
}
