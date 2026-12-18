package karaoke.mic

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View
import kotlin.math.abs
import kotlin.math.min

/**
 * The race screen's steering wheel: a ring turned as far as the phone is tilted, the gas (how well the karaoke screen
 * hears the note from this phone) as an arc on it, and a needle under the note: how far off the voice is.
 */
class WheelView @JvmOverloads constructor(c: Context, a: AttributeSet? = null) : View(c, a) {

    var angle = 0f          // degrees, + = turned right
        set(v) { field = v; invalidate() }
    var gas = 0f            // 0..1
        set(v) { field = v; invalidate() }
    var cents = Live.NO_CENTS
        set(v) { field = v; invalidate() }
    var color = 0xFFFF4D8D.toInt()
        set(v) { field = v; invalidate() }

    private val ring = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val box = RectF()

    override fun onDraw(c: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        val r = min(w, h) * 0.46f
        val cx = w / 2
        val cy = h / 2
        val thick = r * 0.13f
        box.set(cx - r, cy - r, cx + r, cy + r)

        c.save()
        c.rotate(angle, cx, cy)
        ring.strokeWidth = thick
        ring.color = 0xFF2A2E3A.toInt()
        c.drawCircle(cx, cy, r, ring)
        // the gas: an arc growing both ways from the top of the wheel
        if (gas > 0.02f) {
            ring.color = color
            val sweep = 300f * gas.coerceIn(0f, 1f)
            c.drawArc(box, -90f - sweep / 2, sweep, false, ring)
        }
        // the top mark and the spokes
        fill.color = 0xFFE8EAF0.toInt()
        c.drawRect(cx - thick * 0.35f, cy - r - thick * 0.55f, cx + thick * 0.35f, cy - r + thick * 0.55f, fill)
        ring.color = 0x55E8EAF0
        ring.strokeWidth = thick * 0.45f
        c.drawLine(cx - r, cy, cx - r * 0.62f, cy, ring)
        c.drawLine(cx + r * 0.62f, cy, cx + r, cy, ring)
        c.drawLine(cx, cy + r * 0.62f, cx, cy + r, ring)
        c.restore()

        // how far off the note: a scale under the note's name, green in the middle
        val sw = r * 0.95f
        val sy = cy + r * 0.48f
        fill.color = 0xFF2A2E3A.toInt()
        c.drawRoundRect(cx - sw / 2, sy - 7f, cx + sw / 2, sy + 7f, 7f, 7f, fill)
        fill.color = 0x553CCF7A
        c.drawRoundRect(cx - sw * 0.15f, sy - 7f, cx + sw * 0.15f, sy + 7f, 7f, 7f, fill)
        if (cents != Live.NO_CENTS) {
            val x = cx + (cents.coerceIn(-100, 100) / 100f) * sw / 2
            fill.color = when {
                abs(cents) <= 30 -> 0xFF3CCF7A.toInt()
                abs(cents) <= 100 -> 0xFFF5B942.toInt()
                else -> 0xFFFF5C5C.toInt()
            }
            c.drawRoundRect(x - 5f, sy - 16f, x + 5f, sy + 16f, 5f, 5f, fill)
        }
    }
}
