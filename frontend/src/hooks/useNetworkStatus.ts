import { useEffect, useState } from 'react'

function readBrowserOnlineState(): boolean {
  if (typeof globalThis === 'undefined') return true
  const nav = (globalThis as { navigator?: { onLine?: boolean } }).navigator
  return typeof nav?.onLine === 'boolean' ? nav.onLine : true
}

export function useNetworkStatus() {
  const [isOnline, setIsOnline] = useState<boolean>(readBrowserOnlineState)

  useEffect(() => {
    const target = globalThis as {
      addEventListener?: (type: string, listener: () => void) => void
      removeEventListener?: (type: string, listener: () => void) => void
    }
    if (typeof target.addEventListener !== 'function' || typeof target.removeEventListener !== 'function') return
    const handleOnline = () => setIsOnline(true)
    const handleOffline = () => setIsOnline(false)
    target.addEventListener('online', handleOnline)
    target.addEventListener('offline', handleOffline)
    setIsOnline(readBrowserOnlineState())
    return () => {
      target.removeEventListener?.('online', handleOnline)
      target.removeEventListener?.('offline', handleOffline)
    }
  }, [])

  return { isOnline, isOffline: !isOnline }
}
