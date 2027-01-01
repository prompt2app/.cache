package dev.prompt2app.screenrec

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.MediaMuxer
import android.media.MediaRecorder
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.MediaStore
import android.util.DisplayMetrics
import android.view.Display
import java.io.File
import java.nio.ByteBuffer

/**
 * Records the screen into an MP4 (H.264 + AAC), also while other apps are in front. Android demands, in this order: the system's
 * question (createScreenCaptureIntent, its answer can be used once), a foreground service of type mediaProjection with a
 * notification, and only then the MediaProjection.
 */
class ScreenRecordService : Service() {
    companion object {
        private const val CHANNEL = "screen-recording"
        private const val STOP = "stop"
        private val main = Handler(Looper.getMainLooper())
        @Volatile var running = false
            private set
        @Volatile private var recorder: Recorder? = null
        private var onStarted: ((String?) -> Unit)? = null
        private var onEnded: ((String?, String?) -> Unit)? = null

        /** [onStarted] gets null or an error; [onEnded] the file's path or an error, whoever ended it. Both on the main thread. */
        fun start(
            context: Context, resultCode: Int, data: Intent, sound: Boolean, mic: Boolean, gallery: Boolean,
            onStarted: (String?) -> Unit, onEnded: (String?, String?) -> Unit,
        ) {
            this.onStarted = onStarted
            this.onEnded = onEnded
            running = true
            val i = Intent(context, ScreenRecordService::class.java)
                .putExtra("code", resultCode).putExtra("data", data).putExtra("sound", sound).putExtra("mic", mic).putExtra("gallery", gallery)
            if (Build.VERSION.SDK_INT >= 26) context.startForegroundService(i) else context.startService(i)
        }

        fun stop() {
            recorder?.stop = true
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    @Suppress("DEPRECATION")
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent == null || intent.action == STOP) {
            Companion.stop()
            return START_NOT_STICKY
        }
        val (sound, mic) = intent.getBooleanExtra("sound", false) to intent.getBooleanExtra("mic", false)
        try {
            show(sound || mic)
            val data = intent.getParcelableExtra<Intent>("data") ?: error("没有允许录屏")
            val projection = (getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager)
                .getMediaProjection(intent.getIntExtra("code", 0), data) ?: error("没有允许录屏")
            val dir = File(applicationInfo.dataDir, "captures").apply { mkdirs() }
            val file = File(dir, "${System.currentTimeMillis()}.mp4")
            val r = Recorder(this, projection, file, sound, mic)
            recorder = r
            Thread({
                val error = runCatching { r.record { main.post { onStarted?.invoke(null); onStarted = null } } }.exceptionOrNull()
                if (error == null && intent.getBooleanExtra("gallery", true)) runCatching { toGallery(file) }
                main.post { end(file, error) }
            }, "screen-recorder").start()
        } catch (e: Exception) {
            end(null, e)
        }
        return START_NOT_STICKY
    }

    private fun end(file: File?, error: Throwable?) {
        recorder = null
        running = false
        if (error != null) file?.delete()
        val text = error?.let { it.message ?: it.toString() }
        val started = onStarted
        onStarted = null
        if (started != null) started(text ?: "录屏没有开始") else onEnded?.invoke(if (error == null) file?.path else null, text?.let { "录屏没有保存成功：$it" })
        if (Build.VERSION.SDK_INT >= 24) stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun show(audio: Boolean) {
        val manager = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        val b = if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(NotificationChannel(CHANNEL, "录屏", NotificationManager.IMPORTANCE_LOW))
            Notification.Builder(this, CHANNEL)
        } else {
            @Suppress("DEPRECATION") Notification.Builder(this)
        }
        val stop = PendingIntent.getService(this, 1, Intent(this, javaClass).setAction(STOP), PendingIntent.FLAG_IMMUTABLE)
        @Suppress("DEPRECATION")
        val n = b.setSmallIcon(android.R.drawable.presence_video_online).setContentTitle("正在录屏").setContentText("点这里停止并保存")
            .setOngoing(true).setUsesChronometer(true).setContentIntent(stop).build() // not a button: it is hidden while the notification is folded
        when {
            // The microphone type keeps the sound when another app is in front; it needs the granted permission.
            Build.VERSION.SDK_INT >= 30 && audio ->
                startForeground(71, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION or ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
            Build.VERSION.SDK_INT >= 29 -> startForeground(71, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
            else -> startForeground(71, n)
        }
    }

    /** Movies/<app name> in the gallery; below Android 10 that needs a storage permission, so it is left out. */
    private fun toGallery(file: File) {
        if (Build.VERSION.SDK_INT < 29) return
        val v = ContentValues().apply {
            put(MediaStore.Video.Media.DISPLAY_NAME, file.name)
            put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
            put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_MOVIES}/${applicationInfo.loadLabel(packageManager)}")
            put(MediaStore.Video.Media.IS_PENDING, 1)
        }
        val uri = contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, v) ?: return
        contentResolver.openOutputStream(uri)?.use { o -> file.inputStream().use { it.copyTo(o) } }
        contentResolver.update(uri, ContentValues().apply { put(MediaStore.Video.Media.IS_PENDING, 0) }, null, null)
    }
}

