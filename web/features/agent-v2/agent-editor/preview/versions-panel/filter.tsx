'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'

export type AgentVersionFilter = 'all' | 'onlyYours'

function FilterItem({
  label,
  selected,
  onClick,
}: {
  label: string
  selected: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      className="flex w-full items-center justify-between gap-x-1 rounded-lg px-2 py-1.5 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
    >
      <span className="min-w-0 flex-1 truncate system-md-regular text-text-primary">{label}</span>
      {selected && (
        <span aria-hidden className="i-ri-check-line size-4 shrink-0 text-text-accent" />
      )}
    </button>
  )
}

export function VersionFilter({
  filterValue,
  onFilterChange,
}: {
  filterValue: AgentVersionFilter
  onFilterChange: (filterValue: AgentVersionFilter) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tWorkflow } = useTranslation(['workflowHistory'])
  const isFiltering = filterValue !== 'all'
  const filterLabel = t(($) => $['agentDetail.versionHistory.filter'])

  return (
    <Popover>
      <Tooltip>
        <TooltipTrigger
          render={
            <PopoverTrigger
              render={
                <IconButton
                  aria-label={filterLabel}
                  className={cn(
                    'shrink-0',
                    isFiltering &&
                      'bg-state-accent-active-alt text-text-accent hover:bg-state-accent-active-alt hover:text-text-accent',
                  )}
                >
                  <span aria-hidden className="i-ri-filter-3-line size-4" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>{filterLabel}</TooltipContent>
      </Tooltip>
      <PopoverContent
        align="end"
        sideOffset={4}
        alignOffset={55}
        className="border-none bg-transparent shadow-none"
      >
        <div className="flex w-62 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg shadow-shadow-shadow-5 backdrop-blur-[5px]">
          <div className="flex flex-col p-1">
            <FilterItem
              label={tWorkflow(($) => $['versionHistory.filter.all'], { ns: 'workflowHistory' })}
              selected={filterValue === 'all'}
              onClick={() => onFilterChange('all')}
            />
            <FilterItem
              label={tWorkflow(($) => $['versionHistory.filter.onlyYours'], {
                ns: 'workflowHistory',
              })}
              selected={filterValue === 'onlyYours'}
              onClick={() => onFilterChange('onlyYours')}
            />
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
