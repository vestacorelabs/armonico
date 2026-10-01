package org.vestacorelabs.armonico

import android.annotation.SuppressLint
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.util.Base64
import android.util.Log
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import org.json.JSONObject

/**
 * The lesson screen, from the engine on this phone, in a window of the app. It is the same page
 * as in a browser at the phone's address; here it is let in with the screen code by itself.
 */
class LessonsActivity : ComponentActivity() {
    private lateinit var web: WebView
    private var signedIn = false

    // the page's file boxes (a song, a picture, a backup to restore): Android's own picker, and always an answer,
    // or the page's box stays dead until the window is opened again
    private var asked: ValueCallback<Array<Uri>>? = null
    private val pickOne = registerForActivityResult(ActivityResultContracts.OpenDocument()) { u -> picked(listOfNotNull(u)) }
    private val pickMany = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { u -> picked(u) }
    private fun picked(uris: List<Uri>) {
        asked?.onReceiveValue(uris.toTypedArray())
        asked = null
    }

    // a file the page saves (a backup, a recording): it has it in memory, which a WebView cannot download, so it hands
    // it over (piano_game.py saveAs) and Android asks where to keep it
    private var saving: ByteArray? = null
    private val saveTo = registerForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        val data = saving
        saving = null
        if (uri != null && data != null) try {
            contentResolver.openOutputStream(uri)?.use { it.write(data) }
        } catch (e: Exception) { Log.w("Armonico", "save a file", e) }
    }

    private inner class Saver {
        @JavascriptInterface
        fun save(name: String, base64: String) {
            val data = try { Base64.decode(base64, Base64.DEFAULT) } catch (e: IllegalArgumentException) { return }
            runOnUiThread {
                saving = data
                try { saveTo.launch(name) } catch (e: Exception) { saving = null; Log.w("Armonico", "save a file", e) }
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val port = intent.getIntExtra("port", 8099)
        val code = intent.getStringExtra("code") ?: ""
        web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false     // the screen's piano sounds and clicks
            setBackgroundColor(0)
            addJavascriptInterface(Saver(), "ArmonicoApp")
            // without it every "are you sure?" of the page was answered no at once, and its file boxes did nothing
            webChromeClient = object : WebChromeClient() {
                override fun onShowFileChooser(view: WebView, answer: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                    asked?.onReceiveValue(null)
                    asked = answer
                    try {
                        (if (params.mode == FileChooserParams.MODE_OPEN_MULTIPLE) pickMany else pickOne).launch(arrayOf("*/*"))
                    } catch (e: Exception) {
                        picked(emptyList())
                    }
                    return true
                }
            }
            webViewClient = object : WebViewClient() {
                // only the lesson screen lives in this window; a link out of it opens in the browser
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    if (request.url.host == "127.0.0.1") return false
                    try { startActivity(Intent(Intent.ACTION_VIEW, request.url)) } catch (e: Exception) { }
                    return true
                }

                override fun onPageFinished(view: WebView, url: String) {
                    if (!signedIn && code.isNotEmpty()) {
                        signedIn = true
                        // the same request the screen's code box sends; the pass it answers with is kept
                        val body = JSONObject().put("code", code).toString()
                        view.evaluateJavascript(
                            "fetch('/code',{method:'POST',headers:{'Content-Type':'application/json'},body:'" +
                                body.replace("'", "\\'") + "'}).then(r=>{if(r.ok)location.reload()})", null)
                    }
                }
            }
            systemUiVisibility = View.SYSTEM_UI_FLAG_LAYOUT_STABLE
        }
        // Android 15 draws a window under the status bar and the navigation bar too: the page keeps clear of both
        setContentView(FrameLayout(this).apply { fitsSystemWindows = true; addView(web) })
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() { if (web.canGoBack()) web.goBack() else finish() }
        })
        web.loadUrl("http://127.0.0.1:$port/")
    }

    override fun onDestroy() {
        web.destroy()
        super.onDestroy()
    }
}
