import type {
  EndpointProviderConfigI18nResponse,
  EndpointProviderConfigResponse,
  EndpointUpdatePayload,
  ProviderConfigType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { PluginDetail } from '../types'
import type {
  CredentialFormSchema,
  TypeWithI18N,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import {
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import Form from '@/app/components/header/account-setting/model-provider-page/model-modal/Form'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { ReadmeEntrance } from '../readme-panel/entrance'

const NAME_FIELD = {
  type: 'text-input',
  name: 'name',
  label: {
    en_US: 'Endpoint Name',
    zh_Hans: '端点名称',
    ja_JP: 'エンドポイント名',
    pt_BR: 'Nome do ponto final',
    fr_FR: 'Nom du point de terminaison',
  },
  placeholder: {
    en_US: 'Endpoint Name',
    zh_Hans: '端点名称',
    ja_JP: 'エンドポイント名',
    pt_BR: 'Nome do ponto final',
    fr_FR: 'Nom du point de terminaison',
  },
  required: true,
  default: '',
  help: null,
} satisfies EndpointProviderConfigResponse

type Props = {
  open?: boolean
  settings: EndpointProviderConfigResponse[]
  defaultValues?: Record<string, unknown>
  onCancel: () => void
  onSaved: (value: EndpointUpdatePayload) => void
  isPending?: boolean
  pluginDetail: PluginDetail
}

const fieldTypes: Record<ProviderConfigType, FormTypeEnum> = {
  'text-input': FormTypeEnum.textInput,
  'secret-input': FormTypeEnum.secretInput,
  select: FormTypeEnum.select,
  boolean: FormTypeEnum.checkbox,
  'app-selector': FormTypeEnum.appSelector,
  'model-selector': FormTypeEnum.modelSelector,
  'array[tools]': FormTypeEnum.multiToolSelector,
}

const toFormLabel = (label: EndpointProviderConfigI18nResponse): TypeWithI18N => ({
  en_US: label.en_US,
  zh_Hans: label.zh_Hans ?? label.en_US,
  pt_BR: label.pt_BR ?? label.en_US,
  ja_JP: label.ja_JP ?? label.en_US,
  fr_FR: label.fr_FR ?? label.en_US,
})

const toFormSchema = (field: EndpointProviderConfigResponse): CredentialFormSchema => ({
  name: field.name,
  variable: field.name,
  type: fieldTypes[field.type],
  label: toFormLabel(field.label ?? { en_US: field.name }),
  required: field.required ?? false,
  show_on: [],
  tooltip: field.help ? toFormLabel(field.help) : undefined,
  placeholder: field.placeholder ? toFormLabel(field.placeholder) : undefined,
  scope: field.scope ?? undefined,
  url: field.url ?? undefined,
  options: (field.options ?? []).map((option) => ({
    value: option.value,
    label: toFormLabel(option.label),
    show_on: [],
  })),
})

const EndpointModal = ({ open = true, onCancel, ...rest }: Props) => {
  return (
    <Sheet
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onCancel()
      }}
    >
      <SheetContent className="w-100">
        <EndpointModalContent {...rest} />
      </SheetContent>
    </Sheet>
  )
}

function EndpointModalContent({
  settings,
  defaultValues,
  onSaved,
  isPending,
  pluginDetail,
}: Omit<Props, 'open' | 'onCancel'>) {
  const getValueFromI18nObject = useRenderI18nObject()
  const { t } = useTranslation(['common', 'plugin', 'tools'])
  const fields = [NAME_FIELD, ...settings]
  const formSchemas = fields.map(toFormSchema)
  const [validationError, setValidationError] = useState<{ message: string } | null>(null)
  const validationErrorRef = useRef<HTMLParagraphElement>(null)
  const [tempCredential, setTempCredential] = useState<Record<string, unknown>>(() => {
    const values: Record<string, unknown> = {
      ...Object.fromEntries(
        fields
          .filter((field) => field.default !== undefined)
          .map((field) => [field.name, field.default]),
      ),
      ...defaultValues,
    }
    for (const field of fields) {
      const value = values[field.name]
      if (field.type !== 'boolean' || (field.required && value === '')) continue
      if (typeof value === 'string')
        values[field.name] = value === 'true' || value === '1' || value === 'True'
      else if (typeof value === 'number') values[field.name] = value === 1
    }
    return values
  })

  useEffect(() => {
    if (validationError) validationErrorRef.current?.focus()
  }, [validationError])

  const handleSave = () => {
    if (isPending) return
    for (const field of fields) {
      const value = tempCredential[field.name]
      if (field.required && (value === undefined || value === null || value === '')) {
        setValidationError({
          message: t(($) => $['errorMsg.fieldRequired'], {
            ns: 'common',
            field: field.label ? getValueFromI18nObject(toFormLabel(field.label)) : field.name,
          }),
        })
        return
      }
    }
    const { name, ...values } = tempCredential
    if (typeof name !== 'string' || name.length === 0) return
    onSaved({ name, settings: values })
  }

  return (
    <>
      <SheetHeader>
        <SheetTitle>{t(($) => $['detailPanel.endpointModalTitle'], { ns: 'plugin' })}</SheetTitle>
        <SheetDescription>
          {t(($) => $['detailPanel.endpointModalDesc'], { ns: 'plugin' })}
        </SheetDescription>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <ReadmeEntrance pluginDetail={pluginDetail} className="shrink-0 py-2" />
      <form
        className="flex min-h-0 flex-1 flex-col"
        onSubmit={(event) => {
          event.preventDefault()
          handleSave()
        }}
      >
        <SheetBody>
          {validationError && (
            <p
              ref={validationErrorRef}
              role="alert"
              tabIndex={-1}
              className="mb-2 system-sm-regular text-text-destructive"
            >
              {validationError.message}
            </p>
          )}
          <Form
            value={tempCredential}
            onChange={(v) => {
              setTempCredential(v)
              setValidationError(null)
            }}
            formSchemas={formSchemas}
            isEditMode={true}
            readonly={isPending}
            inputClassName="bg-components-input-bg-normal hover:bg-components-input-bg-hover"
            fieldMoreInfo={(item) =>
              item.url ? (
                <TextLink href={item.url} target="_blank" className="body-xs-regular">
                  {t(($) => $.howToGet, { ns: 'tools' })}
                </TextLink>
              ) : null
            }
          />
        </SheetBody>
        <SheetFooter>
          <SheetClose render={<Button />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </SheetClose>
          <Button variant="primary" type="submit" loading={isPending}>
            {t(($) => $['operation.save'], { ns: 'common' })}
          </Button>
        </SheetFooter>
      </form>
    </>
  )
}
export default EndpointModal
