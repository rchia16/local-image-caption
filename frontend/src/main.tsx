import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { Api, backendOrigin, message } from './api'
import { Review } from './review'
import type { CaptionChanges, CaptionPosition, EventSummary, Health, ID, Job, JobErrors, PdfPhoto, ReviewedPdfPage, ReviewEvent, Setup, Timeline } from './types'
import { codeLabel, dateLabel, PhotoPreview } from './ui'
import './style.css'

type Connection = { api: Api; health: Health }
type Route = 'timeline' | 'setup' | 'review'
const routeFromHash = (): Route => {
  if (location.hash === '#setup') return 'setup'
  return location.hash === '#review' ? 'review' : 'timeline'
}

function App() {
  const [connection, setConnection] = useState<Connection | null>(null)
  const [address, setAddress] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [route, setRoute] = useState<Route>(routeFromHash)
  useEffect(() => {
    const update = () => setRoute(routeFromHash())
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])

  async function connect(event: FormEvent) {
    event.preventDefault()
    setError('')
    setPending(true)
    try {
      const api = new Api(backendOrigin(address, location.origin))
      const health = await api.request<Health>('/health')
      if (health.status !== 'ok' || typeof health.synthetic !== 'boolean') {
        throw new Error('The address did not return an evidence review API.')
      }
      setConnection({ api, health })
      setAddress('')
    } catch (cause) { setError(message(cause)) }
    finally { setPending(false) }
  }

  return <>
    <header className="site-header">
      <div className="header-inner">
        <a href="#timeline" className="brand"><span className="brand-mark" aria-hidden="true">▧</span>Partner Evidence Builder</a>
        {connection && <nav aria-label="Main">
          <a href="#timeline" aria-current={route === 'timeline' ? 'page' : undefined}>Timeline</a>
          <a href="#setup" aria-current={route === 'setup' ? 'page' : undefined}>Setup</a>
          <button className="text-button" onClick={() => setConnection(null)}>Disconnect</button>
        </nav>}
      </div>
    </header>
    <main id="main">
      {connection ? <Workspace connection={connection} route={route} /> :
        <section className="connect card">
          <h1>Connect to your library</h1>
          <p>Open your private photo library to review events and prepare caption drafts.</p>
          <form onSubmit={connect}>
            <label htmlFor="backend">Private backend address</label>
            <input id="backend" type="text" inputMode="url" autoComplete="off" spellCheck="false"
              value={address} onChange={(e) => setAddress(e.target.value)} placeholder="https://"
              aria-describedby="address-help" />
            <p className="small" id="address-help">Leave blank if you opened this page on your private backend.</p>
            <button disabled={pending}>{pending ? 'Connecting…' : 'Connect'}</button>
          </form>
          {error && <p role="alert" className="error">{error}</p>}
        </section>}
    </main>
  </>
}