private const val RATE = 48000

/** 48 kHz stereo from one source. [end] is the position after the last sample, counted from the start of the recording. */
private class Track(val source: AudioRecord) {
    private val buf = ShortArray(RATE / 5 * 2)
    private val samples = ArrayDeque<ShortArray>()
    private var head = 0
    private var begin = 0L
    private var end = 0L
    private var got = 0L
    private val stamp = AudioTimestamp()

    /** [start]: when the recording began, ns of System.nanoTime. */
    fun read(start: Long) {
        while (true) {
            val n = source.read(buf, 0, buf.size, AudioRecord.READ_NON_BLOCKING)
            if (n <= 0) return
            val now = (System.nanoTime() - start) * RATE / 1_000_000_000
            // When the sound was really taken; reading it comes later.
            val known = source.getTimestamp(stamp, AudioTimestamp.TIMEBASE_MONOTONIC) == AudioRecord.SUCCESS
            val from = minOf(now - n / 2, if (known) (stamp.nanoTime - start) * RATE / 1_000_000_000 + got - stamp.framePosition else Long.MAX_VALUE)
            got += n / 2
            if (from + n / 2 <= 0) continue
            // No data came for a while: keep the time, or the sound runs ahead of the picture. The other way round: drop some.
            if (from > end + RATE / 30) add(ShortArray(((from - end) * 2).toInt()))
            val late = if (end > from + RATE / 30) minOf(end - from, n / 2L).toInt() else 0
            if (late < n / 2) add(buf.copyOfRange(late * 2, n))
        }
    }

    private fun add(s: ShortArray) {
        samples.addLast(s)
        end += s.size / 2
    }

    fun mix(into: IntArray, from: Long) {
        for (i in 0 until into.size / 2) {
            if (from + i < begin) continue
            val s = samples.firstOrNull() ?: break
            into[i * 2] += s[head].toInt()
            into[i * 2 + 1] += s[head + 1].toInt()
            head += 2
            begin++
            if (head >= s.size) { samples.removeFirst(); head = 0 }
        }
        if (samples.isEmpty()) { begin = maxOf(begin, from + into.size / 2); end = maxOf(end, begin) }
    }
}

