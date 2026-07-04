import { describe, expect, it } from 'vitest'
import { contextSummaryText, formatRate, hasQuestions } from './feedbackReportUtils'

describe('feedback report utils', () => {
  it('formats rates with one decimal place', () => {
    expect(formatRate(33.333)).toBe('33.3%')
    expect(formatRate(Number.NaN)).toBe('0%')
  })

  it('provides fallback context summary when summary is null', () => {
    expect(contextSummaryText(null)).toContain('No additional context feedback summary')
    expect(contextSummaryText('Room feedback context detected')).toBe('Room feedback context detected')
  })

  it('checks whether question lists are empty', () => {
    expect(hasQuestions([])).toBe(false)
    expect(
      hasQuestions([
        {
          question_id: 'q1',
          question_text: 'Question',
          votes: 1,
          status: 'pending',
          created_at: '2026-04-21T01:00:00Z',
        },
      ]),
    ).toBe(true)
  })
})
