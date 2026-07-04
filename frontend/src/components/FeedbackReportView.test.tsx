import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import FeedbackReportView from './FeedbackReportView'
import { getFeedbackReport } from '../api/client'

vi.mock('../api/client', () => ({
  getFeedbackReport: vi.fn(),
  downloadFeedbackReport: vi.fn(),
}))

const mockedGetFeedbackReport = vi.mocked(getFeedbackReport)

function renderView() {
  return render(
    <MemoryRouter initialEntries={['/room/room-123/organizer/report']}>
      <Routes>
        <Route path="/room/:roomId/organizer/report" element={<FeedbackReportView />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('FeedbackReportView', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.localStorage.setItem('qaapp_creator_token', 'token-123')
  })

  it('shows loading then renders report data', async () => {
    mockedGetFeedbackReport.mockResolvedValueOnce({
      room_id: 'room-123',
      generated_at: '2026-04-21T00:00:00Z',
      total_questions: 3,
      answered_questions: 1,
      pending_questions: 2,
      answered_rate: 33.3,
      pending_rate: 66.7,
      top_voted_questions: [],
      top_pending_questions: [],
      common_topics: ['auth', 'api'],
      presentation_files: ['deck.pdf'],
      has_presentation_context: true,
      has_recording_context: false,
      context_feedback_summary: 'Summary text',
    })

    renderView()

    expect(screen.getByText('Loading report...')).toBeInTheDocument()
    expect(await screen.findByText('Feedback Report')).toBeInTheDocument()
    expect(screen.getByText('Summary text')).toBeInTheDocument()
    expect(screen.getByText('auth')).toBeInTheDocument()
  })

  it('shows error state when request fails', async () => {
    mockedGetFeedbackReport.mockRejectedValueOnce(new Error('Could not fetch report'))

    renderView()

    await waitFor(() => {
      expect(screen.getByText('Could not fetch report')).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })
})
