import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { BookOpen, Loader2 } from 'lucide-react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { getAttendeeDigest, getAttendeeDigestByName } from '../api/client'
import type { AttendeeDigestResponse, AttendeeQuestionDigestItem } from '../types'
import { getAttendeeSessionId } from '../utils/attendeeSession'
import { useRoom } from '../hooks/useRoom'
import { MARKDOWN_COMPONENTS } from './markdownComponents'
import { AppHeader } from './ui/AppHeader'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

interface ParticipantLocationState {
  title?: string
  description?: string
}

function StatusPill({ status }: { status: AttendeeQuestionDigestItem['status'] }) {
  return (
    <span
      className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
        status === 'answered'
          ? 'bg-emerald-950/50 text-emerald-400'
          : 'bg-amber-950/40 text-amber-400'
      }`}
    >
      {status}
    </span>
  )
}

function QuestionDigestCard({ item }: { item: AttendeeQuestionDigestItem }) {
  return (
    <li className="panel-inset p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm text-zinc-200">{item.question_text}</p>
        <StatusPill status={item.status} />
      </div>

      {item.answer ? (
        <div className="mt-3 border-t border-zinc-800 pt-3">
          <p className="eyebrow mb-1">
            Answer{item.answered_by ? ` · ${item.answered_by}` : ''}
          </p>
          <p className="text-sm leading-relaxed text-zinc-300">{item.answer}</p>
        </div>
      ) : (
        <p className="mt-3 text-xs text-zinc-600">Still open when recap was generated</p>
      )}

      {item.related_slides.length > 0 && (
        <div className="mt-3 space-y-2">
          {item.related_slides.map((slide, idx) => (
            <blockquote
              key={`${slide.location}-${idx}`}
              className="border-l-2 border-zinc-700 pl-3 text-xs italic text-zinc-500"
            >
              {slide.location}: {slide.excerpt}
            </blockquote>
          ))}
        </div>
      )}
    </li>
  )
}

function SimpleQuestionCard({ item }: { item: AttendeeQuestionDigestItem }) {
  return (
    <li className="panel-inset p-3">
      <p className="text-sm text-zinc-300">{item.question_text}</p>
    </li>
  )
}

const AttendeeRecapView = () => {
  const { roomId: routeRoomId } = useParams<{ roomId: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const { participantName, setParticipantName } = useRoom()
  const state = location.state as ParticipantLocationState | null

  const roomId = routeRoomId ?? ''
  const sessionId = useMemo(() => getAttendeeSessionId(roomId), [roomId])

  const [digest, setDigest] = useState<AttendeeDigestResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [nameInput, setNameInput] = useState(participantName ?? '')
  const [needsName, setNeedsName] = useState(false)
  const [isSubmittingName, setIsSubmittingName] = useState(false)

  const fetchBySession = async (id: string) => {
    setLoading(true)
    setError(null)
    try {
      const data = await getAttendeeDigest(roomId, id)
      setDigest(data)
      setNeedsName(false)
    } catch (fetchError) {
      const message =
        fetchError instanceof Error ? fetchError.message : 'Failed to load recap'
      setError(message)
    } finally {
      setLoading(false)
    }
  }

  const fetchByName = async (displayName: string) => {
    setLoading(true)
    setError(null)
    try {
      const data = await getAttendeeDigestByName(roomId, displayName)
      setDigest(data)
      setNeedsName(false)
      setParticipantName(displayName)
    } catch (fetchError) {
      const message =
        fetchError instanceof Error ? fetchError.message : 'Failed to load recap'
      setError(message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!roomId) return

    if (sessionId) {
      void fetchBySession(sessionId)
      return
    }

    if (participantName) {
      void fetchByName(participantName)
      return
    }

    setNeedsName(true)
    setLoading(false)
  }, [roomId, sessionId]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleNameSubmit = async (event: FormEvent) => {
    event.preventDefault()
    const trimmed = nameInput.trim()
    if (!trimmed) {
      toast.error('Enter your name')
      return
    }
    setIsSubmittingName(true)
    await fetchByName(trimmed)
    setIsSubmittingName(false)
  }

  const isEmpty =
    digest &&
    digest.your_questions.length === 0 &&
    digest.questions_you_upvoted.length === 0

  const roomTitle = digest?.room_title ?? state?.title ?? 'Q&A Room'

  return (
    <div className="page-shell min-h-screen">
      <AppHeader
        role="Recap"
        title={roomTitle}
        icon={<BookOpen className="h-4 w-4" strokeWidth={1.75} />}
        onBack={() => navigate(`/room/${roomId}/participant`, { state })}
      />

      <PageShell>
        <div className="space-y-6 py-6">
          {needsName && !digest && (
            <Panel title="Find your recap">
              <form onSubmit={handleNameSubmit} className="space-y-3">
                <p className="text-sm text-zinc-500">
                  Enter your name to see your recap
                </p>
                <input
                  id="recap-name"
                  value={nameInput}
                  onChange={(event) => setNameInput(event.target.value)}
                  className="input-field"
                  placeholder="Your name"
                  autoFocus
                />
                <button type="submit" disabled={isSubmittingName} className="btn-primary w-full">
                  {isSubmittingName ? (
                    <span className="inline-flex items-center gap-2">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Loading...
                    </span>
                  ) : (
                    'View recap'
                  )}
                </button>
              </form>
            </Panel>
          )}

          {loading && (
            <section className="panel p-8 text-center">
              <Loader2 className="mx-auto h-8 w-8 animate-spin text-zinc-500" />
              <p className="mt-3 text-sm text-zinc-400">Loading recap...</p>
            </section>
          )}

          {!loading && error && (
            <section className="panel-inset border-rose-900/50 p-6 text-center">
              <p className="text-sm text-rose-300">{error}</p>
              {sessionId ? (
                <button
                  type="button"
                  onClick={() => void fetchBySession(sessionId)}
                  className="btn-secondary mt-4 text-xs"
                >
                  Retry
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setNeedsName(true)}
                  className="btn-secondary mt-4 text-xs"
                >
                  Enter name
                </button>
              )}
            </section>
          )}

          {!loading && digest && (
            <>
              <div>
                <h1 className="text-xl font-semibold text-zinc-50">
                  Your session recap — {digest.room_title}
                </h1>
                <p className="mt-2 text-sm text-zinc-400">Hi {digest.attendee_name},</p>
              </div>

              {digest.digest_markdown && (
                <Panel title="Summary">
                  <div className="text-sm">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>
                      {digest.digest_markdown}
                    </ReactMarkdown>
                  </div>
                </Panel>
              )}

              {isEmpty && (
                <section className="panel-inset border-dashed p-6 text-center text-sm text-zinc-500">
                  Ask a question or upvote one during the session to get a personalized recap.
                </section>
              )}

              {digest.your_questions.length > 0 && (
                <Panel title="Your questions">
                  <ul className="space-y-3">
                    {digest.your_questions.map((item) => (
                      <QuestionDigestCard key={item.question_id} item={item} />
                    ))}
                  </ul>
                </Panel>
              )}

              {digest.questions_you_upvoted.length > 0 && (
                <Panel title="Questions you upvoted">
                  <ul className="space-y-2">
                    {digest.questions_you_upvoted.map((item) => (
                      <SimpleQuestionCard key={item.question_id} item={item} />
                    ))}
                  </ul>
                </Panel>
              )}

              {digest.related_topics.length > 0 && (
                <Panel title="Topics you engaged with">
                  <div className="flex flex-wrap gap-2">
                    {digest.related_topics.map((topic) => (
                      <span key={topic} className="chip">
                        {topic}
                      </span>
                    ))}
                  </div>
                </Panel>
              )}

              {digest.still_open.length > 0 && (
                <Panel title="Still open">
                  <ul className="space-y-2">
                    {digest.still_open.map((item) => (
                      <li key={item.question_id} className="text-sm text-zinc-500">
                        {item.question_text}
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}

              <p className="text-xs text-zinc-600">
                Generated {new Date(digest.generated_at).toLocaleString()}
              </p>
            </>
          )}

          {!loading && !digest && !needsName && !error && (
            <section className="panel p-6 text-center">
              <p className="text-sm text-zinc-400">Recap unavailable</p>
              <Link
                to={`/room/${roomId}/participant`}
                state={state}
                className="mt-2 inline-block text-xs text-indigo-400 hover:text-indigo-300"
              >
                Back to session
              </Link>
            </section>
          )}
        </div>
      </PageShell>
    </div>
  )
}

export default AttendeeRecapView
