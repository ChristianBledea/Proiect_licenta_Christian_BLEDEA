import { useEffect, useMemo, useState } from 'react'
import {
  BarChart3,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock3,
  Download,
  FileText,
  Info,
  Loader2,
  MessageSquare,
  Mic,
  RefreshCw,
  TrendingDown,
  TrendingUp,
} from 'lucide-react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import toast from 'react-hot-toast'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { downloadFeedbackReport, getFeedbackReport } from '../api/client'
import type {
  FeedbackReport,
  FeedbackReportQuestion,
  KnowledgeGapSummary,
  KnowledgeGapUncoveredItem,
  KnowledgeGapUntouchedItem,
  QuestionFollowUpsReportItem,
  Severity,
} from '../types'
import { contextSummaryText, formatRate, formatReportDate, hasQuestions } from './feedbackReportUtils'
import { MARKDOWN_COMPONENTS } from './markdownComponents'
import { AppHeader } from './ui/AppHeader'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

interface FeedbackReportLocationState {
  roomTitle?: string
  title?: string
}

function StatCard({
  label,
  value,
  icon: Icon,
  accent,
}: {
  label: string
  value: string
  icon: React.ComponentType<{ className?: string }>
  accent: string
}) {
  return (
    <div className="panel relative overflow-hidden p-4">
      <div className={`absolute inset-x-0 top-0 h-0.5 ${accent}`} aria-hidden="true" />
      <div className="flex items-center justify-between gap-3">
        <p className="eyebrow">{label}</p>
        <Icon className="h-4 w-4 text-zinc-500" />
      </div>
      <p className="mt-2 text-2xl font-semibold text-zinc-50">{value}</p>
    </div>
  )
}

