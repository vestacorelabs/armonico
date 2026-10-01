package org.vestacorelabs.armonico

import android.content.Context
import android.content.res.Configuration
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputFilter
import android.util.Log
import android.view.View
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import androidx.activity.ComponentActivity
import java.util.Locale

/** The screen that puts the watch app on the watch: what to do on the watch, the code it shows, and one button. */
class WatchInstallActivity : ComponentActivity() {
    private lateinit var ui: Ui
    private lateinit var p: Palette
    private lateinit var finder: WatchFinder
    private val main = Handler(Looper.getMainLooper())
    private var working = false
    private var repaint: () -> Unit = {}

    // the app's own language, as MainActivity
    override fun attachBaseContext(base: Context) {
        val lang = Settings.prefs(base).getString("ui_lang", "") ?: ""
        if (lang.isEmpty()) return super.attachBaseContext(base)
        val conf = Configuration(base.resources.configuration)
        conf.setLocale(Locale(lang))
        super.attachBaseContext(base.createConfigurationContext(conf))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val dark = when (Settings.prefs(this).getString("theme", "")) {
            "dark" -> true
            "light" -> false
            else -> (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        }
        p = Palette(dark)
        ui = Ui(this, p)
        finder = WatchFinder(this) { main.post { repaint() } }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        build()
    }

    override fun onStart() { super.onStart(); finder.start() }
    override fun onStop() { if (!working) finder.stop(); super.onStop() }
    override fun onDestroy() { finder.stop(); super.onDestroy() }

    @Suppress("DEPRECATION")
    private fun build() {
        val b = ui.vbox(14).apply { setPadding(ui.dp(14), ui.dp(16), ui.dp(14), ui.dp(22)) }
        b.addView(ui.title(getString(R.string.watch_title)))

        val how = ui.card(padV = 14)
        how.addView(ui.kicker(getString(R.string.watch_on_watch)))
        listOf(R.string.watch_s1, R.string.watch_s2, R.string.watch_s3).forEachIndexed { i, s ->
            val r = ui.hbox().apply { setPadding(0, ui.dp(9), 0, 0); gravity = android.view.Gravity.TOP }
            r.addView(ui.text("${i + 1}", 15f, p.link, 800))
            r.addView(ui.text(getString(s), 15f), LinearLayout.LayoutParams(0, -2, 1f).apply { marginStart = ui.dp(10) })
            how.addView(r)
        }
        b.addView(how)

        val c = ui.card(padV = 14)
        c.addView(ui.kicker(getString(R.string.watch_on_phone)))
        val found = ui.sub("", 14f).apply { setPadding(0, ui.dp(6), 0, 0) }
        c.addView(found)
        c.addView(ui.label(getString(R.string.watch_code)))
        val code = ui.field("", "123456", number = true).apply { filters = arrayOf(InputFilter.LengthFilter(6)) }
        c.addView(code)
        // the addresses by hand, for a network that does not carry the watch's announcements
        val hand = ui.vbox().apply { visibility = View.GONE }
        hand.addView(ui.label(getString(R.string.watch_pair_at)))
        val pairAt = ui.field("", "192.168.1.20:41234", ltr = true)
        hand.addView(pairAt)
        hand.addView(ui.label(getString(R.string.watch_at)))
        val at = ui.field("", "192.168.1.20:37123", ltr = true)
        hand.addView(at)
        c.addView(hand)
        c.addView(ui.text(getString(R.string.watch_by_hand), 13f, p.link, 700).apply {
            setPadding(0, ui.dp(12), 0, ui.dp(4))
            setOnClickListener { hand.visibility = if (hand.visibility == View.VISIBLE) View.GONE else View.VISIBLE }
        })
        val said = ui.text("", 15f, p.ink, 700).apply { setPadding(0, ui.dp(8), 0, ui.dp(8)); visibility = View.GONE }
        var retry: View? = null

        fun tell(t: String, color: Int) { said.text = t; said.setTextColor(color); said.visibility = View.VISIBLE }

        fun go(pair: Boolean, replace: Boolean = false) {
            if (working) return
            val digits = code.text.toString().trim()
            val pa = if (pairAt.text.isBlank()) finder.pairing() else WatchInstall.address(pairAt.text.toString())
            val to = if (at.text.isBlank()) null else WatchInstall.address(at.text.toString())
            when {
                pair && digits.length != 6 -> return tell(getString(R.string.watch_need_code), p.bad)
                (pairAt.text.isNotBlank() && pa == null) || (at.text.isNotBlank() && to == null) ->
                    return tell(getString(R.string.watch_bad_address), p.bad)
                pair && pa == null -> { hand.visibility = View.VISIBLE; return tell(getString(R.string.watch_not_found), p.bad) }
            }
            working = true
            retry?.visibility = View.GONE
            val app = applicationContext
            Thread({
                var text: String
                var color = p.bad
                var other = false
                try {
                    WatchInstall.run(app, if (pair) digits else null, pa, to, finder, replace) { step, pct ->
                        main.post { if (working) tell(stepText(step, pct), p.ink) }
                    }
                    text = getString(R.string.watch_done)
                    color = p.okFg
                    WearSync.push(app, force = true)
                } catch (e: WatchInstall.Failed) {
                    Log.w("Armonico", "watch install: ${e.why} ${e.message}")
                    text = whyText(e)
                    other = e.why == WatchInstall.Why.OTHER_KEY
                } catch (e: Throwable) {
                    Log.w("Armonico", "watch install", e)
                    text = getString(R.string.watch_failed, e.message ?: e.javaClass.simpleName)
                }
                main.post {
                    working = false
                    code.setText("")                      // a code works once
                    tell(text, color)
                    retry?.visibility = if (other) View.VISIBLE else View.GONE
                }
            }, "watch-install").start()
        }

        c.addView(said)
        c.addView(ui.button(getString(R.string.watch_go), Btn.GOLD, wide = true) { go(pair = true) },
            ui.matchW().apply { topMargin = ui.dp(6) })
        c.addView(ui.button(getString(R.string.watch_again), Btn.GHOST, wide = true) { go(pair = false) },
            ui.matchW().apply { topMargin = ui.dp(8) })
        retry = ui.button(getString(R.string.watch_replace), Btn.RED, wide = true) { go(pair = false, replace = true) }
            .apply { visibility = View.GONE }
        c.addView(retry, ui.matchW().apply { topMargin = ui.dp(8) })
        c.addView(ui.sub(getString(R.string.watch_after), 13f).apply { setPadding(0, ui.dp(10), 0, 0) })
        b.addView(c)

        repaint = {
            val x = finder.pairing()
            found.text = if (x != null) getString(R.string.watch_found, "\u2066${x.first}\u2069") else getString(R.string.watch_looking)
            found.setTextColor(if (x != null) p.okFg else p.muted)
        }
        repaint()

        val scroll = ScrollView(this).apply { isFillViewport = true; setBackgroundColor(p.bg); fitsSystemWindows = true; addView(b) }
        setContentView(scroll)
        window.statusBarColor = p.head
        window.navigationBarColor = p.head
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            val bars = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (p.dark) 0 else bars, bars)
        } else if (!p.dark) {
            window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
        }
    }

    private fun stepText(s: WatchInstall.Step, pct: Int) = when (s) {
        WatchInstall.Step.PAIR -> getString(R.string.watch_st_pair)
        WatchInstall.Step.FIND, WatchInstall.Step.CONNECT -> getString(R.string.watch_st_connect)
        WatchInstall.Step.CHECK -> getString(R.string.watch_st_check)
        // sent whole, the watch still installs it for a few seconds
        WatchInstall.Step.SEND -> if (pct < 100) getString(R.string.watch_st_send, pct) else getString(R.string.watch_st_install)
        WatchInstall.Step.DONE -> getString(R.string.watch_done)
    }

    private fun whyText(e: WatchInstall.Failed) = when (e.why) {
        WatchInstall.Why.CODE -> getString(R.string.watch_e_code)
        WatchInstall.Why.NO_ADDRESS -> getString(R.string.watch_e_address)
        WatchInstall.Why.NOT_PAIRED -> getString(R.string.watch_e_pair)
        WatchInstall.Why.NO_ANSWER -> getString(R.string.watch_e_answer)
        WatchInstall.Why.NOT_A_WATCH -> getString(R.string.watch_e_kind)
        WatchInstall.Why.OTHER_KEY -> getString(R.string.watch_e_key)
        WatchInstall.Why.NO_SPACE -> getString(R.string.watch_e_space)
        WatchInstall.Why.REFUSED -> getString(R.string.watch_failed, e.message ?: "")
    }
}
