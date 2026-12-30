package karaoke.mic

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.util.UUID

/** What the screen shows. The service writes it (any thread), the screen reads it on the main thread. */
object Live {
    @Volatile var running = false          // the microphone is on (the person pressed "Подключиться")
    @Volatile var connected = false        // the karaoke server took this phone
    @Volatile var fan = false              // … as a spectator: no microphone, no slot (reactions, shaker, lighter)
    @Volatile var fanNum = 0               // the spectator's number on the server
    @Volatile var slot = 0
    @Volatile var color = 0xFFFFFFFF.toInt()
    @Volatile var error: String? = null    // from the server or the network, ready for the screen
    @Volatile var refused = false          // the server said no to this hello (all the places taken…)
    @Volatile var playing = false
    @Volatile var song: String? = null
    @Volatile var warmup = false           // the warm-up page on the computer is listening to this phone
    @Volatile var synced = false           // the server hears the music through this phone: the voice line is exact
    @Volatile var levelDb = -100f          // the microphone right now, measured here

    // the race (the /race page on the karaoke screen): this phone is a steering wheel, the voice is the gas
    @Volatile var raceId: String? = null    // the race page on the screen; null — none open
    @Volatile var racePhase = "off"         // lobby / count / run / done / off
    @Volatile var raceNote = -1             // MIDI to hold (any octave), -1 none
    @Volatile var raceNext = -1             // the next note, shown a few seconds before it comes
    @Volatile var raceNextIn = -1f
    @Volatile var raceLaps = 3
    @Volatile var raceIn = false            // this phone races (false: joined after the start)
    @Volatile var raceLap = 1
    @Volatile var racePlace = 0
    @Volatile var raceGas = 0f              // 0..1: how well the screen hears the note from this phone
    @Volatile var raceCents = NO_CENTS      // off the note, as the screen hears it
    @Volatile var raceDone = false
    @Volatile var raceRpm = 0               // the engine's revs for the vibration (1000 idling … 6000; 0: off)
    const val NO_CENTS = Int.MIN_VALUE

    // the hunt (the /hunt page): this phone is a gun; a reload is its back camera turned to the TV
    @Volatile var huntId: String? = null    // the hunt page on the screen; null — none open
    @Volatile var huntPhase = "off"         // lobby / count / run / done / off
    @Volatile var huntIn = false            // this gun hunts (false: joined after the start)
    @Volatile var huntAmmo = 0
    @Volatile var huntMax = 3
    @Volatile var huntScore = 0
    @Volatile var huntHits = 0
    @Volatile var huntPlace = 0
    @Volatile var huntCal = false           // the server can aim this gun (it has seen the crates since the last reset)
    @Volatile var huntC: DoubleArray? = null  // where the TV is (a direction in the world), from the last good reload
    @Volatile var huntReplies = 0           // reload frames answered so far: the gun screen notices a new answer
    @Volatile var huntLastOk = false        // … whether it loaded the gun
    @Volatile var huntSeen = 0              // … and how many crates it saw

    // the planets (the /planets page): this phone drives a cannon over its planet and aims it by tilting
    @Volatile var planetsId: String? = null      // the planets page on the screen; null — none open
    @Volatile var planetsPhase = "off"           // lobby / count / run / break / done / off
    @Volatile var planetsRound = 0
    @Volatile var planetsRounds = 3
    @Volatile var planetsLeft = -1               // seconds left in the round, -1 none
    @Volatile var planetsMap: PlanetsMap? = null
    @Volatile var planetsMe: PlanetsMe? = null   // null: not in this battle (joined after the start)
    @Volatile var planetsAt = 0L                 // when the last state came (uptime ms): counts the reload down

    // the turkey race (the /turkeys page): played by voice alone; this phone shows what its flock needs to hear now
    @Volatile var turkeysId: String? = null      // the turkey race page on the screen; null — none open
    @Volatile var turkeysPhase = "off"           // lobby / count / run / done / off
    @Volatile var turkeysIn = false              // this phone races (false: joined after the start)
    @Volatile var turkeysNeed = "wait"           // walk / swim / jump / gather / keep / done / wait
    @Volatile var turkeysZone: String? = null    // the last syllable as the screen heard it: own / high / low / odd
    @Volatile var turkeysNote = -1f              // the player's own note (MIDI) as the screen learnt it, -1 not yet
    @Volatile var turkeysJump = -1f              // the note a jump starts from (MIDI), -1 not known (3.7)
    @Volatile var turkeysTune: String? = null    // tuning the voice now: "own" (one's note) / "high" (the jump) / null
    @Volatile var turkeysPlace = 0
    @Volatile var turkeysFlock = 3               // turkeys with the flock …
    @Volatile var turkeysStrays = 0              // … wandered off …
    @Volatile var turkeysHome = 0                // … and home
    @Volatile var turkeysDone = false
    @Volatile var turkeysTime = -1f              // s to bring them all home, -1 not yet
    @Volatile var turkeysN = 0                   // racers

