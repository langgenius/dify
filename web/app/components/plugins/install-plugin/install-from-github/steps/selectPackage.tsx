import type { PluginDeclaration, UpdateFromGitHubPayload } from '../../../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Field } from '@langgenius/dify-ui/field'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { handleUpload } from '../../hooks'

const i18nPrefix = 'installFromGitHub'

type SelectOption = {
  value: string
  name: string
}

type SelectPackageProps = {
  updatePayload: UpdateFromGitHubPayload
  repoUrl: string
  selectedVersion: string
  versions: SelectOption[]
  onSelectVersion: (item: SelectOption) => void
  selectedPackage: string
  packages: SelectOption[]
  onSelectPackage: (item: SelectOption) => void
  onUploaded: (result: { uniqueIdentifier: string; manifest: PluginDeclaration }) => void
  onFailed: (errorMsg: string) => void
  onBack: () => void
}

const SelectPackage = ({
  updatePayload,
  repoUrl,
  selectedVersion,
  versions,
  onSelectVersion,
  selectedPackage,
  packages,
  onSelectPackage,
  onUploaded,
  onFailed,
  onBack,
}: SelectPackageProps) => {
  const { t } = useTranslation(['plugin'])
  const isEdit = Boolean(updatePayload)
  const [isUploading, setIsUploading] = useState(false)
  const selectedVersionOption = versions.find((item) => item.value === selectedVersion) ?? null
  const selectedPackageOption = packages.find((item) => item.value === selectedPackage) ?? null

  const handleUploadPackage = async () => {
    if (isUploading) return
    setIsUploading(true)
    await runWithCleanup(
      async () => {
        try {
          const repo = repoUrl.replace('https://github.com/', '')
          await handleUpload(repo, selectedVersion, selectedPackage, (GitHubPackage) => {
            onUploaded({
              uniqueIdentifier: GitHubPackage.unique_identifier,
              manifest: GitHubPackage.manifest,
            })
          })
        } catch (e) {
          onFailed(
            getErrorMessage(e) ?? t(($) => $[`${i18nPrefix}.uploadFailed`], { ns: 'plugin' }),
          )
        }
      },
      () => {
        setIsUploading(false)
      },
    )
  }

  return (
    <>
      <Field name="version" className="gap-4 self-stretch">
        <Select
          value={selectedVersionOption?.value ?? null}
          onValueChange={(value) => {
            if (value == null) return
            const selectedItem = versions.find((item) => item.value === value)
            if (selectedItem) onSelectVersion(selectedItem)
          }}
        >
          <SelectLabel className="flex w-full flex-col items-start justify-center p-0 text-text-secondary">
            <span className="system-sm-semibold">
              {t(($) => $[`${i18nPrefix}.selectVersion`], { ns: 'plugin' })}
            </span>
          </SelectLabel>
          <SelectTrigger className="h-9">
            <SelectValue className="flex items-center justify-between gap-2">
              <span className="truncate">
                {selectedVersionOption?.name ??
                  t(($) => $[`${i18nPrefix}.selectVersionPlaceholder`], { ns: 'plugin' }) ??
                  ''}
              </span>
              {!!(
                updatePayload?.originalPackageInfo.version &&
                selectedVersionOption &&
                selectedVersionOption.value !== updatePayload.originalPackageInfo.version
              ) && (
                <Badge>
                  {updatePayload.originalPackageInfo.version} {'->'} {selectedVersionOption.value}
                </Badge>
              )}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent className="w-lg">
            {versions.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.name}</SelectItemText>
                {item.value === updatePayload?.originalPackageInfo.version && (
                  <Badge className="ms-1">INSTALLED</Badge>
                )}
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      <Field name="package" className="gap-4 self-stretch">
        <Select
          value={selectedPackageOption?.value ?? null}
          disabled={!selectedVersion}
          onValueChange={(value) => {
            if (value == null) return
            const selectedItem = packages.find((item) => item.value === value)
            if (selectedItem) onSelectPackage(selectedItem)
          }}
        >
          <SelectLabel className="flex w-full flex-col items-start justify-center p-0 text-text-secondary">
            <span className="system-sm-semibold">
              {t(($) => $[`${i18nPrefix}.selectPackage`], { ns: 'plugin' })}
            </span>
          </SelectLabel>
          <SelectTrigger className="h-9">
            <SelectValue>
              {selectedPackageOption?.name ??
                t(($) => $[`${i18nPrefix}.selectPackagePlaceholder`], { ns: 'plugin' }) ??
                ''}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent className="w-lg">
            {packages.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </Field>
      <div className="mt-4 flex items-center justify-end gap-2 self-stretch">
        {!isEdit && (
          <Button variant="secondary" className="min-w-18" onClick={onBack} disabled={isUploading}>
            {t(($) => $['installModal.back'], { ns: 'plugin' })}
          </Button>
        )}
        <Button
          variant="primary"
          className="min-w-18"
          onClick={handleUploadPackage}
          disabled={!selectedVersion || !selectedPackage || isUploading}
        >
          {t(($) => $['installModal.next'], { ns: 'plugin' })}
        </Button>
      </div>
    </>
  )
}

export default SelectPackage
