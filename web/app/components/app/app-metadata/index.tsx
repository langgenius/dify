import type { AppPartial, UpdateAppPayload } from '@dify/contracts/api/console/apps/types.gen'
import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { ReactNode } from 'react'
import type { IconPickerInputValue } from '@/app/components/base/icon-picker'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'
import { Switch } from '@langgenius/dify-ui/switch'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { matchesKeyboardEvent, useFormatForDisplay } from '@tanstack/react-hotkeys'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AutoAvatarButton } from '@/app/components/base/auto-avatar/auto-avatar-button'
import {
  toManualIconPayload,
  useAutoAvatar,
} from '@/app/components/base/auto-avatar/use-auto-avatar'
import {
  IconPicker,
  IconPickerContent,
  IconPickerIcon,
  IconPickerTrigger,
} from '@/app/components/base/icon-picker'
import AppsFull from '@/app/components/billing/apps-full-in-dialog'
import { getCountQuota, isQuotaReached } from '@/app/components/billing/quota'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'

const SUBMIT_APP_HOTKEY = 'Mod+Enter' satisfies HotkeyChord

type AppMetadataFormProps = {
  appDetail: Pick<
    AppPartial,
    | 'name'
    | 'description'
    | 'icon_type'
    | 'icon'
    | 'icon_background'
    | 'icon_url'
    | 'use_icon_as_answer_icon'
    | 'max_active_requests'
  > &
    Partial<Pick<AppPartial, 'mode'>>
  operation: 'edit' | 'duplicate' | 'create'
  /** Automatically generate an Agent Face logo while typing (used for blank app creation). */
  autoGenerateIcon?: boolean
  nameInputRef: React.RefObject<HTMLInputElement | null>
  isPending: boolean
  onPreparingChange?: (preparing: boolean) => void
  error?: string
  title?: string
  children?: ReactNode
  onSubmit: (body: UpdateAppPayload) => void
}

function toInitialPickerIcon(
  source: Pick<AppPartial, 'icon_type' | 'icon' | 'icon_background' | 'icon_url'>,
): IconPickerInputValue | undefined {
  if (source.icon_type === 'image' && source.icon)
    return { type: 'image', fileId: source.icon, url: source.icon_url ?? '' }
  if (source.icon_type === 'emoji' && source.icon)
    return { type: 'emoji', icon: source.icon, background: source.icon_background }
  if (source.icon_type === 'link' && source.icon) return { type: 'link', url: source.icon }
  return undefined
}

