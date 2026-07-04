import type { ReactNode } from 'react'
import { ArrowLeft } from 'lucide-react'

interface AppHeaderProps {
  role: string
  title: string
  icon: ReactNode
  accent?: boolean
  onBack?: () => void
  trailing?: ReactNode
}

export function AppHeader({ role, title, icon, accent, onBack, trailing }: AppHeaderProps) {
  return (
    <header className="app-header">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          {onBack && (
            <button type="button" onClick={onBack} className="btn-ghost -ml-2 shrink-0 px-2" aria-label="Go back">
              <ArrowLeft className="h-4 w-4" />
            </button>
          )}
          <div className={`app-header-icon ${accent ? 'app-header-icon-accent' : ''}`}>
            {icon}
          </div>
          <div className="min-w-0">
            <p className="eyebrow">{role}</p>
            <h1 className="truncate text-base font-semibold text-zinc-50">{title}</h1>
          </div>
        </div>
        {trailing && <div className="flex shrink-0 items-center gap-2 sm:gap-3">{trailing}</div>}
      </div>
    </header>
  )
}
