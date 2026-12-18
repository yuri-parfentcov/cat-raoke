package karaoke.mic

import android.app.Activity
import android.content.res.ColorStateList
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
import kotlin.math.atan2
import kotlin.math.sqrt

/**
 * The planets (the /planets page on the karaoke screen): the phone is a cannon's remote. Held sideways, no modes: the
 * stick on the left drives the cannon over its planet, and all the while the phone turned like a steering wheel says
 * which way to shoot — held level, toward the field's middle; its right edge down turns the way clockwise (how far the
 * top leans away does nothing: hands rock the phone that way all the time). "Level" takes the hold of the moment as
 * straight. Fire is a knob like a volume knob:
 * a finger on it sends the mark out from the cannon that way (and back in), lifted it shoots — the page works out the
 * arc that brings the shot down on the mark. The little map shows the field, the way and the mark and — as the TV's
 * setting allows — the shot's path, asteroids' pull and all.
 */
class PlanetsActivity : Activity(), SensorEventListener {

    companion object {
        const val SEND_MS = 33L          // at most ~30 messages a second …
        const val KEEP_MS = 200L         // … and at least 5 while driving or aiming (the screen lets go of a silent one)
        const val TICK_MS = 16L
        // as on the page (planets.js): the roll → which way (STEER × the roll from the field's middle, at most STEER_MAX
        // degrees either way); the knob → how far
        const val STEER = 2.5f
        const val STEER_MAX = 100f
        const val AIM_MIN = 0.2f
        const val SMOOTH = 0.25f         // the roll's low-pass, a step a reading: the hands' tremble off the far mark
        const val PREFS = "planets"
    }

    private lateinit var map: PlanetsMapView
    private lateinit var joy: JoystickView
    private lateinit var knob: KnobView
    private lateinit var shellBtn: Button
    private lateinit var rockBtn: Button
    private lateinit var status: TextView
    private lateinit var hint: TextView
    private lateinit var start: Button
    private lateinit var vibroBtn: Button

    private var sm: SensorManager? = null
    private var sensor: Sensor? = null
    private var raw = false                  // the accelerometer: smoothed here (the gravity sensor already is)
    private var rotation = Surface.ROTATION_90
    private val g = FloatArray(3)            // "up" in the screen's axes: x right, y up, z out of the glass
    private var haveG = false

    private val aiming get() = haveG               // no modes: the roll aims as soon as the phone's hold is known
    private var level = 0f                   // the roll counted as straight: the long edge level, or as "Level" took it
    private var roll = 0f                    // the right edge down (degrees), smoothed
    private val tilt = FloatArray(2)         // as sent: the roll from level, 0 (the second number: unused)
    private var az = 0f                      // which way the mark lies (radians, on the screen: y down)
    private var power = 0f                   // the knob: how far the mark is, from nothing each shot
    private var step = 0                     // the knob's last whole per cent step: a click each one
    private var queued = false               // let go while reloading: the shot goes as soon as it can
    private var rock = false

    private var sentJ: FloatArray? = null
    private var sentTilt: FloatArray? = null
    private var sentCharge: Float? = null
    private var sentRock = false
    private var sentAt = 0L

    private var vibro = true
    private var lastHp = -1
    private var lastAlive = true
    private var lastRound = -1

