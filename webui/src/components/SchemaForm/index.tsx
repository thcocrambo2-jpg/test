import { useState, type ReactNode } from 'react'
import type { Field, FieldColumn, GroupSpec, TabSchema } from '@/api/types'
import {
  BoolField,
  ImageDropField,
  ImagesField,
  NumberField,
  RadioField,
  SelectField,
  SliderField,
  TextAreaField,
  TextField,
  VideoDropField,
} from '@/components/fields'
import { SeedRow } from '@/components/SeedRow'
import { LoraStack } from '@/components/LoraStack'
import { SamplerPanel, VariancePanel } from '@/components/SamplerPanel'
import { cx } from '@/lib/util'
import s from './form.module.css'

/*
 * One form for fifteen of the seventeen tabs.
 *
 * The schema says what the fields are, in what order they submit, which column
 * they belong to and how they group. This renders that. There is no per-tab
 * form code anywhere: Krea2 and Krea2 Edit are the same component with different
 * schemas, and so are the other six.
 *
 * The important invariant is that rendering never touches submission order.
 * Groups reorder freely for the eye; `toSubmission()` walks `schema.fields`,
 * which is baseline order, which is the handler's positional order.
 */

export interface SchemaFormProps {
  schema: TabSchema
  values: Record<string, unknown>
  setValue: (name: string, value: unknown) => void
  column: FieldColumn
  /* Hints that are not a property of the field. There is exactly one today:
   * the model info line, which reads the registry *and this pod's disk* —
   * "not downloaded yet" is a fact the schema cannot carry because it is not
   * about the control. */
  hints?: Record<string, ReactNode>
  /* Which of the column's groups to draw. `all` is every tab's form.
   * GenerateTab splits a column in two only while the page is stacked and
   * the schema has a `stackFirst` group: that group alone at the top of the
   * page, and the `rest` where the column always sits. */
  placement?: 'all' | 'stackFirst' | 'rest'
  /* Handed every paste into the tab's prompt field — `schema.promptField`
   * and no other box. True means it was handled and is not pasted. */
  onPromptPaste?: (text: string) => boolean
}

/** Whether a field's `showIf` is satisfied. */
function visible(field: Field, values: Record<string, unknown>): boolean {
  if (!field.showIf) return true
  const { equals } = field.showIf
  const held = values[field.showIf.field]
  return Array.isArray(equals) ? equals.includes(held) : held === equals
}

export function SchemaForm({
  schema,
  values,
  setValue,
  column,
  hints,
  placement = 'all',
  onPromptPaste,
}: SchemaFormProps) {
  const groups = (schema.groups ?? []).filter((group) =>
    placement === 'all'
      ? true
      : placement === 'stackFirst'
        ? Boolean(group.stackFirst)
        : !group.stackFirst,
  )

  const inColumn = schema.fields.filter((field) => field.column === column)

  function renderField(field: Field): ReactNode {
    if (!visible(field, values)) return null
    return (
      <FieldRenderer
        key={field.name}
        field={field}
        values={values}
        setValue={setValue}
        hint={hints?.[field.name] ?? field.hint}
        onPasteText={field.name === schema.promptField ? onPromptPaste : undefined}
      />
    )
  }

  // Fields with no group render first, in order, so a control added to the
  // Python side appears rather than disappearing into a group that does not
  // exist.
  const ungrouped =
    placement === 'stackFirst' ? [] : inColumn.filter((field) => !field.group)

  return (
    <>
      {ungrouped.length > 0 && (
        <div className={s.group}>
          <div className={s.groupBody} style={{ paddingTop: 'var(--s-4)' }}>
            {ungrouped.map(renderField)}
          </div>
        </div>
      )}

      {groups.map((group) => {
        const fields = inColumn.filter((field) => field.group === group.id)
        if (fields.length === 0) return null
        return (
          <FieldGroup
            key={group.id}
            group={group}
            fields={fields}
            values={values}
            setValue={setValue}
            renderField={renderField}
          />
        )
      })}

      {column === 'left' && placement !== 'stackFirst' && schema.lora && (
        <LoraStack spec={schema.lora} values={values} onChange={setValue} />
      )}
    </>
  )
}

