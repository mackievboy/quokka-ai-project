import { useCallback, useEffect, useRef, useState } from 'react'
import { AppState } from 'react-native'

export const CAROL_DEFAULT_VOLUME = 0.4

function resolveWebAudioUri(): string | null {
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const asset = require('../../assets/audio/Truku_Christmas_Carol_30s.mp3') as string | { uri?: string; default?: string }
    if (typeof asset === 'string') return asset
    if (typeof asset?.uri === 'string') return asset.uri
    if (typeof asset?.default === 'string') return asset.default
    return null
  } catch {
    return null
  }
}

export function useCarolAudio(active: boolean) {
  const [muted, setMuted] = useState(false)
  const [playing, setPlaying] = useState(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const mutedRef = useRef(false)
  const activeRef = useRef(active)
  activeRef.current = active

  const stop = useCallback(() => {
    setPlaying(false)
    if (audioRef.current) {
      try {
        audioRef.current.pause()
        audioRef.current.currentTime = 0
      } catch { /* ignore */ }
      audioRef.current = null
    }
  }, [])

  const start = useCallback(() => {
    stop()
    setMuted(false)
    mutedRef.current = false
    if (typeof Audio === 'undefined') return
    const uri = resolveWebAudioUri()
    if (!uri) return
    try {
      const audio = new Audio(uri)
      audio.volume = CAROL_DEFAULT_VOLUME
      audio.loop = false
      audio.muted = false
      audio.addEventListener('ended', () => {
        setPlaying(false)
        if (audioRef.current === audio) audioRef.current = null
      })
      audioRef.current = audio
      const promise = audio.play()
      if (promise && typeof promise.then === 'function') {
        void promise.then(() => {
          if (activeRef.current && audioRef.current === audio) setPlaying(true)
        }).catch(() => {
          if (audioRef.current === audio) setPlaying(false)
        })
      } else {
        setPlaying(true)
      }
    } catch {
      setPlaying(false)
    }
  }, [stop])

  const toggleMute = useCallback(() => {
    const nextMuted = !mutedRef.current
    mutedRef.current = nextMuted
    setMuted(nextMuted)
    if (audioRef.current) {
      audioRef.current.muted = nextMuted
      audioRef.current.volume = CAROL_DEFAULT_VOLUME
      if (!nextMuted && audioRef.current.paused) {
        void audioRef.current.play().then(() => setPlaying(true)).catch(() => undefined)
      }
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
    const onVisibility = () => {
      if (typeof document !== 'undefined' && document.hidden) stop()
    }
    const onPageHide = () => stop()
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibility)
    if (typeof window !== 'undefined') window.addEventListener('pagehide', onPageHide)
    return () => {
      subscription.remove()
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibility)
      if (typeof window !== 'undefined') window.removeEventListener('pagehide', onPageHide)
      stop()
    }
  }, [active, start, stop])

  return { muted, playing, toggleMute, stop }
}
