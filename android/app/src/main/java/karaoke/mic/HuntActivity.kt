package karaoke.mic

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.SurfaceTexture
import android.graphics.YuvImage
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.Image
import android.media.ImageReader
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Size
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.TextView
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.cos
import kotlin.math.sin

/**
 * The hunt (the /hunt page on the karaoke screen): the phone is a gun. Its top edge is the barrel: which way it
 * points (the gyroscope's game rotation vector) goes to the server many times a second, and the server turns it into
 * a point of the screen. A tap on the trigger (the dashed part of the screen, signed) or a volume key fires.
 * A reload is turning the back camera to the TV: when the phone holds still that way, a frame goes to the server, which
 * finds the stickers of the four ammo crates in it and aims the gun anew — "клац-клац", the magazine is full.
 * The screen shows that as an ammo crate: the camera's window and the magazine's cartridges, with how to reload.
 */
class HuntActivity : Activity(), SensorEventListener {

    companion object {
        const val AIM_MS = 25L            // at most 40 aims a second …
        const val KEEP_MS = 200L          // … and at least 5 (the screen hides a silent gun's crosshair)
        const val STEADY_DEG = 2.5        // the phone holds still: turned less than this …
        const val STEADY_MS = 300L        // … for this long (a sharp frame)
        const val FRAME_MS = 700L         // reload frames at most this often
        const val FRAME_WAIT_MS = 4000L   // an answer that never came
        const val FACING_DEG = 30.0       // the camera faces the TV: within this of where the last reload saw it
        const val LEVEL_DEG = 35.0        // the TV's place not known yet: the camera looks about level
        const val MAX_SIDE = 1920         // frames at most this wide: the stickers' cells must stay several pixels …
        const val SAFE_SIDE = 1280        // … or this, where the camera can't give the larger next to the preview
        private const val ASK_CAMERA = 7
        private val RECOIL = longArrayOf(0, 45) to intArrayOf(0, 255)
        private val EMPTY = longArrayOf(0, 12) to intArrayOf(0, 90)
        private val CLACK = longArrayOf(0, 30, 110, 45) to intArrayOf(0, 200, 0, 255)
    }

    private lateinit var status: TextView
    private lateinit var shells: AmmoView
    private lateinit var ammoView: TextView
    private lateinit var loadView: TextView
    private lateinit var reloadView: TextView
    private lateinit var scoreView: TextView
    private lateinit var seenView: TextView
    private lateinit var fireTitle: TextView
    private lateinit var flash: View
    private lateinit var hint: TextView
    private lateinit var tex: TextureView
    private lateinit var startButton: Button
    private var sm: SensorManager? = null
    private var sensor: Sensor? = null
    @Volatile private var q = floatArrayOf(1f, 0f, 0f, 0f)   // [w, x, y, z]: the phone → the world
    private var haveQ = false
    private var sentQ = q
    private var sentAt = 0L
    private var anchor = q
    private var steadySince = 0L
    private var resumed = false
    private var ammo = 0                  // the magazine as this phone guesses it until the screen says
    private var shotAt = 0L
    private var armed = true              // a reload once a turn to the TV: a good one waits for the camera to turn away
    private var frameAt = 0L
    private var frameBusy = false
    private var replies = Live.huntReplies
    private var seenText = ""
    private var seenUntil = 0L
    private val handler = Handler(Looper.getMainLooper())
    private val render: () -> Unit = { show() }
    private val ticker = object : Runnable {
        override fun run() {
            show()
            handler.postDelayed(this, 250)
        }
    }

    // the back camera: open while this screen is; its frames come on its own thread
    private class Cam(val id: String, val w: Int, val h: Int, val pw: Int, val ph: Int, val fx: Double, val fy: Double,
                      val rot: Int, val af: Int)
    private lateinit var camThread: HandlerThread
    private lateinit var camHandler: Handler
    private var camOpen = false
    private var maxSide = MAX_SIDE
    @Volatile private var cam: Cam? = null
    @Volatile private var camGen = 0
    @Volatile private var camReady = false
    @Volatile private var camError: String? = null
    @Volatile private var want = false    // the next frame goes to the server
    private var device: CameraDevice? = null        // these three: on the camera thread only
    private var session: CameraCaptureSession? = null
    private var reader: ImageReader? = null

