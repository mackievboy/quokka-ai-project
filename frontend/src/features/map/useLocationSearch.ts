import { useEffect, useRef, useState } from 'react'

import { createLocationSearchGuard, parseLocationSearchPage, searchMockLocations, validateLocationSearchQuery, type LocationSearchItem, type LocationSearchKind, type LocationSearchRequest } from './locationSearch'

type SearchStatus = 'idle' | 'loading' | 'results' | 'empty' | 'error' | 'invalid' | 'unavailable'

export function useLocationSearch(backendMode: boolean, requester: LocationSearchRequest = searchMockLocations) {
  const [draft, setDraft] = useState('')
  const [kind, setKind] = useState<LocationSearchKind>('keyword')
  const [items, setItems] = useState<LocationSearchItem[]>([])
  const [nextPage, setNextPage] = useState<number | null>(null)
  const [status, setStatus] = useState<SearchStatus>('idle')
  const [loadingMore, setLoadingMore] = useState(false)
  const [failedPage, setFailedPage] = useState<number | null>(null)
  const [searchedQuery, setSearchedQuery] = useState('')
  const [validationError, setValidationError] = useState<string | null>(null)
  const guard = useRef(createLocationSearchGuard())
  const pendingPage = useRef<number | null>(null)

  const cancel = () => {
    guard.current.cancel()
    pendingPage.current = null
  }

  useEffect(() => () => { cancel() }, [])

  const reset = () => {
    cancel()
    setItems([])
    setNextPage(null)
    setFailedPage(null)
    setLoadingMore(false)
    setStatus('idle')
    setSearchedQuery('')
    setValidationError(null)
  }

  const changeDraft = (value: string) => { reset(); setDraft(value) }
  const changeKind = (value: LocationSearchKind) => { reset(); setKind(value) }

  const run = (query: string, searchKind: LocationSearchKind, page: number) => {
    if (pendingPage.current !== null) return
    const request = guard.current.start()
    pendingPage.current = page
    setFailedPage(null)
    if (page === 1) { setStatus('loading'); setItems([]); setNextPage(null) }
    else { setStatus('results'); setLoadingMore(true) }
    void requester(query, searchKind, page, request.signal).then((raw) => {
      if (!request.isCurrent()) return
      const result = parseLocationSearchPage(raw, page)
      setItems((previous) => page === 1 ? result.items : [...previous, ...result.items])
      setNextPage(result.next_page)
      setStatus(page === 1 && result.items.length === 0 ? 'empty' : 'results')
    }).catch(() => {
      if (!request.isCurrent()) return
      setFailedPage(page)
      setStatus('error')
    }).finally(() => {
      if (!request.isCurrent()) return
      pendingPage.current = null
      setLoadingMore(false)
    })
  }

  const submit = (input = draft) => {
    const { query, error } = validateLocationSearchQuery(input)
    cancel()
    setLoadingMore(false)
    setItems([])
    setNextPage(null)
    setSearchedQuery(query)
    setValidationError(error)
    if (error) { setStatus('invalid'); return }
    if (backendMode) { setStatus('unavailable'); return }
    run(query, kind, 1)
  }

  const loadMore = () => {
    if (status !== 'results' || nextPage === null || pendingPage.current !== null) return
    run(searchedQuery, kind, nextPage)
  }
  const retry = () => {
    if (status !== 'error' || failedPage === null || pendingPage.current !== null) return
    run(searchedQuery, kind, failedPage)
  }

  return { draft, kind, items, nextPage, status, loadingMore, validationError, changeDraft, changeKind, submit, loadMore, retry, reset }
}
