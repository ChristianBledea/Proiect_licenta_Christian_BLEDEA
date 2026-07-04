import axios from 'axios'
import type { 
  AnswerQuestionResponse, 
  AttendeeDigestResponse,
  AttendeeSessionResponse,
  CreateQuestionResponse, 
  CreateRoomResponse, 
  FeedbackReport,
  FollowUpSuggestionsResponse,
  GroupedTopicQuestions,
  MarkFollowUpUsedResponse,
  Question, 
  Room,
  TranscriptUploadResponse 
} from '../types'

const CREATOR_TOKEN_STORAGE_KEY = 'qaapp_creator_token'

function requireCreatorToken(): string {
  const creatorToken = window.localStorage.getItem(CREATOR_TOKEN_STORAGE_KEY)
  if (!creatorToken) {
    throw new Error('Organizer access required to manage follow-up questions.')
  }
  return creatorToken
}

const api = axios.create({
  baseURL: 'http://localhost:8000/api',
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    // Re-throw with a friendlier message where possible
    if (error.response?.data?.detail) {
      throw {
        ...error,
        message: error.response.data.detail as string,
      }
    }
    throw error
  },
)

export async function createRoom(title: string, description?: string): Promise<CreateRoomResponse> {
  const response = await api.post<CreateRoomResponse>('/rooms', { title, description })
  return response.data
}

export async function joinRoom(accessCode: string): Promise<Room> {
  const response = await api.get<Room>(`/rooms/${accessCode}`)
  return response.data
}

export async function getRoomStatus(roomId: string, creatorToken: string): Promise<Room> {
  const response = await api.get<Room>(`/rooms/${roomId}/status`, {
    headers: {
      'X-Creator-Token': creatorToken,
    },
  })
  return response.data
}

export async function uploadDocument(roomId: string, file: File, creatorToken: string) {
  const formData = new FormData()
  formData.append('file', file)

  const response = await api.post<{ chunks: number }>(`/rooms/${roomId}/document`, formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
      'X-Creator-Token': creatorToken,
    },
  })

  return response.data
}

export async function uploadTranscript(
  roomId: string,
  transcript: string,
  creatorToken: string,
): Promise<TranscriptUploadResponse> {
  const response = await api.post<TranscriptUploadResponse>(
    `/rooms/${roomId}/transcript`,
    { transcript },
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function getQuestions(roomId: string): Promise<Question[]> {
  const response = await api.get<Question[]>(`/rooms/${roomId}/questions`)
  return response.data
}

export async function getQuestionsGroupedByTopic(roomId: string): Promise<GroupedTopicQuestions[]> {
  const response = await api.get<GroupedTopicQuestions[]>(`/rooms/${roomId}/questions/grouped-by-topic`)
  return response.data
}

export async function submitQuestion(
  roomId: string,
  questionText: string,
  options?: { attendeeSessionId?: string; authorName?: string },
): Promise<CreateQuestionResponse> {
  const headers: Record<string, string> = {}
  if (options?.attendeeSessionId) {
    headers['X-Attendee-Session-Id'] = options.attendeeSessionId
  }

  const body: { question_text: string; author_name?: string } = {
    question_text: questionText,
  }
  if (!options?.attendeeSessionId && options?.authorName) {
    body.author_name = options.authorName
  }

  const response = await api.post<CreateQuestionResponse>(`/rooms/${roomId}/questions`, body, {
    headers,
  })
  return response.data
}

export async function voteQuestion(
  questionId: string,
  attendeeSessionId?: string,
): Promise<Question> {
  const headers: Record<string, string> = {}
  if (attendeeSessionId) {
    headers['X-Attendee-Session-Id'] = attendeeSessionId
  }

  const response = await api.post<Question>(`/questions/${questionId}/vote`, undefined, { headers })
  return response.data
}

export async function markAsAnswered(
  questionId: string,
  creatorToken: string,
  answer?: string,
): Promise<Question & AnswerQuestionResponse> {
  const response = await api.post<Question & AnswerQuestionResponse>(
    `/questions/${questionId}/mark_answered`,
    { answer },
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function triggerAIAnswer(
  questionId: string,
  creatorToken: string,
): Promise<(Question & AnswerQuestionResponse) | { status: string }> {
  const response = await api.post<(Question & AnswerQuestionResponse) | { status: string }>(
    `/questions/${questionId}/trigger_ai`,
    {},
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function listFollowUps(
  questionId: string,
): Promise<FollowUpSuggestionsResponse> {
  const creatorToken = requireCreatorToken()
  const response = await api.get<FollowUpSuggestionsResponse>(
    `/questions/${questionId}/follow-ups`,
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function generateFollowUps(
  questionId: string,
): Promise<FollowUpSuggestionsResponse> {
  const creatorToken = requireCreatorToken()
  const response = await api.post<FollowUpSuggestionsResponse>(
    `/questions/${questionId}/follow-ups`,
    {},
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function markFollowUpUsed(
  followUpId: string,
): Promise<MarkFollowUpUsedResponse> {
  const creatorToken = requireCreatorToken()
  const response = await api.post<MarkFollowUpUsedResponse>(
    `/questions/follow-ups/${followUpId}/use`,
    {},
    {
      headers: {
        'X-Creator-Token': creatorToken,
      },
    },
  )
  return response.data
}

export async function getFeedbackReport(roomId: string, creatorToken: string): Promise<FeedbackReport> {
  const response = await api.get<FeedbackReport>(`/rooms/${roomId}/feedback-report`, {
    headers: {
      'X-Creator-Token': creatorToken,
    },
  })
  return response.data
}

export async function downloadFeedbackReport(
  roomId: string,
  format: 'csv' | 'json',
  creatorToken: string,
): Promise<{ blob: Blob; contentDisposition?: string }> {
  const response = await api.get<Blob>(`/rooms/${roomId}/feedback-report/download`, {
    params: { format },
    headers: {
      'X-Creator-Token': creatorToken,
    },
    responseType: 'blob',
  })

  return {
    blob: response.data,
    contentDisposition: response.headers['content-disposition'],
  }
}

export async function createAttendeeSession(
  roomId: string,
  displayName: string,
  sessionId?: string | null,
): Promise<AttendeeSessionResponse> {
  const body: { display_name: string; session_id?: string } = {
    display_name: displayName,
  }
  if (sessionId) {
    body.session_id = sessionId
  }

  const response = await api.post<AttendeeSessionResponse>(
    `/rooms/${roomId}/attendee-sessions`,
    body,
  )
  return response.data
}

export async function getAttendeeDigest(
  roomId: string,
  sessionId: string,
): Promise<AttendeeDigestResponse> {
  const response = await api.get<AttendeeDigestResponse>(`/rooms/${roomId}/attendee-digest`, {
    params: { session_id: sessionId },
  })
  return response.data
}

export async function getAttendeeDigestByName(
  roomId: string,
  displayName: string,
): Promise<AttendeeDigestResponse> {
  const response = await api.get<AttendeeDigestResponse>(
    `/rooms/${roomId}/attendee-digest/by-name`,
    { params: { display_name: displayName } },
  )
  return response.data
}
