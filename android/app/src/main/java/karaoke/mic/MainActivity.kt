package karaoke.mic

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.os.Looper
import android.os.Handler
import android.view.HapticFeedbackConstants
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast

/**
 * The main screen, three parts:
 *  - the connection: its light and state, the name and the karaoke's address (folded away while connected, "Изменить"
 *    opens them), connect / disconnect;
 *  - how this phone takes part: a microphone (sings) or a spectator (cheers, no microphone); while connected, what it
 *    does now — the microphone's number and level, the spectator's screen — and the reactions;
 *  - the games: a tile each, lit while its page is open on the karaoke screen. A game needs a player's place (one of
 *    the 4, like a microphone's): a spectator who taps one takes a free place for it — the phone joins as a microphone
 *    and opens the game — and goes back to the audience when the game closes on the screen.
 */
class MainActivity : Activity() {

    /** key: as MainActivity.PLAY names it; id: its page on the screen (null: closed); phase: as a player sees it
     *  ("off" until its state comes — its screen would close at once). */
    private class Game(val key: String, val tile: View, val state: TextView, val color: Int, val id: () -> String?,
                       val phase: () -> String, val screen: Class<*>)

    private lateinit var name: EditText
    private lateinit var server: EditText
    private lateinit var button: Button
    private lateinit var dot: View
    private lateinit var connStatus: TextView
    private lateinit var connEdit: TextView
    private lateinit var connSummary: TextView
    private lateinit var connFields: View
    private lateinit var connNote: TextView
    private lateinit var roleMic: View
    private lateinit var roleFan: View
    private lateinit var roleHead: View
    private lateinit var badge: TextView
    private lateinit var roleTitle: TextView
    private lateinit var level: ProgressBar
    private lateinit var roleDetail: TextView
    private lateinit var fanOpen: Button
    private lateinit var reacts: View
    private lateinit var games: List<Game>
    private lateinit var gamesNote: TextView
    private lateinit var vote: VotePrompt     // the room's rating of the song that just ended
    private var resumed = false
    private var opening = false           // a game screen asked for and not up yet: no second one meanwhile
    private var editing = false           // the name and address opened while connected
    private var wantFan = false           // what the permission dialog was asked for
    private val render: () -> Unit = { show() }
    private val handler = Handler(Looper.getMainLooper())

    companion object {
        const val PLAY = "play"                     // an intent's extra: play this game (race / hunt / planets / turkeys / hockey)
        private const val GRACE_MS = 4000L          // a borrowed place is kept this long after the games close
        private val openedFor = HashMap<String, String>()   // game → its page that already opened here (once a page)
        private var borrowed = false                // this spectator took a player's place for a game
        private var pending: String? = null         // … the game to open once the place is taken
        private var closedSince = 0L                // … no game open since (uptime ms), 0: one is
        private const val GREY = 0xFF5A5F70.toInt()
        private const val YELLOW = 0xFFFFC83D.toInt()
        private const val GREEN = 0xFF3CCF7A.toInt()
        private const val RED = 0xFFFF6B6B.toInt()
        private const val PINK = 0xFFFF4D8D.toInt()
        private const val DARK = 0xFF2A2F3D.toInt()
        private const val TILE = 0xFF22263A.toInt()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.main)
        name = findViewById(R.id.name)
        server = findViewById(R.id.server)
        button = findViewById(R.id.connect)
        dot = findViewById(R.id.conn_dot)
        connStatus = findViewById(R.id.conn_status)
        connEdit = findViewById(R.id.conn_edit)
        connSummary = findViewById(R.id.conn_summary)
        connFields = findViewById(R.id.conn_fields)
        connNote = findViewById(R.id.conn_note)
        roleMic = findViewById(R.id.role_mic)
        roleFan = findViewById(R.id.role_fan)
        roleHead = findViewById(R.id.role_head)
        badge = findViewById(R.id.badge)
        roleTitle = findViewById(R.id.role_title)
        level = findViewById(R.id.level)
        roleDetail = findViewById(R.id.role_detail)
        fanOpen = findViewById(R.id.fan_open)
        reacts = findViewById(R.id.reacts)
        gamesNote = findViewById(R.id.games_note)
        games = listOf(
            Game("race", findViewById(R.id.game_race), findViewById(R.id.game_race_state), 0xFF7C5CFF.toInt(),
                 { Live.raceId }, { Live.racePhase }, RaceActivity::class.java),
            Game("hunt", findViewById(R.id.game_hunt), findViewById(R.id.game_hunt_state), 0xFF2E8B57.toInt(),
                 { Live.huntId }, { Live.huntPhase }, HuntActivity::class.java),
            Game("planets", findViewById(R.id.game_planets), findViewById(R.id.game_planets_state), 0xFF3B5BDB.toInt(),
                 { Live.planetsId }, { Live.planetsPhase }, PlanetsActivity::class.java),
            Game("turkeys", findViewById(R.id.game_turkeys), findViewById(R.id.game_turkeys_state), 0xFFB5652B.toInt(),
                 { Live.turkeysId }, { Live.turkeysPhase }, TurkeysActivity::class.java),
            Game("hockey", findViewById(R.id.game_hockey), findViewById(R.id.game_hockey_state), 0xFF1C8FB8.toInt(),
                 { Live.hockeyId }, { Live.hockeyPhase }, HockeyActivity::class.java),
        )
        bindReacts(this)
        vote = VotePrompt(this)

