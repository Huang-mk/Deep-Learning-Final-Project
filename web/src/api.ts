export type Kind = 'pdf-to-word' | 'compress' | 'ocr'
export type Format = 'docx' | 'txt'
export type Mode = 'lossless' | 'balanced' | 'strong'
export type OcrMode = 'fast' | 'smart' | 'accurate'
export interface PageCheck { page:number, ssim:number, drift:number, edge_error?:number }
export interface Block {
  id: string
  type: string
  bbox: [number, number, number, number]
  text: string
  confidence: number
  candidates: string[]
  edited: boolean
}
export interface Page {
  width: number
  height: number
  warnings: string[]
  processing?: {rotation:number, confidence:number, enhanced:boolean, unwarped?:boolean, engine?:string, recovered_lines?:number}[]
  blocks: Block[]
}
export interface Task {
  ocr_mode?: OcrMode
  id: string
  kind: Kind | 'analyze'
  status: 'queued' | 'running' | 'done' | 'failed'
  progress: number
  message: string
  error?: string
  recoverable?: boolean
  filename: string
  page_count: number
  size: number
  elapsed: number
  pages: Page[]
  warnings: string[]
  analysis?: {
    image_count: number
    image_bytes: number
    text_bytes: number
    duplicate_count: number
    savings_estimate: number
    images: {width: number, height: number, format: string, bytes: number}[]
  }
  result?: {
    size: number
    format: Format | 'pdf'
    preview: boolean
    ratio: number
    mode?: Mode | 'original'
    checks?: PageCheck[]
    layout_checks?: {page:number, pixels_equal:boolean, positioned:boolean, tables:number, editable_chars:number, graphics:boolean, raster_text:boolean}[]
    target_bytes?: number
    target_met?: boolean
    target_version?: {size:number, checks:PageCheck[]}
  }
}
export const root = '/api/v1'
export const urlFor = (id: string, action = '') => '/tasks/' + encodeURIComponent(id) + action
export async function request(path: string, options?: RequestInit) {
  const res = await fetch(root + path, { cache: 'no-store', ...options })
  if (!res.ok) {
    const reason = await res.json().catch(() => null)
    let message = res.status === 404 ? '找不到文件，任务可能已经过期。' : '请求失败，请稍后重试。'
    if (typeof reason?.detail === 'string') message = reason.detail
    throw new Error(message)
  }
  return res
}
export async function poll(id: string, signal: AbortSignal) {
  const response = await request(urlFor(id), {signal})
  return await response.json() as Task
}
export async function send(action: string, payload: FormData | object, signal: AbortSignal, method = 'POST') {
  const form = payload instanceof FormData
  const response = await request(action, {
    method, signal,
    headers: form ? {} : {'Content-Type': 'application/json'},
    body: form ? payload : JSON.stringify(payload),
  })
  return await response.json() as Task
}
export async function remove(id: string) {
  await request(urlFor(id), {method: 'DELETE'})
}
export function bytes(value: number) {
  if (!Number.isFinite(value) || value <= 0) return '0 B'
  if (value < 1024) return value + ' B'
  if (value < 1024 ** 2) return (value / 1024).toFixed(1) + ' KB'
  return (value / 1024 ** 2).toFixed(2) + ' MB'
}
export function percent(value: number) {
  return (100 * value).toFixed(1).replace(/\.0$/, '') + '%'
}
export function errorText(err: unknown) {
  if (err instanceof TypeError) return '暂时无法连接处理服务，请检查网络后重试。'
  return err instanceof Error ? err.message : '遇到未知错误，请稍后重试。'
}
export async function copyText(text: string) {
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text)
  // Phones on an HTTP LAN do not expose navigator.clipboard.
  const input = document.createElement('textarea')
  input.value = text
  input.style.cssText = 'position:fixed;left:0;top:0;opacity:0;'
  document.body.append(input)
  try {
    input.focus()
    input.select()
    input.setSelectionRange(0, text.length)
    if (!document.execCommand('copy')) throw new Error('复制失败，请选择文字手动复制。')
  } finally {
    input.remove()
  }
}
