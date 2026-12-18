package karaoke.mic

import android.content.Context
import android.graphics.Canvas
import android.graphics.DashPathEffect
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin
import kotlin.random.Random

private fun View.dp(v: Float) = v * resources.displayMetrics.density

private fun withAlpha(c: Int, a: Int) = (c and 0x00FFFFFF) or (a.coerceIn(0, 255) shl 24)

/** The planets: the thumb stick that drives the cannon over its planet. x right, y up, both -1…1; 0, 0 when let go. */
class JoystickView(c: Context, attrs: AttributeSet?) : View(c, attrs) {
    var color = 0xFFFFFFFF.toInt()
        set(v) { field = v; invalidate() }
    var jx = 0f
        private set
    var jy = 0f
        private set
    var held = false
        private set
    var onMove: (() -> Unit)? = null

    private val base = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val knob = Paint(Paint.ANTI_ALIAS_FLAG)
    private val mark = Paint(Paint.ANTI_ALIAS_FLAG)

    private fun radius() = min(width, height) / 2f - dp(6f)

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_MOVE -> {
                val r = radius()
                var x = (e.x - width / 2f) / r
                var y = -(e.y - height / 2f) / r
                val m = hypot(x, y)
                if (m > 1f) { x /= m; y /= m }
                jx = x; jy = y; held = true
                parent?.requestDisallowInterceptTouchEvent(true)
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { jx = 0f; jy = 0f; held = false }
            else -> return true
        }
        onMove?.invoke()
        invalidate()
        return true
    }

    override fun onDraw(cv: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = radius()
        base.color = 0x22FFFFFF
        cv.drawCircle(cx, cy, r, base)
        ring.color = if (held) withAlpha(color, 0xAA) else 0x55FFFFFF
        ring.strokeWidth = dp(2f)
        cv.drawCircle(cx, cy, r, ring)
        mark.color = 0x55FFFFFF
        for (k in 0 until 4) {                     // four little arrows: where it can go
            val a = k * Math.PI / 2
            val tx = cx + (cos(a) * r * 0.8).toFloat()
            val ty = cy - (sin(a) * r * 0.8).toFloat()
            val s = r * 0.08f
            val p = Path()
            p.moveTo(tx + (cos(a) * s * 1.4).toFloat(), ty - (sin(a) * s * 1.4).toFloat())
            p.lineTo(tx + (cos(a + 2.2) * s).toFloat(), ty - (sin(a + 2.2) * s).toFloat())
            p.lineTo(tx + (cos(a - 2.2) * s).toFloat(), ty - (sin(a - 2.2) * s).toFloat())
            p.close()
            cv.drawPath(p, mark)
        }
        knob.color = withAlpha(color, if (held) 0xEE else 0xAA)
        cv.drawCircle(cx + jx * r * 0.62f, cy - jy * r * 0.62f, r * 0.36f, knob)
    }
}

/**
 * The planets: the Fire knob — the power control and the trigger at once, like a volume knob. Put a finger on it and
 * turn: clockwise stronger, back weaker (nothing to full over 270°, stops at both ends); lift the finger — the shot.
 * Slid far off the knob, the finger lets go without a shot. No numbers on it: the power is judged by eye and feel.
 */
class KnobView(c: Context, attrs: AttributeSet?) : View(c, attrs) {
    companion object {
        const val SWEEP_DEG = 270f
        private const val SWEEP = (SWEEP_DEG * Math.PI / 180).toFloat()
    }

    var color = 0xFFFF5C8A.toInt()
        set(v) { field = v; invalidate() }
    var power = 0.5f
        set(v) { field = v.coerceIn(0f, 1f); invalidate() }
    var held = false
        private set
    var off = false                                // the finger slid off: letting go now does not shoot
        private set
    var reload = 0f                                // seconds left
        set(v) { if (v != field) { field = v; invalidate() } }
    var queued = false                             // let go while reloading: it shoots as soon as it can
        set(v) { if (v != field) { field = v; invalidate() } }
    var ready = true                               // a live cannon in a battle (or the warm-up)
        set(v) { if (v != field) { field = v; invalidate() } }
    var label = "FIRE"
    var sub = ""                                   // under the label: what flies (a shell, an asteroid)
        set(v) { if (v != field) { field = v; invalidate() } }
    var onGrab: (() -> Unit)? = null
    var onTurn: (() -> Unit)? = null
    var onLetGo: ((shoot: Boolean) -> Unit)? = null

