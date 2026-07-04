import type { FormEvent } from 'react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { createRoom } from '../api/client'
import { useRoom } from '../hooks/useRoom'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

const CreateRoom = () => {
  const navigate = useNavigate()
  const { setRoomId, setCreatorToken } = useRoom()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault()
    if (!title.trim()) {
      toast.error('Room title is required')
      return
    }

    try {
      setIsSubmitting(true)
      const response = await createRoom(title.trim(), description.trim() || undefined)
      setRoomId(response.room_id)
      setCreatorToken(response.creator_token)
      window.localStorage.setItem('qaapp_last_access_code', response.access_code)
      toast.success('Room created successfully')
      navigate(`/room/${response.room_id}/organizer`, {
        replace: true,
        state: { accessCode: response.access_code, title, description },
      })
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Unable to create room. Please try again.'
      toast.error(message)
    } finally {
      setIsSubmitting(false)
    }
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

        <Panel title="Create room">
          <form onSubmit={handleSubmit} className="space-y-4" aria-label="Create room form">
            <div>
              <label htmlFor="room-title" className="mb-1.5 block text-sm font-medium text-zinc-300">
                Room title<span className="text-accent-hover">*</span>
              </label>
              <input
                id="room-title"
                name="title"
                required
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                className="input-field"
                placeholder="Room title"
              />
            </div>

            <div>
              <label htmlFor="room-description" className="mb-1.5 block text-sm font-medium text-zinc-300">
                Description <span className="text-xs font-normal text-zinc-600">(optional)</span>
              </label>
              <textarea
                id="room-description"
                name="description"
                rows={3}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                className="input-field resize-none"
                placeholder="Optional"
              />
            </div>

            <button type="submit" disabled={isSubmitting} className="btn-primary w-full py-3">
              {isSubmitting ? (
                <span className="inline-flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  Creating...
                </span>
              ) : (
                'Create room'
              )}
            </button>
          </form>
        </Panel>
      </main>
    </PageShell>
  )
}

export default CreateRoom
