// @vitest-environment node

import { fillMissingMessages } from '../i18n-locale-bundles'

describe('fillMissingMessages', () => {
  it('keeps translations and fills untranslated messages with English', () => {
    expect(
      fillMissingMessages(
        { save: '保存', hint: '' },
        { save: 'Save', hint: 'Hint', new: 'New' },
        'zh-Hans',
      ),
    ).toEqual({ save: '保存', hint: '', new: 'New' })
  })

  it('fills every plural form the locale selects, not only the English ones', () => {
    const filled = fillMissingMessages(
      { files_one: 'файл' },
      { files_one: '{{count}} file', files_other: '{{count}} files' },
      'ru-RU',
    )

    expect(filled).toMatchObject({
      files_one: 'файл',
      files_few: '{{count}} files',
      files_many: '{{count}} files',
      files_other: '{{count}} files',
    })
  })
})
