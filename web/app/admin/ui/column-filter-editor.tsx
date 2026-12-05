'use client'

import { useEffect, useState } from 'react'
import { Btn, Input, Menu, Notice, SectionLabel } from './kit'
import {
  columnFilterLabel,
  LIST_OPERATORS,
  operatorLabel,
  MAX_COLUMN_FILTERS,
  type ColumnFilter,
  type FilterField,
} from '@/lib/jobs/tracker/column-filters'

/**
 * Typed column conditions over a server-paged list (the board's
 * GET /user/jobs, the admin GET /admin/jobs/catalog). Fields and operators
 * come from the endpoint's `filter_fields`, never a client list.
 */
export function ColumnFilterEditor({
  fields,
  value,
  onApply,
  scope,
}: {
  fields: FilterField[]
  value: ColumnFilter[]
  onApply: (rules: ColumnFilter[]) => void
  /** What the conditions apply to, for the footnote: "board", "catalog". */
  scope: string
}) {
  const [draft, setDraft] = useState(value)
  // Picks (any_of / none_of, and every place condition) are chosen from
  // the counted menus in the toolbar; here they show and can be removed.
  const typed = fields
    .filter((field) => field.kind !== 'place')
    .map((field) => ({
      ...field,
      operators: field.operators.filter((op) => !LIST_OPERATORS.includes(op)),
    }))
  useEffect(() => setDraft(value), [value])
  const change = (index: number, patch: Partial<ColumnFilter>) =>
    setDraft((current) =>
      current.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)),
    )
  const requiresValue = (rule: ColumnFilter) =>
    !['is_empty', 'is_not_empty'].includes(rule.operator)
  const invalid = draft.some(
    (rule) =>
      !fields.some(
        (field) =>
          field.key === rule.field && field.operators.includes(rule.operator),
      ) ||
      (requiresValue(rule) && !rule.value?.trim()),
  )
  const pay = draft.some(
    (rule) =>
      ['comp_min', 'comp_max'].includes(rule.field) && requiresValue(rule),
  )
  const units =
    draft.some(
      (rule) =>
        rule.field === 'comp_currency' &&
        rule.operator === 'equals' &&
        rule.value?.trim(),
    ) &&
    draft.some(
      (rule) =>
        rule.field === 'comp_period' &&
        rule.operator === 'equals' &&
        ['year', 'month', 'week', 'day', 'hour'].includes(rule.value ?? ''),
    )
  return (
    <div className="w-full min-w-0 space-y-3">
      <SectionLabel>Match all conditions</SectionLabel>
      {draft.map((rule, index) => {
        const field = fields.find((item) => item.key === rule.field)
        const remove = (
          <Btn
            aria-label={`Remove condition ${index + 1}`}
            onClick={() =>
              setDraft((current) => current.filter((_, i) => i !== index))
            }
          >
            Remove
          </Btn>
        )
        if (LIST_OPERATORS.includes(rule.operator))
          return (
            <div
              key={index}
              className="flex min-w-0 flex-wrap items-center gap-2"
            >
              <span className="min-w-0 flex-1 text-sm">
                {columnFilterLabel(rule, fields)}
              </span>
              {remove}
            </div>
          )
        return (
          <div
            key={index}
            className="flex min-w-0 flex-wrap items-center gap-2"
          >
            <Menu
              required
              value={rule.field}
              label={`Field for condition ${index + 1}`}
              placeholder="Column"
              options={typed.map((item) => ({
                value: item.key,
                label: item.label,
              }))}
              onChange={(key) => {
                const next = typed.find((item) => item.key === key)
                if (next)
                  change(index, {
                    field: next.key,
                    operator: next.operators[0],
                    value: '',
                  })
              }}
            />
            <Menu
              required
              value={rule.operator}
              label={`Operator for condition ${index + 1}`}
              placeholder="Operator"
              options={(
                typed.find((item) => item.key === rule.field)?.operators ?? []
              ).map((operator) => ({
                value: operator,
                label: operatorLabel(operator, field?.kind),
              }))}
              onChange={(operator) => {
                if (operator)
                  change(index, {
                    operator,
                    value: ['is_empty', 'is_not_empty'].includes(operator)
                      ? undefined
                      : '',
                  })
              }}
            />
            {requiresValue(rule) &&
              (field?.kind === 'boolean' ? (
                <Menu
                  required
                  value={rule.value ?? null}
                  placeholder="Choose value"
                  label={`Value for condition ${index + 1}`}
                  options={[
                    { value: 'true', label: 'Yes' },
                    { value: 'false', label: 'No' },
                  ]}
                  onChange={(value) => change(index, { value })}
                />
              ) : (
                <Input
                  aria-label={`Value for condition ${index + 1}`}
                  type={
                    field?.kind === 'date'
                      ? 'date'
                      : field?.kind === 'number'
                        ? 'number'
                        : 'text'
                  }
                  className="min-w-0 flex-1 basis-40"
                  value={rule.value ?? ''}
                  maxLength={1000}
                  onChange={(event) =>
                    change(index, { value: event.target.value })
                  }
                />
              ))}
            {remove}
          </div>
        )
      })}
      {pay && !units && (
        <Notice tone="warn">
          Add Pay currency is USD (or another currency) and Pay period is year,
          month, week, day or hour. Amounts are not converted.
        </Notice>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {draft.length < MAX_COLUMN_FILTERS ? (
          <Menu
            value={null}
            label="Add a column condition"
            placeholder="Add condition"
            options={typed.map((field) => ({
              value: field.key,
              label: field.label,
            }))}
            onChange={(key) => {
              const field = typed.find((item) => item.key === key)
              if (field && draft.length < MAX_COLUMN_FILTERS)
                setDraft((current) => [
                  ...current,
                  { field: field.key, operator: field.operators[0], value: '' },
                ])
            }}
          />
        ) : (
          <span className="text-sm text-[var(--x-slate)]">
            Maximum of {MAX_COLUMN_FILTERS} conditions reached.
          </span>
        )}
        <Btn
          variant="primary"
          disabled={
            invalid ||
            (pay && !units) ||
            JSON.stringify(draft) === JSON.stringify(value)
          }
          onClick={() => onApply(draft)}
        >
          Apply conditions
        </Btn>
        {draft.length > 0 && (
          <Btn onClick={() => setDraft([])}>Clear conditions</Btn>
        )}
      </div>
      <p className="text-xs text-[var(--x-slate)]">
        Filters apply to the whole {scope}. Empty values only match an explicit
        empty-value condition.
      </p>
    </div>
  )
}