    private var lastAng = Float.NaN
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val arc = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val tick = Paint(Paint.ANTI_ALIAS_FLAG).apply { strokeCap = Paint.Cap.ROUND }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER; isFakeBoldText = true }
    private val box = RectF()

    private fun radius() = min(width, height) / 2f - dp(12f)

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val r = radius()
        val dx = e.x - width / 2f
        val dy = e.y - height / 2f
        val d = hypot(dx, dy)
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (!ready) return true
                held = true
                off = false
                lastAng = if (d > r * 0.25f) atan2(dy, dx) else Float.NaN
                parent?.requestDisallowInterceptTouchEvent(true)
                onGrab?.invoke()
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> {
                if (!held) return true
                val wasOff = off
                off = d > r * 1.9f
                if (off || d < r * 0.25f) {
                    lastAng = Float.NaN                // near the middle the angle jumps about; off the knob it is not turned
                } else {
                    val a = atan2(dy, dx)
                    if (!lastAng.isNaN()) {
                        var da = a - lastAng
                        if (da > Math.PI) da -= (2 * Math.PI).toFloat()
                        if (da < -Math.PI) da += (2 * Math.PI).toFloat()
                        power += da / SWEEP            // the screen's y runs down: clockwise is a growing angle
                    }
                    lastAng = a
                }
                if (off != wasOff) invalidate()
                onTurn?.invoke()
            }
            MotionEvent.ACTION_UP -> if (held) { held = false; invalidate(); onLetGo?.invoke(!off) }
            MotionEvent.ACTION_CANCEL -> if (held) { held = false; invalidate(); onLetGo?.invoke(false) }
        }
        return true
    }

    override fun onDraw(cv: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = radius()
        val live = ready && reload <= 0f
        // the scale around it: 270° from the bottom left, filled up to the power
        box.set(cx - r - dp(7f), cy - r - dp(7f), cx + r + dp(7f), cy + r + dp(7f))
        arc.strokeWidth = dp(6f)
        arc.color = 0x33FFFFFF
        cv.drawArc(box, 135f, SWEEP_DEG, false, arc)
        arc.color = if (power > 0.85f) 0xFFFFE066.toInt() else withAlpha(color, if (ready) 0xFF else 0x77)
        if (power > 0.002f) cv.drawArc(box, 135f, SWEEP_DEG * power, false, arc)
        // the knob: turned with the power, ribbed at its edge
        fill.shader = RadialGradient(cx - r * 0.3f, cy - r * 0.35f, r * 1.4f,
            if (held) 0xFF4A5070.toInt() else 0xFF3A3F55.toInt(), 0xFF12141C.toInt(), Shader.TileMode.CLAMP)
        cv.drawCircle(cx, cy, r, fill)
        fill.shader = null
        if (held && !off) {
            arc.color = withAlpha(color, 0xAA)
            arc.strokeWidth = dp(3f)
            cv.drawCircle(cx, cy, r - dp(1.5f), arc)
        }
        val turn = Math.toRadians((135f + SWEEP_DEG * power).toDouble())
        tick.color = 0x30FFFFFF
        tick.strokeWidth = dp(2f)
        for (k in 0 until 36) {
            val a = turn + k * Math.PI / 18
            val c0 = cos(a).toFloat()
            val s0 = sin(a).toFloat()
            cv.drawLine(cx + c0 * r * 0.86f, cy + s0 * r * 0.86f, cx + c0 * r * 0.96f, cy + s0 * r * 0.96f, tick)
        }
        fill.color = withAlpha(color, if (live) 0xFF else 0x88)          // the pointer
        cv.drawCircle(cx + cos(turn).toFloat() * r * 0.7f, cy + sin(turn).toFloat() * r * 0.7f, r * 0.09f, fill)
        // in the middle what letting go does (no numbers: the power is judged by eye and feel)
        text.color = if (live) 0xFFFFFFFF.toInt() else 0x99FFFFFF.toInt()
        val mid = when {
            held && off -> "✕"
            queued -> "⏳"
            reload > 0f && ready -> "⏳ " + String.format("%.1f", reload)
            else -> label
        }
        text.textSize = r * (if (mid == label) 0.26f else 0.34f)
        cv.drawText(mid, cx, cy + r * 0.1f, text)
        if (sub.isNotEmpty() && !held) {
            text.textSize = r * 0.14f
            text.color = 0x99FFFFFF.toInt()
            cv.drawText(sub, cx, cy + r * 0.42f, text)
        }
    }
}

/**
 * The planets: the battlefield in small — the planets in the corners, the cannons, the asteroids; this cannon's aim: an
 * arrow which way (the phone turned like a wheel), while Fire is held the mark the shot comes down on, and the shot's path the screen works out (with
 * the asteroids' pull, which may take it off the mark). It shows more than the TV:
 * all the space a shell may fly through before it is lost (the page's lost(): [MARGIN] beyond every edge), so a path
 * that leaves the TV is still seen; what lies past the TV's edges is shaded, the TV's frame drawn.
 */
