const ATTENDEE_SESSION_PREFIX = 'attendee_session_'

export function attendeeSessionKey(roomId: string): string {
  return `${ATTENDEE_SESSION_PREFIX}${roomId}`
}

export function getAttendeeSessionId(roomId: string): string | null {
  return window.localStorage.getItem(attendeeSessionKey(roomId))
}

export function setAttendeeSessionId(roomId: string, sessionId: string): void {
  window.localStorage.setItem(attendeeSessionKey(roomId), sessionId)
}

export async function ensureAttendeeSession(
  roomId: string,
  displayName: string,
  createSession: (
    roomId: string,
    name: string,
    sessionId?: string | null,
  ) => Promise<{ session_id: string }>,
): Promise<string> {
  const existing = getAttendeeSessionId(roomId)
  const session = await createSession(roomId, displayName, existing)
  setAttendeeSessionId(roomId, session.session_id)
  return session.session_id
}
