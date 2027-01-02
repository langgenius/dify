import type { ReactNode } from 'react'
import { Link } from 'react-router'

type DetailSidebarReturnLinkProps = {
  href: string
  children: ReactNode
}

export function DetailSidebarReturnLink({ href, children }: DetailSidebarReturnLinkProps) {
  return (
    <Link
      to={href}
      className="me-auto inline-flex h-8 min-w-0 items-center rounded-lg py-2 ps-0.5 pe-1.5 system-sm-semibold-uppercase text-text-secondary outline-offset-0 outline-state-accent-solid transition-colors hover:bg-background-default-hover hover:text-text-primary focus-visible:outline-2 focus-visible:outline-solid"
    >
      <span
        aria-hidden
        className="i-ri-arrow-left-s-line size-4 shrink-0 text-text-tertiary rtl:rotate-180"
      />
      <span className="truncate">{children}</span>
    </Link>
  )
}
