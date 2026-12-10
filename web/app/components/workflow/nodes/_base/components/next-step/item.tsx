import type { CommonNodeType } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import BlockIcon from '@/app/components/workflow/block-icon'
import { useNodesInteractions } from '../../../../hooks/use-nodes-interactions'
import { useToolIconSources } from '../../../../hooks/use-tool-icon'
import { useNodesReadOnly } from '../../../../hooks/use-workflow'
import Operator from './operator'

type ItemProps = {
  nodeId: string
  sourceHandle: string
  data: CommonNodeType
}
const Item = ({ nodeId, sourceHandle, data }: ItemProps) => {
  const { t } = useTranslation(['workflow'])
  const [open, setOpen] = useState(false)
  const { nodesReadOnly } = useNodesReadOnly()
  const { handleNodeSelect } = useNodesInteractions()
  const toolIcons = useToolIconSources(data)

  const handleOpenChange = useCallback((v: boolean) => {
    setOpen(v)
  }, [])

  return (
    <div className="group relative flex h-9 cursor-pointer items-center rounded-lg border-[0.5px] border-divider-regular bg-background-default px-2 text-xs text-text-secondary shadow-xs last-of-type:mb-0 hover:bg-background-default-hover">
      <BlockIcon type={data.type} {...toolIcons} className="me-1.5 shrink-0" />
      <div className="grow truncate system-xs-medium text-text-secondary" title={data.title}>
        {data.title}
      </div>
      {!nodesReadOnly && (
        <>
          <Button
            className="me-1 shrink-0 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
            size="small"
            onClick={() => handleNodeSelect(nodeId)}
          >
            {t(($) => $['common.jumpToNode'], { ns: 'workflow' })}
          </Button>
          <div
            className={cn(
              'flex shrink-0 items-center opacity-0 group-focus-within:opacity-100 group-hover:opacity-100',
              open && 'opacity-100',
            )}
          >
            <Operator
              data={data}
              nodeId={nodeId}
              sourceHandle={sourceHandle}
              open={open}
              onOpenChange={handleOpenChange}
            />
          </div>
        </>
      )}
    </div>
  )
}

export default memo(Item)
