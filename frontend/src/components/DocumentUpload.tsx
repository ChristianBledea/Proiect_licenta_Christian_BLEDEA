import type { ChangeEvent, DragEvent } from 'react'
import { useState } from 'react'
import { FileText, Loader2, Upload } from 'lucide-react'
import toast from 'react-hot-toast'
import { uploadDocument } from '../api/client'

interface DocumentUploadProps {
  roomId: string
  creatorToken: string
  onUploaded: () => void
}

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024

const DocumentUpload = ({ roomId, creatorToken, onUploaded }: DocumentUploadProps) => {
  const [file, setFile] = useState<File | null>(null)
  const [isDragging, setIsDragging] = useState(false)
  const [isUploading, setIsUploading] = useState(false)

  const handleFileSelect = (event: ChangeEvent<HTMLInputElement>) => {
    const selectedFile = event.target.files?.[0]
    if (selectedFile) {
      validateAndSetFile(selectedFile)
    }
  }

  const validateAndSetFile = (selectedFile: File) => {
    if (selectedFile.type !== 'application/pdf') {
      toast.error('PDF only')
      return
    }
    if (selectedFile.size > MAX_FILE_SIZE_BYTES) {
      toast.error('Max 10 MB')
      return
    }
    setFile(selectedFile)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    setIsDragging(false)
    const droppedFile = event.dataTransfer.files?.[0]
    if (droppedFile) {
      validateAndSetFile(droppedFile)
    }
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    setIsDragging(true)
  }

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    setIsDragging(false)
  }

  const handleUpload = async () => {
    if (!file) {
      toast.error('Select a file')
      return
    }
    try {
      setIsUploading(true)
      await uploadDocument(roomId, file, creatorToken)
      toast.success('Uploaded')
      onUploaded()
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Upload failed'
      toast.error(message)
    } finally {
      setIsUploading(false)
    }
  }

  return (
    <section aria-label="Document upload" className="space-y-3">
      <div
        onDrop={handleDrop}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        className={`dropzone ${isDragging ? 'dropzone-active' : ''}`}
      >
        <div className="home-card-icon mb-3">
          <Upload className="h-4 w-4" />
        </div>
        <p className="text-sm text-zinc-500">
          PDF, 10 MB.{' '}
          <label className="cursor-pointer text-indigo-400 hover:text-indigo-300">
            Browse
            <input type="file" accept="application/pdf" className="sr-only" onChange={handleFileSelect} />
          </label>
        </p>

        {file && (
          <div className="mt-3 flex max-w-full items-center gap-2 rounded-md border border-zinc-800 bg-zinc-900 px-3 py-1.5">
            <FileText className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
            <span className="truncate text-xs text-zinc-300">{file.name}</span>
          </div>
        )}
      </div>

      <button type="button" onClick={handleUpload} disabled={isUploading || !file} className="btn-primary w-full">
        {isUploading ? (
          <span className="inline-flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            Uploading...
          </span>
        ) : (
          'Upload'
        )}
      </button>
    </section>
  )
}

export default DocumentUpload
