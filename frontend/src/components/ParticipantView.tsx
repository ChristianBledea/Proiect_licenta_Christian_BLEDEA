import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { BookOpen, MessageCircle, User } from 'lucide-react'
import { createAttendeeSession } from '../api/client'
import { useRoom } from '../hooks/useRoom'
import { ensureAttendeeSession } from '../utils/attendeeSession'
import SubmitQuestion from './SubmitQuestion'
import QuestionList from './QuestionList'
import { AppHeader } from './ui/AppHeader'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

interface ParticipantLocationState {
  title?: string
  description?: string
}

const ParticipantView = () => {
  const { roomId: routeRoomId } = useParams<{ roomId: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const { participantName } = useRoom()
  const state = location.state as ParticipantLocationState | null
  const roomId = routeRoomId ?? ''
  const [refreshTrigger, setRefreshTrigger] = useState(0)

  useEffect(() => {
    if (!roomId || !participantName) return
    void ensureAttendeeSession(roomId, participantName, createAttendeeSession).catch(() => {
      // Session resume is best-effort; question submit will still work without it.
    })
  }, [roomId, participantName])

  useEffect(() => {
    const formElement = document.getElementById('submit-question-section')
    if (formElement) {
      formElement.scrollIntoView({ behavior: 'smooth' })
    }
  }, [])

  const handleFabClick = () => {
    const formElement = document.getElementById('submit-question-section')
    if (formElement) {
      formElement.scrollIntoView({ behavior: 'smooth', block: 'start' })
      const textarea = formElement.querySelector('textarea')
      if (textarea instanceof HTMLTextAreaElement) {
        textarea.focus()
      }
    }
  }

  return (
    <div className="page-shell min-h-screen">
      <AppHeader
        role="Participant"
        title={state?.title ?? 'Q&A Room'}
        icon={<User className="h-4 w-4" strokeWidth={1.75} />}
        trailing={
          <>
            <button
              type="button"
              onClick={() => navigate(`/room/${roomId}/my-recap`, { state })}
              className="btn-secondary py-2 text-xs"
            >
              <BookOpen className="h-4 w-4" />
              <span className="hidden sm:inline">My recap</span>
            </button>
            <div className="chip">
              <span className="status-dot bg-emerald-500" />
              {participantName || 'Anonymous'}
            </div>
          </>
        }
      />

      <PageShell>
        <div className="grid gap-5 py-6 lg:grid-cols-[minmax(280px,320px)_1fr] lg:gap-6">
          <aside className="space-y-4">
            <Panel
              id="submit-question-section"
              title="Ask"
              contentClassName="px-4 pb-4 sm:px-5 sm:pb-5"
            >
              <SubmitQuestion roomId={roomId} onQuestionSubmitted={() => setRefreshTrigger((p) => p + 1)} />
            </Panel>

            {state?.description && (
              <Panel title="About">
                <p className="text-sm text-zinc-400">{state.description}</p>
              </Panel>
            )}
          </aside>

          <div className="min-w-0 pb-20 sm:pb-6">
            <QuestionList
              roomId={roomId}
              isOrganizer={false}
              refreshTrigger={refreshTrigger}
            />
          </div>
        </div>
      </PageShell>

      <button
        type="button"
        onClick={handleFabClick}
        className="btn-primary fixed bottom-6 right-6 z-30 shadow-float sm:hidden"
        aria-label="Ask a question"
      >
        <MessageCircle className="h-4 w-4" />
        Ask
      </button>
    </div>
  )
}

export default ParticipantView
