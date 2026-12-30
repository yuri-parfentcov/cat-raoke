package karaoke.mic

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import kotlin.math.hypot
import kotlin.math.min

private fun View.dp(v: Float) = v * resources.displayMetrics.density

private fun withA(c: Int, a: Int) = (c and 0x00FFFFFF) or (a.coerceIn(0, 255) shl 24)

/**
 * The air hockey's round button: the puck seen from above. A finger on it tries to catch the puck (the screen takes
 * the press as a catch if the puck is at the paddle, or nearly); where the finger stays is the point of the puck the
 * strike goes into, as with a billiard cue — off the middle to a side it curves that way, above it hits harder, below
 * softer. Lifting the finger strikes. x right, y up, both -1…1 from the middle (outside the circle: on its edge).
 */
class GripView(c: Context, attrs: AttributeSet?) : View(c, attrs) {
    var color = 0xFFFF5C8A.toInt()
        set(v) { if (v != field) { field = v; invalidate() } }
    var ready = true                                   // in the game and still in it
        set(v) { if (v != field) { field = v; invalidate() } }
    var hold = -1f                                     // the puck on the paddle: the share of the time left to hold it
        set(v) { if (v != field) { field = v; invalidate() } }
    var labels = arrayOf("", "", "", "")               // above, below, left, right of the middle: harder, softer, curves
    var fx = 0f                                        // the finger's point
        private set
    var fy = 0f
        private set
    var held = false
        private set
    var onPress: (() -> Unit)? = null
    var onMove: (() -> Unit)? = null
    var onRelease: (() -> Unit)? = null

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER }
    private val box = RectF()

    private fun radius() = min(width, height) / 2f - dp(14f)

    private fun at(e: MotionEvent) {
        val r = radius()
        var dx = (e.x - width / 2f) / r
        var dy = -(e.y - height / 2f) / r
        val d = hypot(dx, dy)
        if (d > 1f) { dx /= d; dy /= d }
        fx = dx
        fy = dy
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                at(e)
                held = true
                parent?.requestDisallowInterceptTouchEvent(true)
                onPress?.invoke()
                invalidate()
            }
            MotionEvent.ACTION_MOVE -> if (held) { at(e); onMove?.invoke(); invalidate() }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (held) {
                held = false
                onRelease?.invoke()
                invalidate()
            }
        }
        return true
    }

    override fun onDraw(cv: Canvas) {
        val cx = width / 2f
        val cy = height / 2f
        val r = radius()
        val on = held && ready
        // the puck: dark, a rim in the player's colour, brighter while pressed
        fill.shader = RadialGradient(cx - r * 0.3f, cy - r * 0.35f, r * 1.4f,
            if (on) 0xFF4A5070.toInt() else 0xFF343A50.toInt(), 0xFF0E1018.toInt(), Shader.TileMode.CLAMP)
        cv.drawCircle(cx, cy, r, fill)
        fill.shader = null
        line.strokeWidth = dp(if (on) 7f else 5f)
        line.color = if (ready) withA(color, if (on) 0xFF else 0xCC) else 0xFF4A4F60.toInt()
        cv.drawCircle(cx, cy, r, line)
        // the cross: where the middle is, and what off the middle does
        line.strokeWidth = dp(1.5f)
        line.color = 0x33FFFFFF
        cv.drawLine(cx - r * 0.85f, cy, cx + r * 0.85f, cy, line)
        cv.drawLine(cx, cy - r * 0.85f, cx, cy + r * 0.85f, line)
        cv.drawCircle(cx, cy, r * 0.5f, line)
        text.textSize = dp(13f)
        text.color = 0x99FFFFFF.toInt()
        text.isFakeBoldText = false
        cv.drawText(labels[0], cx, cy - r * 0.62f, text)
        cv.drawText(labels[1], cx, cy + r * 0.62f + text.textSize * 0.7f, text)
        cv.drawText(labels[2], cx - r * 0.66f, cy - dp(6f), text)
        cv.drawText(labels[3], cx + r * 0.66f, cy - dp(6f), text)
        // how long the puck may still be held: an arc running out around the rim
        if (hold >= 0f) {
            box.set(cx - r - dp(9f), cy - r - dp(9f), cx + r + dp(9f), cy + r + dp(9f))
            line.strokeWidth = dp(6f)
            line.color = if (hold > 0.3f) 0xFF3CCF7A.toInt() else 0xFFFF5C5C.toInt()
            cv.drawArc(box, -90f, 360f * hold.coerceIn(0f, 1f), false, line)
        }
        // the finger's point (faint in the middle while not touched)
        val px = cx + fx * r * (if (held) 1f else 0f)
        val py = cy - fy * r * (if (held) 1f else 0f)
        fill.color = if (held) 0xFFFFFFFF.toInt() else 0x55FFFFFF
        cv.drawCircle(px, py, dp(if (held) 13f else 8f), fill)
        if (held) {
            line.strokeWidth = dp(3f)
            line.color = withA(color, 0xFF)
            cv.drawCircle(px, py, dp(19f), line)
        }
    }
}

/**
 * The air hockey's little map: the arena, the goals of those playing (in the page's order: left, right, bottom, top),
 * this player's own goal lit and its paddle where the tilt sends it, and under it the boost meter — how hard the screen
 * hears this phone's raspberry, gold while the puck is this player's (that is when it speeds up).
 */
