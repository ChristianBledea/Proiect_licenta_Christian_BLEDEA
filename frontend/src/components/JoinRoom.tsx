import type { FormEvent } from 'react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Hash, Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { createAttendeeSession, joinRoom } from '../api/client'
import { useRoom } from '../hooks/useRoom'
import { ensureAttendeeSession } from '../utils/attendeeSession'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

const JoinRoom = () => {
  const navigate = useNavigate()
  const { setRoomId, setParticipantName, participantName } = useRoom()
  const [accessCode, setAccessCode] = useState('')
  const [name, setName] = useState(participantName ?? '')
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [pendingRoom, setPendingRoom] = useState<{
    room_id: string
    title: string
    description?: string
  } | null>(null)

  const completeJoin = async (
    room: { room_id: string; title: string; description?: string },
    displayName: string,
  ) => {
    setRoomId(room.room_id)
    setParticipantName(displayName)
    await ensureAttendeeSession(room.room_id, displayName, createAttendeeSession)
    toast.success('Joined room')
    navigate(`/room/${room.room_id}/participant`, {
      replace: true,
      state: { title: room.title, description: room.description },
    })
  }

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (accessCode.trim().length !== 6) {
      toast.error('Access code must be 6 digits')
      return
    }

    try {
      setIsSubmitting(true)
      const room = await joinRoom(accessCode.trim())
      const displayName = name.trim() || participantName?.trim() || ''

      if (!displayName) {
        setPendingRoom({
          room_id: room.room_id,
          title: room.title,
          description: room.description,
        })
        return
      }

      await completeJoin(room, displayName)
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Unable to join room. Please check the code.'
      toast.error(message)
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleNameSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (!pendingRoom) return

    const displayName = name.trim()
    if (!displayName) {
      toast.error('Enter your name')
      return
    }

    try {
      setIsSubmitting(true)
      await completeJoin(pendingRoom, displayName)
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Unable to join room.'
      toast.error(message)
    } finally {
      setIsSubmitting(false)
    }
  }

  const handleAccessCodeChange = (value: string) => {
    const numericValue = value.replace(/\D/g, '').slice(0, 6)
    setAccessCode(numericValue)
  }

  if (pendingRoom) {
    return (
      <PageShell width="narrow">
        <main className="flex min-h-screen flex-col justify-center py-10">
          <button
            type="button"
            onClick={() => setPendingRoom(null)}
            className="btn-ghost mb-6 w-fit pl-0"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </button>

          <Panel title="Your name">
            <form onSubmit={handleNameSubmit} className="space-y-4" aria-label="Enter display name">
              <p className="text-sm text-zinc-500">
                Enter a display name for this session
              </p>
              <input
                id="name"
                name="name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="input-field"
                placeholder="Your name"
                autoFocus
                required
              />
              <button type="submit" disabled={isSubmitting} className="btn-primary w-full py-3">
                {isSubmitting ? (
                  <span className="inline-flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    Joining...
                  </span>
                ) : (
                  'Continue'
                )}
              </button>
            </form>
          </Panel>
        </main>
      </PageShell>
    )
  }

  return (
    <PageShell width="narrow">
      <main className="flex min-h-screen flex-col justify-center py-10">
        <button
          type="button"
          onClick={() => navigate('/')}
          className="btn-ghost mb-6 w-fit pl-0"
        >
          <ArrowLeft className="h-4 w-4" />
          Back
        </button>

        <Panel title="Join room">
          <form onSubmit={handleSubmit} className="space-y-4" aria-label="Join room form">
            <div>
              <label htmlFor="access-code" className="mb-1.5 block text-sm font-medium text-zinc-300">
                Access code<span className="text-indigo-400">*</span>
              </label>
              <div className="relative">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3.5">
                  <Hash className="h-4 w-4 text-zinc-600" />
                </div>
                <input
                  id="access-code"
                  name="accessCode"
                  inputMode="numeric"
                  pattern="\d{6}"
                  maxLength={6}
                  required
                  value={accessCode}
                  onChange={(event) => handleAccessCodeChange(event.target.value)}
                  className="input-field py-3 pl-10 text-center font-mono text-lg tracking-[0.3em]"
                  placeholder="000000"
                />
              </div>
            </div>

            <div>
              <label htmlFor="name" className="mb-1.5 block text-sm font-medium text-zinc-300">
                Your name{' '}
                {!participantName && (
                  <span className="text-xs font-normal text-zinc-600">(required if not saved)</span>
                )}
              </label>
              <input
                id="name"
                name="name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="input-field"
                placeholder="Your name"
              />
            </div>

            <button type="submit" disabled={isSubmitting} className="btn-primary w-full py-3">
              {isSubmitting ? (
                <span className="inline-flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Joining...
                </span>
              ) : (
                'Join room'
              )}
            </button>
          </form>
        </Panel>
      </main>
    </PageShell>
  )
}

export default JoinRoom
