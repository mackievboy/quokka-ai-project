import { useCallback, useEffect, useRef, useState } from 'react'
import { AppState, NativeModules, Platform } from 'react-native'

export const CAROL_DEFAULT_VOLUME = 0.4

interface NativeCarolAudioModule {
  play?: (volume: number) => void
  setMuted?: (muted: boolean, volume: number) => void
  stop?: () => void
}

function getNativeCarolModule(): NativeCarolAudioModule | null {
  if (Platform.OS !== 'android') return null
  const mod = (NativeModules as { CarolAudioModule?: NativeCarolAudioModule }).CarolAudioModule
  return mod && typeof mod.play === 'function' ? mod : null
}

export function useCarolAudio(active: boolean) {
  const [muted, setMuted] = useState(false)
  const [playing, setPlaying] = useState(false)
  const mutedRef = useRef(false)

  const stop = useCallback(() => {
    setPlaying(false)
    const native = getNativeCarolModule()
    if (native?.stop) {
      try { native.stop() } catch { /* ignore */ }
    }
  }, [])

  const start = useCallback(() => {
    stop()
    setMuted(false)
    mutedRef.current = false
    const native = getNativeCarolModule()
    if (native?.play) {
      try {
        native.play(CAROL_DEFAULT_VOLUME)
        setPlaying(true)
      } catch {
        setPlaying(false)
      }
    }
  }, [stop])

  const toggleMute = useCallback(() => {
    const nextMuted = !mutedRef.current
    mutedRef.current = nextMuted
    setMuted(nextMuted)
    const native = getNativeCarolModule()
    if (native?.setMuted) {
      try { native.setMuted(nextMuted, CAROL_DEFAULT_VOLUME) } catch { /* ignore */ }
    }
  }, [])

  useEffect(() => {
    if (!active) {
      stop()
      return
    }
    start()
    const subscription = AppState.addEventListener('change', (nextState) => {
      if (nextState !== 'active') stop()
    })
    return () => {
      subscription.remove()
      stop()
    }
  }, [active, start, stop])

  return { muted, playing, toggleMute, stop }
}
