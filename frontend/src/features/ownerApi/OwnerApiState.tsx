import { createContext, type PropsWithChildren, useCallback, useContext, useEffect, useMemo, useState } from 'react'

import { listOwnerStores, type OwnerStore } from '../../api/ownerAdJobs'
import { ApiClientError } from '../../api/client'
import { useAuthState } from '../auth/AuthState'
import { readOwnerApiMode } from './runtime'

interface OwnerApiStateValue {
  ownerApiMode: 'mock' | 'backend'
  refreshBackendOwnerStores: () => void
  backendOwnerStores: OwnerStore[]
  backendOwnerAccess: boolean
  backendOwnerLoading: boolean
  backendOwnerError: 'configuration' | 'authentication' | 'network' | 'timeout' | 'response' | null
}

const OwnerApiStateContext = createContext<OwnerApiStateValue | null>(null)

export function OwnerApiStateProvider({ children }: PropsWithChildren) {
  const auth = useAuthState()
  const ownerApiMode = readOwnerApiMode()
  const [result, setResult] = useState<{ accountId: string; stores: OwnerStore[] } | null>(null)
  const accountId = auth.authProviderKind === 'supabase' && auth.authPhase === 'authenticated' ? auth.account?.id ?? null : null
  const [refreshVersion, setRefreshVersion] = useState(0)
  const refreshBackendOwnerStores = useCallback(() => { setResult(null); setLoading(true); setRefreshVersion(v => v + 1) }, [])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<OwnerApiStateValue['backendOwnerError']>(null)

  useEffect(() => {
    if (ownerApiMode !== 'backend' || !accountId) { setResult(null); setLoading(false); setError(ownerApiMode === 'backend' && auth.account ? 'authentication' : null); return }
    const controller = new AbortController()
    setResult(null); setLoading(true); setError(null)
    void auth.getAccessToken().then(async (token) => {
      if (controller.signal.aborted) return
      if (!token) { setError('authentication'); return }
      const page = await listOwnerStores(token, { limit: 100, signal: controller.signal })
      if (!controller.signal.aborted) setResult({ accountId, stores: page.items })
    }).catch((caught) => {
      if (controller.signal.aborted) return
      if (caught instanceof ApiClientError) {
        setError(caught.kind === 'configuration' ? 'configuration' : caught.kind === 'timeout' ? 'timeout' : caught.kind === 'network' ? 'network' : caught.status === 401 ? 'authentication' : 'response')
      } else setError('response')
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [accountId, auth.account, auth.getAccessToken, ownerApiMode, refreshVersion])

  const stores = accountId && result?.accountId === accountId ? result.stores : []
  const value = useMemo<OwnerApiStateValue>(() => ({
    ownerApiMode,
    refreshBackendOwnerStores,
    backendOwnerStores: stores,
    backendOwnerAccess: ownerApiMode === 'backend' && Boolean(accountId) && !loading && !error && stores.length > 0,
    backendOwnerLoading: loading,
    backendOwnerError: error,
  }), [accountId, error, loading, ownerApiMode, refreshBackendOwnerStores, stores])
  return <OwnerApiStateContext.Provider value={value}>{children}</OwnerApiStateContext.Provider>
}

export function useOwnerApiState() {
  const value = useContext(OwnerApiStateContext)
  if (!value) throw new Error('useOwnerApiState must be used inside OwnerApiStateProvider')
  return value
}
