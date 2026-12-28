import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import {
  Pagination,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPrevious,
} from '@langgenius/dify-ui/pagination'
import * as React from 'react'

const documents = [
  'onboarding-guide.pdf',
  'pricing-faq.md',
  'release-notes.txt',
  'api-reference.html',
  'security-whitepaper.pdf',
  'support-playbook.docx',
  'glossary.md',
  'changelog-2026.md',
  'sla-terms.pdf',
]

const pageSize = 3
const totalPages = Math.ceil(documents.length / pageSize)

export function CheckboxGroupPagedSelectionDemo() {
  const [page, setPage] = React.useState(1)
  const [selectedDocuments, setSelectedDocuments] = React.useState([
    'pricing-faq.md',
    'glossary.md',
  ])

  const pageDocuments = documents.slice((page - 1) * pageSize, page * pageSize)
  const pageSelection = selectedDocuments.filter((name) => pageDocuments.includes(name))

  return (
    <div className="flex w-full max-w-80 flex-col gap-2">
      <Field name="reindexDocuments">
        <Fieldset
          key={page}
          render={
            <CheckboxGroup
              value={pageSelection}
              onValueChange={(nextPageSelection) => {
                setSelectedDocuments((current) => [
                  ...current.filter((name) => !pageDocuments.includes(name)),
                  ...nextPageSelection,
                ])
              }}
              allValues={pageDocuments}
              className="grid gap-1"
            />
          }
        >
          <FieldsetLegend>Documents to re-index</FieldsetLegend>
          <FieldItem>
            <FieldLabel className="flex items-center gap-2">
              <Checkbox parent />
              All on this page
            </FieldLabel>
          </FieldItem>
          {pageDocuments.map((name) => (
            <FieldItem key={name} className="ps-6">
              <FieldLabel className="flex items-center gap-2">
                <Checkbox value={name} />
                {name}
              </FieldLabel>
            </FieldItem>
          ))}
        </Fieldset>
      </Field>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="shrink-0 system-xs-regular text-text-tertiary tabular-nums">
          {`${selectedDocuments.length} of ${documents.length} selected`}
        </span>
        <Pagination
          aria-label="Documents pagination"
          page={page}
          totalPages={totalPages}
          onPageChange={setPage}
          className="min-w-28 flex-1 justify-end px-0 py-0"
        >
          <PaginationNavigation>
            <PaginationPrevious />
            <PaginationPageJump />
            <PaginationNext />
          </PaginationNavigation>
        </Pagination>
      </div>
    </div>
  )
}
