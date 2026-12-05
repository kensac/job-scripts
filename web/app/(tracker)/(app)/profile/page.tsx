'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  Btn,
  Input,
  LabeledField,
  LoadState,
  Menu,
  PageHeader,
  Panel,
  PanelHead,
  Skeleton,
  SubLine,
  TextArea,
} from '@/app/admin/ui/kit'
import { getProfile, listResumes, putProfile } from '@/lib/jobs/tracker/client'
import {
  TrackerApiError,
  type ApplyProfile,
  type ProfileEducation,
  type ProfileExperience,
  type Resume,
} from '@/lib/jobs/tracker/types'

/**
 * What the assisted-apply extension fills application forms from
 * (job-scripts #427): identity, contact, links, work authorisation, the
 * EEO answers (declined by default), the default resume, and structured
 * experience and education. The whole object is replaced on save, so the
 * page holds a draft and one Save. Any string may list alternatives in
 * preference order separated by " | " (ethnicity "South Asian | Asian"):
 * a choice on a form takes the first it offers, a text box the first.
 */

const DESCRIPTION =
  'What the assisted-apply extension fills application forms from. You still read every form and press submit yourself; nothing here is sent anywhere on its own.'

const ALT_HINT =
  'Alternatives in preference order, separated by " | ": a form’s choice takes the first it offers, a text box takes the first.'

type TextKey = {
  [K in keyof ApplyProfile]: ApplyProfile[K] extends string ? K : never
}[keyof ApplyProfile]