class HockeyMapView(c: Context, attrs: AttributeSet?) : View(c, attrs) {
    companion object {
        private val ORDER = arrayOf("left", "right", "bottom", "top")
        private const val M = 0.06f
        private const val CORNER = 0.07f
        private const val PW = 0.16f
        private const val PT = 0.08f
        private const val PD = 0.034f
    }

    var a = 1.778f
    var goal = 0.3f                                    // a goal's width (the screen's setting)
    var n = 0
    var side: String? = null
    var color = 0xFFFF5C8A.toInt()
    var out = false                                    // out of lives: its goal boarded up
    var aim = 0f                                       // the tilt as the page reads it: -1…1 along the side
    var puff = 0f
    var own = false
    var puffLabel = "💨"

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.LEFT }
    private val box = RectF()
    private val path = Path()

    fun update() = invalidate()

    override fun onDraw(cv: Canvas) {
        val barH = dp(16f)
        val pad = dp(10f)
        val w = width - 2 * pad
        val h = height - 2 * pad - barH - dp(10f)
        if (w <= 0 || h <= 0) return
        val k = min(w / a, h)                          // pixels per field height
        val ox = pad + (w - a * k) / 2
        val oy = pad + (h - k) / 2
        fun px(x: Float) = ox + x * k
        fun py(y: Float) = oy + y * k
        val x0 = M; val y0 = M; val x1 = a - M; val y1 = 1 - M
        box.set(px(x0), py(y0), px(x1), py(y1))
        fill.color = 0xFF12355F.toInt()
        cv.drawRoundRect(box, dp(6f), dp(6f), fill)
        line.strokeWidth = dp(1f)
        line.color = 0x33A0C8FF
        cv.drawLine(px(a / 2), py(y0), px(a / 2), py(y1), line)
        cv.drawCircle(px(a / 2), py(0.5f), 0.14f * k, line)
        line.strokeWidth = dp(3f)
        line.color = 0xFFCFE3FF.toInt()
        cv.drawRoundRect(box, dp(6f), dp(6f), line)
        // the goals: the players' sides (in the page's order); this player's own lit
        val playing = ORDER.take(n.coerceIn(0, 4))
        for (s in playing) {
            val mine = s == side
            line.strokeWidth = dp(if (mine) 6f else 4f)
            line.color = when {
                mine && out -> 0xFF8C8C96.toInt()
                mine -> color
                else -> 0xFF0A1730.toInt()              // an opening in the wall: someone else's goal
            }
            when (s) {
                "left" -> cv.drawLine(px(x0), py(0.5f - goal / 2), px(x0), py(0.5f + goal / 2), line)
                "right" -> cv.drawLine(px(x1), py(0.5f - goal / 2), px(x1), py(0.5f + goal / 2), line)
                "top" -> cv.drawLine(px(a / 2 - goal / 2), py(y0), px(a / 2 + goal / 2), py(y0), line)
                "bottom" -> cv.drawLine(px(a / 2 - goal / 2), py(y1), px(a / 2 + goal / 2), py(y1), line)
            }
        }
        // this player's paddle, where the tilt sends it
        val s = side
        if (s != null && !out) {
            val len = if (s == "left" || s == "right") y1 - y0 else x1 - x0
            val lo = CORNER + PW / 2
            val hi = len - CORNER - PW / 2
            val u = (lo + hi) / 2 + aim.coerceIn(-1f, 1f) * (hi - lo) / 2
            val v0 = 0.012f
            // a side: its start, the way along it, the way into the arena
            val (ax, ay, ux, uy, nx, ny) = when (s) {
                "left" -> Six(x0, y0, 0f, 1f, 1f, 0f)
                "right" -> Six(x1, y0, 0f, 1f, -1f, 0f)
                "top" -> Six(x0, y0, 1f, 0f, 0f, 1f)
                else -> Six(x0, y1, 1f, 0f, 0f, -1f)
            }
            fun pt(du: Float, dv: Float) = floatArrayOf(px(ax + (u + du) * ux + dv * nx), py(ay + (u + du) * uy + dv * ny))
            val q = listOf(pt(-PW / 2, v0), pt(PW / 2, v0), pt(PT / 2, v0 + PD), pt(-PT / 2, v0 + PD))
            path.reset()
            path.moveTo(q[0][0], q[0][1])
            for (i in 1 until q.size) path.lineTo(q[i][0], q[i][1])
            path.close()
            fill.color = color
            cv.drawPath(path, fill)
        }
        // the boost meter
        val by = height - pad - barH
        text.textSize = barH * 0.9f
        text.color = 0xFFFFFFFF.toInt()
        val tw = text.measureText(puffLabel) + dp(8f)
        cv.drawText(puffLabel, pad, by + barH * 0.85f, text)
        box.set(pad + tw, by + barH * 0.2f, width - pad, by + barH * 0.8f)
        fill.color = 0x22FFFFFF
        cv.drawRoundRect(box, barH, barH, fill)
        if (puff > 0.01f) {
            box.right = box.left + (box.width()) * puff.coerceIn(0f, 1f)
            fill.color = if (own) 0xFFF5B942.toInt() else 0xFF7D8597.toInt()
            cv.drawRoundRect(box, barH, barH, fill)
        }
    }

    private data class Six(val a: Float, val b: Float, val c: Float, val d: Float, val e: Float, val f: Float)
}
