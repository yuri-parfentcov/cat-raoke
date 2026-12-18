package karaoke.mic

import android.app.Activity
import android.app.Dialog
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.Window
import android.widget.TextView

/**
 * The room's rating of the song that just ended, over whichever screen of the app is open (the main one, the
 * spectator's): while the vote is open a dialog with 5 stars (the phone that sang it sees it without stars), when it
 * ends the room's average for a few seconds. Closed by the person (back, a tap outside): not again for that vote.
 */
class VotePrompt(private val a: Activity) {

    companion object {
        private const val GRACE_MS = 3000L      // past the vote's end with no result (the connection lost): gone
        private const val RESULT_MS = 5000L     // the result shown this long
        private var dismissed: String? = null   // the vote the person closed (on any screen)
        private const val GOLD = 0xFFFFC23D.toInt()
        private const val GREY = 0xFF3A3F52.toInt()
    }

    private var dialog: Dialog? = null
    private var shownFor: String? = null        // the vote the dialog is for
    private var result = false                  // … and it shows the result now
    private lateinit var title: TextView
    private lateinit var song: TextView
    private lateinit var starsRow: View
    private lateinit var stars: List<TextView>
    private lateinit var avg: TextView
    private lateinit var note: TextView
    private val h = Handler(Looper.getMainLooper())
    private val tick = Runnable { update() }
    private val closer = Runnable { close() }

    /** From the screen's Live listener (and its onResume): open, refresh or end the dialog. */
    fun update() {
        h.removeCallbacks(tick)
        val now = SystemClock.uptimeMillis()
        val open = Live.voteId?.takeIf { Live.connected && now < Live.voteUntil + GRACE_MS }
        if (open != null) {
            if (open == dismissed) return close()
            if (dialog == null || shownFor != open || result) build(open)
            ask(now)
            h.postDelayed(tick, 500)                 // the seconds left
            return
        }
        if (dialog == null || result) return
        if (Live.voteResultId == shownFor) showResult() else close()
    }

    /** The screen goes away: the dialog with it (it comes back on resume while the vote is open). */
    fun pause() {
        h.removeCallbacksAndMessages(null)
        dialog?.setOnCancelListener(null)
        dialog?.dismiss()
        dialog = null
        shownFor = null
    }

    private fun close() {
        h.removeCallbacksAndMessages(null)
        dialog?.setOnCancelListener(null)
        dialog?.dismiss()
        dialog = null
        shownFor = null
        result = false
    }

    private fun build(id: String) {
        if (dialog == null) {
            val d = Dialog(a, android.R.style.Theme_Material_Dialog_NoActionBar)
            d.requestWindowFeature(Window.FEATURE_NO_TITLE)
            d.setContentView(R.layout.vote)
            d.window?.setBackgroundDrawableResource(android.R.color.transparent)   // the layout's own rounded card
            d.setCanceledOnTouchOutside(true)
            title = d.findViewById(R.id.vote_title)
            song = d.findViewById(R.id.vote_song)
            starsRow = d.findViewById(R.id.vote_stars)
            avg = d.findViewById(R.id.vote_avg)
            note = d.findViewById(R.id.vote_note)
            stars = listOf(R.id.vote_1, R.id.vote_2, R.id.vote_3, R.id.vote_4, R.id.vote_5).map { d.findViewById(it) }
            stars.forEachIndexed { i, v ->
                v.contentDescription = a.getString(R.string.vote_star, i + 1)
                v.setOnClickListener {
                    MicService.current?.vote(i + 1)
                    v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                    v.animate().cancel()
                    v.scaleX = 1.3f; v.scaleY = 1.3f
                    v.animate().scaleX(1f).scaleY(1f).setDuration(160).start()
                }
            }
            dialog = d
            if (!a.isFinishing) d.show()
        }
        h.removeCallbacks(closer)                       // a result on show: a new vote takes its place
        dialog?.setOnCancelListener { dismissed = shownFor; close() }
        shownFor = id
        result = false
    }

    private fun ask(now: Long) {
        val left = ((Live.voteUntil - now + 999) / 1000).coerceAtLeast(0)
        title.text = a.getString(if (Live.voteSang) R.string.vote_you_sang else R.string.vote_ask)
        song.text = if (Live.voteSingers.isEmpty()) Live.voteTitle else Live.voteTitle + " · " + Live.voteSingers
        song.visibility = if (song.text.isEmpty()) View.GONE else View.VISIBLE
        starsRow.visibility = if (Live.voteSang) View.GONE else View.VISIBLE
        stars.forEachIndexed { i, v -> v.setTextColor(if (i < Live.voteMine) GOLD else GREY) }
        avg.visibility = View.GONE
        note.text = when {
            Live.voteSang -> a.getString(R.string.vote_result_in, left)
            Live.voteMine > 0 -> a.getString(R.string.vote_thanks, left)
            else -> a.getString(R.string.vote_left, left)
        }
    }

    private fun showResult() {
        result = true
        title.text = a.getString(R.string.vote_result_title)
        starsRow.visibility = View.GONE
        val n = Live.voteN
        if (n > 0) {
            avg.visibility = View.VISIBLE
            avg.text = String.format(java.util.Locale.getDefault(), "★ %.1f", Live.voteAvg)
            note.text = a.resources.getQuantityString(R.plurals.votes, n, n)
        } else {
            avg.visibility = View.GONE
            note.text = a.getString(R.string.vote_none)
        }
        h.postDelayed(closer, RESULT_MS)
    }
}
