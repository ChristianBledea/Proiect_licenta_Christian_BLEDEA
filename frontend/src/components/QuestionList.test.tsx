import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import QuestionList from './QuestionList'
import {
  getQuestions,
  getQuestionsGroupedByTopic,
  triggerAIAnswer,
  voteQuestion,
} from '../api/client'

vi.mock('../api/client', () => ({
  getQuestions: vi.fn(),
  getQuestionsGroupedByTopic: vi.fn(),
  markAsAnswered: vi.fn(),
  triggerAIAnswer: vi.fn(),
  voteQuestion: vi.fn(),
}))

const mockedGetQuestions = vi.mocked(getQuestions)
const mockedGetQuestionsGroupedByTopic = vi.mocked(getQuestionsGroupedByTopic)
const mockedVoteQuestion = vi.mocked(voteQuestion)
const mockedTriggerAIAnswer = vi.mocked(triggerAIAnswer)

describe('QuestionList grouped by topics mode', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.localStorage.clear()

    mockedGetQuestions.mockResolvedValue([
      {
        question_id: 'q-flat',
        question_text: 'Flat question',
        status: 'pending',
        created_at: '2026-04-21T01:00:00Z',
        votes: 2,
      },
    ])

    mockedGetQuestionsGroupedByTopic.mockResolvedValue([
      {
        topic: 'Backend',
        question_count: 1,
        total_votes: 4,
        questions: [
          {
            question_id: 'q-group',
            question_text: 'Grouped question',
            author_name: null,
            status: 'pending',
            answer: null,
            answered_by: null,
            created_at: '2026-04-21T02:00:00Z',
            votes: 4,
            similar_to_id: null,
          },
        ],
      },
    ])

    mockedVoteQuestion.mockResolvedValue({
      question_id: 'q-group',
      question_text: 'Grouped question',
      status: 'pending',
      created_at: '2026-04-21T02:00:00Z',
      votes: 5,
    })
    mockedTriggerAIAnswer.mockResolvedValue({
      question_id: 'q-group',
      question_text: 'Grouped question',
      status: 'answered',
      answer: 'AI answer',
      answered_by: 'ai',
      created_at: '2026-04-21T02:00:00Z',
      votes: 5,
    })
  })

  it('renders toggle and switches from flat to grouped mode', async () => {
    render(<QuestionList roomId="room-1" isOrganizer creatorToken="token" hasDocument />)

    expect(await screen.findByText('Flat question')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Group by topics' }))

    expect(await screen.findByText('Backend')).toBeInTheDocument()
    expect(screen.getByText('Grouped question')).toBeInTheDocument()
    expect(mockedGetQuestionsGroupedByTopic).toHaveBeenCalled()
  })

  it('keeps question actions working in grouped mode', async () => {
    render(<QuestionList roomId="room-1" isOrganizer creatorToken="token" hasDocument />)

    fireEvent.click(await screen.findByRole('button', { name: 'Group by topics' }))
    expect(await screen.findByText('Grouped question')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Upvote question' }))
    await waitFor(() => {
      expect(mockedVoteQuestion).toHaveBeenCalledWith('q-group')
    })

    fireEvent.click(screen.getByRole('button', { name: 'Get AI answer' }))
    await waitFor(() => {
      expect(mockedTriggerAIAnswer).toHaveBeenCalledWith('q-group', 'token')
    })
  })

  it('renders grouped error state', async () => {
    mockedGetQuestionsGroupedByTopic.mockRejectedValueOnce(new Error('Grouped endpoint failed'))
    render(<QuestionList roomId="room-1" isOrganizer creatorToken="token" hasDocument />)

    fireEvent.click(await screen.findByRole('button', { name: 'Group by topics' }))

    expect(await screen.findByText('Grouped endpoint failed')).toBeInTheDocument()
  })
})
