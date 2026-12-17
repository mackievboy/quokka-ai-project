package com.quokka.foodtruck

import android.media.MediaPlayer
import com.facebook.react.bridge.LifecycleEventListener
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod

class CarolAudioModule(
  private val reactContext: ReactApplicationContext,
) : ReactContextBaseJavaModule(reactContext), LifecycleEventListener {

  private var mediaPlayer: MediaPlayer? = null
  private var muted: Boolean = false
  private var currentVolume: Float = 0.4f

  init {
    reactContext.addLifecycleEventListener(this)
  }

  override fun getName(): String = "CarolAudioModule"

  @Synchronized
  private fun releasePlayer() {
    val player = mediaPlayer ?: return
    mediaPlayer = null
    try {
      if (player.isPlaying) {
        player.stop()
      }
    } catch (_: Throwable) {
      // Ignore state errors during stop
    }
    try {
      player.release()
    } catch (_: Throwable) {
      // Ignore release errors
    }
  }

  @ReactMethod
  @Synchronized
  fun play(volume: Double) {
    releasePlayer()
    currentVolume = volume.toFloat().coerceIn(0f, 1f)
    muted = false
    val resId = reactContext.resources.getIdentifier(
      "truku_christmas_carol_30s",
      "raw",
      reactContext.packageName,
    )
    if (resId == 0) return
    val player = MediaPlayer.create(reactContext, resId) ?: return
    player.isLooping = false
    player.setVolume(currentVolume, currentVolume)
    player.setOnCompletionListener {
      releasePlayer()
    }
    player.setOnErrorListener { _, _, _ ->
      releasePlayer()
      true
    }
    mediaPlayer = player
    try {
      player.start()
    } catch (_: Throwable) {
      releasePlayer()
    }
  }

  @ReactMethod
  @Synchronized
  fun setMuted(nextMuted: Boolean, volume: Double) {
    muted = nextMuted
    currentVolume = volume.toFloat().coerceIn(0f, 1f)
    val effective = if (muted) 0f else currentVolume
    try {
      mediaPlayer?.setVolume(effective, effective)
    } catch (_: Throwable) {
      // Ignore if player already released
    }
  }

  @ReactMethod
  @Synchronized
  fun stop() {
    releasePlayer()
  }

  override fun onHostResume() {
    // Do not auto-resume after leaving foreground
  }

  override fun onHostPause() {
    releasePlayer()
  }

  override fun onHostDestroy() {
    releasePlayer()
  }

  override fun invalidate() {
    releasePlayer()
    reactContext.removeLifecycleEventListener(this)
    super.invalidate()
  }
}
