import type {
  CallLogMessage,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import { Button } from '@langgenius/dify-ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { useTranslation } from 'react-i18next'
import FileListInLog from '@/app/components/base/file-uploader/file-list-in-log'
import { getSupportFileType } from '@/app/components/base/file-uploader/utils'
import { TextLink } from '@/app/components/base/text-link'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { API_PREFIX } from '@/config'
import useTimestamp from '@/hooks/use-timestamp'
import { TransferMethod } from '@/types/app'
import { MetaDataRow } from '../meta'
import StatusContainer from '../status-container'

function serializeCallValue(value: unknown): string {
  return typeof value === 'string' ? value : (JSON.stringify(value, null, 2) ?? '')
}

function CallValue({
  title,
  value,
  footer,
}: {
  title: string
  value: unknown
  footer?: ReactNode
}) {
  if (value == null && !footer) return null

  const text = value == null ? '' : serializeCallValue(value)

  return (
    <CodeEditor
      readOnly
      title={title}
      language={CodeLanguage.json}
      value={text}
      height={Math.min(234, Math.max(80, 36 + 18 * text.split('\n').length))}
      footer={footer}
    />
  )
}

function CallDetailSection({
  label,
  count,
  children,
}: {
  label: string
  count?: number
  children: ReactNode
}) {
  return (
    <Collapsible className="overflow-hidden rounded-lg bg-components-input-bg-normal">
      <CollapsibleTrigger className="group/call-section flex min-h-8 w-full items-center gap-1 rounded-lg px-3 py-2 text-start system-xs-semibold-uppercase text-text-secondary focus-visible:-outline-offset-2">
        <span>{label}</span>
        {count !== undefined && (
          <span className="system-xs-regular text-text-tertiary">{count}</span>
        )}
        <span
          aria-hidden
          className="ms-auto i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary group-data-panel-open/call-section:rotate-90"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel>{children}</CollapsiblePanel>
    </Collapsible>
  )
}

function CallMessage({ message }: { message: CallLogMessage }) {
  const { t } = useTranslation(['agentV2', 'workflow'])
  const labels = {
    authorization_required: () =>
      t(($) => $['nodes.tool.authorizationRequired'], { ns: 'workflow' }),
    input_required: () => t(($) => $['agentDetail.configure.answer.call.inputRequired']),
    input_unavailable: () => t(($) => $['agentDetail.configure.answer.call.inputUnavailable']),
    needs_input: () => t(($) => $['agentDetail.configure.answer.call.inputRequired']),
    progress: () => t(($) => $['agentDetail.title']),
    supplement: () => t(($) => $['agentDetail.configure.answer.call.followUp']),
  } satisfies Record<CallLogMessage['type'], () => string>

  return (
    <li className="flex flex-col gap-1 border-t border-divider-subtle px-3 py-2 system-xs-regular">
      <span className="system-xs-medium text-text-tertiary">{labels[message.type]()}</span>
      {message.payload != null && (
        <p className="wrap-break-word whitespace-pre-wrap text-text-secondary">
          {serializeCallValue(message.payload)}
        </p>
      )}
    </li>
  )
}

function CallMetadata({ detail }: { detail: ConsoleCallLogDetail }) {
  const { t, i18n } = useTranslation(['runLog', 'appLog', 'agentV2'])
  const { formatDate } = useTimestamp()
  const reason = detail.status_details.reason

  return (
    <dl className="border-t border-divider-subtle px-1 py-1">
      <MetaDataRow label={t(($) => $['meta.startTime'])}>
        {formatDate(
          detail.created_at,
          t(($) => $.dateTimeFormat, { ns: 'appLog' }),
        )}
      </MetaDataRow>
      {detail.usage && (
        <MetaDataRow label={t(($) => $['meta.tokens'])}>
          {detail.usage.total_tokens.toLocaleString(i18n.language)}
        </MetaDataRow>
      )}
      {reason && (
        <MetaDataRow label={t(($) => $['toolCallLimit.reason'], { ns: 'agentV2' })}>
          <code className="wrap-break-word">{reason}</code>
        </MetaDataRow>
      )}
    </dl>
  )
}

function callFiles(files: NonNullable<ConsoleCallLogDetail['files']>): FileEntity[] {
  return files.map((file) => ({
    id: file.reference,
    name: file.name,
    size: file.size,
    type: file.mime_type,
    progress: 100,
    transferMethod: TransferMethod.remote_url,
    supportFileType: getSupportFileType(file.name, file.mime_type),
    url:
      file.download_url && URL.canParse(API_PREFIX)
        ? new URL(file.download_url, API_PREFIX).href
        : (file.download_url ?? file.source_url ?? undefined),
  }))
}

export function SubagentCallDetail({
  detail,
  subagentCalls,
  onOpenPreviousCall,
  onLoadMoreMessages,
  isLoadingMoreMessages,
}: {
  detail: ConsoleCallLogDetail
  subagentCalls?: ReactNode
  onOpenPreviousCall?: (callId: string) => void
  onLoadMoreMessages?: () => void
  isLoadingMoreMessages?: boolean
}) {
  const { t } = useTranslation(['agentV2', 'workflow', 'runLog'])
  const { status, status_details: statusDetails, previous_call_id: previousCallId } = detail
  const previousLocation = detail.previous_location
  const openPrevious =
    previousCallId && previousLocation?.call_id === previousCallId && onOpenPreviousCall
      ? () => onOpenPreviousCall(previousCallId)
      : undefined
  const messages = detail.messages ?? []
  const messageCount = detail.last_sequence ?? messages.length
  const files = detail.files ?? []
  const fileList =
    files.length > 0 ? (
      <FileListInLog fileList={[{ varName: '', list: callFiles(files) }]} />
    ) : undefined

  return (
    <div className="flex flex-col gap-1 px-1 pb-1">
      {status === 'failed' && (
        <StatusContainer status="failed" announceChanges={false}>
          {statusDetails.reason === 'native_agent_run_limit_exceeded'
            ? t(($) => $['agentDetail.configure.preview.errors.agentRunLimitExceeded'])
            : t(($) => $['tracing.status.failed'], { ns: 'workflow' })}
        </StatusContainer>
      )}
      {previousCallId && (
        <div className="flex flex-wrap items-center gap-x-1 px-3 py-1 system-xs-regular text-text-tertiary">
          <span>{t(($) => $['subagentCalls.continuesFrom'])}</span>
          {openPrevious ? (
            <button
              type="button"
              className="inline-flex min-w-0 items-center gap-0.5 rounded-sm system-xs-medium wrap-break-word text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={openPrevious}
            >
              <span className="min-w-0">{previousCallId}</span>
              <span aria-hidden className="i-ri-arrow-right-up-line size-3 shrink-0" />
            </button>
          ) : (
            <span className="min-w-0 wrap-break-word">{previousCallId}</span>
          )}
        </div>
      )}
      <CallValue title={t(($) => $['common.input'], { ns: 'workflow' })} value={detail.input} />
      <CallValue
        title={t(($) => $['common.output'], { ns: 'workflow' })}
        value={detail.output}
        footer={fileList}
      />
      {messageCount > 0 && (
        <CallDetailSection label={t(($) => $['subagentCalls.messages'])} count={messageCount}>
          <ol>
            {messages.map((message) => (
              <CallMessage key={message.sequence} message={message} />
            ))}
          </ol>
          {detail.has_more && onLoadMoreMessages && (
            <div className="px-3 pb-2">
              <Button
                variant="ghost"
                size="small"
                onClick={onLoadMoreMessages}
                loading={isLoadingMoreMessages}
              >
                {t(($) => $['common.loadMore'], { ns: 'workflow' })}
              </Button>
            </div>
          )}
        </CallDetailSection>
      )}
      {subagentCalls}
      <CallDetailSection label={t(($) => $['meta.title'], { ns: 'runLog' })}>
        <CallMetadata detail={detail} />
      </CallDetailSection>
      {detail.target_execution && (
        <div className="px-3 py-1 system-xs-medium">
          <TextLink href={`/agents/${encodeURIComponent(detail.target_execution.agent_id)}/logs`}>
            {t(($) => $['subagentCalls.openAgentLogs'])}
          </TextLink>
        </div>
      )}
    </div>
  )
}