    @SuppressLint("ClickableViewAccessibility")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.hunt)
        Bars.fit(findViewById(R.id.hunt_root))   // clear of the camera's cutout (the bars are hidden: Bars.hide)
        status = findViewById(R.id.hunt_status)
        shells = findViewById(R.id.hunt_shells)
        ammoView = findViewById(R.id.hunt_ammo)
        loadView = findViewById(R.id.hunt_load)
        reloadView = findViewById(R.id.hunt_reload)
        scoreView = findViewById(R.id.hunt_score)
        seenView = findViewById(R.id.hunt_seen)
        fireTitle = findViewById(R.id.hunt_fire_title)
        flash = findViewById(R.id.hunt_flash)
        hint = findViewById(R.id.hunt_hint)
        tex = findViewById(R.id.hunt_cam)
        startButton = findViewById(R.id.hunt_start)
        startButton.setOnClickListener { MicService.current?.huntStart() }
        findViewById<Button>(R.id.hunt_close).setOnClickListener { finish() }
        findViewById<View>(R.id.hunt_fire).setOnTouchListener { v, e ->   // the trigger: the signed part of the screen
            if (e.actionMasked == MotionEvent.ACTION_DOWN) {
                v.performClick()
                fire()
            }
            true
        }
        tex.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(st: SurfaceTexture, w: Int, h: Int) = openCamera()
            override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, w: Int, h: Int) {}
            override fun onSurfaceTextureDestroyed(st: SurfaceTexture): Boolean = true
            override fun onSurfaceTextureUpdated(st: SurfaceTexture) {}
        }
        sm = getSystemService(SENSOR_SERVICE) as SensorManager
        sensor = sm?.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR) ?: sm?.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)
        camThread = HandlerThread("gun-camera").apply { start() }
        camHandler = Handler(camThread.looper)
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(arrayOf(Manifest.permission.CAMERA), ASK_CAMERA)
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        Live.listen(render)
        haveQ = false
        sensor?.let { sm?.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME) }
        MicService.current?.gunReset()       // the sensor starts over: its "forward" may be another one now
        openCamera()
        handler.post(ticker)
        show()
        Bars.hide(this)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) Bars.hide(this)              // back after the shade, a swipe that showed the bars
    }

    override fun onPause() {
        resumed = false
        Live.unlisten(render)
        handler.removeCallbacks(ticker)
        sm?.unregisterListener(this)
        closeCamera()
        super.onPause()
    }

    override fun onDestroy() {
        camThread.quitSafely()
        super.onDestroy()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == ASK_CAMERA) openCamera()
        show()
    }

    // a volume key is a trigger too (and does not change the volume here)
    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN) {
            if (event.repeatCount == 0) fire()
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onKeyUp(keyCode: Int, event: KeyEvent): Boolean =
        keyCode == KeyEvent.KEYCODE_VOLUME_UP || keyCode == KeyEvent.KEYCODE_VOLUME_DOWN || super.onKeyUp(keyCode, event)

    // --- aiming and firing -------------------------------------------------------------------------------------------

    override fun onSensorChanged(e: SensorEvent) {
        val v = FloatArray(4)
        SensorManager.getQuaternionFromVector(v, e.values)
        q = v
        val now = SystemClock.uptimeMillis()
        if (!haveQ || turned(anchor, v) > STEADY_DEG) {
            anchor = v
            steadySince = now
        }
        haveQ = true
        if (Live.connected && Live.huntPhase != "off" && now - sentAt >= AIM_MS &&
            (now - sentAt >= KEEP_MS || turned(sentQ, v) > 0.05)) {
            MicService.current?.gunAim(v, false)
            sentQ = v
            sentAt = now
        }
        reload(now)
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    /** Degrees between two orientations. */
    private fun turned(a: FloatArray, b: FloatArray): Double {
        val d = abs(a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]).coerceAtMost(1f)
        return Math.toDegrees(2 * acos(d.toDouble()))
    }

    private fun fire() {
        val ph = Live.huntPhase
        if (!Live.connected || !haveQ || !Live.huntIn || ph == "off" || ph == "count" || ph == "done") return
        if (Live.huntCal && ammo > 0) {
            ammo--
            shotAt = SystemClock.uptimeMillis()
            buzz(RECOIL)
            flash.animate().cancel()
            flash.alpha = 0.55f
            flash.animate().alpha(0f).setDuration(220).start()
        } else {
            buzz(EMPTY)                      // the screen says why: empty, or not loaded yet
            loadView.animate().cancel()      // … and nods at the magazine
            loadView.scaleX = 1.3f
            loadView.scaleY = 1.3f
            loadView.animate().scaleX(1f).scaleY(1f).setDuration(250).start()
        }
        MicService.current?.gunAim(q, true)
        show()
    }

    private val vibrator: Vibrator? by lazy {
        if (Build.VERSION.SDK_INT >= 31) (getSystemService(VIBRATOR_MANAGER_SERVICE) as? VibratorManager)?.defaultVibrator
        else @Suppress("DEPRECATION") (getSystemService(VIBRATOR_SERVICE) as? Vibrator)
    }

    private fun buzz(p: Pair<LongArray, IntArray>) {
        val v = vibrator ?: return
        if (Build.VERSION.SDK_INT >= 26) v.vibrate(VibrationEffect.createWaveform(p.first, p.second, -1))
        else @Suppress("DEPRECATION") v.vibrate(p.first, -1)
    }

    // --- reloading: the back camera turned to the TV -----------------------------------------------------------------

    /** Where the back camera looks, in the world: the phone's −z turned by q. */
    private fun camDir(v: FloatArray): DoubleArray {
        val w = v[0].toDouble()
        val x = v[1].toDouble()
        val y = v[2].toDouble()
        val z = v[3].toDouble()
        return doubleArrayOf(-2 * (x * z + y * w), -2 * (y * z - x * w), -(1 - 2 * (x * x + y * y)))
    }

    private fun reload(now: Long) {
        if (frameBusy && now - frameAt > FRAME_WAIT_MS) frameBusy = false
        if (!camReady || frameBusy || !Live.connected || Live.huntPhase == "off") return
        val d = camDir(q)
        val c = Live.huntC
        val facing = if (c != null && Live.huntCal) d[0] * c[0] + d[1] * c[1] + d[2] * c[2] > cos(Math.toRadians(FACING_DEG))
                     else abs(d[2]) < sin(Math.toRadians(LEVEL_DEG))
        if (!facing) {
            armed = true
            return
        }
        if (!armed || now - steadySince < STEADY_MS || now - frameAt < FRAME_MS) return
        frameAt = now
        frameBusy = true
        want = true
    }

    @SuppressLint("MissingPermission")
    private fun openCamera() {
        if (camOpen || !resumed || !tex.isAvailable) return
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        val st = tex.surfaceTexture ?: return
        val cm = getSystemService(CAMERA_SERVICE) as CameraManager
        val c = try { pickCamera(cm) } catch (e: Exception) { null }
        if (c == null) {
            camError = getString(R.string.hunt_no_back_camera)
            return
        }
        camOpen = true
        cam = c
        camError = null
        fitPreview(c)
        st.setDefaultBufferSize(c.pw, c.ph)
        val preview = Surface(st)
        val gen = ++camGen
        val hd = camHandler
        hd.post {
            val r = ImageReader.newInstance(c.w, c.h, ImageFormat.YUV_420_888, 2)
            r.setOnImageAvailableListener({ onFrame(it) }, hd)
            reader = r
            try {
                cm.openCamera(c.id, object : CameraDevice.StateCallback() {
                    override fun onOpened(d: CameraDevice) {
                        if (gen != camGen) {
                            d.close()
                            return
                        }
                        device = d
                        startSession(d, listOf(preview, r.surface), c, gen)
                    }

                    override fun onDisconnected(d: CameraDevice) {
                        d.close()
                        if (device === d) {
                            device = null
                            camReady = false
                        }
                    }

                    override fun onError(d: CameraDevice, error: Int) {
                        d.close()
                        if (gen == camGen) {
                            device = null
                            camReady = false
                            camError = "#$error"
                            Live.changed()
                        }
                    }
                }, hd)
            } catch (e: Exception) {
                camError = e.message ?: e.javaClass.simpleName
                Live.changed()
            }
        }
    }

    @Suppress("DEPRECATION")     // createCaptureSession(List, …): the only one before Android 9
    private fun startSession(d: CameraDevice, targets: List<Surface>, c: Cam, gen: Int) {
        try {
            d.createCaptureSession(targets, object : CameraCaptureSession.StateCallback() {
                override fun onConfigured(s: CameraCaptureSession) {
                    if (gen != camGen) {
                        s.close()
                        return
                    }
                    session = s
                    try {
                        val req = d.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW)
                        targets.forEach { req.addTarget(it) }
                        req.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO)
                        req.set(CaptureRequest.CONTROL_AF_MODE, c.af)
                        s.setRepeatingRequest(req.build(), null, camHandler)
                        camReady = true
                    } catch (e: Exception) {
                        camError = e.message ?: e.javaClass.simpleName
                    }
                    Live.changed()
                }

                override fun onConfigureFailed(s: CameraCaptureSession) {
                    if (c.w > SAFE_SIDE && maxSide > SAFE_SIDE) {   // too large a frame for this camera: the smaller
                        maxSide = SAFE_SIDE
                        runOnUiThread {
                            if (gen == camGen) {
                                closeCamera()
                                openCamera()
                            }
                        }
                        return
                    }
                    camError = "session"
                    Live.changed()
                }
            }, camHandler)
        } catch (e: Exception) {
            camError = e.message ?: e.javaClass.simpleName
            Live.changed()
        }
    }

    private fun closeCamera() {
        if (!camOpen) return
        camOpen = false
        camGen++
        camReady = false
        want = false
        frameBusy = false
        camHandler.post {
            try { session?.close() } catch (_: Exception) {}
            try { device?.close() } catch (_: Exception) {}
            try { reader?.close() } catch (_: Exception) {}
            session = null
            device = null
            reader = null
        }
    }

    /** A frame (the camera thread): dropped unless a reload asked for it. */
    private fun onFrame(r: ImageReader) {
        val img = try { r.acquireLatestImage() } catch (e: Exception) { null } ?: return
        try {
            if (!want) return
            want = false
            val c = cam ?: return
            val jpeg = jpegOf(img) ?: return
            MicService.current?.gunFrame(jpeg, q, JSONObject().put("w", img.width).put("h", img.height)
                .put("fx", c.fx * img.width / c.w).put("fy", c.fy * img.height / c.h)
                .put("cx", img.width / 2.0).put("cy", img.height / 2.0).put("rot", c.rot))
        } catch (e: Exception) {
            // this frame is lost: the next steady moment sends another
        } finally {
            img.close()
        }
    }

    /** The frame's brightness (its Y plane) as a JPEG: the stickers are black and white, colour is not needed. */
    private fun jpegOf(img: Image): ByteArray? {
        val w = img.width
        val h = img.height
        val p = img.planes[0]
        val buf = p.buffer
        val rs = p.rowStride
        val ps = p.pixelStride
        val nv = ByteArray(w * h * 3 / 2)
        for (y in 0 until h) {
            if (ps == 1) {
                buf.position(y * rs)
                buf.get(nv, y * w, w)
            } else {
                for (x in 0 until w) nv[y * w + x] = buf.get(y * rs + x * ps)
            }
        }
        java.util.Arrays.fill(nv, w * h, nv.size, 128.toByte())
        val out = ByteArrayOutputStream(w * h / 6)
        return if (YuvImage(nv, ImageFormat.NV21, w, h, null).compressToJpeg(Rect(0, 0, w, h), 75, out)) out.toByteArray()
        else null
    }

    /** The first back camera: a frame size, the focal length in pixels of that frame, how its sensor is turned. */
    private fun pickCamera(cm: CameraManager): Cam? {
        for (id in cm.cameraIdList) {
            val ch = cm.getCameraCharacteristics(id)
            if (ch.get(CameraCharacteristics.LENS_FACING) != CameraCharacteristics.LENS_FACING_BACK) continue
            val map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: continue
            // the larger frames only where Android promises them next to a preview (not on LEGACY cameras)
            val legacy = ch.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL) ==
                CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_LEGACY
            val size = pickSize(map.getOutputSizes(ImageFormat.YUV_420_888), if (legacy) SAFE_SIDE else maxSide) ?: continue
            val pv = pickSize(map.getOutputSizes(SurfaceTexture::class.java), SAFE_SIDE) ?: size
            val active = ch.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE) ?: continue
            val f = focal(ch) ?: continue
            // a frame is the sensor's active area cut to the frame's shape (centred) and scaled down
            val aw = active.width().toDouble()
            val ah = active.height().toDouble()
            val cropW = if (size.width * ah > size.height * aw) aw else ah * size.width / size.height
            val s = size.width / cropW
            val afs = ch.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES) ?: IntArray(0)
            val af = when {
                CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE in afs -> CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE
                CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO in afs -> CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_VIDEO
                else -> CaptureRequest.CONTROL_AF_MODE_OFF
            }
            return Cam(id, size.width, size.height, pv.width, pv.height, f.first * s, f.second * s,
                ch.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90, af)
        }
        return null
    }

    /** The largest 4:3 size at most max wide (else the largest that fits, else the smallest there is). */
    private fun pickSize(sizes: Array<Size>?, max: Int): Size? {
        if (sizes.isNullOrEmpty()) return null
        val fit = sizes.filter { it.width <= max && it.height <= max }
        val four3 = fit.filter { it.width * 3 == it.height * 4 }
        return four3.ifEmpty { fit }.maxByOrNull { it.width * it.height } ?: sizes.minByOrNull { it.width * it.height }
    }

    /** Focal lengths in pixels of the sensor's active area: the lens's own calibration when it agrees with its focal
     *  length and the sensor's size (some phones report nonsense), else the latter. */
    private fun focal(ch: CameraCharacteristics): Pair<Double, Double>? {
        var est: Pair<Double, Double>? = null
        val fl = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS)?.firstOrNull()
        val phys = ch.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE)
        val px = ch.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE)
        if (fl != null && fl > 0f && phys != null && phys.width > 0f && phys.height > 0f && px != null)
            est = fl.toDouble() / phys.width * px.width to fl.toDouble() / phys.height * px.height
        val k = ch.get(CameraCharacteristics.LENS_INTRINSIC_CALIBRATION)
        if (k != null && k.size >= 2 && k[0] > 0f && k[1] > 0f) {
            val own = k[0].toDouble() to k[1].toDouble()
            if (est == null || abs(own.first / est.first - 1) < 0.25) return own
        }
        return est
    }

    /** The preview keeps the picture's shape (upright: the camera's sides swap when its sensor lies sideways). */
    private fun fitPreview(c: Cam) {
        val lp = tex.layoutParams
        val w = (resources.displayMetrics.widthPixels * 0.42).toInt()   // in the crate, the magazine beside it
        lp.width = w
        lp.height = if (c.rot == 90 || c.rot == 270) w * c.pw / c.ph else w * c.ph / c.pw
        tex.layoutParams = lp
    }

    // --- the screen --------------------------------------------------------------------------------------------------

    private fun show() {
        if (!Live.running || Live.huntPhase == "off") {   // the hunt page closed on the karaoke screen
            finish()
            return
        }
        val now = SystemClock.uptimeMillis()
        if (Live.huntReplies != replies) {                // the server looked at a reload frame
            replies = Live.huntReplies
            frameBusy = false
            if (Live.huntLastOk) {
                armed = false
                buzz(CLACK)
                shells.pop()
                seenText = getString(R.string.hunt_loaded)
            } else {
                seenText = if (Live.huntSeen > 0) getString(R.string.hunt_seen, Live.huntSeen) else getString(R.string.hunt_seen_none)
            }
            seenUntil = now + 2500
        }
        if (now - shotAt > 500) ammo = Live.huntAmmo     // the screen's count, once it has heard the last shot
        val me = Live.huntIn
        val ph = Live.huntPhase
        status.text = when {
            !Live.connected -> getString(R.string.race_no_link)
            ph == "count" -> getString(R.string.race_count)
            ph == "done" -> if (me && Live.huntPlace > 0) getString(R.string.hunt_done_place, Live.huntPlace) else getString(R.string.hunt_over)
            !me -> getString(R.string.hunt_next_one)
            ph == "run" -> getString(R.string.hunt_run, Live.huntPlace)
            else -> getString(R.string.hunt_lobby)
        }
        val ready = me && ph != "count" && ph != "done"            // a shot counts now
        val noCamera = checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED
        // the magazine: its cartridges, how many, and whether the gun can shoot
        shells.max = Live.huntMax
        shells.count = if (me && Live.huntCal) ammo.coerceAtLeast(0) else 0
        ammoView.text = if (me) getString(R.string.hunt_mag_count, shells.count, Live.huntMax) else "—"
        val (load, loadColor) = when {
            !me -> getString(R.string.hunt_load_out) to 0xFFB8BCC8.toInt()
            !Live.huntCal -> getString(R.string.hunt_load_none) to 0xFFFFC83D.toInt()
            ammo <= 0 -> getString(R.string.hunt_load_empty) to 0xFFFF6B6B.toInt()
            else -> getString(R.string.hunt_load_ok) to 0xFF5BE38F.toInt()
        }
        loadView.text = load
        loadView.setTextColor(loadColor)
        // the crate's sign: what the camera is for, or why it can't
        reloadView.text = when {
            noCamera -> getString(R.string.hunt_no_camera)
            camError != null -> getString(R.string.hunt_camera_error, camError)
            else -> getString(R.string.hunt_reload_how)
        }
        scoreView.text = if (me) getString(R.string.hunt_score, Live.huntScore, Live.huntHits) else ""
        // the trigger: how to shoot, or why not now
        val (fireHint, warn) = when {
            sensor == null -> getString(R.string.hunt_no_sensor) to true
            !ready -> getString(R.string.hunt_fire_wait) to false
            !Live.huntCal -> getString(R.string.hunt_fire_unloaded) to true
            ammo <= 0 -> getString(R.string.hunt_fire_empty) to true
            else -> getString(R.string.hunt_fire_how) to false
        }
        hint.text = fireHint
        hint.setTextColor(if (warn) 0xFFFFC83D.toInt() else 0xFFD8DAE2.toInt())
        fireTitle.alpha = if (ready && Live.huntCal && ammo > 0) 1f else 0.5f
        val seen = when {
            now < seenUntil -> seenText
            frameBusy -> getString(R.string.hunt_looking)
            !noCamera && camError == null && (!Live.huntCal || (me && ammo <= 0)) -> getString(R.string.hunt_cam_point)
            else -> ""
        }
        seenView.text = seen
        seenView.visibility = if (seen.isEmpty()) View.INVISIBLE else View.VISIBLE
        startButton.visibility = if (Live.connected && (ph == "lobby" || ph == "done")) View.VISIBLE else View.GONE
        startButton.setText(if (ph == "done") R.string.race_again else R.string.race_start)
    }
}
