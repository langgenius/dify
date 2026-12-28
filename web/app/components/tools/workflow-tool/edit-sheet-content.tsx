import type { ComponentProps } from 'react'
import type { WorkflowToolProviderResponse } from '../types'
import {
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { selectWorkflowToolDetail } from '../utils/query-select'
import { WorkflowToolForm } from './index'

type WorkflowToolFormProps = ComponentProps<typeof WorkflowToolForm>

type EditWorkflowToolSheetContentProps = Pick<
  WorkflowToolFormProps,
  'isSaving' | 'onDeleted' | 'onSave' | 'nonConflictingOutputNames' | 'outputTypeConflicts'
> & {
  /** The tool to edit, by its own id or by the app it runs. */
  tool: { workflow_tool_id: string } | { workflow_app_id: string }
  getPayload: (detail: WorkflowToolProviderResponse) => WorkflowToolFormProps['payload']
}

export function EditWorkflowToolSheetContent(props: EditWorkflowToolSheetContentProps) {
  const { t } = useTranslation(['common', 'navigation'])

  return (
    <SheetContent className="w-160">
      <SheetHeader>
        <SheetTitle>{t(($) => $['common.workflowAsTool'], { ns: 'navigation' })}</SheetTitle>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <WorkflowToolEditor {...props} />
    </SheetContent>
  )
}

function WorkflowToolEditor({ tool, getPayload, ...formProps }: EditWorkflowToolSheetContentProps) {
  const detailQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.workflow.get.get.queryOptions({
      input: { query: tool },
      select: selectWorkflowToolDetail,
      refetchOnMount: 'always',
      meta: { errorToast: false },
    }),
  )
  // Saving replaces the whole tool, so the form starts from a read made after the sheet opened.
  // Later reads leave the session, and the draft in it, unchanged.
  const [sessionDetail, setSessionDetail] = useState<WorkflowToolProviderResponse>()
  if (!sessionDetail && detailQuery.isFetchedAfterMount && detailQuery.isSuccess)
    setSessionDetail(detailQuery.data)

  if (!sessionDetail)
    return (
      <SheetBody>
        {detailQuery.isFetchedAfterMount && detailQuery.isError ? (
          <LoadError
            isRetrying={detailQuery.isFetching}
            onRetry={() => void detailQuery.refetch()}
          />
        ) : (
          <LoadingPlaceholder className="h-full" />
        )}
      </SheetBody>
    )

  return <WorkflowToolForm {...formProps} payload={getPayload(sessionDetail)} />
}