function Workspace({ connection: { api, health }, route }: { connection: Connection; route: Route }) {
  const [setup, setSetup] = useState<Setup | null>(null)
  const [timeline, setTimeline] = useState<Timeline | null>(null)
  const [job, setJob] = useState<Job | null>(null)
  const [active, setActive] = useState<ReviewEvent | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [poll, setPoll] = useState(0)
  const [initialLoad, setInitialLoad] = useState(0)
  const [pdfExcluded, setPdfExcluded] = useState<Set<ID>>(() => new Set())
  const [pdfOffset, setPdfOffset] = useState(0)
  const [pdfReload, setPdfReload] = useState(0)
  const [pdfPage, setPdfPage] = useState<ReviewedPdfPage | null>(null)
  const [pdfError, setPdfError] = useState('')
  const [pdfLoading, setPdfLoading] = useState(false)
  const [captionEditorId, setCaptionEditorId] = useState<ID | null>(null)
  const [captionChanges, setCaptionChanges] = useState<Map<ID, CaptionChanges>>(() => new Map())
  const activeJob = job && ['queued', 'running'].includes(job.state) ? job.id : null
  const reviewId = route === 'review' ? active?.id : undefined

  useEffect(() => {
    if (route === 'setup') return
    const controller = new AbortController()
    setPdfLoading(true)
    setPdfError('')
    api.request<ReviewedPdfPage>('/exports/pdf/reviewed?offset=' + pdfOffset, 'GET', undefined, controller.signal)
      .then((page) => { if (!controller.signal.aborted) setPdfPage(page) })
      .catch((error) => { if (!controller.signal.aborted) setPdfError(message(error)) })
      .finally(() => { if (!controller.signal.aborted) setPdfLoading(false) })
    return () => controller.abort()
  }, [api, pdfOffset, pdfReload, route])

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      api.request<Setup>('/setup', 'GET', undefined, controller.signal),
      api.request<Timeline>('/events', 'GET', undefined, controller.signal),
      api.request<Job | null>('/jobs/latest', 'GET', undefined, controller.signal),
    ]).then(([nextSetup, nextTimeline, nextJob]) => {
      if (controller.signal.aborted) return
      setSetup(nextSetup)
      setTimeline(nextTimeline)
      setJob(nextJob)
    }).catch((cause) => { if (!controller.signal.aborted) setError(message(cause)) })
    return () => controller.abort()
  }, [api, initialLoad])

  useEffect(() => {
    if (!activeJob) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function check() {
      try {
        const status = await api.request<Job>('/jobs/' + activeJob, 'GET', undefined, controller.signal)
        if (controller.signal.aborted) return
        if (status.state === 'queued' || status.state === 'running') {
          timer = setTimeout(check, 1400)
        } else {
          setTimeline(await api.request<Timeline>('/events', 'GET', undefined, controller.signal))
          if (status.target_photo_id && reviewId) {
            const detail = await api.request<ReviewEvent>('/events/' + reviewId, 'GET', undefined, controller.signal)
            if (!controller.signal.aborted) setActive(detail)
          }
          if (!controller.signal.aborted) setPdfReload((value) => value + 1)
        }
        if (!controller.signal.aborted) setJob(status)
      } catch (cause) { if (!controller.signal.aborted) setError(message(cause)) }
    }
    timer = setTimeout(check, 800)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [api, activeJob, poll, reviewId])

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError('')
    try { await action() }
    catch (cause) { setError(message(cause)) }
    finally { setBusy(false) }
  }

  async function open(id: ID) {
    const detail = await api.request<ReviewEvent>('/events/' + id)
    setActive(detail)
    setCaptionEditorId((photoId) => detail.photos.some((photo) => photo.id === photoId) ? photoId : null)
    location.hash = '#review'
  }

  async function navigateCaption(neighbour: CaptionPosition) {
    if (neighbour.event_id !== active?.id) await open(neighbour.event_id)
    setCaptionEditorId(neighbour.photo_id)
  }

  function changeCaption(photoId: ID, changes: CaptionChanges | null) {
    setCaptionChanges((existing) => {
      const next = new Map(existing)
      if (changes) next.set(photoId, changes)
      else next.delete(photoId)
      return next
    })
  }

  async function refresh() {
    setTimeline(await api.request<Timeline>('/events'))
    setPdfReload((value) => value + 1)
  }

  async function startScan(photoId?: ID) {
    const path = photoId ? '/photos/' + photoId + '/rescan' : '/jobs/scan'
    const queued = await api.request<{ id: ID }>(path, 'POST', {})
    setJob({
      ...queued, state: 'queued', total: photoId ? 1 : 0, processed: 0, errors: {}, error_code: null,
      recent_outputs: [], target_photo_id: photoId ?? null,
    })
  }

  function selectPdf(photoId: ID, selected: boolean) {
    setPdfExcluded((existing) => {
      const excluded = new Set(existing)
      if (selected) excluded.delete(photoId)
      else excluded.add(photoId)
      return excluded
    })
  }

  async function finishReview() {
    const queue = await api.request<{ items: { event_id: ID }[] }>('/questions')
    const next = queue.items[0]?.event_id
    if (next) await open(next)
    else location.hash = '#timeline'
    await refresh()
  }

  return <>
    {health.synthetic && <div className="banner" role="status">Synthetic library · Generated examples</div>}
    {error && <div className="error error-bar" role="alert">
      <span>{error}</span>
      <button className="secondary" disabled={busy} onClick={() => {
        setError('')
        setPoll((v) => v + 1)
        if (route === 'review' && active) void perform(() => open(active.id))
        else setInitialLoad((v) => v + 1)
      }}>Reload</button>
    </div>}
    {route !== 'setup' && <PdfSelection page={pdfPage} excluded={pdfExcluded} error={pdfError}
      disabled={busy || pdfLoading || Boolean(pdfError)}
      select={selectPdf} changePage={setPdfOffset} reload={() => setPdfReload((value) => value + 1)}
      download={(photos, part) => void perform(() => api.downloadPdf(photos, part))} />}
    {route === 'setup' && (setup ? <SetupPanel setup={setup} disabled={busy} submit={(names) => void perform(async () => {
      const result = await api.request<Pick<Setup, 'people'>>('/setup', 'PATCH', { names })
      setSetup({ ...setup, people: result.people })
    })} /> : <p role="status">Loading reference setup…</p>)}
    {route === 'review' && active && job?.target_photo_id && active.photos.some((photo) => photo.id === job.target_photo_id) &&
      <JobPanel key={job.id} api={api} job={job} />}
    {route === 'review' && active && <Review key={active.id} api={api} event={active} events={timeline?.items || []}
      people={setup?.people || []} disabled={busy} perform={perform} open={open} next={finishReview}
      pdfExcluded={pdfExcluded} selectPdf={selectPdf} scanActive={Boolean(activeJob)}
      editorId={captionEditorId} setEditorId={setCaptionEditorId} navigateCaption={navigateCaption}
      captionChanges={captionChanges} changeCaption={changeCaption}
      rescan={(id) => void perform(() => startScan(id))}
      refresh={async () => { await open(active.id); await refresh() }} />}
    {(route === 'timeline' || (route === 'review' && !active)) && <>
      <section className="section-title">
        <div>
          <h1>Event timeline</h1>
          <p>Open an event below to review captions or re-scan an individual photo.</p>
          <p className="small">Scan photos checks the library and reuses current results for unchanged photos.</p>
        </div>
        <button disabled={busy || Boolean(activeJob)} onClick={() => void perform(() => startScan())}>Scan photos</button>
      </section>
      {job && <JobPanel key={job.id} api={api} job={job} />}
      {timeline ? <section aria-label="Events to review">
        {timeline.items.length > 0 && <h2>Events to review</h2>}
        <TimelineList api={api} events={timeline.items} disabled={busy}
          open={(id) => void perform(() => open(id))} />
      </section> : <p role="status">Loading events…</p>}
      {timeline && timeline.next_offset !== null && <button className="secondary" disabled={busy}
        onClick={() => void perform(async () => {
          const later = await api.request<Timeline>('/events?offset=' + timeline.next_offset)
          setTimeline({ items: [...timeline.items, ...later.items], next_offset: later.next_offset })
        })}>Load more events</button>}
    </>}
  </>
}

