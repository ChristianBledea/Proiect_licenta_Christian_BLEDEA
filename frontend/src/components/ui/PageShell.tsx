import type { ReactNode } from 'react'

interface PageShellProps {
  children: ReactNode
  width?: 'narrow' | 'default' | 'wide'
}

const widthClass = {
  narrow: 'max-w-lg',
  default: 'max-w-6xl',
  wide: 'max-w-7xl',
}

export function PageShell({ children, width = 'default' }: PageShellProps) {
  return (
    <div className="page-shell">
      <div className={`mx-auto w-full px-4 sm:px-6 ${widthClass[width]}`}>{children}</div>
    </div>
  )
}
