import type { ComponentProps, ReactNode } from 'react'
import type { CredentialForm } from './lazy-form'
import type { FormSchema } from '@/app/components/base/form/types'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter, DialogTitle } from '@langgenius/dify-ui/dialog'
import { isValidElement } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { ConfigurationMethodEnum, ModelModalModeEnum } from '../declarations'

type CredentialFormProps = ComponentProps<typeof CredentialForm>

function isSchemaVisible(showOn: FormSchema['show_on'], values?: Record<string, unknown>) {
  if (!showOn?.length) return true
  return showOn.every((condition) => values?.[condition.variable] === condition.value)
}

function resolveFieldLabel(
  label: FormSchema['label'],
  renderI18nObject: (obj: Record<string, string | null | undefined> | null | undefined) => string,
): ReactNode {
  if (isValidElement(label) || typeof label === 'string') return label
  if (typeof label === 'object' && label !== null)
    return renderI18nObject(label as Record<string, string>)
  return ''
}

function CredentialFieldSkeleton({ label }: { label?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      {label !== undefined && (
        <div className="flex h-6 items-center system-sm-medium text-text-secondary">{label}</div>
      )}
      <SkeletonRectangle className="my-0 h-8 rounded-lg" />
    </div>
  )
}

export function CredentialDialogTitle({
  mode = ModelModalModeEnum.configProviderCredential,
  credential,
}: Pick<CredentialFormProps, 'mode' | 'credential'>) {
  const { t, ready } = useTranslation(['modelProvider'], { useSuspense: false })

  if (!ready)
    return (
      <DialogTitle>
        <SkeletonRectangle className="my-0 h-5 w-40" />
      </DialogTitle>
    )

  if (
    mode === ModelModalModeEnum.configCustomModel ||
    mode === ModelModalModeEnum.addCustomModelToModelList
  )
    return (
      <DialogTitle>
        {t(($) => $['modelProvider.auth.addModel'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  if (mode === ModelModalModeEnum.configModelCredential)
    return (
      <DialogTitle>
        {credential
          ? t(($) => $['modelProvider.auth.editModelCredential'], { ns: 'modelProvider' })
          : t(($) => $['modelProvider.auth.addModelCredential'], { ns: 'modelProvider' })}
      </DialogTitle>
    )

  return (
    <DialogTitle>
      {t(($) => $['modelProvider.auth.apiKeyModal.title'], { ns: 'modelProvider' })}
    </DialogTitle>
  )
}

export function CredentialFieldsSkeleton({
  count,
  showLabels = true,
}: {
  count: number
  showLabels?: boolean
}) {
  const { t } = useTranslation(['common'], { useSuspense: false })

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-4"
    >
      {Array.from({ length: count }, (_, index) => (
        <CredentialFieldSkeleton
          key={index}
          label={showLabels ? <SkeletonRectangle className="w-32" /> : undefined}
        />
      ))}
    </div>
  )
}

export function CredentialFormSkeleton({
  formSchemas,
  defaultValues,
}: {
  formSchemas: FormSchema[]
  defaultValues?: Record<string, unknown>
}) {
  const { t } = useTranslation(['common'], { useSuspense: false })
  const renderI18nObject = useRenderI18nObject()
  const visibleSchemas = formSchemas.filter(({ show_on }) =>
    isSchemaVisible(show_on, defaultValues),
  )

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-4"
    >
      {visibleSchemas.map((schema) => {
        const hasCustomLabel = isValidElement(schema.label)
        const label = resolveFieldLabel(schema.label, renderI18nObject)
        return (
          <CredentialFieldSkeleton
            key={schema.name}
            label={
              <>
                <span className={hasCustomLabel ? 'w-full' : undefined}>
                  {label || schema.name}
                </span>
                {schema.required && !hasCustomLabel && (
                  <span aria-hidden="true" className="ms-1 text-text-destructive-secondary">
                    *
                  </span>
                )}
              </>
            }
          />
        )
      })}
    </div>
  )
}

export function CredentialDialogLoading({
  provider,
  configurateMethod,
  mode = ModelModalModeEnum.configProviderCredential,
}: Pick<CredentialFormProps, 'provider' | 'configurateMethod' | 'mode'>) {
  const { t, ready } = useTranslation(['common'], { useSuspense: false })
  const isPredefined = configurateMethod === ConfigurationMethodEnum.predefinedModel
  const schema = isPredefined
    ? provider.provider_credential_schema
    : provider.model_credential_schema
  const isSelectOnly = mode === ModelModalModeEnum.addCustomModelToModelList
  const rawSchemas = schema?.credential_form_schemas ?? []
  const defaultValues: Record<string, unknown> = {}
  for (const item of rawSchemas) {
    if (item.default !== undefined) defaultValues[item.variable] = item.default
  }
  const visibleSchemaCount = rawSchemas.filter(({ show_on }) =>
    isSchemaVisible(show_on, defaultValues),
  ).length
  // The credential name comes before the provider's own fields, and a new custom model adds its
  // name and type.
  const fieldCount = isSelectOnly
    ? 1
    : visibleSchemaCount + (mode === ModelModalModeEnum.configCustomModel ? 3 : 1)
  const saveButtonText =
    mode === ModelModalModeEnum.addCustomModelToModelList ||
    mode === ModelModalModeEnum.configCustomModel
      ? t(($) => $['operation.add'], { ns: 'common' })
      : t(($) => $['operation.save'], { ns: 'common' })

  return (
    <>
      <DialogBody>
        <CredentialFieldsSkeleton count={fieldCount} showLabels={!isSelectOnly} />
      </DialogBody>
      <DialogFooter>
        {ready ? (
          <>
            <DialogClose render={<Button />}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </DialogClose>
            <Button variant="primary" disabled>
              {saveButtonText}
            </Button>
          </>
        ) : (
          <>
            <SkeletonRectangle className="my-0 h-8 w-16 rounded-lg" />
            <SkeletonRectangle className="my-0 h-8 w-16 rounded-lg" />
          </>
        )}
      </DialogFooter>
    </>
  )
}
