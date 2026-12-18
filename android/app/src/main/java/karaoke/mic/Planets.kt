package karaoke.mic

import android.os.SystemClock
import org.json.JSONArray
import org.json.JSONObject

/**
 * The planets (the /planets page): the map as this phone's little screen draws it. Positions are in the field's
 * heights, as on the page: x 0..a (a = the field's width per its height), y 0..1 down.
 */
class PlanetsMap(
    val a: Float,
    val planets: List<FloatArray>,   // x, y (the centre, in a corner), radius, owner's slot (0: none), look 0..3
    val tanks: List<FloatArray>,     // slot (0: the practice target), x, y, hp
    val rocks: List<FloatArray>,     // x, y, radius
)

/** Where this cannon points as the page sees it (degrees: az on the screen, y down; el above the ground) and the path. */
class PlanetsAim(val az: Float, val el: Float, val power: Float, val path: FloatArray)   // path: x0, y0, x1, y1, …

/** This cannon's line. reload: seconds left when the message came (Live.planetsAt). */
class PlanetsMe(
    val hp: Int, val max: Int, val wins: Int, val rocks: Int, val reload: Float, val place: Int,
    val dmg: Int, val alive: Boolean, val aim: PlanetsAim?,
)

object Planets {
    /** The players' colours by slot, as the server gives them (karaoke/live/hub.py COLORS); 0 is the target. */
    private val COLORS = intArrayOf(0xFFFF5C8A.toInt(), 0xFF4CC9F0.toInt(), 0xFFFFD166.toInt(), 0xFF7BD389.toInt())
    fun color(slot: Int): Int = if (slot <= 0) 0xFFA0A6B4.toInt() else COLORS[(slot - 1) % COLORS.size]

    /** The page's state (protocol: karaoke/live/__init__.py) into Live. */
    fun read(m: JSONObject) {
        val phase = m.optString("phase", "off")
        if (phase == "off") {
            Live.planetsId = null
            Live.planetsPhase = "off"
            Live.planetsMe = null
            Live.planetsMap = null
            return
        }
        Live.planetsId = m.optString("id", "planets")
        Live.planetsPhase = phase
        Live.planetsRound = m.optInt("round", 0)
        Live.planetsRounds = m.optInt("rounds", 3)
        Live.planetsLeft = if (m.isNull("left")) -1 else m.optInt("left", -1)
        m.optJSONObject("map")?.let {
            Live.planetsMap = PlanetsMap(it.optDouble("a", 1.778).toFloat().coerceIn(0.5f, 4f),
                rows(it.optJSONArray("planets"), 5), rows(it.optJSONArray("tanks"), 4), rows(it.optJSONArray("rocks"), 3))
        }
        val me = if (m.isNull("me")) null else m.optJSONObject("me")
        Live.planetsMe = me?.let {
            val aim = if (it.isNull("aim")) null else it.optJSONObject("aim")?.let { a ->
                val p = rows(a.optJSONArray("path"), 2)
                val path = FloatArray(p.size * 2)
                p.forEachIndexed { i, xy -> path[i * 2] = xy[0]; path[i * 2 + 1] = xy[1] }
                PlanetsAim(a.optDouble("az", 0.0).toFloat(), a.optDouble("el", 90.0).toFloat(),
                    a.optDouble("power", 0.0).toFloat(), path)
            }
            PlanetsMe(it.optInt("hp", 0), it.optInt("max", 100).coerceAtLeast(1), it.optInt("wins", 0),
                it.optInt("rocks", 0), it.optDouble("reload", 0.0).toFloat(), it.optInt("place", 0),
                it.optInt("dmg", 0), it.optBoolean("alive", true), aim)
        }
        Live.planetsAt = SystemClock.uptimeMillis()
    }

    private fun rows(a: JSONArray?, n: Int): List<FloatArray> {
        if (a == null) return emptyList()
        val out = ArrayList<FloatArray>(a.length())
        for (i in 0 until a.length()) {
            val r = a.optJSONArray(i) ?: continue
            if (r.length() < n) continue
            out += FloatArray(n) { r.optDouble(it, 0.0).toFloat() }
        }
        return out
    }
}
