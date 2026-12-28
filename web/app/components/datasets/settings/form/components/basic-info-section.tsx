import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { IconPickerValue } from '@/app/components/base/icon-picker'
import type { IconInfo } from '@/models/datasets'
import type { PermissionLevel } from '@/models/permission'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { IconPicker, IconPickerContent, IconPickerTrigger } from '@/app/components/base/icon-picker'
import {
  datasetPermissionFieldVisible,
  systemFeaturesQueryOptions,
} from '@/features/system-features/client'
import PermissionSelector from '../../permission-selector'

const rowClass = 'flex min-w-0 flex-col gap-2 @3xl/settings:flex-row @3xl/settings:gap-x-1'
const labelClass = 'flex shrink-0 flex-col pt-1 @3xl/settings:w-45'

type BasicInfoSectionProps = {
  currentDataset: DatasetDetailWithPartialMembersResponse | undefined
  name: string
  nameInvalid?: boolean
  setName: (value: string) => void
  description: string
  setDescription: (value: string) => void
  iconInfo: IconInfo
  handleSelectAppIcon: (icon: IconPickerValue) => void
  permission: PermissionLevel | undefined
  setPermission: (value: PermissionLevel | undefined) => void
  selectedMemberIDs: string[]
  setSelectedMemberIDs: (value: string[]) => void
  memberList: AccountWithRoleResponse[]
  readonly?: boolean
}

const BasicInfoSection = ({
  currentDataset,
  name,
  nameInvalid = false,
  setName,
  description,
  setDescription,
  iconInfo,
  handleSelectAppIcon,
  permission,
  setPermission,
  selectedMemberIDs,
  setSelectedMemberIDs,
  memberList,
  readonly = false,
}: BasicInfoSectionProps) => {
  const { t } = useTranslation(['datasetSettings'])
  const permissionLabelId = useId()
  const { data: showDatasetPermissionField } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: datasetPermissionFieldVisible,
  })

  return (
    <>
      {/* Dataset name and icon */}
      <div className={rowClass}>
        <div className={labelClass}>
          <div className="system-sm-semibold text-text-secondary">
            {t(($) => $['form.nameAndIcon'], { ns: 'datasetSettings' })}
          </div>
        </div>
        <div className="flex min-w-0 grow items-start gap-x-2">
          <IconPicker
            value={
              iconInfo.icon_type === 'emoji'
                ? {
                    type: 'emoji',
                    icon: iconInfo.icon,
                    background: iconInfo.icon_background,
                  }
                : { type: 'image', fileId: iconInfo.icon, url: iconInfo.icon_url || '' }
            }
            onValueChange={handleSelectAppIcon}
          >
            <IconPickerTrigger
              size="md"
              disabled={readonly}
              aria-label={t(($) => $['form.changeIcon'], { ns: 'datasetSettings' })}
            />
            <IconPickerContent />
          </IconPicker>
          <Field name="name" invalid={nameInvalid} className="grow">
            <Input
              aria-label={t(($) => $['form.name'], { ns: 'datasetSettings' })}
              disabled={!currentDataset?.embedding_available || readonly}
              value={name}
              onValueChange={(nextValue) => setName(nextValue)}
            />
            {nameInvalid && (
              <FieldError match role="alert">
                {t(($) => $['form.nameError'], { ns: 'datasetSettings' })}
              </FieldError>
            )}
          </Field>
        </div>
      </div>

      {/* Dataset description */}
      <div className={rowClass}>
        <div className={labelClass}>
          <div className="system-sm-semibold text-text-secondary">
            {t(($) => $['form.desc'], { ns: 'datasetSettings' })}
          </div>
        </div>
        <div className="min-w-0 grow">
          <Textarea
            aria-label={t(($) => $['form.desc'], { ns: 'datasetSettings' })}
            disabled={!currentDataset?.embedding_available || readonly}
            className="resize-none"
            placeholder={t(($) => $['form.descPlaceholder'], { ns: 'datasetSettings' })}
            value={description}
            onValueChange={(value) => setDescription(value)}
          />
        </div>
      </div>

      {/* Permissions */}
      {showDatasetPermissionField && (
        <div className={rowClass}>
          <div className={labelClass}>
            <div id={permissionLabelId} className="system-sm-semibold text-text-secondary">
              {t(($) => $['form.permissions'], { ns: 'datasetSettings' })}
            </div>
          </div>
          <div className="min-w-0 grow">
            <PermissionSelector
              aria-labelledby={permissionLabelId}
              disabled={!currentDataset?.embedding_available || readonly}
              permission={permission}
              value={selectedMemberIDs}
              onChange={(v) => setPermission(v)}
              onMemberSelect={setSelectedMemberIDs}
              memberList={memberList}
            />
          </div>
        </div>
      )}
    </>
  )
}

export default BasicInfoSection
