import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { BlockListSkeleton } from './block-list-skeleton'
import { ToolCategoryBar } from './tool-category-bar'
import { ToolType, ViewType } from './types'

type ToolBrowserSkeletonProps = {
  className?: string
  /** Leave out when other sections come before the installed tools; plain rows then fill the list. */
  toolCount?: number
}

export function ToolBrowserSkeleton({ className, toolCount }: ToolBrowserSkeletonProps) {
  const { t } = useTranslation(['tools'])

  return (
    <div className={cn('max-w-125', className)}>
      <ToolCategoryBar inert activeTab={ToolType.All} activeView={ViewType.flat} />
      <div className="flex max-h-116 flex-col overflow-hidden">
        {toolCount !== undefined && (
          <div className="px-3 pt-2 pb-1">
            <span className="system-xs-medium text-text-primary">
              {t(($) => $.allTools, { ns: 'tools' })}
            </span>
          </div>
        )}
        <BlockListSkeleton rows={toolCount ?? 15} />
      </div>
    </div>
  )
}
