import type { FeedbackReportQuestion } from '../types'

export function formatReportDate(dateString: string): string {
  const date = new Date(dateString)
  if (Number.isNaN(date.getTime())) {
    return 'Unknown date'
  }

  return date.toLocaleString()
}

export function formatRate(value: number): string {
  if (!Number.isFinite(value)) {
    return '0%'
  }
  return `${value.toFixed(1)}%`
}

export function contextSummaryText(summary: string | null): string {
  return summary ?? 'No additional context feedback summary is available for this room yet.'
}

export function hasQuestions(questions: FeedbackReportQuestion[]): boolean {
  return questions.length > 0
}
