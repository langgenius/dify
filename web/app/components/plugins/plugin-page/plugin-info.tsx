'use client'
import {
  DialogBody,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import KeyValueItem from '../base/key-value-item'
import { convertRepoToUrl } from '../install-plugin/utils'

const i18nPrefix = 'pluginInfoModal'
type Props = {
  repository?: string
  release?: string
  packageName?: string
}

const PluginInfoContent = ({ repository, release, packageName }: Props) => {
  const { t } = useTranslation(['common', 'plugin'])
  const labelWidthClassName = 'w-[96px]'
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t(($) => $[`${i18nPrefix}.title`], { ns: 'plugin' })}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody className="space-y-3">
        {repository && (
          <KeyValueItem
            label={t(($) => $[`${i18nPrefix}.repository`], { ns: 'plugin' })}
            labelWidthClassName={labelWidthClassName}
            value={`${convertRepoToUrl(repository)}`}
            valueMaxWidthClassName="max-w-[190px]"
          />
        )}
        {release && (
          <KeyValueItem
            label={t(($) => $[`${i18nPrefix}.release`], { ns: 'plugin' })}
            labelWidthClassName={labelWidthClassName}
            value={release}
          />
        )}
        {packageName && (
          <KeyValueItem
            label={t(($) => $[`${i18nPrefix}.packageName`], { ns: 'plugin' })}
            labelWidthClassName={labelWidthClassName}
            value={packageName}
          />
        )}
      </DialogBody>
    </>
  )
}
export default memo(PluginInfoContent)
