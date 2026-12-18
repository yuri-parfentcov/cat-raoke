package karaoke.mic

import android.content.Context
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.util.AttributeSet
import android.view.View
import kotlin.math.min

/**
 * The hunt's magazine: a cartridge for each round it holds — brass and copper while loaded, an empty slot once fired.
 * A reload pops them in one after another.
 */
class AmmoView @JvmOverloads constructor(c: Context, a: AttributeSet? = null) : View(c, a) {

    var max = 3
        set(v) { if (field != v) { field = v.coerceIn(1, 8); invalidate() } }
    var count = 0
        set(v) { if (field != v) { field = v; invalidate() } }

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val box = RectF()
    private val tip = Path()
    private var popAt = 0L

    /** The magazine was just filled: each cartridge drops in, left to right. */
    fun pop() {
        popAt = System.currentTimeMillis()
        invalidate()
    }

    override fun onDraw(c: Canvas) {
        val n = max
        val gap = width * 0.06f
        val w = min((width - gap * (n - 1)) / n, height * 0.36f)
        val h = height.toFloat()
        val x0 = (width - (w * n + gap * (n - 1))) / 2
        val d = density()
        val now = System.currentTimeMillis()
        var animating = false
        for (i in 0 until n) {
            val x = x0 + i * (w + gap)
            val loaded = i < count
            // the pop: a cartridge falls in from above, 70 ms after the one before it
            val t = ((now - popAt - i * 70L) / 160f).coerceIn(0f, 1f)
            if (loaded && t < 1f) animating = true
            val dy = if (loaded) (1 - t) * (1 - t) * -h * 0.35f else 0f
            c.save()
            c.translate(0f, dy)
            val neck = h * 0.36f                   // where the bullet meets the case
            if (loaded) {
                // the bullet: copper, rounded to a point
                tip.reset()
                tip.moveTo(x + w * 0.12f, neck)
                tip.cubicTo(x + w * 0.12f, h * 0.10f, x + w * 0.35f, 0f, x + w / 2, 0f)
                tip.cubicTo(x + w * 0.65f, 0f, x + w * 0.88f, h * 0.10f, x + w * 0.88f, neck)
                tip.close()
                fill.shader = LinearGradient(x, 0f, x + w, 0f, 0xFFE2955A.toInt(), 0xFF9C4E22.toInt(), Shader.TileMode.CLAMP)
                c.drawPath(tip, fill)
                // the case: brass, with a rim at the bottom
                fill.shader = LinearGradient(x, 0f, x + w, 0f,
                    intArrayOf(0xFFB8860B.toInt(), 0xFFFFE08A.toInt(), 0xFFC9971C.toInt(), 0xFF8A6508.toInt()),
                    floatArrayOf(0f, 0.35f, 0.65f, 1f), Shader.TileMode.CLAMP)
                box.set(x, neck, x + w, h - h * 0.08f)
                c.drawRoundRect(box, 3 * d, 3 * d, fill)
                box.set(x - w * 0.05f, h - h * 0.1f, x + w * 1.05f, h)
                c.drawRoundRect(box, 2 * d, 2 * d, fill)
                fill.shader = null
            } else {
                // an empty slot: the cartridge's outline
                fill.shader = null
                fill.color = 0x55000000
                box.set(x, h * 0.06f, x + w, h)
                c.drawRoundRect(box, w * 0.45f, w * 0.45f, fill)
                line.color = 0xFF5E3B1C.toInt()
                line.strokeWidth = 2 * d
                c.drawRoundRect(box, w * 0.45f, w * 0.45f, line)
            }
            c.restore()
        }
        if (animating) postInvalidateOnAnimation()
    }

    private fun density() = resources.displayMetrics.density
}
