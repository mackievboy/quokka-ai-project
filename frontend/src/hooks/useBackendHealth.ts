import { useCallback, useEffect, useState } from 'react'

import { checkBackendConnection, type BackendConnectionState } from '../api/health'

export function useBackendHealth() {
  const [connection, setConnection] = useState<BackendConnectionState>({ state: 'checking' })

  const check = useCallback(async () => {
    setConnection({ state: 'checking' })
    setConnection(await checkBackendConnection())
  }, [])

  useEffect(() => {
    void check()
  }, [check])

  return { connection, check }
}