        name.setText(Prefs.name(this))
        server.setText(Prefs.server(this))
        button.setOnClickListener {
            when {
                Live.running && editing -> {                 // the new name / address: connect again with them
                    saveName()
                    Prefs.setServer(this, server.text.toString())
                    editing = false
                    hideKeyboard()
                    MicService.start(this, Live.fan)
                    show()
                }
                Live.running -> {
                    forgetPlace()
                    MicService.stop(this)
                }
                else -> go(Prefs.fan(this))
            }
        }
        connEdit.setOnClickListener {
            editing = !editing
            if (!editing) {                                  // closed without connecting again: as it was
                server.setText(Prefs.server(this))
                hideKeyboard()
            }
            show()
        }
        roleMic.setOnClickListener { pickRole(false) }
        roleFan.setOnClickListener { pickRole(true) }
        fanOpen.setOnClickListener { startActivity(Intent(this, FanActivity::class.java)) }
        for (g in games) g.tile.setOnClickListener { v ->
            if (!play(g)) {                                  // not now: the note under the tiles says why
                v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                gamesNote.animate().cancel()
                gamesNote.alpha = 0.2f
                gamesNote.animate().alpha(1f).setDuration(450).start()
            }
        }

        name.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_DONE) saveName()
            false
        }
        name.setOnFocusChangeListener { _, has -> if (!has) saveName() }
        server.setOnFocusChangeListener { _, has -> if (!has && !Live.running) Prefs.setServer(this, server.text.toString()) }
        handle(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handle(intent)
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        opening = false
        Live.listen(render)
        show()
    }

    override fun onPause() {
        resumed = false
        Live.unlisten(render)
        handler.removeCallbacksAndMessages(null)
        vote.pause()
        saveName()
        if (!Live.running) Prefs.setServer(this, server.text.toString())
        super.onPause()
    }

    /** karaokemic://connect?server=http://karaoke.d — the "Подключить" button on the karaoke's /app page. */
    private fun handle(i: Intent?) {
        val key = i?.getStringExtra(PLAY)                 // the spectator's screen: "play the open game"
        if (key != null) {
            i.removeExtra(PLAY)
            games.firstOrNull { it.key == key }?.let { play(it) }
            return
        }
        val u = i?.data ?: return
        if (u.scheme != "karaokemic") return
        val s = u.getQueryParameter("server")
        if (!s.isNullOrBlank()) {
            server.setText(s)
            Prefs.setServer(this, s)
        }
        i.data = null                                       // not again on rotation
        editing = false
        if (Live.running) MicService.start(this, Live.fan) else go(Prefs.fan(this))   // a running phone switches
    }

    private fun saveName() {
        val n = name.text.toString().trim()
        if (n == Prefs.name(this)) return
        Prefs.setName(this, n)
        MicService.current?.rename(n)
    }

    private fun hideKeyboard() {
        (getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager).hideSoftInputFromWindow(name.windowToken, 0)
        name.clearFocus()
        server.clearFocus()
    }

    /** A role tile: the next connection's role; while connected, the phone switches to it now. */
    private fun pickRole(fan: Boolean) {
        forgetPlace()
        Prefs.setFan(this, fan)
        if (Live.running && Live.fan != fan) go(fan)        // the microphone on (asks for it) or off
        show()
    }

    /** fan: as a spectator (no microphone permission needed). */
    private fun go(fan: Boolean) {
        saveName()
        Prefs.setServer(this, server.text.toString())
        if (MicService.phoneUrl(server.text.toString()) == null) {
            Live.error = getString(R.string.enter_address)
            editing = true
            show()
            return
        }
        wantFan = fan
        val need = listOf(
            Manifest.permission.RECORD_AUDIO to if (fan) Int.MAX_VALUE else 1,
            Manifest.permission.POST_NOTIFICATIONS to 33,
            // Android 17: talking to devices in the home network (the karaoke computer) needs its own permission
            Manifest.permission.ACCESS_LOCAL_NETWORK to 37,
        ).filter { (p, sdk) -> Build.VERSION.SDK_INT >= sdk && !granted(p) }.map { it.first }
        if (need.isNotEmpty()) {
            requestPermissions(need.toTypedArray(), 1)
            return
        }
        MicService.start(this, fan)
    }

    private fun granted(p: String) = checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        Live.error = when {
            !wantFan && !granted(Manifest.permission.RECORD_AUDIO) -> getString(R.string.need_mic)
            Build.VERSION.SDK_INT >= 37 && !granted(Manifest.permission.ACCESS_LOCAL_NETWORK) ->
                getString(R.string.need_local_network)
            else -> null
        }
        if (Live.error == null) MicService.start(this, wantFan)
        else {
            forgetPlace()                                    // no microphone: no player's place either
            show()
        }
    }

    // --- the games --------------------------------------------------------------------------------------------------

    /** A game's tile (or the spectator's screen) asks to play it: a player opens it; a spectator first takes a free
     *  player's place (the phone joins as a microphone) and the game opens once its state comes. False: not now. */
    private fun play(g: Game): Boolean {
        if (!Live.connected || g.id() == null) return false
        if (!Live.fan) {
            open(g)
            return true
        }
        borrowed = true
        pending = g.key
        closedSince = 0L
        go(false)
        show()
        return true
    }

    /** chosen: picked by a tap — the other open games no longer open by themselves either. */
    private fun open(g: Game, chosen: Boolean = true) {
        for (o in games) if (chosen || o === g) o.id()?.let { openedFor[o.key] = it }
        if (opening) return                  // (the karaoke screen's state comes many times before this one pauses)
        opening = true
        // a game's screen already open further down comes back to the top, never a second one
        startActivity(Intent(this, g.screen).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
    }

    private fun forgetPlace() {
        borrowed = false
        pending = null
        closedSince = 0L
    }

    /** A borrowed place: given back when every game has closed (after a grace: the next one may open right away), or
     *  when the server had no free place. */
    private fun keepPlace() {
        if (!borrowed) return
        if (!Live.running) return forgetPlace()
        if (Live.refused && !Live.fan) {                     // the 4 places are taken: back to the audience
            forgetPlace()
            Toast.makeText(this, R.string.games_full, Toast.LENGTH_LONG).show()
            MicService.start(this, true)
            return
        }
        if (!Live.connected || Live.fan || pending != null) return
        if (games.any { it.id() != null }) {
            closedSince = 0L
            return
        }
        val now = SystemClock.uptimeMillis()
        if (closedSince == 0L) {
            closedSince = now
            handler.postDelayed({ show() }, GRACE_MS + 50)
        } else if (now - closedSince >= GRACE_MS) {
            forgetPlace()
            MicService.start(this, true)
        }
    }

    private fun show() {
        val fan = if (Live.running && !borrowed) Live.fan else Prefs.fan(this)   // a borrowed place: still a spectator
        if (!Live.running) editing = false
        keepPlace()
        showConnection()
        showRole(fan)
        showGames()
        if (resumed) vote.update()
    }

    /** The connection's card: the light, the state, the name and address (or their summary), the button. */
    private fun showConnection() {
        val err = Live.error
        (dot.background.mutate() as GradientDrawable).setColor(when {
            err != null && !Live.connected -> RED
            Live.connected -> GREEN
            Live.running -> YELLOW
            else -> GREY
        })
        connStatus.setText(when {
            Live.connected -> R.string.connected
            Live.running -> R.string.connecting
            else -> R.string.not_connected
        })
        val folded = Live.running && !editing
        connFields.visibility = if (folded) View.GONE else View.VISIBLE
        connSummary.visibility = if (folded) View.VISIBLE else View.GONE
        connSummary.text = (Prefs.name(this).ifEmpty { getString(R.string.no_name) }) + " · " + Prefs.server(this)
        connEdit.visibility = if (Live.running) View.VISIBLE else View.GONE
        connEdit.setText(if (editing) R.string.conn_cancel else R.string.conn_edit)
        val note = err ?: if (!Live.running) getString(R.string.open_page) else null
        connNote.visibility = if (note == null) View.GONE else View.VISIBLE
        connNote.text = note
        connNote.setTextColor(if (err != null) 0xFFFF9F6B.toInt() else 0xFF8B90A0.toInt())
        button.setText(when {
            Live.running && editing -> R.string.reconnect
            Live.running -> R.string.disconnect
            Prefs.fan(this) -> R.string.connect_fan               // the role picked below
            else -> R.string.connect_mic
        })
        button.backgroundTintList = ColorStateList.valueOf(if (Live.running && !editing) DARK else PINK)
    }

    /** The role tiles and the card under them: what this role does now, or what it is before connecting. */
    private fun showRole(fan: Boolean) {
        roleMic.isActivated = !fan
        roleFan.isActivated = fan
        val on = Live.connected
        roleHead.visibility = if (on) View.VISIBLE else View.GONE
        if (on) {
            badge.text = if (Live.fan) "★" else Live.slot.toString()
            (badge.background.mutate() as GradientDrawable).setColor(Live.color)
            roleTitle.text = when {
                borrowed && !Live.fan -> getString(R.string.you_are_player, Live.slot)
                Live.fan -> getString(R.string.you_are_fan, Live.fanNum)
                else -> getString(R.string.you_are_mic, Live.slot)
            }
            roleTitle.setTextColor(Live.color)
        }
        level.visibility = if (on && !fan) View.VISIBLE else View.GONE
        level.progress = (((Live.levelDb + 60f) / 50f).coerceIn(0f, 1f) * 100).toInt()
        roleDetail.text = when {
            borrowed && on && !Live.fan -> getString(R.string.player_detail)
            borrowed -> getString(R.string.player_joining)
            fan -> getString(R.string.fan_detail)
            !on -> getString(R.string.help)
            Live.warmup && !Live.playing -> getString(R.string.warmup_listening)
            !Live.playing -> getString(R.string.waiting_song)
            !Live.synced -> (Live.song ?: getString(R.string.song)) + "\n" + getString(R.string.not_hearing)
            else -> (Live.song ?: getString(R.string.song)) + "\n" + getString(R.string.hearing)
        }
        fanOpen.visibility = if (on) View.VISIBLE else View.GONE   // a singer waiting a turn may shake one too
        reacts.visibility = if (on) View.VISIBLE else View.GONE
    }

    /** The game tiles: lit while open on the karaoke screen; the note says what to do. A game that opens there opens
     *  here by itself for a player, once a page; a spectator's tap takes a place first (play). */
    private fun showGames() {
        val player = Live.connected && !Live.fan
        var anyOpen = false
        for (g in games) {
            val open = Live.connected && g.id() != null
            anyOpen = anyOpen || open
            (g.tile.background.mutate() as GradientDrawable).setColor(if (open) g.color else TILE)
            g.tile.alpha = if (open) 1f else 0.62f
            g.state.setText(if (open) R.string.game_open else R.string.game_closed)
            g.state.setTextColor(if (open) 0xFFFFFFFF.toInt() else 0xFF9AA0B4.toInt())
        }
        gamesNote.setText(when {
            !Live.connected -> R.string.games_offline
            borrowed && Live.fan -> R.string.games_joining
            Live.fan && anyOpen -> R.string.games_fan
            Live.fan -> R.string.games_fan_none
            anyOpen -> R.string.games_open
            else -> R.string.games_none
        })
        if (!player || !resumed) return
        // the game asked for, once its state has come (a player's screen closes on a game it does not see)
        val want = games.firstOrNull { it.key == pending }
        if (want != null) {
            if (want.id() == null) pending = null           // it closed meanwhile
            else if (want.phase() != "off") {
                pending = null
                open(want)
            }
            return
        }
        // a game on the karaoke screen opens by itself once (the race first), then from its tile
        val first = games.firstOrNull { it.id() != null && it.phase() != "off" } ?: return
        if (openedFor[first.key] != first.id()) open(first, chosen = false)
    }
}

/** The reactions row (layout/reacts_row) of a screen: each button to the karaoke screen, with a little hop here. */
fun bindReacts(a: Activity) {
    for ((id, kind) in listOf(R.id.react_heart to "heart", R.id.react_clap to "clap", R.id.react_fire to "fire",
                              R.id.react_laugh to "laugh", R.id.react_wow to "wow", R.id.react_boo to "boo")) {
        a.findViewById<View>(id).setOnClickListener { v ->
            MicService.current?.react(kind)
            v.performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            v.animate().cancel()
            v.scaleX = 1.35f; v.scaleY = 1.35f
            v.animate().scaleX(1f).scaleY(1f).setDuration(180).start()
        }
    }
}
