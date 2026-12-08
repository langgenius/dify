'use client'
import type { ReactNode } from 'react'
import { memo } from 'react'

type Props = {
  title: string
  content: ReactNode
}

const InfoPanel = ({ title, content }: Props) => {
  return (
    <div>
      <div className="flex flex-col gap-y-0.5 rounded-md bg-workflow-block-parma-bg px-1.25 py-0.75">
        <div className="system-2xs-semibold-uppercase text-text-secondary uppercase">{title}</div>
        <div className="system-xs-regular wrap-break-word text-text-tertiary">{content}</div>
      </div>
    </div>
  )
}
export default memo(InfoPanel)
