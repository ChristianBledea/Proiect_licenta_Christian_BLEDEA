import { ArrowBigUp, Bot, CheckCircle2, ExternalLink, Lightbulb, Link2, User } from 'lucide-react'
import type { Question } from '../types'

interface QuestionCardProps {
  question: Question
  isOrganizer: boolean
  hasDocument: boolean
  hasVoted: boolean
  isHighlighted?: boolean
  onVote: (questionId: string) => void
  onMarkAnswered: (question: Question) => void
  onTriggerAI: (question: Question) => void
  onScrollToLinked?: (questionId: string) => void
  onSuggestFollowUps?: (question: Question) => void
}

const truncateForLabel = (text: string, max = 60) =>
  text.length > max ? `${text.slice(0, max).trimEnd()}…` : text

const QuestionCard = ({
  question,
  isOrganizer,
  hasDocument,
  hasVoted,
  isHighlighted,
  onVote,
  onMarkAnswered,
  onTriggerAI,
  onScrollToLinked,
  onSuggestFollowUps,
}: QuestionCardProps) => {
  const createdAt = new Date(question.created_at)
  const isAnswered = question.status === 'answered'
  const isDuplicate = question.similar_to_id != null
  const wasAutoAnswered = question.auto_answered === true

  const handleLinkedClick = () => {
    if (question.similar_to_id && onScrollToLinked) {
      onScrollToLinked(question.similar_to_id)
    }
  }

  return (
    <article
      id={`question-${question.question_id}`}
      className={`group relative ${isDuplicate ? 'ml-5' : ''}`}
      aria-label={`Question from ${question.author_name ?? 'Anonymous'}`}
    >
      {isDuplicate && (
        <div className="absolute -left-5 top-4 bottom-4 w-px bg-zinc-700" aria-hidden="true" />
      )}

      <div
        className={`panel-inset overflow-hidden transition-colors ${
          isHighlighted ? 'border-indigo-500/40 ring-1 ring-indigo-500/20' : ''
        }`}
      >
        <div className="flex">
          <button
            type="button"
            onClick={() => onVote(question.question_id)}
            disabled={hasVoted}
            aria-pressed={hasVoted}
            aria-label={hasVoted ? 'You have already upvoted' : 'Upvote question'}
            className={`flex w-14 shrink-0 flex-col items-center justify-center gap-0.5 border-r border-zinc-800 py-4 transition ${
              hasVoted
                ? 'bg-emerald-950/30 text-emerald-400'
                : 'bg-zinc-950 text-zinc-500 hover:bg-zinc-900 hover:text-zinc-200'
            }`}
          >
            <ArrowBigUp
              className={`h-4 w-4 ${hasVoted ? 'fill-emerald-500/35' : ''}`}
              aria-hidden="true"
            />
            <span className="font-mono text-xs font-medium">{question.votes}</span>
          </button>

          <div className="min-w-0 flex-1 p-4">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              {isDuplicate && (
                <button
                  type="button"
                  onClick={handleLinkedClick}
                  className="chip hover:border-zinc-600 hover:text-zinc-200"
                  title="Click to see the original question"
                >
                  <Link2 className="h-3 w-3" />
                  {wasAutoAnswered ? 'Auto-answered' : 'Similar'}
                  <ExternalLink className="h-2.5 w-2.5 opacity-60" />
                </button>
              )}
              <span
                className={`inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11px] font-medium ${
                  isAnswered
                    ? 'bg-emerald-950/50 text-emerald-400'
                    : 'bg-amber-950/40 text-amber-400'
                }`}
              >
                <span
                  className={`status-dot ${isAnswered ? 'bg-emerald-500' : 'bg-amber-500'}`}
                />
                {isAnswered ? 'Answered' : 'Pending'}
              </span>
            </div>

            <h3 className="text-[15px] font-medium leading-relaxed text-zinc-100">
              {question.question_text}
            </h3>

            <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-zinc-500">
              <span className="inline-flex items-center gap-1">
                <User className="h-3 w-3" />
                {question.author_name || 'Anonymous'}
              </span>
              <span className="text-zinc-700">·</span>
              <time dateTime={createdAt.toISOString()}>
                {createdAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </time>
            </div>

            {isAnswered && question.answer && (
              <div className="mt-3 border-l-2 border-indigo-500/30 pl-3">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  {question.answered_by === 'ai' ? (
                    <Bot className="h-3.5 w-3.5 text-zinc-500" />
                  ) : (
                    <User className="h-3.5 w-3.5 text-zinc-500" />
                  )}
                  <span className="text-xs font-medium text-zinc-500">
                    {question.answered_by === 'ai' ? 'AI answer' : 'Organizer answer'}
                  </span>
                  {wasAutoAnswered && (
                    <span className="rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] text-zinc-500">
                      from similar
                    </span>
                  )}
                </div>
                <p className="text-sm leading-relaxed text-zinc-300">{question.answer}</p>
              </div>
            )}

            {isOrganizer && (
              <div className="mt-3 flex flex-wrap gap-2 border-t border-zinc-800 pt-3">
                {!isAnswered && (
                  <>
                    <button
                      type="button"
                      onClick={() => onMarkAnswered(question)}
                      className="btn-primary py-1.5 text-xs"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Mark answered
                    </button>
                    {hasDocument && (
                      <button
                        type="button"
                        onClick={() => onTriggerAI(question)}
                        className="btn-secondary py-1.5 text-xs"
                      >
                        <Bot className="h-3.5 w-3.5" />
                        AI draft
                      </button>
                    )}
                  </>
                )}
                {onSuggestFollowUps && (
                  <button
                    type="button"
                    onClick={() => onSuggestFollowUps(question)}
                    aria-label={`Suggest follow-up questions for: ${truncateForLabel(question.question_text)}`}
                    className="btn-secondary py-1.5 text-xs"
                  >
                    <Lightbulb className="h-3.5 w-3.5" />
                    Follow-ups
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </article>
  )
}

export default QuestionCard
