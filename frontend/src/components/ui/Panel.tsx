import type { ReactNode } from 'react'

interface PanelProps {
  id?: string
  title?: string
  description?: string
  action?: ReactNode
  children: ReactNode
  className?: string
  inset?: boolean
  contentClassName?: string
}

export function Panel({
  id,
  title,
  description,
  action,
  children,
  className = '',
  inset,
  contentClassName = 'p-4 sm:p-5',
}: PanelProps) {
  const shell = inset ? 'panel-inset' : 'panel'

  return (
    <section id={id} className={`${shell} overflow-hidden ${className}`}>
      {(title || action) && (
        <div className="flex items-start justify-between gap-3 border-b border-zinc-800 px-4 py-3.5 sm:px-5">
          <div className="min-w-0">
            {title && <h2 className="text-sm font-semibold text-zinc-50">{title}</h2>}
            {description && (
              <p className="mt-0.5 text-xs text-zinc-500">{description}</p>
            )}
          </div>
          {action}
        </div>
      )}
      <div className={contentClassName}>{children}</div>
    </section>
  )
}
