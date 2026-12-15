'use client'

import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { ExternalAgentOverview } from '../../model'
import type { TestFileRules } from './file-limits'
import type { TestAgentRunEvent } from './use-test-run'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { Field, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { matchesKeyboardEvent, useFormatForDisplay } from '@tanstack/react-hotkeys'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { trackEvent } from '@/app/components/base/amplitude/utils'
import { toast } from '@/app/notifications'
import { currentWorkspaceAtom } from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'
import { TestAgentAttachments } from './attachments'
import { getTestFileRules } from './file-limits'
import { TestAgentCompletionAnnouncement, TestAgentResults } from './results'
import { useTestAgentFiles } from './use-test-files'
import { useTestAgentPageSession, useTestAgentRun } from './use-test-run'

type TestAgentProps = { overview: ExternalAgentOverview }

const VISIBLE_EXAMPLE_COUNT = 5
const RUN_TEST_HOTKEY = 'Mod+Enter' satisfies HotkeyChord

function TestAgentSession({
  overview,
  task,
  onTaskChange,
  files,
  rules,
  executionEnabled,
  testRun,
}: TestAgentProps & {
  task: string
  onTaskChange: (task: string) => void
  files: ReturnType<typeof useTestAgentFiles>
  rules: TestFileRules | null
  executionEnabled: boolean
  testRun: ReturnType<typeof useTestAgentRun>
}) {
  const { run, tab, setTab, startRun, stopRun, resetRun } = testRun
  const skills = overview.skills
  const { t } = useTranslation(['agentRoster', 'common'])
  const formatForDisplay = useFormatForDisplay()
  const [expanded, setExpanded] = useState(false)
  const resizeLabel = expanded
    ? t(($) => $['external.overview.collapseTest'])
    : t(($) => $['external.overview.expandTest'])
  const [showAllExamples, setShowAllExamples] = useState(false)
  const taskRef = useRef<HTMLTextAreaElement>(null)
  const formId = useId()
  const actionLabelId = useId()
  const examplesId = useId()
  const examplesLabelId = useId()
  // Each skill supplies its own quick-start request, shared with the Skills section.
  const examples = skills.flatMap((skill, position) => {
    const request = skill.examples.find((example) => example.trim())
    return request
      ? [{ id: `${skill.id}:${skill.name}:${position}`, name: skill.name, request }]
      : []
  })
  const visibleExamples = showAllExamples ? examples : examples.slice(0, VISIBLE_EXAMPLE_COUNT)
  const remaining = examples.length - VISIBLE_EXAMPLE_COUNT
  const isRunning = run?.status === 'running'
  const isStopping = run?.status === 'stopping'
  const isInProgress = isRunning || isStopping
  const unknownRequest = testRun.requestUnknown
  const filesBlockReason =
    isInProgress || unknownRequest
      ? undefined
      : files.attachments.some((file) => file.state === 'error')
        ? t(($) => $['external.overview.testRun.filesFailed'])
        : files.attachments.some((file) => file.state === 'uploading')
          ? t(($) => $['external.overview.testRun.filesUploading'])
          : undefined
  const canRun =
    !isInProgress && (unknownRequest || (executionEnabled && files.ready && task.trim().length > 0))

  function updateTask(value: string) {
    onTaskChange(value)
    resetRun()
  }

  return (
    <DrawerPopup
      initialFocus={taskRef}
      className={cn(
        'pointer-events-auto data-ending-style:shadow-none data-starting-style:shadow-none data-[swipe-direction=right]:top-1 data-[swipe-direction=right]:right-1 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-auto data-[swipe-direction=right]:max-w-[calc(100vw-0.5rem)] data-[swipe-direction=right]:rounded-2xl data-ending-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+0.5rem))] data-starting-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+0.5rem))]',
        expanded ? 'data-[swipe-direction=right]:w-full' : 'data-[swipe-direction=right]:w-100',
      )}
    >
      <div className="relative shrink-0 px-4 pt-3.5 pb-1">
        <DrawerTitle className="pe-16 system-xl-semibold text-text-primary">
          {t(($) => $['external.overview.test'])}
        </DrawerTitle>
        <DrawerDescription className="mt-0.5 system-xs-regular text-text-tertiary">
          {isInProgress
            ? t(($) => $['external.overview.testRun.runningDescription'])
            : t(($) => $['external.overview.testDescription'])}
        </DrawerDescription>
        <div className="absolute end-2.5 top-2.5 flex">
          <Tooltip>
            <TooltipTrigger
              render={
                <IconButton
                  size="lg"
                  aria-label={resizeLabel}
                  onClick={() => setExpanded((value) => !value)}
                >
                  <span
                    aria-hidden
                    className={cn(
                      'size-4',
                      expanded ? 'i-ri-collapse-diagonal-line' : 'i-ri-expand-diagonal-line',
                    )}
                  />
                </IconButton>
              }
            />
            <TooltipContent side="bottom">{resizeLabel}</TooltipContent>
          </Tooltip>
          <DrawerClose
            render={
              <IconButton size="lg" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
                <span aria-hidden className="i-ri-close-line size-4" />
              </IconButton>
            }
          />
        </div>
      </div>
      <DrawerContent className="gap-3 px-4 pt-3 pb-4">
        <Form<{ task: string }>
          id={formId}
          className="shrink-0 space-y-2"
          onKeyDown={(event) => {
            if (
              !canRun ||
              event.defaultPrevented ||
              event.nativeEvent.isComposing ||
              !(event.target instanceof Node) ||
              !event.currentTarget.contains(event.target) ||
              !matchesKeyboardEvent(event.nativeEvent, RUN_TEST_HOTKEY)
            )
              return
            event.preventDefault()
            event.stopPropagation()
            if (!event.repeat) event.currentTarget.requestSubmit()
          }}
          onFormSubmit={(values) => {
            if (!canRun) return
            if (unknownRequest) {
              testRun.recoverRequest()
              return
            }
            const leases = files.selectedLeaseIds()
            if (leases !== null) startRun(values.task, leases)
          }}
        >
          <Field
            name="task"
            validate={(value) =>
              typeof value === 'string' && value.trim()
                ? null
                : t(($) => $['external.overview.requestRequired'])
            }
          >
            <FieldLabel className="system-xs-medium">
              {t(($) => $['external.overview.testRequest'])}
            </FieldLabel>
            <Textarea
              ref={taskRef}
              className={cn(
                isInProgress
                  ? 'field-sizing-content h-auto min-h-0 resize-none bg-components-input-bg-disabled text-text-secondary'
                  : 'h-30 min-h-30 resize-y',
              )}
              readOnly={isInProgress || unknownRequest}
              value={task}
              onValueChange={updateTask}
              placeholder={t(($) => $['external.overview.testRequestPlaceholder'])}
            />
            <FieldError />
          </Field>
          {!run && examples.length > 0 && (
            <div
              id={examplesId}
              role="group"
              aria-labelledby={examplesLabelId}
              className="flex flex-wrap items-center gap-x-2 gap-y-1.5"
            >
              <span id={examplesLabelId} className="system-xs-regular text-text-tertiary">
                {t(($) => $['external.overview.examples'])}
              </span>
              {visibleExamples.map((example) => (
                <Button
                  key={example.id}
                  type="button"
                  size="small"
                  variant="secondary"
                  className="h-auto min-h-6 max-w-full py-1 whitespace-normal"
                  onClick={() => {
                    updateTask(example.request)
                    taskRef.current?.focus()
                  }}
                >
                  {example.name}
                </Button>
              ))}
              {remaining > 0 && (
                <Button
                  type="button"
                  size="small"
                  variant="ghost"
                  className="text-text-tertiary"
                  aria-expanded={showAllExamples}
                  aria-controls={examplesId}
                  onClick={() => setShowAllExamples((value) => !value)}
                >
                  {showAllExamples
                    ? t(($) => $['external.overview.fewerExamples'])
                    : t(($) => $['external.overview.moreExamples'], { remaining })}
                </Button>
              )}
            </div>
          )}
        </Form>
        {!isInProgress && (
          <TestAgentAttachments
            attachments={files.attachments}
            rules={rules}
            failure={files.failure}
            disabled={!executionEnabled || unknownRequest}
            onPaste={(...values) => {
              const error = files.pasteLink(...values)
              if (!error) resetRun()
              return error
            }}
            onUpload={(selected) => {
              const accepted = files.uploadFiles(selected)
              if (accepted) resetRun()
              return accepted
            }}
            onRetry={(id) => {
              if (files.retry(id)) resetRun()
            }}
            onRemove={(id) => {
              files.remove(id)
              resetRun()
            }}
          />
        )}
        <Tooltip disabled={!filesBlockReason}>
          <TooltipTrigger
            render={
              <Button
                form={formId}
                type={isInProgress ? 'button' : 'submit'}
                variant={isInProgress ? 'secondary' : 'primary'}
                size={isInProgress ? 'medium' : 'large'}
                className={cn('w-full shrink-0 rounded-lg', isStopping && 'h-9 flex-row-reverse')}
                loading={isStopping || testRun.isSubmitting}
                disabled={isRunning ? !run.currentInvocationId : !isInProgress && !canRun}
                focusableWhenDisabled={filesBlockReason ? true : undefined}
                aria-labelledby={actionLabelId}
                onClick={
                  isRunning
                    ? (event) => {
                        event.preventDefault()
                        stopRun()
                      }
                    : undefined
                }
              />
            }
          >
            {!isStopping && (
              <span
                aria-hidden
                className={cn('size-4', isRunning ? 'i-ri-stop-circle-line' : 'i-ri-play-line')}
              />
            )}
            <span id={actionLabelId}>
              {isStopping
                ? t(($) => $['external.overview.testRun.stoppingLabel'])
                : isRunning
                  ? t(($) => $['external.overview.testRun.stop'])
                  : t(($) => $['external.overview.sendRequest'])}
            </span>
            {!isInProgress && (
              <KbdGroup aria-hidden>
                {formatForDisplay(RUN_TEST_HOTKEY, { parts: true }).map((key) => (
                  <Kbd key={key} color="white">
                    {key}
                  </Kbd>
                ))}
              </KbdGroup>
            )}
          </TooltipTrigger>
          <TooltipContent side="bottom">{filesBlockReason}</TooltipContent>
        </Tooltip>
        {unknownRequest && !isInProgress && (
          <div className="flex flex-wrap items-center gap-2">
            <p className="min-w-0 flex-1 system-xs-regular text-text-tertiary">
              {t(($) => $['external.api.inFlight'])}
            </p>
            <Button
              type="button"
              variant="secondary"
              size="small"
              onClick={() => {
                resetRun()
                taskRef.current?.focus()
              }}
            >
              {t(($) => $['external.api.discardAndStartOver'])}
            </Button>
          </div>
        )}
        {!executionEnabled && (
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['external.overview.testRun.executionUnavailable'])}
          </p>
        )}
        {testRun.failure && !run && (
          <div role="alert" className="space-y-2 system-xs-regular text-text-destructive">
            <p>{testRun.failure}</p>
          </div>
        )}
        <TestAgentCompletionAnnouncement run={run} />
        {run && (
          <div className="mt-5 shrink-0">
            <TestAgentResults run={run} tab={tab} onTabChange={setTab} />
          </div>
        )}
      </DrawerContent>
    </DrawerPopup>
  )
}