    // the air hockey (the /hockey page): this phone is a paddle — tilted like a wheel it slides along its side, the round
    // button catches the puck and strikes it where the finger is, a raspberry into the microphone speeds it up (3.8)
    @Volatile var hockeyId: String? = null       // the air hockey page on the screen; null — none open
    @Volatile var hockeyPhase = "off"            // lobby / count / run / goal / done / off
    @Volatile var hockeyIn = false               // this phone plays (false: joined after the start, or no room)
    @Volatile var hockeySide: String? = null     // left / right / bottom / top: where its goal is
    @Volatile var hockeyA = 1.778f               // the arena's width per its height
    @Volatile var hockeyStartLives = 5           // lives each player starts with
    @Volatile var hockeyGoal = 0.3f              // a goal's width, field heights (the screen's setting)
    @Volatile var hockeyTilt = 30f               // the tilt that takes the paddle to an end of its side (the screen's setting)
    @Volatile var hockeyLives = 5
    @Volatile var hockeyAlive = true
    @Volatile var hockeyGoals = 0
    @Volatile var hockeyLost = 0
    @Volatile var hockeyPlace = 0
    @Volatile var hockeyHold = -1f               // the puck on this paddle: seconds it may still be held; -1 not held
    @Volatile var hockeyOwn = false              // this player sent the puck last: the raspberry speeds it up
    @Volatile var hockeyPuff = 0f                // 0..1: how hard the screen hears this phone's raspberry now
    @Volatile var hockeyHits = 0                 // touches so far (the phone buzzes on each)
    @Volatile var hockeyN = 0                    // players

    // the room's rating of the song that just ended: the karaoke screen opens a vote at its end (VotePrompt shows it)
    @Volatile var voteId: String? = null         // the vote open now; null — none
    @Volatile var voteTitle = ""                 // "artist — title"
    @Volatile var voteSingers = ""               // who sang it into the phones: "Маша, Петя"
    @Volatile var voteSang = false               // this phone sang it: it does not vote, it sees the result
    @Volatile var voteMine = 0                   // the stars given, 0 none yet
    @Volatile var voteUntil = 0L                 // uptime ms when it ends
    @Volatile var voteResultId: String? = null   // the last vote that ended …
    @Volatile var voteN = 0                      // … its votes
    @Volatile var voteAvg = 0f                   // … and their average (0: none)

    private val main = Handler(Looper.getMainLooper())
    private val listeners = mutableListOf<() -> Unit>()

    fun listen(f: () -> Unit) { listeners += f }
    fun unlisten(f: () -> Unit) { listeners -= f }
    fun changed() { main.post { listeners.toList().forEach { it() } } }
}

/** Settings kept on the phone. */
object Prefs {
    private fun of(c: Context) = c.getSharedPreferences("mic", Context.MODE_PRIVATE)

    /** Stable per install: the server keeps this phone's slot and colour across reconnects. */
    fun id(c: Context): String {
        val p = of(c)
        return p.getString("id", null) ?: UUID.randomUUID().toString().also { p.edit().putString("id", it).apply() }
    }

    fun name(c: Context): String = of(c).getString("name", "") ?: ""
    fun setName(c: Context, v: String) = of(c).edit().putString("name", v.trim()).apply()
    fun server(c: Context): String = of(c).getString("server", "") ?: ""
    fun setServer(c: Context, v: String) = of(c).edit().putString("server", v.trim()).apply()
    /** The role the main screen picked: a spectator (no microphone) or, by default, a microphone. */
    fun fan(c: Context): Boolean = of(c).getBoolean("fan", false)
    fun setFan(c: Context, v: Boolean) = of(c).edit().putBoolean("fan", v).apply()
}
