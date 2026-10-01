package org.vestacorelabs.armonico

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.util.Log
import io.github.muntashirakon.adb.AbsAdbConnectionManager
import io.github.muntashirakon.adb.AdbPairingRequiredException
import io.github.muntashirakon.adb.AdbStream
import org.bouncycastle.asn1.ASN1EncodableVector
import org.bouncycastle.asn1.ASN1Integer
import org.bouncycastle.asn1.DERBitString
import org.bouncycastle.asn1.DERNull
import org.bouncycastle.asn1.DERSequence
import org.bouncycastle.asn1.pkcs.PKCSObjectIdentifiers
import org.bouncycastle.asn1.x500.X500Name
import org.bouncycastle.asn1.x509.AlgorithmIdentifier
import org.bouncycastle.asn1.x509.SubjectPublicKeyInfo
import org.bouncycastle.asn1.x509.Time
import org.bouncycastle.asn1.x509.V3TBSCertificateGenerator
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.net.Inet4Address
import java.net.NetworkInterface
import java.security.KeyFactory
import java.security.KeyPairGenerator
import java.security.PrivateKey
import java.security.Signature
import java.security.cert.Certificate
import java.security.cert.CertificateFactory
import java.security.spec.PKCS8EncodedKeySpec
import java.util.Date
import java.util.concurrent.TimeUnit

/**
 * The watch app installed from the phone, with no computer (25.12.2026). The watch's APK is inside the phone's
 * (app/build.gradle.kts, copyWatch), and it goes to the watch the way `adb install` sends it: over Wi-Fi, to the
 * watch's own Wireless debugging, paired once with the 6 digits the watch shows. The ADB protocol is libadb-android's.
 */
object WatchInstall {
    const val ASSET = "watch/armonico-watch.apk"
    private const val PKG = "org.vestacorelabs.armonico"

    enum class Step { PAIR, FIND, CONNECT, CHECK, SEND, DONE }

    /** Why it stopped. The screen says it in words (WatchInstallActivity). */
    enum class Why { CODE, NO_ADDRESS, NOT_PAIRED, NO_ANSWER, NOT_A_WATCH, OTHER_KEY, NO_SPACE, REFUSED }
    class Failed(val why: Why, detail: String = "") : Exception(detail)

    /** A build with no watch app inside (one made without android/wear) does not offer it. */
    fun bundled(ctx: Context) = try { ctx.assets.open(ASSET).close(); true } catch (e: IOException) { false }

    /** "192.168.1.20:37123" as the watch shows it, or null. */
    fun address(text: String): Pair<String, Int>? {
        val m = Regex("""^\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})\s*:\s*([0-9]{1,5})\s*$""").find(text) ?: return null
        val port = m.groupValues[2].toInt()
        if (port !in 1..65535 || m.groupValues[1].split('.').any { it.toInt() > 255 }) return null
        return m.groupValues[1] to port
    }

    /**
     * What a command on the watch answered. It never waits inside read(): in libadb 3.1.1 a stream that the watch closes
     * before its last words were read keeps the next read() waiting for good. So it looks what has come, and an answer
     * that ends with a line break and has been quiet for a moment is whole.
     */
    private fun answer(s: AdbStream, seconds: Int): String {
        val out = ByteArrayOutputStream()
        val buf = ByteArray(64 * 1024)
        val until = System.nanoTime() + seconds * 1_000_000_000L
        var quiet = 0
        try {
            while (System.nanoTime() < until) {
                if (s.available() > 0) {
                    out.write(buf, 0, s.read(buf, 0, buf.size).coerceAtLeast(0))
                    quiet = 0
                } else {
                    if (++quiet > 10 && out.size() > 0 && out.toByteArray().last() == '\n'.code.toByte()) break
                    Thread.sleep(50)
                }
            }
        } catch (e: IOException) { /* the watch closed it: what came is the whole answer */ }
        return out.toString("UTF-8").trim()
    }

    /**
     * Writing waits for the watch to take each piece, with no end. This lets go of it in two cases: the watch answered in
     * the middle and takes no more (no space), and then its words are kept; or it left the Wi-Fi, after 30 seconds.
     */
    private class Guard(private val s: AdbStream) : AutoCloseable {
        @Volatile var last = System.nanoTime()
        @Volatile var said = ""
        private val t = Thread({
            try {
                while (System.nanoTime() - last < 30_000_000_000L) {
                    Thread.sleep(300)
                    if (System.nanoTime() - last > 1_000_000_000L && s.available() > 0) { said = answer(s, 2); break }
                }
                s.close()
            } catch (e: Exception) { /* over, or already closed */ }
        }, "watch-guard").apply { isDaemon = true; start() }
        override fun close() = t.interrupt()
    }