function PdfSelection({ page, excluded, error, disabled, select, changePage, reload, download }: {
  page: ReviewedPdfPage | null; excluded: ReadonlySet<ID>; error: string; disabled: boolean
  select: (id: ID, included: boolean) => void; changePage: (offset: number) => void
  reload: () => void; download: (photos: PdfPhoto[], part?: number) => void
}) {
  const included = page?.photos.filter((photo) => !excluded.has(photo.photo_id)) ?? []
  const part = page ? Math.floor(page.offset / page.limit) + 1 : 1
  return <section className="card pdf-selection" aria-labelledby="pdf-export-title">
    <div className="actions">
      <h2 id="pdf-export-title">PDF export</h2>
      <button disabled={disabled || !page || included.length === 0}
        onClick={() => download(included, page && page.total > page.limit ? part : undefined)}>Download PDF</button>
    </div>
    {error && <div className="actions"><p className="error" role="alert">{error}</p>
      <button className="secondary" onClick={reload}>Reload PDF selection</button></div>}
    {!page && !error && <p className="small" role="status">Loading reviewed photos…</p>}
    {page?.total === 0 && <p className="small">
      Review the event context and approve a caption to include its photo automatically.
    </p>}
    {page && page.total > page.limit && <div className="actions">
      <button className="secondary" disabled={disabled || !page.offset}
        onClick={() => changePage(page.offset - page.limit)}>Previous PDF part</button>
      <span>Part {part} of {Math.ceil(page.total / page.limit)}</span>
      <button className="secondary" disabled={disabled || page.offset + page.limit >= page.total}
        onClick={() => changePage(page.offset + page.limit)}>Next PDF part</button>
    </div>}
    {page && page.total > 0 && <details>
      <summary>PDF selection ({included.length})</summary>
      <p className="small">Reviewed photos are included by default. Uncheck any you want to leave out.</p>
      <ol start={page.offset + 1}>{page.photos.map((photo) => <li key={photo.photo_id}>
        <label className="check">
          <input type="checkbox" checked={!excluded.has(photo.photo_id)} disabled={disabled}
            onChange={(e) => select(photo.photo_id, e.target.checked)} />Include {dateLabel(photo.capture_date)} photo
        </label>
        <p>{photo.caption}</p>
      </li>)}</ol>
    </details>}
  </section>
}

