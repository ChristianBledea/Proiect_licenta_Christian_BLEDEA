import { useCallback, useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Loader2, Send, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { uploadTranscript } from '../api/client'

interface TranscriptRecorderProps {
  roomId: string
  creatorToken: string
  onTranscriptSaved: () => void
}

interface SpeechRecognitionEvent extends Event {
  resultIndex: number
  results: SpeechRecognitionResultList
}

interface SpeechRecognitionErrorEvent extends Event {
  error: string
  message?: string
}

interface SpeechRecognition extends EventTarget {
  continuous: boolean
  interimResults: boolean
  lang: string
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((event: SpeechRecognitionEvent) => void) | null
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null
  onend: (() => void) | null
  onstart: (() => void) | null
}

declare global {
  interface Window {
    SpeechRecognition?: new () => SpeechRecognition
    webkitSpeechRecognition?: new () => SpeechRecognition
  }
}

const TranscriptRecorder = ({ roomId, creatorToken, onTranscriptSaved }: TranscriptRecorderProps) => {
  const [isRecording, setIsRecording] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [interimTranscript, setInterimTranscript] = useState('')
  const [isSaving, setIsSaving] = useState(false)
  const [isSupported, setIsSupported] = useState(true)
  const [permissionStatus, setPermissionStatus] = useState<'unknown' | 'granted' | 'denied'>('unknown')

  const recognitionRef = useRef<SpeechRecognition | null>(null)
  const transcriptRef = useRef<HTMLDivElement>(null)
  const isRecordingRef = useRef(false)

  useEffect(() => {
    isRecordingRef.current = isRecording
  }, [isRecording])

  useEffect(() => {
    const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition
    if (!SpeechRecognitionAPI) {
      setIsSupported(false)
      return
    }

    const recognition = new SpeechRecognitionAPI()
    recognition.continuous = true
    recognition.interimResults = true
    recognition.lang = 'en-US'

    recognition.onstart = () => setPermissionStatus('granted')

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      let finalTranscript = ''
      let currentInterim = ''

      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i]
        if (result.isFinal) {
          finalTranscript += result[0].transcript + ' '
        } else {
          currentInterim += result[0].transcript
        }
      }

      if (finalTranscript) setTranscript((prev) => prev + finalTranscript)
      setInterimTranscript(currentInterim)
    }

    recognition.onerror = (event: SpeechRecognitionErrorEvent) => {
      if (event.error === 'not-allowed') {
        setPermissionStatus('denied')
        toast.error('Microphone access denied')
        setIsRecording(false)
      } else if (event.error === 'audio-capture') {
        toast.error('No microphone found')
        setIsRecording(false)
      } else if (event.error === 'network') {
        toast.error('Network error during speech recognition')
        setIsRecording(false)
      } else if (event.error !== 'aborted' && event.error !== 'no-speech') {
        toast.error(`Speech recognition error: ${event.error}`)
        setIsRecording(false)
      }
    }

    recognition.onend = () => {
      if (isRecordingRef.current && recognitionRef.current) {
        window.setTimeout(() => {
          if (isRecordingRef.current && recognitionRef.current) {
            recognitionRef.current.start()
          }
        }, 100)
      }
    }

    recognitionRef.current = recognition
    return () => {
      recognitionRef.current?.abort()
      recognitionRef.current = null
    }
  }, [])

  useEffect(() => {
    if (transcriptRef.current) {
      transcriptRef.current.scrollTop = transcriptRef.current.scrollHeight
    }
  }, [transcript, interimTranscript])

  const startRecording = useCallback(async () => {
    if (!recognitionRef.current) {
      toast.error('Speech recognition not available')
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      stream.getTracks().forEach((track) => track.stop())
      setPermissionStatus('granted')
    } catch {
      setPermissionStatus('denied')
      toast.error('Microphone access denied')
      return
    }

    try {
      recognitionRef.current.start()
      setIsRecording(true)
      setInterimTranscript('')
      toast.success('Recording started')
    } catch {
      toast.error('Failed to start recording')
    }
  }, [])

  const stopRecording = useCallback(() => {
    if (!recognitionRef.current) return
    setIsRecording(false)
    recognitionRef.current.stop()
    setInterimTranscript('')
    toast.success('Recording stopped')
  }, [])

  const clearTranscript = () => {
    setTranscript('')
    setInterimTranscript('')
  }

  const saveTranscript = async () => {
    if (!transcript.trim()) {
      toast.error('No transcript to save')
      return
    }

    try {
      setIsSaving(true)
      const result = await uploadTranscript(roomId, transcript.trim(), creatorToken)
      toast.success(`Transcript saved (${result.word_count} words)`)
      onTranscriptSaved()
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to save transcript'
      toast.error(message)
    } finally {
      setIsSaving(false)
    }
  }

  if (!isSupported) {
    return (
      <p className="text-sm text-zinc-500">
        Speech recognition is not available in this browser. Use Chrome, Edge, or Safari.
      </p>
    )
  }

  const wordCount = transcript.trim().split(/\s+/).filter(Boolean).length

  return (
    <section aria-label="Transcript recorder" className="space-y-3">
      {permissionStatus === 'denied' && (
        <div className="rounded-lg border border-red-900/60 bg-red-950/40 p-3 text-xs text-red-300">
          Microphone blocked. Allow access in your browser settings, then try again.
        </div>
      )}

      <div className="flex gap-2">
        {!isRecording ? (
          <button type="button" onClick={startRecording} className="btn-primary flex-1">
            <Mic className="h-4 w-4" />
            Start
          </button>
        ) : (
          <button type="button" onClick={stopRecording} className="btn-danger flex-1">
            <MicOff className="h-4 w-4" />
            Stop
          </button>
        )}
      </div>

      <div
        ref={transcriptRef}
        className={`panel-inset h-32 overflow-y-auto p-3 text-sm leading-relaxed ${
          isRecording ? 'border-red-900/40' : ''
        }`}
      >
        {transcript || interimTranscript ? (
          <>
            <span className="text-zinc-300">{transcript}</span>
            {interimTranscript && (
              <span className="text-zinc-600 italic">{interimTranscript}</span>
            )}
          </>
        ) : (
          <span className="text-zinc-600 italic">
            {isRecording ? 'Listening…' : 'Transcript appears here as you speak.'}
          </span>
        )}
      </div>

      <div className="flex items-center justify-between text-xs text-zinc-600">
        <span className="font-mono">
          {wordCount} {wordCount === 1 ? 'word' : 'words'}
        </span>
        {transcript && (
          <button
            type="button"
            onClick={clearTranscript}
            disabled={isRecording || isSaving}
            className="btn-ghost py-1 text-xs disabled:opacity-40"
          >
            <Trash2 className="h-3 w-3" />
            Clear
          </button>
        )}
      </div>

      <button
        type="button"
        onClick={saveTranscript}
        disabled={!transcript.trim() || isSaving || isRecording}
        className="btn-primary w-full"
      >
        {isSaving ? (
          <span className="inline-flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            Saving...
          </span>
        ) : (
          <span className="inline-flex items-center gap-2">
            <Send className="h-4 w-4" />
            Save for AI context
          </span>
        )}
      </button>
    </section>
  )
}

export default TranscriptRecorder
