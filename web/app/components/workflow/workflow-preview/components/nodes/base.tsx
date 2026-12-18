import type { ReactElement } from 'react'
import type { IterationNodeType } from '@/app/components/workflow/nodes/iteration/types'
import type { NodeProps } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { cloneElement, memo } from 'react'
import { useTranslation } from 'react-i18next'
import BlockIconView from '@/app/components/workflow/block-icon-view'
import { hasAgentV2OutputRoutes } from '@/app/components/workflow/nodes/agent-v2/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { getInlineToolIconSources } from '@/app/components/workflow/utils/tool-icon-sources'
import { hasErrorHandleNode } from '@/app/components/workflow/utils/workflow'
import ErrorHandleOnNode from '../error-handle-on-node'
import { NodeSourceHandle, NodeTargetHandle } from '../node-handle'

type NodeChildElement = ReactElement<Partial<NodeProps>>

type NodeCardProps = NodeProps & {
  children?: NodeChildElement
}

const BaseCard = ({ id, data, children }: NodeCardProps) => {
  const { t } = useTranslation(['workflow', 'workflowLogic'])

  return (
    <div
      className={cn('flex rounded-2xl border-2 border-transparent')}
      style={{
        width:
          data.type === BlockEnum.Iteration || data.type === BlockEnum.Loop ? data.width : 'auto',
        height:
          data.type === BlockEnum.Iteration || data.type === BlockEnum.Loop ? data.height : 'auto',
      }}
    >
      <div
        className={cn(
          'group relative pb-1 shadow-xs',
          'rounded-[15px] border border-transparent',
          'bg-workflow-block-bg hover:shadow-lg',
        )}
        style={{
          width:
            data.type === BlockEnum.Iteration || data.type === BlockEnum.Loop
              ? data.width
              : '240px',
          height:
            data.type === BlockEnum.Iteration || data.type === BlockEnum.Loop
              ? data.height
              : 'auto',
        }}
      >
        <div className={cn('flex items-center rounded-t-2xl px-3 pt-3 pb-2')}>
          <NodeTargetHandle
            id={id}
            data={data}
            handleClassName="top-4! -left-[9px]! translate-y-0!"
            handleId="target"
          />
          {data.type !== BlockEnum.IfElse &&
            data.type !== BlockEnum.QuestionClassifier &&
            data.type !== BlockEnum.HumanInput &&
            !hasAgentV2OutputRoutes(data) && (
              <NodeSourceHandle
                id={id}
                data={data}
                handleClassName="top-4! -right-[9px]! translate-y-0!"
                handleId="source"
              />
            )}
          <BlockIconView
            className="me-2 shrink-0"
            type={data.type}
            size="md"
            {...getInlineToolIconSources(data)}
          />
          <div className="me-1 flex grow items-center truncate system-sm-semibold-uppercase text-text-primary">
            <div title={data.title}>{data.title}</div>
            {data.type === BlockEnum.Iteration && (data as IterationNodeType).is_parallel && (
              <Popover>
                <PopoverTrigger
                  openOnHover
                  aria-label={t(($) => $['nodes.iteration.parallelModeEnableTitle'], {
                    ns: 'workflow',
                  })}
                  className="ms-1 inline-flex rounded-[5px]"
                >
                  <Badge tone="warning">
                    {t(($) => $['nodes.iteration.parallelModeUpper'], { ns: 'workflow' })}
                  </Badge>
                </PopoverTrigger>
                <PopoverContent className="w-45 px-3 py-2 system-xs-regular text-text-tertiary">
                  <PopoverTitle className="font-extrabold">
                    {t(($) => $['nodes.iteration.parallelModeEnableTitle'], {
                      ns: 'workflow',
                    })}
                  </PopoverTitle>
                  <PopoverDescription>
                    {t(($) => $['nodes.iteration.parallelModeEnableDesc'], { ns: 'workflow' })}
                  </PopoverDescription>
                </PopoverContent>
              </Popover>
            )}
          </div>
        </div>
        {data.type !== BlockEnum.Iteration &&
          data.type !== BlockEnum.Loop &&
          children &&
          cloneElement(children, { id, data })}
        {(data.type === BlockEnum.Iteration || data.type === BlockEnum.Loop) && children && (
          <div className="h-[calc(100%-42px)] w-full grow ps-1 pe-1 pb-1">
            {cloneElement(children, { id, data })}
          </div>
        )}
        {hasErrorHandleNode(data.type) && <ErrorHandleOnNode id={id} data={data} />}
        {data.desc && data.type !== BlockEnum.Iteration && data.type !== BlockEnum.Loop && (
          <div className="px-3 pt-1 pb-2 system-xs-regular wrap-break-word whitespace-pre-line text-text-tertiary">
            {data.desc}
          </div>
        )}
      </div>
    </div>
  )
}

export default memo(BaseCard)