    /**
     * Sends the APK over a link that is open. It asks first whether this is a watch: the two apps share one package
     * name, so on another phone with Wireless debugging on, the watch's app would replace the phone's.
     */
    fun install(open: (String) -> AdbStream, apk: File, replace: Boolean, say: (Step, Int) -> Unit) {
        say(Step.CHECK, 0)
        if ("watch" !in open("exec:getprop ro.build.characteristics").use { answer(it, 15) }) throw Failed(Why.NOT_A_WATCH)
        if (replace) open("exec:cmd package uninstall $PKG").use { answer(it, 60) }
        val size = apk.length()
        say(Step.SEND, 0)
        val said = open("exec:cmd package install -r -S $size").use { s ->
            var sent = 0L
            var shown = 0
            val guard = Guard(s)
            try {
                guard.use { apk.inputStream().use { file ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = file.read(buf)
                        if (n < 0) break
                        s.write(buf, 0, n)
                        guard.last = System.nanoTime()
                        sent += n
                        val pct = (sent * 100 / size).toInt()
                        if (pct != shown) { shown = pct; say(Step.SEND, pct) }
                    }
                    s.flush()
                } }
            } catch (e: IOException) {
                // refused in the middle (no space): the reason is in what it answered, when it answered
                val why = guard.said.ifEmpty { answer(s, 2) }
                if (why.isEmpty()) throw Failed(Why.NO_ANSWER, e.message ?: "")
                return@use why
            }
            answer(s, 180)
        }
        when {
            "Success" in said -> say(Step.DONE, 100)
            "UPDATE_INCOMPATIBLE" in said || "VERSION_DOWNGRADE" in said -> throw Failed(Why.OTHER_KEY, said)
            "INSUFFICIENT_STORAGE" in said || "not enough space" in said -> throw Failed(Why.NO_SPACE, said)
            said.isEmpty() -> throw Failed(Why.NO_ANSWER)
            else -> throw Failed(Why.REFUSED, said.lineSequence().first())
        }
    }

    /**
     * The whole of it, on a thread of its own. code and pairAt: the watch's "Pair new device" screen; null when the watch
     * was paired before. at: where Wireless debugging listens; null to look for it.
     */
    fun run(ctx: Context, code: String?, pairAt: Pair<String, Int>?, at: Pair<String, Int>?, finder: WatchFinder,
            replace: Boolean, say: (Step, Int) -> Unit) {
        WatchAdb(File(ctx.filesDir, "watch_adb")).use { adb ->
            var host = at?.first
            if (code != null) {
                val (h, p) = pairAt ?: throw Failed(Why.NO_ADDRESS)
                say(Step.PAIR, 0)
                val ok = try { adb.pair(h, p, code) } catch (e: Exception) {
                    if (e is java.net.ConnectException || e is java.net.SocketTimeoutException) throw Failed(Why.NO_ANSWER, e.message ?: "")
                    throw Failed(Why.CODE, e.message ?: "")
                }
                if (!ok) throw Failed(Why.CODE)
                host = h
            }
            say(Step.FIND, 0)
            // Wireless debugging listens on another port than the pairing, and tells it on the network
            var to = at
            val until = System.currentTimeMillis() + 8000
            while (to == null && System.currentTimeMillis() < until) {
                to = finder.connect(host)
                if (to == null) Thread.sleep(200)
            }
            val (h, p) = to ?: throw Failed(Why.NO_ADDRESS)
            say(Step.CONNECT, 0)
            try {
                if (!adb.connect(h, p)) throw Failed(Why.NO_ANSWER)
            } catch (e: AdbPairingRequiredException) {
                throw Failed(Why.NOT_PAIRED)
            } catch (e: IOException) {
                throw Failed(Why.NO_ANSWER, e.message ?: "")
            }
            // from the assets to a file: its size has to be said before the first byte
            val apk = File(ctx.cacheDir, "armonico-watch.apk")
            try {
                ctx.assets.open(ASSET).use { i -> apk.outputStream().use { i.copyTo(it) } }
                try { install({ adb.openStream(it) }, apk, replace, say) }
                catch (e: IOException) { throw Failed(Why.NO_ANSWER, e.message ?: "") }
            } finally { apk.delete() }
        }
    }
}

/** This app's ADB identity: a key and its certificate, made once and kept in the app's own folder. */
class WatchAdb(private val dir: File) : AbsAdbConnectionManager() {
    private val key: PrivateKey
    private val cert: Certificate

    init {
        setApi(30)                                  // the watch's, not this phone's: Wear OS 3 at the least
        setTimeout(15, TimeUnit.SECONDS)
        val k = File(dir, "key")
        val c = File(dir, "cert")
        if (!k.exists() || !c.exists()) make(k, c)
        key = KeyFactory.getInstance("RSA").generatePrivate(PKCS8EncodedKeySpec(k.readBytes()))
        cert = CertificateFactory.getInstance("X.509").generateCertificate(ByteArrayInputStream(c.readBytes()))
    }

