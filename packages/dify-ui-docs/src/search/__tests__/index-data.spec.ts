import { describe, expect, it } from 'vite-plus/test'
import {
  contentOnlyEnglishTokenizer,
  countSearchDocuments,
  shapeStructuredData,
} from '../index-data'

describe('structured search data', () => {
  it('keeps meaningful headings and compact section text without keyboard boilerplate', () => {
    const data = shapeStructuredData('/components/button', {
      headings: [
        { id: 'usage-guidelines', content: 'Usage guidelines' },
        { id: 'loading', content: 'Loading' },
        { id: 'keyboard', content: 'Keyboard' },
      ],
      contents: [
        { heading: 'usage-guidelines', content: 'Use a `button` for an action.' },
        { heading: 'usage-guidelines', content: 'Use a link for navigation.' },
        { heading: 'loading', content: 'Loading keeps the button visible. '.repeat(10) },
        { heading: 'keyboard', content: 'Enter and Space activate the control.' },
        { heading: 'api-reference', content: 'Button · nativeButton, loading' },
      ],
    })

    expect(data.headings).toEqual([{ id: 'loading', content: 'Loading' }])
    expect(data.contents).toEqual([
      {
        heading: 'usage-guidelines',
        content: 'Use a button for an action. Use a link for navigation.',
      },
      {
        heading: 'loading',
        content: 'Loading keeps the button visible. Loading keeps the button visible.',
      },
      { heading: 'api-reference', content: 'Button · nativeButton, loading' },
    ])
  })

  it('drops template headings on utility pages but keeps their full example text', () => {
    const content = 'Forward the request nonce to every inline element. '.repeat(4).trim()
    expect(
      shapeStructuredData('/utilities/csp-provider', {
        headings: [
          { id: 'anatomy', content: 'Anatomy' },
          { id: 'supplying-a-nonce', content: 'Supplying a nonce' },
        ],
        contents: [{ heading: 'supplying-a-nonce', content }],
      }),
    ).toEqual({
      headings: [{ id: 'supplying-a-nonce', content: 'Supplying a nonce' }],
      contents: [{ heading: 'supplying-a-nonce', content }],
    })
  })

  it('preserves guide passages and their navigation anchors', () => {
    expect(
      shapeStructuredData('/guides/styling', {
        headings: [{ id: 'focus-indicator', content: 'Focus indicator' }],
        contents: [
          {
            heading: 'focus-indicator',
            content: 'Controls own their focus indicator. Do not add another focus ring.',
          },
        ],
      }),
    ).toEqual({
      headings: [{ id: 'focus-indicator', content: 'Focus indicator' }],
      contents: [
        { heading: 'focus-indicator', content: 'Controls own their focus indicator.' },
        { heading: 'focus-indicator', content: 'Do not add another focus ring.' },
      ],
    })
  })

  it('indexes searchable identifiers but skips metadata', () => {
    expect(
      contentOnlyEnglishTokenizer.tokenize('nativeButton, data-popup-open', 'english', 'content'),
    ).toEqual(['nativebutton', 'data-popup-open'])
    expect(contentOnlyEnglishTokenizer.tokenize('/components/button', 'english', 'url')).toEqual([])
  })

  it('counts the title, unique description, headings and passages for freezing', () => {
    const structuredData = {
      headings: [{ id: 'loading', content: 'Loading' }],
      contents: [{ heading: undefined, content: 'Triggers an action.' }],
    }
    expect(
      countSearchDocuments([
        {
          id: '/components/button',
          url: '/components/button',
          title: 'Button',
          description: 'Triggers an action.',
          structuredData,
        },
        {
          id: '/components/icon-button',
          url: '/components/icon-button',
          title: 'Icon Button',
          description: 'An icon-only command.',
          structuredData,
        },
      ]),
    ).toBe(7)
  })
})
