import type { ChecklistItem } from '../../hooks/use-checklist'
import { cn } from '@langgenius/dify-ui/cn'
import { PopoverClose } from '@langgenius/dify-ui/popover'
import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import BlockIcon from '../../block-icon'
import { EditInConsoleLink } from '../../nodes/agent-v2/components/edit-in-console-link'
import { BlockEnum } from '../../types'
import { ItemIndicator } from './item-indicator'

type ChecklistSubItem = {
  key: string
  message: string
}

export const ChecklistNodeGroup = memo(
  ({
    item,
    showGoTo,
    onItemClick,
  }: {
    item: ChecklistItem
    showGoTo: boolean
    onItemClick: (item: ChecklistItem) => void
  }) => {
    const { t } = useTranslation(['workflow'])
    const goToEnabled = showGoTo && item.canNavigate && !item.disableGoTo

    const subItems = useMemo(() => {
      const items: ChecklistSubItem[] = []
      for (let i = 0; i < item.errorMessages.length; i++)
        items.push({ key: `error-${i}`, message: item.errorMessages[i]! })
      if (item.unConnected)
        items.push({
          key: 'unconnected',
          message: t(($) => $['common.needConnectTip'], { ns: 'workflow' }),
        })
      return items
    }, [item.errorMessages, item.unConnected, t])

    return (
      <div className="overflow-clip rounded-[10px] bg-components-panel-on-panel-item-bg">
        <div className="flex items-center gap-2 px-2 pt-2">
          <BlockIcon
            type={item.type as BlockEnum}
            size="sm"
            toolIcon={item.toolIcon}
            toolIconDark={item.toolIconDark}
            toolProviderType={item.toolProviderType}
          />
          <span className="min-w-0 grow truncate text-sm/5 font-medium text-text-primary">
            {item.title}
          </span>
        </div>
        <div className="p-1">
          {subItems.map((sub) => {
            const content = (
              <>
                <ItemIndicator />
                <span
                  className={cn(
                    'min-w-0 grow text-xs/4 text-text-warning',
                    item.type === BlockEnum.AgentV2 ? 'wrap-anywhere' : 'truncate',
                  )}
                >
                  {sub.message}
                </span>
                {goToEnabled && (
                  <div className="flex shrink-0 items-center gap-0.5 pe-0.5 opacity-0 transition-opacity duration-150 group-hover/item:opacity-100">
                    <span className="text-xs/4 font-medium whitespace-nowrap text-text-accent">
                      {t(($) => $['panel.goToFix'], { ns: 'workflow' })}
                    </span>
                    <span
                      className="i-ri-arrow-right-line size-3.5 text-text-accent"
                      aria-hidden="true"
                    />
                  </div>
                )}
              </>
            )
            const className = cn(
              'group/item flex w-full items-center gap-2 rounded-lg px-1 text-start',
              goToEnabled && 'hover:bg-state-base-hover',
            )

            if (goToEnabled) {
              return (
                <PopoverClose
                  key={sub.key}
                  className={cn(className, 'border-none bg-transparent')}
                  title={sub.message}
                  onClick={() => onItemClick(item)}
                >
                  {content}
                </PopoverClose>
              )
            }

            return (
              <div key={sub.key} className={className} title={sub.message}>
                {content}
              </div>
            )
          })}
        </div>
        {item.editAgentId && (
          <div className="flex px-2 pb-2">
            <EditInConsoleLink agentId={item.editAgentId} />
          </div>
        )}
      </div>
    )
  },
)
ChecklistNodeGroup.displayName = 'ChecklistNodeGroup'
