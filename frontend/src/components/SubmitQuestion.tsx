import type { FormEvent } from 'react'
import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { submitQuestion } from '../api/client'
import { useRoom } from '../hooks/useRoom'
import { getAttendeeSessionId } from '../utils/attendeeSession'

interface SubmitQuestionProps {
  roomId: string
  onQuestionSubmitted?: () => void
}

const MAX_LENGTH = 500

const SubmitQuestion = ({ roomId, onQuestionSubmitted }: SubmitQuestionProps) => {
  const { participantName } = useRoom()
  const [question, setQuestion] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    const trimmed = question.trim()
    if (!trimmed) {
      toast.error('Enter a question')
      return
    }
    try {
      setIsSubmitting(true)
      const attendeeSessionId = getAttendeeSessionId(roomId)
      const response = await submitQuestion(roomId, trimmed, {
        attendeeSessionId: attendeeSessionId ?? undefined,
        authorName: attendeeSessionId ? undefined : participantName || undefined,
      })
      setQuestion('')

      if (response.auto_answered) {
        toast.success('Answered from a similar question')
      } else if (response.is_duplicate && response.similar_to_id) {
        toast.success('Linked to a similar question')
      } else {
        toast.success('Submitted')
      }

      onQuestionSubmitted?.()
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Failed to submit'
      toast.error(message)
    } finally {
      setIsSubmitting(false)
    }
  }

  const remaining = MAX_LENGTH - question.length

  return (
    <form onSubmit={handleSubmit} className="space-y-3" aria-label="Submit a question">
      <textarea
        id="question"
        rows={4}
        value={question}
        onChange={(event) => {
          if (event.target.value.length <= MAX_LENGTH) {
            setQuestion(event.target.value)
          }
        }}
        className="input-field resize-none"
        placeholder="Your question"
      />

      <div className="flex items-center justify-between text-xs text-zinc-600">
        <span>{participantName || 'Anonymous'}</span>
        <span className={`font-mono ${remaining < 50 ? 'text-amber-400' : ''}`}>{remaining}</span>
      </div>

      <button type="submit" disabled={isSubmitting} className="btn-primary w-full">
        {isSubmitting ? (
          <span className="inline-flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            Submitting...
          </span>
        ) : (
          'Submit'
        )}
      </button>
    </form>
  )
}

export default SubmitQuestion
