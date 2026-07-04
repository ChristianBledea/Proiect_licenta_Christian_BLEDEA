export interface Room {
  room_id: string
  title: string
  description?: string
  access_code?: string
  has_document: boolean
  has_transcript?: boolean
}

export interface Question {
  question_id: string
  question_text: string
  author_name?: string
  status: 'pending' | 'answered'
  answer?: string
  answered_by?: 'human' | 'ai'
  created_at: string
  votes: number
  // Duplicate detection fields
  is_duplicate?: boolean
  similar_to_id?: string | null
  auto_answered?: boolean
}

export interface CreateRoomResponse {
  room_id: string
  access_code: string
  creator_token: string
}

export interface CreateQuestionResponse extends Question {
  is_duplicate?: boolean
  similar_to_id?: string | null
  auto_answered?: boolean
}

export interface AnswerQuestionResponse {
  status: string
  similar_questions_updated?: number
}

export interface TranscriptUploadResponse {
  success: boolean
  word_count: number
  message?: string
}

export interface FeedbackReportQuestion {
  question_id: string
  question_text: string
  votes: number
  status: 'pending' | 'answered'
  created_at: string
}

export interface FollowUpItem {
  id: string
  text: string
  used: boolean
  created_at: string
}

export interface QuestionFollowUpsReportItem {
  question_id: string
  question_text: string
  votes: number
  status: 'pending' | 'answered'
  follow_ups: FollowUpItem[]
}

export interface TopicGroupConfidence {
  topic: string
  confidence: number
  question_count: number
}

export type Severity = 'high' | 'medium' | 'low'

export interface KnowledgeGapUncoveredItem {
  question_id: string
  question_text: string
  votes: number
  severity: Severity
  // Optional and intentionally not surfaced in the primary UI; can be exposed
  // in a "Details" tooltip if needed.
  max_similarity?: number
}

export interface KnowledgeGapUntouchedItem {
  source: 'pdf' | 'transcript'
  location: string
  topic_label: string
  summary: string
  excerpt: string
  severity: Severity
  suggested_action: string
  max_similarity?: number
}

export interface KnowledgeGapCluster {
  topic: string
  question_ids: string[]
  sample_questions: string[]
  total_votes: number
  severity: Severity
  suggested_action: string
}

export interface KnowledgeGapSummary {
  explanation: string
  total_questions: number
  questions_with_gaps: number
  coverage_rate: number
  untouched_count: number
  uncovered_count: number
  uncovered_clusters: KnowledgeGapCluster[]
}

export interface FeedbackReport {
  room_id: string
  generated_at: string
  total_questions: number
  answered_questions: number
  pending_questions: number
  answered_rate: number
  pending_rate: number
  top_voted_questions: FeedbackReportQuestion[]
  top_pending_questions: FeedbackReportQuestion[]
  common_topics: string[]
  presentation_files: string[]
  has_presentation_context: boolean
  has_recording_context: boolean
  context_feedback_summary: string | null
  // New presenter follow-ups fields. Optional for backward compat with older
  // backend responses and existing test fixtures.
  presenter_follow_ups?: QuestionFollowUpsReportItem[]
  presenter_follow_up_total?: number
  presenter_follow_up_used?: number
  // Grouping confidence + knowledge-gap signals. Optional so older fixtures
  // and key-less / doc-less rooms keep rendering without empty shells.
  topic_group_confidences?: TopicGroupConfidence[]
  knowledge_gap_uncovered?: KnowledgeGapUncoveredItem[]
  knowledge_gap_untouched?: KnowledgeGapUntouchedItem[]
  knowledge_gap_summary?: KnowledgeGapSummary
}

export interface GroupedTopicQuestion {
  question_id: string
  question_text: string
  author_name: string | null
  status: 'pending' | 'answered'
  answer: string | null
  answered_by: 'human' | 'ai' | null
  created_at: string
  votes: number
  similar_to_id: string | null
}

export interface GroupedTopicQuestions {
  topic: string
  question_count: number
  total_votes: number
  questions: GroupedTopicQuestion[]
}

export interface FollowUpSuggestionsResponse {
  question_id: string
  question_text: string
  answer: string | null
  follow_ups: FollowUpItem[]
  generated_at: string
}

export interface MarkFollowUpUsedResponse {
  follow_up_id: string
  question_id: string
  used: boolean
}

export interface AttendeeSessionResponse {
  session_id: string
  room_id: string
  display_name: string
  created_at: string
  last_seen_at: string
}

export interface RelatedSlideItem {
  location: string
  excerpt: string
}

export interface AttendeeQuestionDigestItem {
  question_id: string
  question_text: string
  status: 'pending' | 'answered'
  answer: string | null
  answered_by: 'human' | 'ai' | null
  related_slides: RelatedSlideItem[]
  engagement: 'asked' | 'upvoted' | 'still_open'
}

export interface AttendeeDigestResponse {
  session_id: string | null
  attendee_name: string
  room_id: string
  room_title: string
  related_topics: string[]
  your_questions: AttendeeQuestionDigestItem[]
  questions_you_upvoted: AttendeeQuestionDigestItem[]
  still_open: AttendeeQuestionDigestItem[]
  digest_markdown: string
  generated_at: string
}