export default function ProfilePage() {
  const [saved, setSaved] = useState<ApplyProfile | null>(null)
  const [draft, setDraft] = useState<ApplyProfile | null>(null)
  const [failed, setFailed] = useState(false)
  const [resumes, setResumes] = useState<Resume[]>([])
  const [resumesFailed, setResumesFailed] = useState(false)
  const [saving, setSaving] = useState(false)

  const load = useCallback(() => {
    getProfile()
      .then((p) => {
        setSaved(p)
        setDraft(p)
      })
      .catch(() => setFailed(true))
    listResumes()
      .then(setResumes)
      .catch(() => setResumesFailed(true))
  }, [])
  useEffect(load, [load])

  const dirty = useMemo(
    () => saved !== null && JSON.stringify(draft) !== JSON.stringify(saved),
    [draft, saved],
  )
  const set = <K extends keyof ApplyProfile>(k: K, v: ApplyProfile[K]) =>
    setDraft((d) => d && { ...d, [k]: v })

  if (failed)
    return (
      <div>
        <PageHeader title="Profile" />
        <LoadState state="error" noun="your profile" />
      </div>
    )

  if (draft === null)
    return (
      <div>
        <PageHeader title="Profile" description={DESCRIPTION} />
        {[16, 6, 9].map((fields, i) => (
          <Panel key={i} className="mb-4">
            <Skeleton className="h-4 w-32" />
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {Array.from({ length: fields }).map((_, j) => (
                <div key={j}>
                  <Skeleton className="h-3 w-16" />
                  <Skeleton className="mt-1 h-8 w-full" />
                </div>
              ))}
            </div>
          </Panel>
        ))}
        {[0, 1].map((i) => (
          <Panel key={i} className="mb-4">
            <Skeleton className="h-4 w-32" />
            <div className="mt-3 space-y-3">
              <Skeleton className="h-16 w-full" />
              <Skeleton className="h-16 w-full" />
            </div>
          </Panel>
        ))}
      </div>
    )

  const save = () => {
    // The API requires company and title on an experience and school on an
    // education; an empty row is a row the person did not finish, dropped
    // rather than refused.
    const body: ApplyProfile = {
      ...draft,
      experience: draft.experience.filter(
        (x) => x.company.trim() !== '' && x.title.trim() !== '',
      ),
      education: draft.education.filter((x) => x.school.trim() !== ''),
    }
    setSaving(true)
    putProfile(body)
      .then((p) => {
        setSaved(p)
        setDraft(p)
        toast.success('Profile saved; the extension fills from it now.')
      })
      .catch((e: unknown) =>
        toast.error(
          `Not saved: ${e instanceof TrackerApiError ? e.message : 'something went wrong'}`,
        ),
      )
      .finally(() => setSaving(false))
  }

  const text = (
    key: TextKey,
    label: string,
    opts: { placeholder?: string; wide?: boolean; hint?: string } = {},
  ) => (
    <LabeledField
      label={label}
      htmlFor={key}
      className={opts.wide ? 'sm:col-span-2' : undefined}
    >
      <Input
        id={key}
        aria-label={label}
        className="mt-1 h-8 w-full text-xs"
        placeholder={opts.placeholder}
        title={opts.hint ?? ALT_HINT}
        value={draft[key]}
        onChange={(e) => set(key, e.target.value as ApplyProfile[TextKey])}
      />
    </LabeledField>
  )
  const yesNo = (
    key:
      | 'work_authorized'
      | 'needs_sponsorship'
      | 'willing_to_relocate'
      | 'willing_onsite',
    label: string,
  ) => (
    <LabeledField label={label}>
      <Menu
        label={label}
        placeholder="not set"
        value={draft[key] || null}
        options={[
          { value: 'yes', label: 'yes' },
          { value: 'no', label: 'no' },
        ]}
        onChange={(v) => set(key, (v ?? '') as '' | 'yes' | 'no')}
      />
    </LabeledField>
  )

  return (
    <div>
      <PageHeader
        title="Profile"
        description={DESCRIPTION}
        actions={
          <Btn variant="primary" disabled={!dirty || saving} onClick={save}>
            {saving ? 'Saving…' : 'Save profile'}
          </Btn>
        }
      />
      <Panel className="mb-4">
        <PanelHead title="Identity and contact" description={ALT_HINT} />
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {text('first_name', 'First name')}
          {text('middle_name', 'Middle name')}
          {text('last_name', 'Last name')}
          {text('preferred_name', 'Preferred name')}
          {text('pronouns', 'Pronouns')}
          {text('birthday', 'Date of birth', {
            placeholder: 'YYYY-MM-DD',
            hint: 'Only some government and enterprise forms ask; leave empty to answer those yourself.',
          })}
          {text('email', 'Email')}
          {text('phone', 'Phone')}
          {text('phone_type', 'Phone type', {
            placeholder: 'Mobile | Home | Work',
          })}
          {text('address', 'Street address', { wide: true })}
          {text('address_2', 'Address line 2', {
            placeholder: 'Apartment, suite, unit',
          })}
          {text('address_3', 'Address line 3')}
          {text('city', 'City')}
          {text('state', 'State or region')}
          {text('postal_code', 'Postal code')}
          {text('country', 'Country')}
        </div>
      </Panel>

      <Panel className="mb-4">
        <PanelHead title="Links" />
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {text('linkedin', 'LinkedIn', {
            placeholder: 'https://linkedin.com/in/…',
          })}
          {text('github', 'GitHub', {
            placeholder: 'https://github.com/…',
          })}
          {text('website', 'Website')}
          {text('twitter', 'Twitter or X')}
          {text('behance', 'Behance')}
          {text('dribbble', 'Dribbble')}
        </div>
      </Panel>

      <Panel className="mb-4">
        <PanelHead title="Work" />
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {yesNo('work_authorized', 'Authorised to work')}
          {yesNo('needs_sponsorship', 'Needs sponsorship')}
          {yesNo('willing_to_relocate', 'Willing to relocate')}
          {yesNo('willing_onsite', 'Willing to work on site')}
          {text('visa_status', 'Visa status', {
            placeholder: 'e.g. F-1 OPT | H-1B',
          })}
          {text('years_experience', 'Years of experience')}
          {text('desired_salary', 'Desired salary')}
          {text('start_date', 'Available from')}
          {text('referral_source', 'How you heard about roles', {
            placeholder: 'e.g. LinkedIn | Company website',
          })}
          <LabeledField
            label="Default resume"
            hint={
              <>
                Attached where a form takes a file; a pasted resume has no file,
                upload the PDF under{' '}
                <Link
                  href="/applications"
                  className="underline decoration-dotted underline-offset-[3px]"
                >
                  Applications
                </Link>
                .
              </>
            }
          >
            {resumesFailed ? (
              <LoadState state="error" noun="your resumes" />
            ) : (
              <Menu
                label="Default resume"
                placeholder={
                  resumes.length === 0 ? 'no resume yet' : 'most recent'
                }
                value={
                  draft.default_resume_id === null
                    ? null
                    : String(draft.default_resume_id)
                }
                options={resumes.map((r) => ({
                  value: String(r.id),
                  label: `${r.name}${r.has_pdf === false ? ' (no file)' : ''}`,
                }))}
                onChange={(v) =>
                  set('default_resume_id', v === null ? null : Number(v))
                }
              />
            )}
          </LabeledField>
        </div>
      </Panel>

      <Panel className="mb-4">
        <PanelHead
          title="Standing answers"
          description="Notes the model reads when it drafts an answer a form asks for and nothing else covers: what you want, what you will not do, anything a recruiter should know. Up to 2,000 characters."
        />
        <TextArea
          aria-label="Standing answers for the model"
          className="mt-3 h-28 w-full text-xs"
          maxLength={2000}
          value={draft.notes}
          onChange={(e) => set('notes', e.target.value)}
        />
        <SubLine className="mt-1 text-right tabular-nums">
          {draft.notes.length} / 2,000
        </SubLine>
      </Panel>

      <Panel className="mb-4">
        <PanelHead
          title="Self-identification"
          description="Declined by default. Write the answer a form should get, with alternatives in preference order if the wording varies between forms."
        />
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {text('gender', 'Gender')}
          {text('ethnicity', 'Race or ethnicity', {
            placeholder: 'e.g. South Asian | Asian',
          })}
          {text('hispanic', 'Hispanic or Latino')}
          {text('veteran', 'Veteran status')}
          {text('disability', 'Disability status')}
        </div>
      </Panel>

      <ListPanel<ProfileExperience>
        title="Experience"
        hint="Company and title are required; a row without them is dropped on save. Newest first is the order forms expect."
        rows={draft.experience}
        max={30}
        blank={{
          company: '',
          title: '',
          location: '',
          start: '',
          end: '',
          current: false,
          description: '',
        }}
        onChange={(rows) => set('experience', rows)}
        render={(row, update) => (
          <>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-6">
              <Input
                aria-label="Company"
                placeholder="Company"
                className="h-8 text-xs"
                value={row.company}
                onChange={(e) => update({ company: e.target.value })}
              />
              <Input
                aria-label="Title"
                placeholder="Title"
                className="h-8 text-xs"
                value={row.title}
                onChange={(e) => update({ title: e.target.value })}
              />
              <Input
                aria-label="Location"
                placeholder="Location"
                className="h-8 text-xs"
                value={row.location ?? ''}
                onChange={(e) => update({ location: e.target.value })}
              />
              <Input
                aria-label="Start"
                placeholder="Start (2024-06)"
                className="h-8 text-xs"
                value={row.start ?? ''}
                onChange={(e) => update({ start: e.target.value })}
              />
              <Input
                aria-label="End"
                placeholder="End"
                className="h-8 text-xs"
                disabled={row.current}
                value={row.current ? '' : (row.end ?? '')}
                onChange={(e) => update({ end: e.target.value })}
              />
              <label className="flex h-8 items-center gap-1.5 text-xs whitespace-nowrap text-[var(--x-slate)]">
                <input
                  type="checkbox"
                  checked={row.current}
                  onChange={(e) =>
                    update({
                      current: e.target.checked,
                      ...(e.target.checked ? { end: '' } : {}),
                    })
                  }
                />
                current role
              </label>
            </div>
            <TextArea
              aria-label="Description"
              placeholder="What you did there, in the words a form should get"
              className="mt-2 h-16 w-full text-xs"
              value={row.description ?? ''}
              onChange={(e) => update({ description: e.target.value })}
            />
          </>
        )}
      />

      <ListPanel<ProfileEducation>
        title="Education"
        hint="School is required; a row without it is dropped on save."
        rows={draft.education}
        max={10}
        blank={{
          school: '',
          degree: '',
          field: '',
          start: '',
          end: '',
          gpa: '',
        }}
        onChange={(rows) => set('education', rows)}
        render={(row, update) => (
          <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Input
              aria-label="School"
              placeholder="School"
              className="h-8 text-xs"
              value={row.school}
              onChange={(e) => update({ school: e.target.value })}
            />
            <Input
              aria-label="Degree"
              placeholder="Degree (B.S.)"
              className="h-8 text-xs"
              value={row.degree ?? ''}
              onChange={(e) => update({ degree: e.target.value })}
            />
            <Input
              aria-label="Field"
              placeholder="Field"
              className="h-8 text-xs"
              value={row.field ?? ''}
              onChange={(e) => update({ field: e.target.value })}
            />
            <Input
              aria-label="Start"
              placeholder="Start"
              className="h-8 text-xs"
              value={row.start ?? ''}
              onChange={(e) => update({ start: e.target.value })}
            />
            <Input
              aria-label="End"
              placeholder="End"
              className="h-8 text-xs"
              value={row.end ?? ''}
              onChange={(e) => update({ end: e.target.value })}
            />
            <Input
              aria-label="GPA"
              placeholder="GPA"
              className="h-8 text-xs"
              value={row.gpa ?? ''}
              onChange={(e) => update({ gpa: e.target.value })}
            />
          </div>
        )}
      />

      <div className="mb-8 flex items-center gap-3">
        <Btn variant="primary" disabled={!dirty || saving} onClick={save}>
          {saving ? 'Saving…' : 'Save profile'}
        </Btn>
        {dirty && (
          <Btn
            variant="ghost"
            disabled={saving}
            onClick={() => saved && setDraft(saved)}
          >
            Discard changes
          </Btn>
        )}
      </div>
    </div>
  )
}