function ExternalAgentTestPage({ overview }: TestAgentProps) {
  const { t } = useTranslation(['agentRoster'])
  const workspace = useAtomValue(currentWorkspaceAtom)
  const [open, setOpen] = useState(false)
  const [task, setTask] = useState('')
  const pageSessionId = useTestAgentPageSession()
  const capabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({
      input: { query: { agent_id: overview.asset.id } },
    }),
  )
  const rules = capabilities.data ? getTestFileRules(capabilities.data, overview.inputModes) : null
  const notificationRef = useRef<string | null>(null)
  const triggerLabelId = useId()

  function dismissNotification() {
    if (notificationRef.current !== null) {
      toast.dismiss(notificationRef.current)
      notificationRef.current = null
    }
  }

  function trackTestAgent(event: { action: 'opened' } | TestAgentRunEvent) {
    if (!workspace.id || !workspace.plan) return
    trackEvent('external_agent_test', {
      workspace_id: workspace.id,
      workspace_plan: workspace.plan,
      external_agent_id: overview.asset.id,
      ...event,
    })
  }

  function changeOpen(nextOpen: boolean) {
    if (nextOpen) {
      dismissNotification()
      if (!open) trackTestAgent({ action: 'opened' })
    }
    setOpen(nextOpen)
  }

  const files = useTestAgentFiles({ agentId: overview.asset.id, pageSessionId, rules })
  const testRun = useTestAgentRun({
    overview,
    pageSessionId,
    onRunEvent: trackTestAgent,
    onAccepted: (ids) => files.markSubmitted(ids),
    onCompleted(outcome) {
      // The open panel already presents the result at the action's owner.
      if (open) return
      dismissNotification()
      notificationRef.current = toast(
        outcome === 'succeeded'
          ? t(($) => $['external.overview.testRun.finishedToast'])
          : t(($) => $['external.overview.testRun.failedToast']),
        {
          type: outcome === 'succeeded' ? 'success' : 'error',
          actionProps: {
            children: t(($) => $['external.overview.testRun.viewResult']),
            variant: 'primary',
            onClick() {
              testRun.setTab('result')
              changeOpen(true)
            },
          },
        },
      )
    },
  })
  const isInProgress = testRun.run?.status === 'running' || testRun.run?.status === 'stopping'

  useEffect(
    () => () => {
      if (notificationRef.current !== null) toast.dismiss(notificationRef.current)
    },
    [],
  )

  return (
    <Drawer
      modal={false}
      disablePointerDismissal
      swipeDirection="right"
      open={open}
      onOpenChange={changeOpen}
    >
      <DrawerTrigger render={<Button variant="secondary" aria-labelledby={triggerLabelId} />}>
        <span
          aria-hidden
          className={cn(
            'size-4',
            isInProgress
              ? 'i-ri-loader-2-line animate-spin motion-reduce:animate-none'
              : 'i-ri-play-circle-line',
          )}
        />
        <span id={triggerLabelId}>
          {isInProgress
            ? t(($) => $['external.overview.testing'])
            : t(($) => $['external.overview.test'])}
        </span>
      </DrawerTrigger>
      <DrawerPortal>
        <DrawerViewport className="pointer-events-none">
          <TestAgentSession
            overview={overview}
            task={task}
            onTaskChange={setTask}
            files={files}
            rules={rules}
            executionEnabled={capabilities.data?.enabled === true}
            testRun={testRun}
          />
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}

export function ExternalAgentTestPanel({ overview }: TestAgentProps) {
  return (
    <ExternalAgentTestPage
      key={`${overview.asset.tenant_id}:${overview.asset.id}`}
      overview={overview}
    />
  )
}
