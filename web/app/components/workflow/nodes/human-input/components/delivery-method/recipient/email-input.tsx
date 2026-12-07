import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ChangeEvent, KeyboardEvent } from 'react'
import type { Recipient as RecipientItem } from '../../../types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
} from '@langgenius/dify-ui/popover'
import { useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import EmailItem from './email-item'
import { MemberList } from './member-list'

const i18nPrefix = 'nodes.humanInput'

type Props = Readonly<{
  email: string
  value: RecipientItem[]
  list: AccountWithRoleResponse[]
  onDelete: (recipient: RecipientItem) => void
  onSelect: (value: string) => void
  onAdd: (email: string) => void
  disabled?: boolean
}>

const EmailInput = ({ email, value, list, onDelete, onSelect, onAdd, disabled = false }: Props) => {
  const { t } = useTranslation(['workflow', 'workflowHumanInput'])
  const inputRef = useRef<HTMLInputElement>(null)
  const [isFocus, setIsFocus] = useState(false)
  const [open, setOpen] = useState(false)
  const [searchKey, setSearchKey] = useState('')

  const selectedEmails = useMemo(() => {
    return value.map((item) => {
      const member = list.find((account) => account.id === item.user_id)
      return member ? { ...item, email: member.email, name: member.name } : item
    })
  }, [list, value])

  const isErrorMember = useCallback(
    (emailItem: RecipientItem) =>
      emailItem.type === 'member' && list.every((item) => item.id !== emailItem.user_id),
    [list],
  )

  const placeholder = useMemo(() => {
    return selectedEmails.length === 0 || isFocus
      ? t(($) => $[`${i18nPrefix}.deliveryMethod.emailConfigure.memberSelector.placeholder`], {
          ns: 'workflowHumanInput',
        })
      : ''
  }, [selectedEmails, t, isFocus])

  const setInputFocus = () => {
    if (disabled) return
    setIsFocus(true)
    inputRef.current?.focus()
  }

  const handleValueChange = (e: ChangeEvent<HTMLInputElement>) => {
    setSearchKey(e.target.value)
    if (e.target.value.trim() === '') {
      setOpen(false)
      return
    }
    setOpen(true)
  }

  const handleSelect = (value: string) => {
    setSearchKey('')
    setOpen(false)
    onSelect(value)
    setInputFocus()
  }

  const checkEmailValid = (email: string) => {
    const emailRegex = /^[^\s@]+@[^\s@][^\s.@]*\.[^\s@]+$/
    return emailRegex.test(email)
  }

  const handleEmailAdd = () => {
    const emailAddress = searchKey.trim()
    if (!checkEmailValid(emailAddress)) return
    if (value.some((item) => item.email === emailAddress)) return
    if (list.some((item) => item.email === emailAddress)) {
      const item = list.find((item) => item.email === emailAddress)!
      onSelect(item.id)
    } else {
      onAdd(emailAddress)
    }
    setSearchKey('')
    setOpen(false)
  }

  const handleInputBlur = () => {
    setIsFocus(false)
    handleEmailAdd()
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    e.stopPropagation()

    if (e.key === 'Tab') {
      setOpen(false)
    } else if (e.key === 'Enter' || e.key === ' ' || e.key === ',') {
      e.preventDefault()
      handleEmailAdd()
    } else if (e.key === 'Backspace') {
      if (searchKey === '' && value.length > 0) {
        e.preventDefault()
        onDelete(value[value.length - 1]!)
        setSearchKey('')
        setOpen(false)
      }
    }
  }

  return (
    <div className="p-1 pt-0">
      {/* oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Multi-value input surface delegates background clicks to its text input while nested controls remain independently focusable. */}
      <div
        className={cn(
          'flex max-h-24 min-h-16 flex-wrap overflow-y-auto rounded-lg border border-transparent bg-components-input-bg-normal p-2',
          isFocus &&
            'border-components-input-border-active bg-components-input-bg-active shadow-xs',
          !disabled &&
            'hover:border-components-input-border-hover hover:bg-components-input-bg-hover',
        )}
        onClick={(e) => {
          if (e.target === e.currentTarget) setInputFocus()
        }}
      >
        {selectedEmails.map((item) => (
          <EmailItem
            key={item.user_id || item.email}
            email={email}
            data={item as unknown as AccountWithRoleResponse}
            onDelete={onDelete}
            disabled={disabled}
            isError={isErrorMember(item)}
          />
        ))}
        {!disabled && (
          <Popover open={open} onOpenChange={setOpen}>
            <input
              ref={inputRef}
              className="h-6 min-w-41.5 appearance-none bg-transparent p-1 system-sm-regular text-components-input-text-filled caret-primary-600 outline-hidden placeholder:text-components-input-text-placeholder"
              placeholder={placeholder}
              onFocus={() => setIsFocus(true)}
              onBlur={handleInputBlur}
              value={searchKey}
              onChange={handleValueChange}
              onKeyDown={handleKeyDown}
            />
            <PopoverPortal>
              <PopoverPositioner align="start" sideOffset={4} alignOffset={-40} anchor={inputRef}>
                <PopoverPopup
                  className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
                  initialFocus={false}
                  finalFocus={false}
                >
                  <MemberList
                    searchValue={searchKey}
                    list={list}
                    value={value}
                    onSearchChange={setSearchKey}
                    onSelect={handleSelect}
                    email={email}
                    hideSearch
                  />
                </PopoverPopup>
              </PopoverPositioner>
            </PopoverPortal>
          </Popover>
        )}
      </div>
    </div>
  )
}

export default EmailInput
