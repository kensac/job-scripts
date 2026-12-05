'use client'

import type {
  FilterPreset,
  FilterSaveResponse,
  InflightTask,
  JobFilter,
  RunAdmission,
  TaskInfo,
} from '../types'
import { call, toArray } from './request'

export function listFilters(): Promise<JobFilter[]> {
  return call<{ filters: JobFilter[] }>('GET', '/user/filters').then((r) =>
    toArray<JobFilter>(r?.filters),
  )
}
/** The list plus the run-all task in flight, by presence (job-scripts
 *  #402): the page disables Re-run all from this, on first load too. */
export function listFiltersView(): Promise<{
  filters: JobFilter[]
  run_all_task?: InflightTask | null
  /** Whether run-all may start now (job-scripts #476); by presence. */
  run_all_admission?: RunAdmission | null
}> {
  return call<{
    filters: JobFilter[]
    run_all_task?: unknown
    run_all_admission?: unknown
  }>('GET', '/user/filters').then((r) => ({
    // Rows travel whole, so each filter's run_admission rides along.
    filters: toArray<JobFilter>(r?.filters),
    ...(r && 'run_all_task' in r
      ? { run_all_task: (r.run_all_task as InflightTask | null) ?? null }
      : {}),
    ...(r && 'run_all_admission' in r
      ? {
          run_all_admission:
            (r.run_all_admission as RunAdmission | null) ?? null,
        }
      : {}),
  }))
}

export function createFilter(
  name: string,
  prompt: string,
): Promise<FilterSaveResponse> {
  return call('POST', '/user/filters', { name, prompt })
}

export function updateFilter(
  id: string | number,
  patch: Partial<Pick<JobFilter, 'name' | 'prompt' | 'enabled'>>,
): Promise<FilterSaveResponse> {
  return call('PATCH', `/user/filters/${id}`, patch)
}

export function runAllFilters(): Promise<{ task_id: string }> {
  return call('POST', '/user/filters/run-all')
}

export function getTask(id: string): Promise<TaskInfo> {
  return call('GET', `/tasks/${id}`)
}

export function deleteFilter(id: string | number): Promise<void> {
  return call('DELETE', `/user/filters/${id}`)
}

export function runFilter(id: string | number): Promise<{ started: boolean }> {
  return call('POST', `/user/filters/${id}/run`)
}

export function improvePrompt(
  prompt: string,
): Promise<{ improved: string; rationale: string }> {
  return call('POST', '/ai/improve-prompt', { prompt })
}

export function listFilterPresets(): Promise<FilterPreset[]> {
  return call<{ presets: FilterPreset[] }>('GET', '/filter-presets').then((r) =>
    toArray<FilterPreset>(r?.presets),
  )
}

export function adoptFilterPreset(
  id: string | number,
): Promise<FilterSaveResponse> {
  return call('POST', `/filter-presets/${id}/adopt`)
}
