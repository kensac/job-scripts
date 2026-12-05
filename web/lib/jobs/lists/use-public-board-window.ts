'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import {
  JOB_LIST_PAGE_SIZE,
  type JobListProblem,
  type PublicJobList,
} from './types'
import { BASE_PATH } from '@/lib/base-path'

function firstPage(initial: PublicJobList, view: string) {
  return {
    initial,
    view,
    jobs: initial.jobs,
    cursor: initial.next_cursor,
    hasMore: initial.has_more,
    total: initial.matched_count ?? initial.job_count,
    busy: false,
    error: null as string | null,
  }
}

export function usePublicBoardWindow(
  slug: string,
  initial: PublicJobList,
  query: string,
) {
  const view = `${slug}?${query}`
  const [stored, setStored] = useState(() => firstPage(initial, view))
  const request = useRef<AbortController | null>(null)
  // A navigation already fetched its first page on the server. Hide the
  // retired window immediately, including before passive effects run.
  const current =
    stored.initial === initial && stored.view === view
      ? stored
      : firstPage(initial, view)

  useEffect(
    () => () => {
      request.current?.abort()
      request.current = null
    },
    [initial, view],
  )

  const loadMore = useCallback(async () => {
    if (!current.cursor || current.busy || request.current) return
    const controller = new AbortController()
    request.current = controller
    setStored({ ...current, busy: true, error: null })
    try {
      const params = new URLSearchParams(query)
      params.set('limit', String(JOB_LIST_PAGE_SIZE))
      params.set('cursor', current.cursor)
      const response = await fetch(
        `${BASE_PATH}/api/v1/public/job-lists/${slug}?${params}`,
        {
          signal: controller.signal,
        },
      )
      if (!response.ok) {
        const body = (await response.json().catch(() => null)) as {
          detail?: JobListProblem
        } | null
        throw new Error(
          body?.detail?.message ??
            `Could not load more jobs (${response.status}).`,
        )
      }
      const page = (await response.json()) as PublicJobList
      if (controller.signal.aborted) return
      setStored((previous) => {
        if (previous.initial !== initial || previous.view !== view)
          return previous
        const jobs = new Map(
          previous.jobs.map((job) => [job.job_id ?? job.url, job]),
        )
        for (const job of page.jobs) jobs.set(job.job_id ?? job.url, job)
        return {
          ...previous,
          jobs: [...jobs.values()],
          cursor: page.next_cursor,
          hasMore: page.has_more,
          total: page.matched_count ?? page.job_count,
          busy: false,
        }
      })
    } catch (error) {
      if (controller.signal.aborted) return
      setStored((previous) =>
        previous.initial === initial && previous.view === view
          ? {
              ...previous,
              busy: false,
              error:
                error instanceof Error
                  ? error.message
                  : 'Could not load more jobs.',
            }
          : previous,
      )
    } finally {
      if (request.current === controller) request.current = null
    }
  }, [current, initial, query, slug, view])

  return { ...current, loadMore }
}
