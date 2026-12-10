import type { CredentialSlot, WorkflowPath } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { PluginCategory } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
  SelectItem,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useTranslation } from 'react-i18next'
import useGetIcon from '@/app/components/plugins/install-plugin/base/use-get-icon'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { credentialFieldId } from './utils/field-id'
import { credentialProviderName } from './utils/workflow-deployment-input'
import { WorkflowDependencyPreview } from './workflow-source-popover'

const EMPTY_PATHS: WorkflowPath[] = []

export function CredentialField({
  slot,
  paths = EMPTY_PATHS,
  defaultValue,
  onChange,
}: {
  slot: CredentialSlot
  paths?: WorkflowPath[]
  defaultValue?: string
  onChange: (value: string) => void
}) {
  const { t } = useTranslation(['deployments'])
  const { t: tPlugin } = useTranslation(['plugin'])
  const { getIconUrl } = useGetIcon()
  const lightIcon = slot.icon || slot.icon_dark
  const inputId = credentialFieldId(slot)
  const name = credentialProviderName(slot.provider_id)
  const category =
    slot.category === PluginCategory.PLUGIN_CATEGORY_MODEL
      ? 'model'
      : slot.category === PluginCategory.PLUGIN_CATEGORY_TOOL
        ? 'tool'
        : undefined

  return (
    <Field name={inputId}>
      <Select
        defaultValue={defaultValue ?? null}
        onValueChange={(nextValue) => {
          if (nextValue) onChange(nextValue)
        }}
      >
        <div className="flex min-w-0 items-center justify-between gap-2 py-0.5">
          <div className="flex min-w-0 flex-1 items-center gap-1">
            <PluginIdentityIcon
              size={20}
              src={lightIcon ? getIconUrl(lightIcon) : undefined}
              darkSrc={slot.icon_dark ? getIconUrl(slot.icon_dark) : undefined}
              category={category}
            />
            <SelectLabel className="min-w-0 system-sm-medium wrap-anywhere text-text-primary">
              {name}
            </SelectLabel>
            {category && (
              <span className="shrink-0 system-xs-regular text-text-tertiary">
                {tPlugin(($) => $[`categorySingle.${category}`])}
              </span>
            )}
          </div>
          <WorkflowDependencyPreview subjectName={name} paths={paths} />
        </div>
        <SelectTrigger id={inputId} className="ps-2">
          <span className="flex min-w-0 items-center gap-1.5">
            <StatusDot />
            <SelectValue<string> className="truncate text-text-secondary">
              {(value) =>
                slot.candidates.find((candidate) => candidate.credential_id === value)
                  ?.display_name ??
                (slot.candidates.length === 0
                  ? t(($) => $['deployDrawer.noCredentialCandidates'])
                  : t(($) => $['deployDrawer.selectCredential']))
              }
            </SelectValue>
          </span>
        </SelectTrigger>
        <SelectContent className="w-(--anchor-width) bg-components-panel-bg-blur backdrop-blur-[5px]">
          {slot.candidates.length === 0 ? (
            <div className="flex w-full flex-col items-start gap-2 rounded-[10px] bg-workflow-process-bg px-4 pt-4 pb-5">
              <div className="flex size-10 items-center justify-center rounded-[10px] border-[0.5px] border-components-card-border bg-components-card-bg shadow-lg backdrop-blur-[5px]">
                <span aria-hidden className="i-ri-key-2-line size-5 text-text-tertiary" />
              </div>
              <div className="flex w-full flex-col items-start gap-1">
                <p className="w-full system-sm-medium text-text-secondary">
                  {t(($) => $['studio.noCredentialsYet'])}
                </p>
                <p className="w-full system-xs-regular text-text-tertiary">
                  {t(($) => $['studio.noCredentialsYetDescription'])}
                </p>
              </div>
            </div>
          ) : (
            <SelectGroup className="py-1">
              <SelectGroupLabel>{t(($) => $['deployDrawer.runtimeCredentials'])}</SelectGroupLabel>
              {slot.candidates.map((candidate) => (
                <SelectItem
                  key={candidate.credential_id}
                  value={candidate.credential_id}
                  className="h-8 gap-1.5 py-1 ps-3 pe-1 system-md-regular data-selected:bg-state-base-hover"
                >
                  <span className="flex size-2 shrink-0 items-center justify-center">
                    <StatusDot size="small" />
                  </span>
                  <SelectItemText className="me-0 system-md-regular">
                    {candidate.display_name || candidate.credential_id}
                  </SelectItemText>
                </SelectItem>
              ))}
            </SelectGroup>
          )}
        </SelectContent>
      </Select>
      <FieldError />
    </Field>
  )
}
