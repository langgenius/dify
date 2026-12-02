import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { LogFilterOptions, QueryParam } from './log-filters'
import type { LogIdentity } from '@/features/logs/filters/log-identity'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogExportDialog } from '@/features/log-export/dialog'
import { logIdentityLabels } from '@/features/logs/filters/log-identity'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { consoleQuery } from '@/service/console'
import { toLogFilters } from './log-filters'

const exportsApi = consoleQuery.apps.byAppId.conversationLogExports
const identityOptionsApi = consoleQuery.apps.byAppId.chatConversations.identityOptions.get

export function ConversationLogExportDialog({
  appId,
  appName,
  appMode,
  currentQueryParams,
  filterOptions,
  identityOptions,
  planState,
  timezone,
}: {
  appId: string
  appName: string
  appMode: AppDetailWithSite['mode']
  currentQueryParams: QueryParam
  filterOptions: LogFilterOptions
  identityOptions: LogIdentity[]
  planState: CloudSandboxPlanState
  timezone: string
}) {
  const { t } = useTranslation(['appLog'])
  const [selection, setSelection] = useState(currentQueryParams)
  const { period, customRange, annotation_status, identities, sort_by } = selection
  const query = toLogFilters(
    { period, customRange, annotation_status, identities, sort_by },
    planState,
    timezone,
  )
  const completion = appMode === 'completion'
  const description = completion
    ? 'export.previewCompletionDescription'
    : appMode === 'advanced-chat'
      ? 'export.previewChatflowDescription'
      : 'export.previewConversationDescription'

  return (
    <LogExportDialog
      kind="conversation"
      appId={appId}
      appName={appName}
      planState={planState}
      timezone={timezone}
      exportsApi={exportsApi}
      params={{ app_id: appId }}
      query={query}
      previewDescription={t(($) => $[description], { ns: 'appLog' })}
      onOpen={() => setSelection(currentQueryParams)}
      mapCounts={(preview) =>
        preview?.counts
          ? {
              rows: preview.counts.message_count,
              conversations: completion ? undefined : preview.counts.conversation_count,
            }
          : undefined
      }
      mapLastExport={(task, fileUrl, onViewProgress) => {
        const status = task.filters.annotation_status
        const statusLabel =
          status === 'annotated'
            ? t(($) => $['export.annotated'], { ns: 'appLog' })
            : status === 'not_annotated'
              ? t(($) => $['filter.annotation.not_annotated'], { ns: 'appLog' })
              : undefined
        return {
          status: task.status,
          fileUrl,
          expiresAt: task.expires_at,
          onViewProgress,
          start: task.filters.start,
          end: task.filters.end,
          keyword: task.filters.keyword,
          statusLabel,
          identities: logIdentityLabels(task.filters, task.identity_labels ?? []),
        }
      }}
      buildCreateBody={(counts) => ({
        ...query,
        estimated_rows: counts?.rows,
        identity_labels: identities?.length ? identities : undefined,
      })}
      renderFields={(disabled) => (
        <>
          <LogTimeRangePicker
            variant="field"
            value={selection}
            options={filterOptions.periods}
            onChange={(timeRange) => setSelection((previous) => ({ ...previous, ...timeRange }))}
            timezone={timezone}
            disabled={disabled}
          />
          <Select
            value={annotation_status ?? 'all'}
            items={filterOptions.annotations}
            onValueChange={(nextStatus) =>
              nextStatus &&
              setSelection((previous) => ({ ...previous, annotation_status: nextStatus }))
            }
            disabled={disabled || !filterOptions.hasAnnotationCount}
          >
            <div className="flex flex-col gap-1.5">
              <SelectLabel>{t(($) => $['table.header.status'], { ns: 'appLog' })}</SelectLabel>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
            </div>
            <SelectContent>
              {filterOptions.annotations.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  <SelectItemText>{option.label}</SelectItemText>
                  <SelectItemIndicator />
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <LogIdentityField
            variant="field"
            identityOptionsApi={identityOptionsApi}
            params={{ app_id: appId }}
            options={identityOptions}
            value={identities ?? []}
            onChange={(nextIdentities) =>
              setSelection((previous) => ({ ...previous, identities: nextIdentities }))
            }
            disabled={disabled}
          />
        </>
      )}
    />
  )
}
