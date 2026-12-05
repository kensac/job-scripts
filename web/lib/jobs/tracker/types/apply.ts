import type { InflightTask } from './common'

// ---- Application answers (job-scripts: resumes, writing style, drafts) --

export interface Resume {
  id: number | string
  name: string
  filename: string | null
  chars: number
  text: string
  text_version_id: string | null
  created_at: string
  updated_at: string
  /** Whether the PDF itself is kept (assisted apply attaches it); a
   *  pasted resume has no file. Absent on an API predating the store. */
  has_pdf?: boolean
}

export interface ApplicationTurn {
  role: 'user' | 'assistant'
  text: string
  at: string
  /** By presence: what kind of turn (an edit, an instruction, a draft). */
  kind?: string
}

export interface ApplicationQuestion {
  key: string
  question: string
  /** Read off the form, or pasted by the person. */
  source: 'form' | 'manual'
  required: boolean
  /** False for a one-line box (URL, salary, date): a field to fill, not
   *  an answer to draft. Absent on the first deploy; pasted questions
   *  are always true. */
  multiline?: boolean
  draft: string | null
  turns: ApplicationTurn[]
  model: string | null
  updated_at: string | null
}

export interface ApplicationView {
  job: {
    id: number | string
    url: string | null
    company: string | null
    title: string | null
  }
  form: {
    /** False: this host's form cannot be read; paste the questions. */
    supported: boolean
    host: string | null
    /** Null until the first draft request reads the form. */
    fetched_at: string | null
    error: string | null
    questions: number
  }
  questions: ApplicationQuestion[]
  resumes: Array<{ id: number | string; name: string }>
  writing_style: string | null
  default_style: string
  /** The draft task in flight for this job, or null; absent on the
   *  first deploy. */
  task?: InflightTask | null
}

// ---- Assisted apply (job-scripts #427): profile, answer bank, fills ------

export interface ProfileExperience {
  company: string
  title: string
  location?: string | null
  start?: string | null
  end?: string | null
  current: boolean
  description?: string | null
}
export interface ProfileEducation {
  school: string
  degree?: string | null
  field?: string | null
  start?: string | null
  end?: string | null
  gpa?: string | null
}
/** Every string may list alternatives in preference order separated by
 *  " | "; a choice field takes the first the form offers, a text box the
 *  first. */
export interface ApplyProfile {
  first_name: string
  last_name: string
  preferred_name: string
  pronouns: string
  email: string
  phone: string
  address: string
  city: string
  state: string
  postal_code: string
  country: string
  linkedin: string
  github: string
  website: string
  twitter: string
  visa_status: string
  work_authorized: '' | 'yes' | 'no'
  needs_sponsorship: '' | 'yes' | 'no'
  willing_to_relocate: '' | 'yes' | 'no'
  willing_onsite: '' | 'yes' | 'no'
  /** Standing answers for the model, up to 2,000 characters. */
  notes: string
  middle_name: string
  address_2: string
  address_3: string
  behance: string
  dribbble: string
  /** Mobile, Home or Work. */
  phone_type: string
  /** YYYY-MM-DD. */
  birthday: string
  referral_source: string
  years_experience: string
  desired_salary: string
  start_date: string
  gender: string
  ethnicity: string
  hispanic: string
  veteran: string
  disability: string
  default_resume_id: number | null
  experience: ProfileExperience[]
  education: ProfileEducation[]
}

export interface RememberedAnswer {
  id: number
  label: string
  kind: string
  value: string
  times_used: number
  last_used_at: string | null
  updated_at: string | null
}

export interface ApplyReport {
  forms_submitted: number
  fields: number
  filled_unchanged: number
  by_rung: Record<string, number>
  most_often_blank: Array<{ label: string; count: number }>
  most_often_corrected: Array<{ label: string; count: number }>
}

export interface ApplyFill {
  id: number
  job_id: number | null
  url: string
  host: string | null
  created_at: string
  submitted_at: string | null
  company: string | null
  title: string | null
  fields: number
}

export interface ApplyProblemReport {
  id: number
  url: string
  host: string | null
  note: string
  created_at: string
  title: string | null
  fields: number
}
export interface ApplyProblemReportDetail {
  id: number
  url: string
  host: string | null
  note: string
  created_at: string
  chunk_count?: number | null
  page: {
    title?: string
    // A capture from a browser, not a shape this app controls: every cell
    // is whatever the extension read off the page, so nothing here is a
    // string until cellText makes it one.
    fields?: Array<Record<string, unknown>>
    // What the API resolved and what took, both keyed by a field's `key`
    // rather than carried on the field itself.
    resolved?: { fields?: Array<Record<string, unknown>> }
    filled?: Record<string, { ok?: boolean; value?: unknown }>
    html?: string
  } | null
}

/** One write-up of the person's own work that every drafted answer reads
 *  beside the resume (GET/POST /user/background, PUT/DELETE by id). */
export type BackgroundKind = 'project' | 'experience' | 'story' | 'other'

export interface BackgroundEntryInput {
  kind: BackgroundKind
  title: string
  url: string | null
  period: string | null
  body: string
}

export interface BackgroundEntry extends BackgroundEntryInput {
  id: number
  created_at: string
  updated_at: string
}

export interface BackgroundPage {
  nodes: BackgroundEntry[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  total_count: number
}
