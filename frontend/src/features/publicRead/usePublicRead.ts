import { useCallback, useEffect, useRef, useState } from 'react'

import {
  classifyPublicReadError,
  fetchPublicMenuPage,
  fetchPublicMenuPageWithCursorRecovery,
  fetchPublicStoreDetail,
  fetchPublicStorePage,
  fetchPublicStorePageWithCursorRecovery,
  type PublicReadErrorKind,
  type PublicStoreSearchQuery,
} from '../../api/publicRead.ts'
import type { PublicMenuItem, PublicStoreDetail, PublicStoreListItem } from '../../api/publicReadModels.ts'
import { appendUniquePublicStores } from '../publicReadPreview/state.ts'
import { createOfficialPublicReadRequester } from './runtime.ts'

export interface PublicReadListState {
  items: readonly PublicStoreListItem[]
  nextCursor: string | null
  loading: boolean
  loadingMore: boolean
  error: PublicReadErrorKind | null
  reload(): void
  loadMore(): void
}

export function usePublicStoreList(enabled: boolean, query: PublicStoreSearchQuery): PublicReadListState {
  const [items, setItems] = useState<readonly PublicStoreListItem[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(enabled)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<PublicReadErrorKind | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const generation = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const appliedQuery = useRef<PublicStoreSearchQuery>(query)

  const queryKey = JSON.stringify(query)

  useEffect(() => {
    if (!enabled) {
      controller.current?.abort()
      setItems([])
      setNextCursor(null)
      setLoading(false)
      setLoadingMore(false)
      setError(null)
      return
    }
    const token = ++generation.current
    controller.current?.abort()
    const nextController = new AbortController()
    controller.current = nextController
    appliedQuery.current = query
    setLoading(true)
    setLoadingMore(false)
    setError(null)
    setItems([])
    setNextCursor(null)
    void fetchPublicStorePage(query, createOfficialPublicReadRequester(nextController.signal)).then((page) => {
      if (generation.current !== token) return
      setItems(page.items)
      setNextCursor(page.nextCursor)
    }).catch((reason) => {
      const kind = classifyPublicReadError(reason).kind
      if (generation.current === token && kind !== 'cancelled') {
        setItems([])
        setNextCursor(null)
        setError(kind)
      }
    }).finally(() => {
      if (generation.current === token) setLoading(false)
    })
    return () => {
      nextController.abort()
      controller.current?.abort()
      generation.current += 1
    }
  }, [enabled, queryKey, reloadKey])

  const loadMore = useCallback(() => {
    if (!enabled || !nextCursor || loading || loadingMore) return
    const token = generation.current
    const cursor = nextCursor
    const nextController = new AbortController()
    controller.current = nextController
    setLoadingMore(true)
    setError(null)
    void fetchPublicStorePageWithCursorRecovery(
      { ...appliedQuery.current, cursor },
      createOfficialPublicReadRequester(nextController.signal),
    ).then(({ page, restartedFromFirstPage }) => {
      if (generation.current !== token) return
      setItems((current) => restartedFromFirstPage ? page.items : appendUniquePublicStores(current, page.items))
      setNextCursor(page.nextCursor)
    }).catch((reason) => {
      const kind = classifyPublicReadError(reason).kind
      if (generation.current === token && kind !== 'cancelled') setError(kind)
    }).finally(() => {
      if (generation.current === token) setLoadingMore(false)
    })
  }, [enabled, loading, loadingMore, nextCursor])

  return { items, nextCursor, loading, loadingMore, error, reload: () => setReloadKey((value) => value + 1), loadMore }
}

export interface PublicReadDetailState {
  detail: PublicStoreDetail | null
  menus: readonly PublicMenuItem[]
  nextMenuCursor: string | null
  loading: boolean
  loadingMore: boolean
  error: PublicReadErrorKind | null
  menuError: PublicReadErrorKind | null
  reload(): void
  loadMoreMenus(): void
}

export function usePublicStoreDetail(enabled: boolean, storeId: string): PublicReadDetailState {
  const [detail, setDetail] = useState<PublicStoreDetail | null>(null)
  const [menus, setMenus] = useState<readonly PublicMenuItem[]>([])
  const [nextMenuCursor, setNextMenuCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(enabled)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<PublicReadErrorKind | null>(null)
  const [menuError, setMenuError] = useState<PublicReadErrorKind | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const generation = useRef(0)
  const controller = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!enabled) {
      controller.current?.abort()
      setDetail(null)
      setMenus([])
      setNextMenuCursor(null)
      setLoading(false)
      setError(null)
      setMenuError(null)
      return
    }
    const token = ++generation.current
    controller.current?.abort()
    const nextController = new AbortController()
    controller.current = nextController
    const requester = createOfficialPublicReadRequester(nextController.signal)
    setLoading(true)
    setDetail(null)
    setError(null)
    setMenuError(null)
    setMenus([])
    setNextMenuCursor(null)
    void Promise.allSettled([
      fetchPublicStoreDetail(storeId, {}, requester),
      fetchPublicMenuPage(storeId, { limit: 20 }, requester),
    ]).then(([detailResult, menuResult]) => {
      if (generation.current !== token) return
      if (detailResult.status === 'rejected') {
        const kind = classifyPublicReadError(detailResult.reason).kind
        if (kind !== 'cancelled') setError(kind)
        return
      }
      setDetail(detailResult.value)
      if (menuResult.status === 'fulfilled') {
        setMenus(menuResult.value.items)
        setNextMenuCursor(menuResult.value.nextCursor)
      } else {
        const kind = classifyPublicReadError(menuResult.reason).kind
        if (kind !== 'cancelled') setMenuError(kind)
      }
    }).finally(() => {
      if (generation.current === token) setLoading(false)
    })
    return () => {
      nextController.abort()
      controller.current?.abort()
      generation.current += 1
    }
  }, [enabled, reloadKey, storeId])

  const loadMoreMenus = useCallback(() => {
    if (!enabled || !nextMenuCursor || loading || loadingMore) return
    const token = generation.current
    const nextController = new AbortController()
    controller.current = nextController
    setLoadingMore(true)
    setMenuError(null)
    void fetchPublicMenuPageWithCursorRecovery(
      storeId,
      { cursor: nextMenuCursor, limit: 20 },
      createOfficialPublicReadRequester(nextController.signal),
    ).then(({ page, restartedFromFirstPage }) => {
      if (generation.current !== token) return
      setMenus((current) => restartedFromFirstPage ? page.items : [...current, ...page.items.filter((item) => !current.some((existing) => existing.id === item.id))])
      setNextMenuCursor(page.nextCursor)
    }).catch((reason) => {
      const kind = classifyPublicReadError(reason).kind
      if (generation.current === token && kind !== 'cancelled') setMenuError(kind)
    }).finally(() => {
      if (generation.current === token) setLoadingMore(false)
    })
  }, [enabled, loading, loadingMore, nextMenuCursor, storeId])

  return { detail, menus, nextMenuCursor, loading, loadingMore, error, menuError, reload: () => setReloadKey((value) => value + 1), loadMoreMenus }
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function usePublicFavoriteStores(enabled: boolean, ids: readonly string[]) {
  const [items, setItems] = useState<readonly PublicStoreDetail[]>([])
  const [loading, setLoading] = useState(enabled)
  const [error, setError] = useState<PublicReadErrorKind | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const idKey = ids.filter((id) => UUID_PATTERN.test(id)).sort().join(',')

  useEffect(() => {
    if (!enabled) {
      setItems([])
      setLoading(false)
      setError(null)
      return
    }
    const publicIds = idKey ? idKey.split(',') : []
    if (publicIds.length === 0) {
      setItems([])
      setLoading(false)
      setError(null)
      return
    }
    const controller = new AbortController()
    const requester = createOfficialPublicReadRequester(controller.signal)
    setLoading(true)
    setError(null)
    void Promise.allSettled(publicIds.map((id) => fetchPublicStoreDetail(id, {}, requester))).then((results) => {
      if (controller.signal.aborted) return
      const fulfilled = results.flatMap((result) => result.status === 'fulfilled' ? [result.value] : [])
      setItems(fulfilled)
      const failure = results.find((result) => result.status === 'rejected')
      if (failure?.status === 'rejected') {
        const kind = classifyPublicReadError(failure.reason).kind
        if (kind !== 'not-found' && kind !== 'cancelled') setError(kind)
      }
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [enabled, idKey, reloadKey])

  return { items, loading, error, reload: () => setReloadKey((value) => value + 1) }
}

