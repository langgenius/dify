'use client'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { FieldCollapse } from '@/app/components/workflow/nodes/_base/components/collapse'
import TreeIndentLine from './variable/object-child-tree-panel/tree-indent-line'

type Props = {
  className?: string
  title?: string
  titleId?: string
  help?: ReactNode
  children: ReactNode
  operations?: ReactNode
  collapsed?: boolean
  onCollapse?: (collapsed: boolean) => void
}

const OutputVars = ({
  title,
  titleId,
  help,
  children,
  operations,
  collapsed,
  onCollapse,
}: Props) => {
  const { t } = useTranslation(['workflow'])
  return (
    <FieldCollapse
      title={title || t(($) => $['nodes.common.outputVars'], { ns: 'workflow' })}
      titleId={titleId}
      help={help}
      actions={operations}
      collapsed={collapsed}
      onCollapse={onCollapse}
    >
      {children}
    </FieldCollapse>
  )
}
type VarItemProps = {
  name: string
  type: string
  description: string
  subItems?: {
    name: string
    type: string
    description: string
  }[]
  isIndent?: boolean
}

export const VarItem = ({ name, type, description, subItems, isIndent }: VarItemProps) => {
  return (
    <div className={cn('flex', isIndent && 'relative -inset-s-1.75')}>
      {isIndent && <TreeIndentLine depth={1} />}
      <div className="py-1">
        <div className="flex">
          <div className="flex items-center leading-4.5">
            <div className="code-sm-semibold text-text-secondary">{name}</div>
            <div className="ms-2 system-xs-regular text-text-tertiary">{type}</div>
          </div>
        </div>
        <div className="mt-0.5 system-xs-regular text-text-tertiary">
          {description}
          {subItems && (
            <div className="ms-2 border-s border-gray-200 ps-2">
              {subItems.map((item, index) => (
                <VarItem
                  key={index}
                  name={item.name}
                  type={item.type}
                  description={item.description}
                />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
export default memo(OutputVars)
