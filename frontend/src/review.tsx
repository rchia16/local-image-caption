import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { Api } from './api'
import { message } from './api'
import type { CaptionChanges, CaptionFields, CaptionNeighbours, CaptionPosition, ConfirmedPerson, ContextField, EventSummary, ID, Photo, Question, ReviewEvent, TagState } from './types'
import { codeLabel, dateLabel, PhotoPreview } from './ui'

type Props = {
  api: Api; event: ReviewEvent; events: EventSummary[]; people: ConfirmedPerson[]; disabled: boolean
  perform: (action: () => Promise<void>) => Promise<void>
  open: (id: ID) => Promise<void>
  refresh: () => Promise<void>
  next: () => Promise<void>
  pdfExcluded: ReadonlySet<ID>; selectPdf: (photoId: ID, selected: boolean) => void
  scanActive: boolean; rescan: (id: ID) => void
  editorId: ID | null; setEditorId: (id: ID | null) => void
  navigateCaption: (neighbour: CaptionPosition) => Promise<void>
  captionChanges: ReadonlyMap<ID, CaptionChanges>; changeCaption: (id: ID, changes: CaptionChanges | null) => void
}

export function Review({ api, event, events, people, disabled, perform, open, refresh, next,
  pdfExcluded, selectPdf, scanActive, rescan, editorId, setEditorId, navigateCaption,
  captionChanges, changeCaption }: Props) {
  const [answers, setAnswers] = useState<Partial<Record<ContextField, string>>>({})
  const [selected, setSelected] = useState<ID[]>([])
  const [pairSelection, setPairSelection] = useState<Map<ID, string>>(() => new Map())
  const [target, setTarget] = useState('')
  const [photoOffset, setPhotoOffset] = useState(0)
  const outstanding = event.questions.filter((q) => q.status === 'open')
  const pages = event.photos.length > 12
  const editorIndex = event.photos.findIndex((photo) => photo.id === editorId)
  const editable = editorIndex >= 0 ? Math.floor(editorIndex / 12) * 12 :
    photoOffset < event.photos.length ? photoOffset : 0
  const shown = event.photos.slice(editable, editable + 12)
  const answered = (field: ContextField) => event.context.find((item) => item.field === field)?.value || ''
  const others = events.filter((other) => other.id !== event.id)
  const downloadIds = event.photos.filter((photo) =>
    photo.approved_caption && pairSelection.get(photo.id) === photo.approved_caption).map((photo) => photo.id)
  function togglePair(photo: Photo) {
    if (!photo.approved_caption) return
    const selection = new Map(pairSelection)
    if (selection.get(photo.id) === photo.approved_caption) selection.delete(photo.id)
    else selection.set(photo.id, photo.approved_caption)
    setPairSelection(selection)
  }
  const answer = (q: Question, action: 'skip' | 'reopen') => void perform(async () => {
    await api.request('/questions/' + q.id + '/answer', 'POST', { action, revision: event.revision })
    setAnswers((state) => ({ ...state, [q.field]: '' }))
    await refresh()
  })
  async function saveAnswers(submission: FormEvent) {
    submission.preventDefault()
    await perform(async () => {
      const values = Object.fromEntries(outstanding
        .map((q) => [q.field, answers[q.field]?.trim() || ''])
        .filter(([, value]) => value))
      if (!Object.keys(values).length) throw new Error('Enter a place or activity, use a suggestion, or choose Skip / Not sure.')
      await api.request('/events/' + event.id + '/context', 'PATCH', { revision: event.revision, values })
      await refresh()
      if (Object.keys(values).length === outstanding.length) await next()
    })
  }
  async function move(submission: FormEvent) {
    submission.preventDefault()
    await perform(async () => {
      const destination = others.find((other) => other.id === target)
      const result = await api.request<{ id: ID }>('/events/move', 'POST', {
        source_id: event.id, source_revision: event.revision,
        target_id: destination?.id, target_revision: destination?.revision, photo_ids: selected,
      })
      setTarget('')
      setSelected([])
      await refresh()
      await open(result.id)
    })
  }

  return <section>
    <a className="back-link" href="#timeline">Back to timeline</a>
    <div className="section-title"><div>
      <h1>{dateLabel(event.photos[0]?.manual_capture_date ?? event.photos[0]?.local_time ?? null)}</h1>
      <p>{event.photos.length} {event.photos.length === 1 ? 'photo' : 'photos'} · {event.manual ? 'Manually grouped' : 'Suggested event'}</p>
    </div></div>
    <div className="review-layout">
      <div className="review-context">
        <section className="card">
          <h2>Event context</h2>
          <p>Answers apply to the photos in this event.</p>
          <form className="form-grid" onSubmit={(e) => void saveAnswers(e)}>
            {event.questions.map((q) => <div key={q.id} className="question">
              {q.status === 'open' ? <>
                <label htmlFor={q.id}>{q.prompt}</label>
                <input id={q.id} maxLength={300} value={answers[q.field] || ''}
                  onChange={(e) => setAnswers({ ...answers, [q.field]: e.target.value })}
                  placeholder={q.field === 'place' ? 'Venue or place, and city or suburb if known' : 'Shared activity'} />
                {q.conflict && <p className="small">{q.conflict}</p>}
                {q.suggestion && <div className="suggestion">
                  <p className="small">Photo suggests: {q.suggestion.value}</p>
                  <button type="button" className="secondary" disabled={disabled}
                    onClick={() => setAnswers({ ...answers, [q.field]: q.suggestion!.value })}>Use suggestion</button>
                </div>}
                <button type="button" className="text-button" disabled={disabled} onClick={() => answer(q, 'skip')}>Skip / Not sure</button>
              </> : <>
                <strong>{q.field === 'place' ? 'Specific place' : 'Shared activity'}</strong>
                <p>{q.status === 'skipped' ? 'Unknown' : answered(q.field)}</p>
                <span className="small">{q.status === 'skipped' ? 'Skipped' : 'User confirmed'}</span>{' '}
                <button className="text-button" type="button" disabled={disabled} onClick={() => answer(q, 'reopen')}>Reopen {q.field}</button>
              </>}
            </div>)}
            {outstanding.length > 0
              ? <button disabled={disabled}>{outstanding.length === 1 || outstanding.every((q) => answers[q.field]?.trim()) ? 'Save & next' : 'Save answers'}</button>
              : <button type="button" disabled={disabled} onClick={() => void perform(next)}>Next event to review</button>}
          </form>
        </section>
        <details className="card" key={'optional-' + event.revision}>
          <summary>Optional event details</summary>
          <form className="form-grid" onSubmit={(e) => {
            e.preventDefault()
            const data = new FormData(e.currentTarget)
            void perform(async () => {
              const values = Object.fromEntries(['city', 'occasion', 'attendees'].map((key) =>
                [key, String(data.get(key)).trim() || null]))
              await api.request('/events/' + event.id + '/context', 'PATCH', { revision: event.revision, values })
              await refresh()
            })
          }}>
            <label>City or suburb<input name="city" maxLength={300} defaultValue={answered('city')} /></label>
            <label>Occasion<input name="occasion" maxLength={300} defaultValue={answered('occasion')} /></label>
            <label>Other attendees<input name="attendees" maxLength={300} defaultValue={answered('attendees')}
              placeholder="Describe only relationships you can confirm" /></label>
            <button disabled={disabled}>Save event details</button>
          </form>
        </details>
      </div>
      <section className="evidence">
        <h2>Photos and evidence</h2>
        {event.photos.some((photo) => photo.approved_caption) && <div className="card">
          <div className="actions">
            <button type="button" disabled={disabled || !downloadIds.length}
              onClick={() => void perform(() => api.downloadPairs(event.id, event.revision, downloadIds))}>
              Download selected pairs
            </button>
            <span className="small">{downloadIds.length} selected</span>
          </div>
          <p className="small">The ZIP contains JPEG previews and matching caption text files. Select up to 50 photos.</p>
        </div>}
        <div className="photo-grid">
          {shown.map((photo, index) => <PhotoCard key={photo.id} photo={photo} api={api}
            index={editable + index + 1} selected={selected.includes(photo.id)}
            canMove={event.photos.length > 1 || others.length > 0} people={people} revision={event.revision}
            disabled={disabled} perform={perform} refresh={refresh}
            pairSelected={downloadIds.includes(photo.id)} pairLimit={downloadIds.length >= 50}
            togglePair={() => togglePair(photo)}
            pdfSelected={Boolean(!outstanding.length && photo.approval_token && !pdfExcluded.has(photo.id))}
            eventReviewed={!outstanding.length} selectPdf={selectPdf}
            scanActive={scanActive} rescan={() => rescan(photo.id)}
            editorOpen={editorId === photo.id}
            toggleEditor={() => { setPhotoOffset(editable); setEditorId(editorId === photo.id ? null : photo.id) }}
            navigateCaption={navigateCaption} changes={captionChanges.get(photo.id)}
            changeCaption={(changes) => changeCaption(photo.id, changes)}
            toggle={() => setSelected((old) => old.includes(photo.id) ? old.filter((id) => id !== photo.id) : [...old, photo.id])} />)}
        </div>
        {pages && <div className="actions">
          <button className="secondary" disabled={editable === 0}
            onClick={() => { setEditorId(null); setPhotoOffset(editable - 12) }}>Previous photos</button>
          <span>{editable + 1}–{editable + shown.length} of {event.photos.length}</span>
          <button className="secondary" disabled={editable + shown.length >= event.photos.length}
            onClick={() => { setEditorId(null); setPhotoOffset(editable + 12) }}>More photos</button>
        </div>}
        {(event.photos.length > 1 || others.length > 0) && <form className="card form-grid" onSubmit={(e) => void move(e)}>
          <label>Move selected photos
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">Split into a new event</option>
              {others.map((other, index) => <option key={other.id} value={other.id}>
                {dateLabel(other.date)} · {other.count} {other.count === 1 ? 'photo' : 'photos'} · Event {index + 1}
              </option>)}
            </select>
          </label>
          <button disabled={disabled || !selected.length || (!target && selected.length === event.photos.length)}>Move {selected.length || ''} selected</button>
          <span className="small">Select every photo to merge into an existing event.</span>
        </form>}
      </section>
    </div>
  </section>
}

