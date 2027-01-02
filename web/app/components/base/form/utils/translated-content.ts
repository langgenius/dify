import type { ReactNode } from 'react'
import type { TypeWithI18N } from '../types'
import { isValidElement } from 'react'

export const getTranslatedContent = ({
  content,
  render,
}: {
  content: ReactNode | string | null | undefined | TypeWithI18N<string> | Record<string, string>
  render: (content: TypeWithI18N<string> | Record<string, string>) => string
}): string => {
  if (isValidElement(content) || typeof content === 'string') return content as string

  if (typeof content === 'object' && content !== null)
    return render(content as TypeWithI18N<string>)

  return ''
}