function ListPanel<T extends object>({
  title,
  hint,
  rows,
  max,
  blank,
  onChange,
  render,
}: {
  title: string
  hint: string
  rows: T[]
  max: number
  blank: T
  onChange: (rows: T[]) => void
  render: (row: T, update: (patch: Partial<T>) => void) => React.ReactNode
}) {
  return (
    <Panel className="mb-4">
      <PanelHead
        title={title}
        description={hint}
        actions={
          <span className="text-[11px] text-[var(--x-ash)]">
            {rows.length} of {max}
          </span>
        }
      />
      <ul className="mt-3 space-y-3">
        {rows.map((row, i) => (
          <li key={i} className="rounded border border-[var(--x-hair)] p-3">
            {render(row, (patch) =>
              onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r))),
            )}
            <div className="mt-2 flex justify-end">
              <button
                type="button"
                className="flex items-center gap-1 text-[11px] text-[var(--x-slate)] hover:text-[var(--x-danger)]"
                onClick={() => onChange(rows.filter((_, j) => j !== i))}
              >
                <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} /> remove
              </button>
            </div>
          </li>
        ))}
      </ul>
      <Btn
        size="sm"
        variant="outline"
        className="mt-3"
        disabled={rows.length >= max}
        onClick={() => onChange([...rows, { ...blank }])}
      >
        <Plus className="h-3.5 w-3.5" strokeWidth={1.5} /> Add{' '}
        {title.toLowerCase()}
      </Btn>
    </Panel>
  )
}
