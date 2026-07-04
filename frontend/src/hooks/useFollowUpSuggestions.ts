import { useCallback, useEffect, useRef, useState } from 'react'
import {
  generateFollowUps,
  listFollowUps,
  markFollowUpUsed,
} from '../api/client'
import type { FollowUpSuggestionsResponse } from '../types'

export type FollowUpStatus = 'idle' | 'loading' | 'success' | 'error'

export interface UseFollowUpSuggestionsResult {
  status: FollowUpStatus
  data: FollowUpSuggestionsResponse | null
  error: string | null
  regenerate: () => void
  markUsed: (followUpId: string) => Promise<void>
}

// Module-level cache so suggestions persist across panel open/close within
// the browser tab session. Cleared on full reload, on regenerate, or after a
// successful "mark as used" so the next open re-reads from the backend.
const sessionCache = new Map<string, FollowUpSuggestionsResponse>()

export function clearFollowUpsCache() {
  sessionCache.clear()
}

export function useFollowUpSuggestions(
  questionId: string | null,
): UseFollowUpSuggestionsResult {
  const [status, setStatus] = useState<FollowUpStatus>('idle')
  const [data, setData] = useState<FollowUpSuggestionsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  // Tracks the latest in-flight request so stale responses can't override
  // newer state if the user switches questions / regenerates rapidly.
  const requestSeqRef = useRef(0)

  const load = useCallback(async (id: string) => {
    const cached = sessionCache.get(id)
    if (cached) {
      setData(cached)
      setStatus('success')
      setError(null)
      return
    }

    const seq = ++requestSeqRef.current
    setStatus('loading')
    setError(null)

    try {
      // Try the persisted set first. If it's empty, generate a fresh one so
      // the presenter never sees an empty drawer on the very first open.
      let result = await listFollowUps(id)
      if (result.follow_ups.length === 0) {
        result = await generateFollowUps(id)
      }

      if (seq !== requestSeqRef.current) return
      sessionCache.set(id, result)
      setData(result)
      setStatus('success')
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      const message =
        err instanceof Error ? err.message : 'Failed to load follow-ups.'
      setError(message)
      setStatus('error')
    }
  }, [])

  useEffect(() => {
    if (!questionId) {
      requestSeqRef.current += 1
      setStatus('idle')
      setData(null)
      setError(null)
      return
    }
    void load(questionId)
  }, [questionId, load])

  const regenerate = useCallback(async () => {
    if (!questionId) return
    sessionCache.delete(questionId)

    const seq = ++requestSeqRef.current
    setStatus('loading')
    setError(null)

    try {
      const result = await generateFollowUps(questionId)
      if (seq !== requestSeqRef.current) return
      sessionCache.set(questionId, result)
      setData(result)
      setStatus('success')
    } catch (err) {
      if (seq !== requestSeqRef.current) return
      const message =
        err instanceof Error ? err.message : 'Failed to regenerate follow-ups.'
      setError(message)
      setStatus('error')
    }
  }, [questionId])

  const markUsed = useCallback(
    async (followUpId: string) => {
      if (!questionId) return

      const previous = data
      // Optimistic update: flip the badge immediately.
      setData((prev) =>
        prev
          ? {
              ...prev,
              follow_ups: prev.follow_ups.map((item) =>
                item.id === followUpId ? { ...item, used: true } : item,
              ),
            }
          : prev,
      )

      try {
        await markFollowUpUsed(followUpId)
        // Per spec: invalidate the session cache so the next open re-fetches
        // the persisted truth. Keep the in-memory data as-is for the open panel.
        sessionCache.delete(questionId)
      } catch (err) {
        // Rollback on failure.
        setData(previous)
        throw err
      }
    },
    [questionId, data],
  )

  return { status, data, error, regenerate, markUsed }
}
