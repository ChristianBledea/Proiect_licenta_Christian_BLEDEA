import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'
import { BarChart3, Clipboard, ClipboardCheck, FileText, Mic, Plus } from 'lucide-react'
import toast from 'react-hot-toast'
import { useRoom } from '../hooks/useRoom'
import DocumentUpload from './DocumentUpload'
import QuestionList from './QuestionList'
import TranscriptRecorder from './TranscriptRecorder'
import { AppHeader } from './ui/AppHeader'
import { PageShell } from './ui/PageShell'
import { Panel } from './ui/Panel'

interface OrganizerLocationState {
  accessCode?: string
  title?: string
  description?: string
}

type ContextTab = 'document' | 'transcript'

const OrganizerView = () => {
  const { roomId: routeRoomId } = useParams<{ roomId: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const { creatorToken } = useRoom()
  const [copied, setCopied] = useState(false)
  const [hasDocument, setHasDocument] = useState(false)
  const [hasTranscript, setHasTranscript] = useState(false)
  const [activeTab, setActiveTab] = useState<ContextTab>('document')

  const state = location.state as OrganizerLocationState | null

  const roomId = routeRoomId ?? ''
  const accessCode =
    state?.accessCode ?? window.localStorage.getItem('qaapp_last_access_code') ?? '------'

  useEffect(() => {
    if (!creatorToken) {
      const stored = window.localStorage.getItem('qaapp_creator_token')
      if (!stored) {
        toast.error('Organizer access required')
        navigate('/', { replace: true })
      }
    }
  }, [creatorToken, navigate])

  const handleCopyCode = async () => {
    try {
      await navigator.clipboard.writeText(accessCode)
      setCopied(true)
      toast.success('Copied')
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      toast.error('Copy failed')
    }
  }

  return (
    <div className="page-shell min-h-screen">
      <AppHeader
        role="Organizer"
        title={state?.title ?? 'Q&A Room'}
        icon={<Plus className="h-4 w-4" strokeWidth={1.75} />}
        trailing={
          <>
            <button
              type="button"
              onClick={() => navigate(`/room/${roomId}/organizer/report`, { state })}
              className="btn-secondary py-2 text-xs"
            >
              <BarChart3 className="h-4 w-4" />
              <span className="hidden sm:inline">Report</span>
            </button>
            <div className="divider-vertical" />
            <span className="chip-code hidden sm:inline-flex">{accessCode}</span>
            <button type="button" onClick={handleCopyCode} className="btn-primary py-2 text-xs">
              {copied ? (
                <>
                  <ClipboardCheck className="h-4 w-4" />
                  <span className="hidden sm:inline">Copied</span>
                </>
              ) : (
                <>
                  <Clipboard className="h-4 w-4" />
                  <span className="hidden sm:inline">Copy</span>
                </>
              )}
            </button>
          </>
        }
      />

      <PageShell>
        <div className="grid gap-5 py-6 lg:grid-cols-[minmax(280px,320px)_1fr] lg:gap-6">
          <aside className="space-y-5">
            {creatorToken && (
              <Panel title="Context" contentClassName="px-4 pb-5 pt-4 sm:px-5">
                <div className="segmented mb-4 flex w-full">
                  <button
                    type="button"
                    onClick={() => setActiveTab('document')}
                    className={`segmented-item flex flex-1 items-center justify-center gap-1.5 ${
                      activeTab === 'document' ? 'segmented-item-active' : ''
                    }`}
                  >
                    <FileText className="h-3.5 w-3.5" />
                    PDF
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab('transcript')}
                    className={`segmented-item flex flex-1 items-center justify-center gap-1.5 ${
                      activeTab === 'transcript' ? 'segmented-item-active' : ''
                    }`}
                  >
                    <Mic className="h-3.5 w-3.5" />
                    Transcript
                  </button>
                </div>

                {activeTab === 'document' ? (
                  <DocumentUpload
                    roomId={roomId}
                    creatorToken={creatorToken}
                    onUploaded={() => setHasDocument(true)}
                  />
                ) : (
                  <TranscriptRecorder
                    roomId={roomId}
                    creatorToken={creatorToken}
                    onTranscriptSaved={() => setHasTranscript(true)}
                  />
                )}
              </Panel>
            )}

            {state?.description && (
              <Panel title="About">
                <p className="text-sm text-zinc-400">{state.description}</p>
              </Panel>
            )}
          </aside>

          <div className="min-w-0">
            <QuestionList
              roomId={roomId}
              isOrganizer
              creatorToken={creatorToken}
              hasDocument={hasDocument || hasTranscript}
            />
          </div>
        </div>
      </PageShell>
    </div>
  )
}

export default OrganizerView
