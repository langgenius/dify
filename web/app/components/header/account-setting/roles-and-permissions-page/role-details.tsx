import type { RbacRole } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps } from 'react'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { getAvatarInitial } from '@/utils/avatar'
import { ACCOUNT_SETTING_TAB } from '../constants'
import { settingsQueryParamName } from '../query-params'
import { PermissionEditor } from './permission-editor'
import { memberListOptions } from './queries'
import { SettingsBoundary } from './settings-boundary'

/** What a role can do and who has it. */
export function RoleDetails({
  role,
  ...permissionEditorProps
}: { role: RbacRole } & Omit<ComponentProps<typeof PermissionEditor>, 'roleId'>) {
  const { t } = useTranslation(['permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const { data: members } = useQuery(memberListOptions(language))

  return (
    <Tabs defaultValue="permissions">
      <TabsList className="mb-3 border-b border-divider-subtle">
        <TabsTab value="permissions">{t(($) => $['permissionSet.permissions'])}</TabsTab>
        <TabsTab value="members">
          {t(($) => $['role.columns.members'])}
          {members && (
            <span className="ms-1 tabular-nums">
              {
                members.accounts.filter((member) => member.roles?.some(({ id }) => id === role.id))
                  .length
              }
            </span>
          )}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      <TabsPanel value="permissions">
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <PermissionEditor roleId={role.id} {...permissionEditorProps} />
        </SettingsBoundary>
      </TabsPanel>
      <TabsPanel value="members">
        <SettingsBoundary fallback={<LoadingPlaceholder className="py-10" />}>
          <RoleMembers role={role} />
        </SettingsBoundary>
      </TabsPanel>
    </Tabs>
  )
}

function RoleMembers({ role }: { role: RbacRole }) {
  const { t } = useTranslation(['permission'])
  const locale = useLocale()
  const { data } = useSuspenseQuery(memberListOptions(getAccessControlTemplateLanguage(locale)))
  const members = data.accounts.filter((member) => member.roles?.some(({ id }) => id === role.id))

  return (
    <>
      <p className="system-xs-regular text-text-tertiary">
        <Trans
          i18nKey={($) => $['role.membersHint']}
          ns="permission"
          components={{
            // A new tab keeps the draft of the role that is being edited.
            membersLink: (
              <TextLink
                href={`?${settingsQueryParamName}=${ACCOUNT_SETTING_TAB.MEMBERS}`}
                target="_blank"
              />
            ),
          }}
        />
      </p>
      {members.length === 0 && (
        <p className="py-10 text-center system-sm-regular text-text-tertiary">
          {t(($) => $['role.noMembers'])}
        </p>
      )}
      <ul className="mt-2">
        {members.map((member) => {
          const otherRoles = member.roles?.filter(({ id }) => id !== role.id) ?? []
          return (
            <li
              key={member.id}
              className="flex items-center gap-3 border-b border-divider-subtle py-2.5"
            >
              <Avatar aria-hidden="true">
                <AvatarFallback>{getAvatarInitial(member.name)}</AvatarFallback>
                <AvatarImage src={member.avatar_url || undefined} alt="" />
              </Avatar>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate system-sm-medium text-text-secondary">{member.name}</span>
                <span className="truncate system-xs-regular text-text-tertiary">
                  {member.email}
                </span>
              </span>
              {otherRoles.length > 0 && (
                <span className="max-w-1/2 truncate system-xs-regular text-text-tertiary">
                  {t(($) => $['role.otherRoles'], {
                    roles: new Intl.ListFormat(locale, {
                      style: 'short',
                      type: 'conjunction',
                    }).format(otherRoles.map(({ name }) => name)),
                  })}
                </span>
              )}
            </li>
          )
        })}
      </ul>
    </>
  )
}
