import type { SheetActions } from '@langgenius/dify-ui/sheet'
import type { Collection } from '../types'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Sheet, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { basePath } from '@/utils/var'
import { useCanManageTools } from '../hooks/use-tool-permissions'
import { selectWorkflowToolDetail } from '../utils/query-select'
import { toWorkflowToolUpdateBody } from '../utils/request-body'
import { EditWorkflowToolSheetContent } from '../workflow-tool/edit-sheet-content'
import { DetailList, DetailSection } from './detail-section'

type WorkflowToolDetailProps = {
  collection: Collection
  onDeleted: () => void
}

export function WorkflowToolDetail({ collection, onDeleted }: WorkflowToolDetailProps) {
  const { t } = useTranslation(['tools'])
  const canManageTools = useCanManageTools()
  const editSheetActionsRef = useRef<SheetActions>(null)
  const workflowQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryOptions({
      input: { query: { workflow_tool_id: collection.id } },
      select: selectWorkflowToolDetail,
      meta: { errorToast: false },
    }),
  )
  const workflow = workflowQuery.data
  const update = useMutation(
    consoleQuery.workspaces.current.toolProvider.workflow.update.post.mutationOptions(),
  )

  return (
    <>
      <div className="-mx-4 flex gap-1 border-b-[0.5px] border-divider-subtle px-4">
        {workflow && (
          <>
            <a
              href={`${basePath}/app/${workflow.workflow_app_id}/workflow`}
              rel="noreferrer"
              target="_blank"
              className={cn(
                buttonVariants({ variant: 'primary' }),
                'my-3 h-8 min-w-0 flex-1 rounded-lg py-2',
              )}
            >
              <span className="min-w-0 truncate system-sm-medium">
                {t(($) => $.openInStudio, { ns: 'tools' })}
              </span>
              <span
                aria-hidden
                className="i-ri-arrow-right-up-line size-4 shrink-0 rtl:-scale-x-100"
              />
            </a>
            <Sheet
              actionsRef={editSheetActionsRef}
              disablePointerDismissal
              onOpenChange={(open) => {
                // Replaces a read already under way, which may predate the latest change.
                if (open) void workflowQuery.refetch()
              }}
            >
              <SheetTrigger
                disabled={!canManageTools}
                render={
                  <Button variant="secondary" className="my-3 h-8 min-w-0 flex-1 rounded-lg py-2" />
                }
              >
                <span
                  aria-hidden
                  className="i-ri-equalizer-2-line size-4 shrink-0 text-components-button-secondary-text"
                />
                <span className="min-w-0 truncate system-sm-medium text-components-button-secondary-text">
                  {t(($) => $['createTool.editAction'], { ns: 'tools' })}
                </span>
              </SheetTrigger>
              <EditWorkflowToolSheetContent
                tool={{ workflow_tool_id: collection.id }}
                getPayload={(detail) => ({
                  ...detail,
                  parameters: detail.tool.parameters.map((parameter) => ({
                    name: parameter.name,
                    description: parameter.llm_description,
                    form: parameter.form,
                    required: parameter.required,
                    type: parameter.type,
                  })),
                  labels: detail.tool.labels,
                })}
                isSaving={update.isPending}
                onSave={(payload) =>
                  update.mutate(
                    { body: toWorkflowToolUpdateBody(payload) },
                    { onSuccess: () => editSheetActionsRef.current?.close() },
                  )
                }
                onDeleted={() => {
                  editSheetActionsRef.current?.close()
                  onDeleted()
                }}
              />
            </Sheet>
          </>
        )}
      </div>
      <DetailSection query={workflowQuery}>
        <div className="shrink-0 system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $['createTool.toolInput.title'], { ns: 'tools' }).toLocaleUpperCase()}
        </div>
        <DetailList>
          {workflow?.tool.parameters.map((parameter) => (
            <div key={parameter.name} className="mb-1 py-1">
              <div className="mb-1 flex items-center gap-2">
                <span className="code-sm-semibold text-text-secondary">{parameter.name}</span>
                <span className="system-xs-regular text-text-tertiary">{parameter.type}</span>
                <span className="system-xs-medium text-text-warning-secondary">
                  {parameter.required
                    ? t(($) => $['createTool.toolInput.required'], { ns: 'tools' })
                    : ''}
                </span>
              </div>
              <div className="system-xs-regular text-text-tertiary">
                {parameter.llm_description}
              </div>
            </div>
          ))}
        </DetailList>
      </DetailSection>
    </>
  )
}
