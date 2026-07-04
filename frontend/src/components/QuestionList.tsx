import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link2, Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import type { GroupedTopicQuestions, Question } from '../types'
import {
  getQuestions,
  getQuestionsGroupedByTopic,
  markAsAnswered as markAsAnsweredApi,
  triggerAIAnswer as triggerAIAnswerApi,
  voteQuestion as voteQuestionApi,
} from '../api/client'
import QuestionCard from './QuestionCard'
import FollowUpsPanel from './FollowUpsPanel'
import { Panel } from './ui/Panel'
import { getAttendeeSessionId } from '../utils/attendeeSession'

interface QuestionListProps {
  roomId: string
  isOrganizer: boolean
  creatorToken?: string | null
  hasDocument?: boolean
  refreshTrigger?: number // Increment to trigger a refresh
}

type SortOption = 'votes' | 'time'

const QuestionList = ({
  roomId,
  isOrganizer,
  creatorToken,
  hasDocument = false,
  refreshTrigger,
}: QuestionListProps) => {
  const [isGroupedView, setIsGroupedView] = useState(
    () => window.localStorage.getItem('qaapp_group_by_topics') === 'true',
  )
  const [questions, setQuestions] = useState<Question[]>([])
  const [groupedQuestions, setGroupedQuestions] = useState<GroupedTopicQuestions[]>([])
  const [isInitialLoading, setIsInitialLoading] = useState(true)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [groupedError, setGroupedError] = useState<string | null>(null)
  const [sortBy, setSortBy] = useState<SortOption>('votes')
  const [activeQuestion, setActiveQuestion] = useState<Question | null>(null)
  const [answerDraft, setAnswerDraft] = useState('')
  const [isSubmittingAnswer, setIsSubmittingAnswer] = useState(false)
  const [aiLoadingIds, setAiLoadingIds] = useState<Set<string>>(new Set())
  const [votedQuestionIds, setVotedQuestionIds] = useState<Set<string>>(new Set())
  const [highlightedQuestionId, setHighlightedQuestionId] = useState<string | null>(null)
  const [followUpsQuestion, setFollowUpsQuestion] = useState<Question | null>(null)
  const highlightTimeoutRef = useRef<number | null>(null)

  // Only presenters (organizers with a creator token) can request follow-ups.
  const canSuggestFollowUps = isOrganizer && Boolean(creatorToken)
  const handleOpenFollowUps = useCallback((question: Question) => {
    setFollowUpsQuestion(question)
  }, [])
  const handleCloseFollowUps = useCallback(() => {
    setFollowUpsQuestion(null)
  }, [])

  useEffect(() => {
    const storedVotes = window.localStorage.getItem(`qaapp_votes_${roomId}`)
    if (storedVotes) {
      setVotedQuestionIds(new Set(JSON.parse(storedVotes) as string[]))
    }
  }, [roomId])

  const fetchQuestions = useCallback(async (showSpinner: boolean) => {
    try {
      if (showSpinner) {
        setIsRefreshing(true)
      }
      const data = await getQuestions(roomId)
      setQuestions(data)
      setGroupedError(null)
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to load questions. Will retry.'
      toast.error(message)
    } finally {
      setIsInitialLoading(false)
      setIsRefreshing(false)
    }
  }, [roomId])

  const fetchGroupedQuestions = useCallback(async (showSpinner: boolean) => {
    try {
      if (showSpinner) {
        setIsRefreshing(true)
      }
      const data = await getQuestionsGroupedByTopic(roomId)
      setGroupedQuestions(data)
      setGroupedError(null)
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to load grouped questions. Will retry.'
      setGroupedError(message)
      toast.error(message)
    } finally {
      setIsInitialLoading(false)
      setIsRefreshing(false)
    }
  }, [roomId])

  const fetchCurrentMode = useCallback(
    async (showSpinner: boolean) => {
      if (isGroupedView) {
        await fetchGroupedQuestions(showSpinner)
        return
      }
      await fetchQuestions(showSpinner)
    },
    [fetchGroupedQuestions, fetchQuestions, isGroupedView],
  )

  // Initial load and polling
  useEffect(() => {
    void fetchCurrentMode(true)

    const intervalId = window.setInterval(() => {
      void fetchCurrentMode(false)
    }, 5000)

    return () => {
      window.clearInterval(intervalId)
    }
  }, [fetchCurrentMode])

  // Refresh when trigger changes (e.g., after submitting a question)
  useEffect(() => {
    if (refreshTrigger && refreshTrigger > 0) {
      void fetchCurrentMode(true)
    }
  }, [refreshTrigger, fetchCurrentMode])

  const handleToggleGroupedView = () => {
    setIsGroupedView((prev) => {
      const nextValue = !prev
      window.localStorage.setItem('qaapp_group_by_topics', String(nextValue))
      return nextValue
    })
  }

  const sortedQuestions = useMemo(() => {
    const copy = [...questions]
    if (sortBy === 'votes') {
      return copy.sort((a, b) => b.votes - a.votes || a.created_at.localeCompare(b.created_at))
    }
    return copy.sort((a, b) => a.created_at.localeCompare(b.created_at))
  }, [questions, sortBy])

  const sortedGroupedQuestions = useMemo(() => {
    const sorter = (a: Question, b: Question) => {
      if (sortBy === 'votes') {
        return b.votes - a.votes || a.created_at.localeCompare(b.created_at)
      }
      return a.created_at.localeCompare(b.created_at)
    }

    return groupedQuestions.map((group) => {
      const normalizedQuestions: Question[] = group.questions.map((question) => ({
        question_id: question.question_id,
        question_text: question.question_text,
        author_name: question.author_name ?? undefined,
        status: question.status,
        answer: question.answer ?? undefined,
        answered_by: question.answered_by ?? undefined,
        created_at: question.created_at,
        votes: question.votes,
        similar_to_id: question.similar_to_id,
      }))

      return {
        ...group,
        questions: [...normalizedQuestions].sort(sorter),
      }
    })
  }, [groupedQuestions, sortBy])

  const updateLocalVotes = (questionId: string, newQuestion: Question) => {
    setQuestions((prev) =>
      prev.map((q) => (q.question_id === questionId ? { ...q, votes: newQuestion.votes } : q)),
    )
    setGroupedQuestions((prev) =>
      prev.map((group) => ({
        ...group,
        questions: group.questions.map((q) =>
          q.question_id === questionId ? { ...q, votes: newQuestion.votes } : q,
        ),
      })),
    )
  }

  const handleVote = async (questionId: string) => {
    if (votedQuestionIds.has(questionId)) {
      toast('You already voted on this question.')
      return
    }
    try {
      setVotedQuestionIds((prev) => {
        const updated = new Set(prev)
        updated.add(questionId)
        window.localStorage.setItem(
          `qaapp_votes_${roomId}`,
          JSON.stringify(Array.from(updated.values())),
        )
        return updated
      })

      setQuestions((prev) =>
        prev.map((q) =>
          q.question_id === questionId ? { ...q, votes: q.votes + 1 } : q,
        ),
      )
      setGroupedQuestions((prev) =>
        prev.map((group) => ({
          ...group,
          questions: group.questions.map((q) =>
            q.question_id === questionId ? { ...q, votes: q.votes + 1 } : q,
          ),
        })),
      )

      const updatedQuestion = await voteQuestionApi(
        questionId,
        !isOrganizer ? getAttendeeSessionId(roomId) ?? undefined : undefined,
      )
      updateLocalVotes(questionId, updatedQuestion)
    } catch (error) {
      setVotedQuestionIds((prev) => {
        const updated = new Set(prev)
        updated.delete(questionId)
        window.localStorage.setItem(
          `qaapp_votes_${roomId}`,
          JSON.stringify(Array.from(updated.values())),
        )
        return updated
      })

      setQuestions((prev) =>
        prev.map((q) =>
          q.question_id === questionId ? { ...q, votes: q.votes - 1 } : q,
        ),
      )
      setGroupedQuestions((prev) =>
        prev.map((group) => ({
          ...group,
          questions: group.questions.map((q) =>
            q.question_id === questionId ? { ...q, votes: Math.max(0, q.votes - 1) } : q,
          ),
        })),
      )

      const message =
        error instanceof Error ? error.message : 'Failed to cast vote. Please try again.'
      toast.error(message)
    }
  }

  const openAnswerModal = (question: Question) => {
    setActiveQuestion(question)
    setAnswerDraft(question.answer ?? '')
  }

  const closeAnswerModal = () => {
    setActiveQuestion(null)
    setAnswerDraft('')
  }

  const handleSubmitAnswer = async () => {
    if (!activeQuestion || !creatorToken) return
    try {
      setIsSubmittingAnswer(true)
      const updated = await markAsAnsweredApi(activeQuestion.question_id, creatorToken, answerDraft || undefined)
      
      // Check if similar questions were also updated
      const similarCount = updated.similar_questions_updated ?? 0
      
      if (similarCount > 0) {
        toast.success(
          () => (
            <div className="flex items-start gap-3">
              <Link2 className="h-5 w-5 text-emerald-400 flex-shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Answer applied!</p>
                <p className="text-sm text-slate-300">
                  Also updated {similarCount} similar {similarCount === 1 ? 'question' : 'questions'}
                </p>
              </div>
            </div>
          ),
          { duration: 5000 }
        )
        // Refresh to show all updated questions
        void fetchQuestions(true)
      } else {
        setQuestions((prev) =>
          prev.map((q) => (q.question_id === updated.question_id ? updated : q)),
        )
        setGroupedQuestions((prev) =>
          prev.map((group) => ({
            ...group,
            questions: group.questions.map((q) =>
              q.question_id === updated.question_id
                ? {
                    ...q,
                    status: updated.status,
                    answer: updated.answer ?? null,
                    answered_by: updated.answered_by ?? null,
                  }
                : q,
            ),
          })),
        )
        toast.success('Question marked as answered')
      }
      
      closeAnswerModal()
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to mark as answered. Please try again.'
      toast.error(message)
    } finally {
      setIsSubmittingAnswer(false)
    }
  }

  const handleTriggerAI = async (question: Question) => {
    if (!creatorToken) return
    setAiLoadingIds((prev) => new Set(prev).add(question.question_id))
    try {
      const result = await triggerAIAnswerApi(question.question_id, creatorToken)
      if ('question_id' in result) {
        const similarCount = result.similar_questions_updated ?? 0

        if (similarCount > 0) {
          toast.success(
            () => (
              <div className="flex items-start gap-3">
                <Link2 className="h-5 w-5 text-sky-400 flex-shrink-0 mt-0.5" />
                <div>
                  <p className="font-semibold">AI answer added!</p>
                  <p className="text-sm text-slate-300">
                    Also updated {similarCount} similar {similarCount === 1 ? 'question' : 'questions'}
                  </p>
                </div>
              </div>
            ),
            { duration: 5000 },
          )
          void fetchQuestions(true)
        } else {
          setQuestions((prev) =>
            prev.map((q) => (q.question_id === result.question_id ? (result as Question) : q)),
          )
          setGroupedQuestions((prev) =>
            prev.map((group) => ({
              ...group,
              questions: group.questions.map((q) =>
                q.question_id === result.question_id
                  ? {
                      ...q,
                      status: result.status,
                      answer: result.answer ?? null,
                      answered_by: result.answered_by ?? null,
                    }
                  : q,
              ),
            })),
          )
          toast.success('AI answer added')
        }
      } else {
        toast.success('AI answer requested. It will appear shortly.')
      }
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to request AI answer. Please try again.'
      toast.error(message)
    } finally {
      setAiLoadingIds((prev) => {
        const updated = new Set(prev)
        updated.delete(question.question_id)
        return updated
      })
    }
  }

  const visibleQuestions = isGroupedView
    ? sortedGroupedQuestions.flatMap((group) => group.questions)
    : sortedQuestions
  const hasQuestions = visibleQuestions.length > 0

  // Count duplicates for display
  const duplicateCount = visibleQuestions.filter((q) => q.similar_to_id != null).length

  // Scroll to and highlight the linked (original) question
  const handleScrollToLinked = useCallback((questionId: string) => {
    // Clear any existing timeout
    if (highlightTimeoutRef.current) {
      window.clearTimeout(highlightTimeoutRef.current)
    }

    // Check if the question exists in the list
    const targetQuestion = questions.find(q => q.question_id === questionId)
    if (!targetQuestion) {
      toast.error('Linked question not found')
      return
    }

    // Find the element and scroll to it
    const element = document.getElementById(`question-${questionId}`)
    if (element) {
      element.scrollIntoView({ behavior: 'smooth', block: 'center' })
      setHighlightedQuestionId(questionId)

      // Remove highlight after 2 seconds
      highlightTimeoutRef.current = window.setTimeout(() => {
        setHighlightedQuestionId(null)
      }, 2000)
    } else {
      toast.error('Could not scroll to question')
    }
  }, [questions])

  // Cleanup timeout on unmount
  useEffect(() => {
    return () => {
      if (highlightTimeoutRef.current) {
        window.clearTimeout(highlightTimeoutRef.current)
      }
    }
  }, [])

  return (
    <Panel
      title={questions.length > 0 ? `Questions (${questions.length})` : 'Questions'}
      action={
        <div className="flex flex-wrap items-center justify-end gap-2">
          {isRefreshing && (
            <Loader2 className="h-4 w-4 animate-spin text-zinc-500" aria-hidden="true" />
          )}
          <div className="segmented">
            <button
              type="button"
              onClick={() => setSortBy('votes')}
              className={`segmented-item ${sortBy === 'votes' ? 'segmented-item-active' : ''}`}
              aria-pressed={sortBy === 'votes'}
            >
              Top
            </button>
            <button
              type="button"
              onClick={() => setSortBy('time')}
              className={`segmented-item ${sortBy === 'time' ? 'segmented-item-active' : ''}`}
              aria-pressed={sortBy === 'time'}
            >
              New
            </button>
          </div>
          <button
            type="button"
            onClick={handleToggleGroupedView}
            className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              isGroupedView
                ? 'border-indigo-500/30 bg-indigo-500/10 text-indigo-400'
                : 'border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
            }`}
            aria-pressed={isGroupedView}
          >
            By topic
          </button>
        </div>
      }
      className="!p-0"
      contentClassName="p-0"
    >
      {duplicateCount > 0 && (
        <div className="border-b border-zinc-800 px-4 py-2.5 sm:px-5">
          <span className="chip">
            <Link2 className="h-3 w-3" />
            {duplicateCount} linked
          </span>
        </div>
      )}

      <div className="space-y-3 p-4 sm:p-5">
      {isInitialLoading ? (
        <div className="space-y-4" aria-hidden="true">
          {[0, 1, 2].map((key) => (
            <div
              key={key}
              className="h-20 animate-pulse rounded-lg border border-zinc-800 bg-zinc-950"
            />
          ))}
        </div>
      ) : isGroupedView && groupedError ? (
        <div className="rounded-lg border border-rose-900/60 bg-rose-950/30 px-6 py-8 text-center">
          <p className="text-sm font-semibold text-rose-200">{groupedError}</p>
        </div>
      ) : hasQuestions ? (
        <div className="space-y-4">
          {isGroupedView
            ? sortedGroupedQuestions.map((group) => (
                <section
                  key={group.topic}
                  className="panel-inset p-4"
                >
                  <div className="mb-4 flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-zinc-100">{group.topic}</h3>
                    <span className="chip">{group.question_count}</span>
                    <span className="chip">{group.total_votes} votes</span>
                  </div>
                  <div className="space-y-4">
                    {group.questions.map((question) => (
                      <QuestionCard
                        key={question.question_id}
                        question={question}
                        isOrganizer={isOrganizer}
                        hasDocument={hasDocument}
                        hasVoted={votedQuestionIds.has(question.question_id) || aiLoadingIds.has(question.question_id)}
                        isHighlighted={highlightedQuestionId === question.question_id}
                        onVote={handleVote}
                        onMarkAnswered={openAnswerModal}
                        onTriggerAI={handleTriggerAI}
                        onScrollToLinked={handleScrollToLinked}
                        onSuggestFollowUps={canSuggestFollowUps ? handleOpenFollowUps : undefined}
                      />
                    ))}
                  </div>
                </section>
              ))
            : sortedQuestions.map((question) => (
                <QuestionCard
                  key={question.question_id}
                  question={question}
                  isOrganizer={isOrganizer}
                  hasDocument={hasDocument}
                  hasVoted={votedQuestionIds.has(question.question_id) || aiLoadingIds.has(question.question_id)}
                  isHighlighted={highlightedQuestionId === question.question_id}
                  onVote={handleVote}
                  onMarkAnswered={openAnswerModal}
                  onTriggerAI={handleTriggerAI}
                  onScrollToLinked={handleScrollToLinked}
                  onSuggestFollowUps={canSuggestFollowUps ? handleOpenFollowUps : undefined}
                />
              ))}
        </div>
      ) : (
        <div className="panel-inset border-dashed px-6 py-12 text-center text-sm text-zinc-500">
          {isGroupedView ? 'No topics yet' : 'No questions yet'}
        </div>
      )}
      </div>

      {/* Follow-ups side panel (presenter-only) */}
      {canSuggestFollowUps && (
        <FollowUpsPanel
          question={followUpsQuestion}
          onClose={handleCloseFollowUps}
        />
      )}

      {/* Answer modal */}
      {activeQuestion && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
          role="dialog"
          aria-modal="true"
          aria-label="Mark question as answered"
        >
          <div className="panel w-full max-w-md p-6 shadow-float">
            <h3 className="text-lg font-semibold text-zinc-50">Mark as answered</h3>
              <p className="mb-4 line-clamp-3 text-sm text-zinc-500">{activeQuestion.question_text}</p>

              <label htmlFor="answer-text" className="mb-1.5 block text-sm font-medium text-zinc-300">
                Answer <span className="text-xs font-normal text-zinc-600">(optional)</span>
              </label>
              <textarea
                id="answer-text"
                rows={4}
                value={answerDraft}
                onChange={(event) => setAnswerDraft(event.target.value)}
                className="input-field resize-none"
                placeholder="Type a short answer..."
              />

              <p className="mt-2 text-xs text-zinc-600">
                Linked questions are marked answered too.
              </p>

              <div className="mt-4 flex justify-end gap-2">
                <button type="button" onClick={closeAnswerModal} className="btn-ghost">
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleSubmitAnswer}
                  disabled={isSubmittingAnswer}
                  className="btn-primary"
                >
                  {isSubmittingAnswer ? (
                    <span className="inline-flex items-center gap-2">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Saving...
                    </span>
                  ) : (
                    'Save & mark answered'
                  )}
                </button>
              </div>
          </div>
        </div>
      )}
    </Panel>
  )
}

export default QuestionList
