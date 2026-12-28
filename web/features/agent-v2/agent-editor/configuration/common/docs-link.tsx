import type { ReactNode } from 'react'
import { TextLink } from '@/app/components/base/text-link'

export function DocsLink({ children, href }: { children?: ReactNode; href: string }) {
  return (
    <TextLink href={href} target="_blank">
      {children}
    </TextLink>
  )
}
