package karaoke.mic

import android.app.Activity
import android.os.Build
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController

/**
 * Android's status bar (with the shade) and its buttons below. Since Android 15 an app is drawn under them, edge to
 * edge: a game hides them for the whole screen, any other screen keeps its content clear of them.
 */
object Bars {

    /** A game: the bars hidden; a swipe from the edge shows them for a moment. Call it in onResume and again when
     *  the window gets the focus back (after a dialog, the shade, a swipe that showed them). */
    fun hide(a: Activity) {
        if (Build.VERSION.SDK_INT >= 30) {
            a.window.insetsController?.let {
                it.hide(WindowInsets.Type.systemBars())
                it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            a.window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN)
        }
    }

    /** [root]'s own padding plus whatever covers the screen's edges now: the bars while shown, the camera's cutout,
     *  the keyboard. (Before Android 11 the window sits between the bars by itself.) */
    fun fit(root: View) {
        if (Build.VERSION.SDK_INT < 30) return
        val l = root.paddingLeft
        val t = root.paddingTop
        val r = root.paddingRight
        val b = root.paddingBottom
        root.setOnApplyWindowInsetsListener { v, insets ->
            val e = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            val ime = insets.getInsets(WindowInsets.Type.ime())
            v.setPadding(l + e.left, t + e.top, r + e.right, b + maxOf(e.bottom, ime.bottom))
            insets
        }
        root.requestApplyInsets()
    }
}
