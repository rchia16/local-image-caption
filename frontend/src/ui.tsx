import { useEffect, useState } from 'react'
import type { Api } from './api'
import type { ID } from './types'

export function PhotoPreview({ api, id, label }: { api: Api; id: ID; label: string }) {
  const [result, setResult] = useState<{ id: ID; url: string | null } | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    let url: string | undefined
    api.thumbnail(id, controller.signal).then((blob) => {
      if (controller.signal.aborted) return
      url = URL.createObjectURL(blob)
      setResult({ id, url })
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ id, url: null })
    })
    return () => {
      controller.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [api, id])
  const current = result?.id === id ? result : null
  if (current?.url) return <img className="preview" src={current.url} alt={label} />
  return <div className="preview placeholder">{current ? 'Preview unavailable' : 'Loading preview'}</div>
}

const dateFormat = new Intl.DateTimeFormat('en-AU', {
  day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
})

export function dateLabel(value: string | null) {
  return value ? dateFormat.format(new Date(value.slice(0, 10) + 'T00:00:00Z')) : 'Capture date unknown'
}

export function codeLabel(code: string) {
  const labels: Record<string, string> = {
    model_unavailable: 'The local model could not be reached',
    model_not_listed: 'The configured model is unavailable',
    model_timeout: 'The local model timed out',
    invalid_model_response: 'The local model returned an invalid response',
    expected_two_reference_folders: 'Set up paths to the two named reference folders',
    no_readable_reference_samples: 'No readable reference samples',
    reference_folder_unavailable: 'Reference folder unavailable',
    reference_scan_limit: 'Reference sample count reached the scan limit',
    unsupported_format: 'Unsupported file format',
    scan_limit: 'The scan reached the file limit',
    source_changed_use_scan: 'The original changed. Use Scan photos to import the new version.',
    source_unavailable: 'The original file could not be opened',
  }
  return labels[code] || code.replaceAll('_', ' ')
}