    private fun make(k: File, c: File) {
        val pair = KeyPairGenerator.getInstance("RSA").apply { initialize(2048) }.generateKeyPair()
        val alg = AlgorithmIdentifier(PKCSObjectIdentifiers.sha256WithRSAEncryption, DERNull.INSTANCE)
        val name = X500Name("CN=Armonico")
        val now = System.currentTimeMillis()
        val body = V3TBSCertificateGenerator().apply {
            setSerialNumber(ASN1Integer(1))
            setIssuer(name)
            setSubject(name)
            setStartDate(Time(Date(now - 86_400_000L)))
            setEndDate(Time(Date(now + 20L * 365 * 86_400_000L)))
            setSignature(alg)
            setSubjectPublicKeyInfo(SubjectPublicKeyInfo.getInstance(pair.public.encoded))
        }.generateTBSCertificate()
        val sign = Signature.getInstance("SHA256withRSA").apply { initSign(pair.private); update(body.getEncoded("DER")) }.sign()
        dir.mkdirs()
        k.writeBytes(pair.private.encoded)
        // renamed when whole: a certificate cut in the middle would be found here at every start
        val part = File(dir, "cert.part")
        part.writeBytes(DERSequence(ASN1EncodableVector().apply { add(body); add(alg); add(DERBitString(sign)) }).getEncoded("DER"))
        part.renameTo(c)
    }

    override fun getPrivateKey() = key
    override fun getCertificate() = cert
    override fun getDeviceName() = "Armonico"
}

/**
 * What the watch says on the Wi-Fi while Wireless debugging is on: the pairing address (only while its "Pair new device"
 * screen is open) and the address to connect to. This phone's own Wireless debugging is passed over.
 */
class WatchFinder(ctx: Context, private val changed: () -> Unit) {
    private val nsd = ctx.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val pairing = LinkedHashMap<String, Pair<String, Int>>()
    private val open = LinkedHashMap<String, Pair<String, Int>>()
    private val waiting = ArrayDeque<Pair<NsdServiceInfo, Boolean>>()
    private var busy = false
    private val listeners = mutableListOf<NsdManager.DiscoveryListener>()

    /** Where a watch waits to be paired now: the last one found. */
    fun pairing(): Pair<String, Int>? = synchronized(this) { pairing.values.lastOrNull() }

    /** Where to connect: at the host given, or the only one there is. */
    fun connect(host: String?): Pair<String, Int>? = synchronized(this) {
        if (host != null) open.values.lastOrNull { it.first == host } else open.values.toSet().singleOrNull()
    }

    fun start() {
        if (listeners.isNotEmpty()) return
        look("_adb-tls-pairing._tcp", true)
        look("_adb-tls-connect._tcp", false)
    }

    fun stop() {
        listeners.forEach { try { nsd.stopServiceDiscovery(it) } catch (e: IllegalArgumentException) { } }
        listeners.clear()
        synchronized(this) { pairing.clear(); open.clear(); waiting.clear() }
    }

    private fun look(type: String, pair: Boolean) {
        val l = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(s: NsdServiceInfo) {
                synchronized(this@WatchFinder) { waiting.addLast(s to pair) }
                next()
            }
            override fun onServiceLost(s: NsdServiceInfo) {
                synchronized(this@WatchFinder) { (if (pair) pairing else open).remove(s.serviceName) }
                changed()
            }
            override fun onDiscoveryStarted(t: String) {}
            override fun onDiscoveryStopped(t: String) {}
            override fun onStartDiscoveryFailed(t: String, e: Int) { Log.w("Armonico", "watch: looking for $t failed: $e") }
            override fun onStopDiscoveryFailed(t: String, e: Int) {}
        }
        try { nsd.discoverServices(type, NsdManager.PROTOCOL_DNS_SD, l); listeners += l }
        catch (e: Exception) { Log.w("Armonico", "watch: ${e.message}") }
    }

    /** Android resolves one service at a time, and refuses a second one meanwhile. */
    @Suppress("DEPRECATION")
    private fun next() {
        val (s, pair) = synchronized(this) {
            if (busy) return
            val x = waiting.removeFirstOrNull() ?: return
            busy = true
            x
        }
        fun done() { synchronized(this) { busy = false }; next() }
        try {
            nsd.resolveService(s, object : NsdManager.ResolveListener {
                override fun onServiceResolved(r: NsdServiceInfo) {
                    val host = r.host
                    // IPv4 only: it is what the watch shows, and what the two addresses are matched by
                    if (host is Inet4Address && !mine(host.hostAddress)) {
                        synchronized(this@WatchFinder) {
                            val m = if (pair) pairing else open
                            m.remove(r.serviceName)
                            m[r.serviceName] = (host.hostAddress ?: "") to r.port
                        }
                        changed()
                    }
                    done()
                }
                override fun onResolveFailed(r: NsdServiceInfo, e: Int) = done()
            })
        } catch (e: Exception) { done() }
    }

    private fun mine(host: String?) = try {
        NetworkInterface.getNetworkInterfaces().toList().any { n -> n.inetAddresses.toList().any { it.hostAddress == host } }
    } catch (e: Exception) { false }
}
