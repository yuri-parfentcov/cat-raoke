package karaoke.mic

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView

/** One screen: name, server address, connect / disconnect, and what is going on. */
class MainActivity : Activity() {

    private lateinit var name: EditText
    private lateinit var server: EditText
    private lateinit var button: Button
    private lateinit var badge: TextView
    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var level: ProgressBar
    private val render: () -> Unit = { show() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.main)
        name = findViewById(R.id.name)
        server = findViewById(R.id.server)
        button = findViewById(R.id.connect)
        badge = findViewById(R.id.badge)
        status = findViewById(R.id.status)
        detail = findViewById(R.id.detail)
        level = findViewById(R.id.level)

        name.setText(Prefs.name(this))
        server.setText(Prefs.server(this))
        button.setOnClickListener { if (Live.running) MicService.stop(this) else go() }
        name.setOnEditorActionListener { _, action, _ ->
            if (action == EditorInfo.IME_ACTION_DONE) saveName()
            false
        }
        name.setOnFocusChangeListener { _, has -> if (!has) saveName() }
        server.setOnFocusChangeListener { _, has -> if (!has) Prefs.setServer(this, server.text.toString()) }
        handle(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handle(intent)
    }

    override fun onResume() {
        super.onResume()
        Live.listen(render)
        show()
    }

    override fun onPause() {
        Live.unlisten(render)
        saveName()
        Prefs.setServer(this, server.text.toString())
        super.onPause()
    }

    /** karaokemic://connect?server=http://karaoke.d — the "Подключить" button on the karaoke's /app page. */
    private fun handle(i: Intent?) {
        val u = i?.data ?: return
        if (u.scheme != "karaokemic") return
        val s = u.getQueryParameter("server")
        if (!s.isNullOrBlank()) {
            server.setText(s)
            Prefs.setServer(this, s)
        }
        i.data = null                                       // not again on rotation
        if (Live.running) MicService.start(this) else go()  // a running microphone switches to this server
    }

    private fun saveName() {
        val n = name.text.toString().trim()
        if (n == Prefs.name(this)) return
        Prefs.setName(this, n)
        MicService.current?.rename(n)
    }

    private fun go() {
        saveName()
        Prefs.setServer(this, server.text.toString())
        if (MicService.phoneUrl(server.text.toString()) == null) {
            Live.error = getString(R.string.enter_address)
            show()
            return
        }
        val need = listOf(
            Manifest.permission.RECORD_AUDIO to 1,
            Manifest.permission.POST_NOTIFICATIONS to 33,
            // Android 17: talking to devices in the home network (the karaoke computer) needs its own permission
            Manifest.permission.ACCESS_LOCAL_NETWORK to 37,
        ).filter { (p, sdk) -> Build.VERSION.SDK_INT >= sdk && !granted(p) }.map { it.first }
        if (need.isNotEmpty()) {
            requestPermissions(need.toTypedArray(), 1)
            return
        }
        MicService.start(this)
    }

    private fun granted(p: String) = checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        Live.error = when {
            !granted(Manifest.permission.RECORD_AUDIO) -> getString(R.string.need_mic)
            Build.VERSION.SDK_INT >= 37 && !granted(Manifest.permission.ACCESS_LOCAL_NETWORK) ->
                getString(R.string.need_local_network)
            else -> null
        }
        if (Live.error == null) MicService.start(this) else show()
    }

    private fun show() {
        button.text = getString(if (Live.running) R.string.disconnect else R.string.connect)
        level.progress = (((Live.levelDb + 60f) / 50f).coerceIn(0f, 1f) * 100).toInt()
        level.visibility = if (Live.running) View.VISIBLE else View.INVISIBLE
        if (Live.connected) {
            badge.visibility = View.VISIBLE
            badge.text = Live.slot.toString()
            (badge.background.mutate() as GradientDrawable).setColor(Live.color)
            status.text = getString(R.string.you_are_mic, Live.slot)
            status.setTextColor(Live.color)
            detail.text = when {
                Live.warmup && !Live.playing -> getString(R.string.warmup_listening)
                !Live.playing -> getString(R.string.waiting_song)
                !Live.synced -> (Live.song ?: getString(R.string.song)) + "\n" + getString(R.string.not_hearing)
                else -> (Live.song ?: getString(R.string.song)) + "\n" + getString(R.string.hearing)
            }
        } else {
            badge.visibility = View.GONE
            status.setTextColor(0xFFE8EAF0.toInt())
            status.text = getString(if (Live.running) R.string.connecting else R.string.not_connected)
            detail.text = Live.error ?: if (Live.running) "" else getString(R.string.open_page)
        }
        if (Live.connected && Live.error != null) detail.text = Live.error
    }
}