export function AppMetadataForm({
  appDetail,
  operation,
  autoGenerateIcon = false,
  nameInputRef,
  isPending,
  onPreparingChange,
  onSubmit,
  error,
  title,
  children,
}: AppMetadataFormProps) {
  const formatForDisplay = useFormatForDisplay()
  const { t } = useTranslation(['app', 'common', 'explore'])
  const describeRequestError = useRequestErrorDescriber()
  const formRef = useRef<HTMLFormElement>(null)
  const mountedRef = useRef(true)
  const submittingRef = useRef(false)
  const onPreparingChangeRef = useRef(onPreparingChange)
  const [source] = useState(appDetail)
  const [draftFields, setDraftFields] = useState(() => ({
    name: appDetail.name,
    description: appDetail.description ?? '',
  }))
  const [uploadError, setUploadError] = useState('')
  const autoAvatar = useAutoAvatar({
    defaultAuto: autoGenerateIcon,
    initialIcon: toInitialPickerIcon(source),
    name: draftFields.name,
    description: draftFields.description,
    fileName: 'app-icon.png',
    emptySeedName: 'app',
  })

  useEffect(() => {
    onPreparingChangeRef.current = onPreparingChange
  }, [onPreparingChange])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (submittingRef.current) {
        submittingRef.current = false
        onPreparingChangeRef.current?.(false)
      }
    }
  }, [])

  const isEdit = operation === 'edit'
  const busy = isPending || autoAvatar.isUploading
  const { data: quota } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: !isEdit,
      select: (data) => getCountQuota(data.apps),
    }),
  )
  const quotaUnavailable = !isEdit && !quota
  const isFull = !isEdit && !!quota && isQuotaReached(quota)
  // `setUploadError('')` runs at the start of every submit, so any fresh upload error takes precedence over a stale parent error.
  const displayError = uploadError || error

  return (
    <Form
      className="contents"
      ref={formRef}
      onChange={(event) => {
        const formData = new FormData(event.currentTarget)
        const nextName = formData.get('name')
        const nextDescription = formData.get('description')
        setDraftFields({
          name: typeof nextName === 'string' ? nextName : '',
          // Duplicate mode does not render a description field; keep the source description
          // stable so previewing, shuffling, and submit share the same text key.
          description:
            operation === 'duplicate'
              ? (source.description ?? '')
              : typeof nextDescription === 'string'
                ? nextDescription
                : '',
        })
      }}
      onKeyDown={(event) => {
        if (
          busy ||
          submittingRef.current ||
          quotaUnavailable ||
          isFull ||
          event.defaultPrevented ||
          event.nativeEvent.isComposing ||
          !(event.target instanceof Node) ||
          !event.currentTarget.contains(event.target) ||
          !matchesKeyboardEvent(event.nativeEvent, SUBMIT_APP_HOTKEY)
        )
          return
        event.preventDefault()
        event.stopPropagation()
        if (!event.repeat) event.currentTarget.requestSubmit()
      }}
      onFormSubmit={(values, details) => {
        if (details.event.target !== formRef.current) return
        const name = typeof values.name === 'string' ? values.name : ''
        if (busy || submittingRef.current || quotaUnavailable || isFull || !name.trim()) return

        const buildBody = (iconFields: {
          icon_type: UpdateAppPayload['icon_type']
          icon: UpdateAppPayload['icon']
          icon_background?: UpdateAppPayload['icon_background']
        }): UpdateAppPayload => {
          const body: UpdateAppPayload = {
            name,
            ...iconFields,
          }
          if (operation !== 'duplicate')
            body.description = typeof values.description === 'string' ? values.description : ''
          if (isEdit) {
            body.use_icon_as_answer_icon =
              typeof values.use_icon_as_answer_icon === 'boolean'
                ? values.use_icon_as_answer_icon
                : (source.use_icon_as_answer_icon ?? false)
            if (typeof values.max_active_requests === 'number')
              body.max_active_requests = values.max_active_requests
          }
          return body
        }

        if (!autoAvatar.canAutoGenerate || autoAvatar.mode === 'manual') {
          setUploadError('')
          const iconFields = autoAvatar.hasManualSelection
            ? toManualIconPayload(autoAvatar.manualIcon)
            : {
                icon_type: source.icon_type,
                icon: source.icon,
                icon_background: source.icon_background,
              }
          onSubmit(buildBody(iconFields))
          return
        }

        const description =
          operation === 'duplicate'
            ? (source.description ?? '')
            : typeof values.description === 'string'
              ? values.description
              : ''
        submittingRef.current = true
        setUploadError('')
        onPreparingChange?.(true)
        void (async () => {
          return await runWithCleanup(
            async () => {
              try {
                const resolved = await autoAvatar.resolveForSubmit({ name, description })
                if (!mountedRef.current) return
                onSubmit(buildBody(resolved))
              } catch (uploadFailure) {
                if (!mountedRef.current) return
                setUploadError(
                  describeRequestError(
                    uploadFailure,
                    t(($) => $['imageUploader.uploadFromComputerUploadError'], { ns: 'common' }),
                  ),
                )
              }
            },
            () => {
              submittingRef.current = false
              onPreparingChangeRef.current?.(false)
            },
          )
        })()
      }}
    >
      <DialogHeader>
        <DialogTitle>
          {title ??
            (isEdit
              ? t(($) => $.editAppTitle, { ns: 'app' })
              : operation === 'duplicate'
                ? t(($) => $.duplicateTitle, { ns: 'app' })
                : t(($) => $['appCustomize.title'], { ns: 'explore', name: source.name }))}
        </DialogTitle>
        <DialogHeaderCloseButton
          disabled={busy}
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        />
      </DialogHeader>
      <DialogBody className="flex flex-col gap-4">
        {children}
        <Fieldset className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-3 gap-y-1">
          <FieldsetLegend className="col-span-2 py-1">
            {t(($) => $['newApp.captionName'], { ns: 'app' })}
          </FieldsetLegend>
          <div className="relative shrink-0">
            <IconPicker value={autoAvatar.displayIcon} onValueChange={autoAvatar.selectManualIcon}>
              <IconPickerTrigger
                disabled={busy}
                aria-label={t(($) => $['iconPicker.title'], { ns: 'app' })}
                className="flex shrink-0 rounded-[10px]"
              >
                <IconPickerIcon size="large" />
              </IconPickerTrigger>
              <IconPickerContent />
            </IconPicker>
            {autoAvatar.canAutoGenerate && (
              <AutoAvatarButton
                isAutoActive={autoAvatar.isAutoActive}
                isGenerating={autoAvatar.isGenerating}
                disabled={busy}
                size="xs"
                className="absolute -inset-e-1 -bottom-1 rounded-full shadow-xs"
                onClick={autoAvatar.regenerate}
              />
            )}
          </div>
          <Field
            name="name"
            className="contents"
            validate={(value) =>
              typeof value === 'string' && !value.trim()
                ? t(($) => $['appCustomize.nameRequired'], { ns: 'explore' })
                : null
            }
          >
            <Input
              aria-label={t(($) => $['newApp.name'], { ns: 'app' })}
              ref={nameInputRef}
              defaultValue={source.name}
              readOnly={busy}
              placeholder={t(($) => $['newApp.appNamePlaceholder'], { ns: 'app' })}
              required
            />
            <FieldError className="col-span-2" />
          </Field>
        </Fieldset>
        {operation !== 'duplicate' && (
          <Field name="description">
            <FieldLabel>{t(($) => $['newApp.captionDescription'], { ns: 'app' })}</FieldLabel>
            <Textarea
              defaultValue={source.description ?? ''}
              readOnly={busy}
              placeholder={t(($) => $['newApp.appDescriptionPlaceholder'], { ns: 'app' })}
            />
          </Field>
        )}
        {isEdit && (
          <>
            {(source.mode === 'chat' ||
              source.mode === 'advanced-chat' ||
              source.mode === 'agent-chat') && (
              <Field name="use_icon_as_answer_icon">
                <FieldLabel>{t(($) => $['answerIcon.title'], { ns: 'app' })}</FieldLabel>
                <Switch defaultChecked={source.use_icon_as_answer_icon ?? false} disabled={busy} />
                <FieldDescription>
                  {t(($) => $['answerIcon.descriptionInExplore'], { ns: 'app' })}
                </FieldDescription>
              </Field>
            )}
            <Field name="max_active_requests">
              <FieldLabel>{t(($) => $.maxActiveRequests, { ns: 'app' })}</FieldLabel>
              <NumberField
                min={0}
                step={1}
                smallStep={1}
                defaultValue={source.max_active_requests ?? undefined}
                readOnly={busy}
              >
                <NumberFieldGroup>
                  <NumberFieldInput
                    placeholder={t(($) => $.maxActiveRequestsPlaceholder, { ns: 'app' })}
                  />
                  <NumberFieldControls>
                    <NumberFieldIncrement
                      aria-label={t(($) => $['operation.increaseValue'], { ns: 'common' })}
                    />
                    <NumberFieldDecrement
                      aria-label={t(($) => $['operation.decreaseValue'], { ns: 'common' })}
                    />
                  </NumberFieldControls>
                </NumberFieldGroup>
              </NumberField>
              <FieldDescription>{t(($) => $.maxActiveRequestsTip, { ns: 'app' })}</FieldDescription>
              <FieldError />
            </Field>
          </>
        )}
        {isFull && (
          <AppsFull
            loc={operation === 'duplicate' ? 'app-duplicate-create' : 'app-explore-create'}
          />
        )}
        {displayError && (
          <p role="alert" className="body-sm-regular text-text-destructive">
            {displayError}
          </p>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogClose disabled={busy} render={<Button type="button" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          type="submit"
          variant="primary"
          loading={busy}
          disabled={quotaUnavailable || isFull}
        >
          {isEdit
            ? t(($) => $['operation.save'], { ns: 'common' })
            : operation === 'duplicate'
              ? t(($) => $.duplicate, { ns: 'app' })
              : t(($) => $['operation.create'], { ns: 'common' })}
          <KbdGroup>
            {formatForDisplay(SUBMIT_APP_HOTKEY, { parts: true }).map((key) => (
              <Kbd key={key} color="white">
                {key}
              </Kbd>
            ))}
          </KbdGroup>
        </Button>
      </DialogFooter>
    </Form>
  )
}
