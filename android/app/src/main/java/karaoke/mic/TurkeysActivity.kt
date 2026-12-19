package karaoke.mic

import android.app.Activity
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.TextView
import kotlin.math.roundToInt

/**
 * The turkey race (the /turkeys page on the karaoke screen) is played by voice alone: the microphone keeps streaming
 * in MicService and the screen works the voice out. This screen only says which sound the flock needs now (big enough
 * to read while making it), how the screen heard the last syllable, and where the turkeys are. 🎚️ asks the screen to
 * learn this player's voice afresh (3.7): "bo-bo-bo" in one's usual voice, then "bo!" higher, as for a jump.
 */
class TurkeysActivity : Activity() {

    companion object {
        private const val GREY = 0xFF2A2F3D.toInt()
        private const val BROWN = 0xFF8A5A2B.toInt()
        private const val BLUE = 0xFF2F7FC1.toInt()
        private const val CYAN = 0xFF1C9CB8.toInt()
        private const val ORANGE = 0xFFC9721C.toInt()
        private const val GOLD = 0xFFB8901C.toInt()
        private const val GREEN = 0xFF2E9E5B.toInt()
    }

    private lateinit var status: TextView
    private lateinit var card: View
    private lateinit var icon: TextView
    private lateinit var say: TextView
    private lateinit var how: TextView
    private lateinit var zone: TextView
    private lateinit var flock: TextView
    private lateinit var strays: TextView
    private lateinit var home: TextView
    private lateinit var start: Button
    private lateinit var tune: Button
    private var shown: String? = null            // the hint on screen: a new one gives a little tap
    private val render: () -> Unit = { show() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.turkeys)
        Bars.fit(findViewById(R.id.tk_root))     // clear of the camera's cutout (the bars are hidden: Bars.hide)
        status = findViewById(R.id.tk_status)
        card = findViewById(R.id.tk_card)
        icon = findViewById(R.id.tk_icon)
        say = findViewById(R.id.tk_say)
        how = findViewById(R.id.tk_how)
        zone = findViewById(R.id.tk_zone)
        flock = findViewById(R.id.tk_flock)
        strays = findViewById(R.id.tk_strays)
        home = findViewById(R.id.tk_home)
        start = findViewById(R.id.tk_start)
        tune = findViewById(R.id.tk_tune)
        findViewById<View>(R.id.tk_close).setOnClickListener { finish() }
        start.setOnClickListener { MicService.current?.turkeysStart() }
        tune.setOnClickListener { MicService.current?.turkeysTune() }   // the voice misheard: learn it afresh
    }

    override fun onResume() {
        super.onResume()
        Live.listen(render)
        show()
        Bars.hide(this)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) Bars.hide(this)              // back after the shade, a swipe that showed the bars
    }

    override fun onPause() {
        Live.unlisten(render)
        super.onPause()
    }

    private class Hint(val key: String, val icon: String, val say: String, val how: String, val color: Int)

    private fun hint(): Hint {
        val phase = Live.turkeysPhase
        return when {
            !Live.connected -> Hint("link", "📡", getString(R.string.tk_say_wait), getString(R.string.race_no_link), GREY)
            !Live.turkeysIn -> Hint("next", "⏳", getString(R.string.tk_say_wait), getString(R.string.tk_how_next), GREY)
            // tuning the voice (the lobby, or the 🎚️ button in a race): one's note, then the jump
            Live.turkeysTune == "own" && phase != "done" ->
                Hint("tune_own", "🎚️", getString(R.string.tk_say_walk), getString(R.string.tk_how_tune_own), BROWN)
            Live.turkeysTune == "high" && phase != "done" ->
                Hint("tune_high", "⤴", getString(R.string.tk_say_tune_high), getString(R.string.tk_how_tune_high), CYAN)
            phase == "lobby" -> Hint("lobby", "🦃", getString(R.string.tk_say_walk),
                if (Live.turkeysNote < 0) getString(R.string.tk_how_learn)
                else if (Live.turkeysJump < 0) getString(R.string.tk_how_lobby, noteName(Live.turkeysNote))
                else getString(R.string.tk_how_tuned, noteName(Live.turkeysNote), noteName(Live.turkeysJump)), BROWN)
            phase == "count" -> Hint("count", "🦃", getString(R.string.tk_say_ready), getString(R.string.tk_how_ready), BROWN)
            Live.turkeysDone -> Hint("done", "🏁", getString(R.string.tk_say_done),
                getString(R.string.tk_how_done, Live.turkeysPlace, clock(Live.turkeysTime)), GREEN)
            phase == "done" -> Hint("over", "🏁", getString(R.string.tk_say_over), getString(R.string.tk_how_over), GREY)
            else -> when (Live.turkeysNeed) {
                "swim" -> Hint("swim", "🏊", getString(R.string.tk_say_swim), getString(R.string.tk_how_swim), BLUE)
                "jump" -> Hint("jump", "⤴", getString(R.string.tk_say_jump),
                    if (Live.turkeysJump < 0) getString(R.string.tk_how_jump)
                    else getString(R.string.tk_how_jump_from, noteName(Live.turkeysJump)), CYAN)
                "gather" -> Hint("gather", "📣", getString(R.string.tk_say_gather), getString(R.string.tk_how_gather), ORANGE)
                "keep" -> Hint("keep", "🌾", getString(R.string.tk_say_keep), getString(R.string.tk_how_keep), GOLD)
                else -> Hint("walk", "🚶", getString(R.string.tk_say_walk), getString(R.string.tk_how_walk), BROWN)
            }
        }
    }

    private fun noteName(midi: Float): String {
        val names = resources.getStringArray(R.array.note_names)
        return names[((midi.roundToInt() % 12) + 12) % 12]
    }

    private fun clock(s: Float): String {
        if (s < 0) return "—"
        val m = (s / 60).toInt()
        return "%d:%04.1f".format(m, s - m * 60)
    }

    private fun show() {
        if (!Live.running || Live.turkeysPhase == "off") {   // the turkey race page closed on the karaoke screen
            finish()
            return
        }
        val h = hint()
        icon.text = h.icon
        say.text = h.say
        how.text = h.how
        (card.background.mutate() as GradientDrawable).setColor(h.color)
        if (shown != null && shown != h.key && Live.turkeysPhase == "run") {
            card.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)   // a new sound is needed
        }
        shown = h.key

        val (zText, zColor) = when (Live.turkeysZone) {
            "own" -> getString(R.string.tk_zone_own) to 0xFF7BD389.toInt()
            "high" -> getString(R.string.tk_zone_high) to 0xFF4CC9F0.toInt()
            "low" -> getString(R.string.tk_zone_low) to 0xFFFFB74D.toInt()
            "odd" -> getString(R.string.tk_zone_odd) to 0xFFFF6B6B.toInt()
            else -> "—" to 0xFF5A5F70.toInt()                // nothing heard yet
        }
        zone.text = zText
        (zone.background.mutate() as GradientDrawable).setColor(zColor)

        val racing = Live.turkeysIn && Live.turkeysPhase != "lobby"
        flock.text = getString(R.string.tk_flock, if (racing) Live.turkeysFlock else 3)
        strays.text = getString(R.string.tk_strays, if (racing) Live.turkeysStrays else 0)
        home.text = getString(R.string.tk_home, if (racing) Live.turkeysHome else 0)
        strays.alpha = if (racing && Live.turkeysStrays > 0) 1f else 0.6f

        status.text = when {
            !Live.connected -> getString(R.string.race_no_link)
            !Live.turkeysIn -> getString(R.string.tk_status_next)
            Live.turkeysPhase == "lobby" -> getString(R.string.tk_status_lobby)
            Live.turkeysPhase == "count" -> getString(R.string.tk_status_count)
            Live.turkeysDone -> getString(R.string.tk_status_done, Live.turkeysPlace)
            Live.turkeysPhase == "run" -> getString(R.string.tk_status_run, Live.turkeysPlace, maxOf(Live.turkeysN, 1))
            else -> getString(R.string.tk_status_over)
        }
        status.setTextColor(Live.color)
        start.visibility = if (Live.turkeysPhase == "lobby" || Live.turkeysPhase == "done") View.VISIBLE else View.GONE
        start.setText(if (Live.turkeysPhase == "done") R.string.race_again else R.string.race_start)
        tune.visibility = if (Live.turkeysIn) View.VISIBLE else View.GONE
    }
}
