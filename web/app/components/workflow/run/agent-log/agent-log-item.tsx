import type { AgentLogItemWithChildren } from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMemo, useState } from 'react'
import useGetIcon from '@/app/components/plugins/install-plugin/base/use-get-icon'
import BlockIcon from '@/app/components/workflow/block-icon'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import NodeStatusIcon from '@/app/components/workflow/nodes/_base/components/node-status-icon'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import StatusContainer from '@/app/components/workflow/run/status-container'
import { BlockEnum } from '@/app/components/workflow/types'

export const ActionLogCount = ({ count }: { count: number }) => <>{`${count} Action Logs`}</>

type AgentLogItemProps = {
  item: AgentLogItemWithChildren
  onShowAgentOrToolLog: (detail: AgentLogItemWithChildren) => void
}
const AgentLogItem = ({ item, onShowAgentOrToolLog }: AgentLogItemProps) => {
  const { label, status, children, data, metadata } = item
  const [expanded, setExpanded] = useState(false)
  const { getIconUrl } = useGetIcon()
  const toolIcon = useMemo(() => {
    const icon = metadata?.icon

    if (icon) {
      if (icon.includes('http')) return icon

      return getIconUrl(icon)
    }

    return ''
  }, [getIconUrl, metadata?.icon])

  const mergeStatus = useMemo(() => {
    if (status === 'start' || status === 'started') return 'running'
    if (status === 'cancelled' || status === 'not_executed') return 'stopped'

    return status
  }, [status])

  return (
    <div className="rounded-[10px] border-[0.5px] border-components-panel-border bg-background-default">
      <button
        type="button"
        className={cn(
          'flex w-full items-center py-2 ps-1.5 pe-3 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          expanded && 'pb-1',
        )}
        onClick={() => setExpanded(!expanded)}
      >
        {expanded ? (
          <span
            aria-hidden="true"
            className="i-ri-arrow-right-s-line size-4 shrink-0 rotate-90 text-text-quaternary"
          />
        ) : (
          <span
            aria-hidden="true"
            className="i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary"
          />
        )}
        <BlockIcon
          className="me-1.5 shrink-0"
          type={toolIcon ? BlockEnum.Tool : BlockEnum.Agent}
          toolIcon={toolIcon}
        />
        <div
          className="grow truncate system-sm-semibold-uppercase text-text-secondary"
          title={label}
        >
          {label}
        </div>
        {!!metadata?.elapsed_time && (
          <div className="me-2 shrink-0 system-xs-regular text-text-tertiary">
            {metadata?.elapsed_time?.toFixed(3)}s
          </div>
        )}
        <NodeStatusIcon status={mergeStatus} />
      </button>
      {expanded && (
        <div className="p-1 pt-0">
          {!!children?.length && (
            <Button
              className="mb-1 flex w-full items-center justify-between"
              variant="tertiary"
              onClick={() => onShowAgentOrToolLog(item)}
            >
              <div className="flex items-center">
                <span
                  aria-hidden="true"
                  className="me-1 i-ri-list-view size-4 shrink-0 text-components-button-tertiary-text"
                />
                <ActionLogCount count={children.length} />
              </div>
              <div className="flex">
                <span
                  aria-hidden="true"
                  className="i-ri-arrow-right-s-line size-4 shrink-0 text-components-button-tertiary-text"
                />
              </div>
            </Button>
          )}
          {item.error && <StatusContainer status={mergeStatus}>{item.error}</StatusContainer>}
          {data && (
            <CodeEditor
              readOnly
              title={<div>{'data'.toLocaleUpperCase()}</div>}
              language={CodeLanguage.json}
              value={data}
              isJSONStringifyBeauty
            />
          )}
        </div>
      )}
    </div>
  )
}

export default AgentLogItem
