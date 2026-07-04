import type { ReactNode } from 'react'
import { createContext, useContext, useState } from 'react'

interface RoomContextValue {
  roomId: string | null
  creatorToken: string | null
  participantName: string | null
  setRoomId: (roomId: string | null) => void
  setCreatorToken: (token: string | null) => void
  setParticipantName: (name: string | null) => void
}

const RoomContext = createContext<RoomContextValue | undefined>(undefined)

interface RoomProviderProps {
  children: ReactNode
}

const CREATOR_TOKEN_KEY = 'qaapp_creator_token'
const PARTICIPANT_NAME_KEY = 'qaapp_participant_name'

export function RoomProvider({ children }: RoomProviderProps) {
  const [roomId, setRoomIdState] = useState<string | null>(null)
  const [creatorToken, setCreatorTokenState] = useState<string | null>(() =>
    window.localStorage.getItem(CREATOR_TOKEN_KEY),
  )
  const [participantName, setParticipantNameState] = useState<string | null>(() =>
    window.localStorage.getItem(PARTICIPANT_NAME_KEY),
  )

  const setRoomId = (value: string | null) => {
    setRoomIdState(value)
  }

  const setCreatorToken = (value: string | null) => {
    setCreatorTokenState(value)
    if (value) {
      window.localStorage.setItem(CREATOR_TOKEN_KEY, value)
    } else {
      window.localStorage.removeItem(CREATOR_TOKEN_KEY)
    }
  }

  const setParticipantName = (value: string | null) => {
    setParticipantNameState(value)
    if (value) {
      window.localStorage.setItem(PARTICIPANT_NAME_KEY, value)
    } else {
      window.localStorage.removeItem(PARTICIPANT_NAME_KEY)
    }
  }

  const value: RoomContextValue = {
    roomId,
    creatorToken,
    participantName,
    setRoomId,
    setCreatorToken,
    setParticipantName,
  }

  return <RoomContext.Provider value={value}>{children}</RoomContext.Provider>
}

export function useRoom() {
  const ctx = useContext(RoomContext)
  if (!ctx) {
    throw new Error('useRoom must be used within a RoomProvider')
  }
  return ctx
}