private class Recorder(
    private val context: Context, private val projection: MediaProjection, file: File, private val sound: Boolean, private val mic: Boolean,
) {
    @Volatile var stop = false
    private val muxer = MediaMuxer(file.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
    private val info = MediaCodec.BufferInfo()
    private val waiting = ArrayList<Triple<Boolean, ByteArray, MediaCodec.BufferInfo>>()
    private var videoTrack = -1
    private var audioTrack = -1
    private var muxing = false
    private var zero = -1L // the time of the first picture, µs of System.nanoTime

    fun record(started: () -> Unit) {
        var display: VirtualDisplay? = null
        var video: MediaCodec? = null
        var audio: MediaCodec? = null
        val tracks = ArrayList<Track>()
        try {
            val (w, h, dpi) = size()
            val v = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC).also { video = it }
            val caps = v.codecInfo.getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC).videoCapabilities!!
            val vw = w / caps.widthAlignment * caps.widthAlignment
            val vh = h / caps.heightAlignment * caps.heightAlignment
            v.configure(MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, vw, vh).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                setInteger(MediaFormat.KEY_BIT_RATE, (vw * vh * 5).coerceIn(3_000_000, 16_000_000))
                setInteger(MediaFormat.KEY_FRAME_RATE, 30)
                if (Build.VERSION.SDK_INT >= 29) setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, 30f) // screens send 60 and more
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
                setLong(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER, 100_000) // a still screen sends no pictures
            }, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            val surface = v.createInputSurface()
            v.start()
            if (sound || mic) {
                audio = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC).apply {
                    configure(MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, RATE, 2).apply {
                        setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
                        setInteger(MediaFormat.KEY_BIT_RATE, 160_000)
                    }, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                    start()
                }
            }
            // Required before createVirtualDisplay since Android 14. Also called when the user ends it from the status bar.
            projection.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() { stop = true }
            }, Handler(Looper.getMainLooper()))
            display = projection.createVirtualDisplay("screen", vw, vh, dpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, surface, null, null)
            if (sound) tracks += Track(playing())
            if (mic) tracks += Track(microphone())
            tracks.forEach { it.source.startRecording() }
            val start = System.nanoTime()
            val begin = start / 1000
            started()

            var fed = 0L
            fun feed(to: Long) {
                while (audio != null && fed + 1024 <= to) {
                    val i = audio!!.dequeueInputBuffer(0)
                    if (i < 0) return
                    val mix = IntArray(2048)
                    tracks.forEach { it.mix(mix, fed) }
                    val b = audio!!.getInputBuffer(i)!!.also { it.clear() }
                    mix.forEach { b.putShort(it.coerceIn(-32768, 32767).toShort()) }
                    audio!!.queueInputBuffer(i, 0, 4096, begin + fed * 1_000_000 / RATE, 0)
                    fed += 1024
                }
            }
            fun now() = (System.nanoTime() / 1000 - begin) * RATE / 1_000_000
            while (!stop) {
                tracks.forEach { it.read(start) }
                feed(now() - RATE / 5) // a fifth of a second behind: the sound of this moment has arrived
                drain(v, true)
                audio?.let { drain(it, false) }
                Thread.sleep(8)
            }
            val last = System.nanoTime() / 1000
            val until = now() + RATE / 5
            while (now() < until) { tracks.forEach { it.read(start) }; feed(now() - RATE / 5); audio?.let { drain(it, false) }; Thread.sleep(8) }
            v.signalEndOfInputStream()
            finish(v, true)
            audio?.let { a ->
                val i = a.dequeueInputBuffer(500_000)
                if (i >= 0) a.queueInputBuffer(i, 0, 0, begin + fed * 1_000_000 / RATE, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
                finish(a, false)
            }
            check(muxing) { "没有录到画面" }
            // An empty last sample gives the last picture its length, else a still screen makes the video too short.
            info.set(0, 0, last - zero, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
            runCatching { muxer.writeSampleData(videoTrack, ByteBuffer.allocate(0), info) }
            muxer.stop()
        } finally {
            tracks.forEach { runCatching { it.source.stop() }; it.source.release() }
            display?.release()
            listOfNotNull(video, audio).forEach { runCatching { it.stop() }; it.release() }
            runCatching { muxer.release() }
            projection.stop()
        }
    }

    private fun finish(c: MediaCodec, isVideo: Boolean) {
        val until = System.nanoTime() + 3_000_000_000
        while (!drain(c, isVideo) && System.nanoTime() < until) Thread.sleep(4)
    }

    /** Takes what the encoder has finished; true after its last packet. */
    private fun drain(c: MediaCodec, isVideo: Boolean): Boolean {
        while (true) {
            val i = c.dequeueOutputBuffer(info, 0)
            if (i == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                if (isVideo) videoTrack = muxer.addTrack(c.outputFormat) else audioTrack = muxer.addTrack(c.outputFormat)
                if (videoTrack >= 0 && (audioTrack >= 0 || !(sound || mic))) {
                    muxer.start()
                    muxing = true
                    waiting.forEach { (v, d, n) -> write(v, ByteBuffer.wrap(d), n) }
                    waiting.clear()
                }
                continue
            }
            if (i < 0) return false
            val last = info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0
            if (info.size > 0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0) {
                val b = c.getOutputBuffer(i)!!
                if (isVideo && zero < 0) zero = info.presentationTimeUs
                if (muxing) {
                    write(isVideo, b, info)
                } else {
                    val d = ByteArray(info.size)
                    b.position(info.offset)
                    b.get(d)
                    waiting += Triple(isVideo, d, MediaCodec.BufferInfo().apply { set(0, info.size, info.presentationTimeUs, info.flags) })
                }
            }
            c.releaseOutputBuffer(i, false)
            if (last) return true
        }
    }

    private fun write(isVideo: Boolean, b: ByteBuffer, n: MediaCodec.BufferInfo) {
        val t = n.presentationTimeUs - zero
        if (zero < 0 || t < 0) return // sound from before the first picture
        muxer.writeSampleData(if (isVideo) videoTrack else audioTrack, b, MediaCodec.BufferInfo().apply { set(n.offset, n.size, t, n.flags) })
    }

    /** The whole screen in real pixels, at most 1920 on the long side. */
    @Suppress("DEPRECATION")
    private fun size(): Triple<Int, Int, Int> {
        val m = DisplayMetrics()
        (context.getSystemService(Context.DISPLAY_SERVICE) as DisplayManager).getDisplay(Display.DEFAULT_DISPLAY).getRealMetrics(m)
        val k = minOf(1.0, 1920.0 / maxOf(m.widthPixels, m.heightPixels))
        return Triple((m.widthPixels * k).toInt(), (m.heightPixels * k).toInt(), m.densityDpi)
    }

    private val format = AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_IN_STEREO).build()

    // The caller has asked for RECORD_AUDIO.
    @SuppressLint("MissingPermission", "NewApi")
    private fun playing(): AudioRecord {
        val c = AudioPlaybackCaptureConfiguration.Builder(projection)
            .addMatchingUsage(AudioAttributes.USAGE_MEDIA).addMatchingUsage(AudioAttributes.USAGE_GAME).addMatchingUsage(AudioAttributes.USAGE_UNKNOWN).build()
        return AudioRecord.Builder().setAudioFormat(format).setBufferSizeInBytes(RATE * 4).setAudioPlaybackCaptureConfig(c).build()
    }

    @SuppressLint("MissingPermission")
    private fun microphone(): AudioRecord =
        AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.MIC).setAudioFormat(format).setBufferSizeInBytes(RATE * 4).build()
}
