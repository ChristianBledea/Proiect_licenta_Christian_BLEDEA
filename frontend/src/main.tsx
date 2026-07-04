import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.tsx'
import { RoomProvider } from './hooks/useRoom'
import { Toaster } from 'react-hot-toast'

createRoot(document.getElementById('root') as HTMLElement).render(
  <StrictMode>
    <BrowserRouter>
      <RoomProvider>
    <App />
        <Toaster position="top-right" />
      </RoomProvider>
    </BrowserRouter>
  </StrictMode>,
)