    private val render: () -> Unit = { show() }
    private val handler = Handler(Looper.getMainLooper())
    private val ticker = object : Runnable {
        override fun run() {
            tick()
            handler.postDelayed(this, TICK_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT in 30..34) {          // 35+: always edge to edge
            @Suppress("DEPRECATION") window.setDecorFitsSystemWindows(false)
        }
        setContentView(R.layout.planets)
        map = findViewById(R.id.planets_map)
        joy = findViewById(R.id.planets_joy)
        knob = findViewById(R.id.planets_fire)
        shellBtn = findViewById(R.id.planets_shell)
        rockBtn = findViewById(R.id.planets_rock)
        status = findViewById(R.id.planets_status)
        hint = findViewById(R.id.planets_hint)
        start = findViewById(R.id.planets_start)
        vibroBtn = findViewById(R.id.planets_vibro)
        findViewById<View>(R.id.planets_close).setOnClickListener { finish() }
        knob.label = getString(R.string.planets_fire)
        joy.onMove = { send(!joy.held) }
        findViewById<View>(R.id.planets_level).setOnClickListener {
            if (haveG) level = roll
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            Toast.makeText(this, R.string.planets_level_done, Toast.LENGTH_SHORT).show()
        }
        shellBtn.setOnClickListener {                   // what the next shot is: two buttons, the chosen one lit
            rock = false
            it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            show()
        }
        rockBtn.setOnClickListener {
            if (rocksLeft() == 0) {
                Toast.makeText(this, R.string.planets_no_rocks, Toast.LENGTH_SHORT).show()
            } else {
                rock = true
                it.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            }
            show()
        }
        knob.onGrab = { queued = false; knob.queued = false; zero(); send(true) }
        knob.onTurn = { turned(knob.power) }
        knob.onLetGo = { shoot -> letGo(shoot) }
        start.setOnClickListener { MicService.current?.planetsStart() }
        vibro = getSharedPreferences(PREFS, MODE_PRIVATE).getBoolean("vibro", true)
        vibroBtn.setOnClickListener {
            vibro = !vibro
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putBoolean("vibro", vibro).apply()
            Toast.makeText(this, if (vibro) R.string.planets_vibro_on else R.string.race_vibro_off, Toast.LENGTH_SHORT).show()
            show()
        }
        sm = getSystemService(SENSOR_SERVICE) as SensorManager
        sensor = sm?.getDefaultSensor(Sensor.TYPE_GRAVITY)
        if (sensor == null) {
            sensor = sm?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
            raw = true
        }
        rotation = displayRotation()
        if (sensor == null) Toast.makeText(this, R.string.planets_no_sensor, Toast.LENGTH_LONG).show()
    }

    override fun onResume() {
        super.onResume()
        Live.listen(render)
        level = 0f                                      // straight: the long edge level
        haveG = false
        tilt[0] = 0f; tilt[1] = 0f
        az = midWay()
        sensor?.let { sm?.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME) }
        lastHp = -1
        show()
        immersive()
        handler.post(ticker)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) immersive()
    }

    /** The whole screen is the remote: Android's buttons and status bar hidden (a swipe from the edge shows them). */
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
        queued = false
        knob.queued = false
        zero()
        MicService.current?.planetsTank(null, null, null)   // let go of the cannon
        sentJ = null; sentTilt = null; sentCharge = null
        super.onPause()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        rotation = displayRotation()               // turned the other way round: still sideways
    }

    @Suppress("DEPRECATION")
    private fun displayRotation(): Int =
        if (Build.VERSION.SDK_INT >= 30) display?.rotation ?: Surface.ROTATION_90 else windowManager.defaultDisplay.rotation

    // --- driving and aiming ------------------------------------------------------------------------------------------

    /** The phone held level aims this way: from its planet's centre to the field's middle (as the page has it). */
    private fun midWay(): Float {
        val m = Live.planetsMap ?: return 0f
        val p = m.planets.firstOrNull { it[3].toInt() == Live.slot }
        if (p != null) return atan2(0.5f - p[1], m.a / 2f - p[0])
        val t = m.tanks.firstOrNull { it[0].toInt() == Live.slot } ?: return 0f
        return atan2(0.5f - t[2], m.a / 2f - t[1])
    }

    /** Which way the mark lies: the roll from level turns it from the middle's way, clockwise for the right edge down. */
    private fun aimAz(): Float =
        midWay() + Math.toRadians((STEER * tilt[0]).coerceIn(-STEER_MAX, STEER_MAX).toDouble()).toFloat()

    /** The phone's roll: its right edge down, degrees (the long edge's slope — however far the top leans away). */
    private fun rollNow(): Float {
        val n = sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]).coerceAtLeast(0.01f)
        return Math.toDegrees(asin((-g[0] / n).coerceIn(-1f, 1f).toDouble())).toFloat()
    }

    override fun onSensorChanged(e: SensorEvent) {
        // the sensor's axes are the phone's own; turned into the screen's (x right, y up) for how it is held now
        val (x, y) = when (rotation) {
            Surface.ROTATION_90 -> -e.values[1] to e.values[0]
            Surface.ROTATION_180 -> -e.values[0] to -e.values[1]
            Surface.ROTATION_270 -> e.values[1] to -e.values[0]
            else -> e.values[0] to e.values[1]
        }
        val z = e.values[2]
        if (raw && haveG) {
            g[0] += (x - g[0]) * 0.2f; g[1] += (y - g[1]) * 0.2f; g[2] += (z - g[2]) * 0.2f
        } else {
            g[0] = x; g[1] = y; g[2] = z
        }
        val r = rollNow()
        roll = if (haveG) roll + (r - roll) * SMOOTH else r
        haveG = true
        tilt[0] = roll - level
        tilt[1] = 0f
        az = aimAz()
        send(false)
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    private fun canShoot(): Boolean {
        val me = Live.planetsMe ?: return false
        return Live.connected && me.alive && (Live.planetsPhase == "lobby" || Live.planetsPhase == "run")
    }

    /** Asteroids left this round; -1: as many as wanted (the warm-up). */
    private fun rocksLeft(): Int = if (Live.planetsPhase == "lobby") -1 else Live.planetsMe?.rocks ?: 0

    private fun reloadLeft(): Float {
        val me = Live.planetsMe ?: return 0f
        return (me.reload - (SystemClock.uptimeMillis() - Live.planetsAt) / 1000f).coerceAtLeast(0f)
    }

    /** The knob back to nothing: every shot is turned up from zero. */
    private fun zero() {
        power = 0f
        knob.power = 0f
        step = 0
    }

    /** The knob turned: the mark nearer or farther; a click a per cent, a knock at either end. */
    private fun turned(p: Float) {
        power = p.coerceIn(0f, 1f)
        knob.power = power
        val k = Math.round(power * 100)
        if (k != step) {
            step = k
            if (k == 0 || k == 100) buzz(longArrayOf(0, 22), 255) else buzz(longArrayOf(0, 4), 50 + k)
        }
        send(false)
    }

    /** The finger left the knob: the shot (as soon as the reload allows), unless it slid off first. */
    private fun letGo(shoot: Boolean) {
        if (shoot && aiming && canShoot()) {    // (no tilt sensor: no aim, no shot)
            if (reloadLeft() > 0.12f) {
                queued = true
                knob.queued = true
            } else {
                shoot()
            }
        } else {
            zero()
        }
        send(true)
        show()
    }

    private fun shoot() {
        queued = false
        knob.queued = false
        MicService.current?.planetsFire(tilt.copyOf(), power, rock)
        buzz(longArrayOf(0, 70), 255)
        rock = false                              // an asteroid is a one-off: back to the shells
        zero()
        send(true)
        show()
    }

    /** Every frame: a shot let go during the reload goes now if it can; the little screen follows; the cannon is told. */
    private fun tick() {
        if (queued) {
            if (!aiming || !canShoot()) { queued = false; knob.queued = false; zero() }
            else if (reloadLeft() <= 0.05f) shoot()
        }
        knob.reload = if (aiming) reloadLeft() else 0f
        if (aiming) {
            az = aimAz()                          // (the map may have come after the last reading)
            map.aimAz = az
            map.reach = if (knob.held && !knob.off) AIM_MIN + power * (map.diagonal() - AIM_MIN) else 0f
            map.rock = rock
            map.path = if (knob.held) Live.planetsMe?.aim?.path else null
            map.update()
        }
        send(false)
    }

    private fun send(now: Boolean) {
        val s = MicService.current ?: return
        val t = SystemClock.uptimeMillis()
        val j = if (joy.held) floatArrayOf(joy.jx, joy.jy) else null     // driving and aiming at once
        val tl = if (aiming) tilt.copyOf() else null
        val ch = if (aiming) power else null
        val changed = (j == null) != (sentJ == null) || (tl == null) != (sentTilt == null) || (ch == null) != (sentCharge == null)
            || rock != sentRock
            || (j != null && (abs(j[0] - sentJ!![0]) > 0.02f || abs(j[1] - sentJ!![1]) > 0.02f))
            || (tl != null && (abs(tl[0] - sentTilt!![0]) > 0.2f || abs(tl[1] - sentTilt!![1]) > 0.2f))
            || (ch != null && abs(ch - sentCharge!!) > 0.01f)
        val active = j != null || tl != null
        if (now || (changed && t - sentAt >= SEND_MS) || (active && t - sentAt >= KEEP_MS)) {
            s.planetsTank(j, tl, ch, rock)
            sentJ = j; sentTilt = tl; sentCharge = ch; sentRock = rock
            sentAt = t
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
        if (!Live.running || Live.planetsPhase == "off") {    // the planets page closed on the karaoke screen
            finish()
            return
        }
        val me = Live.planetsMe
        val phase = Live.planetsPhase
        if (me != null) {                                    // hit: the phone feels it
            if (Live.planetsRound != lastRound) { lastHp = -1; lastAlive = true; lastRound = Live.planetsRound }
            if (lastHp >= 0 && me.hp < lastHp) buzz(if (!me.alive && lastAlive) longArrayOf(0, 300, 120, 450) else longArrayOf(0, 160), 255)
            lastHp = me.hp
            lastAlive = me.alive
        }
        map.map = Live.planetsMap
        map.mySlot = Live.slot
        map.aiming = aiming
        if (!aiming) map.path = null
        map.update()
        joy.color = Live.color
        knob.color = Live.color
        knob.ready = canShoot() && aiming
        val rocksLeft = rocksLeft()
        if (rock && rocksLeft == 0) rock = false
        rockBtn.text = if (rocksLeft >= 0) getString(R.string.planets_rock_n, rocksLeft) else getString(R.string.planets_rock)
        rockBtn.alpha = if (rocksLeft == 0) 0.45f else 1f
        rockBtn.contentDescription = if (rocksLeft >= 0) getString(R.string.planets_rocks_left, rocksLeft) else null
        val lit = ColorStateList.valueOf(Live.color)
        val dim = ColorStateList.valueOf(0xFF3A3F55.toInt())
        shellBtn.backgroundTintList = if (rock) dim else lit
        rockBtn.backgroundTintList = if (rock) lit else dim
        shellBtn.setTextColor(if (rock) 0xFFFFFFFF.toInt() else 0xFF12141C.toInt())
        rockBtn.setTextColor(if (rock) 0xFF12141C.toInt() else 0xFFFFFFFF.toInt())
        knob.sub = getString(if (rock) R.string.planets_rock else R.string.planets_shell)
        status.text = when {
            !Live.connected -> getString(R.string.race_no_link)
            me == null -> getString(R.string.planets_next_one)
            phase == "lobby" -> getString(R.string.planets_lobby)
            phase == "count" -> getString(R.string.planets_count)
            phase == "run" && !me.alive -> getString(R.string.planets_dead)
            phase == "run" -> getString(R.string.planets_round, Live.planetsRound, Live.planetsRounds, me.hp,
                clock(Live.planetsLeft), if (rocksLeft >= 0) rocksLeft else 0)
            phase == "break" -> getString(R.string.planets_break, me.wins)
            else -> getString(R.string.planets_done, me.place)
        }
        hint.text = getString(R.string.planets_hint_aim)
        start.visibility = if (phase == "lobby" || phase == "done") View.VISIBLE else View.GONE
        start.text = getString(if (phase == "done") R.string.race_again else R.string.race_start)
        vibroBtn.alpha = if (vibro) 1f else 0.35f
    }

    private fun clock(s: Int): String = if (s < 0) "—" else String.format("%d:%02d", s / 60, s % 60)
}
