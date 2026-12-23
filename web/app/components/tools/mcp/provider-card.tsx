'use client'
import type { ReactNode } from 'react'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot, StatusDotSkeleton } from '@langgenius/dify-ui/status-dot'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Icon from '@/app/components/plugins/card/base/card-icon'
import { useCanManageMCP } from '@/app/components/tools/hooks/use-tool-permissions'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import OperationMenu from './detail/operation-menu'

type MCPCardContentProps = {
  icon: ReactNode
  name: ReactNode
  identifier: ReactNode
  summary: ReactNode
  status: ReactNode
}

function MCPCardContent({ icon, name, identifier, summary, status }: MCPCardContentProps) {
  return (
    <>
      <div className="flex shrink-0 items-center gap-3 rounded-t-xl p-4">
        {icon}
        <div className="flex min-w-0 grow flex-col gap-1">
          {name}
          {identifier}
        </div>
      </div>
      <div className="flex items-center gap-1 rounded-b-xl ps-4 pe-2.5 pt-1.5 pb-2.5">
        <div className="flex min-w-0 flex-1 items-center gap-2">{summary}</div>
        {status}
      </div>
    </>
  )
}

export function MCPCardSkeleton() {
  return (
    <div className="flex flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs">
      <MCPCardContent
        icon={<Skeleton className="size-10 rounded-[10px]" />}
        name={<SkeletonText className="w-2/5 system-md-semibold" />}
        identifier={<SkeletonText className="w-3/5 system-xs-regular" />}
        summary={<SkeletonText className="w-40 system-xs-regular" />}
        status={<StatusDotSkeleton size="sm" />}
      />
    </div>
  )
}

type Props = {
  currentProvider?: ToolWithProvider
  data: ToolWithProvider
  handleSelect: (providerID: string) => void
  onEdit: (providerID: string) => void
  onDelete: (providerID: string) => void
}

const MCPCard = ({ currentProvider, data, onEdit, onDelete, handleSelect }: Props) => {
  const { t } = useTranslation(['tools'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const canManageMCP = useCanManageMCP()
  const isConfigured = data.is_team_authorization && data.tools.length > 0
  const updatedAtText = data.updated_at
    ? `${t(($) => $['mcp.updateTime'], { ns: 'tools' })} ${formatTimeFromNow(data.updated_at * 1000)}`
    : undefined

  const [isOperationShow, setIsOperationShow] = useState(false)

  const handleSelectProvider = useCallback(() => {
    handleSelect(data.id)
  }, [data.id, handleSelect])

  return (
    <div
      className={cn(
        'group relative flex flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs hover:bg-components-panel-on-panel-item-bg-hover',
        currentProvider?.id === data.id &&
          'border-components-option-card-option-selected-border bg-components-panel-on-panel-item-bg-hover',
      )}
    >
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={currentProvider?.id === data.id}
        onClick={handleSelectProvider}
        className="flex w-full flex-col rounded-xl text-start focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <MCPCardContent
          icon={<Icon src={data.icon} darkSrc={data.icon_dark} category="mcp" />}
          name={
            <div className="truncate system-md-semibold text-text-secondary" title={data.name}>
              {data.name}
            </div>
          }
          identifier={
            <div
              className="truncate system-xs-regular text-text-tertiary"
              title={data.server_identifier}
            >
              {data.server_identifier}
            </div>
          }
          summary={
            <>
              {data.tools.length > 0 && (
                <div className="min-w-0 truncate system-xs-regular text-text-tertiary">
                  {t(($) => $['mcp.toolsCount'], { ns: 'tools', count: data.tools.length })}
                </div>
              )}
              {!data.tools.length && (
                <div className="min-w-0 truncate system-xs-regular text-text-tertiary">
                  {t(($) => $['mcp.noTools'], { ns: 'tools' })}
                </div>
              )}
              {updatedAtText && (
                <>
                  <div className="system-xs-regular text-divider-deep">·</div>
                  <div
                    className="truncate system-xs-regular text-text-tertiary"
                    title={updatedAtText}
                  >
                    {updatedAtText}
                  </div>
                </>
              )}
            </>
          }
          status={
            isConfigured ? (
              <span className="flex shrink-0 items-center">
                <span className="sr-only">{t(($) => $['mcp.configured'], { ns: 'tools' })}</span>
                <StatusDot status="success" size="sm" />
              </span>
            ) : (
              <div className="flex shrink-0 items-center gap-1 rounded-md border border-util-colors-red-red-500 bg-components-badge-bg-red-soft px-1.5 py-0.5 system-xs-medium text-util-colors-red-red-500">
                {t(($) => $['mcp.noConfigured'], { ns: 'tools' })}
                <StatusDot status="error" size="sm" />
              </div>
            )
          }
        />
      </button>
      {canManageMCP && (
        <div
          className={cn(
            'absolute inset-e-2.5 top-2.5',
            isOperationShow
              ? 'pointer-events-auto opacity-100'
              : 'pointer-events-none opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100',
          )}
        >
          <OperationMenu
            onOpenChange={setIsOperationShow}
            onEdit={() => onEdit(data.id)}
            onRemove={() => onDelete(data.id)}
          />
        </div>
      )}
    </div>
  )
}
export default MCPCard
