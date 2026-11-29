import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Api } from './api'
import type { ConfirmedPerson, ContextField, EventSummary, ID, Photo, Question, ReviewEvent, TagState } from './types'
import { codeLabel, dateLabel, PhotoPreview } from './ui'

type Props = {
  api: Api; event: ReviewEvent; events: EventSummary[]; people: ConfirmedPerson[]; disabled: boolean
  perform: (action: () => Promise<void>) => Promise<void>
  open: (id: ID) => Promise<void>
  refresh: () => Promise<void>
  next: () => Promise<void>
}

export function Review({ api, event, events, people, disabled, perform, open, refresh, next }: Props) {
  const [answers, setAnswers] = useState<Partial<Record<ContextField, string>>>({})
  const [selected, setSelected] = useState<ID[]>([])
  const [target, setTarget] = useState('')
  const [photoOffset, setPhotoOffset] = useState(0)
  const outstanding = event.questions.filter((q) => q.status === 'open')
  const pages = event.photos.length > 12
  const editable = photoOffset < event.photos.length ? photoOffset : 0
  const shown = event.photos.slice(editable, editable + 12)
  const answered = (field: ContextField) => event.context.find((item) => item.field === field)?.value || ''
  const others = events.filter((other) => other.id !== event.id)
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
      <h1>{dateLabel(event.photos[0]?.local_time ?? null)}</h1>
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
        <div className="photo-grid">
          {shown.map((photo, index) => <PhotoCard key={photo.id} photo={photo} api={api}
            index={editable + index + 1} selected={selected.includes(photo.id)}
            canMove={event.photos.length > 1 || others.length > 0} people={people} revision={event.revision}
            disabled={disabled} perform={perform} refresh={refresh}
            toggle={() => setSelected((old) => old.includes(photo.id) ? old.filter((id) => id !== photo.id) : [...old, photo.id])} />)}
        </div>
        {pages && <div className="actions">
          <button className="secondary" disabled={editable === 0} onClick={() => setPhotoOffset(editable - 12)}>Previous photos</button>
          <span>{editable + 1}–{editable + shown.length} of {event.photos.length}</span>
          <button className="secondary" disabled={editable + shown.length >= event.photos.length} onClick={() => setPhotoOffset(editable + 12)}>More photos</button>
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

function PhotoCard({ api, photo, index, revision, people, selected, canMove, toggle, disabled, perform, refresh }: {
  api: Api; photo: Photo; index: number; revision: number; people: ConfirmedPerson[]
  selected: boolean; canMove: boolean; toggle: () => void; disabled: boolean
  perform: Props['perform']; refresh: Props['refresh']
}) {
  const observation = photo.observation
  const clues = [...(observation?.visible_signage || []), ...(observation?.visible_landmarks || [])]
  return <article className="card photo-card">
    <PhotoPreview api={api} id={photo.id} label={'Event photo ' + index} />
    <div className="photo-content">
      {canMove && <label className="check"><input type="checkbox" checked={selected} onChange={toggle} />Select photo {index} to move</label>}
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
      <p className="caption"><strong>Caption draft</strong><br />{photo.caption || photo.draft || 'Add confirmed context to create a draft.'}</p>
      <details key={'caption-' + revision}>
        <summary>Edit caption draft</summary>
        <form className="form-grid" onSubmit={(e) => {
          e.preventDefault()
          const data = new FormData(e.currentTarget)
          const text = String(data.get('caption')).trim()
          void perform(async () => { await api.request('/photos/' + photo.id + '/caption', 'PATCH', { revision, text }); await refresh() })
        }}>
          <label>Caption for photo {index}
            <textarea name="caption" defaultValue={photo.caption || photo.draft || ''} maxLength={300} required />
          </label>
          <div className="actions">
            <button disabled={disabled}>Save caption</button>
            {photo.caption && <button type="button" className="secondary" disabled={disabled} onClick={() => void perform(async () => {
              await api.request('/photos/' + photo.id + '/caption', 'PATCH', { revision, text: null }); await refresh()
            })}>Use generated draft</button>}
          </div>
        </form>
      </details>
    </div>
  </article>
}
