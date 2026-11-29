export type ID = string
export type Slot = '1' | '2'
export type TagState = 'confirmed' | 'unknown' | 'unconfirmed'
export type ConfirmedPerson = { slot: number; folder_label: string; display_name: string }
export type Reference = { slot: number; label: string; sample_count: number; invalid_count: number; warnings: string[] }
export type Setup = { references: Reference[]; warnings: string[]; people: ConfirmedPerson[] }
export type Health = { status: 'ok'; synthetic: boolean }
export type Job = {
  id: ID; state: 'queued' | 'running' | 'complete' | 'failed'; total: number
  processed: number; errors: Record<string, number>; error_code: string | null
  recent_outputs: ScanOutput[]
  target_photo_id: ID | null
}
export type ScanOutput = {
  photo_id: ID; local_time: string | null; manual_capture_date: string | null; error_code: string | null
  observation: Observation | null
}
export type JobErrors = { items: { path: string; code: string }[]; next_offset: number | null }
export type EventSummary = {
  id: ID; revision: number; manual: number; date: string | null; count: number
  open_questions: number; thumbnail_id: ID
}
export type Timeline = { items: EventSummary[]; next_offset: number | null }
export type QuestionField = 'place' | 'activity'
export type ContextField = QuestionField | 'city' | 'occasion' | 'attendees'
export type Context = {
  field: ContextField; value: string | null; source: 'user_confirmed' | 'unknown'
  status: 'confirmed' | 'unknown' | 'reopened'; revision: number
}
export type Question = {
  id: ID; field: QuestionField; prompt: string; status: 'open' | 'answered' | 'skipped'
  suggestion: { value: string; source: 'vlm_suggested' | 'vlm_observed'; photo_id: ID } | null
  conflict: string | null
}
export type Observation = {
  visible_activity: string | null; scene: string | null; visible_signage: string[]
  visible_landmarks: string[]; other_people_visible: boolean
  specific_location_suggestion: string | null; activity_is_ambiguous: boolean; uncertainties: string[]
}
export type Photo = {
  id: ID; local_time: string | null; utc_time: string | null; offset_minutes: number | null
  manual_capture_date: string | null
  latitude: number | null; longitude: number | null; orientation: number | null; size: number
  observation_status: 'ok' | 'error' | null; error_code: string | null; observation: Observation | null
  tags: { slot: number; status: TagState; display_name: string }[]
  draft: string | null; caption: string | null; use_as_example: boolean
  approved_caption: string | null; approval_token: ID | null
}
export type PdfPhoto = {
  photo_id: ID; approval_token: ID; caption: string
  capture_date: string | null
}
export type ReviewedPdfPage = { photos: PdfPhoto[]; offset: number; limit: number; total: number }
export type CaptionPosition = { photo_id: ID; event_id: ID }
export type CaptionNeighbours = { previous: CaptionPosition | null; next: CaptionPosition | null }
export type CaptionFields = { text: string; use_as_example: boolean }
export type CaptionChanges = { original: CaptionFields; edited: CaptionFields }
export type ReviewEvent = { id: ID; revision: number; manual: number; photos: Photo[]; questions: Question[]; context: Context[] }