function QuestionListBlock({
  title,
  questions,
}: {
  title: string
  questions: FeedbackReportQuestion[]
  icon?: React.ComponentType<{ className?: string }>
}) {
  return (
    <Panel title={title}>
      {hasQuestions(questions) ? (
        <ul className="space-y-3">
          {questions.map((question) => (
            <li key={question.question_id} className="panel-inset p-3">
              <p className="text-sm text-zinc-200">{question.question_text}</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span className="chip">{question.votes} votes</span>
                <span
                  className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                    question.status === 'answered'
                      ? 'bg-emerald-950/50 text-emerald-400'
                      : 'bg-amber-950/40 text-amber-400'
                  }`}
                >
                  {question.status}
                </span>
                <span className="text-xs text-zinc-600">{formatReportDate(question.created_at)}</span>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-zinc-500">None</p>
      )}
    </Panel>
  )
}

// Severity is no longer surfaced in the UI, but the rank is still used to
// sort high-severity items to the top of each subsection.
const SEVERITY_RANK: Record<Severity, number> = { high: 0, medium: 1, low: 2 }

function KnowledgeGapsSection({
  summary,
  uncovered,
  untouched,
  onSelectQuestion,
}: {
  summary: KnowledgeGapSummary
  uncovered: KnowledgeGapUncoveredItem[]
  untouched: KnowledgeGapUntouchedItem[]
  onSelectQuestion: (questionId: string) => void
}) {
  const coveragePct = Math.round(summary.coverage_rate * 100)
  const coverageColor =
    summary.coverage_rate >= 0.85
      ? 'text-emerald-300'
      : summary.coverage_rate >= 0.6
        ? 'text-amber-300'
        : 'text-rose-300'

  const sortedClusters = [...summary.uncovered_clusters].sort((a, b) => {
    if (SEVERITY_RANK[a.severity] !== SEVERITY_RANK[b.severity]) {
      return SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]
    }
    return b.total_votes - a.total_votes
  })

  const sortedUncoveredQuestions = [...uncovered].sort((a, b) => {
    if (SEVERITY_RANK[a.severity] !== SEVERITY_RANK[b.severity]) {
      return SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]
    }
    return b.votes - a.votes
  })

  // Lower similarity = bigger gap, so surface those first.
  const sortedUntouched = [...untouched].sort((a, b) => {
    if (SEVERITY_RANK[a.severity] !== SEVERITY_RANK[b.severity]) {
      return SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]
    }
    return (a.max_similarity ?? 1) - (b.max_similarity ?? 1)
  })

  return (
    <Panel
      title="Knowledge gaps"
      action={
        <div className="group relative inline-flex">
          <button
            type="button"
            aria-label={`About knowledge gaps. ${summary.explanation}`}
            className="btn-ghost px-2 py-1"
          >
            <Info className="h-3.5 w-3.5" />
          </button>
          <div
            role="tooltip"
            className="invisible absolute right-0 top-full z-20 mt-2 w-64 rounded-lg border border-zinc-800 bg-[#09090b] p-3 text-xs leading-relaxed text-zinc-300 opacity-0 shadow-float transition group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100"
          >
            {summary.explanation}
          </div>
        </div>
      }
    >
      <div className="flex items-end gap-3">
        <p
          className={`text-3xl font-semibold leading-none ${coverageColor}`}
          aria-label={`Coverage ${coveragePct} percent`}
        >
          {coveragePct}%
        </p>
        <p className="pb-0.5 text-xs text-zinc-500">
          {summary.questions_with_gaps} of {summary.total_questions} questions
        </p>
      </div>

      <div className="mt-5">
        <p className="eyebrow mb-2">Uncovered topics</p>

        {sortedClusters.length > 0 ? (
          <ul className="space-y-2">
            {sortedClusters.map((cluster) => (
              <li key={cluster.topic} className="panel-inset p-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <p className="min-w-0 text-sm font-medium text-zinc-200">{cluster.topic}</p>
                  <span className="chip">
                    {cluster.question_ids.length} q · {cluster.total_votes} votes
                  </span>
                </div>
                <p className="mt-2 text-xs leading-relaxed text-zinc-400">{cluster.suggested_action}</p>
                {cluster.sample_questions.length > 0 && (
                  <details className="mt-2">
                    <summary className="cursor-pointer text-xs text-indigo-400 hover:text-indigo-300">
                      Sample questions
                    </summary>
                    <ul className="mt-2 space-y-1 border-l border-zinc-800 pl-3 text-xs text-zinc-400">
                      {cluster.sample_questions.slice(0, 3).map((q, idx) => (
                        <li key={idx}>{q}</li>
                      ))}
                    </ul>
                  </details>
                )}
              </li>
            ))}
          </ul>
        ) : sortedUncoveredQuestions.length > 0 ? (
          <ul className="space-y-2">
            {sortedUncoveredQuestions.map((item) => (
              <li key={item.question_id} className="panel-inset overflow-hidden">
                <button
                  type="button"
                  onClick={() => onSelectQuestion(item.question_id)}
                  className="flex w-full items-start gap-2 px-3 py-2.5 text-left transition hover:bg-zinc-900/50"
                >
                  <p className="flex-1 text-sm text-zinc-200">{item.question_text}</p>
                  <span className="chip shrink-0">{item.votes} votes</span>
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <div className="panel-inset flex items-center gap-2 border-emerald-900/40 px-3 py-2.5 text-sm text-emerald-400">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            All questions covered
          </div>
        )}
      </div>

      <details open className="group mt-5">
        <summary className="flex cursor-pointer list-none items-center gap-2 text-xs font-medium text-zinc-400 hover:text-zinc-200">
          <ChevronRight className="h-3.5 w-3.5 transition-transform group-open:rotate-90" />
          Untouched sections
          {sortedUntouched.length > 0 && <span className="chip">{sortedUntouched.length}</span>}
        </summary>

        <div className="mt-2">
          {sortedUntouched.length > 0 ? (
            <ul className="space-y-2">
              {sortedUntouched.map((item, idx) => {
                const Icon = item.source === 'pdf' ? FileText : Mic
                return (
                  <li key={`${item.source}-${item.location}-${idx}`} className="panel-inset overflow-hidden">
                    <details className="group/item">
                      <summary className="flex cursor-pointer list-none items-start gap-2 p-3 hover:bg-zinc-900/40">
                        <ChevronRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-600 transition-transform group-open/item:rotate-90" />
                        <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-500" />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-zinc-200">{item.topic_label}</p>
                          <p className="mt-0.5 text-xs text-zinc-500">{item.location}</p>
                        </div>
                      </summary>
                      <div className="border-t border-zinc-800 px-3 pb-3 pt-2">
                        <p className="text-xs leading-relaxed text-zinc-400">{item.suggested_action}</p>
                        {item.excerpt && (
                          <blockquote className="mt-3 border-l-2 border-zinc-700 pl-3 text-xs italic text-zinc-500">
                            {item.excerpt}
                          </blockquote>
                        )}
                      </div>
                    </details>
                  </li>
                )
              })}
            </ul>
          ) : (
            <p className="panel-inset px-3 py-2 text-sm text-zinc-500">
              All sections drew questions
            </p>
          )}
        </div>
      </details>
    </Panel>
  )
}

function PresenterFollowUpsSection({
  items,
  total,
  used,
}: {
  items: QuestionFollowUpsReportItem[]
  total: number
  used: number
}) {
  return (
    <Panel
      title="Presenter follow-ups"
      action={
        <p className="text-xs text-zinc-500">
          {total} saved · <span className="text-emerald-400">{used} used</span>
        </p>
      }
    >
      <ul className="space-y-3">
        {items.map((item) => (
          <li key={item.question_id} className="panel-inset p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="text-sm text-zinc-200">{item.question_text}</p>
              <div className="flex flex-wrap items-center gap-2">
                <span className="chip">{item.votes} votes</span>
                <span
                  className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                    item.status === 'answered'
                      ? 'bg-emerald-950/50 text-emerald-400'
                      : 'bg-amber-950/40 text-amber-400'
                  }`}
                >
                  {item.status}
                </span>
              </div>
            </div>

            {item.follow_ups.length > 0 ? (
              <ul className="mt-3 space-y-2">
                {item.follow_ups.map((followUp) => (
                  <li
                    key={followUp.id}
                    className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-sm ${
                      followUp.used
                        ? 'border-emerald-900/40 bg-emerald-950/20 text-zinc-500'
                        : 'border-zinc-800 bg-zinc-900/40 text-zinc-200'
                    }`}
                  >
                    <span
                      className={`mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                        followUp.used
                          ? 'border-emerald-800 bg-emerald-950/50 text-emerald-400'
                          : 'border-zinc-700 bg-zinc-800 text-zinc-600'
                      }`}
                    >
                      {followUp.used ? (
                        <Check className="h-3 w-3" />
                      ) : (
                        <span className="block h-1 w-1 rounded-full bg-current" />
                      )}
                    </span>
                    <p className={`flex-1 leading-snug ${followUp.used ? 'line-through' : ''}`}>
                      {followUp.text}
                    </p>
                    {followUp.used && (
                      <span className="chip shrink-0 border-emerald-900/50 text-emerald-400">Used</span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-3 text-xs text-zinc-600">No follow-ups</p>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function extractFileName(contentDisposition: string | undefined, fallback: string) {
  if (!contentDisposition) return fallback
  const match = contentDisposition.match(/filename\*?=(?:UTF-8''|")?([^";\n]+)/i)
  if (!match?.[1]) return fallback
  return decodeURIComponent(match[1].replace(/"/g, ''))
}

const FeedbackReportView = () => {
  const { roomId: routeRoomId } = useParams<{ roomId: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const [report, setReport] = useState<FeedbackReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [isDownloading, setIsDownloading] = useState<'csv' | 'json' | null>(null)

  const roomId = routeRoomId ?? ''
  const state = location.state as FeedbackReportLocationState | null
  const roomTitle = state?.title ?? state?.roomTitle
  const creatorToken = window.localStorage.getItem('qaapp_creator_token')

  const generatedAt = useMemo(
    () => (report?.generated_at ? formatReportDate(report.generated_at) : 'Unknown date'),
    [report?.generated_at],
  )

  const fetchReport = async () => {
    if (!roomId || !creatorToken) {
      setError('Organizer access is required to view this report.')
      setLoading(false)
      return
    }

    try {
      setLoading(true)
      setError(null)
      const data = await getFeedbackReport(roomId, creatorToken)
      setReport(data)
    } catch (fetchError) {
      const message =
        fetchError instanceof Error ? fetchError.message : 'Failed to load feedback report.'
      setError(message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void fetchReport()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomId])

  const handleDownload = async (format: 'csv' | 'json') => {
    if (!creatorToken) {
      toast.error('Organizer access is required for report downloads.')
      return
    }

    try {
      setIsDownloading(format)
      const { blob, contentDisposition } = await downloadFeedbackReport(roomId, format, creatorToken)
      const defaultName = `feedback-report-${roomId}.${format}`
      const fileName = extractFileName(contentDisposition, defaultName)

      const objectUrl = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = objectUrl
      link.download = fileName
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.URL.revokeObjectURL(objectUrl)
      toast.success(`${format.toUpperCase()} report download started`)
    } catch (downloadError) {
      const message =
        downloadError instanceof Error
          ? downloadError.message
          : `Failed to download ${format.toUpperCase()} report.`
      toast.error(message)
    } finally {
      setIsDownloading(null)
    }
  }

  const handleSelectQuestion = (questionId: string) => {
    navigate(`/room/${roomId}/organizer`, {
      state: { ...(state ?? {}), highlightQuestionId: questionId },
    })
  }

  const uncoveredGaps = report?.knowledge_gap_uncovered ?? []
  const untouchedGaps = report?.knowledge_gap_untouched ?? []
  const knowledgeGapSummary = report?.knowledge_gap_summary
  // Hide the panel entirely if the room has no questions yet, or the backend
  // didn't supply a summary (e.g. older fixtures, key-less rooms).
  const showKnowledgeGaps =
    knowledgeGapSummary != null && knowledgeGapSummary.total_questions > 0

  return (
    <div className="page-shell min-h-screen">
      <AppHeader
        role="Report"
        title={roomTitle ?? 'Feedback report'}
        accent
        icon={<BarChart3 className="h-4 w-4" strokeWidth={1.75} />}
        onBack={() => navigate(-1)}
        trailing={
          <>
            <button
              type="button"
              onClick={() => void fetchReport()}
              className="btn-secondary py-2 text-xs"
            >
              <RefreshCw className="h-4 w-4" />
              <span className="hidden sm:inline">Refresh</span>
            </button>
            <button
              type="button"
              onClick={() => void handleDownload('csv')}
              disabled={isDownloading !== null}
              className="btn-primary py-2 text-xs"
            >
              <Download className="h-4 w-4" />
              <span className="hidden sm:inline">
                {isDownloading === 'csv' ? 'Downloading…' : 'CSV'}
              </span>
            </button>
            <button
              type="button"
              onClick={() => void handleDownload('json')}
              disabled={isDownloading !== null}
              className="btn-secondary py-2 text-xs"
            >
              <FileText className="h-4 w-4" />
              <span className="hidden sm:inline">
                {isDownloading === 'json' ? 'Downloading…' : 'JSON'}
              </span>
            </button>
          </>
        }
      />
      <PageShell>
        <div className="space-y-6 py-6">
          <p className="text-xs text-zinc-500">Generated {generatedAt}</p>

        {loading ? (
          <section className="panel p-8 text-center">
            <Loader2 className="mx-auto h-8 w-8 animate-spin text-zinc-500" />
            <p className="mt-3 text-sm text-zinc-400">Loading...</p>
          </section>
        ) : error ? (
          <section className="panel-inset border-rose-900/50 p-6 text-center">
            <p className="text-sm text-rose-300">{error}</p>
            <button type="button" onClick={() => void fetchReport()} className="btn-secondary mt-4 text-xs">
              Retry
            </button>
          </section>
        ) : report ? (
          <div className="space-y-5">
            <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <StatCard
                label="Total"
                value={String(report.total_questions)}
                icon={MessageSquare}
                accent="bg-slate-600"
              />
              <StatCard
                label="Answered"
                value={String(report.answered_questions)}
                icon={CheckCircle2}
                accent="bg-emerald-600"
              />
              <StatCard
                label="Pending"
                value={String(report.pending_questions)}
                icon={Clock3}
                accent="bg-amber-600"
              />
              <StatCard
                label="Answered Rate"
                value={formatRate(report.answered_rate)}
                icon={TrendingUp}
                accent="bg-emerald-600"
              />
              <StatCard
                label="Pending Rate"
                value={formatRate(report.pending_rate)}
                icon={TrendingDown}
                accent="bg-amber-600"
              />
            </section>

            {report.total_questions === 0 && (
              <section className="panel-inset border-dashed p-6 text-center text-sm text-zinc-500">
                No questions yet
              </section>
            )}

            <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <QuestionListBlock
                title="Top voted questions"
                questions={report.top_voted_questions}
                icon={TrendingUp}
              />
              <QuestionListBlock
                title="Top pending questions"
                questions={report.top_pending_questions}
                icon={Clock3}
              />
            </section>

            <Panel title="Common topics">
              {report.common_topics.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {report.common_topics.map((topic) => (
                    <span key={topic} className="chip">
                      {topic}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-zinc-500">None</p>
              )}
            </Panel>

            {showKnowledgeGaps && knowledgeGapSummary && (
              <KnowledgeGapsSection
                summary={knowledgeGapSummary}
                uncovered={uncoveredGaps}
                untouched={untouchedGaps}
                onSelectQuestion={handleSelectQuestion}
              />
            )}

            {creatorToken && report.presenter_follow_ups && report.presenter_follow_ups.length > 0 && (
              <PresenterFollowUpsSection
                items={report.presenter_follow_ups}
                total={report.presenter_follow_up_total ?? 0}
                used={report.presenter_follow_up_used ?? 0}
              />
            )}

            <Panel title="Context">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="panel-inset p-3">
                  <p className="eyebrow">Presentation</p>
                  <p className="mt-1 text-sm font-medium text-zinc-200">
                    {report.has_presentation_context ? 'Available' : 'None'}
                  </p>
                </div>
                <div className="panel-inset p-3">
                  <p className="eyebrow">Recording</p>
                  <p className="mt-1 text-sm font-medium text-zinc-200">
                    {report.has_recording_context ? 'Available' : 'None'}
                  </p>
                </div>
              </div>

              <div className="mt-4">
                <p className="eyebrow mb-2">Files</p>
                {report.presentation_files.length > 0 ? (
                  <ul className="space-y-1 text-sm text-zinc-400">
                    {report.presentation_files.map((file) => (
                      <li key={file}>{file}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-zinc-500">None</p>
                )}
              </div>

              <div className="panel-inset mt-4 p-4">
                <p className="eyebrow mb-2">Summary</p>
                {report.context_feedback_summary ? (
                  <div className="text-sm text-zinc-300">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_COMPONENTS}>
                      {report.context_feedback_summary}
                    </ReactMarkdown>
                  </div>
                ) : (
                  <p className="text-sm text-zinc-400">
                    {contextSummaryText(report.context_feedback_summary)}
                  </p>
                )}
              </div>
            </Panel>
          </div>
        ) : (
          <section className="panel p-6 text-center">
            <p className="text-sm text-zinc-400">Report unavailable</p>
            <p className="mt-1 text-xs text-zinc-600">
              <Link to={`/room/${roomId}/organizer`} className="text-indigo-400 hover:text-indigo-300">
                Back to organizer
              </Link>
            </p>
          </section>
        )}
        </div>
      </PageShell>
    </div>
  )
}

export default FeedbackReportView
