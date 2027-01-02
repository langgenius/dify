import type { ViewType } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { useToolTabs } from './hooks'
import { ToolType } from './types'
import ViewTypeSelect from './view-type-select'

type ToolCategoryBarProps = {
  activeTab: ToolType
  activeView: ViewType
  inert?: boolean
  onTabChange?: (tab: ToolType) => void
  onViewChange?: (view: ViewType) => void
}

export function ToolCategoryBar({
  activeTab,
  activeView,
  inert,
  onTabChange,
  onViewChange,
}: ToolCategoryBarProps) {
  const tabs = useToolTabs()

  return (
    <div
      inert={inert}
      className="flex items-center justify-between border-b border-divider-subtle px-3"
    >
      <div className="flex h-8 items-center space-x-1">
        {tabs.map((tab) => (
          <button
            type="button"
            className={cn(
              'flex h-6 items-center rounded-md border-0 bg-transparent px-2 hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              'text-xs font-medium text-text-secondary',
              activeTab === tab.key && 'bg-state-base-hover-alt',
            )}
            key={tab.key}
            aria-pressed={activeTab === tab.key}
            onClick={() => onTabChange?.(tab.key)}
          >
            {tab.name}
          </button>
        ))}
      </div>
      {(activeTab === ToolType.All || activeTab === ToolType.BuiltIn) && (
        <ViewTypeSelect viewType={activeView} onChange={(view) => onViewChange?.(view)} />
      )}
    </div>
  )
}
