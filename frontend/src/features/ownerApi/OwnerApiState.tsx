import { createContext, type PropsWithChildren, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { listOwnerStores, type OwnerStore } from '../../api/ownerAdJobs'
import { ApiClientError } from '../../api/client'
import { useAuthState } from '../auth/AuthState'
import { readOwnerApiMode } from './runtime'

interface OwnerApiStateValue {
  ownerApiMode: 'mock' | 'backend'
  refreshBackendOwnerStores: () => void
  backendOwnerStores: OwnerStore[]
  selectedBackendStoreId: string
  setSelectedBackendStoreId: (storeId: string) => void
  backendOwnerAccess: boolean
  backendOwnerLoading: boolean
  backendOwnerError: 'configuration' | 'authentication' | 'network' | 'timeout' | 'response' | null
}

const OwnerApiStateContext = createContext<OwnerApiStateValue | null>(null)

export function OwnerApiStateProvider({ children }: PropsWithChildren) {
  const auth = useAuthState()
  const ownerApiMode = readOwnerApiMode()
  const [result, setResult] = useState<{ accountId: string; stores: OwnerStore[] } | null>(null)
  const [preferredStoreId, setPreferredStoreId] = useState('')
  const accountId = auth.authProviderKind === 'supabase' && auth.authPhase === 'authenticated' ? auth.account?.id ?? null : null
  const hasUnauthenticatedAccount = Boolean(!accountId && auth.account)
  const getAccessTokenRef = useRef(auth.getAccessToken)
  getAccessTokenRef.current = auth.getAccessToken
  const [refreshVersion, setRefreshVersion] = useState(0)
  const refreshBackendOwnerStores = useCallback(() => { setResult(null); setLoading(true); setRefreshVersion(v => v + 1) }, [])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<OwnerApiStateValue['backendOwnerError']>(null)

  useEffect(() => {
    setPreferredStoreId('')
  }, [accountId])

  useEffect(() => {
    if (ownerApiMode !== 'backend' || !accountId) { setResult(null); setLoading(false); setError(ownerApiMode === 'backend' && hasUnauthenticatedAccount ? 'authentication' : null); return }
    const controller = new AbortController()
    setResult(null); setLoading(true); setError(null)
    void getAccessTokenRef.current().then(async (token) => {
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
  }, [accountId, hasUnauthenticatedAccount, ownerApiMode, refreshVersion])

  const stores = accountId && result?.accountId === accountId ? result.stores : []
  const isPendingStoreFetch = ownerApiMode === 'backend' && Boolean(accountId) && result?.accountId !== accountId && !error
  const effectiveLoading = loading || isPendingStoreFetch
  const selectedBackendStoreId = useMemo(() => {
    if (stores.length === 0) return ''
    return stores.some(store => store.id === preferredStoreId) ? preferredStoreId : (stores[0]?.id ?? '')
  }, [preferredStoreId, stores])
  const setSelectedBackendStoreId = useCallback((storeId: string) => {
    setPreferredStoreId(storeId)
  }, [])
  const value = useMemo<OwnerApiStateValue>(() => ({
    ownerApiMode,
    refreshBackendOwnerStores,
    backendOwnerStores: stores,
    selectedBackendStoreId,
    setSelectedBackendStoreId,
    backendOwnerAccess: ownerApiMode === 'backend' && Boolean(accountId) && !effectiveLoading && !error && stores.length > 0,
    backendOwnerLoading: effectiveLoading,
    backendOwnerError: error,
  }), [accountId, effectiveLoading, error, ownerApiMode, refreshBackendOwnerStores, selectedBackendStoreId, setSelectedBackendStoreId, stores])
  return <OwnerApiStateContext.Provider value={value}>{children}</OwnerApiStateContext.Provider>
}

export function useOwnerApiState() {
  const value = useContext(OwnerApiStateContext)
  if (!value) throw new Error('useOwnerApiState must be used inside OwnerApiStateProvider')
  return value
}
