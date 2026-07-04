import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Plus, Users } from 'lucide-react'
import { useEffect } from 'react'
import type React from 'react'
import { useRoom } from './hooks/useRoom'
import CreateRoom from './components/CreateRoom'
import JoinRoom from './components/JoinRoom'
import OrganizerView from './components/OrganizerView'
import ParticipantView from './components/ParticipantView'
import FeedbackReportView from './components/FeedbackReportView'
import AttendeeRecapView from './components/AttendeeRecapView'
import { PageShell } from './components/ui/PageShell'

function Home() {
  const navigate = useNavigate()

  return (
    <PageShell width="default">
      <main className="flex min-h-screen flex-col items-center justify-center px-4 py-16">
        <div className="mb-12 text-center">
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-50 sm:text-4xl">
            Live Q&amp;A Rooms
          </h1>
        </div>

        <div className="grid w-full max-w-2xl gap-5 sm:max-w-3xl sm:grid-cols-2 sm:gap-6">
          <div className="home-card">
            <div className="flex items-center gap-4">
              <div className="home-card-icon">
                <Plus className="h-5 w-5" strokeWidth={1.75} />
              </div>
              <div>
                <p className="eyebrow">Organizer</p>
                <h2 className="mt-1 text-lg font-semibold text-zinc-50">Create room</h2>
              </div>
            </div>
            <button
              type="button"
              onClick={() => navigate('/create')}
              className="btn-secondary mt-8 w-full py-3"
            >
              New session
            </button>
          </div>

          <div className="home-card">
            <div className="flex items-center gap-4">
              <div className="home-card-icon">
                <Users className="h-5 w-5" strokeWidth={1.75} />
              </div>
              <div>
                <p className="eyebrow">Participant</p>
                <h2 className="mt-1 text-lg font-semibold text-zinc-50">Join room</h2>
              </div>
            </div>
            <button
              type="button"
              onClick={() => navigate('/join')}
              className="btn-secondary mt-8 w-full py-3"
            >
              Enter code
            </button>
          </div>
        </div>
      </main>
    </PageShell>
  )
}

interface RequireProps {
  children: React.ReactElement
}

function RequireOrganizer({ children }: RequireProps) {
  const { creatorToken } = useRoom()
  const location = useLocation()
  const storedToken = typeof window !== 'undefined' ? window.localStorage.getItem('qaapp_creator_token') : null

  if (!creatorToken && !storedToken) {
    return <Navigate to="/" replace state={{ from: location }} />
  }

  return children
}

function RequireParticipant({ children }: RequireProps) {
  const { participantName } = useRoom()
  const location = useLocation()
  const storedName =
    typeof window !== 'undefined' ? window.localStorage.getItem('qaapp_participant_name') : null

  if (!participantName && !storedName) {
    return <Navigate to="/" replace state={{ from: location }} />
  }

  return children
}

function ScrollToTop() {
  const { pathname } = useLocation()

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }, [pathname])

  return null
}

function App() {
  return (
    <>
      <ScrollToTop />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/create" element={<CreateRoom />} />
        <Route path="/join" element={<JoinRoom />} />
        <Route
          path="/room/:roomId/organizer"
          element={
            <RequireOrganizer>
              <OrganizerView />
            </RequireOrganizer>
          }
        />
        <Route
          path="/room/:roomId/organizer/report"
          element={
            <RequireOrganizer>
              <FeedbackReportView />
            </RequireOrganizer>
          }
        />
        <Route
          path="/room/:roomId/participant"
          element={
            <RequireParticipant>
              <ParticipantView />
            </RequireParticipant>
          }
        />
        <Route path="/room/:roomId/my-recap" element={<AttendeeRecapView />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  )
}

export default App
