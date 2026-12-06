import type { GlobalVariable } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { RiCloseLine } from '@remixicon/react'
import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { isChatflowAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore } from '@/app/components/workflow/store/workflow'
import { isInWorkflowPage } from '../../constants'
import Item from './item'

const Panel = () => {
  const { t } = useTranslation(['workflow', 'common'] as const)
  const isChatflow = useAtomValue(isChatflowAtom)
  const setShowPanel = useStore((s) => s.setShowGlobalVariablePanel)
  const isWorkflowPage = isInWorkflowPage()

  const globalVariableList: GlobalVariable[] = [
    ...(isChatflow
      ? [
          {
            name: 'conversation_id',
            value_type: 'string' as const,
            description: t(($) => $['globalVar.fieldsDescription.conversationId'], {
              ns: 'workflow',
            }),
          },
          {
            name: 'dialog_count',
            value_type: 'number' as const,
            description: t(($) => $['globalVar.fieldsDescription.dialogCount'], { ns: 'workflow' }),
          },
        ]
      : []),
    {
      name: 'user_id',
      value_type: 'string',
      description: t(($) => $['globalVar.fieldsDescription.userId'], { ns: 'workflow' }),
    },
    {
      name: 'app_id',
      value_type: 'string',
      description: t(($) => $['globalVar.fieldsDescription.appId'], { ns: 'workflow' }),
    },
    {
      name: 'workflow_id',
      value_type: 'string',
      description: t(($) => $['globalVar.fieldsDescription.workflowId'], { ns: 'workflow' }),
    },
    {
      name: 'workflow_run_id',
      value_type: 'string',
      description: t(($) => $['globalVar.fieldsDescription.workflowRunId'], { ns: 'workflow' }),
    },
    // is workflow
    ...(isWorkflowPage && !isChatflow
      ? [
          {
            name: 'timestamp',
            value_type: 'number' as const,
            description: t(($) => $['globalVar.fieldsDescription.triggerTimestamp'], {
              ns: 'workflow',
            }),
          },
        ]
      : []),
  ]

  return (
    <div
      className={cn(
        'relative flex h-full w-105 flex-col rounded-s-2xl border border-components-panel-border bg-components-panel-bg-alt',
      )}
    >
      <div className="flex shrink-0 items-center justify-between p-4 pb-0 system-xl-semibold text-text-primary">
        {t(($) => $['globalVar.title'], { ns: 'workflow' })}
        <div className="flex items-center">
          <button
            type="button"
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            className="flex size-6 items-center justify-center focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={() => setShowPanel(false)}
          >
            <RiCloseLine className="size-4 text-text-tertiary" />
          </button>
        </div>
      </div>
      <div className="shrink-0 px-4 py-1 system-sm-regular text-text-tertiary">
        {t(($) => $['globalVar.description'], { ns: 'workflow' })}
      </div>

      <div className="mt-4 grow overflow-y-auto rounded-b-2xl px-4">
        {globalVariableList.map((item) => (
          <Item key={item.name} payload={item} />
        ))}
      </div>
    </div>
  )
}

export default memo(Panel)