function FieldGroup({
  group,
  fields,
  values,
  setValue,
  renderField,
}: {
  group: GroupSpec
  fields: Field[]
  values: Record<string, unknown>
  setValue: (name: string, value: unknown) => void
  renderField: (field: Field) => ReactNode
}) {
  const [open, setOpen] = useState(group.defaultOpen ?? true)
  const shown = group.collapsible ? open : true

  // A group holding a list of pictures says how full it is, the way the
  // LoRA stack says how many rows are on.
  const list = fields.find((field) => field.type === 'images')
  const held = list && Array.isArray(values[list.name]) ? (values[list.name] as unknown[]).length : 0
  const title = list ? (
    <span>
      {group.title}{' '}
      <span className={s.groupCount}>
        {held}/{list.max ?? 10}
      </span>
    </span>
  ) : (
    <span>{group.title}</span>
  )

  let body: ReactNode
  switch (group.renderer) {
    case 'seed':
      body = (
        <div className={s.groupBody}>
          <SeedRow
            seed={fields.find((field) => field.name === 'seed')}
            randomize={fields.find((field) => field.name === 'randomize')}
            batch={fields.find((field) => field.name === 'batch_count')}
            values={values}
            onChange={setValue}
          />
        </div>
      )
      break
    case 'sampler':
      body = <SamplerPanel fields={fields} render={renderField} />
      break
    case 'variance':
      body = <VariancePanel fields={fields} render={renderField} />
      break
    default:
      body = (
        <div className={cx(s.groupBody, group.dense && s.groupDense)}>
          {fields.map(renderField)}
        </div>
      )
  }

  return (
    <section className={s.group}>
      {group.collapsible ? (
        <button
          type="button"
          className={cx(s.groupHead, s.groupHeadButton)}
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
        >
          {title}
          <span className={cx(s.groupCaret, open && s.groupCaretOpen)} aria-hidden>
            ▶
          </span>
        </button>
      ) : (
        <div className={s.groupHead}>{title}</div>
      )}
      {shown && body}
    </section>
  )
}

function FieldRenderer({
  field,
  values,
  setValue,
  hint,
  onPasteText,
}: {
  field: Field
  values: Record<string, unknown>
  setValue: (name: string, value: unknown) => void
  hint?: ReactNode
  onPasteText?: (text: string) => boolean
}) {
  const value = values[field.name]
  const set = (next: unknown) => setValue(field.name, next)

  switch (field.type) {
    case 'text':
      return (
        <TextField
          label={field.label}
          hint={hint}
          wide={field.wide}
          placeholder={field.placeholder}
          value={String(value ?? '')}
          onChange={set}
        />
      )
    case 'textarea':
      return (
        <TextAreaField
          label={field.label}
          hint={hint}
          wide
          lines={field.lines}
          placeholder={field.placeholder}
          collapsed={field.collapsed}
          value={String(value ?? '')}
          onChange={set}
          onPasteText={onPasteText}
        />
      )
    case 'number':
      return (
        <NumberField
          label={field.label}
          hint={hint}
          wide={field.wide}
          value={Number(value ?? 0)}
          step={field.step}
          min={field.min}
          max={field.max}
          onChange={set}
        />
      )
    case 'slider':
      return (
        <SliderFieldBound
          field={field}
          value={Number(value ?? field.min ?? 0)}
          onChange={set}
          hint={hint}
        />
      )
    case 'select':
      return (
        <SelectField
          label={field.label}
          hint={hint}
          wide={field.wide}
          value={String(value ?? '')}
          choices={field.choices ?? []}
          labels={field.choiceLabels}
          onChange={set}
        />
      )
    case 'radio':
      return (
        <RadioField
          label={field.label}
          hint={hint}
          wide
          value={String(value ?? '')}
          choices={field.choices ?? []}
          labels={field.choiceLabels}
          onChange={set}
        />
      )
    case 'bool':
      return (
        <BoolField
          label={field.label}
          hint={hint}
          wide={field.wide}
          value={Boolean(value)}
          onChange={set}
        />
      )
    case 'image':
      return (
        <ImageDropField
          label={field.label}
          hint={hint}
          wide
          value={(value as File | null) ?? null}
          onChange={set}
        />
      )
    case 'images':
      return (
        <ImagesField
          label={field.label}
          hint={hint}
          max={field.max}
          library={field.library}
          value={Array.isArray(value) ? (value as File[]) : []}
          onChange={set}
        />
      )
    case 'video':
      return (
        <VideoDropField
          label={field.label}
          hint={hint}
          wide
          value={(value as File | null) ?? null}
          onChange={set}
        />
      )
    default:
      return null
  }
}

function SliderFieldBound({
  field,
  value,
  onChange,
  hint,
}: {
  field: Field
  value: number
  onChange: (next: number) => void
  hint?: ReactNode
}) {
  return (
    <SliderField
      label={field.label}
      hint={hint}
      wide={field.wide}
      value={value}
      min={field.min}
      max={field.max}
      step={field.step}
      onChange={onChange}
    />
  )
}
