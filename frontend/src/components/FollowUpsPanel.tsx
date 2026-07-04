import { useEffect, useRef, useState } from 'react'
import { Check, CheckCircle2, Copy, Lightbulb, Loader2, RefreshCw, X } from 'lucide-react'
import toast from 'react-hot-toast'
import type { Question } from '../types'
import { useFollowUpSuggestions } from '../hooks/useFollowUpSuggestions'

interface FollowUpsPanelProps {
  question: Question | null
  onClose: () => void
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

const FollowUpsPanel = ({ question, onClose }: FollowUpsPanelProps) => {
  const isOpen = question != null
  const { status, data, error, regenerate, markUsed } = useFollowUpSuggestions(
    isOpen ? question!.question_id : null,
  )

  const panelRef = useRef<HTMLDivElement>(null)
  const previouslyFocusedRef = useRef<HTMLElement | null>(null)
  const [markingIds, setMarkingIds] = useState<Set<string>>(new Set())

  useEffect(() => {
    if (!isOpen) return

    previouslyFocusedRef.current = document.activeElement as HTMLElement | null

    const focusInitial = () => {
      const focusables = panelRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
      focusables?.[0]?.focus()
    }
    const rafId = window.requestAnimationFrame(focusInitial)

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        onClose()
        return
      }

      if (event.key !== 'Tab' || !panelRef.current) return

      const items = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ).filter((el) => !el.hasAttribute('disabled'))
      if (items.length === 0) {
        event.preventDefault()
        return
      }

      const first = items[0]
      const last = items[items.length - 1]
      const active = document.activeElement as HTMLElement | null

      if (event.shiftKey && (active === first || !panelRef.current.contains(active))) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && active === last) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    return () => {
      window.cancelAnimationFrame(rafId)
      document.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = previousOverflow
      previouslyFocusedRef.current?.focus?.()
    }
  }, [isOpen, onClose])

  if (!isOpen || !question) return null

  const handleCopy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      toast.success('Copied')
    } catch {
      toast.error('Copy failed')
    }
  }

  const handleMarkUsed = async (followUpId: string) => {
    setMarkingIds((prev) => new Set(prev).add(followUpId))
    try {
      await markUsed(followUpId)
      toast.success('Marked used')
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed'
      toast.error(message)
    } finally {
      setMarkingIds((prev) => {
        const next = new Set(prev)
        next.delete(followUpId)
        return next
      })
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="follow-ups-title"
      onMouseDown={onClose}
    >
      <aside
        ref={panelRef}
        className="panel flex h-full w-full max-w-md flex-col overflow-hidden rounded-none border-y-0 border-r-0 shadow-float"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="shrink-0 border-b border-zinc-800 bg-[#09090b]">
          <div className="flex items-start justify-between gap-3 px-5 py-4">
            <div className="flex min-w-0 items-start gap-3">
              <div className="home-card-icon mt-0.5 shrink-0">
                <Lightbulb className="h-4 w-4" strokeWidth={1.75} />
              </div>
              <div className="min-w-0">
                <p className="eyebrow">Suggestions</p>
                <h2 id="follow-ups-title" className="text-base font-semibold text-zinc-50">
                  Follow-ups
                </h2>
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="btn-secondary shrink-0 px-2.5 py-2"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="border-t border-zinc-800 px-5 py-3">
            <p className="line-clamp-2 text-sm text-zinc-400">{question.question_text}</p>
          </div>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-5">
          {status === 'loading' && (
            <div className="flex flex-col items-center gap-3 py-16 text-center" role="status">
              <Loader2 className="h-6 w-6 animate-spin text-zinc-500" />
              <p className="text-sm text-zinc-500">Generating...</p>
            </div>
          )}

          {status === 'error' && (
            <div className="panel-inset p-5 text-center" role="alert">
              <p className="mb-4 text-sm text-rose-300">{error ?? 'Something went wrong'}</p>
              <button type="button" onClick={regenerate} className="btn-secondary text-xs">
                <RefreshCw className="h-3.5 w-3.5" />
                Retry
              </button>
            </div>
          )}

          {status === 'success' && data && (
            <>
              {data.follow_ups.length === 0 ? (
                <div className="panel-inset border-dashed px-6 py-12 text-center text-sm text-zinc-500">
                  No suggestions
                </div>
              ) : (
                <ul className="space-y-3">
                  {data.follow_ups.map((item) => {
                    const isMarking = markingIds.has(item.id)
                    return (
                      <li
                        key={item.id}
                        className={`panel-inset p-4 ${item.used ? 'border-emerald-900/40' : ''}`}
                      >
                        <div className="mb-3 flex items-start justify-between gap-3">
                          <p className={`text-sm leading-relaxed ${item.used ? 'text-zinc-500' : 'text-zinc-200'}`}>
                            {item.text}
                          </p>
                          {item.used && (
                            <span className="chip shrink-0 border-emerald-900/50 text-emerald-400">
                              <Check className="h-3 w-3" />
                              Used
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void handleCopy(item.text)}
                            className="btn-secondary py-1.5 text-xs"
                          >
                            <Copy className="h-3.5 w-3.5" />
                            Copy
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleMarkUsed(item.id)}
                            disabled={item.used || isMarking}
                            className="btn-primary py-1.5 text-xs disabled:opacity-45"
                          >
                            {isMarking ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <CheckCircle2 className="h-3.5 w-3.5" />
                            )}
                            {item.used ? 'Used' : 'Mark used'}
                          </button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}

              <div className="border-t border-zinc-800 pt-4">
                <button type="button" onClick={regenerate} className="btn-secondary w-full text-xs">
                  <RefreshCw className="h-3.5 w-3.5" />
                  Regenerate
                </button>
              </div>
            </>
          )}
        </div>
      </aside>
    </div>
  )
}

export default FollowUpsPanel