function PhotoCard({ api, photo, index, revision, people, selected, canMove, toggle, disabled, perform, refresh,
  pairSelected, pairLimit, togglePair, pdfSelected, eventReviewed, selectPdf, scanActive, rescan, editorOpen,
  toggleEditor, navigateCaption, changes, changeCaption }: {
  api: Api; photo: Photo; index: number; revision: number; people: ConfirmedPerson[]
  selected: boolean; canMove: boolean; toggle: () => void; disabled: boolean
  perform: Props['perform']; refresh: Props['refresh']
  pairSelected: boolean; pairLimit: boolean; togglePair: () => void
  pdfSelected: boolean; eventReviewed: boolean; selectPdf: Props['selectPdf']; scanActive: boolean; rescan: () => void
  editorOpen: boolean; toggleEditor: () => void; navigateCaption: Props['navigateCaption']
  changes?: CaptionChanges; changeCaption: (changes: CaptionChanges | null) => void
}) {
  const cardRef = useRef<HTMLElement>(null)
  const [navigation, setNavigation] = useState<{ revision: number; neighbours?: CaptionNeighbours; error?: string } | null>(null)
  const [wording, setWording] = useState<{ text: string; examples_used: number; revision: number } | null>(null)
  const observation = photo.observation
  const clues = [...(observation?.visible_signage || []), ...(observation?.visible_landmarks || [])]
  const savedCaption = { text: photo.caption || photo.draft || '', use_as_example: photo.use_as_example }
  const edited = changes?.edited ?? savedCaption
  const dirty = edited.text !== savedCaption.text || edited.use_as_example !== savedCaption.use_as_example
  const stale = Boolean(changes && dirty && (changes.original.text !== savedCaption.text ||
    changes.original.use_as_example !== savedCaption.use_as_example))
  const currentNavigation = navigation?.revision === revision ? navigation : null

  useEffect(() => {
    if (editorOpen) cardRef.current?.scrollIntoView({ block: 'start' })
  }, [editorOpen])

  useEffect(() => {
    if (!editorOpen) return
    const controller = new AbortController()
    api.request<CaptionNeighbours>('/photos/' + photo.id + '/caption-neighbours', 'GET', undefined, controller.signal)
      .then((neighbours) => { if (!controller.signal.aborted) setNavigation({ revision, neighbours }) })
      .catch((error) => { if (!controller.signal.aborted) setNavigation({ revision, error: message(error) }) })
    return () => controller.abort()
  }, [api, photo.id, editorOpen, revision])

  function updateCaption(fields: Partial<CaptionFields>) {
    changeCaption({ original: changes?.original ?? savedCaption, edited: { ...edited, ...fields } })
  }

  async function approveAndAdd() {
    if (photo.approved_caption && photo.approval_token && !dirty) {
      selectPdf(photo.id, true)
      return
    }
    await api.request(
      '/photos/' + photo.id + '/pair-approval', 'PATCH', {
        revision, approved: true, edited_caption: dirty ? { ...edited, text: edited.text.trim() } : undefined,
      },
    )
    selectPdf(photo.id, true)
    changeCaption(null)
    await refresh()
  }

  const included = pdfSelected && !dirty
  const approveAndAddButton = <button type="button" disabled={disabled || stale || included || !edited.text.trim()}
    onClick={() => void perform(approveAndAdd)}>{included ? 'Added to PDF' : 'Approve & add to PDF'}</button>

  return <article className="card photo-card" ref={cardRef}>
    <PhotoPreview api={api} id={photo.id} label={'Event photo ' + index} />
    <div className="photo-content">
      <button type="button" className="secondary" disabled={disabled || scanActive}
        aria-label={'Re-scan photo ' + index} onClick={rescan}>Re-scan photo</button>
      {canMove && <label className="check"><input type="checkbox" checked={selected} onChange={toggle} />Select photo {index} to move</label>}
      {(!photo.local_time || photo.manual_capture_date) && <form className="form-grid"
        key={photo.manual_capture_date ?? ''} onSubmit={(e) => {
          e.preventDefault()
          const data = new FormData(e.currentTarget)
          void perform(async () => {
            await api.request('/photos/' + photo.id + '/capture-date', 'PATCH', {
              revision, capture_date: String(data.get('capture-date')),
            })
            await refresh()
          })
        }}>
        <label>Capture date for photo {index}
          <input type="date" name="capture-date" required defaultValue={photo.manual_capture_date ?? ''} />
        </label>
        <div className="actions">
          <button disabled={disabled}>Save date</button>
          {photo.manual_capture_date && <button type="button" className="secondary" disabled={disabled}
            onClick={() => void perform(async () => {
              await api.request('/photos/' + photo.id + '/capture-date', 'PATCH', { revision, capture_date: null })
              await refresh()
            })}>Clear date</button>}
        </div>
        {photo.manual_capture_date && <span className="small">Date confirmed by you</span>}
      </form>}
      <details>
        <summary>Capture metadata and visual clues</summary>
        <dl className="metadata">
          <dt>Local capture time</dt><dd>{photo.local_time ? photo.local_time.replace('T', ' ') + ' · EXIF' : 'Unknown'}</dd>
          <dt>UTC offset</dt><dd>{photo.offset_minutes === null ? 'Unknown' : photo.offset_minutes + ' minutes · EXIF'}</dd>
          <dt>Coordinates</dt><dd>{photo.latitude === null ? 'Unknown' : photo.latitude + ', ' + photo.longitude + ' · GPS'}</dd>
          {observation?.scene && <><dt>Scene · model observation</dt><dd>{observation.scene}</dd></>}
          {observation?.visible_activity && <><dt>Visible activity · model observation</dt><dd>{observation.visible_activity}</dd></>}
          {!!clues.length && <><dt>Visible signage or landmarks · model observation</dt><dd>{clues.join(' · ')}</dd></>}
          {!!observation?.uncertainties.length && <><dt>Uncertainties</dt><dd>{observation.uncertainties.join(' · ')}</dd></>}
          {photo.error_code && <><dt>Vision</dt><dd>{codeLabel(photo.error_code)}</dd></>}
        </dl>
      </details>
      {people.length === 2 && <details key={'tags-' + revision}>
        <summary>People in this photo</summary>
        <form className="form-grid" onSubmit={(e) => {
          e.preventDefault()
          const data = new FormData(e.currentTarget)
          const slots = Object.fromEntries(people.map((person) => [person.slot, data.get(String(person.slot)) as TagState]))
          void perform(async () => { await api.request('/photos/' + photo.id + '/tags', 'PATCH', { revision, slots }); await refresh() })
        }}>
          {people.map((person) => <label key={person.slot}>{person.display_name}
            <select name={String(person.slot)} defaultValue={photo.tags.find((tag) => tag.slot === person.slot)?.status || 'unconfirmed'}>
              <option value="unconfirmed">Unconfirmed</option><option value="unknown">Unknown / not sure</option>
              <option value="confirmed">Confirmed in this photo</option>
            </select>
          </label>)}
          <button disabled={disabled}>Save photo tags</button>
        </form>
      </details>}
      <p className="caption"><strong>{photo.approved_caption ? 'Approved caption' : 'Caption draft'}</strong><br />
        {photo.approved_caption || photo.caption || photo.draft || 'Add confirmed context to create a draft.'}
      </p>
      {(photo.approved_caption || photo.caption || photo.draft) && <div className="actions">
        <button type="button" className="secondary" disabled={disabled || (
          !photo.approved_caption && dirty
        )} onClick={() => void perform(async () => {
          await api.request('/photos/' + photo.id + '/pair-approval', 'PATCH', {
            revision, approved: !photo.approved_caption,
          })
          if (photo.approved_caption && pairSelected) togglePair()
          await refresh()
        })}>{photo.approved_caption ? 'Revoke approval' : 'Approve caption'}</button>
        {!editorOpen && eventReviewed && approveAndAddButton}
        {photo.approved_caption && <label className="check">
          <input type="checkbox" checked={pairSelected} disabled={disabled || (pairLimit && !pairSelected)}
            onChange={togglePair} />Include photo {index} in ZIP
        </label>}
        {eventReviewed && photo.approval_token && <label className="check">
          <input type="checkbox" checked={pdfSelected} disabled={disabled}
            onChange={(e) => selectPdf(photo.id, e.target.checked)} />Include photo {index} in PDF
        </label>}
      </div>}
      <details open={editorOpen}>
        <summary onClick={(e) => { e.preventDefault(); toggleEditor() }}>Edit caption draft</summary>
        <nav aria-label="Caption navigation" className="actions">
          {(['previous', 'next'] as const).map((direction) => {
            const neighbour = currentNavigation?.neighbours?.[direction]
            return <button type="button" key={direction} className="secondary" disabled={disabled || !neighbour}
              onClick={() => { if (neighbour) void perform(() => navigateCaption(neighbour)) }}>
              {direction === 'previous' ? 'Previous photo' : 'Next photo'}
            </button>
          })}
        </nav>
        {currentNavigation?.error && <p className="error">{currentNavigation.error}</p>}
        {stale && <div className="actions">
          <p className="small">This caption changed while you were editing it.</p>
          <button type="button" className="secondary" onClick={() => changeCaption(null)}>Use current saved caption</button>
        </div>}
        <form className="form-grid" onSubmit={(e) => {
          e.preventDefault()
          void perform(async () => {
            await api.request('/photos/' + photo.id + '/caption', 'PATCH', {
              revision, ...edited, text: edited.text.trim(),
            })
            changeCaption(null)
            await refresh()
          })
        }}>
          <label>Caption for photo {index}
            <textarea name="caption" value={edited.text} onChange={(e) => updateCaption({ text: e.target.value })}
              maxLength={2000} required />
          </label>
          <label className="check"><input name="caption-example" type="checkbox"
            checked={edited.use_as_example} onChange={(e) => updateCaption({ use_as_example: e.target.checked })}
            />Use this saved caption as a wording example</label>
          <div className="actions">
            <button disabled={disabled || stale}>Save caption</button>
            {editorOpen && eventReviewed && approveAndAddButton}
            {photo.draft && <button type="button" className="secondary" disabled={disabled}
              onClick={() => void perform(async () => {
                const result = await api.request<{ text: string; examples_used: number }>(
                  '/photos/' + photo.id + '/caption-wording', 'POST', { revision }, undefined, 30_000,
                )
                setWording({ ...result, revision })
              })}>Suggest wording</button>}
            {photo.caption && <button type="button" className="secondary" disabled={disabled} onClick={() => void perform(async () => {
              await api.request('/photos/' + photo.id + '/caption', 'PATCH', { revision, text: null })
              changeCaption(null)
              await refresh()
            })}>Use generated draft</button>}
          </div>
          {!eventReviewed && <p className="small">Finish reviewing the event context to include this photo in the PDF.</p>}
          {wording?.revision === revision && <div className="caption">
            <strong>Suggested wording</strong>
            <p>{wording.text}</p>
            <p className="small">{wording.examples_used} reviewed {wording.examples_used === 1 ? 'example' : 'examples'} used</p>
            <button type="button" className="secondary" disabled={disabled} onClick={() => {
              updateCaption({ text: wording.text })
              setWording(null)
            }}>Use suggested wording</button>
          </div>}
        </form>
      </details>
    </div>
  </article>
}