class PlanetsMapView(c: Context, attrs: AttributeSet?) : View(c, attrs) {
    var map: PlanetsMap? = null
    var mySlot = 0
    var aiming = false
    var aimAz = 0f          // which way: radians, on the screen (y down)
    var reach = 0f          // how far the mark is, in the field's heights (0: no mark — Fire is not held)
    var rock = false        // the shot is an asteroid: it stops over the mark
    var path: FloatArray? = null
    fun update() = invalidate()
    /** The knob's full turn: the field's corner to corner (as the page's reach()). */
    fun diagonal(): Float = map?.let { hypot(it.a, 1f) } ?: 2f

    private val looks = intArrayOf(0xFFB5573A.toInt(), 0xFF3A78B8.toInt(), 0xFF9DB4C8.toInt(), 0xFFC9A06A.toInt())
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val stars = FloatArray(140).also { a -> val r = Random(7); for (i in a.indices) a[i] = r.nextFloat() }
    private val frame = RectF()     // the TV's screen
    private val outer = RectF()     // all that is drawn: the screen and the space around it
    private val clip = Path()

    companion object {
        const val MARGIN = 0.6f     // as the page's lost(): past this a shell is gone
    }

    override fun onDraw(cv: Canvas) {
        val m = map ?: return
        val pad = dp(4f)
        val ww = m.a + 2 * MARGIN
        val wh = 1f + 2 * MARGIN
        val s = min((width - 2 * pad) / ww, (height - 2 * pad) / wh)   // pixels per the field's height
        val ox = (width - ww * s) / 2f + MARGIN * s                    // where the screen's corner (0, 0) is
        val oy = (height - wh * s) / 2f + MARGIN * s
        frame.set(ox, oy, ox + m.a * s, oy + s)
        outer.set(ox - MARGIN * s, oy - MARGIN * s, ox + (m.a + MARGIN) * s, oy + (1f + MARGIN) * s)
        cv.save()
        clip.reset()
        clip.addRoundRect(outer, dp(10f), dp(10f), Path.Direction.CW)
        cv.clipPath(clip)
        p.shader = LinearGradient(0f, outer.top, 0f, outer.bottom, 0xFF101640.toInt(), 0xFF05060F.toInt(), Shader.TileMode.CLAMP)
        cv.drawRect(outer, p)
        p.shader = null
        p.color = 0x88DDE4FF.toInt()
        for (i in 0 until stars.size / 2) cv.drawCircle(outer.left + stars[i * 2] * outer.width(),
            outer.top + stars[i * 2 + 1] * outer.height(), dp(0.7f), p)
        for (pl in m.planets) {                                       // the planets, a quarter each in its corner
            val cx = ox + pl[0] * s
            val cy = oy + pl[1] * s
            val r = pl[2] * s
            val slot = pl[3].toInt()
            if (slot > 0) {
                p.shader = RadialGradient(cx, cy, r * 1.18f, intArrayOf(withAlpha(Planets.color(slot), 0x99), 0),
                    floatArrayOf(0.84f, 1f), Shader.TileMode.CLAMP)
                cv.drawCircle(cx, cy, r * 1.18f, p)
            }
            val base = looks[pl[4].toInt().mod(looks.size)]
            p.shader = RadialGradient(cx, cy, r, intArrayOf(lighter(base), base, darker(base)),
                floatArrayOf(0f, 0.7f, 1f), Shader.TileMode.CLAMP)
            cv.drawCircle(cx, cy, r, p)
            p.shader = null
        }
        p.color = 0x99000000.toInt()                                  // past the TV's edges: shaded
        cv.drawRect(outer.left, outer.top, outer.right, frame.top, p)
        cv.drawRect(outer.left, frame.bottom, outer.right, outer.bottom, p)
        cv.drawRect(outer.left, frame.top, frame.left, frame.bottom, p)
        cv.drawRect(frame.right, frame.top, outer.right, frame.bottom, p)
        line.color = 0x66FFFFFF
        line.strokeWidth = dp(1.5f)
        cv.drawRect(frame, line)
        val me = m.tanks.firstOrNull { it[0].toInt() == mySlot }
        val pth = path
        if (aiming && pth != null && pth.size >= 4) {                 // where the shell goes, as the screen works it out
            line.color = 0xDDFFFFFF.toInt()
            line.strokeWidth = dp(2f)
            line.pathEffect = DashPathEffect(floatArrayOf(dp(5f), dp(4f)), 0f)
            val pp = Path()
            pp.moveTo(ox + pth[0] * s, oy + pth[1] * s)
            var i = 2
            while (i + 1 < pth.size) { pp.lineTo(ox + pth[i] * s, oy + pth[i + 1] * s); i += 2 }
            cv.drawPath(pp, line)
            line.pathEffect = null
            p.color = 0xFFFFFFFF.toInt()
            cv.drawCircle(ox + pth[pth.size - 2] * s, oy + pth[pth.size - 1] * s, dp(3.5f), p)
        }
        for (rk in m.rocks) {
            p.color = 0xFFB9AE9A.toInt()
            cv.drawCircle(ox + rk[0] * s, oy + rk[1] * s, maxOf(rk[2] * s, dp(3f)), p)
        }
        for (t in m.tanks) {
            val x = ox + t[1] * s
            val y = oy + t[2] * s
            val slot = t[0].toInt()
            if (t[3] <= 0f) {                                         // knocked out: a cross
                line.color = 0xAAFFFFFF.toInt()
                line.strokeWidth = dp(2f)
                val k = dp(4f)
                cv.drawLine(x - k, y - k, x + k, y + k, line)
                cv.drawLine(x - k, y + k, x + k, y - k, line)
                continue
            }
            if (slot == mySlot) {
                line.color = 0xFFFFFFFF.toInt()
                line.strokeWidth = dp(2f)
                cv.drawCircle(x, y, dp(9f), line)
            }
            p.color = Planets.color(slot)
            cv.drawCircle(x, y, dp(5.5f), p)
        }
        if (aiming && me != null) {
            val x = ox + me[1] * s
            val y = oy + me[2] * s
            val c = cos(aimAz)
            val sn = sin(aimAz)
            if (reach > 0f) {                                         // the mark: a thin line to it, a sight on it
                val mx = x + c * reach * s
                val my = y + sn * reach * s
                line.color = 0x88FFFFFF.toInt()
                line.strokeWidth = dp(1.5f)
                line.pathEffect = DashPathEffect(floatArrayOf(dp(2f), dp(4f)), 0f)
                cv.drawLine(x, y, mx, my, line)
                line.pathEffect = null
                val r = dp(11f)
                if (rock) {                                           // an asteroid: hangs here
                    p.color = 0x66B9AE9A
                    cv.drawCircle(mx, my, r * 0.8f, p)
                }
                line.color = 0xFF000000.toInt()
                line.strokeWidth = dp(4.5f)
                cv.drawCircle(mx, my, r, line)
                line.color = 0xFFFFFFFF.toInt()
                line.strokeWidth = dp(2.2f)
                cv.drawCircle(mx, my, r, line)
                for (k in 0 until 4) {                                // four ticks into the ring
                    val a = k * Math.PI / 2
                    val ca = cos(a).toFloat()
                    val sa = sin(a).toFloat()
                    cv.drawLine(mx + ca * r * 0.45f, my + sa * r * 0.45f, mx + ca * r * 1.45f, my + sa * r * 1.45f, line)
                }
            }
            val len = s * 0.1f                                        // the arrow: which way
            val ex = x + c * len
            val ey = y + sn * len
            line.color = 0xFFFFFFFF.toInt()
            line.strokeWidth = dp(3f)
            cv.drawLine(x, y, ex, ey, line)
            val h = dp(7f)
            val head = Path()
            head.moveTo(ex + c * h, ey + sn * h)
            head.lineTo(ex + cos(aimAz + 2.4f) * h, ey + sin(aimAz + 2.4f) * h)
            head.lineTo(ex + cos(aimAz - 2.4f) * h, ey + sin(aimAz - 2.4f) * h)
            head.close()
            p.color = 0xFFFFFFFF.toInt()
            cv.drawPath(head, p)
        }
        cv.restore()
        line.color = 0x33FFFFFF
        line.strokeWidth = dp(1f)
        cv.drawRoundRect(outer, dp(10f), dp(10f), line)
    }

    private fun scale(c: Int, k: Float): Int {
        val r = (((c shr 16) and 0xFF) * k).toInt().coerceIn(0, 255)
        val g = (((c shr 8) and 0xFF) * k).toInt().coerceIn(0, 255)
        val b = ((c and 0xFF) * k).toInt().coerceIn(0, 255)
        return (0xFF shl 24) or (r shl 16) or (g shl 8) or b
    }
    private fun lighter(c: Int) = scale(c, 1.3f)
    private fun darker(c: Int) = scale(c, 0.45f)
}