function JobPanel({ api, job }: { api: Api; job: Job }) {
  const [files, setFiles] = useState<JobErrors | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function load(offset = 0) {
    setBusy(true)
    setError('')
    try {
      const result = await api.request<JobErrors>('/jobs/' + job.id + '/errors?offset=' + offset)
      setFiles({ items: [...(offset && files ? files.items : []), ...result.items], next_offset: result.next_offset })
    } catch (cause) { setError(message(cause)) }
    finally { setBusy(false) }
  }
  return <section className="card job-panel" aria-label="Import progress">
    <div className="job" role="status">
      <strong>{(job.target_photo_id
        ? { queued: 'Photo re-scan queued', running: 'Re-scanning photo', complete: 'Photo re-scan finished', failed: 'Photo re-scan stopped' }
        : { queued: 'Scan queued', running: 'Processing photos', complete: 'Scan complete', failed: 'Scan stopped' })[job.state]}</strong>
      {(job.total > 0 || job.state === 'complete') && <span>{job.processed} of {job.total} files processed</span>}
      {job.error_code && <span>{codeLabel(job.error_code)}</span>}
      {Object.entries(job.errors).map(([code, count]) => <span key={code}>{codeLabel(code)} ({count})</span>)}
    </div>
    {Boolean(job.recent_outputs?.length) && <>
      <h2 className="scan-outputs-heading">Latest processed photos</h2>
      <p className="small">Model observations are suggestions for review. After the scan, open an event in the timeline to review context and prepare captions.</p>
      <ul className="scan-outputs">
        {job.recent_outputs.map((item) => {
          const observation = item.observation
          const clues = [...(observation?.visible_signage || []), ...(observation?.visible_landmarks || [])]
          return <li key={item.photo_id} className="scan-output">
            <PhotoPreview api={api} id={item.photo_id} label="Processed photo" />
            <div>
              <strong>{dateLabel(item.manual_capture_date ?? item.local_time)}</strong>
              {observation?.scene && <p>{observation.scene}</p>}
              {observation?.visible_activity && <p>{observation.visible_activity}</p>}
              {clues.length > 0 && <p className="small">Visible clues · {clues.join(' · ')}</p>}
              {item.error_code && <p className="small">{codeLabel(item.error_code)}</p>}
            </div>
          </li>
        })}
      </ul>
    </>}
    {['complete', 'failed'].includes(job.state) && Object.keys(job.errors).length > 0 && <>
      <button className="secondary" disabled={busy} onClick={() => files ? setFiles(null) : void load()}>
        {files ? 'Hide file issues' : 'Show file issues'}
      </button>
      {files && <ul className="file-issues">{files.items.map((item, index) => <li key={index}>
        <bdi>{item.path}</bdi> · {codeLabel(item.code)}
      </li>)}</ul>}
      {files?.next_offset != null && <button className="secondary" disabled={busy}
        onClick={() => void load(files.next_offset ?? 0)}>More file issues</button>}
      {error && <p className="error" role="alert">{error}</p>}
    </>}
  </section>
}

function TimelineList({ api, events, open, disabled }: {
  api: Api; events: EventSummary[]; open: (id: ID) => void; disabled: boolean
}) {
  if (!events.length) return <div className="empty card">Scan your configured photo library to find events.</div>
  return <ul className="timeline">
    {events.map((event) => <li key={event.id}>
      <button className="event-card" disabled={disabled} onClick={() => open(event.id)}>
        <PhotoPreview api={api} id={event.thumbnail_id} label="" />
        <span className="event-card-text">
          <strong>{dateLabel(event.date)}</strong>
          <span>{event.count} {event.count === 1 ? 'photo' : 'photos'}</span>
          <span className={event.open_questions ? 'review-status' : 'review-status ready'}>
            {event.open_questions ? event.open_questions + ' to review' : 'Context reviewed'}
          </span>
        </span>
      </button>
    </li>)}
  </ul>
}

function SetupPanel({ setup, disabled, submit }: { setup: Setup; disabled: boolean; submit: (names: string[]) => void }) {
  return <section>
    <h1>Reference folders</h1>
    <p>Confirm the display name for each configured folder to enable manual photo tags.</p>
    {setup.warnings.map((warning) => <p className="error" key={warning}>{codeLabel(warning)}</p>)}
    {setup.references.length === 2 && <form className="card form-grid" onSubmit={(event) => {
      event.preventDefault()
      const form = new FormData(event.currentTarget)
      submit([String(form.get('name-1')), String(form.get('name-2'))])
    }}>
      {setup.references.map((ref) => <div key={ref.slot}>
        <label htmlFor={'name-' + ref.slot}>{ref.label} display name</label>
        <input id={'name-' + ref.slot} name={'name-' + ref.slot} required maxLength={100}
          defaultValue={setup.people.find((person) => person.slot === ref.slot)?.display_name || ref.label} />
        <p className="small">{ref.sample_count} readable {ref.sample_count === 1 ? 'sample' : 'samples'} · {ref.invalid_count} invalid</p>
        {ref.warnings.map((warning) => <p className="small" key={warning}>{codeLabel(warning)}</p>)}
      </div>)}
      <div className="actions"><button disabled={disabled}>Confirm display names</button>
        {setup.people.length === 2 && <span role="status" className="small">Names confirmed</span>}
      </div>
    </form>}
  </section>
}

createRoot(document.getElementById('root')!).render(<App />)
