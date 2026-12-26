// @vitest-environment node

import { basename } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { supportedLocales } from '../locale'

it('provides an email catalog for each supported interface locale', () => {
  const emailLocales = Object.keys(import.meta.glob('../../../api/locales/email/*.json')).map(
    (file) => basename(file, '.json'),
  )

  expect(emailLocales.sort()).toEqual([...supportedLocales].sort())
})
